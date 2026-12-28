# 3. Cópia dos dois firmwares originais

**Não pule esta página.** Sem as cópias não há volta, e a do chip Wi-Fi também é a matéria-prima do pacote que você vai gravar.

Nada aqui grava no hub.

| Cópia | De onde sai | Tamanho | Tempo |
|---|---|---|---|
| Wi-Fi | console do J1, comando `md` | 4 MiB | uns 30 minutos cada |
| Zigbee | SWD do J3, com o OpenOCD | 512 KiB | segundos |

**As duas têm segredos seus:** a senha do Wi-Fi, o token da conta e as chaves da rede Zigbee. Guarde em lugar seguro e não publique, nem em parte.

## Preparar

```
git clone https://github.com/Vostron/intelbras-mca1002-zigbee2mqtt
cd intelbras-mca1002-zigbee2mqtt/ferramentas
mkdir -m 700 ../copias
```

Ligue o hub e a sonda na ordem da [página 2](02-sonda-e-solda.md#ordem-de-ligar).

## Chip Wi-Fi

O console do hub pede senha, mas executa os comandos mesmo respondendo `password is wrong`. O `md` lê qualquer endereço da memória, e a flash inteira aparece em `0x30000000`. O `copia_flash_wifi.py` usa só esse comando, confere cada linha, pede de novo o que se perdeu no meio do log e nunca mostra o texto cru.

Primeiro um teste:

```
python3 copia_flash_wifi.py teste
```

Esperado: `LEITURA FUNCIONA`, `Cabecalho do SDK reconhecido`, `assinado=nao` e `4 MiB`.

Depois, duas cópias. Se a leitura parar, rode o mesmo comando: ela continua de onde estava.

```
python3 copia_flash_wifi.py copiar ../copias/wifi-1.bin
python3 copia_flash_wifi.py copiar ../copias/wifi-2.bin
python3 copia_flash_wifi.py comparar ../copias/wifi-1.bin ../copias/wifi-2.bin
```

O hub continua trabalhando durante a leitura, e por isso é normal aparecer diferença. **Só pode haver diferença de `0x221000` em diante**, na área de arquivos. Diferença antes disso: copie de novo.

### O seu hub é igual ao nosso?

```
python3 confere_copia.py ../copias/wifi-1.bin
```

Ele compara bootloader, mapa da flash, tabela de pinos, espaço livre e comandos de atualização com o hub em que este guia foi feito.

| Resultado | O que fazer |
|---|---|
| `PODE SEGUIR` | siga |
| `SEU HUB E DIFERENTE` | pare. Abra uma issue com a saída, que não mostra dados seus |

## Chip Zigbee

O OpenOCD do Ubuntu lê este chip, mas não grava. O commit abaixo faz os dois, e é o mesmo que o teardownlab usou:

```
sudo apt install --no-install-recommends make libtool pkg-config autoconf automake texinfo libusb-1.0-0-dev libhidapi-dev gcc libc6-dev git
git clone https://github.com/openocd-org/openocd ~/openocd-src
cd ~/openocd-src
git checkout ddb476b
git submodule update --init jimtcl
./bootstrap nosubmodule
./configure --prefix="$HOME/openocd" --enable-internal-jimtcl --enable-cmsis-dap --enable-cmsis-dap-v2 --disable-jlink --disable-werror
make -j4
make install
~/openocd/bin/openocd --version
```

A última linha deve mostrar `0.12.0+dev` e `gddb476b`.

Volte à pasta `ferramentas` e leia o chip duas vezes:

```
~/openocd/bin/openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/silabs/xg21.cfg -c "init" -c "mdw 0x4007C014" -c "mdw 0x4000C018" -c "dump_image ../copias/zigbee-1.bin 0x0 0x80000" -c "dump_image ../copias/zigbee-2.bin 0x0 0x80000" -c "shutdown"
chmod 600 ../copias/zigbee-1.bin ../copias/zigbee-2.bin
cmp ../copias/zigbee-1.bin ../copias/zigbee-2.bin
head -c 491520 ../copias/zigbee-1.bin | sha256sum
```

| Confira | Esperado |
|---|---|
| Linha `0x4007c014:` | `00001c01`. É a revisão do chip. **Com `00000c01`, pare:** nessa revisão o NCP procura uma memória que este chip não tem, e trava |
| Linha `0x4000c018:` | anote. É o ajuste do cristal, para comparar depois |
| `cmp` | nenhuma saída. Se houver diferença, o hub gravou no meio da leitura: repita |
| sha256 do firmware 1.7.3 | `4d1efbbf8f259599f695a721cd49d22bb4f00122d14cfbef459ca39c924a56b9` |

O hash cobre só o programa, que é igual em todos os hubs com essa versão. Um hash diferente quer dizer outra versão da Rexense: o NCP não depende dela, mas confira então a cópia com cuidado redobrado, porque ela é a sua única volta.

Copie a pasta `copias` para outro lugar antes de seguir.

Próxima página: [Firmware do chip Wi-Fi](04-firmware-wifi.md)
