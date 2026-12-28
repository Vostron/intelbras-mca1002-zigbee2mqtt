# 1. Hardware

O MCA 1002 tem dois computadores na mesma placa. Um cuida do Wi-Fi, da nuvem, do som e dos LEDs. O outro é o rádio Zigbee. Eles conversam por uma serial de dois fios.

![Placa](../imagens/placa.jpg)

## Os dois chips

| | Wi-Fi | Zigbee |
|---|---|---|
| Módulo | RE761-N4P | Rexense REX3B21 (a etiqueta varia: REX3B215, REX3B21S) |
| Chip | iComm SV32WB06, Andes nds32 a 480 MHz | Silicon Labs EFR32MG21A020F512, Cortex-M33 |
| RAM | 512 KB | 64 KB |
| Flash | 4 MiB, em um chip SPI dentro do módulo | 512 KB, dentro do chip |
| Firmware original | programa da Dahua/IMOU sobre o SDK da iComm | EmberZNet 6.7.10 com comandos próprios da Rexense |
| Proteção | sem assinatura, sem secure boot | SWD aberto |
| Firmware novo | `zbridge` | NCP oficial do Home Assistant Connect ZBT-1, com 2 bytes trocados |

## J3: o conector do chip Zigbee

Fica embaixo da antena preta, com o nome `ZIGBEE_DEBUG`. O furo quadrado é o 1.

![J3](../imagens/j3-swd.jpg)

| Pino | Função | Uso |
|---|---|---|
| 1 | 3,3 V | não ligar |
| 2 | GND | GND da sonda, para os dois conectores |
| 3 | RESET | não é preciso |
| 4 | SWDIO | GP3 da sonda |
| 5 | SWCLK | GP2 da sonda |
| 6 | desconhecida | não ligar |

## J1: o console do chip Wi-Fi

Fica ao lado do módulo Wi-Fi, com o nome `WIFI_DEBUG`. O furo quadrado é o 1.

![J1](../imagens/j1-console.jpg)

| Pino | Função | Uso |
|---|---|---|
| 1 | RX do hub | GP4 da sonda, com 1 kΩ no meio |
| 2 | TX do hub | GP5 da sonda, com 1 kΩ no meio |
| 3 | GND | o mesmo do J3-2; um fio basta |
| 4 | 3,3 V, por um resistor | não ligar |

O console é de 3,3 V, 115200 8N1. O J2, ao lado, tem 3,3 V no pino 1 e função desconhecida no pino 2: não ligue nada nele.

## A serial entre os dois chips

| Sinal | Zigbee | Wi-Fi |
|---|---|---|
| Zigbee para Wi-Fi | PA5, pino 3 do REX3B21 | GPIO36, entrada da UART2 |
| Wi-Fi para Zigbee | PA6, pino 4 do REX3B21 | GPIO37, saída da UART2 |

115200 8N1, sem controle de fluxo. É por esses dois fios, que já existem na placa, que o Zigbee2MQTT vai falar com o rádio. No ZBT-1 os dois pinos do EFR32 são usados ao contrário: daí os 2 bytes trocados.

## Pinos do chip Wi-Fi

| GPIO | Função |
|---|---|
| 0 e 1 | console do J1 |
| 4 | botão principal, apertado em nível baixo |
| 5 | LED azul, aceso em nível alto |
| 6 | LED vermelho, aceso em nível alto |
| 14 | áudio, em PDM |
| 16 | liga o amplificador, em nível alto |
| 17 | botão de reset, apertado em nível baixo |
| 23 | reset do módulo Zigbee, ativo em nível baixo |
| 36 e 37 | serial do módulo Zigbee |

## Mapa da flash do chip Wi-Fi

| Endereço | O que é | O guia grava? |
|---|---|---|
| `0x000000` | bootloader do fabricante, 64 KiB | não |
| `0x010000` | aviso de atualização pendente | sim |
| `0x011000` | calibração do rádio | não |
| `0x012000` | MAC | não |
| `0x013000` | tabela de pinos | não |
| `0x014000` | opções do bootloader | não |
| `0x015000` | área do usuário, 48 KiB | não |
| `0x021000` | programa, 2 MiB | **sim** |
| `0x221000` | arquivos (littlefs), 1,87 MiB: configuração, sons e a última atualização | sim, arquivos próprios |

Calibração, MAC e pinos são únicos do seu aparelho e não podem ser refeitos. Por isso o `zbridge` nem inclui o código que escreveria neles: a compilação falha se ele aparecer.

## Mapa da flash do chip Zigbee

| Endereço | O que é | O guia grava? |
|---|---|---|
| `0x00000` | bootloader da Rexense, 16 KiB | não |
| `0x04000` | programa | **sim** |
| `0x76000` a `0x7DFFF` | rede e chaves (NVM3) | apaga, para o NCP começar limpo |

Próxima página: [Sonda e solda](02-sonda-e-solda.md)
