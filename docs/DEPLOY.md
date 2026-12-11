# Como funciona o deploy

Este guia explica, sem entrar no código, o que acontece quando você roda `scripts/deploy.sh`: o que cada gateway recebe, em que ordem as coisas acontecem e o que cada verificação garante. Para os comandos, veja o [README](../README.md); para o comando equivalente a cada passo, [O deploy, comando por comando](DEPLOY-COMANDOS.md). Volte à [página inicial](README.md) para os outros assuntos.

Palavras que aparecem bastante:
- **Gateway:** o computador industrial instalado na planta, que conversa com os equipamentos de um lado e com a rede da empresa do outro.
- **Container:** cada programa do EdgeX roda numa "caixa" isolada. O Docker liga, desliga e reinicia essas caixas.
- **Imagem:** o "molde" de onde um container é criado. Tem nome e versão, por exemplo `device-ascii-stream:1.0.0`.

## O que cada gateway recebe

O deploy monta um pacote para cada gateway, juntando peças de lugares diferentes do repositório. No gateway, tudo fica na pasta `/opt/edgex`.

```mermaid
flowchart LR
    subgraph repo["Repositório (edgex-fleet-config)"]
        C["compose.yaml"]
        A["app-mqtt-export.yaml"]
        T["app-timescale-export.yaml"]
        RU["rules.json"]
        F["fleet.env"]
        S["sites/(site)/site.env"]
        D["sites/(site)/devices.yaml"]
        P1["profiles/ (catálogo da frota)"]
        P2["sites/(site)/profiles/ (só deste gateway)"]
    end
    subgraph gw["Gateway: /opt/edgex"]
        GC["compose.yaml"]
        GA["app-mqtt-export.yaml"]
        GT["app-timescale-export.yaml"]
        GR["rules.json"]
        GE[".env"]
        GD["devices.yaml"]
        GP["profiles/"]
    end
    C --> GC
    A --> GA
    T --> GT
    RU --> GR
    F --> GE
    S --> GE
    D --> GD
    P1 --> GP
    P2 --> GP
```

- `compose.yaml` diz quais programas rodam e em que versão. É igual em todos os gateways.
- `app-mqtt-export.yaml` diz para onde os dados são enviados. Também é igual em todos.
- `app-timescale-export.yaml` e `rules.json` configuram os dois programas opcionais (gravação no banco TimescaleDB e regras). Vão para todos os gateways, mas só são usados se o programa estiver ligado em `fleet.env`. Veja [DADOS.md](DADOS.md).
- `.env` junta o que vale para a frota inteira (`fleet.env`) com a identidade do gateway (`site.env`: planta, área e nome).
- `devices.yaml` lista os equipamentos daquele gateway.
- `profiles/` junta os profiles do catálogo da frota com os profiles exclusivos daquele gateway (por exemplo, o de um CLP).

Senhas não estão no repositório. Quando um programa precisa de uma (o banco TimescaleDB, por exemplo), ela fica num arquivo `secrets.env` criado à mão no próprio gateway, ao lado do `compose.yaml`. O deploy nunca copia nem apaga esse arquivo.

## O deploy passo a passo

Os gateways são atualizados **um de cada vez**, na ordem de `gateways.txt`. Se algo falhar em um gateway, o deploy para ali e os gateways seguintes não são tocados. Assim, um erro atinge no máximo um gateway.

```mermaid
flowchart TD
    L[Confere o repositório inteiro com o lint] --> R["Monta o pacote do gateway em .rendered/"]
    R --> PF{O firewall do gateway bloqueia a passagem entre a rede da empresa e a rede da planta?}
    PF -- não --> X[Para tudo]
    PF -- sim --> CP["Copia o pacote para /opt/edgex"]
    CP --> UP[Liga ou atualiza os programas]
    UP --> CS{O config-sync cadastrou profiles e equipamentos sem erro?}
    CS -- não --> X
    CS -- sim --> ST{Todos os programas continuam de pé por 15 segundos?}
    ST -- não --> X
    ST -- sim --> OK[Gateway pronto; passa para o próximo]
```

1. **Lint.** Antes de tocar em qualquer gateway, o script confere o repositório: portas, arquivos dos sites, profiles e a regra de que um autoEvent só pode ler, nunca escrever no equipamento.
2. **Montagem.** O pacote é montado na sua máquina, em `.rendered/<site>/`. Com `--render-only` o deploy para aqui, e você pode olhar exatamente o que iria para o gateway.
3. **Firewall.** O gateway está ligado a duas redes. O script se recusa a continuar se não houver uma regra de bloqueio impedindo que alguém use o gateway como ponte entre elas.
4. **Cópia.** O pacote é copiado. Um profile apagado do repositório também some da pasta `profiles/` do gateway.
5. **Partida.** Os programas são ligados ou atualizados. Em seguida o **config-sync** roda de novo: é um programa que roda uma vez e termina, e que cadastra os profiles e acerta a lista de equipamentos para ficar igual ao `devices.yaml` (cria os novos, atualiza os existentes e apaga os que saíram do arquivo). Se o serviço de regras estiver ligado, ele também é recriado, porque só lê `rules.json` ao iniciar.
6. **Verificações de saúde**, explicadas abaixo.

