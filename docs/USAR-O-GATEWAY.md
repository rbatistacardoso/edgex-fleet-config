# Usar um gateway ligado

Com o gateway no ar, você pode ler um equipamento na hora, ver os dados chegando no broker, acompanhar o que acontece quando o broker cai e criar regras que processam os dados ali mesmo. Esta página mostra como fazer cada coisa e o que ela ensina sobre o gateway. Os exemplos usam a fonte de íons `NEC-IonSource-01` do site `dat/proton/control-cabinet`, que é o gateway de teste de [O deploy, comando por comando](DEPLOY-COMANDOS.md). Volte à [página inicial](README.md) para os outros assuntos.

## Quem consegue falar com o gateway

O gateway tem três APIs HTTP, e todas estão publicadas só em `127.0.0.1`, o endereço que apenas a própria máquina alcança:

| Porta | Programa | Para quê |
|---|---|---|
| 59881 | `core-metadata` | o cadastro: equipamentos, profiles, programas de comunicação |
| 59882 | `core-command` | ler e escrever nos equipamentos |
| 59720 | eKuiper | as regras |

```mermaid
flowchart LR
    subgraph gw["Gateway"]
        API["APIs em 127.0.0.1"]
        DOCK["Rede interna do Docker: os programas conversam entre si"]
    end
    LOC["Alguém logado no gateway"] -- "funciona" --> API
    TI["Máquina na rede da empresa"] -. "não alcança" .-> API
    TI -- "túnel SSH" --> LOC
    gw -- "o gateway sai: MQTT para o broker" --> BR["Broker da empresa"]
```

Isso é de propósito. As APIs não têm senha (o stack roda sem o modo seguro do EdgeX), e o `core-command` aceita escrita. Se a porta 59882 estivesse aberta na rede da empresa, qualquer pessoa ali poderia escrever no CLP. O lint reprova um `compose.yaml` que publique uma porta fora de `127.0.0.1`.

O tráfego entre o gateway e a empresa vai num sentido só: o gateway se conecta ao broker e publica. Nada da empresa precisa entrar.

Quem precisar das APIs a partir de outra máquina usa um **túnel SSH**. Enquanto a sessão estiver aberta, `http://127.0.0.1:59882` na máquina da pessoa chega ao gateway, e só entra quem tem conta no gateway:

```bash
ssh -L 59882:127.0.0.1:59882 usuario@ip-do-gateway
```

Numa estação de trabalho com Docker Desktop, a porta publicada em `127.0.0.1` vale tanto no Windows quanto no WSL. Por isso um programa do Windows alcança o gateway de teste.

## Ler um equipamento na hora

Os autoEvents leem os equipamentos sozinhos, de tempos em tempos. Uma aplicação também pode pedir uma leitura na hora pelo `core-command`. O endereço segue sempre o mesmo padrão:

```
http://127.0.0.1:59882/api/v3/device/name/<equipamento>/<comando ou recurso>
```

- `<equipamento>` é o `name` no `devices.yaml`.
- `<comando ou recurso>` é o nome de um `deviceCommand` do profile (um grupo de valores lidos juntos) ou de um `deviceResource` (um valor só).

**Um comando inteiro**, o mesmo que o autoEvent usa:

```bash
curl -s http://127.0.0.1:59882/api/v3/device/name/NEC-IonSource-01/ion-source-inputs | python3 -m json.tool
```

A resposta tem `"statusCode": 200` e um `event` com as seis leituras (`ReadInt0` a `ReadInt5`). Cada leitura traz `valueType` e o valor em `value`. O caminho percorrido é `core-command` → `device-modbus` → Modbus TCP → equipamento.

**Um valor só:**

```bash
curl -s http://127.0.0.1:59882/api/v3/device/name/NEC-IonSource-01/ReadInt0 | python3 -m json.tool
```

O evento vem com uma única leitura.

**Uma leitura que também vai para o broker.** Por padrão, uma leitura pedida na hora volta só para quem pediu: ela não passa pelo barramento interno, e o `app-mqtt-export` não a vê. O parâmetro `ds-pushevent=true` faz o programa de comunicação publicar o resultado também no barramento, e daí ele segue para o broker como qualquer autoEvent:

