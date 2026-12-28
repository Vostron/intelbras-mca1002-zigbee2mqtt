/* Porta para o SV32WB06 (SDK SSV.tiramisu 20Q2.2141). Conferida num emulador do chip e em uso num hub de verdade. */
#include "zbridge.h"

#include <stdio.h>
#include <string.h>

#include <soc_types.h>
#include <attrs.h>
#include <osal.h>
#include <sys_info.h>
#include <wifi_api.h>
#include <netstack.h>
#include <lwip/etharp.h>
#include <lwip/netif.h>
#include <lwip/tcpip.h>
#include <idmanage/pbuf.h>
#include <security/drv_security.h>
#include <phy/drv_phy.h>
#include <gpio/drv_gpio.h>
#include <pinmux/drv_pinmux.h>
#include <hsuart/drv_hsuart.h>
#include <uart/drv_comport.h>

#define WATCHDOG_MS 30000u
#define TX_FIFO 32
#define LSR_DATA 0x01u
#define LSR_OVERRUN 0x02u
#define LSR_ERRORS 0x1Cu
#define LSR_TX_EMPTY 0x20u

#define IO_SEL REG32(0xC0000500)
#define IO_SEL_32 REG32(0xC0000504)
#define FUN_SEL REG32(0xC0000560)
#define FUN1_SEL REG32(0xC0000564)

struct ring {
    volatile uint32_t head, tail; /* só a interrupção escreve head; só a tarefa escreve tail */
    uint32_t mask;
    uint8_t *data;
};

static uint8_t radio_data[4096], console_data[256];
static struct ring radio = {.mask = sizeof radio_data - 1, .data = radio_data};
static struct ring console = {.mask = sizeof console_data - 1, .data = console_data};

/* Ler o estado da linha apaga os erros nele, e a interrupção e a tarefa leem: cada uma conta os seus. */
static volatile struct zb_uart_stats seen_in_isr, seen_in_task;
static HSUART_HW_ID_E hw;
static struct zb_config *settings;

void zb_pins_start(void);

static void radio_isr(void) ATTRIBUTE_SECTION_HSUART_ISR;
static void radio_isr(void)
{
    uint32_t status;
    while ((status = hal_hsuart_get_line_status_ex(hw)) & LSR_DATA) {
        uint8_t byte = (uint8_t)hal_hsuart_direct_read_byte_ex(hw);
        if (status & LSR_OVERRUN)
            seen_in_isr.overruns++;
        if (status & LSR_ERRORS)
            seen_in_isr.line_errors++;
        if (radio.head - radio.tail > radio.mask) {
            seen_in_isr.dropped++;
        } else {
            radio.data[radio.head & radio.mask] = byte;
            radio.head++;
        }
    }
}

static void console_isr(void) ATTRIBUTE_SECTION_UART_ISR;
static void console_isr(void)
{
    while (drv_comport_get_line_status() & LSR_DATA) {
        uint8_t byte = (uint8_t)drv_comport_direct_read_byte();
        if (console.head - console.tail <= console.mask) {
            console.data[console.head & console.mask] = byte;
            console.head++;
        }
    }
}

static int take(struct ring *ring, uint8_t *buf, int max)
{
    int count = 0;
    while (count < max && ring->tail != ring->head) {
        buf[count++] = ring->data[ring->tail & ring->mask];
        ring->tail++;
    }
    return count;
}

uint32_t hal_now_ms(void)
{
    return OS_GetSysTick() * OS_TICK_RATE_MS;
}

void hal_sleep_ms(uint32_t ms)
{
    OS_MsDelay(ms);
}

/* Os pares são os da tabela de pinos do hub (0x13000 da flash), que já vem com as duas UARTs ligadas. */
bool hal_uart_open(uint8_t uart, uint32_t baud)
{
    uint32_t io = IO_SEL, io_32 = IO_SEL_32, function = FUN_SEL;
    hw = uart == 1 ? HSUART_1 : HSUART_2;
    drv_hsuart_init_ex(hw);
    drv_hsuart_sw_rst_ex(hw);
    drv_hsuart_set_fifo_ex(hw, HSUART_INT_RX_FIFO_TRIG_LV_8);
    if (drv_hsuart_set_format_ex(hw, (int32_t)baud, HSUART_WLS_8, HSUART_STB_1, HSUART_PARITY_DISABLE) != 0)
        return false;
    if (uart == 1) {
        io |= (1u << GPIO_30) | (1u << GPIO_31);
        function |= 1u << SEL_UART1;
    } else {
        io_32 |= (1u << GPIO_BIT_36) | (1u << GPIO_BIT_37);
        function |= 1u << SEL_UART2_III;
    }
    hal_pinmux_set_raw_ex(io, io_32, function, FUN1_SEL);
    drv_hsuart_register_isr_ex(hw, HSUART_RX_DATA_READY_IE, radio_isr);
    return true;
}

int hal_uart_read(uint8_t *buf, int max)
{
    return take(&radio, buf, max);
}

int hal_uart_write(const uint8_t *buf, int len)
{
    uint32_t status = drv_hsuart_get_line_status_ex(hw);
    if (status & LSR_OVERRUN)
        seen_in_task.overruns++;
    if (status & LSR_ERRORS)
        seen_in_task.line_errors++;
    if (!(status & LSR_TX_EMPTY))
        return 0;
    return drv_hsuart_write_fifo_ex(hw, buf, len < TX_FIFO ? len : TX_FIFO, HSUART_NON_BLOCKING);
}

void hal_uart_stats(struct zb_uart_stats *stats)
{
    stats->overruns = seen_in_isr.overruns + seen_in_task.overruns;
    stats->line_errors = seen_in_isr.line_errors + seen_in_task.line_errors;
    stats->dropped = seen_in_isr.dropped;
}

