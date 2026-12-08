# Rodar um gateway na sua máquina

Esta página explica como subir, no seu computador, exatamente o que um gateway roda, para testar uma mudança antes do deploy. Volte à [página inicial](README.md) para os outros assuntos.

## A ideia

O `Makefile` da raiz faz no seu computador o mesmo que o deploy faz num gateway, menos as partes que só fazem sentido lá (conexão SSH e verificação do firewall).

```mermaid
flowchart LR
    L["make lint: confere o repositório"] --> I["make images: constrói os nossos programas a partir do edgex-platform"]
    I --> R["make render: monta o pacote do gateway"]
    R --> U["make up: liga tudo"]
    U --> S["activate.sh cadastra profiles e equipamentos"]
```

`make run` faz tudo isso em sequência. Na partida, `make up` executa o `activate.sh` do pacote, o mesmo script usado no gateway. Para repetir só o cadastro, use `make sync`.

## Antes de começar

- Docker com Docker Compose 2.24 ou superior.
- O repositório `edgex-platform` ao lado deste, na mesma pasta (é de onde vêm os programas feitos por nós). Se estiver em outro lugar, informe com `PLATFORM=caminho`.
- Nenhum outro stack EdgeX ligado na máquina: os containers têm os mesmos nomes que num gateway, então só um pode rodar de cada vez.

## Os comandos

```bash
make run
```

Sobe o gateway padrão (`dat/proton/control-cabinet`). Para outro:

```bash
make run SITE=plant-a/area-packaging/ipc-01
```

Para ligar também os programas opcionais (banco e regras), sem mexer no `fleet.env`:

```bash
make up PROFILES=rules,timescale
```

Para conferir quais equipamentos foram cadastrados e em que estado estão:

```bash
make check
```

Para acompanhar os logs de um programa:

```bash
make logs SERVICE=device-modbus
```

Depois de editar `devices.yaml` ou um profile, sem reiniciar tudo:

```bash
make render sync
```

Para desligar (`down` mantém o banco do EdgeX; `clean` apaga o banco e o pacote montado):

```bash
make down
```

```bash
make clean
```

`make help` lista todos os comandos.

## O que esperar

- Os equipamentos reais não estão na sua rede, então os programas de comunicação vão registrar erros de conexão no log. É normal: o stack em si está funcionando.
- As imagens são construídas a partir do `edgex-platform` **do jeito que ele está na sua máquina**, mesmo que ainda não tenha sido publicado. Elas recebem o mesmo nome e versão que o `compose.yaml` pede, então podem ser diferentes da versão publicada com aquele número.
- Senhas para teste local podem ficar num `secrets.env` na raiz deste repositório. Ele é ignorado pelo git e copiado para o pacote local.

## Testar com um equipamento de mentira

O `edgex-platform` tem simuladores (Modbus, EtherNet/IP, texto) que respondem como equipamentos reais. Para usá-los com um site daqui, aponte o endereço do equipamento para o simulador numa cópia do pacote montado, nunca no `devices.yaml` do repositório. Foi assim que a fonte de íons, o banco TimescaleDB e as regras foram testados de ponta a ponta (o roteiro está no [TODO.md](../TODO.md), na seção do teste local). Os ajustes exatos para a fonte de íons, com um broker MQTT local, estão em [O deploy, comando por comando](DEPLOY-COMANDOS.md#um-gateway-de-teste-com-simulador-e-broker-local).
