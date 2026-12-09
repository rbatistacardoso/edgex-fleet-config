# O deploy, comando por comando

O `scripts/deploy.sh` instala um gateway sozinho. Esta página abre a caixa: mostra cada passo que ele dá, com o comando equivalente que você rodaria à mão, e o que observar depois de cada um. Serve para entender o deploy, para conferir um gateway quando algo dá errado e para montar um gateway de teste na sua máquina. O "porquê" de cada verificação está em [Como funciona o deploy](DEPLOY.md). Volte à [página inicial](README.md) para os outros assuntos.

Os exemplos usam o site `dat/proton/control-cabinet`. Para outro gateway, troque o caminho do site.

```mermaid
flowchart LR
    A["1. Conferir e construir"] --> B["2. Montar o pacote"]
    B --> C["3. Firewall"]
    C --> D["4. Copiar para /opt/edgex"]
    D --> E["5. Ligar"]
    E --> F["6. Cadastrar (config-sync)"]
    F --> G["7. Verificar saúde"]
```

## 1. Conferir o repositório e ter as imagens

Antes de tocar em qualquer gateway, o deploy roda o lint, que confere portas, sites, profiles e a regra de que um autoEvent só lê.

```bash
python3 scripts/lint_fleet.py
```

Procure `lint PASSED`.

Num gateway real, as imagens dos nossos programas (`device-ethernetip`, `device-ascii-stream`, `edgex-config-sync`, `app-timescale-export`) vêm prontas do registry. O deploy não as constrói: o gateway baixa as que ainda não tem. Na sua máquina não há registry, então o `make images` constrói essas imagens a partir do `edgex-platform`, com os mesmos nomes e versões que o `compose.yaml` pede:

```bash
make lint images
```

```bash
docker images | grep "$(scripts/registry.sh)"
```

Devem aparecer as quatro imagens. Se uma delas tiver data antiga, não é erro: o Docker reaproveita o build anterior quando o código daquele programa não mudou.

## 2. Montar o pacote do gateway

O deploy junta as peças do repositório numa pasta, `.rendered/<site>/`, que é exatamente o que vai para o gateway.

```bash
scripts/deploy.sh --render-only dat/proton/control-cabinet
```

(`make render` faz o mesmo para o site padrão.)

```bash
ls -la .rendered/dat/proton/control-cabinet .rendered/dat/proton/control-cabinet/profiles
```

O que conferir:
- `compose.yaml`, `devices.yaml`, `app-mqtt-export.yaml`, `app-timescale-export.yaml`, `rules.json` e `.env`.
- O `.env` com permissão `-rw-------`. Ele junta o `fleet.env` (registry e programas opcionais) com o `site.env` (planta, área e nome do gateway). É dessa identidade que sai o tópico MQTT, por exemplo `dat/proton/control-cabinet/...`.
- Em `profiles/`, os profiles da frota mais os do site.

Nesta etapa o deploy também pede ao Docker Compose para validar o pacote. Se faltar uma variável obrigatória no `.env`, ele para aqui.

## 3. Conferir o firewall

O gateway tem um pé na rede da planta e outro na rede da empresa. Antes de instalar, o deploy confere, no gateway, se existe uma regra que bloqueia a passagem entre as duas:

```bash
sudo iptables -S DOCKER-USER | grep DROP || sudo iptables -S FORWARD | grep DROP
```

Sem nenhuma linha `DROP`, o deploy se recusa a continuar. Numa estação de trabalho usada como gateway de teste (com Docker Desktop, por exemplo), esse passo não se aplica.

## 4. Copiar o pacote para `/opt/edgex`

No gateway, tudo fica em `/opt/edgex`, que pertence ao `root`. Por isso os comandos usam `sudo`. O deploy copia por SSH; na própria máquina, o equivalente é:

```bash
sudo install -d -m 0750 /opt/edgex
```

```bash
cd .rendered/dat/proton/control-cabinet && sudo rsync -rtp --itemize-changes compose.yaml app-mqtt-export.yaml app-timescale-export.yaml rules.json devices.yaml .env /opt/edgex/ && cd -
```