void hal_link(struct zb_link *link)
{
    u8 dhcp, ssid[33], ssid_len = 32, mac[6], rssi = 0, channel;
    u32 ip = 0, mask, gateway, dns;
    link->up = get_wifi_status() == 1 && get_if_config(&dhcp, &ip, &mask, &gateway, &dns) == 0 && ip != 0;
    link->ip = ip;
    link->rssi = link->up && get_connectap_info(0, ssid, &ssid_len, mac, sizeof mac, &rssi, &channel) == 0 ? -(int)rssi : 0;
}

static void on_wifi(WIFI_RSP *response)
{
    if (response->wifistatus == 0)
        printf("wifi: disconnected, reason %d code %u\n", response->reason, response->code);
}

static void wifi_connect_configured(void)
{
    DUT_wifi_start(DUT_STA);
    set_power_mode(0, DUT_STA);
    if (wifi_connect_active_4((u8 *)settings->ssid, (u8)strlen(settings->ssid), (u8 *)settings->key, (u8)strlen(settings->key),
                              NET80211_CRYPT_CCMP, 0, NULL, 0, on_wifi) != 0)
        printf("wifi: connect refused by the stack\n");
}

void hal_wifi_restart(void)
{
    DUT_wifi_stop();
    wifi_connect_configured();
}

/* Roda na tarefa do lwIP, a única que pode mexer no ARP. */
static void announce(void *context)
{
    const struct zb_config *config = context;
    struct netif *wifi;
    NETIF_FOREACH(wifi) {
        if (!netif_is_up(wifi) || !netif_is_link_up(wifi) || !netif_ip4_addr(wifi)->addr)
            continue;
        if (netif_ip4_gw(wifi)->addr)
            etharp_request(wifi, netif_ip4_gw(wifi));
        for (int i = 0; i < 2 * ZB_ALLOW_MAX; i++) {
            ip4_addr_t peer = {i < ZB_ALLOW_MAX ? config->allow[i] : config->metrics_allow[i - ZB_ALLOW_MAX]};
            if (peer.addr && ip4_addr_netcmp(&peer, netif_ip4_addr(wifi), netif_ip4_netmask(wifi)))
                etharp_request(wifi, &peer);
        }
    }
}

void hal_announce(const struct zb_config *config)
{
    tcpip_try_callback(announce, (void *)config);
}

/*
 * O drv_wdt_kick do SDK regrava o que acabou de ler do registrador. Se a leitura for o tempo que falta, e não o
 * configurado, ele não ganha tempo nenhum. Aqui o prazo inteiro é escrito toda vez, nos registradores que
 * hal_wdt_init e hal_wdt_enable usam.
 */
static void watchdog_set(uint32_t ms)
{
    REG32(0xC000001C) |= 0x80;
    REG32(0xC0000284) = 0x80000000u | ms;
}

void hal_watchdog_kick(void)
{
    watchdog_set(WATCHDOG_MS);
}

/* O bootloader do fabricante abre o console dele, e não o programa, quando este bit está ligado. Só a falta de energia o apaga. */
#define BOOT_FLAGS REG32(0xCCB0B0C0)
#define BOOT_FLAG_CONSOLE 4u

/*
 * Entra no lugar da segunda função da partida (-Wl,--wrap); antes dela só rodam o começo em assembly e
 * _soc_clk_init, que são do SDK. A RAM ainda não foi preparada: nada aqui pode usar variável global.
 */
uint32_t __real__soc_io_init(void);
uint32_t __wrap__soc_io_init(void)
{
    hal_crash_trap(true);
    hal_watchdog_kick();
    return __real__soc_io_init();
}

void hal_crash_trap(bool on)
{
    if (on)
        BOOT_FLAGS |= BOOT_FLAG_CONSOLE;
    else
        BOOT_FLAGS &= ~BOOT_FLAG_CONSOLE;
}

static void restart(void)
{
    watchdog_set(100);
    for (;;)
        OS_MsDelay(1000);
}

void hal_reboot(void)
{
    hal_crash_trap(false);
    restart();
}

void hal_bootloader_console(void)
{
    hal_crash_trap(true);
    restart();
}

const char *hal_reset_reason(void)
{
    switch (sys_reset_reason()) {
    case RST_POWERON:
        return "power-on";
    case RST_MCU_WDT:
        return "mcu-watchdog";
    case RST_SYS_WDT:
        return "watchdog-or-reboot";
    default:
        return "other";
    }
}

uint32_t hal_heap_free(void)
{
    return OS_MemRemainSize();
}

int hal_console_read(uint8_t *buf, int max)
{
    return take(&console, buf, max);
}

void hal_console_write(const char *text)
{
    printf("%s", text);
}

void zb_sv32_task(void *unused)
{
    static struct zb_config config;
    static NETSTACK_CONFIG names = {"zbridge", "zbridge"};
    (void)unused;

    hal_watchdog_kick();
    zb_pins_start();
    zb_rollback_start();
    if (!hal_config_load(&config, sizeof config) || !zb_config_valid(&config))
        zb_config_defaults(&config);
    settings = &config;

    /* No nível INFO a biblioteca Wi-Fi escreve a senha da rede no console ("Connect AP: Password="). */
    set_tag_level(LOG_TAG_WIFI, LOG_WARN);
    RADIO_INIT(DEFAULT_COUNTRY_CODE, DEFAULT_RATE_MASK_VALUE, FALSE);
    if (config.mac_set)
        set_local_mac(0, config.mac, sizeof config.mac);
    netstack_init(&names);
    drv_comport_register_isr(COMPORT_RX_DATA_READY_IE, console_isr);
    if (zb_config_ready(&config))
        wifi_connect_configured();
    zb_bridge_run(&config);
}
