/* Emulador do SV32WB06 (nds32 D10F) para rodar a imagem do zbridge no computador, da partida até a tarefa principal. */
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <signal.h>
#include <poll.h>
#include <pty.h>
#include <termios.h>
#include <unistd.h>
#ifdef BOOT
#include "tab_bl.h"
#define ILM_AT 0x320
#define ENTRY 0x30000040
#else
#include "tab.h"
#define ILM_AT 0x2110C
#define ENTRY 0x30021000
#endif

#ifndef ILM_SIZE
#error "compile com o compila.sh: ele descobre o ILM_SIZE da imagem"
#endif
typedef uint32_t u32; typedef uint64_t u64; typedef int32_t s32; typedef int64_t s64;
enum {FP = 28, GP, LP, SP, TA = 15};

static uint8_t ilm[0x100000], dlm[0x40000], ret_ram[0x4000], flash[0x400000], ref_ilm[0x20000];
static const struct row *map_ilm[0x10000], *map_flash[0x200000], *map_ret[0x100];
static u32 r[32], fs[32], pc, next, sr[128];
static u64 ns, instr;           /* tempo simulado */
static u32 regs[0x100000 / 4], regs2[0x10000 / 4];
static u32 pmu[0x100000 / 4];
static u64 seen_r[0x100000 / 4 / 64], seen_w[0x100000 / 4 / 64];
static int trace, live_wdt = 0, quiet_regs;
static u32 last_pc[64]; static unsigned last_n;
static u64 flash_busy_until; static bool xip_off; static u64 violations, sram_hits;
static u64 erases, programs, erase_ns = 45000000, prog_ns = 700000;
static const char *flash_out;
static u64 limit_ns = 60ull * 1000000000;
static char console_in[4096]; static u64 console_at; 
static bool st_flag, st_run; static u32 raw_irq; static u64 st_base; static u32 st_val; /* us */
static u32 wdt_reg; static u64 wdt_deadline, wdt_max_gap, wdt_last;
static u64 swi_pending; static bool until_trap_off;

static void symbols_load(const char *path);
static const char *symbol(u32 at);

static volatile sig_atomic_t stop; static void on_term(int s) { (void)s; stop = 1; }
static void die(const char *format, ...) __attribute__((noreturn));
static void finish(int code)
{
    fflush(stdout); fprintf(stderr, "\narmadilha %s, aviso de atualizacao %08x\n", pmu[0xB0C0 / 4] & 4 ? "ligada" : "desligada", *(u32 *)(flash + 0x10000));
    if (flash_out) { FILE *f = fopen(flash_out, "wb"); fwrite(flash, 1, sizeof flash, f); fclose(f); }
    fflush(stdout);
    fprintf(stderr, "fim: t=%.3f s, %llu M instrucoes, %llu apagamentos, %llu paginas, maior intervalo sem alimentar o watchdog %.2f s, %llu acessos a flash ocupada\n",
            ns / 1e9, (unsigned long long)instr / 1000000, (unsigned long long)erases, (unsigned long long)programs, wdt_max_gap / 1e9, (unsigned long long)violations);
    exit(code);
}
static void die(const char *format, ...)
{
    va_list list; va_start(list, format);
    fflush(stdout);
    fprintf(stderr, "\n*** t=%.6f s pc=%08x %s: ", ns / 1e9, pc, symbol(pc));
    vfprintf(stderr, format, list); fprintf(stderr, "\n");
    for (int i = 0; i < 32; i++) fprintf(stderr, "r%-2d %08x%s", i, r[i], i % 8 == 7 ? "\n" : "  ");
    fprintf(stderr, "lp em %s\n", symbol(r[LP]));
    for (int i = 40; i > 0; i--) fprintf(stderr, "%x %s\n", last_pc[(last_n - i) & 63], symbol(last_pc[(last_n - i) & 63]));
    finish(3);
}

/* Cache de instruções: só para saber se uma busca na flash ocupada sairia dela. 4 vias x 128 conjuntos x 32 bytes. */
static u32 tags[128][4]; static bool icache_on = true;
static bool icache(u32 at)
{
    u32 line = at >> 5, set = line & 127;
    for (int way = 0; way < 4; way++)
        if (tags[set][way] == line) {
            for (; way; way--) tags[set][way] = tags[set][way - 1];
            tags[set][0] = line; return true;
        }
    memmove(tags[set] + 1, tags[set], 3 * sizeof(u32)); tags[set][0] = line; return false;
}

/* Com -P a serial da J1 vira um terminal do Linux, para as ferramentas de verdade falarem com o emulador. */
static int terminal = -1; static uint8_t inbox[4096]; static int in_at, in_len;
static bool serial_ready(void)
{
    static u64 checked;
    if (terminal < 0) return console_in[0] && ns >= console_at;
    if (in_at < in_len) return true;
    if (ns - checked < 20000) return false;
    checked = ns;
    struct pollfd p = {terminal, POLLIN, 0};
    if (poll(&p, 1, 0) <= 0 || !(p.revents & POLLIN)) return false;
    in_len = (int)read(terminal, inbox, sizeof inbox); in_at = 0;
    return in_len > 0;
}
static uint8_t packets[128 << 16];
static uint8_t *memory(u32 at, u32 len, bool write)
{
    if (at + len <= 0x20000) return ilm + at;
    if (at >= 0x60000 && at + len <= 0xA0000) return ilm + at;
    if (at >= 0x100000 && at + len <= 0x120000) return dlm + at - 0x100000;
    if (at >= 0xD9000000 && at + len <= 0xD9004000) return ret_ram + at - 0xD9000000;
    if (at >= 0xE0000000 && at + len <= 0xE0800000) return packets + (at & 0x7FFFFF);
    if (at >= 0x30000000 && at + len <= 0x30400000 && !write) {
        if (ns < flash_busy_until) { if (!violations++) fprintf(stderr, "[leitura da flash ocupada em %s]\n", symbol(pc)); }
        return flash + at - 0x30000000;
    }
    return NULL;
}

