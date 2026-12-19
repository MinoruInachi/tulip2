/* The USB GADGET: Tulip 2 as a DEVICE on the P4's High-Speed OTG port --
 * a serial terminal, a MIDI interface and a sound card, on one cable,
 * each on or off at build time (`make esp32-p4x USB=cdc,midi,audio`;
 * tools/gen_usb.py). The Full-Speed port stays the HOST (usb_input.c):
 * the two controllers have separate PHYs and separate interrupts, and
 * IDF's usb_phy keeps a context per PHY, so a keyboard on one and a
 * laptop on the other is the design and not a coincidence.
 *
 * tinyusb, from the espressif__tinyusb component the MicroPython port
 * already builds -- configured in usb_gadget_cfg.h (which says why that
 * file is where it is), and driven from HERE rather than from
 * MicroPython's own device stack, which stays off (same file).
 *
 * WHAT EACH CLASS IS WIRED TO, and every wire is something the machine
 * already had:
 *
 *   CDC    RX bytes go into MicroPython's stdin ring, the way the
 *          USB-Serial-JTAG driver's do, so `sys.stdin` -- and with it
 *          tulip.py's _Stdin pump -- sees them with no code of its own,
 *          and ^C is the VM interrupt exactly as on the other port.
 *          TX is a stream object registered with os.dupterm() at boot
 *          (c_usb.cdc()), so everything MicroPython prints reaches the
 *          port too -- the console's serial mirror and the raw REPL a
 *          double-^C bails to. The port is the USB-Serial-JTAG terminal
 *          again, on the other connector.
 *   MIDI   IN: each USB-MIDI packet is a WHOLE message (the CIN says how
 *          long), handed to amy_event_midi_message_received() -- AMY
 *          plays it, and the input hook fills midi_q for python/midi.py
 *          -- rather than to amy's byte parser, whose running-status
 *          state is one global the UART task is already using. OUT:
 *          AMY's amy_external_midi_output_hook, chained, so a
 *          midi.send() or a MIDI oscillator goes up the cable as well
 *          as out the DIN jack.
 *   MSC    ONE LUN, the SD card, and a HANDOVER: a host and the Tulip
 *          both writing one FAT corrupts it, so the card reports "no
 *          medium" until Python has released its own mount
 *          (usbdisk.share()), and the host EJECTING it is a latch
 *          Python reads to mount it back. The card is brought up here
 *          with the sdmmc driver, since the object MicroPython's
 *          machine.SDCard holds cannot be reached from another task.
 *          The flash drawer is NOT offered: it is LittleFS, which
 *          survives a crash mid-write and which no computer mounts.
 *   UVC    AN EXPERIMENT: the screen as a CAMERA. Each frame is the
 *          compose buffer (port_p4's tulip_p4_fb) put through the P4's
 *          hardware JPEG encoder and sent as MJPEG over a bulk endpoint;
 *          the next one is encoded when the driver says the last has
 *          gone, so the rate is whatever encode plus the wire allow.
 *          Read from the USB task while surfer may be composing into
 *          it, so a frame can tear; that is the experiment's price.
 *   AUDIO  CAPTURE: the block-done hook copies amy_out_block -- the mix
 *          on its way to the DAC -- into tinyusb's IN FIFO; its flow
 *          control sends 44, 45 or 46 frames a packet to hold the FIFO
 *          at half, which is how a host clock and the I2S clock drift
 *          without a resampler. PLAYBACK: the bus post-process hook
 *          reads the OUT FIFO and ADDS it to bus 0 before the buses are
 *          mixed, so host audio arrives at the machine's master volume
 *          with no app in the way; the feedback endpoint tells the host
 *          how fast to send from that same FIFO's level. Both hooks run
 *          on AMY's thread and do arithmetic and a copy, nothing else --
 *          midi_q.h's bargain.
 *
 * ONE TASK, ON THE MICROPYTHON CORE, above the MicroPython task and the
 * USB host pump and below AMY. The class callbacks (descriptor requests,
 * a MIDI packet, CDC bytes, an audio interface opening) run on it; the
 * audio DATA never does -- it moves on AMY's thread through FIFOs that
 * are single-producer/single-consumer by construction.
 */
#include "usb_gadget_cfg.h"
#include "usb_gadget.h"
#include "board.h"                       /* BOARD_SD_WIDTH */
#include "usb_input.h"                   /* the HOST port's device registry, for c_usb.host() */

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"
#include "py/stream.h"
#include "py/ringbuf.h"
#include "py/mperrno.h"
#include "py/mphal.h"                    /* stdin_ringbuf, mp_hal_wake_main_task */
#include "shared/runtime/interrupt_char.h"

#if TULIP_USB_GADGET

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"      /* xTaskCreatePinnedToCore */
#include "esp_log.h"
#include "esp_task.h"                    /* ESP_TASK_PRIO_MAX */
#include "esp_mac.h"
#include "esp_private/usb_phy.h"
#include "tusb.h"
#include "device/usbd_pvt.h"            /* usbd_edpt_busy/release: the CDC TX watchdog */
#include "amy.h"
#if TULIP_USB_MSC
#include "driver/gpio.h"
#include "driver/sdmmc_host.h"
#include "sdmmc_cmd.h"
#endif
#if TULIP_USB_UVC
#include "esp_timer.h"
#include "driver/jpeg_encode.h"
#include "esp_heap_caps.h"
#endif

#include "lazy_mem.h"

#define TAG "tulip_usbd"
#define UVC_QUALITY_DEFAULT 75

#ifdef CFG_TUSB_DEBUG_PRINTF
/* tinyusb's log, kept in a ring for c_usb.log() -- see usb_gadget_cfg.h.
 * Written from whichever task the stack logged on, read from the
 * MicroPython task, so a spinlock around the few bytes. */
#include <stdarg.h>
#include <stdio.h>
#include "freertos/portmacro.h"
#define TLOG_N 16384
static char *tlog;            /* PSRAM, from usb_gadget_init (lazy_mem.h) */
static volatile uint32_t tlog_w;
static portMUX_TYPE tlog_mux = portMUX_INITIALIZER_UNLOCKED;

int tulip_tusb_printf(const char *fmt, ...)
{
    char line[160];
    if (tlog == NULL)
        return 0;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    if (n <= 0)
        return 0;
    if (n > (int)sizeof line - 1)
        n = sizeof line - 1;
    /* the core's per-transfer lines would evict everything else within
     * a second of CDC echo; what this ring is for is the class drivers'
     * control traffic, which is what is left */
    if (!strncmp(line, "  Queue EP", 10) || !strncmp(line, "USBD Xfer", 9)
        || !strncmp(line, "on EP", 5) || !strncmp(line, "  0000:", 7)
        || !strncmp(line, "  CDC", 5) || !strncmp(line, "CDC control", 11)
        || !strncmp(line, "  MSC", 5) || !strncmp(line, "  AUDIO", 7)
        || !strncmp(line, "  MIDI", 6) || !strncmp(line, "  VIDEO xfer", 12))
        return n;
    portENTER_CRITICAL(&tlog_mux);
    for (int i = 0; i < n; i++)
        tlog[(tlog_w + i) % TLOG_N] = line[i];
    tlog_w += (uint32_t)n;
    portEXIT_CRITICAL(&tlog_mux);
    return n;
}
#endif

/* ------------------------------------------------------------------ */
/* who we are on the bus                                              */

#define USBD_VID 0x303A     /* Espressif's, the way MicroPython's boards use it */
#define USBD_PID 0x4300    /* patched per start(): build_desc() */

enum { STR_LANG, STR_MANUF, STR_PRODUCT, STR_SERIAL, STR_CDC, STR_MIDI,
       STR_AUDIO, STR_MSC, STR_UVC, STR_COUNT };

/* WHAT THE DESCRIPTOR OFFERS IS A PREFERENCE, READ AT START. The build
 * (USB=) is the ceiling -- a class compiled out cannot be turned on --
 * and within it settings' Devices tab says which of the serial port,
 * MIDI, the two audio directions and the camera a computer gets to
 * see. The descriptor is assembled from that at c_usb.start(), and a
 * later start() re-enumerates the port with the new set. The disk is
 * always offered where it is compiled: it costs nothing until shared.
 *
 * Interface numbers therefore live in variables, filled as the
 * descriptor is built (-1 = not offered): CDC first so the serial
 * port is the first thing a host lists, then MIDI (an AudioControl +
 * a MIDIStreaming), the sound card (AudioControl + one or two
 * AudioStreaming), the disk, the camera (VideoControl + Streaming). */
typedef struct {
    bool cdc, midi, audio_out, audio_in, msc, uvc;   /* audio_out: Tulip -> computer */
} gadget_cfg_t;

static gadget_cfg_t G;
static int itf_cdc = -1, itf_midi = -1, itf_audio_ac = -1, itf_audio_in = -1,
           itf_audio_out = -1, itf_msc = -1, itf_uvc_vc = -1, itf_uvc_vs = -1;
uint16_t tulip_uac_desc_len;          /* the audio driver reads this: cfg header */

/* Endpoint addresses are fixed whichever classes are present: the HS
 * controller has 16 endpoints, 8 of them IN, and this uses all seven
 * that EP0 leaves. */
#define EP_CDC_NOTIF  0x81
#define EP_CDC_OUT    0x02
#define EP_CDC_IN     0x82
#define EP_MIDI_OUT   0x03
#define EP_MIDI_IN    0x83
#define EP_AUDIO_IN   0x84
#define EP_AUDIO_OUT  0x05
#define EP_AUDIO_FB   0x85
#define EP_MSC_OUT    0x06
#define EP_MSC_IN     0x86
#define EP_UVC_IN     0x87

#define HS_BULK_SZ    512

/* UAC2 entity ids: two chains and one clock. */
#define UAC_CLK      0x04
#define UAC_CAP_IT   0x01   /* "microphone": the mix leaving AMY */
#define UAC_CAP_FU   0x02
#define UAC_CAP_OT   0x03   /* -> USB streaming */
#define UAC_PLAY_IT  0x11   /* USB streaming -> */
#define UAC_PLAY_FU  0x12
#define UAC_PLAY_OT  0x13   /* "speaker": into bus 0 */

#define UAC_STEREO   (AUDIO_CHANNEL_CONFIG_FRONT_LEFT | AUDIO_CHANNEL_CONFIG_FRONT_RIGHT)
#define UAC_FU_MASTER ((AUDIO_CTRL_RW << AUDIO_FEATURE_UNIT_CTRL_MUTE_POS) \
                       | (AUDIO_CTRL_RW << AUDIO_FEATURE_UNIT_CTRL_VOLUME_POS))
#define UAC_ISO_ASYNC ((uint8_t)((uint8_t)TUSB_XFER_ISOCHRONOUS \
                       | (uint8_t)TUSB_ISO_EP_ATT_ASYNCHRONOUS \
                       | (uint8_t)TUSB_ISO_EP_ATT_DATA))

#if TULIP_USB_UVC
/* The camera's frame is the screen, and the descriptor wants the size
 * at compile time: the same PANEL= header port_p4.c switches on, with
 * its two tokens spelled here too (port_p4 keeps them private). */
#define TULIP_NORMAL 0
#define TULIP_WIDE   1
#if __has_include("tulip_panel.h")
#include "tulip_panel.h"
#else
#define TULIP_PANEL TULIP_WIDE
#endif
/* THE CAMERA IS A WINDOW, NOT THE SCREEN. What goes out is a rectangle
 * of the framebuffer -- position, size, quality and rate all chosen by
 * the app that asked for it (tulip.usb_display) and carried into the
 * descriptor at start(); the whole panel is the degenerate case and not
 * a useful one, since a computer can run Tulip itself. Small is the
 * point: the encoder's time and the wire's bytes both scale with
 * pixels, so a 320x240 window costs an eighth of a 1024x600 frame and
 * runs at the panel's full rate for ~10% of a frame. */
static int uvc_w = 320, uvc_h = 240;      /* the frame the host is told about */
static volatile int uvc_x, uvc_y;         /* where on the screen it is cut from */
#define UVC_FPS         30              /* the default; start(fps=) sets it */
#define UVC_FPS_MIN     5               /* the slowest interval offered */
/* THE INTERVAL RANGE IN THE DESCRIPTOR IS WHAT THE HOST MAY ASK FOR,
 * and it used to be fixed at 30 fps: a host can pick from 15 to 30 and
 * nothing faster, whatever usb_display(fps=60) said, so a 320x240
 * window that costs 2 ms to encode ran at a third of the panel's
 * rate. The fastest interval offered is the requested fps (and the
 * default, since macOS asks for the default), the slowest UVC_FPS_MIN,
 * the step one requested-interval so the range divides exactly. */
static uint32_t uvc_fps_adv = UVC_FPS;    /* frames per second, 1..60 */
#define UVC_INTERVAL    (10000000 / uvc_fps_adv)  /* 100 ns units */
#define UVC_MAX_FRAME   (512 * 1024)              /* MJPEG ceiling, bytes */
#define UVC_QUALITY     75              /* the default; c_usb.video_quality() */

/* IAD + VC(header naming the one VS) + camera terminal + output
 * terminal, then VS alt 0 (no endpoint) + input header (one format) +
 * MJPEG format + one frame + colour matching, then VS alt 1 with the
 * ISOCHRONOUS endpoint. Isochronous rather than bulk, and not for
 * bandwidth: this DWC2 port allocates an endpoint's FIFO and one of its
 * eight IN slots on every usbd_edpt_open and never frees them, and
 * macOS answers enumeration with a SET_INTERFACE(alt 0) on the
 * streaming interface, which makes tinyusb's video driver open a bulk
 * endpoint a second time -- the ninth IN slot, refused, and the host
 * never asks again. An ISO endpoint is allocated once at
 * configuration (dcd_edpt_iso_alloc) and only ACTIVATED on the alt
 * switch, which is how the audio class survives its own re-opens. */
#define TULIP_UVC_VC_LEN (TUD_VIDEO_DESC_CAMERA_TERM_LEN + TUD_VIDEO_DESC_OUTPUT_TERM_LEN)
/* The CONTINUOUS frame descriptor with min == max, not the discrete one:
 * tinyusb's DISC macro sizes itself as four bytes per interval argument
 * and then emits the arguments as given, so a caller has to choose
 * between a wrong length and a wrong count. CONT has no varargs. */
#define TULIP_UVC_VS_LEN (TUD_VIDEO_DESC_CS_VS_FMT_MJPEG_LEN \
    + TUD_VIDEO_DESC_CS_VS_FRM_MJPEG_CONT_LEN \
    + TUD_VIDEO_DESC_CS_VS_COLOR_MATCHING_LEN)
