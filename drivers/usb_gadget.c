/* The USB GADGET: Tulip 5 as a DEVICE on the P4's High-Speed OTG port --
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
 *   MSC    Two LUNs, the flash drawer and the SD card, and a HANDOVER:
 *          a host and the Tulip both writing one FAT corrupts it, so a
 *          volume reports "no medium" until Python has released its own
 *          mount (usbdisk.share()), and the host EJECTING it is a latch
 *          Python reads to mount it back. The flash is read and written
 *          through esp_partition in 4 KiB sectors, which is the block
 *          size the FAT on it was made with; the card is brought up
 *          here with the sdmmc driver, since the object MicroPython's
 *          machine.SDCard holds cannot be reached from another task.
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

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"
#include "py/stream.h"
#include "py/ringbuf.h"
#include "py/mphal.h"                    /* stdin_ringbuf, mp_hal_wake_main_task */
#include "shared/runtime/interrupt_char.h"

#if TULIP_USB_GADGET

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"      /* xTaskCreatePinnedToCore */
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_private/usb_phy.h"
#include "tusb.h"
#include "amy.h"
#if TULIP_USB_MSC
#include "esp_partition.h"
#include "driver/sdmmc_host.h"
#include "sdmmc_cmd.h"
#endif

#define TAG "tulip_usbd"

/* ------------------------------------------------------------------ */
/* who we are on the bus                                              */

#define USBD_VID 0x303A     /* Espressif's, the way MicroPython's boards use it */
/* A PID per COMBINATION of interfaces, because a host caches the driver
 * it bound to a VID:PID the first time it saw one: a MIDI-less build
 * enumerating under the same number as a full one gets a stale binding
 * and an interface that does not work. MicroPython does the same. */
#define USBD_PID (0x4200 | (TULIP_USB_CDC << 0) | (TULIP_USB_MIDI << 1) \
                         | (TULIP_USB_AUDIO << 2) | (TULIP_USB_MSC << 3))

enum { STR_LANG, STR_MANUF, STR_PRODUCT, STR_SERIAL, STR_CDC, STR_MIDI,
       STR_AUDIO, STR_MSC, STR_COUNT };

/* Interface numbers: CDC first so the serial port is the first thing a
 * host lists, then MIDI (an AudioControl + a MIDIStreaming interface),
 * then the sound card (AudioControl + two AudioStreaming). Each block
 * is only there when its class is, and the ones after it move down. */
#define ITF_CDC       0
#define ITF_MIDI      (TULIP_USB_CDC ? 2 : 0)
#define ITF_AUDIO_AC  (ITF_MIDI + (TULIP_USB_MIDI ? 2 : 0))
#define ITF_AUDIO_IN  (ITF_AUDIO_AC + 1)   /* capture: Tulip -> host */
#define ITF_AUDIO_OUT (ITF_AUDIO_AC + 2)   /* playback: host -> Tulip */
#define ITF_MSC       (ITF_AUDIO_AC + (TULIP_USB_AUDIO ? 3 : 0))
#define ITF_TOTAL     (ITF_MSC + (TULIP_USB_MSC ? 1 : 0))

/* Endpoint addresses are fixed whichever classes are present: the HS
 * controller has 16 endpoints, 8 of them IN, and this uses six INs. */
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

#if TULIP_USB_AUDIO
_Static_assert(TULIP_UAC_RATE == AMY_SAMPLE_RATE,
               "usb_gadget_cfg.h's rate literal must be AMY's sample rate");
_Static_assert(AMY_NCHANS == 2, "the sound card is stereo");
#endif

/* ------------------------------------------------------------------ */
/* descriptors                                                        */

static const tusb_desc_device_t desc_device = {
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

#define CONFIG_TOTAL_LEN (TUD_CONFIG_DESC_LEN \
    + (TULIP_USB_CDC ? TUD_CDC_DESC_LEN : 0) \
    + (TULIP_USB_MIDI ? TUD_MIDI_DESC_LEN : 0) \
    + (TULIP_USB_AUDIO ? TULIP_UAC_DESC_LEN : 0) \
    + (TULIP_USB_MSC ? TUD_MSC_DESC_LEN : 0))

