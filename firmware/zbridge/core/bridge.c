#include "zbridge.h"
#include "zsocket.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ASH_FLAG 0x7E       /* fim de quadro do protocolo serial do EmberZNet */
#define COALESCE_MS 3u
#define KEEPALIVE_IDLE_S 30
#define KEEPALIVE_INTERVAL_S 10
#define KEEPALIVE_COUNT 3

static struct zb_config *config;
static int zigbee_listener = -1, metrics_listener = -1;

static struct {
    int fd;
    uint8_t to_uart[1024];
    int to_uart_len;
    uint8_t to_net[1024];
    int to_net_len;
    uint32_t last_uart_ms;     /* último byte recebido, para juntar pedaços */
    uint32_t progress_ms;      /* último envio aceito pela rede */
} client = {.fd = -1};

static struct {
    int fd;
    uint32_t peer;
    uint32_t since_ms;
    char request[1024];
    int request_len;
    char response[2816];
    int response_len;
    int sent;
} http = {.fd = -1};

static struct {
    uint64_t uptime_ms;
    uint32_t connects, takeovers, stalls;
    uint32_t denied_zigbee, denied_metrics;
    uint32_t to_uart, from_uart, discarded;
    uint32_t wifi_restarts, announces;
    uint32_t loop_max_ms;
    uint64_t last_rx_ms;
    bool rx_seen;
} stats;

static uint32_t last_ms, last_check_ms, down_since_ms, last_restart_ms, last_announce_ms;
static bool was_up;

static bool nonblocking(int fd)
{
    return fcntl(fd, F_SETFL, O_NONBLOCK) >= 0;
}

static bool would_block(void)
{
    return errno == EWOULDBLOCK || errno == EAGAIN;
}

static int listen_on(uint16_t port)
{
    struct sockaddr_in address;
    int on = 1;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    memset(&address, 0, sizeof address);
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(fd, (struct sockaddr *)&address, sizeof address) < 0 || listen(fd, 2) < 0 || !nonblocking(fd)) {
        zb_close(fd);
        return -1;
    }
    return fd;
}

static bool may_control(uint32_t ip)
{
    return zb_allowed(config->allow, ip);
}

static bool may_read(uint32_t ip)
{
    return zb_allowed(config->metrics_allow, ip);
}

static bool may_ask(uint32_t ip)
{
    return may_control(ip) || may_read(ip);
}

static int accept_allowed(int listener, bool (*allowed)(uint32_t ip), uint32_t *denied)
{
    struct sockaddr_in peer;
    socklen_t len = sizeof peer;
    int fd = accept(listener, (struct sockaddr *)&peer, &len);
    if (fd < 0)
        return -1;
    if (!allowed(peer.sin_addr.s_addr)) {
        (*denied)++;
        zb_close(fd);
        return -1;
    }
    if (!nonblocking(fd)) {
        zb_close(fd);
        return -1;
    }
    return fd;
}

static void drop_client(void)
{
    if (client.fd >= 0)
        zb_close(client.fd);
    client.fd = -1;
    client.to_uart_len = 0;
    client.to_net_len = 0;
}

static void drop_http(void)
{
    if (http.fd >= 0)
        zb_close(http.fd);
    http.fd = -1;
}

static void accept_client(void)
{
    uint8_t stale[64];
    int count, on = 1, idle = KEEPALIVE_IDLE_S, interval = KEEPALIVE_INTERVAL_S, probes = KEEPALIVE_COUNT;
    int fd = accept_allowed(zigbee_listener, may_control, &stats.denied_zigbee);
    if (fd < 0)
        return;
    /* A conexão nova vence: é o Z2M voltando depois de cair sem se despedir. */
    if (client.fd >= 0)
        stats.takeovers++;
    drop_client();
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof on);
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof idle);
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &interval, sizeof interval);
    setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &probes, sizeof probes);
    while ((count = hal_uart_read(stale, sizeof stale)) > 0)
        stats.discarded += (uint32_t)count;
    client.fd = fd;
    client.progress_ms = hal_now_ms();
    stats.connects++;
}

static void read_client(void)
{
    int count = (int)recv(client.fd, client.to_uart + client.to_uart_len, sizeof client.to_uart - (size_t)client.to_uart_len, 0);
    if (count > 0) {
        zb_joining_watch(client.to_uart + client.to_uart_len, count, stats.uptime_ms);
        client.to_uart_len += count;
    } else if (count == 0 || !would_block()) {
        drop_client();
    }
}