#define TULIP_UVC_DESC_LEN (TUD_VIDEO_DESC_IAD_LEN + TUD_VIDEO_DESC_STD_VC_LEN \
    + TUD_VIDEO_DESC_CS_VC_LEN + 1 + TULIP_UVC_VC_LEN \
    + TUD_VIDEO_DESC_STD_VS_LEN + TUD_VIDEO_DESC_CS_VS_IN_LEN + 1 + TULIP_UVC_VS_LEN \
    + TUD_VIDEO_DESC_STD_VS_LEN + 7)
/* 512 bytes per 125 us microframe: 4 MB/s, a 150 KB frame in ~37 ms.
 * 1024 would double it and does not fit the FIFO beside the rest. */
#define UVC_EP_SZ 512
#endif

#if TULIP_USB_AUDIO
_Static_assert(TULIP_UAC_RATE == AMY_SAMPLE_RATE,
               "usb_gadget_cfg.h's rate literal must be AMY's sample rate");
_Static_assert(AMY_NCHANS == 2, "the sound card is stereo");
#endif

/* ------------------------------------------------------------------ */
/* descriptors                                                        */

static tusb_desc_device_t desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = 0x0200,
    /* the IAD triple: a composite whose functions each span several
     * interfaces (CDC, and the audio function) needs it */
    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor           = USBD_VID,
    .idProduct          = USBD_PID,
    .bcdDevice          = 0x0100,
    .iManufacturer      = STR_MANUF,
    .iProduct           = STR_PRODUCT,
    .iSerialNumber      = STR_SERIAL,
    .bNumConfigurations = 1,
};

/* The buffer is sized for everything the build can offer at once; what
 * is in it is decided per start(). Every piece is emitted with the same
 * tinyusb macros a static table would use, into an automatic array (C
 * allows a non-constant initializer there), so an interface number can
 * be a variable. */
#define DESC_MAX (TUD_CONFIG_DESC_LEN \
    + (TULIP_USB_CDC ? TUD_CDC_DESC_LEN : 0) \
    + (TULIP_USB_MIDI ? TUD_MIDI_DESC_LEN : 0) \
    + (TULIP_USB_AUDIO ? TULIP_UAC_DESC_LEN : 0) \
    + (TULIP_USB_MSC ? TUD_MSC_DESC_LEN : 0) \
    + (TULIP_USB_UVC ? TULIP_UVC_DESC_LEN : 0))
static uint8_t desc_config[DESC_MAX];
static uint16_t desc_config_len;

#define PUT(...) do { \
        const uint8_t t_[] = { __VA_ARGS__ }; \
        memcpy(p, t_, sizeof t_); \
        p += sizeof t_; \
    } while (0)

#if TULIP_USB_AUDIO
#define UAC_CHAIN_LEN (TUD_AUDIO_DESC_INPUT_TERM_LEN \
    + TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL_LEN + TUD_AUDIO_DESC_OUTPUT_TERM_LEN)
#endif

