# edgex-fleet-config

Este repositório descreve a frota de gateways industriais: quais equipamentos cada gateway lê, como alcançá-los e qual versão do software ele roda. O software em si (drivers EdgeX, `edgex-config-sync`, exportadores) é construído no repositório `edgex-platform` e publicado como imagens no registry. Aqui fica só a configuração, e o script que a instala em cada gateway. Este repositório supõe que as imagens já existem.

## Organizado pela infraestrutura física

Cada gateway tem uma pasta em `sites/<planta>/<área>/<ipc>/`, onde `<ipc>` é o computador industrial. O repositório é, na prática, a infraestrutura física descrita como código:

```
sites/
└── dat/                      planta
    └── proton/               área
        └── control-cabinet/  computador industrial (gateway)
            ├── site.env      identidade do gateway
            ├── devices.yaml  equipamentos ligados a ele
            └── profiles/     profiles que só fazem sentido aqui
```

Fora de `sites/`, a pasta `profiles/` guarda o catálogo da frota. São os profiles de um **modelo** de instrumento (por exemplo, o controlador de vácuo MKS 937B), que qualquer gateway pode usar. Já o profile de um PLC depende do programa carregado naquele PLC específico, por isso ele fica na pasta do site.

## 1. O pacote de cada gateway

O gateway não recebe o repositório inteiro. O `scripts/deploy.sh` monta, na pasta `.rendered/<site>/`, um pacote só com o que aquele gateway precisa. Depois envia esse pacote por SSH (com `rsync`) para `/opt/edgex` no gateway. A pasta `.rendered/` não vai para o Git: cada execução a reconstrói a partir dos arquivos de origem.

**O que é igual para todos os gateways** (fica na raiz do repositório):

| Arquivo | Para que serve |
|---|---|
| `compose.yaml` | A lista de serviços que rodam no gateway. É uma cópia de `edgex-platform/stack/compose.yaml` da versão em uso. |
| `app-mqtt-export.yaml` | Configura o exportador MQTT, que envia cada leitura para o broker da empresa. Está sempre ligado. |
| `app-timescale-export.yaml` | Configura o exportador que grava as leituras num banco TimescaleDB. É opcional e hoje está desligado. |
| `rules.json` | Regras do eKuiper, um motor de regras que roda dentro do gateway e analisa os eventos à medida que chegam, com consultas parecidas com SQL (por exemplo, "avise quando esta leitura passar de um limite"). Hoje há uma regra de exemplo, criada parada. Também é opcional e está desligado. |
| `fleet.env` | Valores da frota toda: onde estão as imagens (registry), a versão da stack (`STACK_VERSION`) e quais serviços opcionais ligar (`COMPOSE_PROFILES`). |

**O que é só daquele gateway** (fica em `sites/<planta>/<área>/<ipc>/`):

| Arquivo | Para que serve |
|---|---|
| `site.env` | A **identidade** do gateway: `SITE_PLANT`, `SITE_AREA` e `SITE_IPC`. Ela diferencia os dados deste gateway dos dados dos outros fora dele. O Compose usa esses valores para montar o tópico MQTT (`dat/proton/control-cabinet/<profile>/<equipamento>`), para quem assina saber de onde veio cada leitura. Usa também para montar o ID de cliente no broker (`edgex-dat-proton-control-cabinet`): dois gateways com o mesmo ID se derrubariam do broker um ao outro. Por fim, preenche as colunas de planta, área e IPC no TimescaleDB. Sem esses valores, o Compose se recusa a subir. O lint só aceita essas três chaves aqui. |
| `devices.yaml` | Os equipamentos ligados ao gateway: nome, driver, profile, endereço de rede, o que ler e com que frequência. |
| `profiles/` | Os profiles específicos deste site. |

### Exemplo: o pacote de `dat/proton/control-cabinet`

Gerado com `scripts/deploy.sh --render-only dat/proton/control-cabinet`:

```
.rendered/dat/proton/control-cabinet/      → vira /opt/edgex no gateway
├── compose.yaml               ← compose.yaml (raiz)
├── app-mqtt-export.yaml       ← app-mqtt-export.yaml (raiz)
├── app-timescale-export.yaml  ← app-timescale-export.yaml (raiz)
├── rules.json                 ← rules.json (raiz)
├── .env                       ← fleet.env + site.env + REGISTRY
├── devices.yaml               ← sites/dat/proton/control-cabinet/devices.yaml
└── profiles/
    ├── mks-937b.yaml          ← profiles/ (catálogo da frota)
    ├── accelerator-plc.yaml   ← sites/dat/proton/control-cabinet/profiles/
    └── nec-ion-source.yaml    ← sites/dat/proton/control-cabinet/profiles/
```

