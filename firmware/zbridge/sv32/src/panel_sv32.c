/*
 * Alto-falante, LEDs e botões do hub, pelos mesmos caminhos do programa original, lidos na cópia da flash: I2S0 em mestre
 * a 16 kHz com DMA, saída PDM no GPIO14 (a tabela de pinos do hub já o liga), amplificador no GPIO16, LED azul no GPIO5 e
 * vermelho no GPIO6, todos ligados em nível alto. Botão principal no GPIO4 e de reset no GPIO17, apertados em nível baixo.
 */
#include "zbridge.h"

#include <soc_types.h>
#include <gpio/drv_gpio.h>
#include <i2s/drv_i2s.h>
#include <pdm/drv_pdm.h>

#define BLOCKS 6
#define FRAMES 288 /* 18 ms: o laço pode atrasar 5 blocos sem o som falhar */
#define PDM_VOLUME 64 /* o do programa original */
#define AMPLIFIER GPIO_16
#define LED_BLUE GPIO_05
#define LED_RED GPIO_06
#define BUTTON_MAIN GPIO_04
#define BUTTON_RESET GPIO_17

extern const uint8_t __app_xip1[];

static int16_t samples[BLOCKS][FRAMES][2]; /* o programa original toca em estéreo, com os dois canais iguais */
static i2s_buffer ring;

static void output(gpio_pin_t pin, bool on)
{
    drv_gpio_set_pull(pin, GPIO_PULL_NONE);
    drv_gpio_set_logic(pin, on ? GPIO_LOGIC_HIGH : GPIO_LOGIC_LOW);
    drv_gpio_set_dir(pin, GPIO_DIR_OUT);
}

static void input(gpio_pin_t pin)
{
    drv_gpio_set_dir(pin, GPIO_DIR_IN);
    drv_gpio_set_pull(pin, GPIO_PULL_UP);
}

void zb_pins_start(void)
{
    output(AMPLIFIER, false);
    output(LED_BLUE, false);
    output(LED_RED, false);
    input(BUTTON_MAIN);
    input(BUTTON_RESET);
}

bool hal_button(int button)
{
    return drv_gpio_get_logic(button == ZB_BUTTON_MAIN ? BUTTON_MAIN : BUTTON_RESET) == GPIO_LOGIC_LOW;
}

void hal_led(bool blue, bool red)
{
    static bool last_blue, last_red;
    if (blue != last_blue)
        output(LED_BLUE, last_blue = blue);
    if (red != last_red)
        output(LED_RED, last_red = red);
}

static void audio_open(void)
{
    ring.stereo = 1;
    for (int i = 0; i < BLOCKS; i++) {
        ring.ping_pong[i].buffer = samples[i][0];
        ring.ping_pong[i].buffer_len = sizeof samples[i];
    }
    drv_i2s_init_ex(DRV_I2S_0, mode_master, DRV_SampleRate_16000HZ, Resolution_16bit);
    drv_i2s_set_buffer_ex(DRV_I2S_0, NULL, 0, &ring, BLOCKS);
    drv_pdm_init(DRV_PDM_1);
    drv_pdm_tx_enable(DRV_PDM_1, 16.0f, PDM_TX_Bit_Depth_16, PDM_TX_STEREO, false);
    drv_pdm_tx_vol(DRV_PDM_1, PDM_VOLUME);
}

void hal_sound(int sound, unsigned volume)
{
    static int playing = ZB_SILENCE;
    static bool opened;
    static uint32_t at;
    const int16_t *source;
    uint32_t length;
    int first;

    if (playing != ZB_SILENCE && sound != playing) {
        output(AMPLIFIER, false);
        drv_i2s_tx_stop_ex(DRV_I2S_0); /* espera o DMA terminar o bloco dele */
        playing = ZB_SILENCE;
    }
    if (sound == ZB_SILENCE || !(length = zb_sounds.at[sound].samples))
        return;
    source = (const int16_t *)(__app_xip1 + zb_sounds.at[sound].offset);

    if (playing == ZB_SILENCE) {
        if (!opened)
            audio_open();
        opened = true;
        at = 0;
        ring.pingpong_idx = 0;
        for (int i = 0; i < BLOCKS; i++)
            ring.ping_pong[i].data_ready = 0;
        first = 0;
    } else {
        first = (int)ring.pingpong_idx + 1; /* o DMA está neste índice; do seguinte em diante, na ordem, é nosso */
    }
    for (int i = first; i < first + BLOCKS - (playing != ZB_SILENCE); i++) {
        struct _i2s_buffer_st *block = &ring.ping_pong[i % BLOCKS];
        if (block->data_ready)
            continue;
        for (int frame = 0; frame < FRAMES; frame++) {
            int sample = at < length ? source[at] * (int)volume / 100 : 0;
            samples[i % BLOCKS][frame][0] = samples[i % BLOCKS][frame][1] = (int16_t)sample;
            if (at < length && ++at == length && sound == ZB_SOUND_SIREN)
                at = 0;
        }
        block->data_ready = 1;
    }
    if (playing == ZB_SILENCE && drv_i2s_tx_start_ex(DRV_I2S_0, DMAC_MODE) == DRV_I2S_STATUS_OK) {
        output(AMPLIFIER, true);
        playing = sound;
    }
}
