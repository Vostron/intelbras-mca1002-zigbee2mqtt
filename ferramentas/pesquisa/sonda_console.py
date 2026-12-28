#!/usr/bin/env python3
"""Descobre como o console do hub responde. So manda comandos que leem ou listam.

Mostra apenas palavras de uma lista conhecida; todo o resto vira "~", para que
a senha do Wi-Fi nunca apareca.
"""

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from copia_flash_wifi import Console, Erro

COMANDOS = ("?", "sysinfo", "md=30000000,10", "AT+H", "md=30000000,10")
CONHECIDAS = set("""password is wrong Enter enter the Please please input login Command command not found
error ERROR fail invalid Usage usage Custom Cli Cmd cmd meminfo sysinfo cmd_log cmd_tag cmd_show test
md OK AT size address total SRAM System System information mcu clk xtal bus xip mode info ICache DCache
Enable Task Name Priority help unknown permission denied lock locked unlock regr regw AT+H""".split())
PALAVRA = re.compile(r"[A-Za-z_][A-Za-z_+]*|[^A-Za-z_]+")
DUMP = re.compile(r"^\d{8}: (?:[0-9a-f]{2} ){1,10}$")


def mascara(texto):
    saida = []
    for linha in re.split(r"[\r\n]+", texto):
        if not linha.strip():
            continue
        if DUMP.match(linha) or re.fullmatch(r"md 0x[0-9a-f]+ 0x[0-9a-f]+", linha):
            saida.append(linha)
            continue
        partes = []
        for p in PALAVRA.findall(linha):
            if p in CONHECIDAS or re.fullmatch(r"AT\+[A-Z_]+", p):
                partes.append(p)
            elif p.isalpha() or "_" in p or "+" in p:
                partes.append("~")
            else:
                partes.append(re.sub(r"[^\s?>=:,.()\[\]!-]+", "~", p))
        saida.append(re.sub(r"~(?:\s*~)+", "~", "".join(partes))[:100])
    return saida


def ouvir(con, silencio, limite):
    buf, fim, ultimo = bytearray(), time.monotonic() + limite, time.monotonic()
    while time.monotonic() < fim and time.monotonic() - ultimo < silencio:
        d = con.ler(0.05)
        if d:
            buf += d
            ultimo = time.monotonic()
    return buf.decode("latin-1")


def contar(titulo, texto, linhas=60):
    print("%s: %d bytes, prompt=%s" % (titulo, len(texto), "sim" if "?>" in texto else "nao"))
    m = mascara(texto)
    for x in m[:linhas]:
        print("    |", x)
    if len(m) > linhas:
        print("    | (mais %d linhas)" % (len(m) - linhas))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--porta", default="/dev/ttyACM0")
    args = a.parse_args()
    try:
        con = Console(args.porta)
        try:
            contar("Parado por 3 s", ouvir(con, 3, 3))
            con.escrever(b"\r")
            contar("Enter", ouvir(con, 0.5, 3))
            for c in COMANDOS:
                eco = 0
                for letra in c.encode():
                    con.escrever(bytes([letra]))
                    if c == "?":
                        break
                    if chr(letra) in ouvir(con, 0.06, 0.3):
                        eco += 1
                if c != "?":
                    print("Eco de %r: %d de %d letras" % (c, eco, len(c)))
                    con.escrever(b"\r")
                resposta = ouvir(con, 1.0, 6)
                if c == "?" and "?>" not in resposta:
                    con.escrever(b"\r")
                    resposta += ouvir(con, 1.0, 6)
                contar("Resposta a %r" % c, resposta)
        finally:
            con.fechar()
    except (Erro, OSError) as e:
        print("PAROU:", e)
        return 2
    print("FIM DA SONDA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