static void unused_(void) {}
/* Só no bootloader: a fila de transmissão tem 16 lugares e a rotina dele escreve sem olhar se há vaga. */
static u64 tx_free[16]; static u32 tx_n, tx_lost; static u64 tx_last;
static u32 tx_pending(void) { u32 n = 0; for (int i = 0; i < 16; i++) n += tx_free[i] > ns; return n; }
static void uart_out(int c)
{
#ifdef BOOT
    if (tx_pending() == 16) { tx_lost++; return; }
    tx_last = (tx_last > ns ? tx_last : ns) + 21701; tx_free[tx_n++ & 15] = tx_last;
#endif
    if (terminal >= 0) { uint8_t b = (uint8_t)c; if (write(terminal, &b, 1) < 0) perror("serial"); }
    putchar(c); if (c == '\n') fflush(stdout); }

static u32 ms_val; static u64 ms_base; /* cronômetro em ms do bootloader */
static u32 mstick(void) { u64 ms = (ns - ms_base) / 1000000; return ms >= ms_val ? 0 : ms_val - (u32)ms; }
static u32 systick(void) { u64 us = (ns - st_base) / 1000; return us >= st_val ? 0 : st_val - (u32)us; }

static void spi_start(u32 total)
{
    uint8_t *tx = memory(regs[0x1000 / 4], 4, false), *rx = memory(regs[0x1004 / 4], 4, true);
    if (!tx) die("SPI sem buffer de saida");
    ns += total * 200ull;
    u32 address = tx[1] << 16 | tx[2] << 8 | tx[3];
    bool busy = ns < flash_busy_until;
    if (busy && tx[0] != 5) die("comando %02x com a flash ocupada", tx[0]);
    switch (tx[0]) {
    case 0x05:
        if (rx) memset(rx, busy ? 1 : 0, 4);
        if (busy) { u64 to = ns + systick() * 1000ull; ns = to < flash_busy_until ? to : flash_busy_until; }
        break;
    case 0x06: break;
    case 0x9F: if (rx) memcpy(rx, "\xEF\x40\x16\0", 4); break;
    case 0xD8:
#ifdef BOOT
        if (address & 0xFFFF || address < 0x21000 || address + 0x10000 > 0x221000) die("APAGOU BLOCO PROIBIDO %x", address);
        memset(flash + address, 0xFF, 0x10000); erases += 16; flash_busy_until = ns + 4 * erase_ns; break;
#else
        die("bloco de 64 KiB apagado pelo programa: %x", address);
#endif
    case 0x20:
        if (address >= sizeof flash) die("apagar fora da flash %x", address);
        if (address < 0x21000 && address != 0x10000) die("APAGOU SETOR PROIBIDO %x", address);
#ifndef BOOT
        if (address >= 0x21000 && address < 0x221000) die("APAGOU O PROPRIO PROGRAMA %x", address);
#endif
        memset(flash + (address & ~0xFFFu), 0xFF, 0x1000); erases++; flash_busy_until = ns + erase_ns; break;
    case 0x02:
        if (address < 0x21000 && (address & ~0xFFFu) != 0x10000) die("GRAVOU SETOR PROIBIDO %x", address);
#ifndef BOOT
        if (address >= 0x21000 && address < 0x221000) die("GRAVOU NO PROPRIO PROGRAMA %x", address);
#endif
        for (u32 i = 0; i + 4 < total; i++) flash[(address & ~0xFFu) | ((address + i) & 0xFF)] &= tx[4 + i];
        programs++; flash_busy_until = ns + prog_ns; break;
    default: die("comando SPI %02x desconhecido (total %u)", tx[0], total);
    }
}

static struct {u32 at, v;} far[1 << 16];
static u32 *far_register(u32 at)
{
    u32 i = (at >> 2) * 2654435761u >> 16;
    while (far[i].at && far[i].at != at) i = (i + 1) & 0xFFFF;
    far[i].at = at;
    return &far[i].v;
}
static void note(bool write, u32 at, u32 value)
{
    u32 index = (at & 0xFFFFF) / 4; u64 *seen = write ? seen_w : seen_r;
    if (quiet_regs || (seen[index / 64] >> (index % 64) & 1)) return;
    seen[index / 64] |= 1ull << (index % 64);
    if (trace) fprintf(stderr, "[%s %08x = %08x em %s]\n", write ? "escreve" : "le", at, value, symbol(pc));
}

