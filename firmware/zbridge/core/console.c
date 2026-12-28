#include "zbridge.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static struct zb_config draft;
static char line[128];
static size_t used;
static bool overlong;

void zb_print(const char *format, ...)
{
    char text[256];
    va_list args;
    va_start(args, format);
    vsnprintf(text, sizeof text, format, args);
    va_end(args);
    hal_console_write(text);
}

static bool parse_u8(const char **text, unsigned base, unsigned digits, unsigned *value)
{
    unsigned count = 0;
    *value = 0;
    for (; count < digits; count++, (*text)++) {
        char c = **text;
        unsigned digit;
        if (c >= '0' && c <= '9')
            digit = (unsigned)(c - '0');
        else if (base == 16 && c >= 'a' && c <= 'f')
            digit = (unsigned)(c - 'a') + 10;
        else if (base == 16 && c >= 'A' && c <= 'F')
            digit = (unsigned)(c - 'A') + 10;
        else
            break;
        *value = *value * base + digit;
    }
    return count > 0 && *value <= 255;
}

static bool parse_bytes(const char **text, uint8_t *out, int count, char separator, unsigned base, unsigned digits)
{
    for (int i = 0; i < count; i++) {
        unsigned value;
        if (i && *(*text)++ != separator)
            return false;
        if (!parse_u8(text, base, digits, &value))
            return false;
        out[i] = (uint8_t)value;
    }
    return true;
}

static bool parse_list(const char *text, uint32_t list[ZB_ALLOW_MAX])
{
    uint32_t parsed[ZB_ALLOW_MAX] = {0};
    if (strcmp(text, "none")) {
        for (int i = 0;; i++) {
            uint8_t bytes[4];
            if (i == ZB_ALLOW_MAX || !parse_bytes(&text, bytes, 4, '.', 10, 3))
                return false;
            memcpy(&parsed[i], bytes, 4);
            if (!parsed[i])
                return false;
            if (!*text)
                break;
            if (*text++ != ',')
                return false;
        }
    }
    memcpy(list, parsed, sizeof parsed);
    return true;
}

static bool parse_number(const char *text, unsigned long min, unsigned long max, unsigned long *value)
{
    char *end;
    if (*text < '0' || *text > '9')
        return false;
    *value = strtoul(text, &end, 10);
    return !*end && *value >= min && *value <= max;
}

static void print_list(const char *name, const uint32_t list[ZB_ALLOW_MAX])
{
    bool any = false;
    zb_print("%s", name);
    for (int i = 0; i < ZB_ALLOW_MAX; i++) {
        const uint8_t *ip = (const uint8_t *)&list[i];
        if (list[i]) {
            zb_print("%s%u.%u.%u.%u", any ? "," : "", ip[0], ip[1], ip[2], ip[3]);
            any = true;
        }
    }
    zb_print("%s\r\n", any ? "" : "none (everything refused)");
}

static void show(void)
{
    zb_print("ssid          %s\r\n", draft.ssid[0] ? draft.ssid : "(not set)");
    zb_print("key           %s\r\n", draft.key[0] ? "(set, hidden)" : "(not set)");
    print_list("allow         ", draft.allow);
    print_list("metrics-allow ", draft.metrics_allow);
    zb_print("port          %u\r\nmetrics-port  %u\r\n", draft.port, draft.metrics_port);
    zb_print("uart          %u\r\nbaud          %lu\r\n", draft.uart, (unsigned long)draft.baud);
    if (draft.mac_set)
        zb_print("mac           %02x:%02x:%02x:%02x:%02x:%02x\r\n", draft.mac[0], draft.mac[1], draft.mac[2],
                 draft.mac[3], draft.mac[4], draft.mac[5]);
    else
        zb_print("mac           (from the image)\r\n");
}

