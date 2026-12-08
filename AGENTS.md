# Como escrever a documentação

Escreva para quem está chegando ao projeto. Comece pela pergunta que trouxe a pessoa até o documento. Se ela abriu o README, por exemplo, a primeira coisa que precisa entender é o que o gateway faz pelos equipamentos da planta.

Apresente cada termo técnico quando ele ajudar a explicar algo concreto. Use os nomes que a pessoa vai encontrar no código e mostre como as peças trabalham juntas. Um exemplo de uma construção ruim (como estava antes no README.md): "Declarative production topology and per-gateway physical configuration for the EdgeX Foundry v4 dual-homed IoT gateway fleet, plus an SSH deploy script." Uma pessoa que nunca viu o repositório, vai direto no readme e vai encontrar essa frase, que não vai dar direcionamento nenhum, tampouco explicar do que se trata. Segue a primeira seção do repositório edgex-platform (que funciona em tandem com este), e cujo texto foi revisado e está muito bom:

"This repository contains the software that runs on an industrial gateway, the computer that connects to equipment on the plant network. The gateway uses EdgeX Foundry to read measurements and send commands to that equipment. It can publish readings over MQTT so other applications can use them.

For example, suppose you want to read the pressure on channel 1 of an MKS 937A vacuum gauge controller. EdgeX calls that reading Channel1Pressure, but the instrument expects the text command P1. The device profile for the MKS 937A connects those two names and describes how to interpret the reply. A driver (called a device service in EdgeX) uses the profile to send the command over TCP and return the reading. The same driver can talk to another ASCII instrument if you give it a profile with the commands that instrument understands."

Prefira frases diretas, com sujeito e verbo. Se um parágrafo parecer uma lista de componentes, releia e pergunte o que cada um faz e como sua ação afeta o próximo. Em procedimentos, explique por que a pessoa executaria um comando e o que deve observar depois.

Ao revisar um documento, preserve o idioma e os detalhes técnicos. Aplique o mesmo cuidado aos textos em português e em inglês.

Para as regras operacionais deste repositório (`autoEvents` somente leitura, `lint_fleet.py`, `TODO.md` e `docs/DEPLOY.md`), consulte também [CLAUDE.md](CLAUDE.md).