static void pump_to_uart(void)
{
    int written;
    while (client.to_uart_len && (written = hal_uart_write(client.to_uart, client.to_uart_len)) > 0) {
        client.to_uart_len -= written;
        memmove(client.to_uart, client.to_uart + written, (size_t)client.to_uart_len);
        stats.to_uart += (uint32_t)written;
    }
}

static void read_uart(uint32_t now)
{
    uint8_t unused[256];
    bool connected = client.fd >= 0;
    int room = connected ? (int)sizeof client.to_net - client.to_net_len : (int)sizeof unused;
    int count = room ? hal_uart_read(connected ? client.to_net + client.to_net_len : unused, room) : 0;
    if (count <= 0)
        return;
    stats.last_rx_ms = stats.uptime_ms;
    stats.rx_seen = true;
    stats.from_uart += (uint32_t)count;
    if (!connected) {
        stats.discarded += (uint32_t)count;
        return;
    }
    client.to_net_len += count;
    client.last_uart_ms = now;
}

static void pump_to_net(uint32_t now)
{
    int sent;
    if (client.fd < 0)
        return;
    if (!client.to_net_len) {
        client.progress_ms = now;
        return;
    }
    if (client.to_net[client.to_net_len - 1] != ASH_FLAG && client.to_net_len < 256 && now - client.last_uart_ms < COALESCE_MS)
        return;
    sent = (int)send(client.fd, client.to_net, (size_t)client.to_net_len, 0);
    if (sent > 0) {
        client.to_net_len -= sent;
        memmove(client.to_net, client.to_net + sent, (size_t)client.to_net_len);
        client.progress_ms = now;
    } else if (sent < 0 && !would_block()) {
        drop_client();
    } else if (now - client.progress_ms > ZB_STALL_MS) {
        stats.stalls++;
        drop_client();
    }
}

static void metric(void (*put)(const char *text), const char *format, ...)
{
    char text[256];
    va_list args;
    va_start(args, format);
    vsnprintf(text, sizeof text, format, args);
    va_end(args);
    put(text);
}

/* Conta em 32 bits (volta a zero como um reinício) porque a libc do chip não imprime 64. */
void zb_metrics(void (*put)(const char *text))
{
    struct zb_link link;
    struct zb_uart_stats uart;
    hal_link(&link);
    hal_uart_stats(&uart);

#define COUNTER(name, value) metric(put, "# TYPE zbridge_" name " counter\nzbridge_" name " %lu\n", (unsigned long)(value))
#define GAUGE(name, value) metric(put, "# TYPE zbridge_" name " gauge\nzbridge_" name " %ld\n", (long)(value))
    metric(put, "# TYPE zbridge_info gauge\nzbridge_info{version=\"%s\",uart=\"%u\",last_reset=\"%s\"} 1\n",
           ZB_VERSION, config->uart, hal_reset_reason());
    GAUGE("uptime_seconds", stats.uptime_ms / 1000);
    GAUGE("trial", zb_rollback_mode() == ZB_TRIAL);
    GAUGE("wifi_up", link.up);
    if (link.up)
        GAUGE("wifi_rssi_dbm", link.rssi);
    COUNTER("wifi_restarts_total", stats.wifi_restarts);
    COUNTER("announces_total", stats.announces);
    GAUGE("client_connected", client.fd >= 0);
    COUNTER("client_connects_total", stats.connects);
    COUNTER("client_takeovers_total", stats.takeovers);
    COUNTER("client_stalls_total", stats.stalls);
    metric(put, "# TYPE zbridge_denied_total counter\nzbridge_denied_total{listener=\"zigbee\"} %lu\nzbridge_denied_total{listener=\"metrics\"} %lu\n",
           (unsigned long)stats.denied_zigbee, (unsigned long)stats.denied_metrics);
    COUNTER("to_zigbee_bytes_total", stats.to_uart);
    COUNTER("from_zigbee_bytes_total", stats.from_uart);
    COUNTER("from_zigbee_discarded_bytes_total", stats.discarded);
    if (stats.rx_seen)
        GAUGE("from_zigbee_silence_seconds", (stats.uptime_ms - stats.last_rx_ms) / 1000);
    COUNTER("uart_overruns_total", uart.overruns);
    COUNTER("uart_line_errors_total", uart.line_errors);
    COUNTER("uart_dropped_bytes_total", uart.dropped);
    GAUGE("siren_on", zb_siren_on());
    GAUGE("heap_free_bytes", hal_heap_free());
    GAUGE("loop_max_milliseconds", stats.loop_max_ms);
#undef COUNTER
#undef GAUGE
}

