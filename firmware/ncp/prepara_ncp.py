#!/usr/bin/env python3
"""Prepara o firmware NCP para o chip Zigbee do hub MCA 1002.

  python3 prepara_ncp.py ncp-mca1002.bin              baixa do GitHub da Nabu Casa
  python3 prepara_ncp.py ncp-mca1002.bin arquivo.gbl  usa um arquivo ja baixado

Parte do firmware oficial do Home Assistant Connect ZBT-1, tira o programa de dentro do .gbl e muda dois bytes: os numeros
dos pinos da serial. No ZBT-1 o TX sai no PA6 e o RX entra no PA5; na placa do hub e o contrario. Entrada, programa e
resultado sao conferidos por sha256: se algo mudou, nada e escrito.
"""

import hashlib
import struct
import sys
import urllib.request

URL = "https://github.com/NabuCasa/silabs-firmware-builder/releases/download/v2026.02.23/skyconnect_zigbee_ncp_7.5.1.0.gbl"
GBL = "5b9221fc1decb687cfe822de119443db06728a53a7ce465c7a14ef73c8e146ad"
PROGRAMA = "42c9fb2a0413adc7c2821d9c68947d3765e5067bee9b6b02001ad8dca46cb079"
RESULTADO = "bad68dbc2e15beb406a0f4fbd01133865c2ffd475a770975f15a22f0badbf163"

BASE = 0x4000  # onde o programa mora na flash do chip; antes dele fica o bootloader, que nao e tocado
TAG_PROGRAMA, TAG_FIM = 0xFD0303FD, 0xFC0404FC
CONFIG = 0x19D00  # configuracao da serial: USART0, relogio, TX, RX, CTS, RTS (porta e pino de cada)
ANTES = bytes.fromhex("00800550 21 0006 0005 0101 01")
DEPOIS = bytes.fromhex("00800550 21 0005 0006 0101 01")


def confere(dados, soma, nome):
    if hashlib.sha256(dados).hexdigest() != soma:
        sys.exit("%s nao e o esperado. Nada foi escrito." % nome)


def programa(gbl):
    """O .gbl e uma lista de blocos: identificacao, tamanho e dados."""
    pos = 0
    while pos + 8 <= len(gbl):
        tag, tamanho = struct.unpack_from("<2I", gbl, pos)
        dados = gbl[pos + 8:pos + 8 + tamanho]
        if tag == TAG_PROGRAMA and struct.unpack_from("<I", dados)[0] == BASE:
            return dados[4:]
        if tag == TAG_FIM:
            break
        pos += 8 + tamanho
    sys.exit("nao achei o programa dentro do .gbl. Nada foi escrito.")


def main():
    if len(sys.argv) not in (2, 3) or sys.argv[1].startswith("-"):
        raise SystemExit(__doc__)
    if len(sys.argv) == 3:
        with open(sys.argv[2], "rb") as arquivo:
            gbl = arquivo.read()
    else:
        with urllib.request.urlopen(URL, timeout=60) as resposta:
            gbl = resposta.read()
    confere(gbl, GBL, "o arquivo .gbl")
    imagem = programa(gbl)
    confere(imagem, PROGRAMA, "o programa dentro do .gbl")
    inicio = CONFIG - BASE
    if imagem[inicio:inicio + len(ANTES)] != ANTES:
        sys.exit("a configuracao da serial nao esta onde deveria. Nada foi escrito.")
    imagem = imagem[:inicio] + DEPOIS + imagem[inicio + len(ANTES):]
    confere(imagem, RESULTADO, "o resultado")
    with open(sys.argv[1], "wb") as arquivo:
        arquivo.write(imagem)
    print("OK: %s, %d bytes, para gravar em 0x%x" % (sys.argv[1], len(imagem), BASE))
    print("sha256", RESULTADO)


if __name__ == "__main__":
    main()
