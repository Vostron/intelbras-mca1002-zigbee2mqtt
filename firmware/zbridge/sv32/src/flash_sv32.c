/* Arquivos e volta ao original no SV32WB06. Separado do hal_sv32.c porque os cabeçalhos do SDK para FOTA e Wi-Fi brigam. */
#include "zbridge.h"

#include <string.h>

#include <soc_types.h>
#include <osal.h>
#include <fsal/fsal.h>
#include <fota_fs.h>
#include <fota_md5.h>

/* O bootloader do fabricante regrava o programa a partir de OTA_FS_FW quando esta palavra vale 1. */
extern volatile uint32_t __ota_data;
extern const uint8_t __app_xip1[];
extern SSV_FS fs_handle;
extern struct ota_burn fs;
void revert_ota_flag(uint32_t value);

#define CONFIG_FILE "zbridge.cfg"
#define STATE_FILE "zbridge.state"
#define PREFS_FILE "zbridge.prefs"

static uint8_t block[1024];

static bool load_file(const char *path, void *data, uint32_t len)
{
    SSV_FILE file = fs_handle ? FS_open(fs_handle, path, SSV_O_RDONLY, 0) : NULL;
    bool done = file && FS_read(fs_handle, file, data, len) == (int32_t)len;
    if (file)
        FS_close(fs_handle, file);
    return done;
}

static bool save_file(const char *path, const void *data, uint32_t len)
{
    SSV_FILE file = fs_handle ? FS_open(fs_handle, path, SSV_O_RDWR | SSV_O_CREAT | SSV_O_TRUNC, 0) : NULL;
    bool done = file && FS_write(fs_handle, file, (void *)data, len) == (int32_t)len;
    if (file && FS_close(fs_handle, file) != 0)
        done = false;
    return done;
}

bool hal_original_stored(const struct zb_original *original)
{
    uint8_t md5[16];
    MD5_CTX context;
    uint32_t total = 0;
    int32_t count;
    SSV_FILE file;
    if (!load_file(OTA_FS_MD5, md5, sizeof md5) || memcmp(md5, original->md5, sizeof md5))
        return false;
    file = FS_open(fs_handle, OTA_FS_FW, SSV_O_RDONLY, 0);
    if (!file)
        return false;
    MD5_Init(&context);
    while ((count = FS_read(fs_handle, file, block, sizeof block)) > 0) {
        MD5_Update(&context, block, (unsigned long)count);
        total += (uint32_t)count;
        hal_watchdog_kick();
    }
    FS_close(fs_handle, file);
    MD5_Final(md5, &context);
    return count == 0 && total == original->total && !memcmp(md5, original->md5, sizeof md5);
}

bool hal_original_store(const struct zb_original *original)
{
    bool done;
    if (!fs_handle)
        return false;
    if (fs.init() != SUCCESS)
        return false;
    done = true;
    for (uint32_t at = 0; done && at < original->total; at += sizeof block) {
        uint32_t len = original->total - at < sizeof block ? original->total - at : sizeof block;
        uint32_t left = at < original->size ? original->size - at : 0;
        memset(block, (int)original->fill, sizeof block);
        memcpy(block, __app_xip1 + original->offset + at, left < len ? left : len);
        done = fs.owrite((char *)block, (int)len) == SUCCESS;
        hal_watchdog_kick();
        if (at % (256u << 10) == 0)
            zb_print("saving the original firmware: %u of %u KiB\r\n", (unsigned)(at >> 10), (unsigned)(original->total >> 10));
    }
    return fs.deinit() == SUCCESS && done;
}

bool hal_return_arm(bool on)
{
    if (on)
        ota_update_flag();
    else
        revert_ota_flag(0xFFFFFFFFu);
    return __ota_data == (on ? 1u : 0xFFFFFFFFu);
}

bool hal_state_load(struct zb_state *state)
{
    return load_file(STATE_FILE, state, sizeof *state);
}

bool hal_state_save(const struct zb_state *state)
{
    return save_file(STATE_FILE, state, sizeof *state);
}

bool hal_state_clear(void)
{
    struct zb_state state;
    if (fs_handle)
        FS_remove(fs_handle, STATE_FILE);
    return !hal_state_load(&state);
}

bool hal_config_load(void *data, size_t len)
{
    return load_file(CONFIG_FILE, data, len);
}

bool hal_config_save(const void *data, size_t len)
{
    return save_file(CONFIG_FILE, data, len);
}

bool hal_prefs_load(struct zb_prefs *prefs)
{
    return load_file(PREFS_FILE, prefs, sizeof *prefs);
}

bool hal_prefs_save(const struct zb_prefs *prefs)
{
    return save_file(PREFS_FILE, prefs, sizeof *prefs);
}
