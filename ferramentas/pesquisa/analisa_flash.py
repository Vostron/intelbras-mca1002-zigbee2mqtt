#!/usr/bin/env python3
"""Le uma copia da flash do Wi-Fi e mostra so fatos do programa, nunca dados do dono.

Textos livres saem apenas da area do bootloader (primeiros 64 KiB), que e igual em
todo aparelho. Do resto saem numeros, hashes e a presenca de textos ja conhecidos.
"""

import hashlib
import math
import re
import struct
import sys
from collections import Counter

BOOT = 0x10000
CONHECIDOS = """AT+OTASETSERVER AT+OTASETPARAM AT+OTASTART AT+OTASTOP AT+OTAREBOOT AT+USER_FLASH AT+USER_RAW
AT+FSRESET AT+UART_CONFIG AT+EFUSE_READ_MAC AT+EFUSE_WRITE_MAC AT+CFGPARSER regr regw ota.bin ota_info.bin
littlefs spiffs lzma LZMA|hdr magic|check_magic ver err|OTA Verify SUCCES|OTA Reboot SUCCESS|encrypt1 from
|fota option|Range: |ZigbeeComm|VoicePlay|SmartLink|password is wrong|Enter the password|easy4ip|imou|dahua
|Dahua|meta_flash_dump|Enter meta interface|xmodem begin|REXENSE|Rexense|hsuart|UART1|UART2"""


def lista():
    for linha in CONHECIDOS.split("\n"):
        partes = linha.split("|")
        for p in ([partes[0]] if partes[0].startswith(" ") or " " not in partes[0] else partes[0].split()) + partes[1:]:
            if p:
                yield p


def u32(d, pos):
    return struct.unpack_from("<I", d, pos)[0]


def entropia(b):
    n = len(b)
    return -sum(c / n * math.log2(c / n) for c in Counter(b).values()) + 0.0


def fim_usado(d, ini, fim):
    while fim > ini and d[fim - 4096:fim] == b"\xff" * 4096:
        fim -= 4096
    return fim


def main():
    d = open(sys.argv[1], "rb").read()
    print("tamanho %d, sha256 %s" % (len(d), hashlib.sha256(d).hexdigest()))
    xip1, xip2 = u32(d, 0x24) & 0xFFFFFF, u32(d, 0x28) & 0xFFFFFF
    print("programa 1 em 0x%06x, programa 2 em 0x%06x" % (xip1, xip2))
    print("palavra em 0x801c: 0x%08x" % u32(d, 0x801C))
    print("ota_data 0x%x: %s" % (BOOT, d[BOOT:BOOT + 16].hex(" ", 4)))
    print("inicio do programa 1: %s" % d[xip1:xip1 + 32].hex(" ", 4))
    b = d[xip2:xip2 + 32]
    print("inicio em 0x%06x: %s" % (xip2, b.hex(" ", 4) if b"littlefs" in b or set(b) == {255} else "outro conteudo"))
    usado = fim_usado(d, xip1, min(xip2, len(d)))
    print("programa 1 ocupa ate 0x%06x (%d KiB)" % (usado, (usado - xip1) >> 10))
    print("sha256 do bootloader", hashlib.sha256(d[:BOOT]).hexdigest())
    print("sha256 do programa 1", hashlib.sha256(d[xip1:usado]).hexdigest())

    print("\nMAPA (64 KiB cada: %% usado, entropia)")
    linha = []
    for p in range(0, len(d), BOOT):
        b = d[p:p + BOOT]
        linha.append("%06x %3d%% %.1f" % (p, 100 - 100 * b.count(0xFF) // len(b), entropia(b)))
        if len(linha) == 4:
            print("  " + " | ".join(linha))
            linha = []

    print("\nPARAMETROS (setores de 4 KiB com dados)")
    for p in range(BOOT, xip1, 4096):
        n = 4096 - d[p:p + 4096].count(0xFF)
        if n:
            print("  0x%06x: %d bytes diferentes de FF" % (p, n))

    print("\nVERSOES DE BIBLIOTECA E DATAS")
    vistos = Counter(m.group(1).decode() for m in re.finditer(rb"#VERSION_START# ([\w.\- ]{4,60}) #VERSION_END#", d))
    for v in sorted(vistos):
        print("  %s (x%d)" % (v, vistos[v]))
    datas = Counter(m.group(0).decode() for m in re.finditer(
        rb"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [ \d]\d 20[12]\d", d[:usado]))
    print("  datas de compilacao:", ", ".join("%s x%d" % x for x in datas.most_common(8)))
    for m in list(re.finditer(rb"SSV\.[\w.\-]{4,80}", d[:usado]))[:4]:
        print("  0x%06x %s" % (m.start(), m.group(0).decode()))

    print("\nTEXTOS CONHECIDOS (primeira posicao, quantidade)")
    for t in lista():
        b = t.encode()
        print("  %-24s %s" % (t, "0x%06x x%d" % (d.find(b), d.count(b)) if b in d else "ausente"))

    print("\nAREA DE ARQUIVOS")
    achou = [m.start() for m in re.finditer(rb"littlefs", d)]
    print("  'littlefs' em:", " ".join("0x%06x" % x for x in achou[:12]) or "nenhum")
    for x in achou:
        if x >= xip2 and x % 4096 == 8:
            versao, bloco, n = struct.unpack_from("<3I", d, x + 12)
            print("  superbloco 0x%06x: versao 0x%08x, bloco %d, quantidade %d" % (x - 8, versao, bloco, n))

    print("\nTEXTOS DO BOOTLOADER")
    for m in re.finditer(rb"[\x20-\x7e]{5,}", d[:BOOT]):
        print("  %05x %s" % (m.start(), m.group(0).decode()[:110]))


if __name__ == "__main__":
    main()