static void build_desc(void)
{
    uint8_t *p = desc_config;
    int itf = 0;
    itf_cdc = itf_midi = itf_audio_ac = itf_audio_in = itf_audio_out = -1;
    itf_msc = itf_uvc_vc = itf_uvc_vs = -1;
    /* bus powered, 500 mA: the board may well be running off this cable.
     * Interface count and total length are patched in at the end. */
    PUT(TUD_CONFIG_DESCRIPTOR(1, 0, 0, 0, 0x00, 500));

#if TULIP_USB_CDC
    if (G.cdc) {
        itf_cdc = itf;
        PUT(TUD_CDC_DESCRIPTOR(itf, STR_CDC, EP_CDC_NOTIF, 8, EP_CDC_OUT, EP_CDC_IN, HS_BULK_SZ));
        itf += 2;
    }
#endif
#if TULIP_USB_MIDI
    if (G.midi) {
        itf_midi = itf;
        PUT(TUD_MIDI_DESCRIPTOR(itf, STR_MIDI, EP_MIDI_OUT, EP_MIDI_IN, HS_BULK_SZ));
        itf += 2;
    }
#endif
#if TULIP_USB_AUDIO
    if (G.audio_out || G.audio_in) {
        const bool cap = G.audio_out, play = G.audio_in;
        const uint8_t *fn = p;
        const int n_as = (cap ? 1 : 0) + (play ? 1 : 0);
        itf_audio_ac = itf;
        itf_audio_in = cap ? itf + 1 : -1;
        itf_audio_out = play ? itf + 1 + (cap ? 1 : 0) : -1;
        const uint16_t cs_ac = TUD_AUDIO_DESC_CLK_SRC_LEN
            + (cap ? UAC_CHAIN_LEN : 0) + (play ? UAC_CHAIN_LEN : 0);
        PUT(TUD_AUDIO_DESC_IAD(itf, 1 + n_as, STR_AUDIO));
        PUT(TUD_AUDIO_DESC_STD_AC(itf, 0, STR_AUDIO));
        PUT(TUD_AUDIO_DESC_CS_AC(0x0200, AUDIO_FUNC_OTHER, cs_ac,
                                 AUDIO_CS_AS_INTERFACE_CTRL_LATENCY_POS));
        /* one fixed internal clock, read-only frequency: AMY's */
        PUT(TUD_AUDIO_DESC_CLK_SRC(UAC_CLK, AUDIO_CLOCK_SOURCE_ATT_INT_FIX_CLK,
                                   (AUDIO_CTRL_R << AUDIO_CLOCK_SOURCE_CTRL_CLK_FRQ_POS),
                                   0x00, 0));
        if (cap) {   /* capture chain: mic -> feature unit -> USB */
            PUT(TUD_AUDIO_DESC_INPUT_TERM(UAC_CAP_IT, AUDIO_TERM_TYPE_IN_GENERIC_MIC, 0x00,
                                          UAC_CLK, 2, UAC_STEREO, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL(UAC_CAP_FU, UAC_CAP_IT,
                                                        UAC_FU_MASTER, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_OUTPUT_TERM(UAC_CAP_OT, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,
                                           UAC_CAP_FU, UAC_CLK, 0x0000, 0));
        }
        if (play) {  /* playback chain: USB -> feature unit -> speaker */
            PUT(TUD_AUDIO_DESC_INPUT_TERM(UAC_PLAY_IT, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,
                                          UAC_CLK, 2, UAC_STEREO, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL(UAC_PLAY_FU, UAC_PLAY_IT,
                                                        UAC_FU_MASTER, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_OUTPUT_TERM(UAC_PLAY_OT, AUDIO_TERM_TYPE_OUT_GENERIC_SPEAKER,
                                           0x00, UAC_PLAY_FU, UAC_CLK, 0x0000, 0));
        }
        if (cap) {   /* AS: capture. alt 0 idle, alt 1 streaming on the IN endpoint */
            PUT(TUD_AUDIO_DESC_STD_AS_INT(itf_audio_in, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_STD_AS_INT(itf_audio_in, 1, 1, 0));
            PUT(TUD_AUDIO_DESC_CS_AS_INT(UAC_CAP_OT, AUDIO_CTRL_NONE, AUDIO_FORMAT_TYPE_I,
                                         AUDIO_DATA_FORMAT_TYPE_I_PCM, 2, UAC_STEREO, 0));
            PUT(TUD_AUDIO_DESC_TYPE_I_FORMAT(2, 16));
            PUT(TUD_AUDIO_DESC_STD_AS_ISO_EP(EP_AUDIO_IN, UAC_ISO_ASYNC, TULIP_UAC_EP_SZ,
                                             TULIP_UAC_EP_INTERVAL));
            PUT(TUD_AUDIO_DESC_CS_AS_ISO_EP(AUDIO_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK,
                                            AUDIO_CTRL_NONE,
                                            AUDIO_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_UNDEFINED,
                                            0x0000));
        }
        if (play) {  /* AS: playback. alt 1 has the OUT endpoint and its feedback IN */
            PUT(TUD_AUDIO_DESC_STD_AS_INT(itf_audio_out, 0, 0, 0));
            PUT(TUD_AUDIO_DESC_STD_AS_INT(itf_audio_out, 1, 2, 0));
            PUT(TUD_AUDIO_DESC_CS_AS_INT(UAC_PLAY_IT, AUDIO_CTRL_NONE, AUDIO_FORMAT_TYPE_I,
                                         AUDIO_DATA_FORMAT_TYPE_I_PCM, 2, UAC_STEREO, 0));
            PUT(TUD_AUDIO_DESC_TYPE_I_FORMAT(2, 16));
            PUT(TUD_AUDIO_DESC_STD_AS_ISO_EP(EP_AUDIO_OUT, UAC_ISO_ASYNC, TULIP_UAC_EP_SZ,
                                             TULIP_UAC_EP_INTERVAL));
            PUT(TUD_AUDIO_DESC_CS_AS_ISO_EP(AUDIO_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK,
                                            AUDIO_CTRL_NONE,
                                            AUDIO_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_UNDEFINED,
                                            0x0000));
            PUT(TUD_AUDIO_DESC_STD_AS_ISO_FB_EP(EP_AUDIO_FB, 4, TULIP_UAC_EP_INTERVAL));
        }
        itf += 1 + n_as;
        tulip_uac_desc_len = (uint16_t)(p - fn);
    }
#endif
#if TULIP_USB_MSC
    if (G.msc) {
        itf_msc = itf;
        PUT(TUD_MSC_DESCRIPTOR(itf, STR_MSC, EP_MSC_OUT, EP_MSC_IN, HS_BULK_SZ));
        itf += 1;
    }
#endif
#if TULIP_USB_UVC
    if (G.uvc) {
        itf_uvc_vc = itf;
        itf_uvc_vs = itf + 1;
        /* --- the camera: VideoControl + VideoStreaming, MJPEG over ISO --- */
        PUT(TUD_VIDEO_DESC_IAD(itf_uvc_vc, 2, STR_UVC));
        PUT(TUD_VIDEO_DESC_STD_VC(itf_uvc_vc, 0, STR_UVC));
        /* 27 MHz is the (deprecated) clock the example every host has met
         * declares; a zero here is a value nobody has tested a host against */
        PUT(TUD_VIDEO_DESC_CS_VC(0x0150, TULIP_UVC_VC_LEN, 27000000, itf_uvc_vs));
        PUT(TUD_VIDEO_DESC_CAMERA_TERM(1, 0, 0, 0, 0, 0, 0));
        PUT(TUD_VIDEO_DESC_OUTPUT_TERM(2, VIDEO_TT_STREAMING, 0, 1, 0));
        PUT(TUD_VIDEO_DESC_STD_VS(itf_uvc_vs, 0, 0, STR_UVC));
        PUT(TUD_VIDEO_DESC_CS_VS_INPUT(1, TULIP_UVC_VS_LEN, EP_UVC_IN, 0, 2, 0, 0, 0, 0));
        PUT(TUD_VIDEO_DESC_CS_VS_FMT_MJPEG(1, 1, 0, 1, 0, 0, 0, 0));
        PUT(TUD_VIDEO_DESC_CS_VS_FRM_MJPEG_CONT(1, 0, uvc_w, uvc_h,
                                                uvc_w * uvc_h * 16 * UVC_FPS_MIN / 8,
                                                uvc_w * uvc_h * 16 * uvc_fps_adv,
                                                UVC_MAX_FRAME, UVC_INTERVAL,
                                                UVC_INTERVAL, 10000000 / UVC_FPS_MIN,
                                                UVC_INTERVAL));
        PUT(TUD_VIDEO_DESC_CS_VS_COLOR_MATCHING(VIDEO_COLOR_PRIMARIES_BT709,
                                                VIDEO_COLOR_XFER_CH_BT709,
                                                VIDEO_COLOR_COEF_SMPTE170M));
        PUT(TUD_VIDEO_DESC_STD_VS(itf_uvc_vs, 1, 1, STR_UVC));
        PUT(TUD_VIDEO_DESC_EP_ISO(EP_UVC_IN, UVC_EP_SZ, 1));
        itf += 2;
    }
#endif
    desc_config_len = (uint16_t)(p - desc_config);
    desc_config[2] = (uint8_t)(desc_config_len & 0xff);
    desc_config[3] = (uint8_t)(desc_config_len >> 8);
    desc_config[4] = (uint8_t)itf;
    /* A PID per COMBINATION offered, because a host caches the driver it
     * bound to a VID:PID: the same number under a different interface
     * set is a stale binding and an interface that does not work. */
    desc_device.idProduct = (uint16_t)(0x4300 | (G.cdc << 0) | (G.midi << 1)
                                       | ((G.audio_out || G.audio_in) << 2)
                                       | (G.msc << 3) | (G.uvc << 4));
}

static const char *const desc_strings[STR_COUNT] = {
    [STR_MANUF]   = "Tulip",
    [STR_PRODUCT] = "Tulip 2",
    [STR_SERIAL]  = NULL,               /* the efuse MAC, made on demand */
    [STR_CDC]     = "Tulip 2 REPL",
    [STR_MIDI]    = "Tulip 2 MIDI",
    [STR_AUDIO]   = "Tulip 2 Audio",
    [STR_MSC]     = "Tulip 2 Disk",
    [STR_UVC]     = "Tulip 2 Screen",
};

const uint8_t *tud_descriptor_device_cb(void)
{
    return (const uint8_t *)&desc_device;
}

const uint8_t *tud_descriptor_configuration_cb(uint8_t index)
{
    (void)index;
    return desc_config;
}

const uint16_t *tud_descriptor_string_cb(uint8_t index, uint16_t langid)
{
    (void)langid;
    static uint16_t wstr[40];
    char serial[17];
    const char *s;

    if (index == STR_LANG) {
        wstr[0] = (TUSB_DESC_STRING << 8) | 4;
        wstr[1] = 0x0409;               /* English */
        return wstr;
    }
    if (index >= STR_COUNT)
        return NULL;
    if (index == STR_SERIAL) {
        uint8_t mac[8] = {0};
        esp_efuse_mac_get_default(mac);
        static const char hex[] = "0123456789abcdef";
        for (int i = 0; i < 6; i++) {
            serial[i * 2] = hex[mac[i] >> 4];
            serial[i * 2 + 1] = hex[mac[i] & 15];
        }
        serial[12] = 0;
        s = serial;
    } else {
        s = desc_strings[index];
    }
    if (s == NULL)
        return NULL;
    int n = 0;
    while (s[n] && n < 38) {
        wstr[1 + n] = (uint8_t)s[n];
        n++;
    }
    wstr[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2 + 2 * n));
    return wstr;
}

/* ------------------------------------------------------------------ */
/* state, and the counters c_usb.stats() reports                      */

static struct {
    uint32_t cdc_rx, cdc_rx_dropped, cdc_tx;
    uint32_t cdc_tx_refused;    /* bytes a print offered that the TX FIFO had no room for */
    uint32_t cdc_tx_unwedged;   /* times the watchdog released a leaked endpoint claim */
    uint32_t cdc_tx_remasked;   /* times it put a lost TX-FIFO-empty mask bit back */
    uint32_t midi_out_dropped;  /* MIDI-out bytes the ring had no room for */
    uint32_t midi_in, midi_in_sysex_dropped, midi_out;
    uint32_t cap_blocks, cap_dropped;       /* int16s that found no room */
    uint32_t cap_over;          /* writes that met a FULL FIFO (the USB side stalled) */
    uint32_t cap_empty;         /* packet loads that found under one packet: a ZLP,
                                   AMY's block was late (render starved) */
    uint32_t cap_level_max;     /* bytes in the IN FIFO, high-water since last stats() */
    uint32_t cap_gap_max_us;    /* longest gap between packet loads, since last stats() */
    uint32_t cap_gaps_2ms;      /* loads more than 2 ms after the previous one:
                                   the token has passed, a packet was lost */
    uint32_t cap_reframed;      /* times cap_watch() moved a stuck packet to the
                                   other microframe parity */
    uint32_t play_blocks, play_underruns;
    uint32_t play_peak;         /* loudest |int16| the host sent, since last stats() */
    uint32_t play_over;         /* reads that found the OUT FIFO within a packet of
                                   full: the host's next packet was dropped, uncounted */
    uint32_t msc_reads, msc_writes;           /* blocks, both LUNs */
    uint32_t uvc_frames, uvc_bytes, uvc_encode_us, uvc_fail;
    uint32_t uvc_err;     /* the last esp_err_t behind a uvc_fail; 0 = none */
} S;

static volatile bool amy_up;                 /* usb_gadget_amy_up() ran */
static volatile bool cdc_dtr;                /* a terminal has the port open */
static usb_phy_handle_t phy_hdl;

/* The HS core's own registers, for the two watchdogs (cdc_tx_watch,
 * cap_watch): the
 * device-mode IN-endpoint block at +0x900, 0x20 a slot, and the
 * TX-FIFO-empty mask at +0x834. 0x50000000 is USB_DWC_HS in the P4's
 * peripheral map (esp32p4.peripherals.ld); the FS core at 0x50040000 is
 * the keyboard's host port and not this one. */
#define DWC2_HS_REG(off)   (*(volatile uint32_t *)(0x50000000UL + (off)))
#define DWC2_DIEPEMPMSK    DWC2_HS_REG(0x834)
#define DWC2_DIEPCTL(n)    DWC2_HS_REG(0x900 + 0x20 * (n))
#define DWC2_DIEPTSIZ(n)   DWC2_HS_REG(0x910 + 0x20 * (n))

/* ------------------------------------------------------------------ */
/* CDC: the serial terminal                                           */

#if TULIP_USB_CDC
/* Received bytes go where the USB-Serial-JTAG driver puts its own: the
 * stdin ring MicroPython reads, and ^C into the VM interrupt before the
 * ring ever sees it. Runs on the USB task; ringbuf_put from a task
 * other than the reader is the UART ISR's own arrangement.
 *
 * Only what FITS is taken -- the rest waits in tinyusb's FIFO for the
 * next pump rather than being thrown away, since a paste that outruns
 * the 260-byte ring is exactly the thing worth not losing. */
/* THE TX FLUSH AND THE TX WATCHDOG, both on this task, and why.
 *
 * The CDC console went silent for a session twice on 2026-09-17: DTR
 * seen, receive working, every print refused, cdc_tx frozen, the
 * machine fine over JTAG. Read off the DWC2 core over JTAG while it was
 * wedged: DIEPCTL2 had a 298-byte transfer ENABLED, DTXFSTS2 said the
 * endpoint's TX FIFO was EMPTY, and DIEPEMPMSK was 0 -- the transfer
 * was armed and the TX-FIFO-empty interrupt that fills it in slave
 * mode was masked off, so the host was NAKed for ever. dcd_dwc2.c sets
 * that mask bit with a plain `diepempmsk |= bit` in edpt_schedule_
 * packets and the ISR clears it with `&= ~bit` once a transfer's bytes
 * are written, neither under a critical section. On one core that is
 * safe (the ISR cannot be interleaved inside the task's RMW, only
 * preempt it whole). Across TWO it is not: the ISR runs on core 0, the
 * gadget task's, and the MicroPython task on core 1 was flushing from
 * cdc_write on every print -- so the ISR's read, the other core's set,
 * the ISR's write-back, and the bit is gone. Thousands of prints a
 * session against an audio endpoint clearing its bit a thousand times
 * a second: twice a day.
 *
 * So nothing off this task touches the DWC2 core any more: cdc_write
 * fills the FIFO and THIS task flushes it (first tier below, every
 * pass, at most 10 ms late), and MIDI out goes through a ring for the
 * same reason. The first watchdog tier is kept for a leaked claim
 * (tud_cdc_n_write_flush asserts its transfer without releasing the
 * claim on the failing path). The second is the net under the whole
 * class, and it is exact: the wedge's register signature -- endpoint
 * enabled, bytes still to write, mask bit clear -- is matched and the
 * bit put back, so the ISR finishes the transfer and nothing is lost.
 * (A first cut disabled and re-armed any busy endpoint that made no
 * progress for a second, which also fired nine times in six minutes
 * on a HOST that had simply stopped reading -- a torture script
 * asleep -- and threw away a packet each time. The signature cannot.) */
static uint32_t cdc_tx_stuck;        /* pumps in a row: data, no flush, idle endpoint */
static uint32_t cdc_tx_busy_for;     /* pumps in a row the wedge signature has held */

static void cdc_tx_watch(void)
{
    if (!(cdc_dtr && tud_cdc_connected())
        || tud_cdc_write_available() >= CFG_TUD_CDC_TX_BUFSIZE) {
        cdc_tx_stuck = cdc_tx_busy_for = 0;
        return;
    }
    if (tud_cdc_write_flush() > 0) {
        cdc_tx_stuck = cdc_tx_busy_for = 0;
        return;
    }
    if (!usbd_edpt_busy(TUD_OPT_RHPORT, EP_CDC_IN)) {
        cdc_tx_busy_for = 0;
        if (++cdc_tx_stuck < 20)         /* ~200 ms of it */
            return;
        cdc_tx_stuck = 0;
        usbd_edpt_release(TUD_OPT_RHPORT, EP_CDC_IN);
        S.cdc_tx_unwedged++;
        tud_cdc_write_flush();
        return;
    }
    /* busy: a transfer in flight. A host that has stopped reading looks
     * the same from the counters, so the WEDGE is told by its register
     * signature, which no healthy transfer ever shows: the endpoint
     * enabled, bytes of the transfer still to be written to its FIFO
     * (XferSize counts down as the ISR writes them), and the endpoint's
     * TX-FIFO-empty mask bit CLEAR -- the interrupt that would write
     * them, masked off. Putting the bit back is the whole repair: the
     * ISR fires, writes the packet, and the transfer completes with
     * nothing lost. 100 ms of the signature, in case it is read in the
     * middle of a schedule. */
    cdc_tx_stuck = 0;
    const uint8_t ep = EP_CDC_IN & 0x0F;
    bool armed   = (DWC2_DIEPCTL(ep) & (1u << 31)) != 0;
    bool pending = (DWC2_DIEPTSIZ(ep) & 0x7FFFFu) != 0;
    bool masked  = (DWC2_DIEPEMPMSK & (1u << ep)) != 0;
    if (!(armed && pending && !masked)) {
        cdc_tx_busy_for = 0;
        return;
    }
    if (++cdc_tx_busy_for < 10)
        return;
    cdc_tx_busy_for = 0;
    DWC2_DIEPEMPMSK |= (1u << ep);
    S.cdc_tx_remasked++;
}

static void cdc_pump(void)
{
    bool any = false;
    while (tud_cdc_available()) {
        uint8_t c;
        if (!tud_cdc_peek(&c))
            break;
        if (mp_interrupt_char >= 0 && c == mp_interrupt_char) {
            tud_cdc_read(&c, 1);
            mp_sched_keyboard_interrupt();
            any = true;
            continue;
        }
        if (ringbuf_free(&stdin_ringbuf) == 0)
            break;
        tud_cdc_read(&c, 1);
        ringbuf_put(&stdin_ringbuf, c);
        S.cdc_rx++;
        any = true;
    }
    if (any)
        mp_hal_wake_main_task();
}

void tud_cdc_rx_cb(uint8_t itf)
{
    (void)itf;
    cdc_pump();
}

void tud_cdc_line_state_cb(uint8_t itf, bool dtr, bool rts)
{
    (void)itf;
    (void)rts;
    cdc_dtr = dtr;
}

/* The stream object os.dupterm() holds: MicroPython's stdout writes
 * land here (mp_hal_stdout_tx_strn -> mp_os_dupterm_tx_strn) on the
 * MicroPython task, and go straight into tinyusb's TX FIFO -- the
 * endpoint claim under it is mutexed (CFG_TUSB_OS), which is what makes
 * that legal from a task the stack does not run on.
 *
 * IT NEVER BLOCKS AND NEVER SHORTS. Nobody at the other end (no DTR) is
 * the normal state of a gadget port and must cost a print nothing; a
 * host that has stopped reading fills the FIFO and the rest of the line
 * is dropped, because a REPL that stalls on its second terminal is a
 * machine that has hung. The length written is reported in full either
 * way: mp_hal_stdout_tx_strn takes the MINIMUM over its outputs, so a
 * short answer here would make sys.stdout lie about the glass.
 *
 * Reads are not this object's business (see cdc_pump): they answer
 * EAGAIN, which dupterm's own rx path treats as "nothing yet". */
typedef struct {
    mp_obj_base_t base;
} cdc_obj_t;

static mp_uint_t cdc_write(mp_obj_t self, const void *buf, mp_uint_t size,
                           int *errcode)
{
    (void)self;
    (void)errcode;
    if (cdc_dtr && tud_cdc_connected()) {
        /* the FIFO only: the FLUSH -- which arms the endpoint and
         * read-modify-writes the DWC2 core's TX-FIFO-empty mask -- is the
         * gadget task's, see cdc_tx_watch. From here it raced the ISR on
         * the other core and lost the mask bit (2026-09-17). */
        uint32_t n = tud_cdc_write(buf, size);
        S.cdc_tx += n;
        S.cdc_tx_refused += (uint32_t)size - n;
    }
    return size;
}

static mp_uint_t cdc_read(mp_obj_t self, void *buf, mp_uint_t size, int *errcode)
{
    (void)self;
    (void)buf;
    (void)size;
    *errcode = MP_EAGAIN;
    return MP_STREAM_ERROR;
}

static mp_uint_t cdc_ioctl(mp_obj_t self, mp_uint_t request, uintptr_t arg,
                           int *errcode)
{
    (void)self;
    if (request == MP_STREAM_POLL)
        return (arg & MP_STREAM_POLL_WR) ? MP_STREAM_POLL_WR : 0;
    if (request == MP_STREAM_CLOSE || request == MP_STREAM_FLUSH)
        return 0;
    *errcode = MP_EINVAL;
    return MP_STREAM_ERROR;
}

static const mp_stream_p_t cdc_stream_p = {
    .read = cdc_read,
    .write = cdc_write,
    .ioctl = cdc_ioctl,
};

static MP_DEFINE_CONST_OBJ_TYPE(cdc_type, MP_QSTR_CDC, MP_TYPE_FLAG_ITER_IS_STREAM,
                                protocol, &cdc_stream_p);

static const cdc_obj_t cdc_singleton = {{&cdc_type}};
#endif /* TULIP_USB_CDC */

/* ------------------------------------------------------------------ */
/* MIDI                                                               */

#if TULIP_USB_MIDI
/* USB-MIDI packet: the low nibble of byte 0 is the Code Index Number,
 * which says how many of the three bytes after it are the message.
 * 4..7 are sysex (and 5 doubles as a one-byte system common), which
 * v1 does not carry -- midi_q.h draws the same line, and amy's own
 * sysex parser is a global the UART task owns. 0xF is a one-byte
 * realtime message. */
static const uint8_t cin_len[16] = {0, 0, 2, 3, 0, 0, 0, 0, 3, 3, 3, 3, 2, 2, 3, 1};

void tud_midi_rx_cb(uint8_t itf)
{
    (void)itf;
    uint8_t pkt[4];
    while (tud_midi_packet_read(pkt)) {
        uint8_t cin = pkt[0] & 0x0F;
        uint8_t len = cin_len[cin];
        if (len == 0) {
            if (cin >= 4 && cin <= 7)
                S.midi_in_sysex_dropped++;
            continue;
        }
        S.midi_in++;
        if (amy_up)
            amy_event_midi_message_received_port(pkt + 1, len, 0,
                                                 AMY_MIDI_PORT_USB);
    }
}

/* AMY's MIDI out, chained: whatever midi_out() sends -- a midi.send()
 * from Python, a MIDI oscillator, the sequencer -- also goes up the
 * cable. It runs on whichever task called midi_out(), AMY's render task
 * included, and so it may NOT call into tinyusb: tud_midi_stream_write
 * arms the endpoint, which is the cross-core read-modify-write that
 * wedged the CDC console (see cdc_tx_watch). The bytes go into a ring
 * under a spinlock and midi_out_pump, on the gadget task, hands them to
 * the stack. Dropped when no host has mounted the interface, so a Tulip
 * on nobody's desk pays nothing. */
static void (*midi_out_prev)(uint8_t *bytes, uint16_t len);
#define MIDI_TX_RING 512
static uint8_t midi_tx_ring[MIDI_TX_RING];
static volatile uint16_t midi_tx_head, midi_tx_tail;
static portMUX_TYPE midi_tx_mux = portMUX_INITIALIZER_UNLOCKED;

extern volatile void *tulip_midi_usb_skip_task;   /* usb_input.c */

static void midi_out_hook(uint8_t *bytes, uint16_t len)
{
    if (midi_out_prev)
        midi_out_prev(bytes, len);
    if (tulip_midi_usb_skip_task == (void *)xTaskGetCurrentTaskHandle())
        return;
    if (!tud_midi_mounted())
        return;
    portENTER_CRITICAL(&midi_tx_mux);
    uint16_t used = (uint16_t)(midi_tx_head - midi_tx_tail);
    if (used + len > MIDI_TX_RING) {
        S.midi_out_dropped += len;
    } else {
        for (uint16_t i = 0; i < len; i++)
            midi_tx_ring[(midi_tx_head + i) % MIDI_TX_RING] = bytes[i];
        midi_tx_head += len;
        S.midi_out++;
    }
    portEXIT_CRITICAL(&midi_tx_mux);
}

static void midi_out_pump(void)
{
    uint8_t buf[64];
    for (;;) {
        portENTER_CRITICAL(&midi_tx_mux);
        uint16_t used = (uint16_t)(midi_tx_head - midi_tx_tail);
        uint16_t n = used < sizeof buf ? used : (uint16_t)sizeof buf;
        for (uint16_t i = 0; i < n; i++)
            buf[i] = midi_tx_ring[(midi_tx_tail + i) % MIDI_TX_RING];
        midi_tx_tail += n;
        portEXIT_CRITICAL(&midi_tx_mux);
        if (n == 0)
            return;
        if (tud_midi_mounted())
            tud_midi_stream_write(0, buf, n);
    }
}
#endif /* TULIP_USB_MIDI */

/* ------------------------------------------------------------------ */
/* audio                                                              */

#if TULIP_USB_AUDIO
/* One feature unit each way: the host's mute switch and volume slider.
 * The volume is UAC's int16 in 1/256 dB; the gain is Q15, applied on
 * the audio thread, with 32768 -- unity -- taking the copy-only path. */
typedef struct {
    volatile bool mute;
    volatile int16_t vol;        /* 1/256 dB, -60 dB .. 0 */
    volatile int32_t gain;       /* Q15 */
} fu_t;

static fu_t cap = {.gain = 32768};
static fu_t play = {.gain = 32768};
static volatile bool cap_on;     /* the host opened the capture stream */
static volatile bool play_on;    /* ...the playback stream */
/* WHERE THE HOST'S AUDIO GOES, and it can go two places at once:
 *   monitor  ADDED to bus 0 before mixdown -- the default, so a
 *            computer's audio is heard with no app in the way;
 *   input    written into amy's INPUT BLOCK, where an oscillator with
 *            wave AUDIO_IN0/1 reads -- the same place the ADC's samples
 *            land on a board that has one. Only on a board that has
 *            not: with features.audio_in on, the I2S read owns that
 *            block and the ADC is the input, USB or no USB.
 * The monitor is OFF at boot (2026-09-17): a fresh machine passes no
 * input to its output, USB or analog -- amy's own input block reaches
 * the mix only through an AUDIO_IN0/1 oscillator, and the host's
 * playback is on the same footing. c_usb.audio_monitor(True) is the
 * opt-in for a computer that wants to be heard with no app up. An app
 * that takes the input (rack) turns the monitor off while it is up
 * and puts back what it found, or its dry path would carry the signal
 * twice. */
static volatile bool play_monitor = false;
static bool play_to_input;       /* decided at amy_up: no ADC on this build */

#define VOL_MIN (-60 * 256)
#define VOL_MAX 0
#define VOL_RES 256

static void fu_set_vol(fu_t *f, int16_t v)
{
    if (v < VOL_MIN) v = VOL_MIN;
    if (v > VOL_MAX) v = VOL_MAX;
    f->vol = v;
    f->gain = (int32_t)(32768.0f * powf(10.0f, (float)v / 256.0f / 20.0f) + 0.5f);
}

static fu_t *fu_for(uint8_t entity)
{
    if (entity == UAC_CAP_FU) return &cap;
    if (entity == UAC_PLAY_FU) return &play;
    return NULL;
}

/* The host asking: which clock rates, is the clock valid, what are the
 * mute and volume and their range. Anything else stalls, which is the
 * spec's own answer for a control that is not there. */
bool tud_audio_get_req_entity_cb(uint8_t rhport, tusb_control_request_t const *req)
{
    uint8_t entity = TU_U16_HIGH(req->wIndex);
    uint8_t cs = TU_U16_HIGH(req->wValue);

    if (entity == UAC_CLK) {
        if (cs == AUDIO_CS_CTRL_SAM_FREQ) {
            if (req->bRequest == AUDIO_CS_REQ_CUR) {
                audio_control_cur_4_t cur = {.bCur = AMY_SAMPLE_RATE};
                return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
            }
            if (req->bRequest == AUDIO_CS_REQ_RANGE) {
                audio_control_range_4_n_t(1) r = {
                    .wNumSubRanges = 1,
                    .subrange[0] = {.bMin = AMY_SAMPLE_RATE, .bMax = AMY_SAMPLE_RATE, .bRes = 0},
                };
                return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &r, sizeof r);
            }
        } else if (cs == AUDIO_CS_CTRL_CLK_VALID && req->bRequest == AUDIO_CS_REQ_CUR) {
            audio_control_cur_1_t cur = {.bCur = 1};
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
        }
        return false;
    }

    fu_t *f = fu_for(entity);
    if (f == NULL)
        return false;
    if (cs == AUDIO_FU_CTRL_MUTE && req->bRequest == AUDIO_CS_REQ_CUR) {
        audio_control_cur_1_t cur = {.bCur = f->mute};
        return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
    }
    if (cs == AUDIO_FU_CTRL_VOLUME) {
        if (req->bRequest == AUDIO_CS_REQ_CUR) {
            audio_control_cur_2_t cur = {.bCur = f->vol};
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
        }
        if (req->bRequest == AUDIO_CS_REQ_RANGE) {
            audio_control_range_2_n_t(1) r = {
                .wNumSubRanges = 1,
                .subrange[0] = {.bMin = VOL_MIN, .bMax = VOL_MAX, .bRes = VOL_RES},
            };
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &r, sizeof r);
        }
    }
    return false;
}

bool tud_audio_set_req_entity_cb(uint8_t rhport, tusb_control_request_t const *req,
                                 uint8_t *buf)
{
    (void)rhport;
    uint8_t entity = TU_U16_HIGH(req->wIndex);
    uint8_t cs = TU_U16_HIGH(req->wValue);

    if (entity == UAC_CLK)
        return cs == AUDIO_CS_CTRL_SAM_FREQ;   /* one rate; accept, change nothing */
    fu_t *f = fu_for(entity);
    if (f == NULL || req->bRequest != AUDIO_CS_REQ_CUR)
        return false;
    if (cs == AUDIO_FU_CTRL_MUTE) {
        f->mute = ((audio_control_cur_1_t *)buf)->bCur != 0;
        return true;
    }
    if (cs == AUDIO_FU_CTRL_VOLUME) {
        fu_set_vol(f, ((audio_control_cur_2_t *)buf)->bCur);
        return true;
    }
    return false;
}

/* THE CAPTURE PACKET CAN BE ARMED FOR MICROFRAMES THE HOST NEVER ASKS
 * IN. The DWC2 core sends an isochronous packet only in a microframe of
 * the parity (even or odd) its endpoint is set to, and tinyusb sets that
 * only for a bInterval of 1. Ours is one packet every EIGHT microframes,
 * so a host polls in one parity for the life of the stream, and a host
 * that picked odd got nothing at all: the first packet never left, so
 * the next was never loaded. Found 2027-01-01 behind a UVC-to-HDMI
 * converter that was silent about half the time. Which parity a host
 * picks is not ours to know, so a stream with no packet gone for 4 ms is
 * moved to the other one, and the setting then sticks. Gadget task. */
static volatile int64_t cap_last_us;    /* the last packet load, or the opening */

static void cap_watch(void)
{
    if (!cap_on)
        return;
    int64_t now = esp_timer_get_time();
    if (now - cap_last_us < 4000)
        return;
    cap_last_us = now;
    const uint8_t ep = EP_AUDIO_IN & 0x0F;
    uint32_t ctl = DWC2_DIEPCTL(ep);
    if (!(ctl & (1u << 31)))            /* nothing armed: not this fault */
        return;
    /* bits 26..31 are commands, and writing 0 to one does nothing; bit
     * 16 reads the parity back, 28 sets even and 29 odd */
    DWC2_DIEPCTL(ep) = (ctl & 0x03FFFFFFu)
                     | ((ctl & (1u << 16)) ? (1u << 28) : (1u << 29));
    S.cap_reframed++;
}

/* A stream opening (alt 1) or closing (alt 0). THE FIFO IS CLEARED
 * BEFORE THE FLAG GOES UP: the audio thread only touches a FIFO while
 * its flag is set, so ordering the clear first is what keeps the two
 * threads off the same indices -- and it also stops a stream starting
 * with the stale tail of the last one. */
bool tud_audio_set_itf_cb(uint8_t rhport, tusb_control_request_t const *req)
{
    (void)rhport;
    uint8_t itf = TU_U16_LOW(req->wIndex);
    uint8_t alt = TU_U16_LOW(req->wValue);
    if (itf == itf_audio_in) {
        cap_on = false;
        if (alt) {
            tud_audio_clear_ep_in_ff();
            cap_last_us = esp_timer_get_time();
            cap_on = true;
        }
    } else if (itf == itf_audio_out) {
        play_on = false;
        if (alt) {
            tud_audio_clear_ep_out_ff();
            play_on = true;
        }
    }
    return true;
}

bool tud_audio_set_itf_close_EP_cb(uint8_t rhport, tusb_control_request_t const *req)
{
    (void)rhport;
    uint8_t itf = TU_U16_LOW(req->wIndex);
    if (itf == itf_audio_in) cap_on = false;
    if (itf == itf_audio_out) play_on = false;
    return true;
}

/* The playback rate the host is told to send at comes from the OUT
 * FIFO's level against half its depth -- no clock counter anywhere,
 * which is what a machine whose I2S clock it cannot count wants. */
void tud_audio_feedback_params_cb(uint8_t func_id, uint8_t alt_itf,
                                  audio_feedback_params_t *p)
{
    (void)func_id;
    (void)alt_itf;
    p->method = AUDIO_FEEDBACK_METHOD_FIFO_COUNT;
    p->sample_freq = AMY_SAMPLE_RATE;
}

/* ---- the audio thread ------------------------------------------- */

/* CAPTURE. amy_out_block is the int16 interleaved block AMY has just
 * finished -- the hook fires at the start of the next fill, after the
 * last one was written to I2S -- so what the host hears is what the
 * jack hears. Muted sends silence rather than nothing: an isochronous
 * IN with no data is a dropout at the host, not quiet. */
static void (*block_done_prev)(void);

static void block_done_hook(void)
{
    if (cap_on && amy_out_block != NULL) {
        const int n = AMY_BLOCK_SIZE * AMY_NCHANS;
        const int16_t *src = amy_out_block;
        int16_t tmp[AMY_BLOCK_SIZE * AMY_NCHANS];
        if (cap.mute) {
            memset(tmp, 0, sizeof tmp);
            src = tmp;
        } else if (cap.gain != 32768) {
            int32_t g = cap.gain;
            for (int i = 0; i < n; i++)
                tmp[i] = (int16_t)(((int32_t)src[i] * g) >> 15);
            src = tmp;
        }
        /* ONLY WHAT FITS. tinyusb makes this FIFO overwritable, so a
         * plain tud_audio_write into a full one discards the OLDEST lap,
         * shoves the read index under a reader that may be mid-packet,
         * and returns n -- which is how a stalled USB task cost the host
         * a whole FIFO of audio while cap_dropped read 0 (BENCH.md
         * 2026-09-15). Dropping the newest tail keeps the reader's data
         * intact and makes the counter true. Whole frames, so a partial
         * write can never leave the stream one sample out of step. */
        tu_fifo_t *ff = tud_audio_get_ep_in_ff();
        uint16_t bytes = (uint16_t)(n * sizeof(int16_t));
        uint16_t lvl = tu_fifo_count(ff);
        if (lvl > S.cap_level_max)
            S.cap_level_max = lvl;
        uint16_t room = tu_fifo_remaining(ff);
        if (bytes > room) {
            S.cap_over++;
            bytes = (uint16_t)(room & ~(uint16_t)(AMY_NCHANS * sizeof(int16_t) - 1));
        }
        uint16_t put = bytes ? tud_audio_write(src, bytes) : 0;
        S.cap_blocks++;
        S.cap_dropped += (uint32_t)(n - put / sizeof(int16_t));
    }
    if (block_done_prev)
        block_done_prev();
}

/* tinyusb asks this before it loads every IN packet, on the USB task,
 * once a millisecond while the stream is open. The gap between calls
 * is the one number that says whether that task is being HELD OFF --
 * a stall longer than the FIFO's slip room is a lost lap at the host
 * -- and the level at that moment says whether AMY's block came late:
 * under one packet's worth, the flow control sends an empty packet
 * and the host hears a hole. Neither is visible from anywhere else. */
bool tud_audio_tx_done_pre_load_cb(uint8_t rhport, uint8_t func_id,
                                   uint8_t ep_in, uint8_t cur_alt_setting)
{
    (void)rhport; (void)func_id; (void)ep_in; (void)cur_alt_setting;
    static int64_t last;
    int64_t now = esp_timer_get_time();
    if (cap_on) {
        if (last) {
            uint32_t gap = (uint32_t)(now - last);
            if (gap > S.cap_gap_max_us)
                S.cap_gap_max_us = gap;
            if (gap > 2000)
                S.cap_gaps_2ms++;
        }
        if (tu_fifo_count(tud_audio_get_ep_in_ff())
                < (TULIP_UAC_RATE / 1000) * AMY_NCHANS * sizeof(int16_t))
            S.cap_empty++;
    }
    last = now;
    cap_last_us = now;
    return true;
}

/* PLAYBACK. Bus 0's block, after its effects and before the buses are
 * mixed: AMY_NCHANS sequential channel blocks of `len` SAMPLEs, not
 * interleaved. One block of the host's audio is read from the OUT FIFO
 * -- the same FIFO the feedback endpoint measures, which is why the
 * read has to happen at AMY's rate and here rather than on the USB
 * task -- and ADDED, so the synth and the host share the bus and its
 * volume. An empty FIFO adds nothing and counts an underrun. */
static void (*bus_post_prev)(uint16_t bus, SAMPLE *buf, uint16_t len);

static void bus_post_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    if (bus_post_prev)
        bus_post_prev(bus, buf, len);
    if (bus != 0 || !play_on || len > AMY_BLOCK_SIZE)
        return;
    int16_t tmp[AMY_BLOCK_SIZE * AMY_NCHANS];
    const uint16_t want = (uint16_t)(len * AMY_NCHANS * sizeof(int16_t));
    uint16_t avail = tud_audio_available();
    if (avail < want) {
        S.play_underruns++;
        return;
    }
    if (avail >= CFG_TUD_AUDIO_FUNC_1_EP_OUT_SW_BUF_SZ - TULIP_UAC_EP_SZ)
        S.play_over++;
    tud_audio_read(tmp, want);
    S.play_blocks++;
    const int32_t g = play.gain;
    int32_t peak = 0;               /* the loudest int16 the host sent this block */
    for (uint16_t i = 0; i < len * AMY_NCHANS; i++) {
        int32_t v = tmp[i];
        if (v > peak) peak = v; else if (-v > peak) peak = -v;
    }
    if (peak > (int32_t)S.play_peak)
        S.play_peak = (uint32_t)peak;
    if (play_to_input && amy_in_block != NULL) {
        /* into amy's input block for the NEXT render, at the host's
         * volume: the render of this block has already read it, and
         * the next one does not start until this fill is done, so the
         * write races nothing. Muted, the input is silence. */
        for (uint16_t i = 0; i < len * AMY_NCHANS; i++)
            amy_in_block[i] = play.mute ? 0
                            : (output_sample_type)(((int32_t)tmp[i] * g) >> 15);
    }
    if (play.mute || !play_monitor)
        return;
    /* TIMES TEN, and the ten is amy's. Every bus is scaled by 0.1 x its
     * volume on the way to int16 (amy.c, volume_scale: MAX_VOLUME is 11,
     * so "1" is 20 dB of headroom for oscillators that sum), which is
     * right for a synth and wrong for a pass-through: a computer's
     * audio at full scale could never leave above 0.1 x master, and
     * Spotify's -10 dB peaks landed near -27 dBFS (reported 2026-09-16
     * as "incredibly quiet"). Adding at ten times puts unity in at
     * unity out with the master at 1; the master still scales it, so a
     * master above 1 can clip loud material -- the knob's own meaning. */
    for (uint16_t i = 0; i < len; i++) {
        int32_t l = tmp[i * 2], r = tmp[i * 2 + 1];
#ifdef AMY_USE_FIXEDPOINT
        /* int16 (Q15) times a Q15 gain is Q30; a SAMPLE is s8.23 */
        buf[i]       += (SAMPLE)(((l * g) >> (30 - S_FRAC_BITS)) * 10);
        buf[len + i] += (SAMPLE)(((r * g) >> (30 - S_FRAC_BITS)) * 10);
#else
        const float k = 10.0f * (float)g / (32768.0f * 32768.0f);
        buf[i]       += F2S((float)l * k);
        buf[len + i] += F2S((float)r * k);
#endif
    }
}
#endif /* TULIP_USB_AUDIO */

/* ------------------------------------------------------------------ */
/* MSC: the SD card, as a disk                                       */

#if TULIP_USB_MSC
/* ONE LUN, and it is a HANDOVER rather than a share. A FAT written by
 * two filesystems at once -- the host's and this machine's -- is a FAT
 * that will be corrupt by the second allocation, so the card says "no
 * medium" to the host until Python has unmounted its side and set
 * `present` (usbdisk.share()), and it goes back the other way on the
 * host's EJECT, which lands here as a latch Python polls. That is also
 * Espressif's own MSC arrangement, and the pyboard's warning label.
 *
 * THE FLASH DRAWER WAS A SECOND LUN AND IS NOT ANY MORE. Offering it
 * meant formatting it FAT, and FAT on raw flash rewrites its directory
 * and allocation sectors in place: a reset between a sector's erase and
 * its program leaves 4 KiB of 0xFF, and when that sector is the root
 * directory the drawer's settings and apps are gone. It happened twice
 * in an hour on 2026-09-22 (a World download tripping esp_hosted's SDIO
 * reset). LittleFS commits copy-on-write and mounts at its last good
 * state after any crash, and no computer mounts it -- so the flash stays
 * the machine's, and the card, whose own controller handles power loss,
 * is the disk a computer gets.
 *
 * The CARD is brought up HERE with the sdmmc driver while it is shared
 * -- MicroPython's machine.SDCard keeps its card struct private to its
 * object, and nothing on this task may call into the VM to ask for it --
 * so the handover is: Python unmounts and deinits its own, C inits its
 * own; and back again. */
enum { LUN_SD = 0, LUN_COUNT };

typedef struct {
    volatile bool present;      /* shared: the host may mount it */
    volatile bool ejected;      /* the host let go; Python's turn (a latch) */
    volatile uint32_t writes;   /* blocks the host has written, ever: the
                                 * card stays mounted READ-ONLY here while
                                 * it is shared, and usbdisk.poll() remounts
                                 * it once this stops moving, so /sd shows
                                 * what the computer just saved */
    uint32_t block_size;
    uint32_t block_count;
} msc_lun_t;

static msc_lun_t luns[LUN_COUNT];
static sdmmc_card_t sd_card;
static bool sd_host_up;
/* The card is driven by THIS side while it is shared, and the VM reads
 * it through c_usb.sd_bdev() (below) so /sd stays mounted read-only
 * (CircuitPython's bargain): the USB task's read10/write10 and the VM's
 * readblocks go through one mutex, and the VM's copy goes through a
 * DMA-capable bounce buffer, since a Python buffer may be anywhere. */
static SemaphoreHandle_t sd_lock;
#define SD_BOUNCE_SECTORS 8
static uint8_t *sd_bounce;

/* The card: init the host and the card on the way up (the rail
 * is Python's, c_sd.power), deinit on the way down. Slot 0 at the board's width,
 * the same slot python/sd.py mounts; 20 MHz, the sdmmc default and a
 * rung sd.py already falls back to, since a share is not a benchmark.
 *
 * THE SLOT, NEVER THE HOST. The P4's one SDMMC controller has two slots
 * and the OTHER one is the radio: the ESP32-C6 hangs off slot 1 over
 * SDIO (esp_hosted, sdkconfig.wifi), so sdmmc_host_init() answers "already
 * initialized, skipping" and sdmmc_host_deinit() takes the WHOLE
 * controller down -- the hosted transport loses its link and RESTARTS
 * THE CHIP, with no panic and nothing printed, a SW_CPU_RESET out of a
 * clear sky. Found by bisecting the share path a call at a time over
 * the gadget's own CDC port. sdmmc_host_deinit_slot() drops slot 0 and
 * leaves the host to the slot still using it, which is also what
 * MicroPython's machine.SDCard does (SDMMC_HOST_FLAG_DEINIT_ARG). */
static bool msc_sd_set(bool on)
{
    msc_lun_t *l = &luns[LUN_SD];
    if (!sd_lock)
        sd_lock = xSemaphoreCreateMutex();
    if (!on) {
        /* The medium goes first, so a SCSI command arriving from now
         * on is answered "not present"; then the slot comes down UNDER
         * THE LOCK, so a read10 the USB task is inside finishes before
         * the controller it is using is torn out from under it. That
         * order was a silent SW_CPU_RESET the other way round: unshare
         * typed while the Mac was still reading the card (Spotlight,
         * a Finder window) tore the slot down mid-transfer, and the
         * controller it shares with the radio's SDIO took the hosted
         * link with it. The eject path never hit it because the host
         * had stopped reading before it let go. */
        l->present = false;
        l->ejected = false;
        xSemaphoreTake(sd_lock, portMAX_DELAY);
        if (sd_host_up) {
            sdmmc_host_deinit_slot(SDMMC_HOST_SLOT_0);
            sd_host_up = false;
        }
        xSemaphoreGive(sd_lock);
        return true;
    }
    if (!sd_host_up) {
        sdmmc_host_t host = SDMMC_HOST_DEFAULT();
        host.slot = SDMMC_HOST_SLOT_0;
        host.max_freq_khz = SDMMC_FREQ_DEFAULT;
        sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
        slot.width = BOARD_SD_WIDTH;
        if (sdmmc_host_init() != ESP_OK)      /* OK when the radio has it up */
            return false;
        if (sdmmc_host_init_slot(SDMMC_HOST_SLOT_0, &slot) != ESP_OK)
            return false;
        sd_host_up = true;
        if (sdmmc_card_init(&host, &sd_card) != ESP_OK) {
            sdmmc_host_deinit_slot(SDMMC_HOST_SLOT_0);
            sd_host_up = false;
            return false;
        }
        /* after card init, which is what sets them to 3: see c_sd.drive */
        for (int pin = 39; pin <= 44; pin++)
            gpio_set_drive_capability(pin, (gpio_drive_cap_t)BOARD_SD_DRIVE);
    }
    l->block_size = sd_card.csd.sector_size;
    l->block_count = sd_card.csd.capacity;
    l->ejected = false;
    l->present = true;
    return true;
}

uint8_t tud_msc_get_maxlun_cb(void)
{
    return LUN_COUNT;
}

void tud_msc_inquiry_cb(uint8_t lun, uint8_t vendor_id[8], uint8_t product_id[16],
                        uint8_t product_rev[4])
{
    memcpy(vendor_id, "Tulip   ", 8);
    (void)lun;
    memcpy(product_id, "Tulip 2 SD card ", 16);
    memcpy(product_rev, "1.0 ", 4);
}

bool tud_msc_test_unit_ready_cb(uint8_t lun)
{
    if (lun < LUN_COUNT && luns[lun].present)
        return true;
    /* NOT READY, MEDIUM NOT PRESENT: an empty card reader, which every
     * host understands and none complains about */
    tud_msc_set_sense(lun, SCSI_SENSE_NOT_READY, 0x3A, 0x00);
    return false;
}

void tud_msc_capacity_cb(uint8_t lun, uint32_t *block_count, uint16_t *block_size)
{
    if (lun < LUN_COUNT && luns[lun].present) {
        *block_count = luns[lun].block_count;
        *block_size = (uint16_t)luns[lun].block_size;
    } else {
        *block_count = 0;
        *block_size = 512;
    }
}

bool tud_msc_is_writable_cb(uint8_t lun)
{
    return lun < LUN_COUNT && luns[lun].present;
}

/* The host's eject: the medium goes away for the host and the latch
 * goes up for Python, which remounts. */
bool tud_msc_start_stop_cb(uint8_t lun, uint8_t power_condition, bool start,
                           bool load_eject)
{
    (void)power_condition;
    if (lun < LUN_COUNT && load_eject && !start && luns[lun].present) {
        luns[lun].present = false;
        luns[lun].ejected = true;
    }
    return true;
}

int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset, void *buffer,
                          uint32_t bufsize)
{
    if (lun >= LUN_COUNT || !luns[lun].present)
        return -1;
    msc_lun_t *l = &luns[lun];
    if (lba >= l->block_count)
        return -1;
    /* eight 512-byte sectors to a 4 KiB buffer; offset is always 0
     * because the buffer is a multiple of the block */
    if (offset || (bufsize % l->block_size))
        return -1;
    if (sd_lock) xSemaphoreTake(sd_lock, portMAX_DELAY);
    esp_err_t err = (l->present && sd_host_up)
        ? sdmmc_read_sectors(&sd_card, buffer, lba, bufsize / l->block_size)
        : ESP_ERR_INVALID_STATE;
    if (sd_lock) xSemaphoreGive(sd_lock);
    if (err != ESP_OK)
        return -1;
    S.msc_reads += bufsize / l->block_size;
    return (int32_t)bufsize;
}

