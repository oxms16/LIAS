#define _GNU_SOURCE
#include <sys/types.h>
#include <sys/wait.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
static long long mono_ns(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))exit(125);return (long long)t.tv_sec*1000000000LL+t.tv_nsec;}
int main(int argc,char **argv){
    if(argc<2)return 125;
    long long begin=mono_ns();pid_t child=fork();
    if(child<0)return 125;
    if(child==0){execv(argv[1],argv+1);perror("native FM exec");_exit(127);}
    int status;struct rusage usage;
    while(wait4(child,&status,0,&usage)<0){if(errno!=EINTR)return 125;}
    long long end=mono_ns();int code=WIFEXITED(status)?WEXITSTATUS(status):128+WTERMSIG(status);
    double user=usage.ru_utime.tv_sec+usage.ru_utime.tv_usec/1e6;
    double system=usage.ru_stime.tv_sec+usage.ru_stime.tv_usec/1e6;
    printf("LIAS_FM_METRICS {\"begin_monotonic_ns\":%lld,\"end_monotonic_ns\":%lld,\"wall_seconds\":%.9f,\"user_seconds\":%.6f,\"system_seconds\":%.6f,\"maxrss_kib\":%ld,\"exit_code\":%d}\n",begin,end,(end-begin)/1e9,user,system,usage.ru_maxrss,code);
    fflush(stdout);return code;
}
