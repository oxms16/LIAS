/* Record actual child CPU usage independently of perf and Python polling. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc,char **argv) {
    if(argc<4)return 2;
    pid_t pid=fork();if(pid<0)return 3;
    if(pid==0){execvp(argv[3],argv+3);_exit(127);}
    FILE *f=fopen(argv[1],"w");if(!f)return 4;
    fprintf(f,"%d\n",(int)pid);fclose(f);
    int status;struct rusage usage;if(wait4(pid,&status,0,&usage)<0)return 5;
    f=fopen(argv[2],"w");if(!f)return 6;
    double user=usage.ru_utime.tv_sec+usage.ru_utime.tv_usec/1e6;
    double sys=usage.ru_stime.tv_sec+usage.ru_stime.tv_usec/1e6;
    fprintf(f,"{\"user_seconds\":%.9f,\"system_seconds\":%.9f,\"cpu_seconds\":%.9f,\"exit_code\":%d}\n",user,sys,user+sys,WIFEXITED(status)?WEXITSTATUS(status):-1);
    fclose(f);return WIFEXITED(status)?WEXITSTATUS(status):7;
}