int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset, uint8_t *buffer,
                           uint32_t bufsize)
{
    if (lun >= LUN_COUNT || !luns[lun].present)
        return -1;
    msc_lun_t *l = &luns[lun];
    if (lba >= l->block_count)
        return -1;
    if (offset || (bufsize % l->block_size))
        return -1;
    if (sd_lock) xSemaphoreTake(sd_lock, portMAX_DELAY);
    esp_err_t err = (l->present && sd_host_up)
        ? sdmmc_write_sectors(&sd_card, buffer, lba, bufsize / l->block_size)
        : ESP_ERR_INVALID_STATE;
    if (sd_lock) xSemaphoreGive(sd_lock);
    if (err != ESP_OK)
        return -1;
    S.msc_writes += bufsize / l->block_size;
    l->writes += bufsize / l->block_size;
    return (int32_t)bufsize;
}

/* Anything past the SCSI set tinyusb handles itself is refused. */
int32_t tud_msc_scsi_cb(uint8_t lun, uint8_t const scsi_cmd[16], void *buffer,
                        uint16_t bufsize)
{
    (void)lun;
    (void)buffer;
    (void)bufsize;
    tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x20, 0x00);
    (void)scsi_cmd;
    return -1;
}

/* The cable came out with the card shared: the host is gone, so hand
 * it back -- an unmounted card nobody is reading is the worst of both
 * worlds. */
