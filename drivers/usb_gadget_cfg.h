/* tinyusb's configuration for tulip2's USB GADGET -- the P4's High-Speed
 * OTG port as a DEVICE: a CDC serial terminal, a USB-MIDI interface and
 * a UAC2 sound card, each on or off at build time (`make esp32-p4x
 * USB=cdc,midi,audio`, tools/gen_usb.py -> build/gen/tulip_usb.h).
 *
 * WHY THIS IS INCLUDED FROM THE BOARD HEADER AND NOT FROM A tusb_config.h
 * OF OUR OWN. The tinyusb library is compiled by the MicroPython esp32
 * port against MicroPython's shared/tinyusb/tusb_config.h -- that
 * directory is first on the library's private include path, so a
 * tusb_config.h here would never be found by the one compile that
 * matters. MicroPython's file is empty for this build
 * (MICROPY_HW_ENABLE_USBDEV is 0: MicroPython's own device stack stays
 * out, see below) but it begins with `#include "py/mpconfig.h"`, and
 * that reaches mpconfigboard.h, which reaches here. So this is the one
 * place a CFG_TUD_* can be written such that tinyusb, drivers/usb_gadget.c
 * and every MicroPython source read the same value. The library's
 * include path gets drivers/ and build/gen added in micropython.cmake so
 * the two includes below resolve there too.
 *
 * WHY MICROPYTHON'S STACK STAYS OFF. It would give CDC for free, and it
 * is proven on this silicon -- but it runs tud_task() from the Python
 * scheduler, i.e. between bytecodes on the main task, and never during
 * the 16 ms surfer.tick() spends waiting for vsync. A bulk CDC survives
 * that; an isochronous audio endpoint that must be re-armed every
 * millisecond does not. And its configuration descriptor is built from
 * its own CDC+MSC table with no way to add interfaces from outside. So
 * tulip2 owns the device stack outright: its own descriptors, its own
 * FreeRTOS task, its own class callbacks. Nothing in micropython/ is
 * touched; MICROPY_HW_ENABLE_USBDEV (0) is what keeps its copies of the
 * tud_* callbacks out of the link.
 *
 * Every macro that is not tinyusb's begins TULIP_. */
#ifndef TULIP_USB_GADGET_CFG_H
#define TULIP_USB_GADGET_CFG_H

#if __has_include("tulip_usb.h")
#include "tulip_usb.h"          /* build/gen: the USB= choice */
#else
/* a build that never ran the generator (the port built by hand) gets
 * the Makefile's default, which is everything */
#define TULIP_USB_CDC   1
#define TULIP_USB_MIDI  1
#define TULIP_USB_AUDIO 1
#define TULIP_USB_MSC   1
#define TULIP_USB_UVC   1
#endif

#define TULIP_USB_GADGET (TULIP_USB_CDC || TULIP_USB_MIDI || TULIP_USB_AUDIO || TULIP_USB_MSC || TULIP_USB_UVC)

#if TULIP_USB_GADGET

/* ---- the port ---------------------------------------------------- */
/* tinyusb's rhport 1 is the P4's High-Speed controller (OTG 2.0, the
 * UTMI PHY, the "USB 2.0" Type-C on the EV board); rhport 0 is the
 * Full-Speed one on GPIO 26/27, which is the HOST port (usb_input.c).
 * Naming only RHPORT1 here is what makes tinyusb's TUD_OPT_RHPORT 1. */
#define CFG_TUSB_RHPORT1_MODE   (OPT_MODE_DEVICE | OPT_MODE_HIGH_SPEED)

/* A real RTOS: tud_task() then blocks on its event queue instead of
 * spinning, and the class drivers' endpoint claims take a mutex, which
 * is what lets tud_cdc_write() be called from the MicroPython task and
 * tud_midi_stream_write() from AMY's, while the stack runs on its own. */
#define CFG_TUSB_OS             OPT_OS_FREERTOS
#define CFG_TUSB_OS_INC_PATH    freertos/

#define CFG_TUD_ENDPOINT0_SIZE  64

/* THE STACK'S OWN LOG, INTO A RING PYTHON CAN READ (c_usb.log()). The
 * board's C printf never reaches the serial console in tulip mode, and
 * a host's UVC daemon logs nothing it will show you, so this is the
 * only window onto a control request the class driver refused.
 *
 * LEVEL 1, ERRORS ONLY, AND LEVEL 2 IS FOR A BENCH. At 2 the usbd core
 * formats about five lines for every packet, and a camera frame going
 * out is a packet every 125 us, on core 0, above AMY's render: sharing
 * the whole screen at 15 fps lost 16% of the audio blocks at half
 * render load (Elecrow, 2026-12-26: 629 of 750 a second), heard as
 * crackle. It shipped at 2 for as long as the camera has existed. Set
 * TULIP_USB_LOG to 2 to see the video driver's control requests by name. */
