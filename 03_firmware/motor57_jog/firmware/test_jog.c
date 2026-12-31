#include "main/jog.h"
#include <assert.h>
#include <stdio.h>
static void cycle(const char *cmd,int n,bool dir) {
    jog_t j={0};
    assert(arm(&j,cmd,0) && !j.pu && j.dr==dir);
    assert(!arm(&j,"b40",1));
    int edges=0;
    int64_t last=0;
    for (int t=1000;t<=6000000;t+=1000) {
        bool prev=j.pu;
        outcome_t status=tick(&j,t,t%40000==0,false);
        if (prev!=j.pu) {
            assert(t-last >= 5000 && t>=50000 && j.dr==dir);
            last=t;
            edges++;
        }
        if (status!=ACTIVE) {
            assert(status==COMPLETE && !j.pu && !j.dr && j.sent==n);
            assert(t-last>=50000 && edges==n*2);
            return;
        }
    }
    assert(0);
}
int main(void) {
    cycle("a40",40,false); cycle("b40",40,true);
    cycle("a400",400,false); cycle("b400",400,true);
    jog_t j={0};
    assert(!arm(&j,"a4000",0) && !arm(&j,"go",0));
    assert(arm(&j,"pu",0) && j.pu && !j.dr);
    assert(tick(&j,150000,true,false)==ABORTED && !j.pu);
    assert(arm(&j,"dr",0) && j.dr && !j.pu);
    for (int i=1;i<50;i++) assert(tick(&j,i*100000,true,false)==ACTIVE);
    assert(tick(&j,5000000,true,false)==COMPLETE && !j.dr);
    assert(arm(&j,"b400",0));
    assert(tick(&j,50000,false,false)==ACTIVE && j.pu);
    assert(tick(&j,51000,false,true)==ABORTED && !j.pu && !j.dr);
    assert(arm(&j,"b40",0) && tick(&j,54000,true,false)==ABORTED);
    assert(arm(&j,"a400",0));
    for (int t=1000;t<150000;t+=1000) assert(tick(&j,t,false,false)==ACTIVE);
    assert(tick(&j,150000,false,false)==ABORTED && !j.pu && !j.dr);
    assert(tick(&j,160000,true,false)==COMPLETE && !j.pu && !j.dr);
    puts("PASS: finite motion, direction timing, static probes, abort, late tick, heartbeat loss, no replay");
    return 0;
}