```bash
sudo rsync -rtp --delete --itemize-changes .rendered/dat/proton/control-cabinet/profiles/ /opt/edgex/profiles/
```

- A primeira cópia leva os seis arquivos soltos. Cada linha `>f+++++++++` é um arquivo novo; numa atualização, aparecem só os que mudaram.
- A segunda cópia usa `--delete` só dentro de `profiles/`. Assim, um profile apagado do repositório também sai do gateway.
- O `secrets.env` nunca é copiado nem apagado: ele é criado à mão no gateway (veja [Para onde vão os dados](DADOS.md)).

```bash
sudo ls -la /opt/edgex /opt/edgex/profiles
```

Tudo deve pertencer ao `root`, com o `.env` em `-rw-------`.

## 5. Ligar os programas

```bash
cd /opt/edgex && sudo docker compose up -d --pull missing --remove-orphans
```

- `--pull missing` baixa só as imagens que o gateway ainda não tem. Por isso uma versão publicada nunca é reconstruída (veja [Versões das imagens](DEPLOY.md#versões-das-imagens)).
- `--remove-orphans` apaga containers que saíram do `compose.yaml`.
- O `sudo` é necessário porque o Compose lê o `.env`, que só o `root` pode ler. Comandos que não leem o `.env`, como `docker logs`, funcionam sem `sudo` para quem está no grupo `docker`.

O Compose liga tudo na ordem certa: banco e barramento interno, depois o `core-keeper` (configuração e registro), depois `core-metadata`, `core-data` e `core-command`, e por fim os programas de comunicação e o `app-mqtt-export`. Programas opcionais (banco TimescaleDB, regras) só ligam se estiverem em `COMPOSE_PROFILES`.

## 6. Cadastrar profiles e equipamentos

O `edgex-config-sync` roda uma vez e termina. Ele cadastra os profiles e deixa a lista de equipamentos igual ao `devices.yaml`. O deploy sempre o roda de novo, porque ele pode ser repetido sem efeito colateral:

```bash
sudo docker compose up -d --no-deps --force-recreate edgex-config-sync
```

O deploy também recria `app-mqtt-export` (e, quando ativos, `app-timescale-export` e `rules-engine`), porque eles leem os arquivos montados ao iniciar:

```bash
sudo docker compose up -d --no-deps --force-recreate app-mqtt-export
```

Depois roda o `edgex-config-sync` de forma síncrona no profile `sync`:

```bash
sudo docker compose --profile sync run --rm --no-deps edgex-config-sync
```

A saída mostra cada profile aceito, os equipamentos criados, atualizados ou apagados e termina com `edgex-config-sync completed successfully`. Ele apaga só os equipamentos marcados com a etiqueta `fleet-managed` (os gerenciados pelo `devices.yaml`). Um equipamento cadastrado à mão sob outro nome, ou que sobrou de um teste antigo no mesmo banco, continua lá.

## 7. Verificar a saúde

O deploy verifica o `edgex-core-common-config-bootstrapper` (`exited:0`) e se todos os programas de longa duração permanecem `running` (e `healthy` quando têm healthcheck) sem reiniciar. À mão:

```bash
docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}' edgex-core-common-config-bootstrapper
```

**Nenhum programa está caindo e voltando.** Tire duas "fotos" com 15 segundos de intervalo e compare o estado e o número de reinícios:

```bash
cd /opt/edgex && sudo docker compose ps -a -q | xargs -r docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.RestartCount}}'
```

Todos os serviços contínuos devem estar `running` com o mesmo número nas duas fotos. O único que termina por natureza e fica parado é `edgex-core-common-config-bootstrapper` (`edgex-config-sync` é removido automaticamente por `--rm`).

**O cadastro está certo:**

```bash
curl -s 'http://127.0.0.1:59881/api/v3/device/all?limit=-1' | python3 -c 'import sys,json; [print(d["name"], d["serviceName"], d["operatingState"]) for d in (json.load(sys.stdin).get("devices") or [])]'
```

Cada equipamento do `devices.yaml` deve aparecer com o seu programa de comunicação e `UP`. Isso não prova que o equipamento responde: um instrumento desligado só aparece como erro de leitura no log do programa de comunicação.

## Um gateway de teste com simulador e broker local

Para ver os dados correndo sem equipamento nem broker da empresa, siga os passos acima e, entre o passo 4 e o passo 5, faça três ajustes **só na cópia instalada em `/opt/edgex`**. O repositório continua apontando para os equipamentos reais, e um novo deploy desfaz os ajustes.

```mermaid
flowchart LR
    SIM["modbus-sim (no lugar da fonte de íons)"] --> DM["device-modbus"]
    DM --> BUS(("Barramento interno"))
    BUS --> MQ["app-mqtt-export"]
    MQ --> EXT["external-mqtt-broker (no lugar do broker da empresa)"]
    EXT --> CLI["Você: mosquitto_sub ou MQTT Explorer"]
```

**Equipamentos:** só a fonte de íons, apontando para o simulador Modbus do `edgex-platform` (porta 5020).

```bash
sudo tee /opt/edgex/devices.yaml >/dev/null <<'EOF'
# LAB: only the ion source, pointed at modbus-sim. Not the repo version (scripts/deploy.sh overwrites it).
deviceList:
  - name: "NEC-IonSource-01"
    serviceName: "device-modbus"
    profileName: "NEC-IonSource-Profile"
    description: "NEC ion source (LAB: modbus-sim)"
    labels: ["modbus-tcp", "ion-source", "lab"]
    protocols:
      modbus-tcp:
        Address: "modbus-sim"
        Port: "5020"
        UnitID: "1"
        Timeout: "1"
        IdleTimeout: "5"
    autoEvents:
      - { sourceName: "ion-source-inputs", interval: "1s", onChange: false }
EOF
```

**Destino do MQTT:** troca o broker da empresa (com TLS) pelo broker local (sem TLS).

```bash
sudo sed -i 's#ssl://mqtt.corp.local:8883#tcp://external-mqtt-broker:1883#' /opt/edgex/app-mqtt-export.yaml
```

**Simulador no stack:** o Docker Compose lê sozinho um `compose.override.yaml` que esteja ao lado do `compose.yaml`. Um gateway real não tem esse arquivo.

```bash
sudo tee /opt/edgex/compose.override.yaml >/dev/null <<'EOF'
# LAB ONLY: Modbus simulator standing in for the NEC ion source.
services:
  modbus-sim:
    build: /caminho/para/edgex-platform/simulators/modbus-sim
    image: local/edgex/modbus-sim:lab
    container_name: modbus-sim
    hostname: modbus-sim
    networks: [edgex-network]
    restart: unless-stopped
  device-modbus:
    depends_on: [modbus-sim]
EOF
```

Troque `/caminho/para/edgex-platform` pelo caminho do seu checkout. Os comandos `tee` não imprimem nada quando dão certo. Confira com `ls -la /opt/edgex` e com `sudo docker compose config --services`, que deve listar `modbus-sim`. Antes do passo 5, construa o simulador, para o Compose não tentar baixá-lo:

```bash
cd /opt/edgex && sudo docker compose build modbus-sim
```

**Broker externo:** depois do passo 5, ligue um Mosquitto fora do compose do gateway, como um servidor da rede da empresa. Ele entra na rede do gateway só para o exportador encontrá-lo pelo nome:

```bash
docker run -d --name external-mqtt-broker --network edgex-gateway_edgex-network -p 127.0.0.1:1883:1883 eclipse-mosquitto:2.0.22 mosquitto -c /mosquitto-no-auth.conf
```

Até o broker existir, o log do `app-mqtt-export` mostra `no such host external-mqtt-broker` a cada 10 segundos. É esperado. Com o broker no ar, os dados aparecem no tópico `dat/proton/control-cabinet/NEC-IonSource-Profile/NEC-IonSource-01`, uma mensagem por segundo. Para ver os dados e testar o gateway, siga para [Usar um gateway ligado](USAR-O-GATEWAY.md).

**Para desligar tudo:**

```bash
docker rm -f external-mqtt-broker
```

```bash
cd /opt/edgex && sudo docker compose down
```

O `down` mantém o banco do EdgeX (volume `db-data`). Para apagar também o banco, use `down -v`.