/* Som: canal 1 do DMAC levando blocos estéreo de 16 bits a 16 kHz ao I2S0. Só o que o driver do SDK usa. */
#define AMPLIFIER (1u << 16) /* GPIO16 */
static u32 dmac[0x1000 / 4], dmac_raw[5], dmac_mask[5], dmac_on;
static struct { u32 sar, dar, llp, ctl1, ctl2, at; u64 done; } sound;
static FILE *sound_out; static u64 sound_blocks;
static bool dmac_line(void) { for (int i = 0; i < 5; i++) if (dmac_raw[i] & dmac_mask[i]) return true; return false; }
static u32 irq_lines(void) { return raw_irq | (u32)dmac_line() << 9; }
static void sound_fetch(u32 at)
{
    u32 *item = (u32 *)memory(at, 20, false);
    if (!item || at & 3) die("DMA: lista invalida em %08x", at);
    sound.at = at; sound.sar = item[0]; sound.dar = item[1]; sound.llp = item[2]; sound.ctl1 = item[3]; sound.ctl2 = item[4];
    u32 count = sound.ctl2 & 0xFFF;
    if (!count || !memory(sound.sar, 2 * count, false)) die("DMA: bloco invalido %08x, %u", sound.sar, count);
    sound.done = ns + count / 2 * 1000000000ull / 16000;
}
static void sound_poll(void)
{
    if (!(dmac_on & 2) || ns < sound.done) return;
    u32 count = sound.ctl2 & 0xFFF, level = regs[0x520 / 4] & ~regs[0x530 / 4] & AMPLIFIER; /* bit 0 em 0x530: o pino é saída */
    if (!sound_blocks++) fprintf(stderr, "[%.3f som: destino %08x, ctl %08x, %u amostras por bloco, amplificador %s, GPIO14 %s]\n", ns / 1e9, sound.dar, sound.ctl1, count,
        level ? "ligado" : "DESLIGADO", regs[0x500 / 4] >> 14 & regs[0x560 / 4] >> 23 & 1 ? "no audio" : "FORA do audio");
    if (sound_out) fwrite(memory(sound.sar, 2 * count, false), 2, count, sound_out);
    ((u32 *)memory(sound.at, 20, true))[4] = sound.ctl2 | 0x1000;
    dmac_raw[1] |= 2;
    if (sound.llp) sound_fetch(sound.llp);
    else { dmac_on &= ~2u; dmac_raw[0] |= 2; fprintf(stderr, "[%.3f som: fim, %llu blocos]\n", ns / 1e9, (unsigned long long)sound_blocks); sound_blocks = 0; }
}
static u32 dmac_read(u32 at)
{
    u32 n = (at - 0x2C0) / 8, k = (at - 0x2E8) / 8, m = (at - 0x310) / 8, all = 0;
    if (at >= 0x2C0 && n < 5) return dmac_raw[n];
    if (at >= 0x2E8 && k < 5) return dmac_raw[k] & dmac_mask[k];
    if (at >= 0x310 && m < 5) return dmac_mask[m];
    if (at == 0x360) { for (int i = 0; i < 5; i++) all |= (u32)!!(dmac_raw[i] & dmac_mask[i]) << i; return all; }
    if (at == 0x3A0) return dmac_on;
    return dmac[at / 4];
}
static void dmac_write(u32 at, u32 v)
{
    u32 enable = v >> 8 & 0xFF, bits = v & enable;
    if (at >= 0x338 && at < 0x360) { dmac_raw[(at - 0x338) / 8] &= ~v; return; }
    if (at >= 0x310 && at < 0x338) { u32 *mask = &dmac_mask[(at - 0x310) / 8]; *mask = (*mask & ~enable) | bits; return; }
    if (at == 0x3A0) {
        u32 before = dmac_on; dmac_on = (dmac_on & ~enable) | bits;
        if (dmac_on & ~2u) die("DMA: canal nao modelado %x", dmac_on);
        if (dmac_on & ~before & 2) {
            if (!(dmac[0x398 / 4] & 1)) die("DMA ligado sem o controlador");
            sound_fetch(dmac[(0x58 + 0x10) / 4]);
        }
        return;
    }
    dmac[at / 4] = v;
}

/* Buffers de pacote do MAC: 128 janelas de 64 KiB; aqui só são distribuídos em rodízio. */
static uint8_t packets[128 << 16]; static u32 packet_id;
static u32 io_read(u32 at)
{
    if (at == 0xCD010000) { packet_id = packet_id % 126 + 1; return 0xE0000000 | packet_id << 16; }
    if (at == 0xCF000010) return 200;
    if (at >= 0xC0000000 && at < 0xC0100000) {
        u32 v = regs[(at & 0xFFFFF) / 4];
        switch (at) {
        case 0xC0000C14: case 0xC0000D14: case 0xC0000E14:
            v = 0x60;
            if (at == 0xC0000C14 && serial_ready()) v |= 1;
#ifdef BOOT
            if (at == 0xC0000C14 && tx_pending()) v &= ~(tx_pending() == 16 ? 0x60u : 0x40u);
#endif
            return v;
        case 0xC0000C00:
            if (terminal >= 0) return serial_ready() ? inbox[in_at++] : 0;
            if (console_in[0] && ns >= console_at) { v = (uint8_t)console_in[0]; memmove(console_in, console_in + 1, sizeof console_in - 1); console_at = ns + 86000; if (v == '\n') console_at += 200000000; return v; }
            return 0;
        case 0xC00020BC: return serial_ready() ? 1u << 27 : 0;
        case 0xC0000C2C: return serial_ready() ? 1 : 0;
        case 0xC0000204: return systick();
        case 0xC0000244: return mstick();
        case 0xC000020C: v = st_flag ? 2 : 0; st_flag = false; return v | st_run;
        case 0xC00020C8: return irq_lines();
        case 0xC000100C: v &= ~9u; break;
        case 0xC000005C: v = 0x307; break;
        case 0xC0000000: v &= ~2u; break; /* reinício do MAC: o bit se apaga sozinho */
        case 0xC0000284:
            v = wdt_reg;
            if (live_wdt && wdt_deadline) v = (wdt_reg & ~0xFFFFu) | (u32)((wdt_deadline - ns) / 1000000);
            break;
        }
        note(false, at, v);
        return v;
    }
    if (at >= 0xD8000000 && at < 0xD8001000) return dmac_read(at & 0xFFF);
    if (at == 0xCCB0A838) return 0xFFFFFFFF; /* calibrações do rádio: sempre prontas */
    if (at >= 0xCCB00000 && at < 0xCCC00000) { note(false, at, pmu[(at & 0xFFFFF) / 4]); return pmu[(at & 0xFFFFF) / 4]; }
    if (at >= 0xD0000000 && at < 0xD0010000) return regs2[(at & 0xFFFF) / 4];
    if (at >= 0xC0000000 && at < 0xD0000000) { note(false, at, *far_register(at)); return *far_register(at); }
    die("leitura em endereco invalido %08x", at);
}