O `.env` gerado (sem os comentários):

```dotenv
REGISTRY_HOST=gitregistry.cnpem.br
PLATFORM_REPO=edgex-platform
STACK_VERSION=1.0.0
COMPOSE_PROFILES=

SITE_PLANT=dat
SITE_AREA=proton
SITE_IPC=control-cabinet

REGISTRY=gitregistry.cnpem.br/<namespace>/edgex-platform
```

Ninguém escreve `REGISTRY` à mão: o `scripts/registry.sh` monta esse valor a partir do namespace do GitLab de onde este repositório foi clonado. `COMPOSE_PROFILES` vazio significa que só o núcleo roda, sem TimescaleDB e sem eKuiper.

O `devices.yaml` deste site liga três equipamentos, cada um a um driver e a um profile:

| Equipamento | Driver | Profile |
|---|---|---|
| `Accelerator-PLC-01` | `device-ethernetip` | `Accelerator-PLC-Profile` |
| `MKS-937B-01` | `device-ascii-stream` | `MKS-937B-Profile` |
| `NEC-IonSource-01` | `device-modbus` | `NEC-IonSource-Profile` |

## 2. O EdgeX sobe vazio, de propósito

No EdgeX, quem guarda o cadastro de profiles e equipamentos é o serviço `core-metadata` (os dados ficam no Postgres). Cada driver pergunta ao `core-metadata` quais equipamentos são dele.

Quando o Compose sobe, esse cadastro está vazio. O EdgeX não sabe que existe um PLC nem um controlador de vácuo. Os drivers até teriam uma forma própria de carregar profiles e equipamentos de uma pasta local, mas ela está desligada. O lugar é o `compose.yaml` da raiz deste repositório (cópia de `edgex-platform/stack/compose.yaml`), no bloco `x-device-env`:

```yaml
x-device-env: &device-env
  EDGEX_SECURITY_SECRET_STORE: "false"
  DEVICE_PROFILESDIR: ""   # vazio: não carrega profiles de pasta local
  DEVICE_DEVICESDIR: ""    # vazio: não carrega equipamentos de pasta local
```

Os três drivers (`device-modbus`, `device-ethernetip` e `device-ascii-stream`) incluem esse bloco no `environment` com `<<: *device-env`. Assim, os equipamentos só entram no EdgeX por um caminho, o `edgex-config-sync`, que valida antes de cadastrar e apaga o que saiu do arquivo.

## 3. O config-sync

O `edgex-config-sync` é um programa do `edgex-platform` (pasta `config-sync/`), publicado como imagem com a mesma `STACK_VERSION` dos drivers. Ele roda uma vez e termina; não fica ligado. Tem dois modos.

### `validate`: no seu computador, antes do deploy

Ele lê o `devices.yaml` e os profiles e confere se fazem sentido, sem falar com nenhum EdgeX. Alguns exemplos do que ele confere: o profile citado existe? O driver é um dos permitidos? O IP está dentro da rede OT? Um recurso Modbus tem tabela e endereço válidos? Uma tag de CompactLogix tem tipo suportado? As leituras automáticas (`autoEvents`) apontam só para recursos de leitura? O `scripts/lint_fleet.py` chama esse modo para cada site, então um erro aparece antes de chegar ao gateway.

### `sync`: no gateway, depois que os serviços sobem

```mermaid
flowchart TD
    A[1. Valida de novo, agora no gateway] -->|erro: sai sem mexer em nada| X[Falha]
    A --> B[2. Espera o core-metadata responder ao ping]
    B --> C[3. Envia os profiles citados no devices.yaml]
    C --> D[4. Espera cada driver citado se registrar no core-metadata]
    D --> E[5. Compara devices.yaml com o cadastro e cria, atualiza ou apaga]
    E --> OK[Termina com sucesso]
```

1. **Valida de novo, agora no gateway**, sobre os arquivos que de fato chegaram a `/opt/edgex`. Nesta etapa ele só confere os profiles que este gateway usa, para que um erro num profile de outro site não bloqueie este. Se algo falhar, ele sai sem mexer no EdgeX.

2. **Espera o `core-metadata` ficar pronto.** O `docker compose up -d` termina assim que os contêineres são criados, e não quando os programas dentro deles já aceitam pedidos. Por isso o config-sync envia ao `core-metadata` um `GET /api/v3/ping` a cada 2 segundos. Quando o `core-metadata` responde com sucesso (HTTP 2xx), ele está pronto para receber cadastros.

