#!/usr/bin/env python3
"""Copia a flash do chip Wi-Fi (SV32WB06) do hub MCA 1002 pelo console do J1.

So le. O unico comando que este programa digita no hub e "md=<endereco>,<tamanho>".
O console nao tem eco e mistura log nas respostas. Por isso so vale a linha de dados
inteira, dentro de uma resposta que repete o endereco e o tamanho pedidos; o que
faltar e pedido de novo. O texto cru da serial nunca vai para a tela nem para arquivo: o log de boot do hub
mostra a senha do Wi-Fi.
"""

import argparse
import errno
import fcntl
import hashlib
import os
import re
import select
import struct
import sys
import termios
import time

BASE = 0x30000000
JANELA = 0x01000000
SETOR = 4096
PROMPT = b"?>"
BLOCO = 1024
LINHA = re.compile(rb"(\d{8}): ((?:[0-9a-f]{2} ){1,10})")
MAGICA = 0xEDD1E164
COMANDO = re.compile(r"^md=3[0-9a-f]{7},[0-9a-f]{1,4}$")


class Erro(Exception):
    pass


class Console:
    def __init__(self, porta):
        self.motivo = ""
        self.fd = os.open(porta, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, termios.TIOCEXCL)
        a = termios.tcgetattr(self.fd)
        a[0] = 0
        a[1] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[3] = 0
        a[4] = a[5] = termios.B115200
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def fechar(self):
        os.close(self.fd)

    def ler(self, espera):
        pronto, _, _ = select.select([self.fd], [], [], espera)
        if not pronto:
            return b""
        try:
            dados = os.read(self.fd, 4096)
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return b""
            raise Erro("a porta serial sumiu (cabo USB da YD?)") from e
        if not dados:
            raise Erro("a porta serial sumiu (cabo USB da YD?)")
        return dados

    def escrever(self, dados):
        while dados:
            _, pronto, _ = select.select([], [self.fd], [], 2)
            if not pronto:
                raise Erro("a porta serial nao aceita escrita")
            dados = dados[os.write(self.fd, dados):]

    def calar(self, silencio=0.15, limite=3.0):
        fim = time.monotonic() + limite
        while time.monotonic() < fim:
            if not self.ler(silencio):
                return True
        return False

    def esperar(self, marca, limite):
        buf = bytearray()
        fim = time.monotonic() + limite
        while time.monotonic() < fim:
            buf += self.ler(0.05)
            if marca in buf:
                return bytes(buf)
        return None

    def limpar_linha(self):
        self.escrever(b"\x7f" * 40)
        self.calar()

    def prompt(self):
        self.limpar_linha()
        self.escrever(b"\r")
        return self.esperar(PROMPT, 2.0) is not None

    def pedir(self, desloc, tam, ritmo):
        """Manda um md e devolve {posicao: bytes} com as linhas que vieram inteiras."""
        comando = "md=%08x,%x" % (BASE + desloc, tam)
        if not COMANDO.match(comando):
            raise Erro("comando recusado pelo programa: " + comando)
        self.calar(0.03, 1.0)
        if ritmo:
            for letra in comando.encode():
                self.escrever(bytes([letra]))
                time.sleep(ritmo)
            self.escrever(b"\r")
        else:
            self.escrever(comando.encode() + b"\r")
        cab = re.compile(rb"md 0x%x 0x%x[\r\n]" % (BASE + desloc, tam))
        buf = bytearray()
        ultimo = time.monotonic()
        fim = ultimo + 1.0 + tam * 4.2 / 11520 * 2
        while time.monotonic() < fim:
            d = self.ler(0.05)
            if d:
                buf += d
                ultimo = time.monotonic()
                if b"md=OK" in buf[-len(d) - 8:]:
                    break
            elif buf and time.monotonic() - ultimo > 0.25:
                break
        if not cab.search(buf):
            self.motivo = ("o hub nao conhece o comando md" if b"Command not found" in buf
                           else "o hub nao confirmou o comando md")
            return {}
        self.motivo = "a resposta veio sempre misturada com log"
        achado = {}
        for linha in re.split(rb"[\r\n]+", cab.split(bytes(buf), maxsplit=1)[1]):
            m = LINHA.fullmatch(linha)
            if m:
                pos, dados = int(m.group(1)), bytes.fromhex(m.group(2).decode())
                if pos % 10 == 0 and pos < tam and len(dados) == min(10, tam - pos):
                    achado[pos] = dados
        return achado

    def ler_firme(self, desloc, tam, tentativas=10):
        dados, falta = bytearray(tam), set(range(tam))
        n = 0
        while falta:
            antes = len(falta)
            for ini, fim in trechos(falta):
                for pos, d in self.pedir(desloc + ini, fim - ini, 0.005 if n else 0).items():
                    dados[ini + pos:ini + pos + len(d)] = d
                    falta.difference_update(range(ini + pos, ini + pos + len(d)))
            if len(falta) < antes:
                n = 0 if n < 2 else 1
                continue
            n += 1
            if n >= tentativas:
                raise Erro("%s (trecho 0x%06x)" % (self.motivo, desloc))
            time.sleep(min(0.1 * 2 ** n, 10))
            self.prompt()
        return bytes(dados)


