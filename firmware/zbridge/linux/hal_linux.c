/* Porta de teste: a "serial" é um rádio simulado em TCP, no ritmo de 115200 baud e com o FIFO de 32 bytes do chip. */
#include "zbridge.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define FIFO 32

static int radio = -1;
static uint64_t bytes_per_second;
static uint64_t tx_free_us, rx_free_us;

/* Antes da N-ésima gravação, ZB_CUT=N simula falta de energia e ZB_CRASH=N um travamento (reinício pelo watchdog). */
static void flash_write_begins(void)
{
    static int count;
    count++;
    if (getenv("ZB_CUT") && count == atoi(getenv("ZB_CUT")))
        _exit(9);
    if (getenv("ZB_CRASH") && count == atoi(getenv("ZB_CRASH")))
        _exit(7);
}

static FILE *flash_file(const char *name, const char *how)
{
    char path[512];
    snprintf(path, sizeof path, "%s/%s", getenv("ZB_FLASH"), name);
    return fopen(path, how);
}

static uint64_t now_us(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000000u + (uint64_t)now.tv_nsec / 1000u;
}

uint32_t hal_now_ms(void)
{
    /* Começa perto do fim da contagem de 32 bits, para o teste passar pela volta a zero. */
    static uint64_t start;
    if (!start)
        start = now_us();
    return (uint32_t)((now_us() - start) / 1000u + 0xFFFFFFFFu - 3000u);
}

void hal_sleep_ms(uint32_t ms)
{
    usleep(ms * 1000u);
}

bool hal_uart_open(uint8_t uart, uint32_t baud)
{
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_port = htons((uint16_t)atoi(getenv("ZB_RADIO_PORT")))};
    (void)uart;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    bytes_per_second = baud / 10;
    radio = socket(AF_INET, SOCK_STREAM, 0);
    return connect(radio, (struct sockaddr *)&address, sizeof address) == 0 && fcntl(radio, F_SETFL, O_NONBLOCK) == 0;
}

int hal_uart_read(uint8_t *buf, int max)
{
    uint64_t now = now_us(), budget;
    ssize_t count;
    if (rx_free_us + 20000 < now)
        rx_free_us = now - 1000;
    budget = now > rx_free_us ? (now - rx_free_us) * bytes_per_second / 1000000u : 0;
    if (!budget)
        return 0;
    count = recv(radio, buf, budget < (uint64_t)max ? (size_t)budget : (size_t)max, 0);
    if (count <= 0)
        return 0;
    rx_free_us += (uint64_t)count * 1000000u / bytes_per_second;
    return (int)count;
}

int hal_uart_write(const uint8_t *buf, int len)
{
    uint64_t now = now_us();
    ssize_t count;
    if (now < tx_free_us)
        return 0;
    count = send(radio, buf, len < FIFO ? (size_t)len : FIFO, 0);
    if (count <= 0)
        return 0;
    tx_free_us = now + (uint64_t)count * 1000000u / bytes_per_second;
    return (int)count;
}

void hal_uart_stats(struct zb_uart_stats *stats)
{
    memset(stats, 0, sizeof *stats);
}

void hal_link(struct zb_link *link)
{
    const char *flag = getenv("ZB_LINK_DOWN");
    link->up = !flag || access(flag, F_OK) != 0;
    link->ip = htonl(INADDR_LOOPBACK);
    link->rssi = -52;
}

void hal_wifi_restart(void)
{
    hal_console_write("[wifi restart]\r\n");
}

/* No chip é uma pergunta de ARP para cada endereço; aqui fica escrito para quem seria. */
void hal_announce(const struct zb_config *config)
{
    char line[256] = "";
    FILE *file = fopen(getenv("ZB_ANNOUNCES") ? getenv("ZB_ANNOUNCES") : "/dev/null", "a");
    for (int i = 0; i < 2 * ZB_ALLOW_MAX; i++) {
        struct in_addr address = {i < ZB_ALLOW_MAX ? config->allow[i] : config->metrics_allow[i - ZB_ALLOW_MAX]};
        if (address.s_addr)
            snprintf(line + strlen(line), sizeof line - strlen(line), " %s", inet_ntoa(address));
    }
    fprintf(file, "announce%s\n", line);
    fclose(file);
}

/* No chip são o alto-falante e os LEDs; aqui cada mudança fica escrita. */
static void write_change(char last[32], const char *now)
{
    if (!strcmp(last, now))
        return;
    strcpy(last, now);
    FILE *file = fopen(getenv("ZB_PANEL") ? getenv("ZB_PANEL") : "/dev/null", "a");
    fprintf(file, "%s\n", now);
    fclose(file);
}

void hal_sound(int sound, unsigned volume)
{
    static char last[32] = "som nenhum";
    char now[32];
    snprintf(now, sizeof now, sound == ZB_SILENCE ? "som nenhum" : "som %d %u", sound, volume);
    write_change(last, now);
}

void hal_led(bool blue, bool red)
{
    static char last[32] = "led 0 0";
    char now[32];
    snprintf(now, sizeof now, "led %d %d", blue, red);
    write_change(last, now);
}

bool hal_button(int button)
{
    char name[] = "button-0";
    name[sizeof name - 2] = (char)('0' + button);
    FILE *file = flash_file(name, "rb");
    if (file)
        fclose(file);
    return file != NULL;
}

