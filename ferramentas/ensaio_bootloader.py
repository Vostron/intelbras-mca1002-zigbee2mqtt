#!/usr/bin/env python3
"""Ensaia a saida de emergencia: reinicia o hub no console do bootloader e volta ao normal.

Nao grava nada na flash. Liga um bit num registrador do chip (0xCCB0B0C0, bit 2), que some sem energia,
e reinicia. O bootloader ve o bit e abre o console dele em vez do programa. Se der errado, tirar o hub da
tomada e religar desfaz tudo. O hub fica fora do ar por mais ou menos 1 minuto.

Com --ficar ele para no console do bootloader, que e onde o grava_zbridge.py e o volta_xmodem.py trabalham.
"""

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402
from volta_xmodem import no_bootloader, velocidade  # noqa: E402

REGISTRADOR, BIT = 0xCCB0B0C0, 4


def ler_registrador(con):
    for _ in range(8):
        if not con.prompt():
            continue
        con.calar(0.05, 1.0)
        con.escrever(b"regr=%08x,1\r" % REGISTRADOR)
        visto, fim = b"", time.monotonic() + 1
        while time.monotonic() < fim:
            visto += con.ler(0.05)
        m = re.search(rb"0x%08X = 0x([0-9a-f]{8})[\r\n]" % REGISTRADOR, visto)
        if m:
            return int(m[1], 16)
    raise flash.Erro("nao consegui ler o registrador")


def espera_console(con, limite, quer_bootloader):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if quer_bootloader:
            if no_bootloader(con):
                return True
        elif con.prompt() and not no_bootloader(con):
            return True
        time.sleep(1)
    return False


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--porta", default="/dev/ttyACM0")
    a.add_argument("--ficar", action="store_true")
    args = a.parse_args()
    try:
        con = flash.Console(args.porta)
        try:
            if not no_bootloader(con):
                antes = ler_registrador(con)
                if ler_registrador(con) != antes:
                    raise flash.Erro("o registrador mudou entre duas leituras; nada foi feito")
                print("registrador antes: 0x%08x" % antes)
                con.limpar_linha()
                con.escrever(b"regw=%08x,%08x\r" % (REGISTRADOR, antes | BIT))
                time.sleep(0.5)
                depois = ler_registrador(con)
                print("registrador depois: 0x%08x" % depois)
                if not depois & BIT:
                    raise flash.Erro("o bit nao ficou ligado; o hub segue normal")
                con.limpar_linha()
                con.escrever(b"AT+REBOOT\r")
                if not espera_console(con, 45, True):
                    raise flash.Erro("o console do bootloader nao abriu. Tire o hub da tomada e religue")
            print("CONSOLE DO BOOTLOADER: ABRIU")
            if args.ficar:
                print("O hub esta parado nele. Para desistir, tire o hub da tomada e religue")
                return 0
            con.escrever(b"meta_reboot\r")
            time.sleep(0.5)
            velocidade(con, 115200)
            if not espera_console(con, 60, False):
                raise flash.Erro("o hub nao voltou. Tire o hub da tomada e religue")
            print("HUB DE VOLTA AO NORMAL")
        finally:
            con.fechar()
    except (flash.Erro, OSError) as e:
        print("\nPAROU:", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
