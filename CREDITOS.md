# Créditos

## teardownlab

**[teardownlab/intelbras-mca1002-reverse-engineering](https://github.com/teardownlab/intelbras-mca1002-reverse-engineering)** é o ponto de partida deste guia. Vieram de lá:

- a identificação do módulo Zigbee (Rexense REX3B21, EFR32MG21) e do módulo Wi-Fi (RE761-N4P, com o chip iComm SV32WB06);
- o mapa do conector J3 e a prova de que o SWD está aberto;
- a cópia do firmware Zigbee original, publicada sem as chaves, que permitiu estudar o protocolo sem mexer em um hub;
- o console do Wi-Fi no J1 e o aviso de que o log de partida mostra a senha da rede;
- a versão do OpenOCD que grava este chip (commit `ddb476b`) e a prova de que um NCP funciona no módulo;
- as medidas elétricas da placa e o estudo da configuração por Bluetooth, que este guia não repete.

Nenhum texto, foto ou binário dele foi copiado para cá. Onde este guia chega a uma conclusão diferente, é porque continuamos do ponto em que ele parou.

## Projetos usados

| Projeto | Para quê | Licença |
|---|---|---|
| [NabuCasa/silabs-firmware-builder](https://github.com/NabuCasa/silabs-firmware-builder) | firmware NCP do ZBT-1, baixado de lá na hora | Apache-2.0; o binário contém código da Silicon Labs |
| [raspberrypi/debugprobe](https://github.com/raspberrypi/debugprobe) | transforma a placa RP2040 em sonda SWD e serial | MIT |
| [OpenOCD](https://github.com/openocd-org/openocd) | lê e grava o chip Zigbee | GPL-2.0-or-later |
| [universal-silabs-flasher](https://github.com/NabuCasa/universal-silabs-flasher) | pergunta a versão ao NCP | GPL-3.0 |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io/) | usa o hub como coordenador | GPL-3.0 |
| SDK do SV32WB0x, da iComm, publicado pela Tuya | compila o `zbridge` | proprietária; não está neste repositório, e por isso o `zbridge` compilado também não |

O binário do `zbridge`, quando compilado, contém partes do SDK da iComm e das bibliotecas que ele usa: [FreeRTOS](https://www.freertos.org/), [lwIP](https://savannah.nongnu.org/projects/lwip/) e [littlefs](https://github.com/littlefs-project/littlefs).