```bash
curl -s "http://127.0.0.1:59882/api/v3/device/name/NEC-IonSource-01/ReadInt0?ds-pushevent=true" | python3 -m json.tool
```

No broker, essa mensagem se distingue das do autoEvent pelo `"sourceName": "ReadInt0"` e por ter uma leitura só. As do autoEvent têm `"sourceName": "ion-source-inputs"` e seis leituras.

**Escrever** usa o mesmo endereço com `PUT` e os valores no corpo da requisição, e só vale para recursos `W` ou `RW`. Tenha cuidado com CLPs reais: os comandos de pulso do CLP do acelerador ainda não funcionam como no IOC (veja o [TODO.md](../TODO.md)).

## Comandos pelo broker MQTT, em vez de HTTP

O `core-command` também sabe receber pedidos por um broker MQTT externo. A aplicação publica em `edgex/command/request/<equipamento>/<comando>/get` (ou `set` para escrever), e o `core-command` responde em `edgex/command/response/...`, com o mesmo identificador do pedido. A grande vantagem é que o gateway continua só saindo: ele se conecta ao broker como cliente, e nenhuma porta abre para a empresa.

O recurso existe, mas está **desligado**. Antes de ligar, é preciso decidir quem pode publicar nos tópicos de pedido (quem pode publicar ali pode escrever no CLP), como separar os tópicos de cada gateway e se escrita será permitida. Os detalhes estão no [TODO.md](../TODO.md).

## Ver os dados chegando no broker

O `app-mqtt-export` publica cada evento no tópico `<planta>/<área>/<gateway>/<profile>/<equipamento>`, montado com a identidade do `site.env`. Para assinar no próprio broker de teste:

```bash
docker exec -it external-mqtt-broker mosquitto_sub -t 'dat/#' -v
```

Cada mensagem é um JSON com o evento: equipamento, profile, `sourceName`, a hora da leitura em `origin` (em nanossegundos) e a lista `readings`.

Com um cliente gráfico, como o MQTT Explorer, use:

| Campo | Valor |
|---|---|
| Host | `127.0.0.1` (só o endereço, sem `:1883`) |
| Porta | `1883` |
| Protocolo | `mqtt://`, sem TLS |
| Usuário e senha | em branco |

Prefira `127.0.0.1` a `localhost`: alguns clientes tentam primeiro o endereço IPv6, e o broker de teste só está publicado em IPv4. Como ele está publicado só em `127.0.0.1` e não tem senha, só a própria máquina conecta. Para outra máquina assinar, seria preciso publicá-lo na rede e então colocar usuário e senha.

## Quando o broker cai: store-and-forward

Quando o envio falha, o `app-mqtt-export` guarda o evento e tenta de novo depois. Isso não é um programa separado: é um recurso do próprio app, ligado em `app-mqtt-export.yaml` (`PersistOnError`, `RetryInterval: 30s`, `MaxRetryCount: 100`). O porquê desses números está em [Para onde vão os dados](DADOS.md).

Os eventos guardados ficam no PostgreSQL do gateway (`edgex-postgres`, banco `edgex_db`), numa tabela do próprio app: schema `app-mqtt-export`, tabela `store`. Cada linha é um evento, com a hora em que foi guardado e o evento em JSON. A fila fica no volume `db-data` e sobrevive a um reinício do gateway. Para ver o tamanho da fila:

```bash
docker exec edgex-postgres psql -U postgres -d edgex_db -c 'select count(*) from "app-mqtt-export".store'
```

Com o broker no ar, dá `0`. O que acontece numa queda:

```mermaid
sequenceDiagram
    participant A as app-mqtt-export
    participant B as Broker
    participant P as PostgreSQL do gateway
    Note over B: broker para
    A->>B: publica
    B--xA: falha
    A->>P: guarda (a fila cresce 1 por evento)
    Note over B: broker volta
    A->>B: em até 30 s, reenvia a fila
    A->>P: apaga o que foi entregue (a fila volta a 0)
```

Para ver acontecer: pare o broker (`docker stop external-mqtt-broker`), conte a fila algumas vezes e veja-a crescer cerca de 1 por segundo. O log (`docker logs --since 1m edgex-app-mqtt-export`) mostra as falhas. Religue o broker (`docker start external-mqtt-broker`): em até 30 segundos a fila é entregue de uma vez e volta a `0`. Cada mensagem guardada mantém o `origin` original, que é a hora da leitura e não a da entrega. Quem consome os dados consegue montar a série no tempo certo mesmo depois de uma queda.

