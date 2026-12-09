# Verificações automáticas (o lint)

Esta página explica o que o `scripts/lint_fleet.py` confere e por que cada verificação existe. Volte à [página inicial](README.md) para os outros assuntos.

## Para que serve

O lint lê o repositório inteiro e procura erros **antes** que eles cheguem a um gateway. Ele roda sozinho no começo de todo deploy, e também deve ser rodado à mão depois de qualquer mudança em sites, profiles ou `compose.yaml`:

```bash
python3 scripts/lint_fleet.py
```

Se encontrar um problema, ele para com uma mensagem `LINT ERROR` que diz o arquivo, a linha (quando faz sentido) e o motivo. Nesse caso o deploy nem começa.

```mermaid
flowchart LR
    M["Mudança no repositório"] --> L{"Lint"}
    L -- "erro" --> X["Corrige antes de qualquer gateway ser tocado"]
    L -- "ok" --> D["Deploy pode seguir"]
```

## O que ele confere

### Segurança da rede

O gateway está ligado à rede da planta e à da empresa, e não pode virar uma ponte entre elas.
- Nenhum programa pode abrir porta para fora do próprio gateway: toda porta publicada tem que ser `127.0.0.1` (só acessível de dentro dele).
- O banco e o barramento interno não podem publicar porta nenhuma.
- Nenhum programa pode rodar com privilégios especiais, usar a rede da máquina diretamente ou controlar o Docker.

### Versões fixas

Toda imagem precisa ter versão escrita (nunca `latest`) e nenhuma pode ser construída na hora. Assim, dois gateways com o mesmo repositório rodam exatamente os mesmos programas.

### Repositório sozinho

O `compose.yaml` não pode apontar para arquivos fora deste repositório (nada de `../`). O pacote que vai para o gateway tem que ser completo por si só.

### Sites e gateways

- Cada site tem `site.env` e `devices.yaml`, e o `site.env` tem exatamente planta, área e nome, escritos só com letras, números, ponto, hífen ou sublinhado (eles viram partes do tópico MQTT).
- Não pode haver arquivos "especiais" de um gateway só que mudem o comportamento escondido (como um `compose.override.yaml` dentro de um site).
- `gateways.txt` não pode repetir site nem endereço, e todo site listado precisa existir.
- `fleet.env` precisa dizer de onde vêm as imagens (`REGISTRY_HOST` e `PLATFORM_REPO`) e não pode escrever o caminho inteiro (`REGISTRY`), porque o namespace vem do GitLab, pelo `scripts/registry.sh`.
- `fleet.env` só pode ligar programas opcionais que existem (`timescale`, `rules`).

### Profiles e equipamentos

- Todo equipamento usa um profile que existe, e não há dois profiles com o mesmo nome.
- Num CLP EtherNet/IP, todo valor do profile diz qual tag do CLP ele lê.
- **Números escritos como número.** Em campos como `minimum`, `maximum` e `scale`, o EdgeX exige um número (`30`), não um texto (`"30"`). Com aspas, o cadastro recusa o profile inteiro e o deploy falha. Esse erro existiu de verdade no profile do CLP do acelerador e só apareceu num teste de ponta a ponta; desde então, o lint pega.
- **Endereço informado.** Se o profile marca o endereço do instrumento com `{address}` (como o do MKS 937B), o equipamento precisa dizer o seu `Address`. Sem ele, o programa de comunicação recusaria toda leitura.
- **Leitura automática só lê.** Todo `autoEvent` aponta para um valor ou comando que existe no profile e que é só de leitura. A explicação está em [EQUIPAMENTOS.md](EQUIPAMENTOS.md#a-regra-mais-importante-leitura-automática-nunca-escreve).

### Regras

O `rules.json` precisa ser um JSON válido, e cada regra dentro dele também (ela é um texto que contém outro JSON). O nome de cada regra precisa ser igual ao `id` dentro dela.

## O que o lint não confere

- Se os endereços dos equipamentos estão certos ou se eles estão ligados.
- Se o broker MQTT ou o banco TimescaleDB estão alcançáveis.
- Se o conteúdo de um profile corresponde ao equipamento real (por exemplo, se o registrador 3 é mesmo a corrente).
- Se a versão das imagens (`STACK_VERSION`) já tem os recursos que os profiles usam. Veja [a ordem certa](DEPLOY.md#quando-um-profile-depende-de-um-programa-novo).

Essas coisas só aparecem com o equipamento real ou num teste com simuladores ([RODAR-LOCAL.md](RODAR-LOCAL.md)).
