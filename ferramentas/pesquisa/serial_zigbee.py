#!/usr/bin/env python3
"""Mostra qual serial do chip Wi-Fi o hub usa para falar com o modulo Zigbee.

  python3 serial_zigbee.py copia.bin              le a tabela de pinos guardada na copia
  python3 serial_zigbee.py --vivo /dev/ttyACM0    pergunta ao chip ligado (so le registradores)

Sai so configuracao de pinos: nada do dono.
"""

import os
import re
import struct
import sys

# nome, bit, pinos (RX, TX), como estao no hal_pinmux.h e no custom_io_chk.h do SDK
SERIAIS = (
    ("UART0", 12, (0, 1)), ("UART0_II", 13, None),
    ("UART1", 14, (30, 31)), ("UART1_II", 15, (29, 33)),
    ("UART2", 16, (24, 23)), ("UART2_II", 17, (26, 25)), ("UART2_III", 18, (36, 37)),
)
INICIO, FIM, TAMANHO = 0x50414453, 0x50414445, 496
REGISTRADORES = (0xC0000500, 0xC0000504, 0xC0000558, 0xC000055C, 0xC0000560, 0xC0000564)
# Interrupcoes, formato e velocidade de cada serial rapida; ler estes nao mexe nos dados dela.
RAPIDAS = {"UART1": 0xC0000D00, "UART2": 0xC0000E00}
TODOS = REGISTRADORES + tuple(b + x for b in RAPIDAS.values() for x in (0x04, 0x0C, 0x28)) + (0xC000005C,)


def pinos(modo):
    return [n for n in range(64) if modo >> n & 1] or "nenhum"


def mostra(modo, funcao, funcao1, forca):
    print("  pinos com funcao escolhida: %s" % pinos(modo))
    print("  pinos forcados a GPIO: %s" % pinos(forca))
    print("  funcoes: 0x%08x 0x%08x" % (funcao, funcao1))
    for nome, bit, par in SERIAIS:
        if funcao >> bit & 1:
            print("  serial ligada: %s%s" % (nome, ", RX no GPIO%02d e TX no GPIO%02d" % par if par else ""))


def da_copia(d):
    achou, pos = 0, -1
    while (pos := d.find(struct.pack("<I", INICIO), pos + 1)) >= 0:
        if pos + TAMANHO > len(d) or struct.unpack_from("<I", d, pos + TAMANHO - 4)[0] != FIM:
            continue
        achou += 1
        w = struct.unpack_from("<%dI" % (TAMANHO // 4), d, pos)
        print("tabela de pinos em 0x%06x" % pos)
        mostra(w[65] | w[66] << 32, w[69], w[70], w[73] | w[74] << 32)
        print("  modo de cada pino: %s" % " ".join("%d:%x" % (n, w[1 + n]) for n in range(38) if w[1 + n]))
        # Partida: mascara, pull-up, pull-down, forca, saida, entrada, saida desligada, pue, pde, ds, int
        print("  partida dos GPIO: %s" % " ".join("%x" % x for x in w[82:123]))
    return achou


def do_chip(porta):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import copia_flash_wifi as flash

    con = flash.Console(porta)
    lido = {}
    try:
        for tentativa in range(26):
            falta = [r for r in TODOS if r not in lido]
            if not falta:
                break
            if not con.prompt():
                continue
            con.calar(0.05, 1.0)
            con.escrever(b"regr=%08x,1\r" % falta[0])
            buf = bytearray()
            for _ in range(20):
                buf += con.ler(0.05)
            m = re.search(rb"0x%08X = 0x([0-9a-f]{8})[\r\n]" % falta[0], bytes(buf))
            if m:
                lido[falta[0]] = int(m[1], 16)
    finally:
        con.fechar()
    if len(lido) != len(TODOS):
        print("li so %d de %d registradores" % (len(lido), len(TODOS)))
        return False
    a, b, c, d, e, f = (lido[r] for r in REGISTRADORES)
    print("agora, no chip ligado")
    mostra(a | b << 32, e, f, c | d << 32)
    for nome, base in RAPIDAS.items():
        inter, formato, divisor = (lido[base + x] for x in (0x04, 0x0C, 0x28))
        veloc = "%d baud" % round(20000000 / (divisor & 0xFFFF)) if divisor & 0xFFFF else "parada"
        print("  %s: divisor 0x%08x (%s com barramento a 160 MHz), formato 0x%x, interrupcoes 0x%x" % (nome, divisor, veloc, formato, inter))
    print("  versao do chip: 0x%08x" % lido[0xC000005C])
    return True


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--vivo":
        return 0 if do_chip(sys.argv[2]) else 2
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        print(__doc__)
        return 1
    if not da_copia(open(sys.argv[1], "rb").read()):
        print("nenhuma tabela de pinos na copia")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
