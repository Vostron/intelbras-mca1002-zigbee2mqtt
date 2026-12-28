#!/usr/bin/env python3
"""Diz se o seu hub e igual ao que este guia conhece, olhando so a copia da flash.

  python3 confere_copia.py copia.bin

Nao toca no hub e nao mostra nada seu: saem nomes e tamanhos de arquivos, com numeros longos trocados por ***.
Sem o RESULTADO: PODE SEGUIR, nao grave nada.
"""

import hashlib
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from copia_flash_wifi import cabecalho  # noqa: E402
from littlefs_hub import FOLGA, INICIO, Area, blocos_de  # noqa: E402
from pack import original_program, SIREN, START  # noqa: E402

BOOT = 0x10000
# Primeiros 7 bits das instrucoes que levam enderecos, e por isso mudam de uma compilacao para outra
ENDERECO = (0x22, 0x23, 0x2C, 0x24, 0x28, 0x1E, 0x1F, 0x17)
# Funcoes do bootloader do SDK publico: nome, tamanho, inicio da amostra, amostra, hash do que nao leva endereco
TABELA = """_bootloader_start 90 c 4a003c003a0f843c 49e207aa0c28
_ota_move_fast_boot_code 28 10 8064802580500c01 e0384f1a7184
_ota_move_fast_code 2a 12 8064802580500c01 c855178104be
ota_c_code 160 0 3a6f98bcefe88401 8108893b8816
chip_init 122 8 041000334e120008 b4f1ff6c9d69
fota_fs_upgrade c4 0 3bfffcbcefdc8401 5a8c5d35d15c
uart_fw_upgrade 13c 28 f086f006841f100f 4802abe2dd4d
ota_flashctl_bitmode 3c 6 f181f1019e89f281 7ff891d0eb5b
ota_flash_64kblock_erase 6c 0 3a6f98bceff880c0 5570c8044837
ota_flash_sector_erase 6c 0 3a6f98bceff880c0 5570c8044837
ota_flash_page_program 84 0 3a6f9cbceff480e0 f2d4568a77ba
ota_flash_init 34 2c a8893a6f9884dd9e 1c3049e7b2a8
flash_write_enable 40 12 8420a8458421a844 c0c2ae554432
flash_wait_spi_status_register 48 22 b7c0b791a954f481 e23706b636c3
_inbyte 34 1e 841f3a6f98844a00 c38f6588334a
xmodemReceive 2c8 0 3a6fbabceff4363f 6a6de102510c
crc16_ccitt 5e 0 c12d820041100400 91a1e1026447
_block_read 28 e 8810884042209473 ea42b776d75d
_OTA_LIEELEFS_find_and_update_basic 16e 54 04ef800204cf8019 5a6554cb23ee
OTA_LITTLEFS_init ac 5c c8068401ec0c3bff 2c7c7bd4fcf4
OTA_LITTLEFS_find_and_check 142 2c 5a001013fa00b61f 3aeb275a21c5
OTA_LIEELEFS_find_and_update 40 1c c006dd20ec0c3bff 4516473d0347
Cli_Init 26 0 3a6f98bc8420fa44 d0a6c431e6bd
Cli_Start 2f8 20 4e070110000f800b 98fc12a4fd4c
MD5_Init 30 28 a845b640a881dd9e 08781ed47ea0
MD5_Update 90 0 3a6fa8bcb46080c0 dd9edc4e889d
MD5_Final 116 0 3a6fa0bcb46180c1 400372a5ae6a
body c0c 0 3a6fbabcefc4363f df0aafc9a733
lfs_mount 26c 0 3a6facbcef9c80e0 26c54bd24d0c
lfs_file_read 1aa 0 3a6fbabcefdc363f e9caa713400b
lfs_file_opencfg 2ea 0 3a6fb0bcefd88123 a513a3ff64b3
lfs_dir_fetchmatch 61a 0 0500001ab5c20518 55fae5f5f027
lfs_crc 2e 8 0830800140401009 e38d5b984c89
lfs_stat 34 0 3a6f9cbcefd48460 e408503c04d1
lfs_dir_find 1d6 0 3a6fbabcefcc363f e0ef51cbf850
Cmd_Meta 24 1c 8400141100a1dd9e a4497ced5544
Cmd_Meta_reboot 28 c 6600000414008030 c77d3198110a
Cmd_meta_flash_dump 88 0 3a6fa0bce402e93b ad1fd040aee1
Cmd_Meta_backup 92 6a 8400ec083a6f9884 bad50f8b25a4
Cmd_Meta_restore 15a 50 4004180040109800 0fa9b143d118
Cmd_Meta_get ee 6a 84003a6f9884dd9e 448e98fdbf78
flash_write_cfg 50 0 3a6fa0bceff895c4 fa5e3d20600b
Cmd_WriteReg32 48 0 e402e9213a6f9cbc dff5aace11b4"""
# No hub que serviu de base, estas quatro nao batem com as do SDK. Foram lidas uma a uma: as tres primeiras fazem o mesmo,
# e a quarta nao existe nele.
CONHECIDAS = {"ota_c_code", "xmodemReceive", "Cli_Start", "Cmd_meta_flash_dump"}
ATUALIZACAO = (b"AT+OTASETSERVER", b"AT+OTASETPARAM", b"AT+OTASTART", b"AT+OTAREBOOT")
PINOS, FIM_PINOS, TAMANHO_PINOS = 0x50414453, 0x50414445, 496
UART2_36_37 = 18  # bit da tabela de pinos que poe a UART2 no GPIO36 (entra) e no GPIO37 (sai)


