#!/usr/bin/env python3
"""Regrava o programa original do chip Wi-Fi pelo console do bootloader, na J1. So para emergencia.

  python3 volta_xmodem.py copia.bin             confere a copia e o console, nao grava nada
  python3 volta_xmodem.py copia.bin --gravar    apaga o programa do chip e grava o original

Usa o comando meta_xmodem do bootloader do fabricante. Ele espera a imagem inteira da flash, ignora o que
vem antes do programa (bootloader, radio, MAC) e grava dali em diante; leva uns 3 minutos. A partir do
momento em que ele apaga, uma falta de energia deixa o hub sem programa: nao desligue nada ate aparecer
"ORIGINAL GRAVADO".
Falha de comunicacao nao tem problema: e so rodar de novo, com o hub ligado.
"""

import argparse
import binascii
import fcntl
import hashlib
import os
import re
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402

INICIO, FIM = 0x21000, 0x221000
STX, EOT, ACK, NAK, CAN = 0x02, 0x04, 0x06, 0x15, 0x18
# O bootloader escolhe entre 115200, 921600, 1500000 e 9600, mas no hub a serial dele sai na metade: 460800.
# As duas familias ficam na lista; se nenhuma servir, varre.py acha a velocidade.
VELOCIDADES = (115200, 460800, 750000, 57600, 1500000, 921600, 9600, 4800)
TCGETS2, TCSETSW2 = 0x802C542A, 0x402C542C
CBAUD, BOTHER = 0o010017, 0o010000


def confere_copia(d):
    if len(d) != 4 << 20 or struct.unpack_from("<3I", d, 0x24) != (0x30000000 + INICIO, 0x30000000 + FIM, 0xEDD1E164):
        raise flash.Erro("isto nao e a copia inteira da flash do hub")
    # O meta_xmodem do bootloader olha esta palavra dele mesmo: ate 1, com sinal, apaga a flash desde o comeco.
    if struct.unpack_from("<i", d, 0x801C)[0] <= 1:
        raise flash.Erro("neste bootloader a gravacao apagaria a flash inteira; nada foi feito")


def velocidade(con, v):
    t = list(struct.unpack("4I20s2I", fcntl.ioctl(con.fd, TCGETS2, bytes(44))))
    if t[5] != v or t[6] != v:
        t[2] = t[2] & ~(CBAUD | CBAUD << 16) | BOTHER
        t[5] = t[6] = v
        fcntl.ioctl(con.fd, TCSETSW2, struct.pack("4I20s2I", *t))
        time.sleep(0.2)


def no_bootloader(con):
    """Procura o console do bootloader e, se achar, deixa a porta na velocidade dele. Senao, volta a 115200."""
    for v in VELOCIDADES:
        velocidade(con, v)
        if con.prompt():
            con.calar()
            con.escrever(b"?")
            fim, visto = time.monotonic() + 3, b""
            while time.monotonic() < fim:
                visto += con.ler(0.1)
            con.limpar_linha()
            if b"meta_xmodem" in visto and b"meta_reboot" in visto and b"assword" not in visto:
                return True
            break
    velocidade(con, 115200)
    return False


def resposta(con, limite):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        for c in con.ler(0.1):
            if c in (ACK, NAK, CAN):
                return c
    return None


def inteiro(numero):
    """O bootloader escreve sem esperar vaga na fila de 16 bytes da serial: do total so chegam certos os 3 primeiros digitos.
    No hub aparece 2230 no lugar de 2232320. Os blocos ja foram aceitos um a um; falha dele e numero negativo."""
    return numero[:3] in ((b"%d" % FIM)[:3], (b"%d" % (4 << 20))[:3])


def envia(con, p):
    fim, visto = time.monotonic() + 120, b""
    while not visto.endswith(b"C"):
        if time.monotonic() > fim:
            raise flash.Erro("o bootloader nao pediu os dados em 2 min")
        visto = (visto + con.ler(0.2))[-64:]
    total = len(p) // 1024
    for n in range(total):
        dados = p[n * 1024:n * 1024 + 1024]
        numero = (n + 1) & 0xFF
        quadro = bytes([STX, numero, 255 - numero]) + dados + binascii.crc_hqx(dados, 0).to_bytes(2, "big")
        for _ in range(10):
            con.escrever(quadro)
            r = resposta(con, 10)
            if r == ACK:
                break
            if r == CAN:
                raise flash.Erro("o bootloader cancelou no bloco %d" % (n + 1))
        else:
            raise flash.Erro("o bloco %d nao foi aceito" % (n + 1))
        if n % 256 == 255 or n + 1 == total:
            print("%d de %d KiB" % (n + 1, total), flush=True)
    # O tamanho vale mais que o ACK do fim: se o ACK se perder, a mensagem ainda confirma.
    visto = b""
    for _ in range(10):
        con.escrever(bytes([EOT]))
        fim = time.monotonic() + 3
        while time.monotonic() < fim:
            visto += con.ler(0.1)
            m = re.search(rb"xmodem end, (-?\d+)\s", visto)
            if m:
                if not inteiro(m[1]):
                    raise flash.Erro("o bootloader terminou com %s" % m[1].decode())
                return
    raise flash.Erro("o bootloader nao confirmou o fim")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("copia")
    a.add_argument("--porta", default="/dev/ttyACM0")
    a.add_argument("--gravar", action="store_true")
    args = a.parse_args()
    try:
        with open(args.copia, "rb") as f:
            p = f.read()
        confere_copia(p)
        print("copia: ok, sha256 %s" % hashlib.sha256(p).hexdigest())
        con = flash.Console(args.porta)
        try:
            if not no_bootloader(con):
                raise flash.Erro("o console da J1 nao e o do bootloader; nada foi feito")
            print("console do bootloader: ok")
            if not args.gravar:
                return 0
            con.escrever(b"meta_xmodem\r")
            envia(con, p)
            print("ORIGINAL GRAVADO. Reiniciando o hub.")
            con.calar()
            con.escrever(b"meta_reboot\r")
            time.sleep(0.5)
        finally:
            con.fechar()
    except (flash.Erro, OSError) as e:
        print("\nPAROU:", e, file=sys.stderr)
        if args.gravar:
            print("Deixe o hub ligado e rode de novo.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
