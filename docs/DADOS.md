# Para onde vão os dados

Este guia explica o caminho de uma leitura, do equipamento até fora do gateway: o envio por MQTT, a gravação no banco TimescaleDB, o que acontece quando o destino está fora do ar (store-and-forward) e o serviço de regras. Para os comandos, veja o [README](../README.md). Volte à [página inicial](README.md) para os outros assuntos.

Palavras que aparecem bastante:
- **Leitura:** um valor medido, por exemplo "tensão = 12,5 V às 10:31:02".
- **Evento:** um pacote de leituras do mesmo equipamento, lidas juntas.
- **Barramento interno:** um "quadro de avisos" dentro do gateway. Os programas de comunicação publicam ali os eventos, e quem tiver interesse os lê. Ele não sai do gateway.
- **App:** um programa do EdgeX que pega eventos do barramento e faz algo com eles, como enviar para fora.

## O caminho de uma leitura

```mermaid
flowchart LR
    EQ["Equipamento (CLP, fonte de íons, vacuômetro)"] --> DS["Programa de comunicação (Modbus, EtherNet/IP, ASCII)"]
    DS -- "eventos dos autoEvents" --> BUS(("Barramento interno"))
    BUS --> MQ["app-mqtt-export"]
    BUS --> TS["app-timescale-export (opcional)"]
    BUS --> RE["Serviço de regras (opcional)"]
    MQ --> EXT["Broker MQTT da empresa"]
    TS --> DB[("Banco TimescaleDB")]
    RE --> ACT["Ações: log, aviso, comando..."]
```

Só chega ao barramento o que está nos `autoEvents` de cada equipamento em `devices.yaml`, ou seja, o que é lido de tempos em tempos sozinho. Uma leitura pedida na hora pela API volta só para quem pediu, a menos que o pedido inclua `ds-pushevent=true` (veja [Usar um gateway ligado](USAR-O-GATEWAY.md)).

Os três destinos são independentes: cada app lê sua própria cópia de cada evento. Se o banco cair, o MQTT continua funcionando, e vice-versa.

## Envio por MQTT (`app-mqtt-export`)

Já está pronto e ligado em todos os gateways. A configuração fica em `app-mqtt-export.yaml`: endereço do broker, qualidade de entrega e store-and-forward. O tópico de cada mensagem é montado com a identidade do gateway (`planta/área/gateway/profile/equipamento`), vinda do `site.env`.

## Gravação no banco (`app-timescale-export`)

O EdgeX não tem um app pronto que grave em PostgreSQL ou TimescaleDB, então este é um programa nosso, pequeno, no `edgex-platform` (`app-services/app-timescale-export`).

Como ainda não sabemos o formato das tabelas, o programa não fixa nenhum. Quem define é a configuração, em `app-timescale-export.yaml`:

- `InsertSQL`: o comando que grava **uma leitura**, com lacunas numeradas `$1`, `$2`, ...
- `Columns`: com o que preencher cada lacuna, na ordem. As opções são: hora da leitura, planta, área, gateway, equipamento, profile, nome do grupo lido, nome da variável, tipo, valor (como número, como verdadeiro/falso ou como texto), unidade, identificadores e etiquetas.

```mermaid
flowchart LR
    L["Leitura: NEC-IonSource-01 / ReadInt0 = 812"] --> C["Columns: time, device, resource, value_number"]
    C --> S["INSERT ... VALUES ($1, $2, $3, $4)"]
    S --> DB[("edgex_readings")]
```

Se a tabela mudar, muda-se só o arquivo, sem mexer no programa. Se `Columns` e `InsertSQL` não baterem (por exemplo, 4 lacunas e 3 colunas), o programa se recusa a iniciar, e o deploy acusa o erro. Há um exemplo de tabela em `edgex-platform/app-services/app-timescale-export/schema.sql`.

Dá também para gravar só alguns equipamentos ou variáveis (`DeviceNames`, `ResourceNames`). Vazio significa "tudo".

