/* Bounded native pressure generators; process placement is recorded by parent. */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return t.tv_sec+t.tv_nsec/1e9;
}
int main(int argc,char **argv) {
    if (argc != 2) return 2;
    int cpu=strcmp(argv[1],"cpu")==0, cache=strcmp(argv[1],"cache")==0;
    if (!cpu && !cache && strcmp(argv[1],"memory")) return 2;
    size_t bytes=cache ? 8ul*1024*1024 : 256ul*1024*1024;
    volatile uint32_t *array=NULL;
    uint32_t index=0, random=42;
    if (!cpu) {
        void *storage=NULL;
        if (posix_memalign(&storage,64,bytes)) return 3;
        array=storage;
        memset(storage,0,bytes);
        if (cache) {
            /* Random cache-line cycle, working set 8 MiB > per-core L2. */
            size_t lines=bytes/64;
            uint32_t *order=malloc(lines*sizeof(*order));
            if (!order) return 3;
            for (size_t i=0;i<lines;i++) order[i]=(uint32_t)i;
            for (size_t i=lines-1;i>0;i--) {
                random=random*1664525u+1013904223u;
                size_t j=random%(i+1); uint32_t v=order[i];order[i]=order[j];order[j]=v;
            }
            for (size_t i=0;i<lines;i++) array[order[i]*16]=order[(i+1)%lines]*16;
            index=order[0]*16;free(order);
        }
    }
    puts("READY");fflush(stdout);
    double end=now()+45;
    volatile uint64_t value=1;
    while (now()<end) {
        if (cpu) {
            for (int i=0;i<65536;i++) value=value*1664525u+1013904223u;
        } else if (cache) {
            for (int i=0;i<65536;i++) index=array[index];
        } else {
            for (size_t i=0;i<bytes/sizeof(*array);i+=16) array[i]++;
        }
    }
    free((void*)array);
    fprintf(stderr,"Bounded pressure deadline reached, value=%llu index=%u\n",
            (unsigned long long)value,index);
    return 0;
}