static const uint8_t desc_config[] = {
    /* bus powered, 500 mA: the board may well be running off this cable */
    TUD_CONFIG_DESCRIPTOR(1, ITF_TOTAL, 0, CONFIG_TOTAL_LEN, 0x00, 500),

#if TULIP_USB_CDC
    TUD_CDC_DESCRIPTOR(ITF_CDC, STR_CDC, EP_CDC_NOTIF, 8,
                       EP_CDC_OUT, EP_CDC_IN, HS_BULK_SZ),
#endif

#if TULIP_USB_MIDI
    TUD_MIDI_DESCRIPTOR(ITF_MIDI, STR_MIDI, EP_MIDI_OUT, EP_MIDI_IN, HS_BULK_SZ),
#endif

#if TULIP_USB_AUDIO
    /* --- the audio function: one AC interface and two AS --- */
    TUD_AUDIO_DESC_IAD(ITF_AUDIO_AC, 3, STR_AUDIO),
    TUD_AUDIO_DESC_STD_AC(ITF_AUDIO_AC, 0, STR_AUDIO),
    TUD_AUDIO_DESC_CS_AC(0x0200, AUDIO_FUNC_OTHER, TULIP_UAC_CS_AC_LEN,
                         AUDIO_CS_AS_INTERFACE_CTRL_LATENCY_POS),
    /* one fixed internal clock, read-only frequency: AMY's */
    TUD_AUDIO_DESC_CLK_SRC(UAC_CLK, AUDIO_CLOCK_SOURCE_ATT_INT_FIX_CLK,
                           (AUDIO_CTRL_R << AUDIO_CLOCK_SOURCE_CTRL_CLK_FRQ_POS),
                           0x00, 0),
    /* capture chain: mic -> feature unit -> USB */
    TUD_AUDIO_DESC_INPUT_TERM(UAC_CAP_IT, AUDIO_TERM_TYPE_IN_GENERIC_MIC, 0x00,
                              UAC_CLK, 2, UAC_STEREO, 0, 0, 0),
    TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL(UAC_CAP_FU, UAC_CAP_IT,
                                            UAC_FU_MASTER, 0, 0, 0),
    TUD_AUDIO_DESC_OUTPUT_TERM(UAC_CAP_OT, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,
                               UAC_CAP_FU, UAC_CLK, 0x0000, 0),
    /* playback chain: USB -> feature unit -> speaker */
    TUD_AUDIO_DESC_INPUT_TERM(UAC_PLAY_IT, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,
                              UAC_CLK, 2, UAC_STEREO, 0, 0, 0),
    TUD_AUDIO_DESC_FEATURE_UNIT_TWO_CHANNEL(UAC_PLAY_FU, UAC_PLAY_IT,
                                            UAC_FU_MASTER, 0, 0, 0),
    TUD_AUDIO_DESC_OUTPUT_TERM(UAC_PLAY_OT, AUDIO_TERM_TYPE_OUT_GENERIC_SPEAKER,
                               0x00, UAC_PLAY_FU, UAC_CLK, 0x0000, 0),
    /* AS: capture. alt 0 idle, alt 1 streaming on the IN endpoint */
    TUD_AUDIO_DESC_STD_AS_INT(ITF_AUDIO_IN, 0, 0, 0),
    TUD_AUDIO_DESC_STD_AS_INT(ITF_AUDIO_IN, 1, 1, 0),
    TUD_AUDIO_DESC_CS_AS_INT(UAC_CAP_OT, AUDIO_CTRL_NONE, AUDIO_FORMAT_TYPE_I,
                             AUDIO_DATA_FORMAT_TYPE_I_PCM, 2, UAC_STEREO, 0),
    TUD_AUDIO_DESC_TYPE_I_FORMAT(2, 16),
    TUD_AUDIO_DESC_STD_AS_ISO_EP(EP_AUDIO_IN, UAC_ISO_ASYNC, TULIP_UAC_EP_SZ,
                                 TULIP_UAC_EP_INTERVAL),
    TUD_AUDIO_DESC_CS_AS_ISO_EP(AUDIO_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK,
                                AUDIO_CTRL_NONE,
                                AUDIO_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_UNDEFINED,
                                0x0000),
    /* AS: playback. alt 1 has the OUT endpoint and its feedback IN */
    TUD_AUDIO_DESC_STD_AS_INT(ITF_AUDIO_OUT, 0, 0, 0),
    TUD_AUDIO_DESC_STD_AS_INT(ITF_AUDIO_OUT, 1, 2, 0),
    TUD_AUDIO_DESC_CS_AS_INT(UAC_PLAY_IT, AUDIO_CTRL_NONE, AUDIO_FORMAT_TYPE_I,
                             AUDIO_DATA_FORMAT_TYPE_I_PCM, 2, UAC_STEREO, 0),
    TUD_AUDIO_DESC_TYPE_I_FORMAT(2, 16),
    TUD_AUDIO_DESC_STD_AS_ISO_EP(EP_AUDIO_OUT, UAC_ISO_ASYNC, TULIP_UAC_EP_SZ,
                                 TULIP_UAC_EP_INTERVAL),
    TUD_AUDIO_DESC_CS_AS_ISO_EP(AUDIO_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK,
                                AUDIO_CTRL_NONE,
                                AUDIO_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_UNDEFINED,
                                0x0000),
    TUD_AUDIO_DESC_STD_AS_ISO_FB_EP(EP_AUDIO_FB, 4, TULIP_UAC_EP_INTERVAL),
#endif

#if TULIP_USB_MSC
    TUD_MSC_DESCRIPTOR(ITF_MSC, STR_MSC, EP_MSC_OUT, EP_MSC_IN, HS_BULK_SZ),
#endif
};

