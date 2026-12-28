#!/bin/bash
# Uso: compila.sh PASTA_DO_SDK. Compila o emulador para o zbridge que o build.sh acabou de gerar nessa pasta.
# Exige gcc, Python 3 e o ambiente do compilador do SDK (source ambiente.sh).
set -euo pipefail
imagem=$(cd "$1" && pwd)/image
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

codigo_em_ram() {
    nds32le-elf-readelf -lW "$1" | awk '$1 == "LOAD" && $3 < "0x00100000" {print $5}' | python3 -c 'import sys; print(sum(int(n, 0) for n in sys.stdin))'
}

nds32le-elf-objdump -d --no-show-raw-insn "$imagem/zbridge_xip1.elf" > "$tmp/programa.asm"
nds32le-elf-nm -n "$imagem/zbridge_xip1.elf" > syms.txt
python3 gera.py "$tmp/programa.asm" tab.h

nds32le-elf-objdump -d --no-show-raw-insn "$imagem/zbridge_bl.elf" > "$tmp/bootloader.asm"
nds32le-elf-nm -n "$imagem/zbridge_bl.elf" > bl.syms
# Três instruções que o objdump esconde, porque ficam logo depois de tabelas de salto.
printf '     c50:\taddi45 $r6,#0x1\n     938:\tmovi $r0,#0x5dc\n     93c:\tjal 858 <_inbyte>\n' >> "$tmp/bootloader.asm"
python3 gera.py "$tmp/bootloader.asm" tab_bl.h

gcc -O2 -w -fno-strict-aliasing -DILM_SIZE="$(codigo_em_ram "$imagem/zbridge_xip1.elf")" emu.c -o emu
gcc -O2 -w -fno-strict-aliasing -DBOOT -DILM_SIZE="$(codigo_em_ram "$imagem/zbridge_bl.elf")" emu.c -o emu_bl
echo "emulador pronto: emu e emu_bl"
