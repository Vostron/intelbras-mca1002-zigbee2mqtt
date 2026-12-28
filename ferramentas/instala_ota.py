#!/usr/bin/env python3
"""Instala o zbridge pelo caminho de atualizacao do proprio hub (AT+OTA*), com o console na J1.

  python3 instala_ota.py zbridge_ota.bin --hub IP_DO_HUB             so confere tudo, nao grava nada
  python3 instala_ota.py zbridge_ota.bin --hub IP_DO_HUB --gravar    instala

O hub tem de alcancar este computador na porta 8070: libere no firewall. Ele baixa o pacote, confere o MD5, reinicia,
e o bootloader confere de novo e grava so a area do programa. Uma queda de energia em qualquer ponto nao
estraga nada: antes do reinicio o hub segue como esta, depois dele o bootloader recomeca ao religar.
"""

import argparse
import hashlib
import http.server
import os
import re
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import copia_flash_wifi as flash  # noqa: E402
from volta_xmodem import no_bootloader  # noqa: E402

PORTA_HTTP = 8070


class Entrega(http.server.BaseHTTPRequestHandler):
    """Entrega so o pacote, so ao hub."""

    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, formato, *args):
        print("%s %s" % (self.client_address[0], formato % args), flush=True)

    def handle(self):
        if self.client_address[0] != self.server.hub:
            print("recusado: %s nao e o hub" % self.client_address[0], flush=True)
            return
        super().handle()

    def do_GET(self):
        d = self.server.pacote
        if self.path != "/zbridge.bin":
            self.send_error(404)
            return
        m = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
        ini, fim = (int(m[1]), min(int(m[2]), len(d) - 1)) if m else (0, len(d) - 1)
        if ini > fim:
            self.send_error(416)
            return
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        if m:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (ini, fim, len(d)))
        self.send_header("Content-Length", str(fim - ini + 1))
        self.end_headers()
        for pos in range(ini, fim + 1, 65536):
            self.wfile.write(d[pos:min(pos + 65536, fim + 1)])
            if fim - ini > 65536:
                print("%d%%" % (100 * min(pos + 65536, fim + 1) // len(d)), flush=True)
        if fim == len(d) - 1:
            print("PACOTE ENTREGUE", flush=True)


def confere_pacote(p):
    marca, tamanho = struct.unpack_from("<2I", p)
    if marca != 0x84848711 or tamanho != len(p) - 84 or p[20:52].decode() != hashlib.md5(p[84:]).hexdigest():
        raise flash.Erro("o pacote esta estragado ou nao foi montado pelo pack.py")
    ini = p.index(b"zbridge-original", 84) + 16
    onde, original, total, enche = struct.unpack_from("<4I", p, ini)
    completo = p[84 + onde:].ljust(total, bytes([enche & 0xFF]))
    if original == 0 or onde + original != tamanho or hashlib.md5(completo).digest() != p[ini + 16:ini + 32]:
        raise flash.Erro("o pacote nao leva o programa original dentro; nao instale")
    return onde, original


def meu_ip(hub):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((hub, 9))
        return s.getsockname()[0]


def manda(con, comando, espera, limite):
    """Digita e espera uma das respostas. Nunca mostra o texto cru, que pode ter a senha do Wi-Fi."""
    con.limpar_linha()
    con.escrever(comando.encode() + b"\r")
    visto, fim, ultimo = b"", time.monotonic() + limite, None
    while time.monotonic() < fim:
        visto = (visto + con.ler(0.1))[-4096:]
        for p in re.findall(rb"percentage: (\d+)[\r\n]", visto):
            if int(p) // 10 != ultimo:
                ultimo = int(p) // 10
                print("baixando: %d%%" % int(p), flush=True)
        for texto in espera:
            if texto in visto:
                return texto
        if b"Command not found" in visto:
            break
    return None


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("pacote")
    a.add_argument("--hub", required=True)
    a.add_argument("--porta", default="/dev/ttyACM0")
    a.add_argument("--gravar", action="store_true")
    args = a.parse_args()
    con = servidor = None
    try:
        with open(args.pacote, "rb") as f:
            pacote = f.read()
        onde, original = confere_pacote(pacote)
        print("pacote: ok, zbridge %d bytes + original %d bytes" % (onde, original))
        ip = meu_ip(args.hub)
        print("o hub vai baixar de http://%s:%d/zbridge.bin" % (ip, PORTA_HTTP))
        servidor = http.server.ThreadingHTTPServer(("", PORTA_HTTP), Entrega)
        servidor.pacote, servidor.hub = pacote, args.hub
        con = flash.Console(args.porta)
        if no_bootloader(con) or not con.prompt():
            raise flash.Erro("o console do programa original nao respondeu")
        print("console do hub: ok")
        if not args.gravar:
            print("TUDO PRONTO. Nada foi gravado.")
            return 0
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        for comando in ("AT+OTASETSERVER=%s,%d,0" % (ip, PORTA_HTTP), "AT+OTASETPARAM=zbridge"):
            nome = comando.split("=")[0].encode()
            if manda(con, comando, [nome + b"=OK"], 5) is None:
                raise flash.Erro("o hub nao aceitou %s; nada foi gravado" % nome.decode())
        r = manda(con, "AT+OTASTART", [b"ota pass: 0", b"ota fail"], 600)
        if r != b"ota pass: 0":
            raise flash.Erro("o hub nao baixou o pacote e segue com o programa original. Confira o firewall deste computador")
        print("pacote conferido pelo hub. Reiniciando: nao desligue nada, leva uns 5 min", flush=True)
        r = manda(con, "AT+OTAREBOOT", [b"trial:", b"WARNING: could not", b"Enter meta interface", b"fota err"], 600)
        if r == b"trial:":
            print("ZBRIDGE NO AR, EM TESTE")
            return 0
        if r is None and no_bootloader(con):
            r = b"Enter meta interface"
        raise flash.Erro({
            b"WARNING: could not": "o zbridge partiu, mas nao guardou o original. Nao desligue o hub; veja docs/07-voltar-ao-original.md",
            b"Enter meta interface": "o zbridge travou e o hub parou no console do bootloader. Nao desligue o hub e rode o volta_xmodem.py",
            b"fota err": "o bootloader recusou o pacote. O hub deve voltar com o programa original",
        }.get(r, "o hub nao deu sinal em 10 min. Nao desligue; veja docs/07-voltar-ao-original.md"))
    except (flash.Erro, OSError, ValueError, struct.error) as e:
        print("\nPAROU:", e, file=sys.stderr)
        return 2
    finally:
        if con:
            con.fechar()
        if servidor:
            servidor.server_close()


if __name__ == "__main__":
    sys.exit(main())
