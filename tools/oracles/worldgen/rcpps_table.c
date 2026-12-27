#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <xmmintrin.h>
// Writes the rcpps table that mth_stub_rcp.blood keeps: one line "MANTISSA RESULT_BITS" for each mantissa
// of the floats in [1,2) where the rcpps result changes (to the file in argv[1]). Also prints the number
// of steps and rcpps of zero, denormal and other special inputs. Run it on the CPU that you measure:
// gcc -O1 -o rcpps_table rcpps_table.c && ./rcpps_table steps.txt
int main(int argc, char **argv) {
    uint32_t prev = 0xffffffffu; long changes = 0;
    FILE *out = argc > 1 ? fopen(argv[1], "w") : 0;
    for (uint32_t m = 0; m < (1u << 23); m++) {
        uint32_t bits = 0x3f800000u | m; float f; memcpy(&f, &bits, 4);
        float r = _mm_cvtss_f32(_mm_rcp_ss(_mm_set_ss(f)));
        uint32_t rb; memcpy(&rb, &r, 4);
        if (rb != prev) { changes++; prev = rb; if (out) fprintf(out, "%u %u\n", m, rb); }
    }
    printf("changes %ld\n", changes);
    uint32_t specials[] = {0, 1, 2, 7, 0x80000001u, 0x007fffffu, 0x00800000u};
    for (int i = 0; i < 7; i++) { float f; memcpy(&f, &specials[i], 4); float r = _mm_cvtss_f32(_mm_rcp_ss(_mm_set_ss(f))); uint32_t rb; memcpy(&rb, &r, 4); printf("rcp(%08x) = %08x\n", specials[i], rb); }
    return 0;
}