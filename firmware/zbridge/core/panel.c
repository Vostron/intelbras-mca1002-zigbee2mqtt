#include "zbridge.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * Sirene, som de ligar, modo silencioso, LEDs e botões do hub, com os comandos que o console e o HTTP dividem.
 * Sons, silêncio e tempos dos LEDs seguem o programa original, lido na cópia da flash; os estados, a tabela 2.2 do manual.
 */

#define SECONDS_DEFAULT 60u
#define SECONDS_MAX 600u
#define SLOW_MS 1000u
#define FAST_MS 333u
#define DEBOUNCE_MS 50u
#define HOLD_MS 3000u
#define PREFS_MAGIC 0x46455250u /* "PREF" */

/* O empacotador acha a marca no binário e preenche o resto. */
const volatile struct zb_sounds zb_sounds __attribute__((used)) = {.mark = "zbridge-hub-som"};

enum light { OFF, ON, SLOW, FAST }; /* piscando, o tempo é o de cada metade */
struct lights { enum light blue, red; };

static struct zb_prefs prefs;
static uint64_t now_ms, stop_ms;
static int sound = ZB_SILENCE;
static unsigned volume;
static bool configured, online, was_online;

static struct button {
    bool contact, released_once, down, served;
    uint64_t since_ms;
} buttons[ZB_BUTTONS];

static bool parse(const char **text, unsigned long max, unsigned long *value)
{
    char *end;
    if (*(*text)++ != ' ' || **text < '0' || **text > '9')
        return false;
    *value = strtoul(*text, &end, 10);
    *text = end;
    return *value >= 1 && *value <= max;
}

static void play(int which, unsigned percent, uint64_t milliseconds)
{
    sound = which;
    volume = percent;
    stop_ms = now_ms + milliseconds;
}

static bool siren(const char *text)
{
    unsigned long seconds = SECONDS_DEFAULT, percent = 100;
    if (!strcmp(text, "off")) {
        sound = ZB_SILENCE;
        return true;
    }
    if (strncmp(text, "on", 2))
        return false;
    text += 2;
    if (*text && (!parse(&text, SECONDS_MAX, &seconds) || (*text && (!parse(&text, 100, &percent) || *text))))
        return false;
    play(ZB_SOUND_SIREN, (unsigned)percent, seconds * 1000u);
    return true;
}

static void siren_state(char *out, size_t max)
{
    bool on = sound == ZB_SOUND_SIREN;
    snprintf(out, max, "{\"on\":%s,\"remaining\":%u,\"silent\":%s}", on ? "true" : "false", on ? (unsigned)((stop_ms - now_ms + 999u) / 1000u) : 0,
             prefs.silent ? "true" : "false");
}

static void play_start(void)
{
    play(ZB_SOUND_START, 100, zb_sounds.at[ZB_SOUND_START].samples / (ZB_SOUND_HZ / 1000u));
}

/* Grava só o que mudou: a flash gasta. */
static bool remember(uint8_t *place, bool value)
{
    if (*place != value) {
        *place = value;
        if (!hal_prefs_save(&prefs))
            zb_print("flash write failed: lost on the next start\r\n");
    }
    return true;
}

static bool silent(const char *text)
{
    bool on = !strcmp(text, "on");
    return (on || !strcmp(text, "off")) && remember(&prefs.silent, on);
}

static void silent_state(char *out, size_t max)
{
    snprintf(out, max, "{\"on\":%s}", prefs.silent ? "true" : "false");
}

static bool led(const char *text)
{
    bool on = !strcmp(text, "on");
    return (on || !strcmp(text, "off")) && remember(&prefs.dark, !on);
}

static void led_state(char *out, size_t max)
{
    snprintf(out, max, "{\"on\":%s}", prefs.dark ? "false" : "true");
}

static const struct {
    const char *name, *usage;
    bool (*command)(const char *text);
    void (*state)(char *out, size_t max);
} controls[] = {
    {"siren", "siren off | siren on [SECONDS [VOLUME]]", siren, siren_state},
    {"silent", "silent on|off", silent, silent_state},
    {"led", "led on|off", led, led_state},
};

