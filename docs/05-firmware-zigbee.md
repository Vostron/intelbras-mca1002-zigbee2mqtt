# 5. Firmware do chip Zigbee: NCP

O firmware da Rexense fala um protocolo próprio, que nenhum programa livre conhece. O NCP fala EZSP, o protocolo da Silicon Labs que o Zigbee2MQTT usa no adaptador `ember`.

Só comece depois do `keep` da [página 4](04-firmware-wifi.md) e com a [cópia do chip Zigbee](03-backup.md#chip-zigbee) conferida. Se os aparelhos do hub foram usados depois da cópia, faça outra agora: o Zigbee recusa mensagens com contador antigo, e uma cópia velha pode não reconectar os aparelhos na volta.

## Qual firmware

O mesmo do [Home Assistant Connect ZBT-1](https://github.com/NabuCasa/silabs-firmware-builder/releases/tag/v2026.02.23), EmberZNet 7.5.1.0, que usa o mesmo chip. A diferença está em dois bytes: no ZBT-1 o TX da serial é o PA6 e o RX é o PA5, e na placa do hub é o contrário.

```
cd firmware/ncp
python3 prepara_ncp.py ncp-mca1002.bin
```

O programa baixa o arquivo oficial, tira o firmware de dentro, troca os dois bytes e confere tudo por sha256. Esperado:

```
bad68dbc2e15beb406a0f4fbd01133865c2ffd475a770975f15a22f0badbf163
```

## Conferir o chip

Ligue na ordem de sempre. Só leitura:

```
~/openocd/bin/openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/silabs/xg21.cfg -c "init" -c "flash probe 0" -c "shutdown"
```

Esperado: `detected part: EFR32MG21 A020`, `flash size = 512 KiB` e `flash page size = 8192 B`. Qualquer outra coisa: pare.

## Gravar

**Este passo grava.**

```
~/openocd/bin/openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/silabs/xg21.cfg -c "init" -c "reset init" -c "flash erase_address 0x76000 0x8000" -c "program ncp-mca1002.bin 0x4000 verify reset exit"
```

Ele apaga a área da rede antiga, grava o programa em `0x4000`, confere e reinicia. O bootloader da Rexense, abaixo disso, fica intacto.

Esperado: `** Programming Finished **` e `** Verified OK **`. Deu erro ou faltou energia: o SWD continua funcionando, e é só repetir o comando.

**Nunca use** `silabs_s2_dci_device_erase` nem comandos de `lock`: eles apagam o chip inteiro ou fecham o SWD.

## Conferir pela rede

Exige Python 3.11 ou mais novo, e o IP do seu computador no `allow` do `zbridge`.

```
python3 -m venv ~/venv-ncp
~/venv-ncp/bin/pip install universal-silabs-flasher==1.3.0
~/venv-ncp/bin/universal-silabs-flasher --device socket://IP_DO_HUB:6638 --probe-methods ezsp:115200 probe
```

Esperado: `Detected ApplicationType.EZSP, version '7.5.1.0 ...'`. Isso prova a gravação, a serial nos dois sentidos, o Wi-Fi e a lista de IPs de uma vez.

| Apareceu | Faça |
|---|---|
| conexão fechada na hora ou tempo esgotado | o IP do computador não está no `allow` |
| conecta e não detecta | desligue e religue o hub na ordem e tente de novo |

Opcional: o ajuste do cristal deve ser igual ao que você anotou na cópia. O endereço muda, porque o NCP usa outra faixa:

```
~/openocd/bin/openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/silabs/xg21.cfg -c "init" -c "mdw 0x5000C018" -c "shutdown"
```

## Fechar o hub

1. Tire o IP do seu computador do `allow`, com `allow IP_DO_ZIGBEE2MQTT` e `save` no `console.py`.
2. Desligue tudo, solte os fios da sonda e isole as pontas. Deixe os fios soldados no hub: eles são a volta e a porta de atualização.
3. Confira a antena do Zigbee, feche a caixa e ligue o hub no lugar definitivo.

Próxima página: [Zigbee2MQTT e Home Assistant](06-zigbee2mqtt.md)
