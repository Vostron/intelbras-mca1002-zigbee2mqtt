# 4. Firmware do chip Wi-Fi: zbridge

O `zbridge` toma o lugar do programa da Intelbras no chip Wi-Fi. Ele entra na sua rede e entrega a serial do rádio Zigbee em uma porta TCP. Também cuida da sirene, dos LEDs e dos botões.

**Faça esta página antes da 5.** Com o chip Zigbee ainda original dá para provar que a serial funciona antes de mexer nele.

## Por que é seguro o bastante

O pacote que você grava leva o firmware original do seu hub dentro. Até você digitar `keep`, o `zbridge` está em teste:

| Se acontecer | O hub faz |
|---|---|
| Travar logo ao ligar | em 30 segundos para no console do bootloader, e o original volta pelo J1 |
| Faltar energia, travar ou ficar 10 minutos sem rede | volta sozinho ao original |
| Você digitar `original`, mesmo depois do `keep` | volta ao original em uns 2 minutos |

Bootloader, calibração do rádio, MAC e tabela de pinos não são tocados.

A parada no console do bootloader já funcionou em uma trava real. As outras voltas só foram ensaiadas no emulador: veja [o que falta provar](10-problemas-conhecidos.md).

## 1. Compilar o zbridge

O firmware pronto não é distribuído aqui, porque leva partes do SDK do fabricante do chip, que é proprietário. Um script baixa o SDK de onde a Tuya o publica e faz tudo. Leva poucos minutos em um Ubuntu 24.04 e ocupa cerca de 2 GB.

Na pasta `ferramentas`:

```
sudo dpkg --add-architecture i386
sudo apt update
sudo apt install build-essential curl unzip xz-utils xxd python3 libc6:i386 zlib1g:i386 libstdc++6:i386
bash ../firmware/zbridge/sv32/prepara_sdk.sh ~/sv32
source ~/sv32/sv32wb0x_0.0.4_temp/ambiente.sh
bash ../firmware/zbridge/sv32/build.sh "$SDK"
cp "$SDK/image/zbridge_xip1.bin" .
stat -c %s zbridge_xip1.bin
```

