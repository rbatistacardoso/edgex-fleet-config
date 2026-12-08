# Visão geral

Esta página explica o que roda dentro de um gateway, o papel de cada programa e como os dois repositórios (`edgex-platform` e este) dividem o trabalho. Volte à [página inicial](README.md) para os outros assuntos.

## O gateway e as duas redes

O gateway fica entre a rede da planta, onde estão os equipamentos, e a rede da empresa, para onde os dados vão. Ele lê os equipamentos de um lado e entrega os dados do outro, mas **não deixa ninguém atravessar** de uma rede para a outra. O deploy se recusa a instalar num gateway sem essa barreira (veja [DEPLOY.md](DEPLOY.md)).

```mermaid
flowchart LR
    subgraph planta["Rede da planta"]
        PLC["CLP"]
        ION["Fonte de íons"]
        VAC["Medidores de vácuo"]
    end
    subgraph gw["Gateway"]
        E["EdgeX"]
    end
    subgraph empresa["Rede da empresa"]
        BR["Broker MQTT"]
        DB[("Banco TimescaleDB")]
    end
    PLC --> E
    ION --> E
    VAC --> E
    E --> BR
    E --> DB
```

## Os programas de um gateway

Todos são descritos em `compose.yaml` e são iguais em todos os gateways. O que muda de um gateway para outro é a lista de equipamentos e a identidade (o site).

```mermaid
flowchart TD
    subgraph com["Comunicação com os equipamentos"]
        MB["device-modbus"]
        EIP["device-ethernetip"]
        ASC["device-ascii-stream"]
    end
    subgraph nucleo["Núcleo do EdgeX"]
        MD["core-metadata: cadastro de equipamentos e profiles"]
        CMD["core-command: leituras e escritas sob demanda"]
        CD["core-data: persiste eventos e leituras quando habilitado"]
        KP["core-keeper: configuração de cada programa"]
        BUS(("Barramento interno (mqtt-broker)"))
        PG[("postgres: banco do próprio gateway")]
    end
    subgraph saida["Saída dos dados"]
        MQ["app-mqtt-export"]
        TS["app-timescale-export (opcional)"]
        RE["rules-engine (opcional)"]
    end
    CS["edgex-config-sync: cadastra profiles e equipamentos e termina"]
    com --> BUS
    BUS --> saida
    BUS --> CD
    CS --> MD
```

| Programa | O que faz |
|---|---|
| `device-modbus` | Conversa com equipamentos Modbus TCP, como a fonte de íons. É o programa oficial do EdgeX, sem alteração |
| `device-ethernetip` | Conversa com CLPs Allen-Bradley (EtherNet/IP). Feito por nós, no `edgex-platform` |
| `device-ascii-stream` | Conversa com instrumentos que falam por texto, como os medidores de vácuo MKS. Feito por nós |
| `core-metadata` | O cadastro: quais equipamentos existem, de que tipo são, como alcançá-los |
| `core-command` | Atende pedidos na hora ("leia agora", "escreva este valor") |
| `core-data` | Recebe os eventos do barramento e guarda o histórico local no banco quando habilitado |
| `core-keeper` | Guarda a configuração de cada programa |
| `mqtt-broker` | O barramento interno: os programas de comunicação publicam ali, os apps leem dali. Não sai do gateway |
| `postgres` | O banco do próprio gateway: cadastro, configuração e eventos guardados pelo store-and-forward |
| `edgex-config-sync` | Roda a cada deploy, cadastra os profiles e deixa a lista de equipamentos igual à do `devices.yaml`, e termina. Feito por nós |
| `app-mqtt-export` | Envia as leituras para o broker MQTT da empresa |
| `app-timescale-export` | Grava as leituras no banco TimescaleDB. Opcional, feito por nós |
| `rules-engine` | O serviço de regras (eKuiper). Opcional |

Os programas opcionais só ligam quando estão listados em `COMPOSE_PROFILES`, no `fleet.env`. Detalhes em [DADOS.md](DADOS.md).

## Dois repositórios, dois papéis

```mermaid
flowchart LR
    subgraph plat["edgex-platform: o software"]
        COD["Código dos programas feitos por nós"]
        REL["make release: publica as imagens com uma versão"]
    end
    REG[("Registry de imagens")]
    subgraph fleet["edgex-fleet-config: a configuração"]
        CMP["fleet.env (STACK_VERSION) + compose.yaml fixam as versões"]
        CFG["sites, profiles, envio de dados, regras"]
    end
    GW["Gateways"]
    COD --> REL --> REG
    REG --> GW
    CMP --> GW
    CFG --> GW
```

- O **edgex-platform** é onde se escreve e testa o software. Ele publica imagens com número de versão.
- Este repositório **não tem código de programa**: ele escolhe quais versões usar e descreve a configuração de cada gateway.
- Para atualizar um programa: publica-se uma versão nova no `edgex-platform` (`make release`) e importa-se o pacote aqui com `make import-stack VERSION=X.Y.Z`. O passo a passo está em [DEPLOY.md](DEPLOY.md#versões-das-imagens).

## Um princípio: o repositório é a verdade

Quase tudo o que um gateway faz vem deste repositório, e é reaplicado a cada deploy:
- a configuração de cada programa é regravada a cada partida (`-o`, explicado em [DEPLOY.md](DEPLOY.md));
- a lista de equipamentos é acertada para ficar igual ao `devices.yaml`;
- as regras são recarregadas do `rules.json` a cada partida.

Por isso, um ajuste feito à mão num gateway dura só até o próximo reinício. Mudanças permanentes se fazem aqui. A única exceção de propósito são as senhas, que nunca entram no repositório (`secrets.env`, veja [Configure where readings go](../README.md#configure-where-readings-go)).
