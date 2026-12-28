#!/bin/bash
# Uso: build.sh PASTA_DO_SDK. Exige o compilador nds32 e o GNU make 3.82 no PATH (ver README.md).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sdk=$(cd "$1" && pwd)
project="$sdk/projects/zbridge"

setting() {
    grep -q "^$1 *:=" "$project/mk/feature.mk"
    sed -i "s|^$1 *:=.*|$1 := $2|" "$project/mk/feature.mk"
}

rm -rf "$project"
cp -r "$sdk/projects/hsuart" "$project"
rm "$project"/src/app/*
cp "$here"/src/* "$here"/../core/* "$project/src/app/"

# Mapa da flash do hub, lido do cabecalho dele: programa em 0x21000, 2 MiB; arquivos de 0x221000 a 0x400000.
setting SETTING_FLASH_TOTAL_SIZE 4M
setting SETTING_PARTITION_USER_RAW_SIZE 48K
setting SETTING_PARTITION_MAIN_SIZE 2048K
setting XIP_BIT 2
setting FOTA_OPTION 1
setting SUPPORT_CLI 0
setting SUPPORT_ATCMD 0
setting SUPPORT_CUSTOM_CMD 0
setting SMARTCONFIG_EN 0
sed -i -E 's/^ *BOARD *:=.*/BOARD := SV32WB06_26M/' "$project/mk/board.mk"
echo 'CFLAGS += -DZB_LWIP -DLWIP_TCP_KEEPALIVE=1' >> "$project/mk/build_opts.mk"
echo 'LDFLAGS += -Wl,--wrap=_soc_io_init' >> "$project/mk/build_opts.mk"
# O driver PDM usa pow() num trecho de gravação de som, que aqui não roda.
echo 'STATIC_LIB += -lm' >> "$project/mk/libraries.mk"
sed -i -E 's/^(#define M_CUSTOM_P(27|29|33|36|37)_MODE +)M_CUSTOM_ALT[0-9]/\1M_CUSTOM_ALT0/' "$project/src/board/inc/custom/ssv6020C/P60/custom_io_hal.h"

cd "$sdk"
printf 'PROJECT := zbridge\nPROJ_DIR := projects/zbridge\n' > build/project_cfg.mk
rm -rf out image version.o
# O SDK declara um ponteiro e lê por ele já na partida: o cabeçalho dele confere o tipo.
printf '#include "sw_version.h"\nchar *sw_version = "zbridge";\n' | nds32le-elf-gcc -Icomponents/inc -x c -c - -o version.o
make -j"$(nproc)" || make

# Fora do programa e dos arquivos, só o aviso de atualização em 0x10000 pode ser gravado. A calibração do rádio, nunca.
if nds32le-elf-nm image/zbridge_xip1.elf | grep -E ' (cfg_sa_write_cfg|save_rf_table_to_flash|rf_table_init)$'; then
    echo "a imagem consegue regravar a calibração do rádio" >&2
    exit 1
fi
