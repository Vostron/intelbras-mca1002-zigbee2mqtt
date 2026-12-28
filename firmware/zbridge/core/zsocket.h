#ifndef ZSOCKET_H
#define ZSOCKET_H

#ifdef ZB_LWIP
#include "netstack_def.h"
#define zb_close(fd) lwip_close(fd)
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#define zb_close(fd) close(fd)
#endif

#endif
