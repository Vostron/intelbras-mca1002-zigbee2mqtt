#include "zbridge.h"

/*
 * Descobre, só olhando os bytes que passam, quando o Zigbee2MQTT manda o rádio aceitar aparelhos novos (permitJoining,
 * comando 0x0022 do EZSP), para o LED avisar como no programa original. Não muda nem atrasa byte nenhum.
 * Quadros ASH como no UG101 da Silicon Labs; comandos EZSP versão 8 ou mais nova, como no UG100.
 */

#define FLAG 0x7E
#define ESCAPE 0x7D
#define PERMIT_JOINING 0x0022u
#define COMMAND 9 /* controle, sequência, controle do quadro (2), comando (2), segundos, CRC (2) */

static uint8_t frame[COMMAND + 1];
static int used;
static bool escaped, broken;
static uint64_t until_ms;

static bool crc_ok(const uint8_t *data, int len)
{
    uint16_t crc = 0xFFFF;
    for (int i = 0; i < len; i++) {
        crc = (uint16_t)(crc ^ data[i] << 8);
        for (int bit = 0; bit < 8; bit++)
            crc = (uint16_t)(crc << 1 ^ (crc & 0x8000 ? 0x1021 : 0));
    }
    return crc == 0; /* com o CRC do quadro incluído na conta */
}

static void finish(uint64_t now_ms)
{
    uint8_t mask = 0x42;
    if (used != COMMAND || (frame[0] & 0x80) || !crc_ok(frame, used))
        return;
    for (int i = 1; i < COMMAND - 2; i++) {
        frame[i] ^= mask;
        mask = (uint8_t)(mask >> 1 ^ (mask & 1 ? 0xB8 : 0));
    }
    if ((frame[4] | frame[5] << 8) == PERMIT_JOINING)
        until_ms = frame[6] == 0xFF ? UINT64_MAX : now_ms + frame[6] * 1000u;
}

void zb_joining_watch(const uint8_t *data, int len, uint64_t now_ms)
{
    for (int i = 0; i < len; i++) {
        uint8_t byte = data[i];
        if (byte == FLAG) {
            if (!broken)
                finish(now_ms);
            used = 0;
            escaped = broken = false;
        } else if (byte == 0x1A) { /* cancela o que veio antes dele */
            used = 0;
            escaped = broken = false;
        } else if (byte == 0x11 || byte == 0x13) {
            continue;
        } else if (byte == ESCAPE) {
            escaped = true;
        } else if (used == (int)sizeof frame) {
            broken = true;
        } else {
            frame[used++] = escaped ? byte ^ 0x20 : byte;
            escaped = false;
        }
    }
}

bool zb_joining(uint64_t now_ms)
{
    return now_ms < until_ms;
}