void tud_umount_cb(void)
{
    for (int i = 0; i < LUN_COUNT; i++) {
        if (luns[i].present) {
            luns[i].present = false;
            luns[i].ejected = true;
        }
    }
}
#endif /* TULIP_USB_MSC */

/* ------------------------------------------------------------------ */
/* UVC: the screen as a camera (an experiment)                        */

#if TULIP_USB_UVC
/* The frame is the compose buffer, read WHILE surfer may be drawing the
 * next one into it -- a torn frame now and then is the price of asking
 * nothing of the compose thread. The encoder is the P4's own JPEG
 * block: RGB565 in, 4:2:2 out (4:2:0 wants a height that is a multiple
 * of 16, and 600 is not), a few milliseconds a frame, DMA both ways, so
 * the input has to be cache-line aligned -- a scan buffer is -- and the
 * output buffer has to come from the driver's own allocator. It runs
 * on THIS task, which blocks in the encoder for those milliseconds and
 * is what every other class's callback waits behind while a stream is
 * up; the audio FIFOs are deeper than that, MIDI and CDC do not care.
 *
 * WHEN THE PICTURE IS TAKEN IS THE WHOLE TRICK, and the first cut got
 * it wrong: encoding from the USB task at whatever moment the last
 * frame finished sending read the compose buffer while surfer was
 * drawing the next frame into it and its DMA2D forward-copies were in
 * flight -- black bands and tears in QuickTime -- and preempted
 * MicroPython for every encode, which took parallax from 30 fps to 20.
 * So the grab is driven from tulip.py's host tick, RIGHT AFTER
 * surfer.tick() returns: present has flipped the newest frame to the
 * glass and copied it forward synchronously, and nothing draws into the
 * buffer again until the next compose. That window is the Python part
 * of the frame, milliseconds wide, and an encode fits in it. The cost
 * is then explicit and on the frame loop's own account, once per frame
 * the wire can take (the last one has to have gone). */