static void io_write(u32 at, u32 v)
{
    if (at >= 0xC0000000 && at < 0xC0100000) {
        switch (at) {
        case 0xC0000C00: uart_out(v & 0xFF); return;
        case 0xC0001010: spi_start(v); return;
        case 0xC0000240: ms_val = v; ms_base = ns; return;
        case 0xC0000204: st_val = v; st_base = ns; return;
        case 0xC000020C: st_run = v & 1; return;
        case 0xC00020F4: raw_irq &= ~v; return;
        case 0xC0000284:
            if (wdt_last && ns - wdt_last > wdt_max_gap) wdt_max_gap = ns - wdt_last;
            wdt_reg = v; wdt_last = ns; wdt_deadline = v & 0x80000000 ? ns + (v & 0xFFFF) * 1000000ull : 0; break;
        }
        note(true, at, v);
        if (at == 0xC0000520 && (v ^ regs[0x520 / 4]) & AMPLIFIER) fprintf(stderr, "[%.3f GPIO16 %s]\n", ns / 1e9, v & AMPLIFIER ? "alto" : "baixo");
        regs[(at & 0xFFFFF) / 4] = v;
        return;
    }
    if (at >= 0xD8000000 && at < 0xD8001000) { dmac_write(at & 0xFFF, v); return; }
    if (at == 0xCCB0B0C0) {
        fflush(stdout); fprintf(stderr, "[%.3f armadilha %s]\n", ns / 1e9, v & 4 ? "ligada" : "DESLIGADA");
        if (!(v & 4) && until_trap_off) finish(0);
    }
    if (at >= 0xCCB00000 && at < 0xCCC00000) { note(true, at, v); pmu[(at & 0xFFFFF) / 4] = v; return; }
    if (at >= 0xD0000000 && at < 0xD0010000) { regs2[(at & 0xFFFF) / 4] = v; return; }
    if (at >= 0xC0000000 && at < 0xD0000000) { note(true, at, v); *far_register(at) = v; return; }
    die("escrita em endereco invalido %08x", at);
}

/* lmw e smw são as únicas que aceitam endereço desalinhado. */
static bool any_address;
static u32 load(u32 at, u32 len)
{
    uint8_t *p = memory(at, len, false);
    if (at & (len - 1) && !any_address) die("leitura desalinhada %08x", at);
    if (!p) { u32 v = io_read(at & ~3u); return len == 4 ? v : (v >> (at & 3) * 8) & (len == 2 ? 0xFFFF : 0xFF); }
    return len == 4 ? *(u32 *)p : len == 2 ? *(uint16_t *)p : *p;
}

static void store(u32 at, u32 v, u32 len)
{
    uint8_t *p = memory(at, len, true);
    if (at & (len - 1) && !any_address) die("escrita desalinhada %08x", at);
    if (!p) {
        if (len != 4) { u32 old = io_read(at & ~3u), mask = (len == 2 ? 0xFFFFu : 0xFFu) << (at & 3) * 8; v = (old & ~mask) | ((v << (at & 3) * 8) & mask); }
        io_write(at & ~3u, v); return;
    }
    if (at < ILM_SIZE) die("escreveu %08x sobre o codigo em %08x", v, at);
    if (len == 4) *(u32 *)p = v; else if (len == 2) *(uint16_t *)p = v; else *p = v;
}

/* As cópias iniciais do código para a RAM passam por aqui. */
static bool starting = true;
static void store_raw(u32 at, u32 v)
{
    if (starting && at < 0x20000) { *(u32 *)(ilm + at) = v; return; }
    store(at, v, 4);
}

static void multiple(const struct row *o, bool is_load, bool down, bool before, bool update)
{
    u32 list[40], n = 0, base = r[o->r[1]];
    if (!(o->r[0] == SP && o->r[2] == SP)) for (u32 i = o->r[0]; i <= o->r[2]; i++) list[n++] = i;
    for (int bit = 3; bit >= 0; bit--) if (o->v >> bit & 1) list[n++] = 31 - bit;
    any_address = true;
    u32 low = down ? (before ? base - 4 * n : base - 4 * n + 4) : (before ? base + 4 : base);
    for (u32 i = 0; i < n; i++) {
        if (is_load) { u32 v = load(low + 4 * i, 4); r[list[i]] = v; } else store_raw(low + 4 * i, r[list[i]]);
    }
    any_address = false;
    if (update) r[o->r[1]] = down ? base - 4 * n : base + 4 * n;
}

static u64 pair(u32 n) { return (u64)r[n | 1] << 32 | r[n & ~1u]; }
static void set_pair(u32 n, u64 v) { r[n & ~1u] = (u32)v; r[n | 1] = (u32)(v >> 32); }
static u32 ror(u32 v, u32 n) { n &= 31; return n ? v >> n | v << (32 - n) : v; }

static bool interrupt(void)
{
    if (!(sr[SR_psw] & 1)) return false;
    u32 level = sr[SR_psw] >> 16 & 7, best = 99, irq = 0;
    u32 lines = raw_irq & ~regs[0x20C0 / 4];
    u32 group31 = regs[0xC04 / 4] & 1 && serial_ready() ? 1u << 27 : 0;
    group31 &= ~regs[0x20B4 / 4];
    (void)lines;
    if (swi_pending && (sr[SR_int_mask] >> 16 & 1)) { u32 p = sr[SR_int_pri] >> 2 & 3; if (p < level) best = p, irq = 1; }
    if (dmac_line() && sr[SR_int_mask2] >> 9 & 1 && !(regs[0x20C0 / 4] >> 9 & 1)) {
        u32 p = sr[SR_int_pri] >> 18 & 3; if (p < level && p < best) best = p, irq = 9;
    }
    if (raw_irq >> 20 & 1 && sr[SR_int_mask2] >> 20 & 1 && !(regs[0x20C0 / 4] >> 20 & 1)) {
        u32 p = sr[SR_int_pri2] >> 8 & 3; if (p < level && p < best) best = p, irq = 20;
    }
    if (group31 && sr[SR_int_mask2] >> 31 & 1 && !(regs[0x20C0 / 4] >> 31)) {
        u32 p = sr[SR_int_pri2] >> 30; if (p < level && p < best) best = p, irq = 31;
    }
    if (best == 99) return false;
    sr[SR_ipsw] = sr[SR_psw]; sr[SR_ipc] = pc;
    sr[SR_psw] = (sr[SR_psw] & ~0x70001u) | best << 16; sr[SR_psw] += 2;
    sr[SR_itype] = (9 + irq) << 5;
    pc = (9 + irq) * 16;
    return true;
}