/* the length usb_gadget_cfg.h promised tinyusb is the length assembled */
_Static_assert(sizeof desc_config == CONFIG_TOTAL_LEN,
               "the configuration descriptor and its declared length disagree");

static const char *const desc_strings[STR_COUNT] = {
    [STR_MANUF]   = "Tulip",
    [STR_PRODUCT] = "Tulip 5",
    [STR_SERIAL]  = NULL,               /* the efuse MAC, made on demand */
    [STR_CDC]     = "Tulip 5 REPL",
    [STR_MIDI]    = "Tulip 5 MIDI",
    [STR_AUDIO]   = "Tulip 5 Audio",
    [STR_MSC]     = "Tulip 5 Disk",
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
    uint32_t midi_in, midi_in_sysex_dropped, midi_out;
    uint32_t cap_blocks, cap_dropped;       /* int16s that found no room */
    uint32_t play_blocks, play_underruns;
    uint32_t msc_reads, msc_writes;           /* blocks, both LUNs */
} S;

static volatile bool amy_up;                 /* usb_gadget_amy_up() ran */
static volatile bool cdc_dtr;                /* a terminal has the port open */
static usb_phy_handle_t phy_hdl;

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
        S.cdc_tx += tud_cdc_write(buf, size);
        tud_cdc_write_flush();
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
            amy_event_midi_message_received(pkt + 1, len, 0);
    }
}

/* AMY's MIDI out, chained: whatever midi_out() sends -- a midi.send()
 * from Python, a MIDI oscillator, the sequencer -- also goes up the
 * cable. May run on AMY's render task: a FIFO write and, if the
 * endpoint is idle, one mutexed claim to kick it. Dropped when no host
 * has mounted the interface, so a Tulip on nobody's desk pays nothing. */
static void (*midi_out_prev)(uint8_t *bytes, uint16_t len);