A senha do banco não fica no repositório: ela vai no arquivo `secrets.env` do gateway (veja [Senhas: o arquivo secrets.env](#senhas-o-arquivo-secretsenv)).

**Para ligar:** preencher endereço e nome do banco em `app-timescale-export.yaml`, criar a tabela, colocar a senha no `secrets.env` de cada gateway e incluir `timescale` em `COMPOSE_PROFILES` no `fleet.env`.

## Senhas: o arquivo secrets.env

Senhas nunca entram no Git. Cada gateway tem um arquivo `/opt/edgex/secrets.env`, criado à mão, com permissão `600` (só o dono lê). O deploy não copia nem apaga esse arquivo. Para o TimescaleDB, troque as reticências pelas credenciais do banco:

```dotenv
WRITABLE_INSECURESECRETS_TIMESCALE_SECRETDATA_USERNAME=...
WRITABLE_INSECURESECRETS_TIMESCALE_SECRETDATA_PASSWORD=...
```

Numa execução local, o `make render` copia para o pacote um `secrets.env` da raiz do repositório, se existir (ele está no `.gitignore`).

Hoje só o exportador do TimescaleDB lê o `secrets.env`. Se o broker MQTT passar a exigir usuário e senha: em `app-mqtt-export.yaml`, ajuste `AuthMode` e use `SecretName: "mqtt"`; passe `WRITABLE_INSECURESECRETS_MQTT_SECRETDATA_USERNAME` e `WRITABLE_INSECURESECRETS_MQTT_SECRETDATA_PASSWORD` num arquivo local do gateway; e inclua esse arquivo no `env_file` do serviço `app-mqtt-export` no `compose.yaml`.

## Store-and-forward: quando o destino está fora do ar

"Guardar e reenviar". É um recurso que já vem no EdgeX, em todos os apps de envio. Não é um programa separado: é ligado por app, no bloco `StoreAndForward` do arquivo de configuração de cada um.

```mermaid
sequenceDiagram
    participant A as App (MQTT ou Timescale)
    participant D as Destino
    participant B as Banco do gateway
    A->>D: envia o evento
    D--xA: falhou (fora do ar)
    A->>B: guarda o evento
    loop a cada RetryInterval
        A->>D: tenta de novo os eventos guardados
    end
    D-->>A: OK
    A->>B: apaga os que foram entregues
```

- Os eventos guardados ficam no banco PostgreSQL do próprio gateway (o mesmo do EdgeX, no volume `db-data`). Sobrevivem a um reinício do gateway.
- `RetryInterval`: de quanto em quanto tempo tenta de novo (hoje 30 segundos).
- `MaxRetryCount`: quantas tentativas cada evento tem antes de ser **descartado**. `0` quer dizer "tenta para sempre".

Os valores de hoje, e o que significam:

| App | Tentativas | Na prática |
|---|---|---|
| `app-mqtt-export` | 100 a cada 30 s | Um evento é perdido se o broker ficar fora mais de uns **50 minutos** |
| `app-timescale-export` | 0 (para sempre) | Nada é perdido, mas o banco do gateway cresce enquanto o destino estiver fora |

Nenhum dos dois tem limite de espaço: numa queda longa, o que limita é o disco do gateway. Qual dos dois comportamentos queremos (perder dados velhos ou arriscar encher o disco) é uma decisão pendente, anotada no `TODO.md`.

Sem store-and-forward (`Enabled: false`), um evento que falha é perdido na hora.

## Serviço de regras (eKuiper)

O EdgeX usa o **eKuiper** como serviço de regras. Uma regra é uma consulta parecida com SQL que roda sobre os eventos à medida que chegam, e dispara uma ação quando a condição acontece. Por exemplo: "se a variável X da fonte de íons passar de 1000, registre no log".

```mermaid
flowchart LR
    BUS(("Barramento interno")) --> ST["Stream edgex_events (todos os eventos)"]
    ST --> R1["Regra: SELECT ... WHERE ReadInt0 > 1000"]
    R1 --> A1["Ação: log, MQTT, comando a um equipamento..."]
```

Como está montado:
- O serviço chama-se `rules-engine` e está **desligado** até que `rules` seja incluído em `COMPOSE_PROFILES` no `fleet.env`.
- Ele lê os eventos direto do barramento interno.
- Tudo o que ele usa vem do arquivo `rules.json`: as **streams** (de onde vêm os dados) e as **regras**. A cada partida, ele começa vazio e carrega esse arquivo. Assim, o repositório é a única fonte das regras: uma regra criada à mão pela API some no próximo reinício, como acontece com a configuração dos outros programas (`-o`, veja [DEPLOY.md](DEPLOY.md)).
- Há uma regra de exemplo, criada **parada** (`"triggered": false`), que só escreve no log.

Detalhe do formato: em `rules.json`, cada regra é um texto que contém outro JSON (por isso as aspas aparecem como `\"`). O lint confere se esse texto é válido e se o nome da regra bate com o `id` de dentro.

Para consultar as regras num gateway, a API do eKuiper responde em `http://127.0.0.1:59720` (só de dentro do próprio gateway).
