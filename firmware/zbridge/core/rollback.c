#include "zbridge.h"

#include <string.h>

/*
 * Volta ao firmware original.
 *
 * O pacote de instalação leva o firmware original do hub dentro do nosso, e ele fica guardado no sistema
 * de arquivos do chip. Enquanto o dono não digitar "keep", a volta fica armada: qualquer reinício (falta
 * de energia, travamento, 10 min sem rede) faz o bootloader do fabricante regravar o original. Depois do
 * "keep", só o comando "original" ou BAD_STARTS_MAX partidas seguidas sem chegar a 3 min armam a volta.
 * Guardar o original pede mais memória do que sobra com o Wi-Fi no ar: por isso é sempre feito na partida.
 *
 * Antes de a volta estar armada quem protege é a armadilha de travamento: se o firmware travar, o watchdog
 * reinicia o chip dentro do console do bootloader, e dali se regrava o original pela J1.
 */

#define BAD_STARTS_MAX 5
#define ASKED UINT32_MAX /* no lugar da contagem de partidas ruins: a volta foi pedida */
#ifndef ZB_STABLE_MS
#define ZB_STABLE_MS 180000u
#endif

/* O empacotador acha a marca no binário e preenche o resto. */
const volatile struct zb_original zb_original __attribute__((used)) = {.mark = "zbridge-original"};

static enum zb_mode mode;
static struct zb_state state;

static bool stored(void)
{
    struct zb_original original = zb_original;
    return hal_original_stored(&original) || (hal_original_store(&original) && hal_original_stored(&original));
}

/* Apaga o estado antes de armar: se a energia cair entre os dois, a próxima partida volta a ser de teste. */
static void give_back(void)
{
    if (stored() && hal_state_clear() && hal_return_arm(true)) {
        zb_print("going back to the original firmware, this takes about 2 minutes\r\n");
        hal_reboot();
    }
    zb_print("could not prepare the original firmware, staying\r\n");
}

static void choose_mode(void)
{
    if (!zb_original.size) {
        mode = ZB_NO_ORIGINAL;
        zb_print("this image carries no original firmware\r\n");
        return;
    }
    if (hal_state_load(&state) && state.magic == ZB_STATE_MAGIC) {
        mode = ZB_KEPT;
        if (state.starts >= BAD_STARTS_MAX) {
            if (state.starts != ASKED)
                zb_print("%u starts in a row failed\r\n", state.starts);
            give_back();
        }
        state.starts++;
        hal_state_save(&state);
        zb_print("kept: this firmware stays, type original to go back\r\n");
        return;
    }
    mode = stored() && hal_return_arm(true) ? ZB_TRIAL : ZB_UNPROTECTED;
    zb_print(mode == ZB_TRIAL ? "trial: any power cut brings the original firmware back. Type keep to stay\r\n"
                              : "WARNING: could not prepare the way back. Type bootloader to rewrite the flash\r\n");
}

void zb_rollback_start(void)
{
    zb_print("zbridge " ZB_VERSION " starting\r\n");
    choose_mode();
    hal_crash_trap(false);
}

void zb_rollback_poll(uint64_t uptime_ms)
{
    if (mode == ZB_KEPT && state.starts && uptime_ms > ZB_STABLE_MS) {
        state.starts = 0;
        hal_state_save(&state);
    }
}

enum zb_mode zb_rollback_mode(void)
{
    return mode;
}

/* Aprovado e com a contagem de partidas ruins zerada: reiniciar daqui não aproxima a volta ao original. */
bool zb_rollback_settled(void)
{
    return mode == ZB_KEPT && !state.starts;
}

/* Primeiro desarma, depois anota: se a energia cair no meio, a próxima partida arma de novo. */
void zb_rollback_keep(void)
{
    if (mode != ZB_TRIAL) {
        zb_print("nothing to keep\r\n");
        return;
    }
    state.magic = ZB_STATE_MAGIC;
    state.starts = 0;
    if (!hal_return_arm(false) || !hal_state_save(&state)) {
        zb_print("flash write failed, still in trial\r\n");
        return;
    }
    mode = ZB_KEPT;
    zb_print("kept. Type original to go back at any time\r\n");
}

void zb_rollback_original(void)
{
    if (mode == ZB_NO_ORIGINAL) {
        zb_print("this image carries no original firmware\r\n");
        return;
    }
    if (mode != ZB_KEPT) {
        give_back();
        return;
    }
    state.starts = ASKED;
    if (hal_state_save(&state))
        hal_reboot();
    zb_print("flash write failed, staying\r\n");
}

/* Reinício pedido pelo dono, com o teste em andamento: a próxima partida ainda é nossa e arma de novo. */
void zb_rollback_restart(void)
{
    if (mode == ZB_TRIAL)
        hal_return_arm(false);
    hal_reboot();
}