static void midi_out_hook(uint8_t *bytes, uint16_t len)
{
    if (midi_out_prev)
        midi_out_prev(bytes, len);
    if (tud_midi_mounted()) {
        tud_midi_stream_write(0, bytes, len);
        S.midi_out++;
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
    if (itf == ITF_AUDIO_IN) {
        cap_on = false;
        if (alt) {
            tud_audio_clear_ep_in_ff();
            cap_on = true;
        }
    } else if (itf == ITF_AUDIO_OUT) {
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
    if (itf == ITF_AUDIO_IN) cap_on = false;
    if (itf == ITF_AUDIO_OUT) play_on = false;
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
        uint16_t put = tud_audio_write(src, (uint16_t)(n * sizeof(int16_t)));
        S.cap_blocks++;
        S.cap_dropped += (uint32_t)(n - put / sizeof(int16_t));
    }
    if (block_done_prev)
        block_done_prev();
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
    if (tud_audio_available() < want) {
        S.play_underruns++;
        return;
    }
    tud_audio_read(tmp, want);
    S.play_blocks++;
    if (play.mute)
        return;
    const int32_t g = play.gain;
    for (uint16_t i = 0; i < len; i++) {
        int32_t l = tmp[i * 2], r = tmp[i * 2 + 1];
#ifdef AMY_USE_FIXEDPOINT
        /* int16 (Q15) times a Q15 gain is Q30; a SAMPLE is s8.23 */
        buf[i]       += (SAMPLE)((l * g) >> (30 - S_FRAC_BITS));
        buf[len + i] += (SAMPLE)((r * g) >> (30 - S_FRAC_BITS));
#else
        const float k = (float)g / (32768.0f * 32768.0f);
        buf[i]       += F2S((float)l * k);
        buf[len + i] += F2S((float)r * k);
#endif
    }
}
#endif /* TULIP_USB_AUDIO */

/* ------------------------------------------------------------------ */
/* MSC: the flash drawer and the SD card, as disks                    */

#if TULIP_USB_MSC
/* Two LUNs, and each is a HANDOVER rather than a share. A FAT written
 * by two filesystems at once -- the host's and this machine's -- is a
 * FAT that will be corrupt by the second allocation, so a volume says
 * "no medium" to the host until Python has unmounted its side and set
 * `present` (usbdisk.share()), and it goes back the other way on the
 * host's EJECT, which lands here as a latch Python polls. That is also
 * Espressif's own MSC arrangement, and the pyboard's warning label.
 *
 * The FLASH is the `vfs` partition, addressed in 4 KiB sectors, which
 * is both the erase granule and the block size MicroPython's FAT was
 * made with; a write is one erase-and-program. It has to BE a FAT: the
 * drawer this repo shipped with is LittleFS, which no host mounts, and
 * usbdisk.convert() is the one-time reformat that carries the files
 * across. The CARD is brought up HERE with the sdmmc driver while it is
 * shared -- MicroPython's machine.SDCard keeps its card struct private
 * to its object, and nothing on this task may call into the VM to ask
 * for it -- so the handover for the card is: Python unmounts and
 * deinits its own, C inits its own; and back again. */
enum { LUN_FLASH = 0, LUN_SD = 1, LUN_COUNT };

typedef struct {
    volatile bool present;      /* shared: the host may mount it */
    volatile bool ejected;      /* the host let go; Python's turn (a latch) */
    uint32_t block_size;
    uint32_t block_count;
} msc_lun_t;

static msc_lun_t luns[LUN_COUNT];
static const esp_partition_t *flash_part;
static sdmmc_card_t sd_card;
static bool sd_host_up;

/* Python asks for the flash to go up or down. The FILESYSTEM is
 * Python's to unmount first; this only says whether the host may look. */
static bool msc_flash_set(bool on)
{
    if (on) {
        if (flash_part == NULL)
            flash_part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                  ESP_PARTITION_SUBTYPE_DATA_FAT, "vfs");
        if (flash_part == NULL)
            return false;
        luns[LUN_FLASH].block_size = 4096;
        luns[LUN_FLASH].block_count = flash_part->size / 4096;
    }
    luns[LUN_FLASH].ejected = false;
    luns[LUN_FLASH].present = on;
    return true;
}

