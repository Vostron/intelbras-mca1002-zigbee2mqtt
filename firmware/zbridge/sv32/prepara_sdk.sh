#!/bin/bash
# Uso: prepara_sdk.sh PASTA. Baixa o SDK do SV32WB06, confere e deixa pronto o compilador e o GNU make 3.82.
# Testado no Ubuntu 24.04. Antes, uma vez só:
#   sudo dpkg --add-architecture i386 && sudo apt update
#   sudo apt install build-essential curl unzip xz-utils xxd libc6:i386 zlib1g:i386 libstdc++6:i386
set -euo pipefail
mkdir -p "$1"
cd "$1"

URL=https://airtake-public-data-1254153901.cos.ap-shanghai.myqcloud.com/smart/embed/pruduct/sv32wb0x_0.0.4.zip
SHA=6d92a250fea866e61e5e87a4850d8ba403cfb0b45dc59b0c3367dafaceb740be
[ -f sdk.zip ] || curl -fL -o sdk.zip "$URL"
echo "$SHA  sdk.zip" | sha256sum -c

unzip -q -o sdk.zip
cd sv32wb0x_0.0.4_temp
mkdir -p compilador
tar xJf toolchain/ast_323_with_dsp.txz -C compilador

# O SDK só funciona com o make 3.82, que vem dentro dele. Num sistema atual ele pede três ajustes para compilar.
rm -rf make-3.82
cp -r SSV.*/utils/third_party/make-3.82 make-3.82
cd make-3.82
chmod +x configure config/*
sed -i 's/_GNU_GLOB_INTERFACE_VERSION == GLOB_INTERFACE_VERSION/_GNU_GLOB_INTERFACE_VERSION >= GLOB_INTERFACE_VERSION/' configure
sed -i 's/^  gl->gl_stat = local_stat;/&\n  gl->gl_lstat = local_stat;/' dir.c
touch aclocal.m4
sleep 1
touch configure Makefile.in */Makefile.in config.h.in
./configure --disable-nls CFLAGS='-O2 -fcommon -w' > configura.log 2>&1
make SUBDIRS='glob config .' > compila.log 2>&1
cd ..
mkdir -p compilador/make
cp make-3.82/make compilador/make/

raiz=$PWD
cat > ambiente.sh <<FIM
export PATH="$raiz/compilador/make:$raiz/compilador/nds32le-elf-mculib-v3s/bin:\$PATH"
export SDK="$(ls -d "$raiz"/SSV.*)"
FIM
echo "Pronto. Agora: source $raiz/ambiente.sh"