static void accept_http(uint32_t now)
{
    struct sockaddr_in peer;
    socklen_t len = sizeof peer;
    int fd = accept_allowed(metrics_listener, may_ask, &stats.denied_metrics);
    if (fd < 0)
        return;
    drop_http();
    if (getpeername(fd, (struct sockaddr *)&peer, &len) < 0) {
        zb_close(fd);
        return;
    }
    http.fd = fd;
    http.peer = peer.sin_addr.s_addr;
    http.since_ms = now;
    http.request_len = http.response_len = http.sent = 0;
}

static void respond(const char *status, const char *type, const char *body)
{
    http.response_len = snprintf(http.response, sizeof http.response,
                                 "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %u\r\nConnection: close\r\n\r\n%s",
                                 status, type, (unsigned)strlen(body), body);
}

static void write_response(const char *text)
{
    size_t len = strlen(text);
    if ((size_t)http.response_len + len < sizeof http.response) {
        memcpy(http.response + http.response_len, text, len + 1);
        http.response_len += (int)len;
    }
}

/* O cabeçalho leva o tamanho do corpo, que só se conhece depois: o corpo é escrito adiante e recuado. */
static void respond_metrics(void)
{
    enum { BODY = 128 };
    char head[BODY];
    int head_len, body_len;
    http.response_len = BODY;
    zb_metrics(write_response);
    body_len = http.response_len - BODY;
    head_len = snprintf(head, sizeof head, "HTTP/1.1 200 OK\r\nContent-Type: text/plain; version=0.0.4\r\nContent-Length: %d\r\nConnection: close\r\n\r\n", body_len);
    memmove(http.response + head_len, http.response + BODY, (size_t)body_len);
    memcpy(http.response, head, (size_t)head_len);
    http.response_len = head_len + body_len;
}

/* O corpo do pedido, ou NULL enquanto ele não chegou inteiro. */
static const char *http_body(void)
{
    static const char name[] = "\r\ncontent-length:";
    char *body = strstr(http.request, "\r\n\r\n");
    size_t wanted = 0;
    if (!body)
        return NULL;
    for (const char *at = http.request; at < body; at++) {
        size_t i = 0;
        while (name[i] && (name[i] == at[i] || (at[i] >= 'A' && at[i] <= 'Z' && name[i] == at[i] + 32)))
            i++;
        if (!name[i])
            wanted = strtoul(at + i, NULL, 10);
    }
    body += 4;
    return strlen(body) >= wanted ? body : NULL;
}

static bool asks(const char *route)
{
    return !strncmp(http.request, route, strlen(route));
}

static void respond_panel(const char *command)
{
    char answer[ZB_ANSWER_MAX];
    const char *name = strchr(http.request, '/') + 1;
    switch (zb_panel(name, strcspn(name, " \r"), command, answer, sizeof answer)) {
    case ZB_DONE:
        respond("200 OK", "application/json", answer);
        break;
    case ZB_REFUSED:
        respond("400 Bad Request", "text/plain", answer);
        break;
    default:
        respond("404 Not Found", "text/plain", "");
    }
}

static void read_http(void)
{
    const char *body;
    int count = (int)recv(http.fd, http.request + http.request_len, sizeof http.request - 1 - (size_t)http.request_len, 0);
    if (count <= 0) {
        if (count == 0 || !would_block())
            drop_http();
        return;
    }
    http.request_len += count;
    http.request[http.request_len] = 0;
    body = http_body();
    if (!body) {
        if (http.request_len == (int)sizeof http.request - 1)
            drop_http();
        return;
    }
    if (asks("GET /metrics ") && may_read(http.peer))
        respond_metrics();
    else if ((asks("GET /") || asks("POST /")) && may_control(http.peer))
        respond_panel(asks("POST ") ? body : NULL);
    else
        respond("404 Not Found", "text/plain", "");
}

static void pump_http(uint32_t now)
{
    if (http.fd < 0)
        return;
    if (http.response_len) {
        int sent = (int)send(http.fd, http.response + http.sent, (size_t)(http.response_len - http.sent), 0);
        if (sent > 0)
            http.sent += sent;
        if (http.sent == http.response_len || (sent < 0 && !would_block())) {
            drop_http();
            return;
        }
    }
    if (now - http.since_ms > ZB_HTTP_TIMEOUT_MS)
        drop_http();
}

