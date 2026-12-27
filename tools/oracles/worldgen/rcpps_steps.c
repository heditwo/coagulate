#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <xmmintrin.h>
// Prints the mantissas of floats in [1,2) where the rounded 8-bit rcpps index changes.
int main(void) {
    int prev = -1;
    long changes = 0;
    int monotone = 1;
    for (uint32_t m = 0; m < (1u << 23); m++) {
        uint32_t bits = 0x3f800000u | m;
        float f; memcpy(&f, &bits, 4);
        __m128 v = _mm_set_ss(f);
        __m128 r = _mm_rcp_ss(v);
        float rf = _mm_cvtss_f32(r);
        uint32_t rb; memcpy(&rb, &rf, 4);
        int idx = (int)(((rb + 0x8000u) >> 16) & 0xffu);
        if (idx != prev) {
            if (prev != -1 && idx > prev) monotone = 0;
            printf("%u %d\n", m, idx);
            prev = idx;
            changes++;
        }
    }
    fprintf(stderr, "changes %ld monotone %d\n", changes, monotone);
    return 0;
}