No mesmo banco existe `core_data.event`, sempre cheio. Ele não é a fila: é o `core-data` guardando o histórico de todas as leituras, aconteça o que acontecer com o broker. A fila guarda só o que falhou e se esvazia sozinha.

## Regras: processar os dados no gateway

Até aqui o gateway só repassa os dados. Com o eKuiper, ele também processa: aplica um SQL sobre o fluxo de eventos e, quando a condição bate, executa uma ação (gravar no log, publicar via MQTT...). O serviço é opcional. Num gateway, ele liga quando `rules` está em `COMPOSE_PROFILES` no `fleet.env`. Para ligá-lo só num teste, sem mexer no `.env`:

```bash
cd /opt/edgex && sudo docker compose --profile rules up -d rules-engine
```

**Listar as regras.** Na partida, o eKuiper carrega o `rules.json` do repositório:

```bash
curl -s http://127.0.0.1:59720/rules | python3 -m json.tool
```

A regra de exemplo `example-ion-source-high` aparece parada (`"triggered": false` no `rules.json`).

**Ligar e desligar uma regra.** O exemplo registra no log toda leitura com `ReadInt0` acima de 1000:

```bash
curl -s -X POST http://127.0.0.1:59720/rules/example-ion-source-high/start; echo
```

```bash
docker logs --since 30s edgex-kuiper 2>&1 | tail -10
```

```bash
curl -s -X POST http://127.0.0.1:59720/rules/example-ion-source-high/stop; echo
```

O simulador devolve valores fixos (`ReadInt0` é sempre 2305), então essa regra dispara a cada leitura.

**Resumir os dados antes de mandar para fora.** Uma regra pode juntar as leituras numa janela de tempo e publicar só o resumo, num tópico próprio. Esta calcula média e máximo a cada 10 segundos:

```bash
curl -s -X POST http://127.0.0.1:59720/rules -H 'Content-Type: application/json' -d @- <<'EOF'; echo
{
  "id": "lab-ion-source-10s",
  "sql": "SELECT avg(ReadInt0) AS avg_ReadInt0, max(ReadInt0) AS max_ReadInt0, count(*) AS samples FROM edgex_events WHERE meta(deviceName) = 'NEC-IonSource-01' GROUP BY TUMBLINGWINDOW(ss, 10)",
  "actions": [
    { "mqtt": { "server": "tcp://external-mqtt-broker:1883", "topic": "dat/proton/control-cabinet/summary/NEC-IonSource-01" } }
  ]
}
EOF
```

Uma regra criada pela API já começa rodando. No broker aparece o tópico `.../summary/NEC-IonSource-01`, com uma mensagem a cada 10 segundos, por exemplo `[{"avg_ReadInt0":2305,"max_ReadInt0":2305,"samples":10}]`. Em vez de dez mensagens, sai uma. Para ver quantos eventos entraram e quantas mensagens saíram:

```bash
curl -s http://127.0.0.1:59720/rules/lab-ion-source-10s/status | python3 -m json.tool
```

**Uma regra criada pela API não sobrevive a um reinício.** O eKuiper guarda seus dados num disco temporário e, a cada partida, carrega só o `rules.json`:

```bash
cd /opt/edgex && sudo docker compose --profile rules up -d --force-recreate rules-engine
```

Depois disso, a `lab-ion-source-10s` some e a regra de exemplo volta parada. A API serve para testar uma regra. Para ela valer de verdade, escreva-a no `rules.json` e faça o deploy.

## Limpar o cadastro

O `edgex-config-sync` apaga só os equipamentos marcados com a etiqueta `fleet-managed` (os gerenciados pelo `devices.yaml`). Um equipamento que sobrou de um teste antigo no mesmo banco sob outro nome (por exemplo, quando outro stack com o mesmo nome de projeto rodou antes na máquina) continua cadastrado e gera erros de conexão no log. Para removê-lo:

```bash
curl -s -X DELETE http://127.0.0.1:59881/api/v3/device/name/<equipamento>; echo
```
