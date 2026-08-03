/* nes_harness.c -- the NES core with no MicroPython and no window.
 *
 * Loads a .nes, runs N frames, and writes the last one as a PPM. It exists
 * because the emulator and the BINDING are different problems and mixing them
 * makes both harder to debug: a black window could be a dead 6502, a wrong
 * palette, a bad stride, or a sprite that was never added to the group. This
 * answers the first three on their own, in a build that takes a second.
 *
 *   cc -Idrivers/nofrendo/include -Idrivers tools/nes_harness.c \
 *      drivers/nes_host.c <the nofrendo sources> -o build/nes_harness
 *   build/nes_harness smb.nes 120 build/nes.ppm
 *
 * Built by `make nes-harness`.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "nes_host.h"

int main(int argc, char **argv)
{
    const char *rom_path = argc > 1 ? argv[1] : "smb.nes";
    int         frames   = argc > 2 ? atoi(argv[2]) : 120;
    const char *out_path = argc > 3 ? argv[3] : "build/nes.ppm";

    FILE *f = fopen(rom_path, "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", rom_path); return 1; }
    fseek(f, 0, SEEK_END);
    long len = ftell(f);
    fseek(f, 0, SEEK_SET);

    unsigned char *rom = malloc((size_t)len);
    if (!rom || fread(rom, 1, (size_t)len, f) != (size_t)len) {
        fprintf(stderr, "cannot read %s\n", rom_path); return 1;
    }
    fclose(f);
    printf("rom: %s, %ld bytes\n", rom_path, len);

    /* rate 0: no audio in the harness -- it has no synth and wants none.
     * The APU is still clocked, so emulation is identical. */
    const char *err = nes_host_start(rom, (size_t)len, 0);
    if (err) { fprintf(stderr, "nes_host_start: %s\n", err); return 1; }

    /* The image the app would own, at the size surfer would make it. */
    static uint16_t fb[NES_HOST_W * NES_HOST_H];

    for (int i = 0; i < frames; i++) {
        /* Press START on a couple of frames near the beginning: a title screen
         * is a fine picture but it is also what a CPU that never ran would
         * show, so the check that means something is the game having STARTED. */
        nes_host_pad((i > 40 && i < 50) ? NES_PAD_START : 0);

        if (!nes_host_frame(fb, NES_HOST_W * 2)) {
            fprintf(stderr, "cart powered off at frame %d\n", i);
            break;
        }
    }

    /* PPM so this needs no image library and `open` shows it. */
    FILE *o = fopen(out_path, "wb");
    if (!o) { fprintf(stderr, "cannot write %s\n", out_path); return 1; }
    fprintf(o, "P6\n%d %d\n255\n", NES_HOST_W, NES_HOST_H);
    for (int i = 0; i < NES_HOST_W * NES_HOST_H; i++) {
        uint16_t c = fb[i];
        unsigned char rgb[3] = {
            (unsigned char)(((c >> 11) & 0x1f) << 3),
            (unsigned char)(((c >>  5) & 0x3f) << 2),
            (unsigned char)(( c        & 0x1f) << 3),
        };
        fwrite(rgb, 1, 3, o);
    }
    fclose(o);

    /* A frame that is all one colour is the classic "it ran but drew nothing",
     * and it looks identical to success in a log. Say so here instead. */
    int distinct = 0;
    for (int i = 1; i < NES_HOST_W * NES_HOST_H; i++)
        if (fb[i] != fb[0]) { distinct = 1; break; }

    printf("wrote %s (%dx%d, %d frames)\n", out_path,
           NES_HOST_W, NES_HOST_H, frames);
    printf("picture: %s\n", distinct ? "has detail" : "SINGLE COLOUR -- suspect");

    nes_host_stop();
    free(rom);
    return distinct ? 0 : 2;
}
