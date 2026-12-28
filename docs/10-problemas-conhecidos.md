# Problemas conhecidos e o que falta provar

## O que já funcionou em um hub de verdade

| Item | Estado |
|---|---|
| Cópia dos dois chips | feita |
| Gravação pela atualização do próprio hub | funcionou, com uma versão anterior do `zbridge` |
| Gravação pelo console do bootloader | funcionou várias vezes, inclusive com a 0.5.1. O `keep` e a configuração continuaram valendo |
| Saída de emergência | funcionou em uma trava real |
| `keep` e volta sozinho depois de faltar energia | funcionou |
| NCP no chip Zigbee pela serial da placa | em uso |
| Zigbee2MQTT 2.14.4 com o `zbridge` 0.5.1 | em uso, há pouco tempo; a 0.5.0 é igual, menos no reinício por falta de rede |
| Sirene, modo silencioso, LEDs e botões | em uso |

## O que só foi provado no emulador ou no papel

| Item | Prova até aqui |
|---|---|
| Reinício depois de 45 segundos sem rede, novo na 0.5.1 | testes automáticos e emulador |
| Comando `original` e as voltas automáticas ao original | emulador, com o bootloader do SDK: o programa volta idêntico, byte a byte. A cópia do original e a etapa do bootloader já rodaram no hub, mas a volta completa, não |
| Gravar a cópia original de volta no chip Zigbee | o comando é o mesmo que grava o NCP; a cópia nunca foi devolvida |
| Queda de energia no meio da gravação pelo bootloader | emulador. No hub, evite |
| Recuperação pela ROM do chip | nada testado |
| Outro hub além do nosso | nada testado |

Se você testar um destes itens, abra uma issue contando o resultado, bom ou ruim. Não anexe cópias da flash nem log cru.

## Limites

- **É Wi-Fi.** Se o hub perder a rede, a casa Zigbee para até ele voltar. A versão 0.5.1 reinicia o chip depois de 45 segundos sem rede. A causa de perdas de sinal espontâneas não é conhecida.
- **Só 2,4 GHz com WPA2 CCMP.** Rede só WPA3 não serve.
- **O Zigbee e o Wi-Fi dividem a mesma faixa.** Escolha canais distantes.
- **Uma conexão HTTP por vez** na porta 9638.
- **Sem senha na rede.** Só a lista de IPs. Ponha o hub em uma rede separada, se puder.
- **Sem atualização pela rede.** Para trocar de versão é preciso o J1.
- **Botão principal não abre o pareamento.** Quem abre é o Zigbee2MQTT.
- **Bluetooth e aplicativo Mibo não funcionam** com o `zbridge`.

## Perguntas comuns

**O hub liga e o LED pisca vermelho uma vez por segundo.** Falta `ssid` ou `key`. Use o console.

**O LED pisca vermelho rápido.** Ele perdeu o Wi-Fi. Confira o roteador; o hub volta sozinho.

**O Zigbee2MQTT conecta e cai na hora.** O IP dele não está no `allow`. O contador `zbridge_denied_total` em `/metrics` sobe a cada recusa. No Home Assistant OS, o IP é o do próprio Home Assistant na rede em que ele alcança o hub.

**`EHOSTUNREACH`.** O hub está em outra rede sem rota, ou fora do ar.

**A sirene não toca.** Veja o modo silencioso. Se o `pack.py` mostrou `sons: nenhum`, o seu hub tem sons diferentes dos que ele conhece: abra uma issue.

**O firmware original voltou sozinho.** Faltou energia antes do `keep`, ou houve cinco ligadas seguidas com menos de 3 minutos.