static void tick(void)
{
    sound_poll();
    if (st_run && !systick()) {
        st_flag = true; raw_irq |= 1u << 20;
        u32 period = regs[0x200 / 4] ? regs[0x200 / 4] : 1000;
        st_base = ns; st_val = period;
    }
    if (wdt_deadline && ns > wdt_deadline) die("WATCHDOG: %u ms sem alimentar", wdt_reg & 0xFFFF);
    if (ns > limit_ns) { fprintf(stderr, "\n[tempo pedido acabou em %s]\n", symbol(pc)); finish(0); }
}

static u32 hooks[64], hook_n;
static void report_calls(void)
{
    for (u32 i = 0; i < hook_n; i++)
        if (pc == hooks[i]) { fflush(stdout); fprintf(stderr, "[%.6f %s(%x, %x, %x, %x) de %s]\n", ns / 1e9, symbol(pc), r[0], r[1], r[2], r[3], symbol(r[LP])); }
}

static void run(void);

int main(int argc, char **argv)
{
    const char *symbols = NULL, *image = NULL; char *hook_names[64]; int option, wanted = 0;
    pmu[0xB0CC / 4] = 1;
    regs[0x14 / 4] = 0x53535636; regs[0x10 / 4] = 0x30323043; regs[0xC4 / 4] = 0x54555249; regs[0xC0 / 4] = 0x534D4F20; /* nome do chip */
    *(u32 *)(ret_ram + 0x3FFC) = 0x60000000;
    *far_register(0xCD010020) = 0x3F3E; /* valor de partida do chip: o SDK lê antes de escrever e exige que não seja zero */
    while ((option = getopt(argc, argv, "EKP:S:s:f:o:t:c:C:h:e:p:VTI")) != -1)
        switch (option) {
        case 's': symbols = optarg; break;
        case 'f': image = optarg; break;
        case 'o': flash_out = optarg; break;
        case 't': limit_ns = (u64)(atof(optarg) * 1e9); break;
        case 'c': for (char *a = optarg, *b = console_in; *a; a++) *b++ = *a == '@' ? '\n' : *a; break;
        case 'C': console_at = (u64)(atof(optarg) * 1e9); break;
        case 'h': hook_names[wanted++] = optarg; break;
        case 'e': erase_ns = (u64)(atof(optarg) * 1e6); break;
        case 'p': prog_ns = (u64)(atof(optarg) * 1e6); break;
        case 'S': sound_out = fopen(optarg, "wb"); break;
        case 'K': pmu[0xB0C0 / 4] = 4; break;
        case 'P': {
            int other; struct termios raw; char name[100];
            if (openpty(&terminal, &other, name, NULL, NULL) < 0) { perror("openpty"); return 2; }
            tcgetattr(other, &raw); cfmakeraw(&raw); tcsetattr(other, TCSANOW, &raw);
            unlink(optarg); if (symlink(name, optarg) < 0) { perror(optarg); return 2; }
            break;
        }
        case 'E': until_trap_off = true; break;
        case 'V': live_wdt = 1; break;
        case 'T': trace = 1; break;
        case 'I': icache_on = false; break;
        default: return 2;
        }
    symbols_load(symbols); signal(SIGTERM, on_term);
    extern u32 symbol_at(const char *);
    for (int i = 0; i < wanted; i++) hooks[hook_n++] = symbol_at(hook_names[i]);
    memset(flash, 0xFF, sizeof flash);
    FILE *f = fopen(image, "rb"); if (!f || !fread(flash, 1, sizeof flash, f)) { perror(image); return 2; } fclose(f);
    for (size_t i = 0; i < sizeof rows / sizeof *rows; i++) {
        u32 at = rows[i].at;
        if (at < 0x20000) map_ilm[at / 2] = &rows[i];
        else if (at >= 0x30000000 && at < 0x30400000) map_flash[(at - 0x30000000) / 2] = &rows[i];
        else if (at >= 0xD9000000 && at < 0xD9000200) map_ret[(at - 0xD9000000) / 2] = &rows[i];
    }
    memcpy(ref_ilm, flash + ILM_AT, ILM_SIZE);
#ifdef BOOT
    memcpy(ref_ilm, flash + 0x324, 0xBC);
#endif
    sr[SR_psw] = 0x72000; sr[SR_msc_cfg] = 1u << 27; sr[SR_fucop_exist] = 0x80000001;
    sr[SR_icm_cfg] = 0x1C0 | 1 << 6 | 3 << 3 | 1; sr[SR_dcm_cfg] = 0xC0 | 1 << 3 | 1;
    memset(dlm, 0xA5, sizeof dlm); memset(ilm, 0xA5, sizeof ilm);
    pc = ENTRY;
    run();
}

