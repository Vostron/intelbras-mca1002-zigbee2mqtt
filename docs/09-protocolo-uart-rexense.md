# Protocolo da serial entre os dois chips

Como o firmware original do chip Zigbee (Rexense, `REXENSE_HA_COO_Stk6710_MG215_1.7.3`) fala com o chip Wi-Fi. **Não é preciso para instalar nada:** o NCP substitui este protocolo por EZSP. Fica como referência para quem quiser usar o firmware original com outro programa.

Veio da análise do [binário publicado pelo teardownlab](https://github.com/teardownlab/intelbras-mca1002-reverse-engineering/tree/main/firmware) e foi conferido com o tráfego de um hub ligado. O que não foi conferido está marcado como *inferido*.

## Mapa do firmware

| Região | Conteúdo |
|---|---|
| `0x00000` a `0x03FFF` | Gecko Bootloader (`Rexense boot4.0.0`) |
| `0x04000` a `0x3797F` | aplicação, EmberZNet 6.7.10, coordenador completo (não é NCP) |
| `0x78000` a `0x7DFFF` | NVM3, com as chaves da rede |

## Camada física

- USART0 do EFR32: TX no PA5, RX no PA6, 115200 8N1, sem controle de fluxo.
- O mesmo canal aceita texto `AT+...` e quadros binários.
- 8 ms sem bytes encerram o quadro.

**Não envie texto.** Vários comandos `AT` apagam ou refazem a rede, e o bootloader tem um menu de uma tecla na mesma serial.

## Quadro

Igual nos dois sentidos, com inteiros em little-endian:

| Posição | Tamanho | Campo |
|---|---|---|
| 0 | 1 | `0x3C` (`<`) |
| 1 | 1 | `0x01` |
| 2 | 2 | número de sequência |
| 4 | 4 | palavra de controle |
| 8 | varia | endereço A, depois endereço B |
| | 0 ou 16 | bloco extra, se o bit 20 do controle for 1 |
| | varia | itens: tamanho (2 bytes) e dados |
| | 1 | soma de 8 bits, do byte 1 até o anterior |
| | 1 | `0x3E` (`>`) |

Palavra de controle:

| Bits | Campo |
|---|---|
| 0 a 7 | tipo do quadro, de 0 a 4 |
| 8 a 11 | subtipo: 0 pedido, 1 confirmação, 2 dados |
| 12 a 15 | modo do endereço A |
| 16 a 19 | modo do endereço B |
| 20 | bloco extra de 16 bytes |
| 21 a 26 | quantidade de itens |

Tamanho do endereço por modo, de 0 a 8: 0, 1, 2 (endereço curto), 4, 6, 8 (EUI64), 6, 8 e 16 bytes. O quadro tem no máximo 1025 bytes.

Exemplo, uma confirmação do chip Wi-Fi:

```
3c 01 11 00 03 01 00 00 16 3e
```

## Tipo 3: comandos locais

O item começa com o código do comando, em 2 bytes. Um pedido (subtipo 0) espera uma confirmação com o mesmo número de sequência.

| Comando | Sentido | O que é |
|---|---|---|
| `0x0004` | Zigbee para Wi-Fi | pede a hora |
| `0x0005` | Wi-Fi para Zigbee | hora: um byte 0 e os segundos desde 2000-01-01 (uma amostra, com 8 h somadas ao UTC) |
| `0x010A` | Wi-Fi para Zigbee | abre a rede: duração em segundos (2 bytes) e modo (0 = comum). Menos de 4 s fecha *(inferido)* |
| `0x010B` | Zigbee para Wi-Fi | resposta do `0x010A`: 0 = certo *(inferido)* |
| `0x010C` | Wi-Fi para Zigbee | registra um aparelho: endereço curto, EUI64 e tipo *(inferido)* |

A tabela do firmware tem 21 comandos. Os demais não foram estudados.

## Tipo 4: mensagem Zigbee

Vale nos dois sentidos. O endereço é o endereço curto do aparelho.

| Campo | Tamanho | Observação |
|---|---|---|
| `0x02` | 1 | marca do item |
| flags | 1 | bits 0 a 2: 2 = APS cru, 3 = ZCL. Bit 3: repetição no APS. Bit 4: há o byte extra. Bits 5 e 6 ligados: há grupo |
| grupo | 0 ou 2 | |
| endpoint de origem | 1 | |
| endpoint de destino | 1 | |
| profile | 2 | |
| cluster | 2 | |
| byte extra | 0 ou 1 | nas mensagens recebidas, a sequência do APS |
| opções | 1 | bit 0: o chip Wi-Fi escolhe a sequência |
| corpo | resto | |

- **ZCL:** frame control, código do fabricante (se o frame control pedir), sequência (se as opções pedirem), comando e dados.
- **APS cru:** sequência e dados. Vai ao ar no profile `0x0000`, do endpoint 0 para o endpoint 0, em qualquer cluster.

## Fechaduras com módulo Rexense

A MFR 7000 não usa o cluster Door Lock. Ela conversa por APS cru no cluster `0x0FA0`, com os mesmos registros das fechaduras Tuya, que o Zigbee2MQTT já conhece da [IFR 7001](https://www.zigbee2mqtt.io/devices/IFR_7001.html) por outro transporte. O complemento em [extras/mfr-7000](../extras/mfr-7000/) faz essa ponte.

Próxima página: [Problemas conhecidos](10-problemas-conhecidos.md)
