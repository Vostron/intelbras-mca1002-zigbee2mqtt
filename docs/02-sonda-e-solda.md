# 2. Sonda e solda

Uma placa RP2040 de poucos reais faz os dois papéis: sonda SWD para o chip Zigbee e serial USB para o console do Wi-Fi.

## Firmware da sonda

A **YD-RP2040** é uma placa do formato do Raspberry Pi Pico, com USB-C. O [debugprobe](https://github.com/raspberrypi/debugprobe), da própria Raspberry Pi, funciona nela sem mudança.

1. Baixe o `debugprobe_on_pico.uf2`:

```
curl -LO https://github.com/raspberrypi/debugprobe/releases/latest/download/debugprobe_on_pico.uf2
```

2. Segure o botão **BOOT** da placa, conecte o USB e solte. Aparece um disco chamado `RPI-RP2`.
3. Copie o arquivo para esse disco. A placa reinicia sozinha e vira a sonda.
4. Confira:

```
lsusb | grep -i 2e8a:000c
ls /dev/ttyACM*
```

O primeiro comando mostra a sonda (`Debugprobe on Pico`), e o segundo, a serial, em geral `/dev/ttyACM0`. Se a sua for outra, acrescente `--porta /dev/ttyACMx` nos programas deste guia.

5. Libere o acesso para o seu usuário. Depois saia da sessão e entre de novo:

```
sudo usermod -aG dialout $USER
echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="2e8a", ATTRS{idProduct}=="000c", MODE="0660", GROUP="dialout"' | sudo tee /etc/udev/rules.d/60-debugprobe.rules
sudo udevadm control --reload-rules
```

## Ligações

![YD-RP2040](../imagens/yd-rp2040.jpg)

| Hub | No meio | YD-RP2040 |
|---|---|---|
| J3-2, GND | | GND |
| J3-5, SWCLK | | GP2 |
| J3-4, SWDIO | | GP3 |
| J1-1, RX | resistor de 1 kΩ | GP4 |
| J1-2, TX | resistor de 1 kΩ | GP5 |

**Nunca ligue os pinos de alimentação da sonda (Vout, Vin e 3V3) ao hub.** Cada um usa a própria fonte. O J1-4 e o J2 também ficam vazios.

A fileira da esquerda da YD-RP2040 é 0, 1, GND, 2, 3, 4, 5: o GND fica entre o 1 e o 2. O conector de 4 pinos na ponta oposta ao USB é do próprio RP2040, não é a saída da sonda.

## Solda

1. Desligue o hub da tomada, abra a caixa e solte a placa.
2. A antena preta do Zigbee cobre o J3. Afaste-a sem puxar pelo cabo.
3. Estanhe a ponta de cada fio e solde nos cinco furos da tabela. Dá para soldar pelo verso, onde os furos ficam mais livres:

![Verso](../imagens/placa-verso.jpg)

4. No verso a ordem dos pinos fica espelhada. Oriente-se sempre pelo furo quadrado, que é o 1.
5. Procure pontes de solda entre furos vizinhos. As que mais importam são J3-1 com J3-2 e J1-3 com J1-4, porque juntam 3,3 V e GND.
6. Prenda os fios com fita: um puxão arranca a ilha da placa.
7. **Recoloque a antena.** O rádio Zigbee não deve transmitir sem ela.

Deixe os fios no hub até o fim, com as pontas isoladas. São eles que trazem o original de volta.

## Ordem de ligar

| Ligar | Desligar |
|---|---|
| 1. fios, com tudo desligado | 1. USB da sonda |
| 2. fonte do hub | 2. fonte do hub |
| 3. esperar 1 minuto | |
| 4. USB da sonda | |

A ordem evita que a sonda alimente o hub desligado pelos fios de sinal. O minuto de espera evita também que o log de partida, que mostra a senha do Wi-Fi, chegue ao computador.

Próxima página: [Cópia dos firmwares originais](03-backup.md)