static bool set(const char *name, const char *value)
{
    unsigned long number;
    size_t len = strlen(value);

    if (!strcmp(name, "ssid")) {
        if (!len || len > 32)
            return false;
        strcpy(draft.ssid, value);
    } else if (!strcmp(name, "key")) {
        if (len < 8 || len > 63)
            return false;
        strcpy(draft.key, value);
    } else if (!strcmp(name, "allow")) {
        return parse_list(value, draft.allow);
    } else if (!strcmp(name, "metrics-allow")) {
        return parse_list(value, draft.metrics_allow);
    } else if (!strcmp(name, "port") || !strcmp(name, "metrics-port")) {
        if (!parse_number(value, 1, 65535, &number))
            return false;
        *(name[0] == 'p' ? &draft.port : &draft.metrics_port) = (uint16_t)number;
    } else if (!strcmp(name, "uart")) {
        if (!parse_number(value, 1, 2, &number))
            return false;
        draft.uart = (uint8_t)number;
    } else if (!strcmp(name, "baud")) {
        if (!parse_number(value, 9600, 921600, &number))
            return false;
        draft.baud = (uint32_t)number;
    } else if (!strcmp(name, "mac")) {
        uint8_t mac[6];
        if (!parse_bytes(&value, mac, 6, ':', 16, 2) || *value || (mac[0] & 1))
            return false;
        memcpy(draft.mac, mac, 6);
        draft.mac_set = 1;
    } else {
        return false;
    }
    return true;
}

static void save(void)
{
    if (!zb_config_ready(&draft)) {
        zb_print("not saved: ssid and key are required\r\n");
        return;
    }
    if (draft.port == draft.metrics_port) {
        zb_print("not saved: port and metrics-port must differ\r\n");
        return;
    }
    zb_config_seal(&draft);
    if (!hal_config_save(&draft, sizeof draft)) {
        zb_print("flash write failed\r\n");
        return;
    }
    zb_print("saved, rebooting\r\n");
    zb_rollback_restart();
}

static void write_metric(const char *text)
{
    while (*text) {
        int len = (int)strcspn(text, "\n");
        if (*text != '#')
            zb_print("%.*s\r\n", len, text);
        text += len + (text[len] != 0);
    }
}

static void run(void)
{
    char *value = strchr(line, ' '), answer[ZB_ANSWER_MAX];
    if (value)
        *value++ = 0;
    if (!line[0])
        return;
    if (!strcmp(line, "show"))
        show();
    else if (!strcmp(line, "status"))
        zb_metrics(write_metric);
    else if (!strcmp(line, "save"))
        save();
    else if (!strcmp(line, "reboot"))
        zb_rollback_restart();
    else if (!strcmp(line, "keep"))
        zb_rollback_keep();
    else if (!strcmp(line, "original"))
        zb_rollback_original();
    else if (!strcmp(line, "bootloader"))
        hal_bootloader_console();
    else if (zb_panel(line, strlen(line), value, answer, sizeof answer))
        zb_print("%s\r\n", answer);
    else if (value && set(line, value))
        zb_print("ok (not saved yet)\r\n");
    else if (value)
        zb_print("invalid %s\r\n", line);
    else
        zb_print("show | status | save | reboot | keep | original | bootloader\r\n"
                 "siren on [SECONDS [VOLUME]]|off | silent on|off | led on|off\r\n"
                 "ssid NAME | key PASSWORD | allow IP[,IP] | metrics-allow IP[,IP]\r\n"
                 "uart 1|2 | baud N | port N | metrics-port N | mac AA:BB:CC:DD:EE:FF\r\n");
}

static bool typing_key(void)
{
    return used >= 4 && !memcmp(line, "key ", 4);
}

void zb_console_start(struct zb_config *running)
{
    draft = *running;
    zb_print("\r\nzbridge %s\r\n> ", ZB_VERSION);
}

void zb_console_poll(void)
{
    uint8_t input[32];
    int count = hal_console_read(input, sizeof input);

    for (int i = 0; i < count; i++) {
        char c = (char)input[i];
        if (c == '\r' || c == '\n') {
            hal_console_write("\r\n");
            line[used] = 0;
            if (overlong)
                zb_print("line too long\r\n");
            else
                run();
            memset(line, 0, sizeof line);
            used = 0;
            overlong = false;
            hal_console_write("> ");
        } else if (c == 8 || c == 127) {
            if (used) {
                line[--used] = 0;
                hal_console_write("\b \b");
            }
        } else if (used < sizeof line - 1) {
            char echo[2] = {typing_key() ? '*' : c, 0};
            line[used++] = c;
            hal_console_write(echo);
        } else {
            overlong = true;
        }
    }
}