#define A r[o->r[0]]
#define B r[o->r[1]]
#define C r[o->r[2]]
#define D r[o->r[3]]
#define V (o->v)
#define X (o->x)
#define OP(name) case I_##name
static float number(u32 v) { float f; memcpy(&f, &v, 4); return f; }
static u32 bits(float f) { u32 v; memcpy(&v, &f, 4); return v; }
static void run(void)
{
    u32 app_init = 0x4B8;
    for (;;) {
        const struct row *o;
        if ((++instr & 63) == 0) { ns += 640; tick(); if (stop) finish(0); }
        if (interrupt()) continue;
#ifdef BOOT
        if (pc == 0x30021000) { fprintf(stderr, "[%.3f o bootloader abriu o programa]\n", ns / 1e9); finish(0); }
#endif
        if (pc == app_init) starting = false;
        if (pc < 0x20000) {
            o = map_ilm[pc / 2];
            if (*(uint16_t *)(ilm + pc) != *(uint16_t *)(ref_ilm + pc)) die("codigo na RAM diferente da imagem");
        } else if (pc >= 0x30000000 && pc < 0x30400000) {
            o = map_flash[(pc - 0x30000000) / 2];
            bool hit = icache(pc);
            if (ns < flash_busy_until && !(hit && icache_on)) { if (violations++ < 5) fprintf(stderr, "[%.6f busca de instrucao na flash ocupada: %s, chamado de %s]\n", ns / 1e9, symbol(pc), symbol(r[LP])); }
        } else if (pc >= 0xD9000000 && pc < 0xD9000200) o = map_ret[(pc - 0xD9000000) / 2];
        else die("execucao em endereco invalido");
        if (!o || o->op == I_bad) die("instrucao invalida");
        last_pc[last_n++ & 63] = pc;
        if (hook_n) report_calls();
        const uint8_t *code = pc < 0x20000 ? ilm + pc : pc < 0x40000000 ? flash + pc - 0x30000000 : ret_ram + pc - 0xD9000000;
        next = pc + (*code & 0x80 ? 2 : 4);
        u32 t, stack = r[SP]; s64 q;
        switch (o->op) {
        OP(nop): OP(nop16): OP(dsb): OP(isb): OP(msync): OP(cctl): break;
        OP(j): OP(j8): next = V; break;
        OP(jal): r[LP] = next; next = V; break;
        OP(jr): OP(jr5): OP(ret): OP(ret5): next = A; break;
        OP(jral): t = B; A = next; next = t; break;
        OP(jral5): t = A; r[LP] = next; next = t; break;
        OP(jralnez): t = B; A = next; if (t) next = t; break;
        OP(beqz): OP(beqz38): if (!A) next = V; break;
        OP(bnez): OP(bnez38): if (A) next = V; break;
        OP(bgez): if ((s32)A >= 0) next = V; break;
        OP(bgtz): if ((s32)A > 0) next = V; break;
        OP(blez): if ((s32)A <= 0) next = V; break;
        OP(bltz): if ((s32)A < 0) next = V; break;
        OP(beq): if (A == B) next = V; break;
        OP(bne): if (A != B) next = V; break;
        OP(beqs38): if (A == r[5]) next = V; break;
        OP(bnes38): if (A != r[5]) next = V; break;
        OP(beqzs8): if (!r[TA]) next = V; break;
        OP(bnezs8): if (r[TA]) next = V; break;
        OP(beqc): if (A == X) next = V; break;
        OP(bnec): if (A != X) next = V; break;
        OP(sethi): A = V << 12; break;
        OP(movi): OP(movi55): OP(movpi45): A = V; break;
        OP(mov55): A = B; break;
        OP(movd44): t = r[o->r[1] | 1]; A = B; r[o->r[0] | 1] = t; break;
        OP(ori): A = B | V; break; OP(andi): A = B & V; break; OP(xori): A = B ^ V; break;
        OP(bitci): A = B & ~V; break; OP(bitc): A = B & ~C; break;
        OP(addi): OP(addi333): A = B + V; break;
        OP(subi333): A = B - V; break;
        OP(addi45): A += V; break; OP(subi45): A -= V; break;
        OP(subri): A = V - B; break;
        OP(addi_gp): A = r[GP] + V; break; OP(addri36_sp): A = r[SP] + V; break; OP(addi10_sp): r[SP] += V; break;
        OP(add): OP(add333): A = B + C; break; OP(add45): A += B; break;
        OP(sub): OP(sub333): A = B - C; break; OP(sub45): A -= B; break;
        OP(and): A = B & C; break; OP(or): A = B | C; break; OP(xor): A = B ^ C; break; OP(nor): A = ~(B | C); break;
        OP(and33): A &= B; break; OP(or33): A |= B; break; OP(xor33): A ^= B; break;
        OP(not33): A = ~B; break; OP(neg33): A = -B; break;
        OP(add_slli): A = B + (C << V); break; OP(add_srli): A = B + (C >> V); break;
        OP(sub_slli): A = B - (C << V); break; OP(and_slli): A = B & (C << V); break; OP(and_srli): A = B & (C >> V); break;
        OP(sub_srli): A = B - (C >> V); break;
        OP(or_slli): A = B | (C << V); break; OP(or_srli): A = B | (C >> V); break;
        OP(xor_slli): A = B ^ (C << V); break; OP(xor_srli): A = B ^ (C >> V); break;
        OP(slli): OP(slli333): A = B << V; break; OP(srli): A = B >> V; break; OP(srai): A = (u32)((s32)B >> V); break;
        OP(srli45): A >>= V; break; OP(srai45): A = (u32)((s32)A >> V); break;
        OP(sll): A = B << (C & 31); break; OP(srl): A = B >> (C & 31); break; OP(sra): A = (u32)((s32)B >> (C & 31)); break;
        OP(rotri): A = ror(B, V); break;
        OP(slt): A = B < C; break; OP(slts): A = (s32)B < (s32)C; break;
        OP(slti): A = B < V; break; OP(sltsi): A = (s32)B < (s32)V; break;
        OP(slt45): r[TA] = A < B; break; OP(slts45): r[TA] = (s32)A < (s32)B; break;
        OP(slti45): r[TA] = A < V; break; OP(sltsi45): r[TA] = (s32)A < (s32)V; break;
        OP(cmovz): if (!C) A = B; break; OP(cmovn): if (C) A = B; break;
        OP(mul): A = B * C; break; OP(mul33): A *= B; break; OP(maddr32): A += B * C; break; OP(msubr32): A -= B * C; break;
        OP(mulr64): set_pair(o->r[0], (u64)B * C); break; OP(umar64): set_pair(o->r[0], pair(o->r[0]) + (u64)B * C); break;
        OP(add64): set_pair(o->r[0], pair(o->r[1]) + pair(o->r[2])); break; OP(sub64): set_pair(o->r[0], pair(o->r[1]) - pair(o->r[2])); break;
        OP(divr): if (!D) die("divisao por zero"); t = C / D; q = C % D; B = (u32)q; A = t; break;
        OP(divsr): if (!D) die("divisao por zero"); q = (s64)(s32)C % (s32)D; t = (u32)((s64)(s32)C / (s32)D); B = (u32)q; A = t; break;
        OP(wext): A = (u32)(pair(o->r[1]) >> (C & 31)); break; OP(wexti): A = (u32)(pair(o->r[1]) >> V); break;
        OP(max): A = (s32)B > (s32)C ? B : C; break; OP(min): A = (s32)B < (s32)C ? B : C; break;
        OP(abs): A = (s32)B < 0 ? -B : B; break; OP(clz): A = B ? (u32)__builtin_clz(B) : 32; break;
        OP(wsbh): t = B; A = (t & 0xFF00FF) << 8 | (t >> 8 & 0xFF00FF); break;
        OP(pkbb16): A = B << 16 | (C & 0xFFFF); break;
        OP(bset): A = B | 1u << V; break; OP(bclr): A = B & ~(1u << V); break; OP(btst): A = B >> V & 1; break; OP(btgl): A = B ^ 1u << V; break;
        OP(fexti33): A &= (2u << V) - 1; break; OP(bmski33): A = A >> V & 1; break;
        OP(xlsb33): A = B & 1; break; OP(x11b33): A = B & 0x7FF; break;
        OP(zeb33): A = B & 0xFF; break; OP(zeh33): OP(zeh): A = B & 0xFFFF; break;
        OP(seb33): OP(seb): A = (u32)(int8_t)B; break; OP(seh33): OP(seh): A = (u32)(int16_t)B; break;

        OP(lwi): OP(lwi333): OP(lwi37): A = load(B + V, 4); break; OP(lwi450): A = load(B, 4); break;
        OP(lhi): OP(lhi333): A = load(B + V, 2); break; OP(lhsi): A = (u32)(int16_t)load(B + V, 2); break;
        OP(lbi): OP(lbi333): A = load(B + V, 1); break; OP(lbsi): A = (u32)(int8_t)load(B + V, 1); break;
        OP(lwi_gp): A = load(r[GP] + V, 4); break; OP(lhi_gp): A = load(r[GP] + V, 2); break; OP(lbi_gp): A = load(r[GP] + V, 1); break;
        OP(lbsi_gp): A = (u32)(int8_t)load(r[GP] + V, 1); break; OP(lhsi_gp): A = (u32)(int16_t)load(r[GP] + V, 2); break;
        OP(lwi37_sp): A = load(r[SP] + V, 4); break; OP(lwi45_fe): A = load(r[8] + V, 4); break;
        OP(lw): A = load(B + (C << V), 4); break; OP(lh): A = load(B + (C << V), 2); break; OP(lb): A = load(B + (C << V), 1); break;
        OP(lbs): A = (u32)(int8_t)load(B + (C << V), 1); break; OP(lhs): A = (u32)(int16_t)load(B + (C << V), 2); break;
        OP(lwi_bi): OP(lwi333_bi): t = load(B, 4); B += V; A = t; break; OP(lhi_bi): t = load(B, 2); B += V; A = t; break;
        OP(lbi_bi): t = load(B, 1); B += V; A = t; break; OP(lbsi_bi): t = (u32)(int8_t)load(B, 1); B += V; A = t; break;
        OP(lw_bi): t = load(B, 4); B += C << V; A = t; break;
        OP(swi): OP(swi333): OP(swi37): store(B + V, A, 4); break; OP(swi450): store(B, A, 4); break;
        OP(shi): OP(shi333): store(B + V, A, 2); break; OP(sbi): OP(sbi333): store(B + V, A, 1); break;
        OP(swi_gp): store(r[GP] + V, A, 4); break; OP(shi_gp): store(r[GP] + V, A, 2); break; OP(sbi_gp): store(r[GP] + V, A, 1); break;
        OP(swi37_sp): store(r[SP] + V, A, 4); break;
        OP(sw): store(B + (C << V), A, 4); break; OP(sh): store(B + (C << V), A, 2); break; OP(sb): store(B + (C << V), A, 1); break;
        OP(swi_bi): OP(swi333_bi): store_raw(B, A); B += V; break; OP(sbi_bi): store(B, A, 1); B += V; break;
        OP(lmw_bim): multiple(o, true, false, false, true); break; OP(lmw_bi): multiple(o, true, false, false, false); break;
        OP(lmw_bdm): multiple(o, true, true, false, true); break;
        OP(smw_bim): multiple(o, false, false, false, true); break; OP(smw_bi): multiple(o, false, false, false, false); break;
        OP(smw_bdm): multiple(o, false, true, false, true); break; OP(smw_adm): multiple(o, false, true, true, true); break;
        OP(push25): {
            struct row p = {0, 0, {6, SP, o->r[0], 0}, 0xE, 0}; multiple(&p, false, true, true, true); r[SP] -= V; break;
        }
        OP(pop25): {
            struct row p = {0, 0, {6, SP, o->r[0], 0}, 0xE, 0}; r[SP] += V; multiple(&p, true, false, false, true); next = r[LP]; break;
        }
        OP(lmwzb_bm): t = 0; { u32 b = B; for (int i = 0; i < 4; i++) { u32 c = load(b + i, 1); t |= c << 8 * i; if (!c) { i++; B = b + i; goto zb; } } B = b + 4; } zb: A = t; break;
        OP(smwzb_bm): { u32 b = B; for (int i = 0; i < 4; i++) { u32 c = A >> 8 * i & 0xFF; store(b + i, c, 1); if (!c) { B = b + i + 1; goto szb; } } B = b + 4; } szb: break;
        OP(ffzmism): { u32 a = B, b = C; t = 0; for (int i = 0; i < 4; i++) { u32 x = a >> 8 * i & 0xFF, y = b >> 8 * i & 0xFF; if (!x || x != y) { t = (u32)(i - 4); break; } } A = t; break; }

        OP(fmtsr): fs[o->r[1]] = A; break; OP(fmfsr): A = fs[o->r[1]]; break;
        OP(fmtdr): fs[o->r[1] * 2 + 1] = r[o->r[0] & ~1u]; fs[o->r[1] * 2] = r[o->r[0] | 1]; break;
        OP(fmfdr): r[o->r[0] & ~1u] = fs[o->r[1] * 2 + 1]; r[o->r[0] | 1] = fs[o->r[1] * 2]; break;
        OP(fcpysd): fs[o->r[0] * 2] = (fs[o->r[1] * 2] & 0x7FFFFFFF) | (fs[o->r[2] * 2] & 0x80000000); fs[o->r[0] * 2 + 1] = fs[o->r[1] * 2 + 1]; break;
        OP(fcpyss): fs[o->r[0]] = (fs[o->r[1]] & 0x7FFFFFFF) | (fs[o->r[2]] & 0x80000000); break;
        OP(flsi): fs[o->r[0]] = load(B + V, 4); break; OP(fssi): store(B + V, fs[o->r[0]], 4); break;
        OP(fls): fs[o->r[0]] = load(B + (C << V), 4); break; OP(fss): store(B + (C << V), fs[o->r[0]], 4); break;
        OP(fssi_bi): store(B, fs[o->r[0]], 4); B += V; break;
        OP(fldi): fs[o->r[0] * 2 + 1] = load(B + V, 4); fs[o->r[0] * 2] = load(B + V + 4, 4); break;
        OP(fsdi): store(B + V, fs[o->r[0] * 2 + 1], 4); store(B + V + 4, fs[o->r[0] * 2], 4); break;
        OP(fldi_bi): t = B; fs[o->r[0] * 2 + 1] = load(t, 4); fs[o->r[0] * 2] = load(t + 4, 4); B = t + V; break;
        OP(fsdi_bi): t = B; store(t, fs[o->r[0] * 2 + 1], 4); store(t + 4, fs[o->r[0] * 2], 4); B = t + V; break;
        OP(fsi2s): fs[o->r[0]] = bits((float)(s32)fs[o->r[1]]); break; OP(fui2s): fs[o->r[0]] = bits((float)fs[o->r[1]]); break;
        OP(fs2ui_z): fs[o->r[0]] = (u32)number(fs[o->r[1]]); break;
        OP(fdivs): fs[o->r[0]] = bits(number(fs[o->r[1]]) / number(fs[o->r[2]])); break;
        OP(fmuls): fs[o->r[0]] = bits(number(fs[o->r[1]]) * number(fs[o->r[2]])); break;
        OP(fcmplts): fs[o->r[0]] = number(fs[o->r[1]]) < number(fs[o->r[2]]); break;
        OP(fmfcsr): A = 0; break; OP(fmtcsr): break;

        OP(mfsr): A = V == SR_int_pend ? (u32)swi_pending << 16 : V == SR_int_pend2 ? irq_lines() : sr[V]; break;
        OP(mtsr): if (V == SR_int_pend) { if (A & 0x10000) swi_pending = 1; else swi_pending = 0; } else sr[V] = A; break;
        OP(mfusr): A = sr[V]; break; OP(mtusr): sr[V] = A; break;
        OP(setgie_d): sr[SR_psw] &= ~1u; break; OP(setgie_e): sr[SR_psw] |= 1; break;
        OP(iret): next = sr[SR_ipc]; sr[SR_psw] = sr[SR_ipsw]; break;
        OP(standby): if (!irq_lines()) { u64 left = systick() * 1000ull; ns += left; tick(); } break;
        default: die("falta a instrucao %s", names[o->op]);
        }
        if (sr[SR_hsp_ctl] & 1 && r[SP] != stack && r[SP] < sr[SR_sp_bound]) die("ESTOURO DE PILHA: sp %08x abaixo de %08x", r[SP], sr[SR_sp_bound]);
        pc = next;
    }
}

static struct { u32 at; char name[60]; } table[20000]; static int table_n;
static void symbols_load(const char *path)
{
    FILE *f = fopen(path, "r"); char kind; char name[300]; u32 at;
    if (!f) { perror(path); exit(2); }
    char line[400];
    while (fgets(line, sizeof line, f))
        if (sscanf(line, "%x %c %299s", &at, &kind, name) == 3 && strchr("tTwW", kind) && name[0] != '.') { table[table_n].at = at; snprintf(table[table_n++].name, 60, "%.59s", name); }
}
u32 symbol_at(const char *name)
{
    for (int i = 0; i < table_n; i++) if (!strcmp(table[i].name, name)) return table[i].at;
    fprintf(stderr, "simbolo %s nao existe\n", name); exit(2);
}
static const char *symbol(u32 at)
{
    static char text[4][100]; static int turn; int low = 0, high = table_n - 1;
    char *out = text[turn++ & 3];
    while (low < high) { int mid = (low + high + 1) / 2; if (table[mid].at <= at) low = mid; else high = mid - 1; }
    snprintf(out, 100, "%s+0x%x", table[low].name, at - table[low].at);
    return out;
}
