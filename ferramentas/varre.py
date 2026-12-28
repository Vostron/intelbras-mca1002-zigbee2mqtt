#!/usr/bin/env python3
"""Procura, pela J1, a velocidade em que o console do bootloader responde. Nao grava nem reinicia nada.

So aperta Enter em varias velocidades e procura o sinal "?>". Se achar, pede a ajuda (?) e mostra os nomes dos
comandos. Nunca mostra o texto cru.
"""

import argparse
import fcntl
import re
import struct
import sys
import time

import copia_flash_wifi as flash

TCGETS2, TCSETS2 = 0x802C542A, 0x402C542B
CBAUD, BOTHER = 0o010017, 0o010000


def velocidade_livre(con, v):
    t = list(struct.unpack("4I20s2I", fcntl.ioctl(con.fd, TCGETS2, bytes(44))))
    t[2] = t[2] & ~(CBAUD | CBAUD << 16) | BOTHER
    t[5] = t[6] = v
    fcntl.ioctl(con.fd, TCSETS2, struct.pack("4I20s2I", *t))


def tenta(con, v, espera=0.12):
    velocidade_livre(con, v)
    time.sleep(0.03)
    while con.ler(0.01):
        pass
    con.escrever(b"\r")
    buf, fim = b"", time.monotonic() + espera
    while time.monotonic() < fim:
        buf += con.ler(0.02)
    return buf


def lista():
    base = [115200, 1500000, 921600, 9600]
    for relogio in (26, 40, 52, 80, 120, 240, 320, 480):
        base += [v * relogio // 160 for v in base[:4]]
    v = 9600.0
    while v < 7800000:
        base.append(int(v))
        v *= 1.025
    return [v for v in dict.fromkeys(base) if 1200 <= v <= 7800000]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--porta", default="/dev/ttyACM0")
    args = a.parse_args()
    try:
        con = flash.Console(args.porta)
    except (flash.Erro, OSError) as e:
        print("PAROU:", e, file=sys.stderr)
        return 2
    respostas = []
    try:
        for v in lista():
            r = tenta(con, v)
            if r:
                respostas.append((v, len(r), sum(c in (10, 13) or 32 <= c < 127 for c in r)))
            if b"?>" in r and b"?>" in tenta(con, v, 0.3) and b"?>" in tenta(con, v, 0.3):
                con.escrever(b"?")
                ajuda, fim = b"", time.monotonic() + 2
                while time.monotonic() < fim:
                    ajuda += con.ler(0.05)
                nomes = sorted({m.decode() for m in re.findall(rb"\b(?:meta\w*|AT\+[A-Z]+|regr|regw)\b", ajuda)})
                print("CONSOLE RESPONDEU a %d baud, comandos %s" % (v, nomes[:20]))
                break
        else:
            print("nenhuma velocidade respondeu com o sinal do console")
        print("respostas (velocidade, bytes, legiveis): %s" % sorted(respostas))
    finally:
        velocidade_livre(con, 115200)
        con.fechar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
