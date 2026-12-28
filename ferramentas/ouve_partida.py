#!/usr/bin/env python3
"""Com o hub parado no console do bootloader: diz o que ha no aviso de atualizacao e, com --reinicia, ouve a partida.

  python3 ouve_partida.py                 so le o aviso de atualizacao (meta_get fota)
  python3 ouve_partida.py --reinicia      tambem reinicia o hub e mostra o que ele escreve em 100 s

O proprio programa nao grava nada. Reiniciado, o hub roda o que estiver nele. Se o aviso disser que o original vai voltar, o
texto da partida nao aparece na tela, porque ele traz a senha do Wi-Fi. A copia crua fica na pasta atual, em partida-HHMMSS.bin: nao publique.
"""

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402
from volta_xmodem import no_bootloader, velocidade  # noqa: E402

SEGREDO = re.compile(rb"(?i)key|pass|psk|ssid|pwd|token|secret")


def aviso(con):
    con.calar()
    con.escrever(b"meta_get fota\r")
    visto, fim = b"", time.monotonic() + 2
    while time.monotonic() < fim:
        visto += con.ler(0.1)
    m = re.search(rb"meta_get fota\r?\n(.{16})", visto, re.S)
    return m[1] if m else None


def mostra(quando, linha):
    if not linha.strip():
        return
    if sum(32 <= c < 127 or c in (9, 13, 27) for c in linha) < 0.9 * len(linha):
        print("%7.2f s  [%d bytes em outra velocidade]" % (quando, len(linha)))
    elif SEGREDO.search(linha):
        print("%7.2f s  [linha omitida]" % quando)
    else:
        print("%7.2f s  %s" % (quando, re.sub(rb"[^\x20-\x7e]", b"", linha).decode()))


def ouve(con, segundos, mostrar, cru):
    inicio = ultimo = time.monotonic()
    resto, total = b"", 0
    while time.monotonic() < inicio + segundos:
        d = con.ler(0.1)
        agora = time.monotonic()
        if d:
            cru.write(b"\n@%.2f " % (agora - inicio) + d)
            total += len(d)
            ultimo = agora
            *linhas, resto = (resto + d).split(b"\n")
        else:
            if agora - ultimo < 0.5 or not resto:
                continue
            linhas, resto = [resto], b""
        if mostrar:
            for linha in linhas:
                mostra(agora - inicio, linha)
    print("ouvi %d bytes; o ultimo aos %.1f s" % (total, ultimo - inicio))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--porta", default="/dev/ttyACM0")
    a.add_argument("--reinicia", action="store_true")
    args = a.parse_args()
    try:
        con = flash.Console(args.porta)
    except (flash.Erro, OSError) as e:
        print("PAROU:", e, file=sys.stderr)
        return 2
    try:
        if not no_bootloader(con):
            raise flash.Erro("o console da J1 nao e o do bootloader; nada foi feito")
        inicio = aviso(con)
        print("aviso de atualizacao:", inicio.hex(" ") if inicio else "nao consegui ler")
        if not args.reinicia:
            return 0
        if inicio is None:
            raise flash.Erro("sem ler o aviso eu nao reinicio")
        volta = inicio[:4] == b"\x01\x00\x00\x00"
        print("no reinicio o bootloader vai", "regravar o que estiver em ota.bin" if volta else "abrir o programa que esta na flash")
        nome = time.strftime("partida-%H%M%S.bin")
        with os.fdopen(os.open(nome, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as cru:
            con.limpar_linha()
            con.escrever(b"meta_reboot\r")
            time.sleep(0.1)
            velocidade(con, 115200)
            ouve(con, 100, not volta, cru)
        print("depois disso:", "parado de novo no console do bootloader" if no_bootloader(con) else "fora do console do bootloader")
    except (flash.Erro, OSError) as e:
        print("\nPAROU:", e, file=sys.stderr)
        return 2
    finally:
        con.fechar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
