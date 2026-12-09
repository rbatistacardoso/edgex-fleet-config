# Equipamentos e sites

Esta página explica como um equipamento passa a ser lido por um gateway: onde ele é cadastrado, o que é um profile e como se escolhe o que é lido sozinho. Volte à [página inicial](README.md) para os outros assuntos.

## Um site é um gateway

Cada gateway tem uma pasta em `sites/`, com o caminho `planta/área/nome`. Por exemplo, o gateway do armário de controle do acelerador de prótons é `sites/dat/proton/control-cabinet/`.

```mermaid
flowchart TD
    S["sites/dat/proton/control-cabinet/"] --> E["site.env: planta, área e nome (só isso)"]
    S --> D["devices.yaml: os equipamentos deste gateway"]
    S --> P["profiles/: dicionários que só este gateway usa"]
```

- `site.env` dá a identidade do gateway. Ela vira o começo do tópico MQTT e as colunas planta/área/gateway no banco. Só pode ter essas três linhas.
- `devices.yaml` lista os equipamentos.
- `profiles/` (opcional) guarda os profiles que pertencem a um equipamento só, como o de um CLP.

Para o deploy enxergar o gateway, ele também precisa de uma linha em `gateways.txt` com o endereço. Enquanto não tiver, a pasta existe mas nada é instalado. É o caso do `dat/proton/control-cabinet` hoje.

## O profile: o dicionário de um tipo de equipamento

O programa de comunicação não sabe nada sobre um equipamento específico. Quem diz "este equipamento tem um valor chamado `ReadInt0`, que fica no registrador 0 e só pode ser lido" é o **profile**.

Cada valor de um profile tem:
- um **nome** (como aparece nas leituras);
- **onde ele fica** no equipamento. Isso depende do tipo de comunicação: no Modbus é a tabela e o número do registrador; no EtherNet/IP é o nome da tag do CLP; nos instrumentos de texto é o comando enviado e como recortar a resposta;
- o **tipo** (número inteiro, número com vírgula, verdadeiro/falso, texto);
- se pode ser **lido (R), escrito (W) ou os dois (RW)**.

O profile também pode agrupar valores em **comandos**, para ler vários de uma vez. Por exemplo, `ion-source-inputs` lê os seis registradores de entrada da fonte de íons numa única pergunta.

### Dois lugares para profiles

```mermaid
flowchart LR
    subgraph frota["profiles/ (catálogo da frota)"]
        A["Instrumentos comprados, iguais em qualquer lugar: MKS 937A, 937B..."]
    end
    subgraph site["sites/(site)/profiles/"]
        B["Equipamentos únicos: o programa de um CLP, a fonte de íons"]
    end
    frota --> G["Vão para todos os gateways"]
    site --> H["Vão só para aquele gateway"]
```

- Um instrumento comprado tem sempre os mesmos valores, então o profile dele serve para qualquer gateway: fica em `profiles/`.
- Um CLP tem o "mapa" do programa que alguém escreveu para ele; outro CLP terá outro. Esse profile é de um equipamento só, então fica na pasta do site. Vale o mesmo para a fonte de íons.

O deploy junta as duas pastas. O lint garante que não haja dois profiles com o mesmo nome.

## O devices.yaml: a lista de equipamentos

Cada equipamento tem:
- um **nome** único;
- o **programa** que conversa com ele (`device-modbus`, `device-ethernetip` ou `device-ascii-stream`);
- o **profile** que descreve seus valores;
- o **endereço** (IP e porta, e outros detalhes do tipo de comunicação);
- as **leituras automáticas** (`autoEvents`).

A cada deploy, o `edgex-config-sync` deixa o cadastro do gateway igual a esta lista: cria os equipamentos novos, atualiza os que mudaram e apaga os que saíram do arquivo. Ele só apaga equipamentos marcados com a etiqueta `fleet-managed` (os gerenciados pelo `devices.yaml`), nunca um cadastrado à mão sob outro nome.

## Leituras automáticas e leituras sob demanda

Há duas formas de um valor ser lido:

```mermaid
flowchart LR
    subgraph auto["Leitura automática (autoEvent)"]
        T["A cada intervalo, sozinho"] --> BUS(("Barramento"))
        BUS --> OUT["MQTT, banco, regras"]
    end
    subgraph dem["Leitura sob demanda"]
        P["Alguém pede pela API"] --> R["A resposta volta só para quem pediu"]
    end
```

- O que está nos `autoEvents` é lido sozinho, no intervalo escolhido (por exemplo, a cada 1 segundo), e sai do gateway.
- Todo o resto fica disponível sob demanda: alguém pede, o gateway pergunta ao equipamento e devolve a resposta, sem enviar para fora.

Com `onChange: true`, o gateway continua lendo no intervalo programado. Para uma variável numérica, você pode definir quanto o valor precisa variar para o gateway publicar outro evento. Por exemplo, para ler a rotação a cada segundo e publicar quando ela variar mais de 5 RPM, a entrada em `autoEvents` seria:

```yaml
- sourceName: MotorSpeed
  interval: 1s
  onChange: true
  onChangeThreshold: 5
```

Se a primeira leitura for 1.000 RPM, ela é publicada. Leituras de 1.003 e 1.005 ainda ficam dentro da faixa. Com 1.006 RPM, o gateway publica e passa a usar 1.006 como referência. A mesma regra vale quando a rotação cai. Se você omitir o limite, qualquer variação numérica é suficiente.

O limite vale para as leituras numéricas daquele agendamento. Se a fonte for um comando que reúne várias variáveis, a mudança de uma delas pode publicar o grupo inteiro. Para definir faixas diferentes, agende os recursos separadamente. Para usar o campo em produção, a imagem de `edgex-config-sync` do gateway precisa aceitar `onChangeThreshold`.

### A regra mais importante: leitura automática nunca escreve

Um valor que pode ser **escrito** no equipamento (um setpoint, um comando como "abrir válvula") **nunca** entra nos `autoEvents`. Uma leitura automática deve apenas ler. Para acompanhar um setpoint, usa-se o valor de retorno dele (o "readback"), que é só de leitura.

O lint confere isso em todo `devices.yaml`: se um `autoEvent` apontar para algo que escreve, o deploy nem começa.

## Os equipamentos do acelerador de prótons (hoje)

| Equipamento | Programa | De onde veio o profile | O que falta |
|---|---|---|---|
| `Accelerator-PLC-01` | `device-ethernetip` | Convertido do IOC EPICS ether_ip | Endereço do CLP, tipos das tags, comandos de pulso |
| `NEC-IonSource-01` | `device-modbus` | Mapa de registradores do `st.cmd` do IOC Modbus | Nomes reais dos valores (arquivos `inputs.db`/`outputs.db`), endereço |
| `MKS-937A-01`, `MKS-937B-01` | `device-ascii-stream` | Manuais e IOC StreamDevice | Endereços, publicação da imagem com suporte a `SEMICOLON_FF` para o 937B |

A lista completa e atualizada de pendências está no [TODO.md](../TODO.md).

## Receitas

- **Equipamento novo de um tipo que já existe:** acrescente-o ao `devices.yaml` do site, rode o lint e faça o deploy.
- **Tipo de instrumento novo, comprado:** crie o profile em `profiles/` (o catálogo do `edgex-platform` pode servir de ponto de partida) e depois o equipamento.
- **CLP ou equipamento único:** crie o profile em `sites/(site)/profiles/` e depois o equipamento.
- **Gateway novo:** crie a pasta do site com `site.env` e `devices.yaml` e acrescente uma linha em `gateways.txt`.
