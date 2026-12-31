#pragma once
#include <stdint.h>
#include <stdbool.h>
typedef enum { QUIET, SETUP, BURST, TEST_PU, TEST_DR, DRAIN } phase_t;
typedef struct {
    phase_t phase;
    int target, sent;
    int64_t start, next, beat;
    bool pu, dr;
} jog_t;
typedef enum { ACTIVE, COMPLETE, ABORTED } outcome_t;
bool arm(jog_t *j, const char *name, int64_t now);
outcome_t tick(jog_t *j, int64_t now, bool beat, bool stop);