static jpeg_encoder_handle_t uvc_enc;
static volatile uint32_t uvc_quality = UVC_QUALITY;
static uint8_t *uvc_out;
static size_t uvc_out_sz;
/* THE WINDOW GOES THROUGH A STAGING COPY. The encoder wants width x
 * height of contiguous RGB565 with no stride, and a rectangle cut out
 * of the framebuffer has the screen's stride -- so each frame the
 * window's rows are copied into a buffer of its own size (320x240 is
 * 150 KB, a fraction of a millisecond) and that is what is encoded.
 * The copy also freezes the window at one instant. The encoder syncs
 * its input from cache itself (jpeg_encoder_process does the C2M
 * msync), so plain memcpy is enough. Sized for the window at start()
 * and reallocated when the size changes. */
static uint8_t *uvc_stage;
static size_t uvc_stage_sz;
static volatile bool uvc_on;
static volatile bool uvc_in_flight;     /* a frame handed to the driver, not yet sent */
/* THE SHUTTER IS PACED, because the wire is faster than the tick. A
 * 1024x600 frame at quality 75 measured 53 KB on average and 7.6 ms to
 * encode; at 4 MB/s that is 13 ms on the wire, under one 60 Hz tick,
 * so an unpaced shutter fired on nearly every frame and the encode was
 * 45% of every frame's budget -- parallax fell from 30 fps to 20. So
 * a frame goes only when the host's negotiated interval has elapsed
 * (30 fps: 7.6 ms in every 33), and c_usb.video_rate() can hold it
 * lower still: at 15 fps the camera costs the frame loop 11%. */
static uint32_t uvc_interval_us = 1000000 / UVC_FPS;   /* what the host asked */
static uint32_t uvc_cap_us;                             /* video_rate(): 0 = the host's */
/* WHEN THE NEXT FRAME IS DUE, and it advances by the interval rather
 * than from the moment a frame went. The shutter is the 60 Hz tick, so
 * "at least 33.3 ms since the last" is only ever satisfied on the THIRD
 * tick (49.5 ms) -- measured: a host asking 30 fps got 20. Owing the
 * next frame at due + gap makes the gaps alternate 2 and 3 ticks and
 * the average the rate asked for; a stall longer than a gap re-anchors
 * rather than banking a burst. */
static int64_t uvc_due_us;

/* THE ENGINE IS MADE AT BOOT AND KEPT, from usb_gadget_init(). It wants
 * under a kilobyte of INTERNAL RAM, and a Tulip that has been running a
 * few apps has none: small mallocs go there first and spill to PSRAM
 * without anybody noticing, and the pool IDF reserves for DMA does not
 * count, because the JPEG driver asks for MALLOC_CAP_DEFAULT as well and
 * that pool is not. Made on the first frame, it failed with NO_MEM on
 * every frame and the computer saw a black camera (Elecrow, 2026-12-23:
 * 4 bytes free). The 512 KB output buffer is PSRAM and still waits for
 * somebody to use the camera. */
static bool uvc_engine_up(void)
{
    if (uvc_enc != NULL)
        return true;
    jpeg_encode_engine_cfg_t eng = {.intr_priority = 0, .timeout_ms = 200};
    esp_err_t err = jpeg_new_encoder_engine(&eng, &uvc_enc);
    if (err != ESP_OK) {
        uvc_enc = NULL;
        S.uvc_err = (uint32_t)err;
        return false;
    }
    return true;
}

static bool uvc_encoder_up(void)
{
    if (!uvc_engine_up())
        return false;
    if (uvc_out == NULL) {
        jpeg_encode_memory_alloc_cfg_t mem = {.buffer_direction = JPEG_ENC_ALLOC_OUTPUT_BUFFER};
        uvc_out = jpeg_alloc_encoder_mem(UVC_MAX_FRAME, &mem, &uvc_out_sz);
        if (uvc_out == NULL) {
            S.uvc_err = ESP_ERR_NO_MEM;
            return false;
        }
    }
    return true;
}

/* One frame: photograph the screen, encode, hand it to the driver.
 * Called from c_usb.video_tick() on the MicroPython task (see above);
 * returns at once when nothing is streaming or the last frame has not
 * gone yet. */
static void uvc_push(void)
{
    if (!uvc_on || uvc_in_flight || !tud_video_n_streaming(0, 0))
        return;
    int64_t now = esp_timer_get_time();
    uint32_t gap = uvc_cap_us > uvc_interval_us ? uvc_cap_us : uvc_interval_us;
    if (now < uvc_due_us)
        return;
    uvc_due_us = (now - uvc_due_us > (int64_t)gap) ? now + gap : uvc_due_us + gap;
    int32_t stride = 0;
    int fw = 0, fh = 0;
    const uint8_t *fb = tulip_p4_fb(&stride, &fw, &fh);
    if (fb == NULL || uvc_w > fw || uvc_h > fh) {
        S.uvc_fail++;
        return;
    }
    if (!uvc_encoder_up()) {
        S.uvc_fail++;
        return;
    }
    /* the window, clamped onto the screen (video_window() may move it
     * live and is not told the screen's size) */
    int x = uvc_x, y = uvc_y;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x + uvc_w > fw) x = fw - uvc_w;
    if (y + uvc_h > fh) y = fh - uvc_h;
    const uint8_t *src = fb;
    size_t need = (size_t)uvc_w * uvc_h * 2;
    if (!(x == 0 && y == 0 && uvc_w == fw && stride == fw * 2)) {
        if (uvc_stage_sz < need) {
            free(uvc_stage);
            uvc_stage = heap_caps_malloc(need, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
            uvc_stage_sz = uvc_stage ? need : 0;
            if (!uvc_stage) {
                S.uvc_fail++;
                return;
            }
        }
        size_t row = (size_t)uvc_w * 2;
        for (int r = 0; r < uvc_h; r++)
            memcpy(uvc_stage + r * row, fb + (size_t)(y + r) * stride + (size_t)x * 2, row);
        src = uvc_stage;
    }
    jpeg_encode_cfg_t cfg = {
        .src_type = JPEG_ENCODE_IN_FORMAT_RGB565,
        .sub_sample = JPEG_DOWN_SAMPLING_YUV422,
        .image_quality = uvc_quality,
        .width = (uint32_t)uvc_w,
        .height = (uint32_t)uvc_h,
    };
    uint32_t n = 0;
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = jpeg_encoder_process(uvc_enc, &cfg, src, (uint32_t)need,
                                         uvc_out, (uint32_t)uvc_out_sz, &n);
    S.uvc_encode_us = (uint32_t)(esp_timer_get_time() - t0);
    if (err != ESP_OK || n == 0) {
        S.uvc_err = (uint32_t)err;
        S.uvc_fail++;
        return;
    }
    if (tud_video_n_frame_xfer(0, 0, uvc_out, n)) {
        uvc_in_flight = true;
        S.uvc_frames++;
        S.uvc_bytes += n;
    } else {
        S.uvc_fail++;
    }
}

/* The host settled on a format (ours is the only one). NOT the place to
 * push the first frame: the driver marks the stream committed only
 * after this returns, and refuses a frame before that. The task loop
 * pushes, this only says yes. */
int tud_video_commit_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx,
                        video_probe_and_commit_control_t const *parameters)
{
    (void)ctl_idx;
    (void)stm_idx;
    /* dwFrameInterval is in 100 ns units; 0 would mean "as fast as you
     * like", which is the mistake above, so it falls back to the default */
    uvc_interval_us = parameters->dwFrameInterval ? parameters->dwFrameInterval / 10
                                                   : 1000000 / uvc_fps_adv;
    uvc_on = true;
    uvc_in_flight = false;
    return VIDEO_ERROR_NONE;
}

void tud_video_frame_xfer_complete_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx)
{
    (void)ctl_idx;
    (void)stm_idx;
    uvc_in_flight = false;            /* the tick takes the next one */
}

int tud_video_power_mode_cb(uint_fast8_t ctl_idx, uint8_t power_mod)
{
    (void)ctl_idx;
    (void)power_mod;
    return VIDEO_ERROR_NONE;
}
#endif /* TULIP_USB_UVC */

/* ------------------------------------------------------------------ */
/* the task, and bring-up                                             */

/* THE CEILING IS FOR AUDIO OVER USB, AND FOR NOTHING ELSE. A capture or
 * playback stream needs its packet armed every millisecond, so while one
 * is open this task sits above AMY's render (usb_gadget_init says why).
 * With neither open the only heavy traffic is the camera, a packet every
 * 125 us for as long as a frame takes, and above the render that is
 * crackle on the analog output: 51 of 750 blocks a second lost with the
 * whole screen shared at 15 fps. A camera packet that goes out a little
 * late costs nothing, so then the render comes first. */
#define GADGET_PRIO_AUDIO (ESP_TASK_PRIO_MAX - 1)
#define GADGET_PRIO_IDLE  (ESP_TASK_PRIO_MAX - 5)
static void gadget_rank(void)
{
    static UBaseType_t rank = GADGET_PRIO_AUDIO;    /* as created */
    UBaseType_t want = GADGET_PRIO_IDLE;
#if TULIP_USB_AUDIO
    if (cap_on || play_on)
        want = GADGET_PRIO_AUDIO;
#endif
    if (want != rank) {
        rank = want;
        vTaskPrioritySet(NULL, want);
    }
}

static void gadget_task(void *arg)
{
    (void)arg;
    /* The device side of the P4's USB is the UTMI PHY and High Speed
     * -- IDF's usb_phy forces UTMI for a device on this chip whatever
     * is asked, and the host on the other controller holds the FSLS
     * PHY, a separate context. */
    usb_phy_config_t phy = {
        .controller = USB_PHY_CTRL_OTG,
        .target = USB_PHY_TARGET_UTMI,
        .otg_mode = USB_OTG_MODE_DEVICE,
        .otg_speed = USB_PHY_SPEED_HIGH,
    };
    if (usb_new_phy(&phy, &phy_hdl) != ESP_OK) {
        ESP_LOGE(TAG, "usb device PHY init failed; no gadget");
        vTaskDelete(NULL);
        return;
    }
    const tusb_rhport_init_t rh = {.role = TUSB_ROLE_DEVICE, .speed = TUSB_SPEED_HIGH};
    if (!tusb_init(TUD_OPT_RHPORT, &rh)) {
        ESP_LOGE(TAG, "tinyusb device init failed; no gadget");
        vTaskDelete(NULL);
        return;
    }
#if TULIP_USB_CDC
    /* keep what was printed before a terminal opened the port? No: a
     * machine that has been up for an hour would greet the terminal
     * with the last 2 KB of an hour ago. Overwrite when nobody reads. */
    tud_cdc_configure_t cfg = {
        .rx_persistent = 0,
        .tx_persistent = 0,
        .tx_overwritabe_if_not_connected = 1,
    };
    tud_cdc_configure(&cfg);
#endif
    ESP_LOGI(TAG, "USB gadget up (HS, rhport %d)", TUD_OPT_RHPORT);
    for (;;) {
        /* the stack's events, then the one thing an event does not
         * cover: CDC bytes left behind when the stdin ring was full */
        tud_task_ext(10, false);
        gadget_rank();
#if TULIP_USB_CDC
        cdc_pump();
        cdc_tx_watch();
#endif
#if TULIP_USB_MIDI
        midi_out_pump();
#endif
#if TULIP_USB_AUDIO
        cap_watch();
#endif
    }
}

static bool port_up;      /* the panel and the port are initialised */
static bool started;      /* the task and the stack are running */

void usb_gadget_init(void)
{
    /* Nothing starts here any more: which classes to offer is a
     * preference, and prefs are read by Python after this runs. tulip.py
     * calls c_usb.start() the moment it has them. The camera's encoder
     * is the exception, for the memory (uvc_engine_up). */
#ifdef CFG_TUSB_DEBUG_PRINTF
    tlog = tulip_ext_calloc(TLOG_N);
#endif
#if TULIP_USB_UVC
    uvc_engine_up();
#endif
    port_up = true;
}

/* Offer THIS set. First time: build the descriptor and start the stack.
 * Later: drop off the bus, rebuild, come back -- the host re-enumerates
 * and every class driver is reset by the bus reset on the way (the
 * DWC2 port frees its endpoint slots on exactly that event, and on no
 * other, which is why a re-enumeration and not a re-open). */
static bool usb_gadget_start(const gadget_cfg_t *cfg)
{
    if (!port_up)
        return false;
    bool any = cfg->cdc || cfg->midi || cfg->audio_out || cfg->audio_in
               || cfg->msc || cfg->uvc;
    if (started) {
        tud_disconnect();
        vTaskDelay(pdMS_TO_TICKS(200));
    }
    G = *cfg;
#if TULIP_USB_AUDIO
    cap_on = play_on = false;
#endif
#if TULIP_USB_UVC
    uvc_on = false;
    uvc_in_flight = false;
    if (!cfg->uvc) {
        /* the camera is off: give back its 512 KB and the window. We are
         * off the bus here, so nothing is still being sent from them */
        free(uvc_out);
        uvc_out = NULL;
        free(uvc_stage);
        uvc_stage = NULL;
        uvc_stage_sz = 0;
    }
#endif
#if TULIP_USB_CDC
    cdc_dtr = false;
#endif
    build_desc();
    if (!any) {
        /* everything off: stay off the bus (a device with no interfaces
         * is a host complaint, not a quiet port) */
        return true;
    }
    if (!started) {
        started = true;
        /* The MicroPython core, above its task (ESP_TASK_PRIO_MIN + 1)
         * and the USB host pump (5), well under AMY's render and fill
         * tasks. */
        /* CORE 0, and not the MicroPython core, FOR THE AUDIO. Every
         * isochronous IN packet is ARMED from this task (tinyusb loads
         * the next packet from the tx-done callback, task level), once a
         * millisecond while capture is open, and a packet armed after
         * its token has passed is a millisecond the host never gets --
         * with no counter anywhere on this side. amy's fill task sits on
         * core 1 at ESP_TASK_PRIO_MAX - 1, the ceiling, so nothing on
         * that core can preempt its render-half-plus-mix, which under a
         * chord and a repainting screen runs past a millisecond at a
         * stretch (measured 2026-09-15: packet loads 2.1 ms apart and
         * single packets missing at the host). Core 0 carries only the
         * render HALF, so its uninterrupted stretches are shorter; it is
         * a smaller hole, not none -- cap_gaps_2ms in stats() is the
         * count of loads late enough to have cost a packet. */
        /* ...AND AT THE CEILING, ABOVE AMY'S RENDER. Core 0 alone did
         * not do it: amy's render task there is at the same top
         * priority as its fill task on core 1, and at 16 DX7 voices the
         * loads went late 4,123 times in 17 s with a third of the
         * capture dropped. The pump's own work is microseconds an
         * event -- a packet's memcpy, a FIFO index, one DWC2 register
         * write -- so above the render costs the render nothing it can
         * hear; what it buys is a packet on every token. The MSC and
         * CDC callbacks ride the same task: a card transfer BLOCKS on
         * its DMA rather than spinning. amy's tasks are set one below in
         * micropython.cmake (AMY_*_TASK_PRIORITY), which is what makes
         * the ceiling free to take. */
        xTaskCreatePinnedToCore(gadget_task, "tulip_usbd", 6144, NULL,
                                GADGET_PRIO_AUDIO, NULL, 0);
    } else {
        tud_connect();
    }
    return true;
}