## O que cada verificação garante

### 1. O config-sync terminou sem erro

Quando o config-sync termina bem, já sabemos várias coisas de uma vez, porque ele só chega ao fim se todas aconteceram:
- o **core-metadata** (o "cadastro" do EdgeX, onde ficam profiles e equipamentos) está respondendo, porque o config-sync espera por ele antes de começar;
- todos os profiles foram aceitos;
- cada programa de comunicação usado no `devices.yaml` (Modbus, EtherNet/IP, ASCII) está ligado, responde e terminou de carregar os profiles. O config-sync só cadastra equipamentos depois disso, porque um driver que recebe um equipamento novo antes de carregar os profiles cai e o Docker o reinicia (veja o `TODO.md` do `edgex-platform`, item de 2026-12-10);
- a lista de equipamentos ficou igual à do `devices.yaml`.

O deploy espera até 160 segundos. O config-sync desiste sozinho aos 120 segundos e explica o motivo no log. A espera do deploy é maior de propósito, para que quem relata o problema seja sempre o config-sync, com a mensagem mais clara.

**Por que saiu a verificação de "ping" no core-metadata.** Antes, depois do config-sync, o deploy ainda perguntava ao core-metadata "você está vivo?". Mas o config-sync acabou de conversar com ele: perguntar de novo logo em seguida não prova nada que já não soubéssemos. Era uma verificação que nunca poderia pegar um problema novo, então foi trocada por uma que pega.

### 2. Todos os programas continuam de pé

O Docker está configurado para reiniciar sozinho qualquer programa que caia. Isso é bom no dia a dia, mas esconde um problema: um programa com a configuração errada pode cair e voltar a cada poucos segundos, e numa olhada rápida ele parece "ligado".

Por isso o deploy tira duas fotos, com 15 segundos de intervalo, e compara o contador de reinícios de cada programa:

```mermaid
sequenceDiagram
    participant D as Deploy
    participant G as Gateway
    D->>G: Foto 1: estado e nº de reinícios de cada programa
    Note over D,G: espera 15 segundos
    D->>G: Foto 2: estado e nº de reinícios de cada programa
    D->>D: Algum programa parado ou com mais reinícios na foto 2?
    alt sim
        D-->>D: Mostra o log desse programa e para o deploy
    else não
        D-->>D: Gateway pronto
    end
```

O deploy também verifica que o programa único `edgex-core-common-config-bootstrapper` terminou com código `0`, que containers com healthcheck (como o `postgres`) estão `healthy` e recria os exportadores (`app-mqtt-export`, `app-timescale-export` quando ativo) e o `rules-engine` (quando ativo) para que edições nos arquivos montados entrem em vigor. O `edgex-config-sync` roda de forma síncrona no profile `sync` (`docker compose --profile sync run --rm --no-deps edgex-config-sync`), evitando encerrá-lo no meio da execução.

### O que as verificações não garantem

- Que os equipamentos estão respondendo. Um instrumento desligado não reprova o deploy; ele aparece como erro de leitura no log do programa de comunicação.
- Que os dados estão chegando ao broker MQTT da empresa.

Para esses casos, use o guia de diagnóstico do `edgex-platform` (`docs/DIAGNOSTICO.md`).

## Por que os programas iniciam com `-o`

O EdgeX guarda a configuração de cada programa num lugar central, o **core-keeper**, que grava tudo no banco de dados do gateway. Na primeira vez que um programa liga, ele copia para lá a configuração que vem dentro da sua imagem. Nas vezes seguintes, **ele lê do core-keeper e ignora a da imagem**.

Isso cria uma armadilha na atualização: se uma versão nova da imagem traz uma configuração diferente, os gateways que já rodaram a versão anterior continuam usando a configuração antiga, sem nenhum aviso.

```mermaid
flowchart LR
    subgraph sem["Sem -o"]
        I1[Imagem nova] -. "configuração nova ignorada" .-> K1[(core-keeper com a configuração antiga)]
        K1 --> S1[Programa usa a antiga]
    end
    subgraph com["Com -o"]
        I2[Imagem nova] -- "sobrescreve a cada partida" --> K2[(core-keeper)]
        K2 --> S2[Programa usa a da imagem]
    end
```

Com `-o`, cada partida sobrescreve o core-keeper com a configuração da imagem. Assim, o que está no repositório e na imagem é sempre o que vale. A consequência, desejada: um ajuste feito à mão no gateway pela API (por exemplo, aumentar o nível de log) dura só até o próximo reinício. Mudanças permanentes se fazem no repositório.

