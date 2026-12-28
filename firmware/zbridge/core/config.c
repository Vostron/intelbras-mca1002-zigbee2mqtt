#include "zbridge.h"

#include <string.h>

#define MAGIC 0x4742525Au /* "ZRBG" */

_Static_assert(sizeof(struct zb_config) % 4 == 0, "a flash exige multiplos de 4 bytes");
_Static_assert(offsetof(struct zb_config, crc) == sizeof(struct zb_config) - 4, "crc tem de ser o ultimo campo");

static uint32_t crc32(const uint8_t *data, size_t len)
{
    uint32_t crc = 0xFFFFFFFFu;
    while (len--) {
        crc ^= *data++;
        for (int bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

void zb_config_defaults(struct zb_config *config)
{
    memset(config, 0, sizeof *config);
    config->magic = MAGIC;
    config->version = 1;
    config->size = sizeof *config;
    config->baud = 115200;
    config->port = 6638;
    config->metrics_port = 9638;
    config->uart = 2;
}

void zb_config_seal(struct zb_config *config)
{
    config->crc = crc32((const uint8_t *)config, offsetof(struct zb_config, crc));
}

bool zb_config_valid(const struct zb_config *config)
{
    return config->magic == MAGIC && config->version == 1 && config->size == sizeof *config &&
           config->crc == crc32((const uint8_t *)config, offsetof(struct zb_config, crc)) &&
           memchr(config->ssid, 0, sizeof config->ssid) && memchr(config->key, 0, sizeof config->key);
}

bool zb_config_ready(const struct zb_config *config)
{
    return config->ssid[0] && config->key[0];
}

bool zb_allowed(const uint32_t list[ZB_ALLOW_MAX], uint32_t ip)
{
    for (int i = 0; i < ZB_ALLOW_MAX; i++)
        if (list[i] && list[i] == ip)
            return true;
    return false;
}