/* ...and the card: init the host and the card on the way up (the rail
 * is Python's, c_sd.power), deinit on the way down. Slot 0 at 4 bits,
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
    if (!on) {
        l->present = false;
        l->ejected = false;
        if (sd_host_up) {
            sdmmc_host_deinit_slot(SDMMC_HOST_SLOT_0);
            sd_host_up = false;
        }
        return true;
    }
    if (!sd_host_up) {
        sdmmc_host_t host = SDMMC_HOST_DEFAULT();
        host.slot = SDMMC_HOST_SLOT_0;
        host.max_freq_khz = SDMMC_FREQ_DEFAULT;
        sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
        slot.width = 4;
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
    memcpy(product_id, lun == LUN_SD ? "Tulip 5 SD card " : "Tulip 5 flash   ", 16);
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
    if (lun == LUN_FLASH) {
        if (esp_partition_read(flash_part, lba * l->block_size + offset, buffer, bufsize) != ESP_OK)
            return -1;
    } else {
        /* eight 512-byte sectors to a 4 KiB buffer; offset is always 0
         * because the buffer is a multiple of the block */
        if (offset || (bufsize % l->block_size))
            return -1;
        if (sdmmc_read_sectors(&sd_card, buffer, lba, bufsize / l->block_size) != ESP_OK)
            return -1;
    }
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
    if (lun == LUN_FLASH) {
        /* one whole 4 KiB sector per call (CFG_TUD_MSC_EP_BUFSIZE), so
         * an erase and a program with no read-modify-write; anything
         * else is a shape this build does not produce */
        if (offset || bufsize != l->block_size)
            return -1;
        size_t at = lba * l->block_size;
        if (esp_partition_erase_range(flash_part, at, l->block_size) != ESP_OK
            || esp_partition_write(flash_part, at, buffer, bufsize) != ESP_OK)
            return -1;
    } else {
        if (offset || (bufsize % l->block_size))
            return -1;
        if (sdmmc_write_sectors(&sd_card, buffer, lba, bufsize / l->block_size) != ESP_OK)
            return -1;
    }
    S.msc_writes += bufsize / l->block_size;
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

/* The cable came out with a volume shared: the host is gone, so hand
 * both back -- an unmounted drawer nobody is reading is the worst of
 * both worlds. */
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
/* the task, and bring-up                                             */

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
#if TULIP_USB_CDC
        cdc_pump();
#endif
    }
}

void usb_gadget_init(void)
{
    static bool started;
    if (started)
        return;
    started = true;
    /* The MicroPython core, above its task (ESP_TASK_PRIO_MIN + 1) and
     * the USB host pump (5), well under AMY's render and fill tasks. */
    xTaskCreatePinnedToCore(gadget_task, "tulip_usbd", 6144, NULL, 7, NULL, 1);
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
    bus_post_prev = amy_global.config.amy_external_bus_postprocess_hook;
    amy_global.config.amy_external_bus_postprocess_hook = bus_post_hook;
#endif
    amy_up = true;
}

#else /* !TULIP_USB_GADGET: USB=none */

void usb_gadget_init(void) {}
void usb_gadget_amy_up(void) {}

#endif /* TULIP_USB_GADGET */

/* ------------------------------------------------------------------ */
/* c_usb: what Python can ask                                         */

/* c_usb.classes() -> the classes this build offers, e.g. ("cdc", "midi",
 * "audio"); () on a USB=none build. */
