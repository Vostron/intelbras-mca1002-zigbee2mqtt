#ifndef ZBRIDGE_H
#define ZBRIDGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ZB_VERSION "0.5.1"
#define ZB_ALLOW_MAX 4

#define ZB_LINK_CHECK_MS 250u
#define ZB_SOUND_HZ 16000u

#ifndef ZB_ANNOUNCE_MS
#define ZB_ANNOUNCE_MS 10000u
#endif
#ifndef ZB_WIFI_RETRY_MS
#define ZB_WIFI_RETRY_MS 60000u
#endif
#ifndef ZB_LOST_REBOOT_MS
#define ZB_LOST_REBOOT_MS 45000u
#endif
#ifndef ZB_OFFLINE_REBOOT_MS
#define ZB_OFFLINE_REBOOT_MS 600000u
#endif
#ifndef ZB_STALL_MS
#define ZB_STALL_MS 10000u
#endif
#ifndef ZB_HTTP_TIMEOUT_MS
#define ZB_HTTP_TIMEOUT_MS 2000u
#endif

/* Gravada como está na flash: tamanho múltiplo de 4, crc sempre por último. */
struct zb_config {
    uint32_t magic;
    uint16_t version;
    uint16_t size;
    char ssid[36];
    char key[68];
    uint32_t allow[ZB_ALLOW_MAX];         /* ordem de rede; 0 = vazio */
    uint32_t metrics_allow[ZB_ALLOW_MAX];
    uint32_t baud;
    uint16_t port;
    uint16_t metrics_port;
    uint8_t uart;
    uint8_t mac_set;
    uint8_t mac[6];
    uint32_t crc;
};

/* Onde o firmware original está dentro da nossa imagem. Preenchido pelo tools/pack.py. */
struct zb_original {
    char mark[16];
    uint32_t offset; /* a partir do início da imagem */
    uint32_t size;   /* 0 = imagem sem o original */
    uint32_t total;  /* com o enchimento até o fim do último setor */
    uint32_t fill;   /* o byte que o fabricante deixou depois do programa: a área volta igual à da cópia */
    uint8_t md5[16]; /* do original com esse enchimento */
};

#define ZB_STATE_MAGIC 0x5450454Bu /* "KEPT" */

struct zb_state {
    uint32_t magic;
    uint32_t starts; /* partidas seguidas que não chegaram a 3 min */
};

/* Os sons originais do hub, em 16 bits e um canal, dentro da nossa imagem. Preenchido pelo tools/pack.py. */
enum { ZB_SILENCE = -1, ZB_SOUND_SIREN, ZB_SOUND_START, ZB_SOUNDS };
struct zb_sounds {
    char mark[16];
    struct {
        uint32_t offset; /* a partir do início da imagem */
        uint32_t samples;
    } at[ZB_SOUNDS];
};

/* O que o dono escolheu e vale depois de religar. */
struct zb_prefs {
    uint32_t magic;
    uint8_t silent;
    uint8_t dark; /* LEDs apagados */
    uint8_t unused[2];
};

enum zb_mode { ZB_NO_ORIGINAL, ZB_TRIAL, ZB_KEPT, ZB_UNPROTECTED };

struct zb_link {
    bool up; /* associado e com IP */
    uint32_t ip;
    int rssi;
};

struct zb_uart_stats {
    uint32_t overruns;     /* FIFO do chip estourou */
    uint32_t line_errors;  /* framing, paridade ou break */
    uint32_t dropped;      /* buffer da ponte cheio */
};

/* Implementado por cada porta (sv32/, linux/) */
uint32_t hal_now_ms(void);
void hal_sleep_ms(uint32_t ms);
bool hal_uart_open(uint8_t uart, uint32_t baud);
int hal_uart_read(uint8_t *buf, int max);
int hal_uart_write(const uint8_t *buf, int len);
void hal_uart_stats(struct zb_uart_stats *stats);
void hal_link(struct zb_link *link);
void hal_wifi_restart(void);
void hal_announce(const struct zb_config *config); /* pergunta o MAC do gateway e de cada IP das listas */
/* Repetida a cada volta do laço. A sirene recomeça sem parar; o som de ligar toca uma vez. Volume de 1 a 100. */
void hal_sound(int sound, unsigned volume);
void hal_led(bool blue, bool red);
enum { ZB_BUTTON_MAIN, ZB_BUTTON_RESET, ZB_BUTTONS };
bool hal_button(int button); /* apertado? */
void hal_watchdog_kick(void);
void hal_reboot(void); /* desliga antes a armadilha de travamento */
void hal_crash_trap(bool on); /* ligada desde antes do main: um travamento cai no console do bootloader */
void hal_bootloader_console(void);
const char *hal_reset_reason(void);
uint32_t hal_heap_free(void);
bool hal_config_load(void *data, size_t len);
bool hal_config_save(const void *data, size_t len);
bool hal_original_stored(const struct zb_original *original); /* confere o arquivo inteiro */
bool hal_original_store(const struct zb_original *original);
bool hal_return_arm(bool on);
bool hal_state_load(struct zb_state *state);
bool hal_state_save(const struct zb_state *state);
bool hal_state_clear(void);
bool hal_prefs_load(struct zb_prefs *prefs);
bool hal_prefs_save(const struct zb_prefs *prefs);
int hal_console_read(uint8_t *buf, int max);
void hal_console_write(const char *text);

/* config.c */
void zb_config_defaults(struct zb_config *config);
bool zb_config_valid(const struct zb_config *config);
bool zb_config_ready(const struct zb_config *config);
void zb_config_seal(struct zb_config *config);
bool zb_allowed(const uint32_t list[ZB_ALLOW_MAX], uint32_t ip);

/* rollback.c */
void zb_rollback_start(void);
void zb_rollback_poll(uint64_t uptime_ms);
enum zb_mode zb_rollback_mode(void);
bool zb_rollback_settled(void);
void zb_rollback_keep(void);
void zb_rollback_original(void);
void zb_rollback_restart(void);

/* console.c */
void zb_console_start(struct zb_config *running);
void zb_console_poll(void);

/* panel.c */
extern const volatile struct zb_sounds zb_sounds;
#define ZB_ANSWER_MAX 64
enum zb_answer { ZB_UNKNOWN, ZB_REFUSED, ZB_DONE };
void zb_panel_start(void);
void zb_panel_poll(uint64_t uptime_ms, bool configured, bool online);
/* Sem comando, só lê. Responde o estado em JSON ou, se recusou, como se usa. */
enum zb_answer zb_panel(const char *name, size_t name_len, const char *command, char *out, size_t max);
bool zb_siren_on(void);

/* joining.c */
void zb_joining_watch(const uint8_t *data, int len, uint64_t now_ms);
bool zb_joining(uint64_t now_ms);

/* bridge.c */
void zb_bridge_run(struct zb_config *config);
void zb_metrics(void (*put)(const char *text));

void zb_print(const char *format, ...) __attribute__((format(printf, 1, 2)));

#endif
