#!/usr/bin/env python3
"""Grava o zbridge pelo console de emergencia do bootloader, na J1, quando o hub esta parado nele.

  python3 grava_zbridge.py zbridge_ota.bin copia.bin             confere o pacote, a copia e o console, nao grava nada
  python3 grava_zbridge.py zbridge_ota.bin copia.bin --gravar    apaga o programa do chip, grava o zbridge e ouve a partida

O pacote e o mesmo do instala_ota.py, com o programa original dentro, e so entra se esse original for igual ao da copia
da flash. O bootloader grava so a area do programa: radio, MAC e arquivos do hub ficam como estao. Entre "APAGANDO" e
"ZBRIDGE GRAVADO" uma falta de energia deixa o hub sem programa. Falha de comunicacao nao tem problema: rode de novo.
O texto cru da partida fica num arquivo ao lado da copia. Ele pode ter a senha do seu Wi-Fi: nao publique.
"""

import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402
from instala_ota import confere_pacote  # noqa: E402
from ouve_partida import aviso  # noqa: E402
from pack import original_program  # noqa: E402
from volta_xmodem import FIM, INICIO, confere_copia, envia, no_bootloader, velocidade  # noqa: E402

NO_AR = b"trial: any power cut brings the original firmware back"
FICOU = b"kept: this firmware stays"  # atualizacao de um zbridge que ja tinha o keep: ele continua valendo
SEM_VOLTA = b"WARNING: could not prepare the way back"


def imagem(pacote, copia):
    """A flash da copia com a area do programa trocada pelo zbridge; o que sobra da area fica como no original."""
    confere_copia(copia)
    onde, tamanho = confere_pacote(pacote)
    programa, resto = original_program(copia)
    payload = pacote[84:]
    if payload[onde:] != programa:
        raise flash.Erro("o original dentro do pacote nao e o desta copia; nada foi feito")
    if len(payload) > FIM - INICIO:
        raise flash.Erro("o pacote nao cabe na area do programa; nada foi feito")
    print("pacote e copia: ok, zbridge %d bytes + original %d bytes" % (onde, tamanho))
    return copia[:INICIO] + payload.ljust(FIM - INICIO, resto) + copia[FIM:]


def ouve_partida(con, cru, limite):
    """Espera o zbridge guardar o original e armar a volta. Mostra so as linhas que ele mesmo escreve sobre isso."""
    fim, visto, mostrado = time.monotonic() + limite, b"", 0
    while time.monotonic() < fim:
        d = con.ler(0.1)
        cru.write(d)
        visto += d
        pronto = visto.rfind(b"\n") + 1
        for linha in visto[mostrado:pronto].splitlines():
            if linha.startswith((b"zbridge ", b"saving the original", b"kept: ")):
                print(linha.decode("ascii", "replace").strip(), flush=True)
        mostrado = max(mostrado, pronto)
        for marca in (NO_AR, FICOU, SEM_VOLTA):
            if marca in visto:
                return marca
    return None


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("pacote")
    a.add_argument("copia")
    a.add_argument("--porta", default="/dev/ttyACM0")
    a.add_argument("--gravar", action="store_true")
    args = a.parse_args()
    apagou = False
    try:
        with open(args.pacote, "rb") as p, open(args.copia, "rb") as c:
            inteira = imagem(p.read(), c.read())
        con = flash.Console(args.porta)
        try:
            if not no_bootloader(con):
                raise flash.Erro("o console da J1 nao e o do bootloader; nada foi feito")
            # Com o aviso de atualizacao ligado, o bootloader trocaria o que gravarmos pelo pacote antigo que esta no hub.
            if (aviso(con) or b"\1\0\0\0")[:4] == b"\1\0\0\0":
                raise flash.Erro("ha uma atualizacao pendente no hub, ou nao consegui ler o aviso dela; nada foi feito")
            print("console do bootloader: ok, sem atualizacao pendente")
            if not args.gravar:
                print("TUDO PRONTO. Nada foi gravado.")
                return 0
            print("APAGANDO E GRAVANDO: a energia nao pode cair agora", flush=True)
            apagou = True
            con.escrever(b"meta_xmodem\r")
            envia(con, inteira)
            apagou = False
            print("ZBRIDGE GRAVADO. Reiniciando o hub: ele guarda o original antes de seguir, ate 4 min", flush=True)
            nome = os.path.join(os.path.dirname(os.path.abspath(args.copia)), time.strftime("partida-%H%M%S.bin"))
            with os.fdopen(os.open(nome, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as cru:
                con.calar()
                con.escrever(b"meta_reboot\r")
                time.sleep(0.1)
                velocidade(con, 115200)
                r = ouve_partida(con, cru, 240)
            if r == NO_AR:
                print("ZBRIDGE NO AR, EM TESTE")
                return 0
            if r == FICOU:
                print("ZBRIDGE NO AR, JA APROVADO: o keep que voce deu continua valendo")
                return 0
            if r == SEM_VOLTA:
                raise flash.Erro("o zbridge partiu, mas nao guardou o original. Nao desligue o hub; veja docs/07-voltar-ao-original.md")
            if no_bootloader(con):
                raise flash.Erro("o zbridge travou e o hub voltou ao console do bootloader. Nao desligue o hub; veja docs/07-voltar-ao-original.md")
            raise flash.Erro("o hub nao deu sinal em 4 min. Nao desligue; veja docs/07-voltar-ao-original.md")
        finally:
            con.fechar()
    except (flash.Erro, OSError, ValueError, struct.error, SystemExit) as e:
        if isinstance(e, SystemExit) and not isinstance(e.code, str):
            raise
        print("\nPAROU:", e, file=sys.stderr)
        if apagou:
            print("O hub esta sem programa: deixe ligado e rode de novo.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
