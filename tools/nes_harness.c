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

#include <nes.h>
#include <nes6502.h>

#include "nes_host.h"

/* --- SMB clock instrumentation ("--smb-timing" after the three args) -----
 *
 * The question "is the console running at the right SPEED" is a question
 * about FRAMES, and the game keeps the counter that answers it in RAM the
 * harness can simply read: $07F8-$07FA is the on-screen TIME, and counting
 * emulated frames between its decrements measures the game clock with no
 * wall time anywhere.
 *
 * What the number MEANS is region-dependent, and this is where a whole
 * false theory once lived (a "frame rule", 21 frames, "0.4 s per tick is
 * wrong") -- so, from the disassembly (SMBDIS.ASM, RunGameTimer) and the
 * ROMs themselves:
 *
 *   NTSC SMB   ResGTCtrl does lda #$18 -- 24 frames a tick, 0.399 s at
 *              60.0988 Hz
 *   PAL SMB    the same instruction is lda #$14 -- 20 frames a tick,
 *              0.400 s at 50.007 Hz
 *
 * Both carts tick at 0.4 s ON THEIR OWN CONSOLE; Nintendo retuned the
 * constant per region. A stopwatch on real hardware says 0.4 s and is
 * right. So: 24 or 20 frames a tick here, depending on which SMB this is,
 * and anything else is a core bug. (GameTimerCtrlTimer is a FRAME timer,
 * decremented once per NMI -- the interval-timer mechanism next to it in
 * the NMI has nothing to do with the game clock.)
 *
 * The harness cannot see PACING -- it runs frames as fast as they compute
 * -- so a PAL cart shows the same 20 frames a tick whatever the app would
 * do with the wall clock. Frames-per-tick proves the core; frames-per-
 * second on a real host is `make test-nes`'s half. */
static uint8_t smb_peek(uint16_t addr)
{
    return nes_getcontextptr()->cpu->mem_page[0][addr & 0x7ff];
}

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
    const char *err = nes_host_start(rom, (size_t)len, 0, NES_TV_AUTO);
    if (err) { fprintf(stderr, "nes_host_start: %s\n", err); return 1; }
    printf("tv: %s (auto-detected; the app can override)\n",
           nes_host_is_pal() ? "PAL 50.007 Hz" : "NTSC 60.0988 Hz");

    /* The image the app would own, at the size surfer would make it. */
    static uint16_t fb[NES_HOST_W * NES_HOST_H];

    int timing = argc > 4 && 0 == strcmp(argv[4], "--smb-timing");

    /* TIME display watched for decrements; -1 means "not seen yet".
     * Only a decrement BY ONE is a clock tick -- the jump to 400 as a level
     * loads is not, and neither is the wrap of a death reset. */
    int  last_time = -1, last_tick_frame = -1;
    long tick_frames_sum = 0, ticks = 0;

    for (int i = 0; i < frames; i++) {
        /* Press START on a couple of frames near the beginning: a title screen
         * is a fine picture but it is also what a CPU that never ran would
         * show, so the check that means something is the game having STARTED. */
        nes_host_pad((i > 40 && i < 50) ? NES_PAD_START : 0);

        if (!nes_host_frame(fb, NES_HOST_W * 2)) {
            fprintf(stderr, "cart powered off at frame %d\n", i);
            break;
        }

        if (timing && i % 300 == 299) {
            nes_apu_view v;
            nes_host_apu_view(&v);
            printf("apu@%d: p0 %.0fHz v%d d%d | p1 %.0fHz v%d d%d | "
                   "tri %.0fHz v%d | n %.0fHz v%d s%d\n",
                   i, v.pulse_hz[0], v.pulse_vol[0], v.pulse_duty16[0],
                   v.pulse_hz[1], v.pulse_vol[1], v.pulse_duty16[1],
                   v.tri_hz, v.tri_vol, v.noise_hz, v.noise_vol,
                   v.noise_short);
        }
        if (timing) {
            int t = smb_peek(0x7f8) * 100 + smb_peek(0x7f9) * 10
                  + smb_peek(0x7fa);
            if (t != last_time) {
                if (last_time == t + 1 && last_tick_frame >= 0) {
                    printf("tick: TIME %3d at frame %5d  (+%d frames)\n",
                           t, i, i - last_tick_frame);
                    tick_frames_sum += i - last_tick_frame;
                    ticks++;
                }
                last_time = t;
                last_tick_frame = i;
            }
        }
    }

    if (timing && ticks > 0)
        printf("SMB clock: %ld ticks, mean %.2f frames/tick "
               "(NTSC cart: 24, PAL cart: 20)\n",
               ticks, (double)tick_frames_sum / ticks);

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
