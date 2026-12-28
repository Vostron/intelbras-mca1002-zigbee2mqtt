# Como descobrimos

O caminho do ponto em que o [teardownlab](https://github.com/teardownlab/intelbras-mca1002-reverse-engineering) parou até o hub funcionando como rádio de rede. Serve para quem quer continuar, ou fazer o mesmo em outro aparelho.

## 1. O que já se sabia

O teardownlab tinha mostrado que o chip Zigbee é um EFR32MG21 com o SWD aberto, publicado o firmware dele sem as chaves e gravado um NCP que respondia por um adaptador USB. Faltava um jeito de usar o rádio sem fio saindo da caixa: quem está ligado ao Zigbee na placa é o chip Wi-Fi, e o firmware dele ninguém tinha lido.

## 2. O firmware Zigbee não tem o que procurávamos

Com o binário público aberto em um desmontador, ficou claro que o chip Zigbee só transporta mensagens. Quem monta os comandos é o chip Wi-Fi ou a nuvem. Os dois conversam por uma serial com um [protocolo próprio](09-protocolo-uart-rexense.md). Conclusão: para usar o rádio com software livre, os dois firmwares teriam de sair.

## 3. O SDK do chip Wi-Fi é público

O SV32WB06 quase não tem documentação em inglês. A Tuya, porém, usa a mesma família em produtos dela e hospeda o SDK completo, com o compilador. Isso mudou tudo: com o SDK dá para compilar, ler o código do bootloader e saber o que cada endereço da flash guarda.

O programa original do hub também foi feito com esse SDK. A prova é o comando `AT+H` no console, que lista os comandos do projeto de exemplo `mac_atcmd`.

## 4. O console executa sem a senha

O console do J1 responde `password is wrong` a tudo, **e executa o comando mesmo assim**. Entre os comandos do SDK está o `md`, que lê qualquer endereço. Como a flash aparece na memória a partir de `0x30000000`, a flash inteira sai pelo console, sem tocar no chip.

Duas dificuldades: o hub despeja cerca de 1 KB de log por segundo no meio das respostas, e esse log tem segredos. O `copia_flash_wifi.py` só aceita linhas inteiras no formato esperado, pede de novo o que faltou e nunca mostra o texto cru.

## 5. O mapa da flash

| Endereço | Conteúdo |
|---|---|
| `0x000000` | cabeçalho e bootloader, 64 KiB |
| `0x010000` | aviso de atualização: `1` manda o bootloader atualizar |
| `0x011000` | calibração do rádio |
| `0x012000` | MAC |
| `0x013000` | tabela de pinos |
| `0x014000` | opções do bootloader |
| `0x015000` | área do usuário, 48 KiB |
| `0x021000` | programa, 2 MiB |
| `0x221000` | arquivos (littlefs), 1,87 MiB |

O cabeçalho diz que o chip não exige assinatura: um programa nosso parte. A tabela de pinos diz qual serial vai ao chip Zigbee: a UART2, no GPIO36 e no GPIO37.

O `ferramentas/pesquisa/` tem os programas dessa fase. Eles mostram só fatos do programa, nunca dados do dono.

## 6. Como gravar sem estragar

O bootloader do hub foi comparado, função por função, com o do SDK. De 43 funções, 39 são idênticas, e as que diferem foram lidas uma a uma. Três achados formaram o plano:

1. **O caminho de atualização da própria Intelbras aceita outro servidor.** Os comandos `AT+OTASETSERVER`, `AT+OTASETPARAM` e `AT+OTASTART` baixam um pacote por HTTP, o MD5 é conferido, e o bootloader copia. O pacote original ainda estava guardado no hub e serviu de modelo.
2. **Há um console de emergência no bootloader.** Se o bit 2 do registrador `0xCCB0B0C0` estiver ligado no reinício, ele abre em vez do programa. O comando `meta_xmodem` dele regrava a flash pela serial.
3. **O bootloader sabe desfazer.** O mesmo mecanismo de atualização copia de volta o programa original, se ele estiver na área de arquivos.

O `zbridge` junta os três. A primeira coisa que ele faz ao partir é ligar o bit de emergência e um watchdog de 30 segundos. Depois guarda o programa original na área de arquivos e arma a volta. Só então desliga o bit. Travando em qualquer ponto, existe uma saída.

## 7. O emulador

Não há emulador público para esse chip. Escrevemos um, que roda a imagem compilada e o bootloader do SDK, instrução por instrução, com a flash inteira. Ele para com erro se o programa tocar no bootloader, na calibração, no MAC ou nos pinos.

Valeu o trabalho. A primeira versão gravada no hub travou pouco mais de 1 segundo depois de ligar. Os 30 segundos passaram, o hub abriu o console de emergência, exatamente como planejado, e a mesma trava apareceu no emulador, na mesma instrução: um endereço inválido lido na partida. A versão corrigida entrou pelo console de emergência.

## 8. O chip Zigbee

Duas dúvidas antes de gravar o NCP do ZBT-1:

- **Memória.** O chip deste módulo tem 64 KB de RAM, e o do ZBT-1 tem 96 KB. O NCP usa cerca de 37 KB, e cabe. Ele só procura a memória que falta em chips de revisão antiga, e por isso a [página da cópia](03-backup.md) manda conferir a revisão.
- **Pinos.** O ZBT-1 usa os mesmos dois pinos da serial, com os papéis trocados. A troca são 2 bytes na imagem.

Assim o firmware oficial serve quase como está, sem Simplicity Studio nem compilação.

## 9. O que só apareceu no uso

| Problema | O que se sabe | Solução |
|---|---|---|
| Depois de um tempo o hub sumia para quem não sabia o MAC dele | ele para de receber broadcast; a causa provável é a troca da chave de grupo pelo roteador, sem prova | desde a 0.4.0 o hub se anuncia a cada 10 segundos |
| Depois de uma queda do Wi-Fi, a reconexão do SDK às vezes não terminava | a causa da perda de sinal não é conhecida | a 0.5.1 reinicia o chip depois de 45 segundos sem rede |
| Com os sons no pacote, a cópia para a volta ficava grande demais para a área de arquivos | achado no emulador, antes de alguém precisar dela | o `pack.py` guarda só o tamanho do programa original e avisa quando não cabe |

Próxima página: [Protocolo da serial entre os dois chips](09-protocolo-uart-rexense.md)