static mp_obj_t c_usb_classes(void)
{
    mp_obj_t items[4] = {0};    /* a USB=none build fills none of them */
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
    return mp_obj_new_tuple(n, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_classes_obj, c_usb_classes);

/* c_usb.cdc() -> the stream os.dupterm() takes, or None without CDC. */
static mp_obj_t c_usb_cdc(void)
{
#if TULIP_USB_CDC
    return MP_OBJ_FROM_PTR(&cdc_singleton);
#else
    return mp_const_none;
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_cdc_obj, c_usb_cdc);

/* c_usb.status() -> a dict: is a host there (mounted), at what speed,
 * has a terminal opened the serial port (cdc), is the MIDI interface
 * bound (midi), and which audio streams the host has open (capture,
 * playback). Every field is there on every build, False where the
 * class is not, so a caller need not know what was compiled. */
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
#if TULIP_USB_AUDIO
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_capture), mp_obj_new_bool(cap_on));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_playback), mp_obj_new_bool(play_on));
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
    STAT(cdc_rx); STAT(cdc_rx_dropped); STAT(cdc_tx);
    STAT(midi_in); STAT(midi_in_sysex_dropped); STAT(midi_out);
    STAT(cap_blocks); STAT(cap_dropped); STAT(play_blocks); STAT(play_underruns);
    STAT(msc_reads); STAT(msc_writes);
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
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_stats_obj, c_usb_stats);

/* c_usb.msc(lun, on) -> True if the volume is now as asked. lun 0 is
 * the flash, 1 the SD card. THE FILESYSTEM IS PYTHON'S TO UNMOUNT FIRST
 * (python/usbdisk.py does), and for the card to have powered the rail;
 * this side only turns the medium on for the host, bringing the card
 * up under the sdmmc driver on the way. False for a card that is not
 * there, or a build with no MSC. */
static mp_obj_t c_usb_msc(mp_obj_t lun_in, mp_obj_t on_in)
{
#if TULIP_USB_MSC
    int lun = mp_obj_get_int(lun_in);
    bool on = mp_obj_is_true(on_in);
    if (lun == LUN_FLASH)
        return mp_obj_new_bool(msc_flash_set(on));
    if (lun == LUN_SD)
        return mp_obj_new_bool(msc_sd_set(on));
#else
    (void)lun_in;
    (void)on_in;
#endif
    return mp_const_false;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_usb_msc_obj, c_usb_msc);

/* c_usb.msc_state() -> ((shared, ejected, blocks, block_size), ...) per
 * LUN, flash then card; () with no MSC. `ejected` is a LATCH -- the host
 * (or the cable) let the volume go and Python has not mounted it back
 * yet -- and reading it here clears it, so usbdisk.poll() sees each
 * eject exactly once. */
static mp_obj_t c_usb_msc_state(void)
{
#if TULIP_USB_MSC
    mp_obj_t rows[LUN_COUNT];
    for (int i = 0; i < LUN_COUNT; i++) {
        bool ej = luns[i].ejected;
        luns[i].ejected = false;
        mp_obj_t t[4] = {mp_obj_new_bool(luns[i].present), mp_obj_new_bool(ej),
                         mp_obj_new_int_from_uint(luns[i].block_count),
                         mp_obj_new_int_from_uint(luns[i].block_size)};
        rows[i] = mp_obj_new_tuple(4, t);
    }
    return mp_obj_new_tuple(LUN_COUNT, rows);
#else
    return mp_obj_new_tuple(0, NULL);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_usb_msc_state_obj, c_usb_msc_state);

static const mp_rom_map_elem_t c_usb_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_usb)},
    {MP_ROM_QSTR(MP_QSTR_classes), MP_ROM_PTR(&c_usb_classes_obj)},
    {MP_ROM_QSTR(MP_QSTR_cdc), MP_ROM_PTR(&c_usb_cdc_obj)},
    {MP_ROM_QSTR(MP_QSTR_status), MP_ROM_PTR(&c_usb_status_obj)},
    {MP_ROM_QSTR(MP_QSTR_stats), MP_ROM_PTR(&c_usb_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_msc), MP_ROM_PTR(&c_usb_msc_obj)},
    {MP_ROM_QSTR(MP_QSTR_msc_state), MP_ROM_PTR(&c_usb_msc_state_obj)},
};
static MP_DEFINE_CONST_DICT(c_usb_module_globals, c_usb_globals_table);

const mp_obj_module_t c_usb_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_usb_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_usb, c_usb_module);