Esperado: `352696`. Para conferir também o sha256, veja [firmware/zbridge](../firmware/zbridge/README.md#compilar).

## 2. Ensaiar a saída de emergência

Não grava nada. Prova, com o programa original no lugar, que o console do bootloader abre no seu hub.

```
python3 ensaio_bootloader.py
```

Esperado: `CONSOLE DO BOOTLOADER: ABRIU` e `HUB DE VOLTA AO NORMAL`. **Sem isso, não siga.**

## 3. Montar o pacote

Os sons da sirene saem da sua cópia, e para convertê-los é preciso o `ffmpeg`:

```
sudo apt install ffmpeg
python3 pack.py zbridge_xip1.bin ../copias/wifi-1.bin ../copias/zbridge_ota.bin
```

Esperado: `PACOTE PRONTO. Serve para o instala_ota.py`.

O pacote precisa caber na área de arquivos do hub, e o `pack.py` escolhe sozinho os sons que cabem. No hub em que este guia foi feito cabe a sirene, mas não o som de ligar. Para levar os dois, use `--sons todos` e o caminho B do próximo passo.

Se aparecer `sons: nenhum`, o seu hub tem sons diferentes dos que o programa conhece. Tudo funciona, menos o áudio da sirene.

O `zbridge_ota.bin` contém o programa do fabricante. Serve só para o seu hub e não deve ser publicado.

## 4. Gravar

**Este passo grava.** Use só um dos caminhos.

### Caminho A: pela atualização do próprio hub (recomendado)

O programa original baixa o pacote do seu computador, confere e entrega ao bootloader, do mesmo jeito que faz com as atualizações da Intelbras. Uma queda de energia no meio não estraga nada.

O hub precisa estar no Wi-Fi pelo app Mibo e alcançar o seu computador na porta 8070. Libere essa porta no firewall do computador durante a gravação.

Conferência, sem gravar:

```
python3 instala_ota.py ../copias/zbridge_ota.bin --hub IP_DO_HUB
```

Esperado: `TUDO PRONTO. Nada foi gravado.` Depois, a gravação, que leva uns 5 minutos:

```
python3 instala_ota.py ../copias/zbridge_ota.bin --hub IP_DO_HUB --gravar
```

### Caminho B: pelo console do bootloader

Para quem não tem o hub no Wi-Fi, quer todos os sons ou vai atualizar um `zbridge`. **A energia não pode cair nos 3 minutos de gravação:** o bootloader apaga o programa antes de receber o novo. Use nobreak.

```
python3 ensaio_bootloader.py --ficar
python3 grava_zbridge.py ../copias/zbridge_ota.bin ../copias/wifi-1.bin
python3 grava_zbridge.py ../copias/zbridge_ota.bin ../copias/wifi-1.bin --gravar
```

O segundo comando só confere. O terceiro grava.

### O que esperar

| Apareceu | Faça |
|---|---|
| `ZBRIDGE NO AR, EM TESTE` | siga |
| `O hub esta sem programa: deixe ligado e rode de novo` | rode o mesmo comando, sem desligar nada |
| qualquer outro `PAROU` | não desligue o hub e veja [Voltar ao original](07-voltar-ao-original.md) |

## 5. Pôr na rede

```
python3 console.py
```

Uma linha de cada vez. No `allow` vai o IP de quem usa o rádio, ou seja, a máquina do Zigbee2MQTT, e também o do seu computador enquanto durar a instalação:

```
ssid NOME_DO_SEU_WIFI
key SENHA_DO_SEU_WIFI
allow IP_DO_ZIGBEE2MQTT,IP_DO_SEU_COMPUTADOR
save
```

O hub reinicia e mostra `online` com o IP dele. Saia com `Ctrl+]`. Se nada aparecer em 1 minuto, digite `show`, corrija e use `save` de novo.

- Só redes de 2,4 GHz com WPA2 (CCMP).
- Reserve um IP fixo para o hub no roteador.
- A senha aparece como `*` na tela e fica só no hub.
- Depois do `save` há 10 minutos para entrar na rede; passado isso, o original volta. Se surgir na tela um texto que não é do `zbridge`, foi o que aconteceu: saia sem digitar nada e refaça o passo 4.

## 6. Conferir a serial e ficar com ele

O chip Zigbee ainda tem o programa original. Serve de prova de que os dados passam.

1. No `console.py`, digite `status` e anote `zbridge_from_zigbee_bytes_total`.
2. Acione um aparelho Zigbee que já estava no hub: abra uma porta com sensor, aperte um botão. Sem aparelhos, espere alguns minutos.
3. Digite `status` de novo. O número tem de ter subido.
4. Digite:

```
keep
```

Esperado: `kept.` A partir daqui uma queda de energia é normal, e o hub volta com o `zbridge`.

**A cada vez que ligar o hub, deixe-o ligado por pelo menos 3 minutos.** Cinco ligadas curtas seguidas contam como falha e trazem o original de volta.

## Comandos do console

| Comando | Efeito |
|---|---|
| `show` | configuração, sem a senha |
| `status` | métricas |
| `ssid NOME`, `key SENHA` | rede Wi-Fi |
| `allow IP[,IP]` | quem usa o rádio, a sirene e os LEDs, até 4. Lista vazia recusa todos |
| `metrics-allow IP[,IP]` | quem lê as métricas, até 4 |
| `mac AA:BB:CC:DD:EE:FF` | troca o MAC do hub |
| `uart 1` ou `uart 2`, `baud`, `port`, `metrics-port` | padrões: 2, 115200, 6638 e 9638 |
| `save` | grava e reinicia |
| `reboot` | reinicia sem gravar |
| `siren on [SEGUNDOS [VOLUME]]`, `siren off` | sirene; padrão de 60 s e volume 100 |
| `silent on`, `silent off` | modo silencioso: cala tudo, inclusive a sirene |
| `led on`, `led off` | LEDs |
| `keep` | encerra o teste |
| `original` | volta ao firmware original |
| `bootloader` | para no console do bootloader, para regravar |

## LEDs e botões

| LED | Significado |
|---|---|
| Azul fixo | no Wi-Fi |
| Lilás piscando | ligando |
| Vermelho piscando rápido | Wi-Fi caiu, ou sirene tocando |
| Flash azul a cada segundo | Zigbee2MQTT aceitando aparelhos novos |
| Flash vermelho a cada segundo | sem `ssid` e `key` |
| Lilás fixo | o botão já valeu, pode soltar |

| Botão | Efeito |
|---|---|
| Principal, um toque | cala a sirene |
| Principal, 3 segundos | liga ou desliga o modo silencioso |
| Reset, 3 segundos | reinicia |

## Atualizar o zbridge depois

Ele não se atualiza pela rede: é preciso o J1. Monte o pacote com a versão nova e a mesma cópia original, digite `bootloader` no `console.py`, saia com `Ctrl+]` e use o `grava_zbridge.py` do caminho B. A configuração e o `keep` continuam valendo.

Próxima página: [Firmware do chip Zigbee](05-firmware-zigbee.md)