def fixos(b):
    saida, i = [], 0
    while i < len(b):
        n = 2 if b[i] & 0x80 else 4
        if n == 2 or b[i] >> 1 not in ENDERECO:
            saida.append(b[i:i + n])
        i += n
    return b"".join(saida)


def tem_funcao(b, tamanho, desloc, amostra, soma):
    i = b.find(amostra)
    while i >= 0:
        c = b[i - desloc:i - desloc + tamanho] if i >= desloc else b""
        if len(c) == tamanho and hashlib.sha256(fixos(c)).hexdigest()[:12] == soma:
            return True
        i = b.find(amostra, i + 1)
    return False


def diferentes(b):
    """Funcoes do bootloader do SDK que nao estao no do hub."""
    faltam = set()
    for linha in TABELA.split("\n"):
        nome, tamanho, desloc, amostra, soma = linha.split()
        if not tem_funcao(b, int(tamanho, 16), int(desloc, 16), bytes.fromhex(amostra), soma):
            faltam.add(nome)
    return faltam


def serial_do_zigbee(d):
    """Verdadeiro se a tabela de pinos do hub poe a UART2 no GPIO36 e no GPIO37."""
    w = struct.unpack_from("<%dI" % (TAMANHO_PINOS // 4), d, 0x13000)
    return w[0] == PINOS and w[-1] == FIM_PINOS and bool(w[69] >> UART2_36_37 & 1)


def tem_sons(area):
    for _, tamanho, ultimo in area.arquivos():
        if ultimo is not None and tamanho >= SIREN[0] + SIREN[1]:
            dados = area.conteudo(tamanho, ultimo)
            if all(hashlib.sha256(dados[a:a + n]).hexdigest() == soma for a, n, soma in (SIREN, START)):
                return True
    return False


def main():
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        raise SystemExit(__doc__)
    with open(sys.argv[1], "rb") as f:
        d = f.read()
    original, _ = original_program(d)
    print(cabecalho(d))
    certo = True

    def confere(o_que, ok, senao):
        nonlocal certo
        certo = certo and ok
        print("%s  %s%s" % ("ok  " if ok else "NAO ", o_que, "" if ok else ": " + senao))

    print("programa original: %d bytes, sha256 %s" % (len(original), hashlib.sha256(original).hexdigest()))
    faltam = diferentes(d[:BOOT])
    confere("bootloader do fabricante conhecido", faltam <= CONHECIDAS, "funcoes diferentes: " + " ".join(sorted(faltam - CONHECIDAS)))
    confere("a gravacao pelo bootloader so apaga o programa", struct.unpack_from("<i", d, 0x801C)[0] > 1, "ela apagaria a flash inteira")
    confere("a serial do Zigbee e a UART2 (GPIO36 e GPIO37)", serial_do_zigbee(d), "a tabela de pinos e outra")
    confere("o programa atual sabe se atualizar pela rede", all(t + b"\0" in d[0x21000:INICIO] for t in ATUALIZACAO), "faltam os comandos AT+OTA")
    area = Area(d[INICIO:])
    livres, volta = area.livres(), blocos_de(len(original))
    confere("a area de arquivos guarda o original para a volta", livres - volta >= FOLGA, "ha %d blocos livres e ele pede %d" % (livres, volta + FOLGA))
    print("sons do hub: %s" % ("os que o pack.py conhece" if tem_sons(area) else "outros; use pack.py com --sons nenhum"))
    print("area de arquivos: %d blocos, %d livres para o pacote" % (area.total, livres))
    for nome, tamanho, _ in area.arquivos():
        print("  %8d bytes  %s" % (tamanho, re.sub(r"[0-9A-Fa-f]{6,}|\d{5,}", "***", nome)))
    print("RESULTADO: %s" % ("PODE SEGUIR" if certo else "SEU HUB E DIFERENTE. Nao grave; abra uma issue com esta saida"))
    return 0 if certo else 1


if __name__ == "__main__":
    sys.exit(main())
