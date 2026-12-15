#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Diagnostic input only; this does not establish a real application's speedup. */
#if defined(__GNUC__) || defined(__clang__)
#define NOINLINE __attribute__((noinline))
#else
#define NOINLINE
#endif
#define HANDLER(N) \
static NOINLINE uint32_t op##N(uint32_t x) { \
    uint32_t y = x ^ (UINT32_C(2654435761) * ((N) + 1)); \
    if (y & 1) y = y * UINT32_C(1664525) + (N); \
    if (y & 8) y ^= y >> ((N) % 11 + 1); \
    if ((y & 255) < (N) * 7 + 1) y += UINT32_C(1013904223); \
    return y ^ (y >> 16); \
}
HANDLER(0) HANDLER(1) HANDLER(2) HANDLER(3)
HANDLER(4) HANDLER(5) HANDLER(6) HANDLER(7)
HANDLER(8) HANDLER(9) HANDLER(10) HANDLER(11)
HANDLER(12) HANDLER(13) HANDLER(14) HANDLER(15)
HANDLER(16) HANDLER(17) HANDLER(18) HANDLER(19)
HANDLER(20) HANDLER(21) HANDLER(22) HANDLER(23)
HANDLER(24) HANDLER(25) HANDLER(26) HANDLER(27)
HANDLER(28) HANDLER(29) HANDLER(30) HANDLER(31)

static uint32_t (*const ops[])(uint32_t) = {
    op0, op1, op2, op3, op4, op5, op6, op7,
    op8, op9, op10, op11, op12, op13, op14, op15,
    op16, op17, op18, op19, op20, op21, op22, op23,
    op24, op25, op26, op27, op28, op29, op30, op31
};

static int parse(const char *text, uint64_t maximum, uint64_t *value) {
    char *end;
    if (*text < '0' || *text > '9') return 0;
    errno = 0;
    *value = strtoull(text, &end, 10);
    return !errno && !*end && *value <= maximum;
}

int main(int argc, char **argv) {
    uint64_t iterations, seed;
    if (argc != 4 || !parse(argv[1], UINT64_C(10000000000), &iterations) ||
        !iterations || !parse(argv[2], UINT32_MAX, &seed) ||
        (strcmp(argv[3], "hot") && strcmp(argv[3], "uniform"))) {
        fprintf(stderr, "usage: dispatch ITERATIONS SEED hot|uniform\n");
        return 2;
    }
    uint32_t state = (uint32_t)seed, value = UINT32_C(123456789);
    int hot = !strcmp(argv[3], "hot");
    for (uint64_t i = 0; i < iterations; ++i) {
        state = state * UINT32_C(1664525) + UINT32_C(1013904223);
        unsigned index = state >> 27;
        if (hot && (state & 1023) < 960) index &= 3;
        value = ops[index](value + state);
    }
    printf("dispatch iterations=%" PRIu64 " seed=%" PRIu64 " mode=%s checksum=%" PRIu32 "\n",
           iterations, seed, argv[3], value);
    return 0;
}