#ifndef TULIP_USB_LOG
#define TULIP_USB_LOG           1
#endif
#if TULIP_USB_UVC
#define CFG_TUSB_DEBUG          TULIP_USB_LOG
#define CFG_TUD_LOG_LEVEL       2
#define CFG_TUD_CDC_LOG_LEVEL   3
#define CFG_TUD_MIDI_LOG_LEVEL  3
#define CFG_TUD_AUDIO_LOG_LEVEL 3
#define CFG_TUD_MSC_LOG_LEVEL   3
#define CFG_TUD_VIDEO_LOG_LEVEL 2
#define CFG_TUSB_DEBUG_PRINTF   tulip_tusb_printf
#endif

/* ---- the classes ------------------------------------------------- */
#define CFG_TUD_CDC             TULIP_USB_CDC
#define CFG_TUD_MIDI            TULIP_USB_MIDI
#define CFG_TUD_AUDIO           TULIP_USB_AUDIO
#define CFG_TUD_MSC             TULIP_USB_MSC
#define CFG_TUD_VIDEO           TULIP_USB_UVC
#define CFG_TUD_VIDEO_STREAMING TULIP_USB_UVC
#define CFG_TUD_HID             0
#define CFG_TUD_VENDOR          0

/* CDC: the FIFOs behind tud_cdc_write/read. A traceback is a few KB and
 * the REPL's writes must never block, so TX is generous; RX only has to
 * hold what arrives between two pumps of the USB task. */
#define CFG_TUD_CDC_RX_BUFSIZE  1024
#define CFG_TUD_CDC_TX_BUFSIZE  2048

/* MSC: the transfer buffer is ONE FLASH SECTOR, so a write lands as a
 * single erase-and-program and a read is one esp_partition_read; the SD
 * card's 512-byte blocks come eight to a buffer. */
#define CFG_TUD_MSC_EP_BUFSIZE  4096

/* UVC: one ISOCHRONOUS packet per 125 us microframe, and this is the
 * packet -- a 12-byte payload header and the rest picture -- so it is
 * the endpoint's size (usb_gadget.c says why isochronous). */
#define CFG_TUD_VIDEO_STREAMING_EP_BUFSIZE 512

/* MIDI: 4-byte USB-MIDI event packets; 128 of them each way. */
#define CFG_TUD_MIDI_RX_BUFSIZE 512
#define CFG_TUD_MIDI_TX_BUFSIZE 512

/* ---- audio: one UAC2 function, 2ch 16-bit at AMY's rate --------- */
/* ONE MILLISECOND PACKETS ON A HIGH-SPEED PORT. Isochronous endpoints
 * on HS are normally serviced every 125 us microframe, which for 44.1k
 * stereo is 8000 tiny transfers a second per direction -- each an
 * interrupt, in slave mode. bInterval 4 (2^(4-1) = 8 microframes) asks
 * for one packet per frame instead, the same cadence a Full-Speed
 * device has, and tinyusb sizes its packets from the interval it reads
 * back off the descriptor (audiod_calc_tx_packet_sz), so nothing here
 * assumes which. 44 or 45 frames a packet, +1 of slack. */
#define TULIP_UAC_EP_INTERVAL   4
/* A LITERAL, not AMY_SAMPLE_RATE: this header is read by the tinyusb
 * library's compile, which has never heard of amy.h. usb_gadget.c
 * static-asserts the two agree. A board whose codec runs at another rate
 * has micropython.cmake hand TULIP_AUDIO_RATE to both compiles. */
#ifndef TULIP_AUDIO_RATE
#define TULIP_AUDIO_RATE        44100
#endif
#define TULIP_UAC_RATE          TULIP_AUDIO_RATE
#define TULIP_UAC_EP_SZ         ((TULIP_UAC_RATE / 1000 + 2) * 2 * 2)

/* The function descriptor, IAD included, as tinyusb wants it declared
 * up front. Assembled in usb_gadget.c from the same pieces in the same
 * order; a _Static_assert there keeps the two in step. Two terminal
 * chains (capture: mic -> FU -> USB; playback: USB -> FU -> speaker),
 * one clock, two AS interfaces each with an idle alt 0 and a streaming
 * alt 1, and a feedback endpoint on the playback side. */
#define TULIP_UAC_CS_AC_LEN (TUD_AUDIO_DESC_CLK_SRC_LEN \
    + 2 * (TUD_AUDIO_DESC_INPUT_TERM_LEN \
           + TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL_LEN \
           + TUD_AUDIO_DESC_OUTPUT_TERM_LEN))
