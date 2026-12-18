/* Which audio hardware hangs off the P4 bench board. Exactly one is 1.
 * Both amy_p4.c (driver flow) and amy_i2s.c (which of amy's I2S paths
 * gets compiled) read this, so it must stay a header both include.
 *
 * TULIP_AMY_HW_PROTO — "AMY_PROTO": a bare PCM5101 I2S DAC + a MIDI
 *   shield on the UART pins. The P4 is I2S MASTER (the PCM510x
 *   self-clocks from BCLK; MCLK unused), audio out only, no I2C
 *   peripherals, no CV. Nothing is probeable, so AMY always starts.
 *
 * TULIP_AMY_HW_SHELL — the "AMYboard shell": a real AMYboard with its
 *   S3 held in reset, 11 wires. PCM9211 is I2S clock master (P4 is
 *   SLAVE on its external 512*fs SCK), shell I2C carries the codec +
 *   GP8413 CV DAC + ADS1015 CV ADC, and start() probes the PCM9211 so
 *   a shell-less bench declines cleanly. Ear-verified 2026-07-21
 *   (notes + MIDI IN); wiring notes in amy_p4.c's header.
 */
#pragma once

#include "board.h"

/* The Elecrow board IS the shell, on a PCB: PCM9211 clock master, the
 * CV chips and the codec on the one I2C bus. The EV boards are a bench
 * and say which rig is wired here. */
#if TULIP_BOARD_ELECROW_V1
#define TULIP_AMY_HW_PROTO 0
#define TULIP_AMY_HW_SHELL 1
#else
#define TULIP_AMY_HW_PROTO 1
#define TULIP_AMY_HW_SHELL 0
#endif

/* Is there anything to LISTEN to? Separate from the two above, because
 * it varies bench to bench with the same board: AMY_PROTO is a PCM5101
 * DAC that may or may not have a PCM1808 ADC beside it, and the shell
 * always has its codec.
 *
 * It was hardcoded on, and the two comments in this tree had already
 * drifted apart over it — this header said AMY_PROTO was "audio out
 * only, MCLK unused" while amy_p4.c's header described the 1808 and the
 * 256fs SCKI that feeds it. Only one of those could be true of the
 * code, and the code was configuring an input either way.
 *
 * With it 0, amy is told there is no input, DIN is not claimed, and
 * MCLK is not emitted — on AMY_PROTO the PCM5101 self-clocks from BCLK
 * and MCLK exists ONLY to drive the 1808's SCKI, so with no ADC there
 * is nothing for it to clock. Fewer pins driven into a bench that has
 * nothing on the other end. */
#if TULIP_AMY_HW_SHELL
#define TULIP_AMY_AUDIO_IN 1        /* the shell's codec is always there */
#elif TULIP_BOARD_TAB5
/* The Tab5 is AMY_PROTO's topology (P4 is master) with a codec that
 * NEEDS MCLK -- the ES8388 has no BCLK-derived clock -- and MCLK is only
 * emitted with an input configured. DIN is the ES7210's output. */
#define TULIP_AMY_AUDIO_IN 1
#else
#define TULIP_AMY_AUDIO_IN 0        /* PCM5101 out only; no 1808 wired */
#endif

#if TULIP_AMY_HW_PROTO + TULIP_AMY_HW_SHELL != 1
#error "pick exactly one AMY hardware setup in drivers/amy_hw.h"
#endif