3. **Envia os profiles que este gateway usa.** "Usado" quer dizer citado no campo `profileName` de algum equipamento do `devices.yaml`. O config-sync junta esses nomes e acha cada profile na pasta `profiles/` pelo `name:` escrito dentro do arquivo, e não pelo nome do arquivo. Depois envia o arquivo ao `core-metadata` (`POST /api/v3/deviceprofile/uploadfile`). Se o `core-metadata` responder que já tem um profile com esse nome (HTTP 409), o config-sync reenvia como substituição (`PUT`). Assim, o profile no EdgeX sempre fica igual ao arquivo. Um profile que está na pasta, mas que nenhum equipamento cita, não é enviado.

4. **Espera os drivers se registrarem.** Ao iniciar, cada driver se apresenta ao `core-metadata` ("eu sou o `device-modbus`"). Contêiner criado não quer dizer driver registrado: isso leva alguns segundos e depende de o `core-metadata` já estar no ar. O `core-metadata` só aceita um equipamento se o driver dele já estiver registrado. Por isso, para cada driver citado em `serviceName`, o config-sync pergunta `GET /api/v3/deviceservice/name/<driver>` a cada 2 segundos, até a resposta dizer que ele existe.

5. **Deixa o cadastro de equipamentos igual ao arquivo.** De um lado está o `devices.yaml` em `/opt/edgex`; do outro, o que o `core-metadata` tem cadastrado. A comparação é pelo nome do equipamento:
   - Primeiro ele pede ao `core-metadata` todos os equipamentos com a etiqueta `fleet-managed`, que o próprio config-sync põe em tudo o que cadastra.
   - Equipamento do arquivo que **já existe** no `core-metadata` com esse nome: ele **atualiza** (`PATCH`) com tudo o que está no arquivo (driver, profile, endereço, etiquetas, leituras automáticas). Não compara antes; envia sempre, e o arquivo ganha.
   - Equipamento do arquivo que **não existe** no `core-metadata`: ele **cria** (`POST`), já habilitado.
   - Equipamento com `fleet-managed` que **não está mais no arquivo**: ele **apaga** (`DELETE`). Um equipamento cadastrado à mão, sem a etiqueta, não é tocado.

Os passos 2 a 5 têm 120 segundos no total (`WAIT_TIMEOUT_SECONDS`). Se o tempo estourar, o config-sync falha e o deploy para.

**O arquivo é a verdade.** O config-sync deixa o EdgeX igual ao `devices.yaml`. Rodá-lo de novo com o mesmo arquivo dá o mesmo resultado, ou seja, ele é **idempotente**. Há uma ressalva: como o passo 5 sempre reenvia a atualização, os drivers reiniciam as leituras automáticas de cada equipamento a cada execução. É um soluço curto; comparar antes de atualizar está registrado como melhoria na ADR-002 do `edgex-platform`.

### Em que ordem cada coisa acontece

O config-sync **não grava nada** em volume nem pede ao EdgeX para ler arquivos. Ele lê os arquivos e entrega o conteúdo ao `core-metadata` pela API HTTP:

1. O `rsync` grava o pacote no disco do gateway, em `/opt/edgex`.
2. `docker compose up -d` sobe os serviços de longa duração. O config-sync **não** sobe aqui: ele está no profile `sync` do Compose, que o `up` não ativa. O EdgeX está no ar, mas vazio.
3. `docker compose --profile sync run --rm --no-deps edgex-config-sync` cria o contêiner do config-sync. Só neste momento valem as montagens declaradas para ele no `compose.yaml`: `./devices.yaml:/config/devices.yaml:ro` e `./profiles:/profiles:ro`. São *bind mounts*: o contêiner enxerga os próprios arquivos de `/opt/edgex`, sem cópia e só para leitura (`:ro`). `--no-deps` evita mexer nos outros serviços, e `--rm` apaga o contêiner quando ele termina.
4. O config-sync lê os arquivos e envia o conteúdo ao `core-metadata`, que grava no Postgres.
5. O `core-metadata` avisa cada driver, pelo barramento de mensagens, sobre os equipamentos novos ou alterados. O driver passa a ler o equipamento conforme os `autoEvents`.
6. O `deploy.sh` confere se todos os serviços continuam de pé, sem reiniciar, por 15 segundos.