Usam `-o` os três programas de comunicação (Modbus, EtherNet/IP e ASCII), o `app-mqtt-export` e o `app-timescale-export`. O serviço de regras segue a mesma ideia de outro jeito: a cada partida ele começa vazio e carrega `rules.json`.

## Versões das imagens

Cada imagem tem um nome e uma versão, como `device-ascii-stream:1.0.0`. A regra é: **uma versão publicada nunca é reconstruída**. Se o programa mudou, ele ganha um número novo.

O motivo é prático. O deploy pede ao gateway para baixar uma imagem só se ainda não tiver uma com aquele nome e versão (`--pull missing`). Se a `1.0.0` fosse reconstruída com código novo, os gateways que já têm a `1.0.0` antiga nunca baixariam a nova, e a frota ficaria com programas diferentes sob o mesmo número, sem ninguém perceber.

As imagens vêm do registry do projeto `edgex-platform` no GitLab, por exemplo `gitregistry.cnpem.br/<namespace>/edgex-platform/device-ascii-stream:1.0.0`. O `fleet.env` não escreve esse caminho inteiro: ele guarda o servidor (`REGISTRY_HOST`) e o nome do projeto (`PLATFORM_REPO`), e o [scripts/registry.sh](../scripts/registry.sh) completa com o namespace deste repositório no GitLab, lido do remote `origin`. Os dois repositórios ficam no mesmo namespace; se ele mudar (de uma conta pessoal para um grupo, por exemplo), o caminho acompanha sem editar nada. O deploy grava o resultado como `REGISTRY` no `.env` do gateway. Para usar outro caminho uma vez, defina `REGISTRY=...` antes do comando.

Para atualizar:

```mermaid
flowchart LR
    A["edgex-platform: ajusta version em stack/manifest.yaml e roda make release"] --> B[Imagens novas publicadas no registry]
    B --> C["edgex-fleet-config: atualiza STACK_VERSION no fleet.env"]
    C --> D[Deploy em um gateway primeiro]
    D --> E[Deploy no resto da frota]
```

Se a versão nova mudou algum arquivo de `edgex-platform/stack/` (`compose.yaml`, configuração dos exportadores, `rules.json`), copie esses arquivos para a raiz deste repositório no mesmo commit que muda o `STACK_VERSION`.

### Quando um profile depende de um programa novo

Às vezes um profile usa um recurso que só existe numa versão nova de um programa de comunicação. Exemplo real: o profile do MKS 937B escreve `@{address}PRZ?`, e só o `device-ascii-stream` com suporte a `Address` sabe trocar `{address}` pelo endereço do aparelho (`@002PRZ?`). Uma versão antiga do programa não conhece `{address}` e mandaria o texto `@{address}PRZ?` do jeito que está, direto no fio do equipamento.

Por isso a ordem é sempre esta:

```mermaid
flowchart LR
    A["1. edgex-platform: make release<br/>com o programa novo"] --> B["2. fleet.env: STACK_VERSION<br/>aponta para essa versão"]
    B --> C["3. profiles/ e devices.yaml<br/>passam a usar o recurso novo"]
    C --> D[4. Deploy]
```

- **Nunca** coloque o profile novo num deploy que ainda usa a versão antiga das imagens.
- Os passos 2 e 3 podem ir no mesmo deploy: o gateway baixa as imagens novas antes de o `edgex-config-sync` cadastrar os profiles.
- O lint confere que todo equipamento com profile que usa `{address}` informa o seu `Address`. Ele **não** sabe que versão de cada programa traz cada recurso: essa ordem é responsabilidade de quem faz a mudança. Anote no `TODO.md` qual versão o profile exige.

## Profiles: catálogo e produção

Existem profiles nos dois repositórios, com papéis diferentes:

```mermaid
flowchart LR
    subgraph plat["edgex-platform"]
        CAT["Catálogo de profiles de fabricantes (modelos para quem usa os programas de comunicação)"]
    end
    subgraph fleet["edgex-fleet-config"]
        FP["profiles/: instrumentos usados na frota"]
        SP["sites/(site)/profiles/: CLPs, um profile por equipamento"]
    end
    CAT -. "copiado e adaptado quando for útil" .-> FP
    FP --> G[Gateways]
    SP --> G
```

- O **catálogo** do `edgex-platform` é um ponto de partida para qualquer pessoa. Ele não vai para produção.
- O que vai para os gateways são **só os profiles deste repositório**. Eles podem ser diferentes do catálogo de propósito; os dois não precisam ficar iguais.
- O profile de um **CLP** descreve o programa daquele CLP específico, então existe só aqui, na pasta do site.
- Um profile apagado do repositório some da pasta do gateway, mas continua no cadastro do EdgeX. Isso não atrapalha: nenhum equipamento o usa.