/*
 * Sem rede: espera a biblioteca Wi-Fi reconectar sozinha e, se não resolver, reinicia o chip. Visto num hub:
 * depois de uma queda, hal_wifi_restart não reconectou em 9 tentativas, e o reinício reconectou na hora.
 * Enquanto uma partida a mais ainda pode levar ao firmware original, vale só o prazo longo.
 */
static void supervise(uint32_t now)
{
    struct zb_link link;
    uint32_t offline;
    if (now - last_check_ms < ZB_LINK_CHECK_MS)
        return;
    last_check_ms = now;
    hal_link(&link);
    if (link.up) {
        const uint8_t *ip = (const uint8_t *)&link.ip;
        if (!was_up)
            zb_print("\r\nonline %u.%u.%u.%u\r\n", ip[0], ip[1], ip[2], ip[3]);
        /*
         * Visto num hub: o chip deixa de receber broadcast do Wi-Fi, e quem não sabe o MAC dele não o acha mais.
         * Quem recebe a nossa pergunta de ARP guarda o nosso MAC e daí em diante fala direto com a gente.
         */
        if (!was_up || now - last_announce_ms >= ZB_ANNOUNCE_MS) {
            last_announce_ms = now;
            stats.announces++;
            hal_announce(config);
        }
        was_up = true;
        return;
    }
    if (was_up) {
        was_up = false;
        down_since_ms = last_restart_ms = now;
        zb_print("\r\noffline\r\n");
    }
    offline = now - down_since_ms;
    if (offline > ZB_OFFLINE_REBOOT_MS || (offline > ZB_LOST_REBOOT_MS && zb_rollback_settled() && !zb_siren_on())) {
        hal_reboot();
    } else if (now - last_restart_ms > ZB_WIFI_RETRY_MS) {
        last_restart_ms = now;
        stats.wifi_restarts++;
        hal_wifi_restart();
    }
}

static void serve(uint32_t now)
{
    fd_set readable;
    struct timeval timeout = {0, client.fd >= 0 ? 1000 : 20000};
    int highest = -1;

    if (zigbee_listener < 0)
        zigbee_listener = listen_on(config->port);
    if (metrics_listener < 0)
        metrics_listener = listen_on(config->metrics_port);

    FD_ZERO(&readable);
#define WATCH(fd, wanted) do { if ((fd) >= 0 && (wanted)) { FD_SET(fd, &readable); if ((fd) > highest) highest = (fd); } } while (0)
    WATCH(zigbee_listener, true);
    WATCH(metrics_listener, true);
    WATCH(client.fd, client.to_uart_len < (int)sizeof client.to_uart);
    WATCH(http.fd, !http.response_len);
#undef WATCH
    if (select(highest + 1, &readable, NULL, NULL, &timeout) < 0) {
        FD_ZERO(&readable);
        hal_sleep_ms(1);
    }

    if (client.fd >= 0 && FD_ISSET(client.fd, &readable))
        read_client();
    if (http.fd >= 0 && FD_ISSET(http.fd, &readable))
        read_http();
    if (zigbee_listener >= 0 && FD_ISSET(zigbee_listener, &readable))
        accept_client();
    if (metrics_listener >= 0 && FD_ISSET(metrics_listener, &readable))
        accept_http(now);
}

void zb_bridge_run(struct zb_config *running)
{
    bool ready;
    config = running;
    ready = zb_config_ready(config) && hal_uart_open(config->uart, config->baud);
    last_ms = last_check_ms = down_since_ms = last_restart_ms = hal_now_ms();
    zb_panel_start();
    zb_console_start(config);
    if (!ready)
        zb_print("not configured: type help\r\n> ");

    for (;;) {
        uint32_t now = hal_now_ms(), elapsed = now - last_ms;
        last_ms = now;
        stats.uptime_ms += elapsed;
        if (elapsed > stats.loop_max_ms)
            stats.loop_max_ms = elapsed;
        hal_watchdog_kick();
        zb_console_poll();
        zb_rollback_poll(stats.uptime_ms);
        zb_panel_poll(stats.uptime_ms, ready, was_up);
        if (!ready) {
            hal_sleep_ms(20);
            continue;
        }
        serve(now);
        now = hal_now_ms();
        pump_to_uart();
        read_uart(now);
        pump_to_net(now);
        pump_http(now);
        supervise(now);
    }
}
