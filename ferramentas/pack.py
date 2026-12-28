#!/usr/bin/env python3
"""Monta o pacote de instalação: o zbridge com o firmware original e os sons do SEU hub dentro.

  python3 pack.py zbridge_xip1.bin copia.bin zbridge_ota.bin

Os sons são os do fabricante e saem da sua cópia da flash (precisa do ffmpeg). Sem --sons, o programa põe todos os que
cabem na instalação pela rede. Quem grava pelo console do bootloader pode pedir --sons todos.

O pacote leva o programa original do hub, que é do fabricante: ele serve só para o seu aparelho. Não publique.
"""

import argparse
import hashlib
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from littlefs_hub import FOLGA, Area, blocos_de  # noqa: E402

SECTOR = 4096
XIP = 0x30000000
MAGIC = 0xEDD1E164
MARK = b"zbridge-original"
FLASH_SIZE = 4 << 20
PROGRAM, FILES = 0x21000, 0x221000
OTA_MAGIC = 0x84848711

SOUNDS_MARK = b"zbridge-hub-som\0"
FRAME, FRAME_SAMPLES = 288, 576
# Posição, tamanho e sha256 de cada som dentro do 001.mp3 do hub
SIREN = (0xE8E0, 0x1E60, "7807001b305e6589b52a34cda313f90a817f29abb1dd69b401acb5d4ddb99134")
START = (0x9480, 0x4380, "3312e6f3c542841aa64980bc34c2596f7a4ad5460b5df01623013dc286970941")
CHOICES = ("nenhum", "sirene", "todos")  # na ordem da tabela da imagem: a posição é a quantidade de sons


def original_program(dump):
    if len(dump) != FLASH_SIZE:
        raise SystemExit(f"a cópia tem {len(dump)} bytes, e não 4 MiB")
    program, second, magic = struct.unpack_from("<3I", dump, 0x24)
    if magic != MAGIC or (program, second) != (XIP + PROGRAM, XIP + FILES):
        raise SystemExit("o cabeçalho da cópia não é o do hub: o mapa da flash é outro")
    if dump[0x10000:0x10004] != b"\xff" * 4:
        raise SystemExit("a cópia foi feita com uma atualização pendente")
    area = dump[PROGRAM:FILES]
    if MARK in area:
        raise SystemExit("esta cópia já tem o zbridge: use a que você fez com o programa original")
    fill = area[-1:]
    size = len(area.rstrip(fill))
    return area[:size + -size % SECTOR], fill


def decode(mp3):
    command = ["ffmpeg", "-v", "error", "-f", "mp3", "-i", "pipe:", "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:"]
    try:
        sound = subprocess.run(command, input=mp3, stdout=subprocess.PIPE, check=True).stdout
    except FileNotFoundError:
        raise SystemExit("falta o ffmpeg: instale, ou use --sons nenhum") from None
    if len(sound) != len(mp3) // FRAME * FRAME_SAMPLES * 2:
        raise SystemExit("o ffmpeg não devolveu o som inteiro")
    return sound


def original_sounds(files):
    """A sirene e o som de ligar, em 16 kHz, 16 bits e um canal. Lista vazia se o hub tem outros sons."""
    for _, size, last in files.arquivos():
        if last is None or size < SIREN[0] + SIREN[1]:
            continue
        data = files.conteudo(size, last)
        mp3 = [data[at:at + length] for at, length, _ in (SIREN, START)]
        if [hashlib.sha256(sound).hexdigest() for sound in mp3] == [SIREN[2], START[2]]:
            # A sirene repete sem parar: a segunda volta já sai com a emenda certa.
            twice = decode(mp3[0] * 2)
            return [twice[len(twice) // 2:], decode(mp3[1])]
    return []


def add_sounds(image, sounds):
    if image.count(SOUNDS_MARK) != 1:
        raise SystemExit("a imagem não tem o lugar dos sons")
    at = image.index(SOUNDS_MARK) + len(SOUNDS_MARK)
    if image[at:at + 16] != bytes(16):
        raise SystemExit("a imagem já tem sons")
    table = b""
    data = image.ljust(len(image) + len(image) % 2, b"\xff")
    for sound in sounds:
        table += struct.pack("<2I", len(data), len(sound) // 2)
        data += sound
    return data[:at] + table + data[at + len(table):]


def pack(image, original, fill):
    """O original vai depois da nossa imagem, com os sons, e é ele que o bootloader regrava na volta."""
    if image.count(MARK) != 1:
        raise SystemExit("a imagem não tem o lugar do firmware original")
    image += b"\xff" * (-len(image) % SECTOR)
    # A cópia da volta tem só o tamanho do original: cobrir também o fim do pacote enchia a área de arquivos do hub.
    total = len(original) + -len(original) % SECTOR
    digest = hashlib.md5(original.ljust(total, fill)).digest()
    at = image.index(MARK) + len(MARK)
    descriptor = struct.pack("<4I16s", len(image), len(original), total, fill[0], digest)
    if image[at:at + len(descriptor)] != bytes(len(descriptor)):
        raise SystemExit("a imagem já foi empacotada")
    return image[:at] + descriptor + image[at + len(descriptor):] + original


def ota(payload):
    return struct.pack("<5I", OTA_MAGIC, len(payload), 0, 1, 0) + hashlib.md5(payload).hexdigest().encode() + b"0" * 32 + payload


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("imagem")
    parser.add_argument("copia")
    parser.add_argument("saida")
    parser.add_argument("--sons", choices=CHOICES)
    args = parser.parse_args()
    with open(args.imagem, "rb") as file:
        image = file.read()
    with open(args.copia, "rb") as file:
        dump = file.read()
    original, fill = original_program(dump)
    files = Area(dump[FILES:])
    sounds = [] if args.sons == "nenhum" else original_sounds(files)
    if args.sons in ("todos", "sirene") and not sounds:
        raise SystemExit("os sons deste hub não são os que este programa conhece: use --sons nenhum")

    free = files.livres()
    for count in [CHOICES.index(args.sons)] if args.sons else range(len(sounds), -1, -1):
        payload = pack(add_sounds(image, sounds[:count]), original, fill)
        left = free - blocos_de(len(payload))
        if left >= FOLGA:
            break
    if len(payload) > FILES - PROGRAM:
        raise SystemExit(f"o pacote de {len(payload)} bytes não cabe na área do programa")
    if free - blocos_de(len(original)) < FOLGA:
        raise SystemExit("a área de arquivos do hub não tem lugar para guardar o programa original: a volta não funcionaria")
    with open(os.open(args.saida, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(ota(payload))
    print(f"zbridge {len(image)} bytes, original {len(original)} bytes, pacote {len(payload)} bytes, sons: {CHOICES[count]}")
    print("sha256 do pacote", hashlib.sha256(ota(payload)).hexdigest())
    if left >= FOLGA:
        print(f"PACOTE PRONTO. Serve para o instala_ota.py: cabe na área de arquivos do hub e sobram {left} blocos")
    else:
        print("PACOTE PRONTO, mas só para o grava_zbridge.py: pela rede ele não cabe na área de arquivos do hub")


if __name__ == "__main__":
    main()