void usb_gadget_amy_up(void)
{
    static bool hooked;
    if (hooked)
        return;
    hooked = true;
#if TULIP_USB_MIDI
    midi_out_prev = amy_global.config.amy_external_midi_output_hook;
    amy_global.config.amy_external_midi_output_hook = midi_out_hook;
#endif
#if TULIP_USB_AUDIO
    block_done_prev = amy_global.config.amy_external_block_done_hook;
    amy_global.config.amy_external_block_done_hook = block_done_hook;
    /* the host's audio is the INPUT only where the board has no ADC to
     * be one; with one, the I2S read owns amy's input block */
    play_to_input = !amy_global.config.features.audio_in;
    bus_post_prev = amy_global.config.amy_external_bus_postprocess_hook;
    amy_global.config.amy_external_bus_postprocess_hook = bus_post_hook;
#endif
    amy_up = true;
}

#else /* !TULIP_USB_GADGET: USB=none */

void usb_gadget_init(void) {}
void usb_gadget_amy_up(void) {}

#endif /* TULIP_USB_GADGET */

/* c_usb.start()'s default below is spelled on every build, the gadget
 * built out (USB=none, the Tab5) included */
#ifndef UVC_QUALITY_DEFAULT
#define UVC_QUALITY_DEFAULT 75
#endif

/* ------------------------------------------------------------------ */
/* c_usb: what Python can ask                                         */

/* c_usb.classes() -> the classes this build offers, e.g. ("cdc", "midi",
 * "audio"); () on a USB=none build. */
static mp_obj_t c_usb_classes(void)
{
    mp_obj_t items[5] = {0};    /* a USB=none build fills none of them */
    size_t n = 0;
#if TULIP_USB_CDC
    items[n++] = MP_OBJ_NEW_QSTR(MP_QSTR_cdc);
#endif
#if TULIP_USB_MIDI
    items[n++] = MP_OBJ_NEW_QSTR(MP_QSTR_midi);
#endif
#if TULIP_USB_AUDIO
    items[n++] = MP_OBJ_NEW_QSTR(MP_QSTR_audio);
#endif
#if TULIP_USB_MSC
    items[n++] = MP_OBJ_NEW_QSTR(MP_QSTR_msc);
#endif
#if TULIP_USB_UVC
    items[n++] = MP_OBJ_NEW_QSTR(MP_QSTR_uvc);
#endif
    return mp_obj_new_tuple(n, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_classes_obj, c_usb_classes);

/* c_usb.cdc() -> the stream os.dupterm() takes, or None without CDC. */
static mp_obj_t c_usb_cdc(void)
{
#if TULIP_USB_CDC
    if (G.cdc)
        return MP_OBJ_FROM_PTR(&cdc_singleton);
#endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_cdc_obj, c_usb_cdc);

/* c_usb.status() -> a dict: is a host there (mounted), at what speed,
 * has a terminal opened the serial port (cdc), is the MIDI interface
 * bound (midi), and which audio streams the host has open (capture,
 * playback). Every field is there on every build, False where the
 * class is not, so a caller need not know what was compiled. */
/* c_usb.audio_monitor([on]) -> (monitor, usb_input): whether the
 * host's playback is added straight into the mix, and whether it is
 * being written into amy's input block (a board with no ADC). With an
 * argument, sets the monitor, which is off at boot -- an app that has
 * taken the input turns it off while it is up and restores it as it
 * leaves. */
static mp_obj_t c_usb_audio_monitor(size_t n_args, const mp_obj_t *args)
{
#if TULIP_USB_AUDIO
    if (n_args > 0)
        play_monitor = mp_obj_is_true(args[0]);
    mp_obj_t t[2] = {mp_obj_new_bool(play_monitor), mp_obj_new_bool(play_to_input)};
#else
    (void)args; (void)n_args;
    mp_obj_t t[2] = {mp_const_false, mp_const_false};
#endif
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_usb_audio_monitor_obj, 0, 1, c_usb_audio_monitor);

static mp_obj_t c_usb_status(void)
{
    mp_obj_t d = mp_obj_new_dict(0);
#if TULIP_USB_GADGET
    bool mounted = tud_mounted();
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_mounted), mp_obj_new_bool(mounted));
    mp_obj_t speed = mp_const_none;
    if (mounted)
        speed = MP_OBJ_NEW_QSTR(tud_speed_get() == TUSB_SPEED_HIGH ? MP_QSTR_high
                                                                   : MP_QSTR_full);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_speed), speed);
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_mounted), mp_const_false);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_speed), mp_const_none);
#endif
#if TULIP_USB_CDC
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_cdc),
                      mp_obj_new_bool(cdc_dtr && tud_cdc_connected()));
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_cdc), mp_const_false);
#endif
#if TULIP_USB_MIDI
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_midi), mp_obj_new_bool(tud_midi_mounted()));
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_midi), mp_const_false);
#endif
#if TULIP_USB_UVC
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_video),
                      mp_obj_new_bool(uvc_on && tud_video_n_streaming(0, 0)));
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_video), mp_const_false);
#endif
#if TULIP_USB_AUDIO
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_capture), mp_obj_new_bool(cap_on));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_playback), mp_obj_new_bool(play_on));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_usb_input), mp_obj_new_bool(play_to_input));
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_capture), mp_const_false);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_playback), mp_const_false);
#endif
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_status_obj, c_usb_status);

/* c_usb.stats() -> counters since boot, a dict. What is worth knowing
 * about a stream is what it DROPPED: cap_dropped is int16s AMY produced
 * that the host was not taking fast enough to carry (a host clock slow
 * enough that flow control ran out of room, or a stream left open by a
 * host that stopped reading), play_underruns is AMY blocks that found
 * no host audio waiting. */
static mp_obj_t c_usb_stats(void)
{
    mp_obj_t d = mp_obj_new_dict(0);
#if TULIP_USB_GADGET
    #define STAT(name) mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_##name), \
                                         mp_obj_new_int_from_uint(S.name))
    STAT(cdc_rx); STAT(cdc_rx_dropped); STAT(cdc_tx); STAT(cdc_tx_refused); STAT(cdc_tx_unwedged);
    STAT(cdc_tx_remasked); STAT(midi_out_dropped);
    STAT(midi_in); STAT(midi_in_sysex_dropped); STAT(midi_out);
    STAT(cap_blocks); STAT(cap_dropped); STAT(play_blocks); STAT(play_underruns);
    STAT(cap_over); STAT(cap_empty); STAT(cap_gaps_2ms); STAT(cap_reframed);
    /* the two high-water marks are SINCE THE LAST READ, so a reader
     * watching a window sees that window and not the boot's worst */
    STAT(cap_level_max); STAT(cap_gap_max_us); STAT(play_peak); STAT(play_over);
    S.cap_level_max = 0;
    S.cap_gap_max_us = 0;
    S.play_peak = 0;
    STAT(msc_reads); STAT(msc_writes);
    STAT(uvc_frames); STAT(uvc_bytes); STAT(uvc_encode_us); STAT(uvc_fail); STAT(uvc_err);
    #undef STAT
#if TULIP_USB_AUDIO
    /* ...and what the HOST set on the two feature units, because a quiet
     * capture reads as a gain bug until you know the Mac's input slider
     * is a volume request on this very control. 1/256 dB, 0 is unity. */
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_cap_vol), MP_OBJ_NEW_SMALL_INT(cap.vol));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_cap_mute), mp_obj_new_bool(cap.mute));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_play_vol), MP_OBJ_NEW_SMALL_INT(play.vol));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_play_mute), mp_obj_new_bool(play.mute));
#endif
#endif
    /* ...and the HOST port's MIDI, which is the other USB connector but
     * the same question: is anything getting through */
    {
        uint32_t hin, hsx, hout, hdrop;
        usb_input_midi_stats(&hin, &hsx, &hout, &hdrop);
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_midi_in), mp_obj_new_int_from_uint(hin));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_midi_in_sysex_dropped), mp_obj_new_int_from_uint(hsx));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_midi_out), mp_obj_new_int_from_uint(hout));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_midi_out_dropped), mp_obj_new_int_from_uint(hdrop));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_hub_recoveries), mp_obj_new_int_from_uint(usb_input_hub_recoveries()));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_hub_power_fails), mp_obj_new_int_from_uint(usb_input_hub_power_fails()));
        static char dbg[1024];
        int dn = usb_input_debug(dbg, sizeof dbg);
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_debug), mp_obj_new_str(dbg, dn));
    }
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_stats_obj, c_usb_stats);

/* c_usb.msc(on) -> True if the card is now as asked. THE FILESYSTEM
 * IS PYTHON'S TO UNMOUNT FIRST (python/usbdisk.py does), and the rail
 * Python's to have powered; this side only turns the medium on for the
 * host, bringing the card up under the sdmmc driver on the way. False
 * for a card that is not there, or a build with no MSC. */
static mp_obj_t c_usb_msc(mp_obj_t on_in)
{
#if TULIP_USB_MSC
    return mp_obj_new_bool(msc_sd_set(mp_obj_is_true(on_in)));
#else
    (void)on_in;
    return mp_const_false;
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_usb_msc_obj, c_usb_msc);

/* c_usb.msc_state() -> (shared, ejected, blocks, block_size, writes)
 * for the card; () with no MSC. `ejected` is a LATCH --
 * the host (or the cable) let the volume go and Python has not mounted
 * it back yet -- and reading it here clears it, so usbdisk.poll() sees
 * each eject exactly once. `writes` counts the blocks the host has
 * written and only ever grows; usbdisk watches it settle. */
static mp_obj_t c_usb_msc_state(void)
{
#if TULIP_USB_MSC
    msc_lun_t *l = &luns[LUN_SD];
    bool ej = l->ejected;
    l->ejected = false;
    mp_obj_t t[5] = {mp_obj_new_bool(l->present), mp_obj_new_bool(ej),
                     mp_obj_new_int_from_uint(l->block_count),
                     mp_obj_new_int_from_uint(l->block_size),
                     mp_obj_new_int_from_uint(l->writes)};
    return mp_obj_new_tuple(5, t);
#else
    return mp_obj_new_tuple(0, NULL);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_msc_state_obj, c_usb_msc_state);

#if TULIP_USB_MSC
/* c_usb.sd_bdev() -> a READ-ONLY block device over the card the gadget
 * holds while it is shared: readblocks(n, buf[, off]) / ioctl, the
 * shape vfs.VfsFat wants, so usbdisk can keep /sd mounted here while
 * the computer writes it. writeblocks raises EROFS -- the computer is
 * the one writer -- and a read with the card not shared is ENODEV. */
typedef struct { mp_obj_base_t base; } sdblocks_obj_t;