enum zb_answer zb_panel(const char *name, size_t name_len, const char *command, char *out, size_t max)
{
    for (size_t i = 0; i < sizeof controls / sizeof controls[0]; i++) {
        if (strlen(controls[i].name) != name_len || memcmp(controls[i].name, name, name_len))
            continue;
        if (command && !controls[i].command(command)) {
            snprintf(out, max, "%s", controls[i].usage);
            return ZB_REFUSED;
        }
        controls[i].state(out, max);
        return ZB_DONE;
    }
    return ZB_UNKNOWN;
}

void zb_panel_start(void)
{
    if (!hal_prefs_load(&prefs) || prefs.magic != PREFS_MAGIC)
        prefs = (struct zb_prefs){.magic = PREFS_MAGIC};
}

static struct lights lights(void)
{
    if (prefs.dark)
        return (struct lights){OFF, OFF};
    if (buttons[ZB_BUTTON_MAIN].served || buttons[ZB_BUTTON_RESET].served) /* o botão já valeu: pode soltar */
        return (struct lights){ON, ON};
    if (sound == ZB_SOUND_SIREN) /* não está no manual, mas o programa original faz */
        return (struct lights){OFF, FAST};
    if (!configured)
        return (struct lights){OFF, SLOW};
    if (online)
        return (struct lights){zb_joining(now_ms) ? SLOW : ON, OFF};
    return was_online ? (struct lights){OFF, FAST} : (struct lights){SLOW, SLOW};
}

static bool lit(enum light light)
{
    return light == ON || (light && now_ms / (light == FAST ? FAST_MS : SLOW_MS) % 2 == 0);
}

enum press { NOTHING, PRESSED, HELD };

/* Um contato fechado desde a partida não é dedo: só vale depois de visto aberto. */
static enum press watch(int which)
{
    struct button *button = &buttons[which];
    bool contact = hal_button(which);
    if (contact != button->contact) {
        button->contact = contact;
        button->since_ms = now_ms;
    }
    if (now_ms - button->since_ms < DEBOUNCE_MS)
        return NOTHING;
    if (!contact) {
        button->released_once = true;
        button->down = button->served = false;
    } else if (button->released_once && !button->down) {
        button->down = true;
        return PRESSED;
    } else if (button->down && !button->served && now_ms - button->since_ms >= HOLD_MS) {
        button->served = true;
        return HELD;
    }
    return NOTHING;
}

static void check_buttons(void)
{
    enum press press = watch(ZB_BUTTON_MAIN);
    if (press == PRESSED && sound == ZB_SOUND_SIREN) {
        sound = ZB_SILENCE;
        buttons[ZB_BUTTON_MAIN].served = true;
    } else if (press == HELD) {
        remember(&prefs.silent, !prefs.silent);
        if (!prefs.silent)
            play_start();
    }
    if (watch(ZB_BUTTON_RESET) == HELD)
        zb_rollback_restart();
}

/* Quem liga a sirene pode sumir da rede: ela sempre se cala sozinha no fim do prazo. */
void zb_panel_poll(uint64_t uptime_ms, bool is_configured, bool is_online)
{
    struct lights now;
    now_ms = uptime_ms;
    configured = is_configured;
    online = is_online;
    if (online && !was_online) {
        was_online = true;
        /* Só quando alguém liga o hub: um reinício sozinho, de madrugada, não faz barulho. */
        if (sound == ZB_SILENCE && !strcmp(hal_reset_reason(), "power-on"))
            play_start();
    }
    check_buttons();
    if (sound != ZB_SILENCE && now_ms >= stop_ms)
        sound = ZB_SILENCE;
    hal_sound(prefs.silent ? ZB_SILENCE : sound, volume);
    now = lights();
    hal_led(lit(now.blue), lit(now.red));
}

bool zb_siren_on(void)
{
    return sound == ZB_SOUND_SIREN;
}
