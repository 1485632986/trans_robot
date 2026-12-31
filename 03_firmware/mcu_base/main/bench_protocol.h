#pragma once

#include "chassis_runtime.h"

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

// Default build is bench-disabled. Active chassis mode requires CONFIG_CHASSIS_ACTIVE_CONTROL=y.
enum { FRAME_LIMIT = 512, FRAME_US = 150000, HEARTBEAT_US = 500000, COMMAND_US = 300000 };

typedef struct {
    char line[FRAME_LIMIT];
    size_t used;
    bool discard;
    bool session;
    bool heartbeat;
    uint32_t last_seq;
    uint32_t tx_seq;
    uint32_t invalid;
    uint32_t oversize;
    uint32_t duplicates;
    uint32_t stale;
    uint32_t previews;
    uint32_t tx_dropped;
    int64_t heartbeat_at;
    int64_t command_at;
    int64_t frame_at;
    int64_t expired_after;
    int64_t timed_out_after;
    double left_target;
    double right_target;
    const char *state;
    const char *fault;
    chassis_runtime_t *runtime;
    int64_t last_runtime_us;
} bench_t;

void bench_init(bench_t *bench);
void bench_attach_runtime(bench_t *bench, chassis_runtime_t *runtime, int64_t now);
void bench_tick(bench_t *bench, int64_t now);
void bench_feed(bench_t *bench, uint8_t byte, int64_t now);
void bench_link_error(bench_t *bench);
void bench_status(bench_t *bench, int64_t now);
bool bench_send(const char *line, size_t len);
