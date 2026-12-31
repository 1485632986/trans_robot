#include "jog.h"
#include <string.h>

// All times in microseconds. Limit every command even with a healthy host.
// No EN pin: loss of pulses is NOT removal of torque.
bool arm(jog_t *j, const char *name, int64_t now) {
    if (j->phase != QUIET) return false;
    jog_t x = {.phase=SETUP, .start=now, .next=now+50000, .beat=now};
    if (!strcmp(name,"pu")) x.phase=TEST_PU;
    else if (!strcmp(name,"dr")) x.phase=TEST_DR;
    else if (!strcmp(name,"a40") || !strcmp(name,"b40")) x.target=40;
    else if (!strcmp(name,"a400") || !strcmp(name,"b400")) x.target=400;
    else return false;
    x.dr = x.phase==TEST_DR || name[0]=='b';
    x.pu = x.phase==TEST_PU;
    *j=x;
    return true;
}
static outcome_t finish(jog_t *j, outcome_t result) {
    j->phase=QUIET;
    j->pu=false;
    j->dr=false;
    return result;
}
outcome_t tick(jog_t *j, int64_t now, bool beat, bool stop) {
    if (j->phase==QUIET) return COMPLETE;
    if (stop || now<j->beat || now-j->beat>=150000 || now-j->start>=6000000)
        return finish(j, ABORTED);
    if (beat) j->beat=now;
    if (j->phase==TEST_PU || j->phase==TEST_DR)
        return now-j->start>=5000000 ? finish(j,COMPLETE) : ACTIVE;
    if (now<j->next) return ACTIVE;
    if (j->phase==DRAIN) return finish(j,COMPLETE);
    // Never replay missing edges in a loop. Abort if the schedule slips.
    if (now-j->next>3000) return finish(j,ABORTED);
    j->phase=BURST;
    j->pu=!j->pu;
    j->next+=5000;  // nominal 100 Hz
    if (!j->pu && ++j->sent==j->target) {
        j->phase=DRAIN;
        j->next=now+50000;  // preserve direction after the last pulse
    }
    return ACTIVE;
}
