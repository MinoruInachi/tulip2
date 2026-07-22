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

#define TULIP_AMY_HW_PROTO 1
#define TULIP_AMY_HW_SHELL 0

#if TULIP_AMY_HW_PROTO + TULIP_AMY_HW_SHELL != 1
#error "pick exactly one AMY hardware setup in drivers/amy_hw.h"
#endif
