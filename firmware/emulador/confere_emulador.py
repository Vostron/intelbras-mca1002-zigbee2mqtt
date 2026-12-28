#!/usr/bin/env python3
"""Roda o zbridge no emulador com a copia da flash do seu hub: a mesma imagem que o grava_zbridge.py vai gravar.

  python3 confere_emulador.py zbridge_ota.bin copia.bin

Antes, compile o emulador com o compila.sh, a partir do mesmo SDK que gerou o zbridge do pacote.
Nao abre a serial nem toca no hub. Serve para pegar erro do nosso programa com os parametros e os arquivos deste hub (radio, MAC,
pinos, littlefs); o radio Wi-Fi, a serial do Zigbee e os tempos do chip ele nao prova. Leva menos de 1 minuto.
"""

import os
import re
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "..", "ferramentas"))
from grava_zbridge import FICOU, FIM, INICIO, NO_AR, imagem  # noqa: E402
from pack import SOUNDS_MARK  # noqa: E402


def roda(flash, pasta, segundos, *mais):
    entra, sai = os.path.join(pasta, "entra.bin"), os.path.join(pasta, "sai.bin")
    with open(entra, "wb") as f:
        f.write(flash)
    r = subprocess.run([os.path.join(AQUI, "emu"), "-s", os.path.join(AQUI, "syms.txt"), "-f", entra, "-o", sai,
                        "-t", str(segundos), *mais], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    with open(sai, "rb") as f:
        return r.stdout.replace(b"\0", b""), f.read()


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    with open(sys.argv[1], "rb") as p, open(sys.argv[2], "rb") as c:
        copia = c.read()
        gravada = imagem(p.read(), copia)
    certo = True

    def confere(o_que, ok):
        nonlocal certo
        certo = certo and ok
        print("%s  %s" % ("ok  " if ok else "ERRO", o_que), flush=True)

    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(sys.argv[2]))) as pasta:
        for nome, mais in (("tempos comuns", ()), ("flash lenta", ("-e", "400", "-p", "3", "-V"))):
            log, depois = roda(gravada, pasta, 60 if not mais else 260, "-C", "35" if not mais else "230", "-c", "status@", *mais)
            print("==", nome)
            trava = re.search(rb"\*\*\* t=\S+ s pc=\w+ [^\n]*", log)
            confere("nenhuma trava" + (": " + trava[0].decode("latin1") if trava else ""), not trava)
            confere("guardou o original e armou a volta", NO_AR in log and depois[0x10000:0x10004] == b"\x01\0\0\0")
            confere("soltou a saida de emergencia no fim", b"armadilha desligada, aviso" in log)
            confere("chegou ao prompt e respondeu ao status", b"not configured" in log and b"zbridge_heap_free_bytes" in log)
            confere("so mexeu no aviso e nos arquivos", depois[:0x10000] == gravada[:0x10000] and depois[0x11000:FIM] == gravada[0x11000:FIM])
            confere("nao acessou a flash ocupada", b" 0 acessos a flash ocupada" in log)
        print("== ja aprovado com keep")
        _, aprovada = roda(gravada, pasta, 45, "-C", "35", "-c", "keep@")
        log, depois = roda(aprovada, pasta, 20, "-C", "12", "-c", "status@")
        confere("parte aprovado, sem armar a volta", FICOU in log and NO_AR not in log and depois[0x10000:0x10004] != b"\x01\0\0\0")
        confere("chegou ao prompt e respondeu ao status", b"zbridge_heap_free_bytes" in log and b"zbridge_trial 0" in log)
        confere("nao mexeu no programa", depois[:0x10000] + depois[0x11000:FIM] == aprovada[:0x10000] + aprovada[0x11000:FIM])
        sons = gravada.index(SOUNDS_MARK) + len(SOUNDS_MARK)
        if any(gravada[sons:sons + 8]):
            print("== sirene")
            log, _ = roda(aprovada, pasta, 18, "-C", "12", "-c", "siren on 1 10@")
            confere("som pela saida de audio, com o amplificador ligado", b"amplificador ligado, GPIO14 no audio" in log)
            confere("calou sozinha e desligou o amplificador", re.search(rb"GPIO16 baixo\]\s*\[\S+ som: fim", log) is not None)
            confere("nenhuma trava", b"*** t=" not in log)
        else:
            print("== pacote sem sons: sirene nao testada")
    confere("radio, MAC, pinos e arquivos da imagem sao os da copia", gravada[:INICIO] + gravada[FIM:] == copia[:INICIO] + copia[FIM:])
    print("PODE GRAVAR" if certo else "NAO GRAVE: abra uma issue com esta saida")
    return 0 if certo else 1


if __name__ == "__main__":
    sys.exit(main())
