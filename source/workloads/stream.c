#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int parse(const char *text, uint64_t maximum, uint64_t *value) {
    char *end;
    if (*text < '0' || *text > '9') return 0;
    errno = 0;
    *value = strtoull(text, &end, 10);
    return !errno && !*end && *value <= maximum;
}

int main(int argc, char **argv) {
    uint64_t elements, rounds, seed;
    if (argc != 4 || !parse(argv[1], UINT64_C(100000000), &elements) || !elements ||
        !parse(argv[2], 10000, &rounds) || !rounds ||
        !parse(argv[3], UINT32_MAX, &seed) || elements > SIZE_MAX / sizeof(uint32_t)) {
        fprintf(stderr, "usage: stream ELEMENTS ROUNDS SEED\n");
        return 2;
    }
    uint32_t *data = malloc((size_t)elements * sizeof(*data));
    if (!data) { fprintf(stderr, "allocation failed\n"); return 3; }
    uint32_t state = (uint32_t)seed;
    for (uint64_t i = 0; i < elements; ++i) {
        state = state * UINT32_C(1664525) + UINT32_C(1013904223);
        data[i] = state;
    }
    uint64_t checksum = 0;
    for (uint64_t round = 0; round < rounds; ++round)
        for (uint64_t i = 0; i < elements; ++i) {
            data[i] += (uint32_t)round + 1;
            checksum += data[i];
        }
    printf("stream elements=%" PRIu64 " rounds=%" PRIu64 " seed=%" PRIu64 " checksum=%" PRIu64 "\n",
           elements, rounds, seed, checksum);
    free(data);
    return 0;
}