#define TULIP_UAC_AS_LEN (2 * TUD_AUDIO_DESC_STD_AS_INT_LEN \
    + TUD_AUDIO_DESC_CS_AS_INT_LEN \
    + TUD_AUDIO_DESC_TYPE_I_FORMAT_LEN \
    + TUD_AUDIO_DESC_STD_AS_ISO_EP_LEN \
    + TUD_AUDIO_DESC_CS_AS_ISO_EP_LEN)
#define TULIP_UAC_DESC_LEN (TUD_AUDIO_DESC_IAD_LEN \
    + TUD_AUDIO_DESC_STD_AC_LEN \
    + TUD_AUDIO_DESC_CS_AC_LEN \
    + TULIP_UAC_CS_AC_LEN \
    + 2 * TULIP_UAC_AS_LEN \
    + TUD_AUDIO_DESC_STD_AS_ISO_FB_EP_LEN)

/* A RUNTIME VALUE, and legal because the driver only ever ASSIGNS it
 * (audio_device.c: `desc_length = CFG_TUD_AUDIO_FUNC_1_DESC_LEN`): the
 * function is a different length with one stream than with two, and
 * which streams exist is a preference read at boot. TULIP_UAC_DESC_LEN
 * above stays the ceiling the descriptor buffer is sized by. */
#include <stdint.h>
extern uint16_t tulip_uac_desc_len;
#define CFG_TUD_AUDIO_FUNC_1_DESC_LEN           (tulip_uac_desc_len)
#define CFG_TUD_AUDIO_FUNC_1_N_AS_INT           2
#define CFG_TUD_AUDIO_FUNC_1_CTRL_BUF_SZ        64
#define CFG_TUD_AUDIO_ENABLE_EP_IN              1   /* capture: Tulip -> host */
#define CFG_TUD_AUDIO_ENABLE_EP_OUT             1   /* playback: host -> Tulip */
#define CFG_TUD_AUDIO_ENABLE_FEEDBACK_EP        1
#define CFG_TUD_AUDIO_FUNC_1_EP_IN_SZ_MAX       TULIP_UAC_EP_SZ
#define CFG_TUD_AUDIO_FUNC_1_EP_OUT_SZ_MAX      TULIP_UAC_EP_SZ
/* The software FIFOs are also the CLOCK-SLIP buffers, and their depth
 * is a latency. Capture: tinyusb's flow control steers the level to
 * half by sending 44, 45 or 46 frames a packet (it needs at least 4
 * packets of room), so half the depth is what stands between AMY and
 * the wire. 4096 bytes is ~12 ms of it. The history of that number:
 * 2048 (~6 ms) was AUDIBLE (2026-09-15) -- tinyusb configures this FIFO
 * OVERWRITABLE, so a write that finds it full discards the oldest lap
 * and reports success, and the packet pump then sat BELOW amy's render
 * priority, so a USB task held off for a block's worth of render cost
 * the host a whole FIFO of audio with cap_dropped at 0. It went to 8192
 * (~23 ms) the same day; then the pump moved above the render (the
 * actual cause), the hook stopped writing what does not fit, and the
 * block halved to 64 samples, so a late block is a 1.45 ms hole rather
 * than 2.9. Measured against the analog jack on one clock
 * (BENCH.md 2026-09-22): at 8192 the capture trailed the analog out by
 * a steady 17 ms, and the hole a person hears in a piano key is that
 * FIFO. 4096 halves it; cap_over / cap_empty / cap_level_max /
 * cap_gap_max_us in c_usb.stats() are how close to either edge it sits.
 * Playback: the feedback value the host follows is computed from
 * this FIFO's level against half its depth (AUDIO_FEEDBACK_METHOD_FIFO_
 * COUNT), so the audio thread reads from it directly and half of 16384
 * bytes -- ~46 ms -- is the standing latency. It was 4096, ~12 ms, and
 * that was AUDIBLE AT BOOT (2026-09-16, Spotify crackly "when the tulip
 * started"): a render block late by more than the slack -- the
 * launcher's warm scan walking the drawer 1.5 s after boot is the
 * PSRAM traffic of 2026-08-12 -- leaves the host's next packet with
 * nowhere to go, and tinyusb drops it with no counter anywhere.
 * play_over in c_usb.stats() counts the reads that found the FIFO
 * within a packet of full, which is that drop's shadow. */
#define CFG_TUD_AUDIO_FUNC_1_EP_IN_SW_BUF_SZ    4096
#define CFG_TUD_AUDIO_FUNC_1_EP_OUT_SW_BUF_SZ   16384
#define CFG_TUD_AUDIO_EP_IN_FLOW_CONTROL        1

#endif /* TULIP_USB_GADGET */

#endif /* TULIP_USB_GADGET_CFG_H */