static mp_obj_t sdblocks_readblocks(size_t n_args, const mp_obj_t *args)
{
    msc_lun_t *l = &luns[LUN_SD];
    if (!l->present || !sd_lock)
        mp_raise_OSError(MP_ENODEV);
    if (!sd_bounce) {
        sd_bounce = heap_caps_aligned_alloc(64, SD_BOUNCE_SECTORS * 512,
                                            MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
        if (!sd_bounce)
            mp_raise_OSError(MP_ENOMEM);
    }
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[2], &b, MP_BUFFER_WRITE);
    uint32_t bs = l->block_size;
    uint64_t start = (uint64_t)mp_obj_get_int(args[1]) * bs
                     + (n_args > 3 ? (uint32_t)mp_obj_get_int(args[3]) : 0);
    uint8_t *dst = b.buf;
    size_t len = b.len;
    esp_err_t err = ESP_OK;
    xSemaphoreTake(sd_lock, portMAX_DELAY);
    if (!l->present || !sd_host_up)
        err = ESP_ERR_INVALID_STATE;
    while (len && err == ESP_OK) {
        uint32_t sec = (uint32_t)(start / bs), in = (uint32_t)(start % bs);
        uint32_t n = SD_BOUNCE_SECTORS;
        if (sec >= l->block_count) { err = ESP_ERR_INVALID_ARG; break; }
        if (sec + n > l->block_count) n = l->block_count - sec;
        err = sdmmc_read_sectors(&sd_card, sd_bounce, sec, n);
        if (err != ESP_OK) break;
        size_t avail = n * bs - in, take = len < avail ? len : avail;
        memcpy(dst, sd_bounce + in, take);
        dst += take; start += take; len -= take;
    }
    xSemaphoreGive(sd_lock);
    if (err != ESP_OK)
        mp_raise_OSError(MP_EIO);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(sdblocks_readblocks_obj, 3, 4, sdblocks_readblocks);

static mp_obj_t sdblocks_writeblocks(size_t n_args, const mp_obj_t *args)
{
    (void)n_args; (void)args;
    mp_raise_OSError(MP_EROFS);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(sdblocks_writeblocks_obj, 3, 4, sdblocks_writeblocks);

static mp_obj_t sdblocks_ioctl(mp_obj_t self_in, mp_obj_t op_in, mp_obj_t arg_in)
{
    (void)self_in; (void)arg_in;
    msc_lun_t *l = &luns[LUN_SD];
    switch (mp_obj_get_int(op_in)) {
    case 1: case 2: case 3:                 /* init, deinit, sync: nothing owned */
        return MP_OBJ_NEW_SMALL_INT(0);
    case 4:                                 /* block count */
        return mp_obj_new_int_from_uint(l->present ? l->block_count : 0);
    case 5:                                 /* block size */
        return mp_obj_new_int_from_uint(l->block_size ? l->block_size : 512);
    default:
        return mp_const_none;
    }
}
static MP_DEFINE_CONST_FUN_OBJ_3(sdblocks_ioctl_obj, sdblocks_ioctl);

static const mp_rom_map_elem_t sdblocks_locals[] = {
    {MP_ROM_QSTR(MP_QSTR_readblocks), MP_ROM_PTR(&sdblocks_readblocks_obj)},
    {MP_ROM_QSTR(MP_QSTR_writeblocks), MP_ROM_PTR(&sdblocks_writeblocks_obj)},
    {MP_ROM_QSTR(MP_QSTR_ioctl), MP_ROM_PTR(&sdblocks_ioctl_obj)},
};
static MP_DEFINE_CONST_DICT(sdblocks_locals_dict, sdblocks_locals);
static MP_DEFINE_CONST_OBJ_TYPE(sdblocks_type, MP_QSTR_SDBlocks, MP_TYPE_FLAG_NONE,
                                locals_dict, &sdblocks_locals_dict);
static const sdblocks_obj_t sdblocks_singleton = {{&sdblocks_type}};
#endif

static mp_obj_t c_usb_sd_bdev(void)
{
#if TULIP_USB_MSC
    return MP_OBJ_FROM_PTR(&sdblocks_singleton);
#else
    mp_raise_OSError(MP_ENODEV);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_sd_bdev_obj, c_usb_sd_bdev);

/* c_usb.video_tick() -> True if a frame went out. Called by tulip.py's
 * host tick right after surfer.tick(), the one moment the compose
 * buffer is complete and idle (usb_gadget.c's UVC section). A no-op
 * without a camera or a host watching. */
static mp_obj_t c_usb_video_tick(void)
{
#if TULIP_USB_UVC
    uint32_t before = S.uvc_frames;
    uvc_push();
    return mp_obj_new_bool(S.uvc_frames != before);
#else
    return mp_const_false;
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_video_tick_obj, c_usb_video_tick);

/* c_usb.config() -> what the port offers right now, a dict: the six
 * class flags, whether the stack is up, plus the camera's quality and
 * fps ceiling. */
static mp_obj_t c_usb_config(void)
{
    mp_obj_t d = mp_obj_new_dict(0);
#define FLAG(name, v) mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_##name), mp_obj_new_bool(v))
#if TULIP_USB_GADGET
    FLAG(cdc, G.cdc); FLAG(midi, G.midi); FLAG(audio_out, G.audio_out);
    FLAG(audio_in, G.audio_in); FLAG(msc, G.msc); FLAG(video, G.uvc);
    FLAG(started, started);
#else
    FLAG(cdc, false); FLAG(midi, false); FLAG(audio_out, false);
    FLAG(audio_in, false); FLAG(msc, false); FLAG(video, false);
    FLAG(started, false);
#endif
#undef FLAG
#if TULIP_USB_UVC
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_quality), MP_OBJ_NEW_SMALL_INT(uvc_quality));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_fps),
                      MP_OBJ_NEW_SMALL_INT(uvc_cap_us ? 1000000 / uvc_cap_us : 0));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_host_fps),
                      MP_OBJ_NEW_SMALL_INT(uvc_interval_us ? 1000000 / uvc_interval_us : 0));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_x), MP_OBJ_NEW_SMALL_INT(uvc_x));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_y), MP_OBJ_NEW_SMALL_INT(uvc_y));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_w), MP_OBJ_NEW_SMALL_INT(uvc_w));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_h), MP_OBJ_NEW_SMALL_INT(uvc_h));
#else
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_quality), MP_OBJ_NEW_SMALL_INT(0));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_fps), MP_OBJ_NEW_SMALL_INT(0));
#endif
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_config_obj, c_usb_config);

/* c_usb.start(cdc=, midi=, audio_out=, audio_in=, msc=, video=, quality=,
 * fps=) -> config(). Offer this set on the port -- settings' Devices
 * tab and the prefs behind it, read by tulip.py at boot. A class the
 * build lacks is silently not offered (the build is the ceiling). msc
 * is whether the disk is OFFERED at all (the card's LUN reporting no
 * medium until `share`); off, the computer sees no drive and `share`
 * says so. Calling it again re-enumerates. */
static mp_obj_t c_usb_start(size_t n_args, const mp_obj_t *pos, mp_map_t *kw)
{
    enum { ARG_cdc, ARG_midi, ARG_audio_out, ARG_audio_in, ARG_msc, ARG_video, ARG_quality,
           ARG_fps, ARG_x, ARG_y, ARG_w, ARG_h };
    static const mp_arg_t allowed[] = {
        {MP_QSTR_cdc, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = true}},
        {MP_QSTR_midi, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = true}},
        {MP_QSTR_audio_out, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = true}},
        {MP_QSTR_audio_in, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = true}},
        {MP_QSTR_msc, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = true}},
        {MP_QSTR_video, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = false}},
        {MP_QSTR_quality, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = UVC_QUALITY_DEFAULT}},
        {MP_QSTR_fps, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 30}},
        /* the camera's window: where on the screen, and how big (the
         * size is what the host is told, so it needs the re-enumeration
         * this call is; the position may move live, video_window()) */
        {MP_QSTR_x, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 0}},
        {MP_QSTR_y, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 0}},
        {MP_QSTR_w, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 320}},
        {MP_QSTR_h, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 240}},
    };
    mp_arg_val_t a[MP_ARRAY_SIZE(allowed)];
    mp_arg_parse_all(n_args, pos, kw, MP_ARRAY_SIZE(allowed), allowed, a);
#if TULIP_USB_GADGET
    gadget_cfg_t c = {
        .cdc = TULIP_USB_CDC && a[ARG_cdc].u_bool,
        .midi = TULIP_USB_MIDI && a[ARG_midi].u_bool,
        .audio_out = TULIP_USB_AUDIO && a[ARG_audio_out].u_bool,
        .audio_in = TULIP_USB_AUDIO && a[ARG_audio_in].u_bool,
        .msc = TULIP_USB_MSC && a[ARG_msc].u_bool,
        .uvc = TULIP_USB_UVC && a[ARG_video].u_bool,
    };
#if TULIP_USB_UVC
    mp_int_t q = a[ARG_quality].u_int;
    uvc_quality = (uint32_t)(q < 1 ? 1 : q > 100 ? 100 : q);
    mp_int_t fps = a[ARG_fps].u_int;
    uvc_cap_us = fps > 0 ? (uint32_t)(1000000 / fps) : 0;
    uvc_fps_adv = fps < 1 ? UVC_FPS : fps > 60 ? 60 : (uint32_t)fps;
    /* the JPEG engine works in 16x8 blocks for 4:2:2, so the window is
     * rounded DOWN to them (a caller asking for 300 wide gets 288 and
     * is told so by config()); the screen bounds it */
    int32_t stride = 0;
    int fw = 1024, fh = 600;
    if (tulip_p4_fb(&stride, &fw, &fh) == NULL) {
        fw = 1024;
        fh = 600;
    }
    mp_int_t w = a[ARG_w].u_int & ~15, h = a[ARG_h].u_int & ~7;
    if (w < 16) w = 16;
    if (h < 8) h = 8;
    if (w > fw) w = fw & ~15;
    if (h > fh) h = fh & ~7;
    uvc_w = (int)w;
    uvc_h = (int)h;
    uvc_x = (int)a[ARG_x].u_int;
    uvc_y = (int)a[ARG_y].u_int;
#endif
    usb_gadget_start(&c);
#else
    (void)a;
#endif
    return c_usb_config();
}
static MP_DEFINE_CONST_FUN_OBJ_KW(c_usb_start_obj, 0, c_usb_start);

/* c_usb.video_quality(q=None) -> the JPEG quality, 1..100, setting it
 * when given; it takes effect on the next frame. */
static mp_obj_t c_usb_video_quality(size_t n_args, const mp_obj_t *args)
{
#if TULIP_USB_UVC
    if (n_args > 0 && args[0] != mp_const_none) {
        mp_int_t q = mp_obj_get_int(args[0]);
        uvc_quality = (uint32_t)(q < 1 ? 1 : q > 100 ? 100 : q);
    }
    return MP_OBJ_NEW_SMALL_INT(uvc_quality);
#else
    (void)n_args;
    (void)args;
    return MP_OBJ_NEW_SMALL_INT(0);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_usb_video_quality_obj, 0, 1, c_usb_video_quality);

/* c_usb.host() -> what is plugged into the HOST port (the Full-Speed
 * one, the keyboard's): a list of (kind, vid, pid, addr) tuples, kind a
 * word -- "keyboard", "mouse", "gamepad", "hid", "midi", "audio",
 * "storage", "serial", "hub", "other". The registry is usb_input.c's;
 * this is only the reading. */
static mp_obj_t c_usb_host(void)
{
    usb_input_dev_t devs[USB_INPUT_MAX_DEVS];
    int n = usb_input_devices(devs, USB_INPUT_MAX_DEVS);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    for (int i = 0; i < n; i++) {
        const char *kind = usb_input_kind_name(devs[i].kind);
        const char *note = devs[i].idle ? "idle: the host port is out of channels" : "";
        mp_obj_t t[5] = {
            mp_obj_new_str(kind, strlen(kind)),
            MP_OBJ_NEW_SMALL_INT(devs[i].vid), MP_OBJ_NEW_SMALL_INT(devs[i].pid),
            MP_OBJ_NEW_SMALL_INT(devs[i].addr),
            mp_obj_new_str(note, strlen(note)),
        };
        mp_obj_list_append(list, mp_obj_new_tuple(5, t));
    }
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_host_obj, c_usb_host);

/* c_usb.video_window(x, y) -> (x, y, w, h): move the camera's window on
 * the screen, live -- the host sees the same frame size, so no
 * re-enumeration; the size is start()'s business. Clamped to the screen
 * at the next shutter. */
static mp_obj_t c_usb_video_window(size_t n_args, const mp_obj_t *args)
{
#if TULIP_USB_UVC
    if (n_args >= 2) {
        uvc_x = (int)mp_obj_get_int(args[0]);
        uvc_y = (int)mp_obj_get_int(args[1]);
    }
    mp_obj_t t[4] = {MP_OBJ_NEW_SMALL_INT(uvc_x), MP_OBJ_NEW_SMALL_INT(uvc_y),
                     MP_OBJ_NEW_SMALL_INT(uvc_w), MP_OBJ_NEW_SMALL_INT(uvc_h)};
    return mp_obj_new_tuple(4, t);
#else
    (void)n_args;
    (void)args;
    return mp_const_none;
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_usb_video_window_obj, 0, 2, c_usb_video_window);

/* c_usb.video_rate(fps=None) -> the camera's ceiling in frames per
 * second, and sets it when given: the shutter never fires faster than
 * this whatever the host negotiated (0 = the host's rate). Read back
 * as what is in force. The lever for "the camera is costing my game". */
static mp_obj_t c_usb_video_rate(size_t n_args, const mp_obj_t *args)
{
#if TULIP_USB_UVC
    if (n_args > 0 && args[0] != mp_const_none) {
        mp_int_t fps = mp_obj_get_int(args[0]);
        uvc_cap_us = fps > 0 ? (uint32_t)(1000000 / fps) : 0;
    }
    uint32_t gap = uvc_cap_us > uvc_interval_us ? uvc_cap_us : uvc_interval_us;
    return mp_obj_new_int(gap ? (mp_int_t)(1000000 / gap) : 0);
#else
    (void)n_args;
    (void)args;
    return mp_obj_new_int(0);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_usb_video_rate_obj, 0, 1, c_usb_video_rate);

/* c_usb.log() -> what tinyusb's own debug log said since last asked, as
 * bytes; b"" on a build without the ring. */
static mp_obj_t c_usb_log(void)
{
#ifdef CFG_TUSB_DEBUG_PRINTF
    static uint32_t rd;
    if (tlog == NULL)
        return mp_const_empty_bytes;
    vstr_t v;
    vstr_init_len(&v, TLOG_N);   /* before the lock: this may collect */
    char *out = v.buf;
    portENTER_CRITICAL(&tlog_mux);
    uint32_t w = tlog_w;
    if (w - rd > TLOG_N)
        rd = w - TLOG_N;
    uint32_t n = w - rd;
    for (uint32_t i = 0; i < n; i++)
        out[i] = tlog[(rd + i) % TLOG_N];
    rd = w;
    portEXIT_CRITICAL(&tlog_mux);
    v.len = n;
    return mp_obj_new_bytes_from_vstr(&v);
#else
    return mp_obj_new_bytes((const byte *)"", 0);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_log_obj, c_usb_log);

static const mp_rom_map_elem_t c_usb_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_usb)},
    {MP_ROM_QSTR(MP_QSTR_classes), MP_ROM_PTR(&c_usb_classes_obj)},
    {MP_ROM_QSTR(MP_QSTR_cdc), MP_ROM_PTR(&c_usb_cdc_obj)},
    {MP_ROM_QSTR(MP_QSTR_status), MP_ROM_PTR(&c_usb_status_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_monitor), MP_ROM_PTR(&c_usb_audio_monitor_obj)},
    {MP_ROM_QSTR(MP_QSTR_stats), MP_ROM_PTR(&c_usb_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_msc), MP_ROM_PTR(&c_usb_msc_obj)},
    {MP_ROM_QSTR(MP_QSTR_msc_state), MP_ROM_PTR(&c_usb_msc_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_sd_bdev), MP_ROM_PTR(&c_usb_sd_bdev_obj)},
    {MP_ROM_QSTR(MP_QSTR_log), MP_ROM_PTR(&c_usb_log_obj)},
    {MP_ROM_QSTR(MP_QSTR_video_tick), MP_ROM_PTR(&c_usb_video_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_video_rate), MP_ROM_PTR(&c_usb_video_rate_obj)},
    {MP_ROM_QSTR(MP_QSTR_video_window), MP_ROM_PTR(&c_usb_video_window_obj)},
    {MP_ROM_QSTR(MP_QSTR_video_quality), MP_ROM_PTR(&c_usb_video_quality_obj)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_usb_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_config), MP_ROM_PTR(&c_usb_config_obj)},
    {MP_ROM_QSTR(MP_QSTR_host), MP_ROM_PTR(&c_usb_host_obj)},
};
static MP_DEFINE_CONST_DICT(c_usb_module_globals, c_usb_globals_table);

const mp_obj_module_t c_usb_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_usb_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_usb, c_usb_module);
