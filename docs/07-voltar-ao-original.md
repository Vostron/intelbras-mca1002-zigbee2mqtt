# 7. Voltar ao original

**A ordem importa: primeiro o chip Zigbee, depois o Wi-Fi.** Ao contrário, o programa da Intelbras encontraria um rádio que não entende. Se o Wi-Fi já voltou sozinho, faça o Zigbee em seguida: o SWD não depende dele.

## Chip Zigbee

Tira da cópia tudo o que vem depois do bootloader, até o fim da área da rede, e grava:

```
cd ferramentas
head -c 516096 ../copias/zigbee-1.bin | tail -c 499712 > ../copias/zigbee-volta.bin
chmod 600 ../copias/zigbee-volta.bin
stat -c %s ../copias/zigbee-volta.bin
~/openocd/bin/openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/silabs/xg21.cfg -c "init" -c "reset init" -c "program ../copias/zigbee-volta.bin 0x4000 verify reset exit"
```

Esperado: `499712` e `** Verified OK **`.

## Chip Wi-Fi

| Situação | Como volta |
|---|---|
| O `zbridge` funciona | `original` no `console.py`. Uns 2 minutos, e uma queda de energia não atrapalha |
| Ainda em teste, sem o `keep` | desligue e religue o hub |
| 5 partidas seguidas sem chegar a 3 minutos | volta sozinho |
| Travou ao ligar | em 30 segundos para no console do bootloader. Use o comando abaixo |
| `could not prepare the original firmware, staying` | digite `bootloader`, saia com `Ctrl+]` e use o comando abaixo |
| O programa sumiu, por falta de energia no meio de uma gravação pelo bootloader, e o console do bootloader não abre | leia "Último recurso" |

Pelo console do bootloader:

```
python3 volta_xmodem.py ../copias/wifi-1.bin
python3 volta_xmodem.py ../copias/wifi-1.bin --gravar
```

O primeiro só confere. O segundo leva uns 3 minutos. **A energia não pode cair nesse tempo.** Falha de comunicação não tem problema: rode de novo, sem desligar o hub.

Depois disso o hub parte com o programa e a configuração de antes, e volta a aparecer no app Mibo. Os aparelhos que foram para o Zigbee2MQTT precisam ser pareados de novo no Mibo.

### O console não responde

```
python3 varre.py
```

Ele procura a velocidade do console do bootloader, só apertando Enter. No hub em que este guia foi feito ela é 460800, e as ferramentas já tentam as mais prováveis.

### Último recurso

O chip tem um modo de gravação na própria ROM, que funciona mesmo com a flash vazia: GPIO13 em nível alto ao ligar, pela mesma serial do J1. Ele está descrito na documentação do SDK. **Ninguém testou neste hub**, e o furo que leva ao GPIO13 não foi confirmado; o candidato é o J2-2. Nenhum passo do guia apaga o bootloader, e é isso que mantém este caso raro.
