# Emulador do SV32WB06

Roda o `zbridge` compilado, e o bootloader do SDK, instrução por instrução, com a flash inteira de 4 MiB. Serve para achar erro de programa antes de gravar.

| Modela | Não modela |
|---|---|
| CPU, interrupções do FreeRTOS, flash com o tempo de apagar e gravar, watchdog, console do J1, áudio, saída de emergência | rádio Wi-Fi, serial do Zigbee e tempos exatos. Vários registradores têm valor suposto |

O bootloader usado é o do SDK. No hub, 39 das 43 funções dele são idênticas, e as que diferem foram lidas uma a uma.

O emulador para com erro se o programa tocar no bootloader, na calibração do rádio, no MAC ou nos pinos, ler a flash ocupada, estourar a pilha ou deixar o watchdog vencer.

## Usar

Prepare o SDK e compile o `zbridge` como está no [README dele](../zbridge/README.md). No mesmo terminal:

```
bash compila.sh "$SDK"
python3 confere_emulador.py zbridge_ota.bin copia.bin
```

O segundo comando pega o seu pacote e a sua cópia da flash e ensaia a primeira partida, com a flash em velocidade normal e lenta, a partida depois do `keep` e a sirene. Leva poucos segundos e não toca no hub. Esperado: `PODE GRAVAR`.

O pacote precisa ter sido montado com o `zbridge` desse mesmo SDK.

## Arquivos

| Arquivo | Para quê |
|---|---|
| `emu.c` | o emulador; com `-DBOOT`, roda o bootloader |
| `gera.py` | transforma o texto do `objdump` na tabela que o `emu.c` inclui |
| `compila.sh` | gera as tabelas a partir do SDK e compila o `emu` e o `emu_bl` |
| `confere_emulador.py` | ensaia o seu pacote |

As tabelas, os símbolos e os binários vêm do SDK, que é proprietário. Eles são criados na sua máquina e o `.gitignore` os deixa de fora.

## Opções do `emu`

| Opção | Efeito |
|---|---|
| `-f ARQUIVO`, `-o ARQUIVO` | flash na entrada e na saída |
| `-s ARQUIVO` | símbolos |
| `-t SEGUNDOS` | tempo emulado |
| `-c TEXTO`, `-C SEGUNDOS` | o que digitar no console, com `@` no lugar do Enter, e quando |
| `-e MS`, `-p MS` | tempo para apagar e para gravar a flash |
| `-V` | watchdog que se lê contando |
| `-K` | começa com a saída de emergência ligada |
| `-P LINK` | põe o console em um pseudoterminal |
| `-S ARQUIVO` | grava o som tocado, em 16 kHz, 16 bits, estéreo |
