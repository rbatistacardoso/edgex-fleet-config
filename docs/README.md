# Wiki do edgex-fleet-config

Esta é a documentação "para gente" deste repositório: explica, em português e sem depender de conhecer o código, o que ele faz e como as peças se encaixam. Para a visão de conjunto (como o pacote de cada gateway é montado e o que o config-sync faz com ele) e a tabela de comandos, comece pelo [README](../README.md) na raiz.

## Em uma frase

Este repositório descreve **o que roda em cada gateway da frota**: quais programas, em que versão, quais equipamentos cada gateway lê e para onde os dados vão. Um script copia essa descrição para os gateways (o deploy).

## Por onde começar

| Página | Para quem quer saber... |
|---|---|
| [Visão geral](VISAO-GERAL.md) | o que é um gateway, quais programas rodam nele e como este repositório se relaciona com o `edgex-platform` |
| [Equipamentos e sites](EQUIPAMENTOS.md) | como um equipamento é cadastrado: sites, `devices.yaml`, profiles e leituras automáticas |
| [Para onde vão os dados](DADOS.md) | MQTT, banco TimescaleDB, store-and-forward e o serviço de regras |
| [Como funciona o deploy](DEPLOY.md) | o que acontece quando os arquivos vão para um gateway e o que cada verificação garante |
| [O deploy, comando por comando](DEPLOY-COMANDOS.md) | cada passo do deploy com o comando equivalente à mão, e como montar um gateway de teste com simulador e broker local |
| [Usar um gateway ligado](USAR-O-GATEWAY.md) | ler um equipamento na hora pela API, ver os dados no broker, o que acontece quando o broker cai e como testar regras |
| [Rodar na sua máquina](RODAR-LOCAL.md) | como subir o stack de um gateway no seu computador com `make` |
| [Verificações automáticas](VERIFICACOES.md) | o que o lint confere antes de qualquer deploy, e por quê |

Quando os dados de um equipamento não chegam, o roteiro de diagnóstico fica no outro repositório: `edgex-platform/docs/DIAGNOSTICO.md`.

## Palavras que aparecem em todas as páginas

- **Gateway:** o computador industrial instalado na planta. Ele está ligado a duas redes: a dos equipamentos (rede da planta) e a da empresa.
- **EdgeX:** o conjunto de programas de código aberto que roda no gateway. Ele conversa com os equipamentos, organiza as leituras e as envia para fora.
- **Container:** cada programa do EdgeX roda numa "caixa" isolada. O Docker liga, desliga e reinicia essas caixas.
- **Imagem:** o "molde" de onde um container é criado, com nome e versão, por exemplo `device-modbus:4.0.2`.
- **Site:** a identidade de um gateway neste repositório: planta, área e nome (por exemplo `dat/proton/control-cabinet`).
- **Equipamento (device):** cada coisa que o gateway lê: um CLP, uma fonte de íons, um medidor de vácuo.
- **Profile:** o "dicionário" de um tipo de equipamento: quais valores ele tem, onde cada um fica e se pode ser escrito.
- **Leitura automática (autoEvent):** um valor que o gateway lê sozinho, de tempos em tempos, e envia para fora.

## O mapa do repositório

```mermaid
flowchart TD
    R["edgex-fleet-config"] --> C["compose.yaml: quais programas rodam, e em que versão"]
    R --> A["app-*.yaml e rules.json: configuração do envio de dados e das regras"]
    R --> F["fleet.env: valores da frota inteira"]
    R --> P["profiles/: dicionários de instrumentos comprados"]
    R --> S["sites/: um gateway por pasta (equipamentos e identidade)"]
    R --> G["gateways.txt: quais gateways existem e seus endereços"]
    R --> SC["scripts/: deploy e lint"]
    R --> M["Makefile: rodar um gateway na sua máquina"]
    R --> D["docs/: esta wiki"]
```

O que ainda falta decidir ou preencher está no [TODO.md](../TODO.md).
