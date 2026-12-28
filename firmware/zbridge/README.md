# zbridge

Firmware para o chip Wi-Fi do MCA 1002, o iComm SV32WB06. Ele entra no Wi-Fi e entrega a serial do chip Zigbee em uma porta TCP. A instalação está na [página 4](../../docs/04-firmware-wifi.md); aqui fica o que interessa a quem vai ler, compilar ou mudar o código.

## Como se comporta

- **Zigbee, porta 6638.** Uma conexão por vez. A nova derruba a antiga, para o Zigbee2MQTT voltar depois de cair sem se despedir. Cliente travado é desconectado.
- **HTTP, porta 9638.** `/metrics`, `/siren`, `/silent` e `/led`. Uma conexão por vez.
- **Listas de IP.** `allow` e `metrics-allow`. Lista vazia recusa todos.
- **Wi-Fi.** Só WPA2 com CCMP. Aprovado com `keep`, 45 segundos sem rede reiniciam o chip, exceto nos primeiros 3 minutos e com a sirene tocando. Em teste, refaz o Wi-Fi a cada 60 segundos e só reinicia depois de 10 minutos, o que traz o original de volta.
- **Watchdog** de 30 segundos.
- **Pareamento.** Para piscar o LED, a ponte só observa os bytes e procura o comando `permitJoining` do EZSP. Ela não muda nem atrasa nada.

## A volta ao original

O pacote leva o programa original depois da nossa imagem. Na primeira partida o `zbridge`:

1. liga a saída de emergência do bootloader e o watchdog, antes de qualquer outra coisa;
2. copia o original para `ota.bin`, na área de arquivos, e confere o MD5;
3. liga o aviso de atualização em `0x10000`, para o próximo reinício trazer o original;
4. desliga a saída de emergência.

O `keep` desliga o aviso. Só esse aviso e a área de arquivos são gravados: o `build.sh` recusa uma imagem capaz de regravar a calibração do rádio.

## Pastas

| Pasta | Conteúdo |
|---|---|
| `core/` | a lógica, igual no chip e no teste |
| `sv32/` | a parte que fala com o SDK, o `prepara_sdk.sh` e o `build.sh` |
| `linux/` | versão para o computador, com serial simulada |
| `tests/` | testes automáticos |

O pacote de instalação é montado pelo [`ferramentas/pack.py`](../../ferramentas/pack.py).

## Compilar

Testado no Ubuntu 24.04. O SDK do fabricante é proprietário e não está aqui: o `prepara_sdk.sh` baixa a cópia que a Tuya publica (285 MB), confere o sha256, separa o compilador e compila o GNU make 3.82, o único que o SDK aceita.

```
sudo dpkg --add-architecture i386
sudo apt update
sudo apt install build-essential curl unzip xz-utils xxd python3 libc6:i386 zlib1g:i386 libstdc++6:i386
bash sv32/prepara_sdk.sh ~/sv32
source ~/sv32/sv32wb0x_0.0.4_temp/ambiente.sh
bash sv32/build.sh "$SDK"
sha256sum "$SDK/image/zbridge_xip1.bin"
```

O resultado é o `zbridge_xip1.bin`, com 352.696 bytes na 0.5.1.

**Conferir com a imagem que testamos.** O caminho do SDK entra na imagem. Para chegar ao mesmo sha256 da 0.5.1 é preciso preparar o SDK exatamente em `/home/user/ext/sv32/x4`:

```
9b12acc34d81db3a7a23058f756381e6b765264bf1634e3736f7efb6d1035986
```

Não aumente o nível de log do SDK: no padrão, a biblioteca de Wi-Fi escreve a senha da rede no console.

## Testar

Os testes rodam no computador, sem o SDK. Precisam de `gcc`, `make`, `ffmpeg` e Python 3.11 ou mais novo.

```
python3 -m venv ~/venv-zbridge
~/venv-zbridge/bin/pip install pytest pytest-asyncio littlefs-python
PYTHON=~/venv-zbridge/bin/python bash tests/run.sh -q
```

São cerca de 3 minutos. Eles cobrem:

- todo byte passa nos dois sentidos, no ritmo de 115200;
- a troca de cliente, o cliente travado e o IP fora da lista;
- a queda de energia antes de cada gravação da volta, com o bootloader imitado: sobra sempre o original ou o `zbridge` inteiro;
- a trava antes de cada gravação da primeira partida: ou a volta está armada, ou o chip para no console do bootloader;
- a queda da rede, em teste e depois do `keep`;
- sirene, modo silencioso, LEDs, botões e a montagem do pacote.

Antes de gravar uma versão mudada por você, rode também o [emulador](../emulador/README.md). Ele executa a imagem compilada, e não a versão para o computador.