bool hal_prefs_load(struct zb_prefs *prefs)
{
    FILE *file = flash_file("zbridge.prefs", "rb");
    bool done = file && fread(prefs, sizeof *prefs, 1, file) == 1;
    if (file)
        fclose(file);
    return done;
}

bool hal_prefs_save(const struct zb_prefs *prefs)
{
    FILE *file = flash_file("zbridge.prefs", "wb");
    fwrite(prefs, sizeof *prefs, 1, file);
    fclose(file);
    return true;
}

void hal_watchdog_kick(void) {}

/* No chip é um bit que sobrevive ao watchdog e some sem energia; aqui é um arquivo. */
void hal_crash_trap(bool on)
{
    char path[512];
    snprintf(path, sizeof path, "%s/trap", getenv("ZB_FLASH"));
    if (on)
        fclose(fopen(path, "wb"));
    else
        unlink(path);
}

void hal_bootloader_console(void)
{
    hal_crash_trap(true);
    exit(42);
}

void hal_reboot(void)
{
    hal_crash_trap(false);
    hal_console_write("[reboot]\r\n");
    exit(42);
}

const char *hal_reset_reason(void)
{
    return getenv("ZB_RESET") ? getenv("ZB_RESET") : "power-on";
}

uint32_t hal_heap_free(void)
{
    return 100000;
}

bool hal_config_load(void *data, size_t len)
{
    FILE *file = fopen(getenv("ZB_CONFIG"), "rb");
    bool done = file && fread(data, len, 1, file) == 1;
    if (file)
        fclose(file);
    return done;
}

bool hal_config_save(const void *data, size_t len)
{
    FILE *file = fopen(getenv("ZB_CONFIG"), "wb");
    bool done = file && fwrite(data, len, 1, file) == 1;
    if (file)
        fclose(file);
    return done;
}

static uint8_t *original_padded(const struct zb_original *original)
{
    uint8_t *data = malloc(original->total);
    FILE *image = fopen("/proc/self/exe", "rb");
    memset(data, (int)original->fill, original->total);
    if (fseek(image, (long)original->offset, SEEK_SET) || fread(data, original->size, 1, image) != 1)
        abort();
    fclose(image);
    return data;
}

bool hal_original_stored(const struct zb_original *original)
{
    uint8_t *wanted = original_padded(original), *found = calloc(1, original->total + 1), md5[16] = {0};
    FILE *file = flash_file("ota.bin", "rb"), *info = flash_file("ota_info.bin", "rb");
    bool same = file && info && fread(found, 1, original->total + 1, file) == original->total && fread(md5, sizeof md5, 1, info) == 1 &&
                !memcmp(wanted, found, original->total) && !memcmp(md5, original->md5, sizeof md5);
    if (file)
        fclose(file);
    if (info)
        fclose(info);
    free(wanted);
    free(found);
    return same;
}

bool hal_original_store(const struct zb_original *original)
{
    uint8_t *data = original_padded(original);
    FILE *file;
    hal_return_arm(false);
    flash_write_begins();
    file = flash_file("ota_info.bin", "wb");
    fclose(file);
    for (uint32_t at = 0; at < original->total; at += original->total / 4 + 1) {
        uint32_t len = original->total - at < original->total / 4 + 1 ? original->total - at : original->total / 4 + 1;
        flash_write_begins();
        file = flash_file("ota.bin", at ? "ab" : "wb");
        fwrite(data + at, len, 1, file);
        fclose(file);
    }
    free(data);
    if (getenv("ZB_FLASH_FULL"))
        return false;
    flash_write_begins();
    file = flash_file("ota_info.bin", "wb");
    fwrite(original->md5, sizeof original->md5, 1, file);
    fclose(file);
    return true;
}

/* Apagar e gravar são dois passos, como na flash. */
bool hal_return_arm(bool on)
{
    FILE *file;
    flash_write_begins();
    file = flash_file("flag", "wb");
    if (on) {
        fclose(file);
        flash_write_begins();
        file = flash_file("flag", "wb");
        fputc('1', file);
    }
    fclose(file);
    return true;
}

bool hal_state_load(struct zb_state *state)
{
    FILE *file = flash_file("zbridge.state", "rb");
    bool done = file && fread(state, sizeof *state, 1, file) == 1;
    if (file)
        fclose(file);
    return done;
}

bool hal_state_save(const struct zb_state *state)
{
    FILE *file;
    flash_write_begins();
    file = flash_file("zbridge.state", "wb");
    fwrite(state, sizeof *state, 1, file);
    fclose(file);
    return true;
}

bool hal_state_clear(void)
{
    char path[512];
    flash_write_begins();
    snprintf(path, sizeof path, "%s/zbridge.state", getenv("ZB_FLASH"));
    unlink(path);
    return true;
}

int hal_console_read(uint8_t *buf, int max)
{
    ssize_t count = read(STDIN_FILENO, buf, (size_t)max);
    return count > 0 ? (int)count : 0;
}

void hal_console_write(const char *text)
{
    fputs(text, stdout);
    fflush(stdout);
}

int main(void)
{
    static struct zb_config config;
    signal(SIGPIPE, SIG_IGN);
    fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK);
    hal_crash_trap(true);
    zb_rollback_start();
    if (!hal_config_load(&config, sizeof config) || !zb_config_valid(&config))
        zb_config_defaults(&config);
    zb_bridge_run(&config);
}