```mermaid
sequenceDiagram
    participant D as deploy.sh
    participant G as /opt/edgex (disco do gateway)
    participant C as Docker Compose
    participant M as core-metadata
    participant R as drivers
    participant S as config-sync

    D->>G: rsync do pacote
    D->>C: docker compose up -d
    C->>M: sobe (cadastro vazio)
    C->>R: sobem
    R->>M: "sou o device-modbus" (registro)
    D->>C: docker compose --profile sync run edgex-config-sync
    C->>S: cria o contêiner com devices.yaml e profiles/ montados (:ro)
    S->>G: lê devices.yaml e profiles/
    S->>M: ping (até responder)
    S->>M: envia os profiles usados
    S->>M: o driver X já está registrado? (até sim)
    S->>M: cria / atualiza / apaga equipamentos
    S-->>C: termina (contêiner removido)
    M->>R: avisa sobre os equipamentos
    R->>R: começa a ler os equipamentos
    D->>C: confere se tudo continua de pé (15 s)
```

Uma consequência prática: ninguém vigia o `devices.yaml`. Editar o arquivo no gateway não muda nada até o config-sync rodar de novo. O `deploy.sh` sempre roda o config-sync; numa execução local, o comando é `make sync`.

## 4. O contrato entre os dois repositórios

| O edgex-fleet-config entrega... | ...que o config-sync usa como |
|---|---|
| `devices.yaml` do site | a lista de equipamentos que deve existir no EdgeX |
| `profiles/` (frota + site) | a descrição de cada tipo de equipamento: o que ler e como |
| `.env` com `REGISTRY` e `STACK_VERSION` | qual imagem do config-sync (e dos drivers) baixar |
| tudo já validado pelo lint | garantia de que o `sync` no gateway não falha por erro de configuração |

As regras de validação ficam no `edgex-platform`, em `config-sync/validate.go`, ao lado dos drivers (ADR-002 em `edgex-platform/docs/adr/`). Quem sabe se um endereço Modbus ou uma tag de CompactLogix está certa é quem escreveu o driver, e a regra sai na mesma versão dele.

## Divisão de papéis

- **O `edgex-platform` fabrica as ferramentas:** drivers, exportadores e config-sync, todos na mesma versão.
- **O `edgex-fleet-config` diz onde e com o quê elas trabalham:** quais equipamentos estão em cada gateway.
- **O config-sync é a ponte:** lê a descrição deste repositório e a transforma em cadastro dentro do EdgeX.

## Comandos

Rode todos a partir da raiz do repositório.

| Para | Comando |
|---|---|
| Conferir o repositório inteiro (o mesmo lint da CI) | `python3 scripts/lint_fleet.py` |
| Ver o pacote que um gateway vai receber, sem SSH | `scripts/deploy.sh --render-only dat/proton/control-cabinet` |
| Rodar um site na sua máquina (lint, imagens, subir e sync) | `make run SITE=dat/proton/control-cabinet` |
| Perguntar ao `core-metadata` local quais equipamentos estão cadastrados | `make check` |
| Recadastrar depois de editar `devices.yaml` ou `profiles/` | `make render sync` |
| Parar o site local (mantém o banco; `make clean` apaga) | `make down` |
| Fazer o deploy em um gateway listado em `gateways.txt` | `scripts/deploy.sh dat/proton/control-cabinet` |
| Fazer o deploy em todos os gateways, na ordem do arquivo | `scripts/deploy.sh` |

`make run` precisa de Docker Compose 2.24 ou mais novo e de um checkout do `edgex-platform` em `../edgex-platform` (ou indique outro com `PLATFORM=...`). Sem `SITE`, o Make usa `dat/proton/control-cabinet`. Todos os sites usam os mesmos nomes de contêiner: pare um antes de subir outro. `make help` lista os outros alvos.

O deploy precisa de acesso SSH ao gateway, de `rsync` nas duas pontas e de Docker Compose 2.24+ e `iptables` no gateway. Três variáveis mudam o comportamento do `scripts/deploy.sh`:

| Variável | Efeito |
|---|---|
| `SSH_USER` | conta usada no SSH |
| `REMOTE_SUDO` | prefixo dos comandos remotos (padrão `sudo`; vazio para root) |
| `DEPLOY_DIR` | pasta de instalação no gateway (padrão `/opt/edgex`) |

Para incluir um gateway novo: crie a pasta em `sites/` com `site.env` e `devices.yaml`, e acrescente ao [gateways.txt](gateways.txt) uma linha com o caminho relativo a `sites/` e o host SSH.

## Para ir mais fundo

A [wiki em `docs/`](docs/README.md) detalha cada assunto: [visão geral](docs/VISAO-GERAL.md), [equipamentos e profiles](docs/EQUIPAMENTOS.md), [verificações do lint](docs/VERIFICACOES.md), [como funciona o deploy](docs/DEPLOY.md), [o deploy comando por comando](docs/DEPLOY-COMANDOS.md), [rodar um site localmente](docs/RODAR-LOCAL.md), [caminho dos dados e senhas](docs/DADOS.md) e [usar o gateway](docs/USAR-O-GATEWAY.md).
