CFLAGS += -std=c11 -D_GNU_SOURCE -O1 -g -Wall -Wextra -Wconversion -Werror -fsanitize=address,undefined -fno-sanitize-recover=all -I../core
CFLAGS += -DZB_ANNOUNCE_MS=300u -DZB_WIFI_RETRY_MS=1000u -DZB_LOST_REBOOT_MS=700u -DZB_OFFLINE_REBOOT_MS=3500u -DZB_STALL_MS=1500u -DZB_HTTP_TIMEOUT_MS=500u -DZB_STABLE_MS=1500u

zbridge: hal_linux.c $(wildcard ../core/*.c ../core/*.h)
	$(CC) $(CFLAGS) $(filter %.c,$^) -o $@

clean:
	rm -f zbridge

.PHONY: clean
