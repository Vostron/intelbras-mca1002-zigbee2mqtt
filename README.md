# Intelbras MCA 1002 como coordenador Zigbee de rede

Transforme o hub Zigbee da Intelbras em um rádio Zigbee local para o **Zigbee2MQTT** e o **Home Assistant**, pelo Wi-Fi, sem nuvem e sem o app Mibo. Nenhuma trilha é cortada, nenhum componente sai da placa e o firmware original pode voltar.

> **Estado:** em uso em um hub de verdade, com o `zbridge` 0.5.1, o Zigbee2MQTT 2.14.4 e o Home Assistant. Ninguém ainda repetiu em outro aparelho: veja [o que falta provar](docs/10-problemas-conhecidos.md).

<p align="center"><img src="imagens/ligacoes.png" width="560" alt="Como as partes se ligam: os aparelhos falam Zigbee com o chip Zigbee do hub; ele conversa pela serial da placa com o chip Wi-Fi; o chip Wi-Fi atende o Zigbee2MQTT na porta TCP 6638 e o Home Assistant por HTTP na 9638; o Zigbee2MQTT e o Home Assistant se falam por MQTT"></p>

![Placa do MCA 1002 com os pontos usados](imagens/placa.jpg)

## Baseado no trabalho do teardownlab

Este guia **nasceu do [intelbras-mca1002-reverse-engineering](https://github.com/teardownlab/intelbras-mca1002-reverse-engineering), do [teardownlab](https://github.com/teardownlab)**, e é uma evolução dele. Foi o teardownlab quem abriu o caminho: identificou os dois chips, mapeou o conector J3, leu e publicou o firmware Zigbee, achou o console do Wi-Fi e gravou o primeiro NCP neste módulo. Sem isso, nada do que está aqui existiria. Leia o repositório dele também: as medidas elétricas da placa e a parte de Bluetooth só estão lá.

| Etapa | teardownlab | Este guia |
|---|---|---|
| Chips, J3 e SWD | identificados e mapeados | usados como estão |
| Firmware Zigbee original | extraído e publicado, sem as chaves | protocolo da serial decifrado |
| NCP no chip Zigbee | gravado e respondendo, com adaptador USB | o firmware oficial do ZBT-1, com 2 bytes trocados, pela serial da própria placa |
| Firmware do chip Wi-Fi | log lido pelo J1 | extraído inteiro, mapeado e **substituído** |
| Como o Home Assistant fala com o hub | USB | rede Wi-Fi, com o hub fechado e só na tomada |
| Sirene, LEDs e botões | descritos | funcionando pelo Home Assistant |
| Volta ao original | cópia do chip Zigbee | cópia dos dois chips, volta automática e console de emergência |

A lista completa está em [CREDITOS.md](CREDITOS.md).

## O que você ganha

- Um coordenador `ember` em `tcp://IP_DO_HUB:6638`, para o Zigbee2MQTT.
- A sirene, os LEDs e o modo silencioso como entidades no Home Assistant, com os sons originais do hub.
- Métricas no formato do Prometheus.
- Tudo local: o hub deixa de falar com a nuvem.

## O que você perde

- O app Mibo deixa de ver o hub. Os aparelhos precisam ser pareados de novo, no Zigbee2MQTT.
- Fechaduras e sensores passam a depender do suporte do Zigbee2MQTT. Para a fechadura MFR 7000 há um complemento em [extras/mfr-7000](extras/mfr-7000/).
- A garantia.

## Leia antes de começar

1. **Você pode inutilizar o hub.** Cada gravação tem um caminho de volta descrito, mas ninguém se responsabiliza pelo seu aparelho além de você.
2. **Só foi feito em um hub.** O programa `confere_copia.py` compara o seu com ele antes de qualquer gravação. Se ele disser que o seu é diferente, pare.
3. **O Zigbee2MQTT [não recomenda](https://www.zigbee2mqtt.io/advanced/remote-adapter/connect_to_a_remote_adapter.html) coordenador por Wi-Fi.** Funciona, mas o rádio depende da qualidade do sinal onde o hub fica. Para uma casa grande ou crítica, prefira um adaptador USB ou de rede cabeada.
4. **A porta 6638 não tem senha.** O protocolo serial do Zigbee não prevê isso. A proteção é a lista de IPs do `zbridge` e o seu firewall.
5. **As cópias da flash têm a senha do seu Wi-Fi e as chaves da sua rede Zigbee.** Nunca publique uma cópia, um `zbridge_ota.bin` ou o texto cru do console.

## Material

| Item | Observação |
|---|---|
| Hub MCA 1002 | com a fonte dele |
| Placa com RP2040 | usamos uma **YD-RP2040**, do formato do Raspberry Pi Pico. O Pico comum tem os mesmos pinos |
| 2 resistores de 1 kΩ | protegem o console do Wi-Fi |
| 5 fios finos e ferro de solda de ponta fina | os furos do J1 e do J3 são pequenos |
| Computador com Linux | usamos o Ubuntu 24.04. As ferramentas da serial só rodam no Linux |
| Nobreak | recomendado para o hub e o computador durante as gravações |

## Passo a passo

| | Página | Grava algo? |
|---|---|---|
| 1 | [Hardware: chips, conectores e pinos](docs/01-hardware.md) | não |
| 2 | [Sonda e solda](docs/02-sonda-e-solda.md) | só na YD-RP2040 |
| 3 | [Cópia dos dois firmwares originais](docs/03-backup.md) | não |
| 4 | [Firmware do chip Wi-Fi: zbridge](docs/04-firmware-wifi.md) | **sim** |
| 5 | [Firmware do chip Zigbee: NCP](docs/05-firmware-zigbee.md) | **sim** |
| 6 | [Zigbee2MQTT e Home Assistant](docs/06-zigbee2mqtt.md) | não |
| 7 | [Voltar ao original](docs/07-voltar-ao-original.md) | **sim** |

Para quem quer entender ou continuar o trabalho:

- [Como descobrimos](docs/08-como-descobrimos.md)
- [Protocolo da serial entre os dois chips](docs/09-protocolo-uart-rexense.md)
- [Problemas conhecidos e o que falta provar](docs/10-problemas-conhecidos.md)
- [Código do zbridge](firmware/zbridge/) e [emulador do SV32WB06](firmware/emulador/)

## Pastas

| Pasta | O que tem |
|---|---|
| `ferramentas/` | cópia da flash, montagem do pacote, instalação e volta. Python 3 puro; só os sons do hub pedem o `ffmpeg` |
| `firmware/zbridge/` | firmware do chip Wi-Fi: código, compilação e testes |
| `firmware/ncp/` | prepara o firmware do chip Zigbee a partir do oficial |
| `firmware/emulador/` | roda o `zbridge` no computador antes de gravar |
| `extras/` | pacote do Home Assistant e suporte à fechadura MFR 7000 |

## Aviso legal

Projeto independente, sem ligação com Intelbras, Dahua, Rexense, iComm, Silicon Labs, Tuya ou Nabu Casa. As marcas são dos donos. Nenhum firmware compilado é distribuído aqui: o original sai do seu próprio hub e volta para ele, e o `zbridge` é compilado por você.

O código e os textos deste repositório estão sob a [licença MIT](LICENSE). Os projetos de terceiros têm as licenças deles, listadas em [CREDITOS.md](CREDITOS.md).
