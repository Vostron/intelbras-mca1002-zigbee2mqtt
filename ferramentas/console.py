#!/usr/bin/env python3
"""Terminal da J1 para conversar com o zbridge. Sai com Ctrl+].

  python3 console.py

So use depois que o zbridge estiver no hub: no programa original o log mostra a senha do Wi-Fi.
"""

import argparse
import os
import select
import sys
import termios
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--porta", default="/dev/ttyACM0")
    args = a.parse_args()
    try:
        con = flash.Console(args.porta)
    except (flash.Erro, OSError) as e:
        print("PAROU:", e, file=sys.stderr)
        return 2
    antes = termios.tcgetattr(0)
    print("Ctrl+] sai\r")
    try:
        tty.setraw(0)
        con.escrever(b"\r")
        while True:
            for fd in select.select([0, con.fd], [], [])[0]:
                if fd == con.fd:
                    os.write(1, con.ler(0))
                    continue
                digitado = os.read(0, 64)
                if not digitado or b"\x1d" in digitado:
                    return 0
                con.escrever(digitado)
    except flash.Erro as e:
        print("\r\nPAROU:", e, end="\r\n")
        return 2
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, antes)
        con.fechar()
        print()


if __name__ == "__main__":
    sys.exit(main())
