#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    long workload = 1000000;
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "--workload") == 0) {
            workload = atol(argv[i + 1]);
        }
    }
    volatile unsigned long long state = 0;
    for (long i = 0; i < workload; i++) {
        state = state * 6364136223846793005ULL + 1442695040888963407ULL;
    }
    printf("workload=%ld checksum=%llu\n", workload, state);
    return 0;
}