def trechos(falta):
    """Junta as posicoes que faltam em pedidos; buracos de ate 100 bytes vao no mesmo."""
    saida = []
    for i in sorted(falta):
        if saida and i - saida[-1][1] <= 100:
            saida[-1][1] = i + 1
        else:
            saida.append([i, i + 1])
    return saida


def tamanho_flash(con):
    """A flash se repete depois do fim. Compara o inicio com cada potencia de 2."""
    base = con.ler_firme(0, 256)
    if len(set(base)) < 8:
        raise Erro("o inicio da memoria lida nao parece um programa")
    for mib in (1, 2, 4, 8):
        if con.ler_firme(mib << 20, 256) == base:
            return mib << 20
    return JANELA


def cabecalho(dados):
    """Cabecalho do bootloader no SDK. Com assinatura (secure boot), ele vem 64 bytes depois."""
    for inicio, assinado in ((0x24, "nao"), (0x64, "SIM")):
        xip1, xip2, magica, tam, xtal, bits, mhz = struct.unpack_from("<7I", dados, inicio)
        if magica == MAGICA:
            return ("Cabecalho do SDK reconhecido: assinado=%s, programa 1 em 0x%06x, programa 2 em 0x%06x, "
                    "bootloader de %d KiB, cristal %d MHz, flash a %d MHz"
                    % (assinado, xip1 - BASE, xip2 - BASE, tam >> 10, xtal, mhz))
    return "Cabecalho do SDK NAO reconhecido"


def cmd_teste(con, args):
    a = con.ler_firme(0, 256)
    b = con.ler_firme(0, 256)
    if a != b:
        raise Erro("duas leituras do mesmo trecho deram diferente")
    print("LEITURA FUNCIONA: 256 bytes lidos duas vezes, iguais.")
    print("Primeiros 128 bytes:", a[:128].hex())
    print(cabecalho(a))
    tam = tamanho_flash(con)
    print("Tamanho aparente da flash: %d MiB" % (tam >> 20))
    inicio = time.monotonic()
    for i in range(0, 8 * BLOCO, BLOCO):
        con.ler_firme(0x10000 + i, BLOCO)
    print("Tempo estimado por copia: %d min" % ((time.monotonic() - inicio) / (8 * BLOCO) * tam / 60 + 1))


def cmd_copiar(con, args):
    tam = tamanho_flash(con)
    fd = os.open(args.arquivo, os.O_RDWR | os.O_CREAT, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "r+b") as f:
        pos = f.seek(0, os.SEEK_END) // SETOR * SETOR
        if pos > tam:
            raise Erro("o arquivo ja e maior que a flash; use outro nome")
        f.truncate(pos)
        if pos:
            print("Continuando de onde parou: 0x%06x" % pos)
        inicio, partida, dito = time.monotonic(), pos, -1
        while pos < tam:
            setor = b"".join(con.ler_firme(pos + i, BLOCO) for i in range(0, SETOR, BLOCO))
            f.seek(pos)
            f.write(setor)
            f.flush()
            pos += SETOR
            if 100 * pos // tam > dito:
                dito = 100 * pos // tam
                taxa = (pos - partida) / (time.monotonic() - inicio)
                print("%s  %3d%%  faltam %d min" % (time.strftime("%H:%M:%S"), dito, (tam - pos) / taxa / 60 + 0.99),
                      flush=True)
        f.seek(0)
        soma = hashlib.sha256(f.read()).hexdigest()
    print("COPIA COMPLETA: %d bytes" % tam)
    print("sha256", soma)


def cmd_comparar(args):
    with open(args.a, "rb") as f:
        a = f.read()
    with open(args.b, "rb") as f:
        b = f.read()
    if len(a) != len(b):
        raise Erro("tamanhos diferentes: %d e %d" % (len(a), len(b)))
    dif = [i for i in range(0, len(a), SETOR) if a[i:i + SETOR] != b[i:i + SETOR]]
    if not dif:
        print("IGUAIS:", hashlib.sha256(a).hexdigest())
        return 0
    print("DIFERENTES em %d de %d setores:" % (len(dif), len(a) // SETOR))
    print(" ".join("0x%06x" % i for i in dif[:64]))
    return 1


def main():
    p = argparse.ArgumentParser(description="Copia a flash do chip Wi-Fi pelo J1. So le.")
    s = p.add_subparsers(dest="acao", required=True)
    t = s.add_parser("teste", help="le 256 bytes e descobre o tamanho")
    c = s.add_parser("copiar", help="copia a flash inteira para um arquivo")
    for x in (t, c):
        x.add_argument("--porta", default="/dev/ttyACM0")
    c.add_argument("arquivo")
    d = s.add_parser("comparar", help="compara duas copias")
    d.add_argument("a")
    d.add_argument("b")
    args = p.parse_args()
    try:
        if args.acao == "comparar":
            return cmd_comparar(args)
        con = Console(args.porta)
        try:
            if not con.prompt():
                raise Erro("o console nao respondeu. Confira os fios do J1 e se o hub ja terminou de ligar")
            print("Console respondeu.")
            (cmd_teste if args.acao == "teste" else cmd_copiar)(con, args)
        finally:
            con.fechar()
    except (Erro, OSError) as e:
        print("\nPAROU:", e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrompido. Rode o mesmo comando para continuar.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
