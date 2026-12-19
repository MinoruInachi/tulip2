/* tulip2 USB-host input driver. Reads USB HID keyboards, XInput
 * gamepads and USB-MIDI devices (raw usb_host API, no managed
 * components — builds inside the MicroPython esp32 port) and pushes
 * ABSTRACT input onward: keyboards -> surf_key_event /
 * surf_key_set_held, XInput pads -> surf_pad_*, MIDI -> AMY's own
 * received-message entry (which plays it and fills midi_q for
 * python/midi.py). surfer never sees USB. Several devices at once
 * (keyboard AND gamepad AND a MIDI keyboard behind a hub); runs on the
 * P4's Full-Speed OTG (peripheral 1, GPIO 26/27) so a hub enumerates
 * at FS and needs no Transaction Translator.
 *
 * MIDI IS BOTH WAYS. In: the streaming interface's bulk IN endpoint is
 * kept armed and every 4-byte USB-MIDI packet is unpacked by its Code
 * Index Number and handed to amy_event_midi_message_received() whole
 * -- the gadget's rule, and for its reason: amy's byte parser is one
 * global the UART task already feeds. Out: AMY's
 * amy_external_midi_output_hook is CHAINED (after the gadget's, which
 * chains amy's own), so a midi.send(), a MIDI oscillator or the
 * sequencer reaches a keyboard on this port as well as the DIN jack
 * and the gadget cable. The hook may run on AMY's render task, so it
 * writes packets into a small ring under a critical section and the
 * driver task drains the ring into ONE bulk OUT transfer at a time;
 * a full ring drops and counts. Sysex is dropped both ways, midi_q.h's
 * line. */
#include <string.h>
#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/portmacro.h"

#ifdef TULIP_USB_HOST_DEBUG
#define LOG_LOCAL_LEVEL ESP_LOG_DEBUG   /* this file's own connected/gone lines too */
#endif
#include "esp_log.h"
#include "esp_timer.h"
#include "usb/usb_host.h"
#include "driver/gpio.h"
#include "board.h"
#if BOARD_USB_HOST_HS
#include "soc/usb_dwc_struct.h"   /* USB_DWC_HS: force_fs() */
#include "tab5.h"                 /* the connector's VBUS switch */
#endif
#include "tab5_kbd.h"             /* the Tab5's docked keyboard */

#include "surfer.h"       /* surf_key_* + surf_pad_* feed API */
#include "usb_input.h"
#include "amy.h"          /* amy_event_midi_message_received, the output hook */

/* py/runtime.h drags in the whole MP config; this one prototype is all
 * the driver needs (safe to call from any task, like the UART ISR does) */
extern void mp_sched_keyboard_interrupt(void);

#define TAG "tulip_usb"
#define MAX_HID_DEV 4
#define MOUSE_WHEEL_PX 48       /* one wheel notch, in pixels: surfer SDL hal's WHEEL_PX */

#define MIDI_ORING 256            /* bytes: 64 packets of MIDI out, waiting for the wire */

typedef struct {
    usb_device_handle_t dev;      /* NULL = free slot */
    uint8_t             addr;
    uint8_t             iface;
    usb_transfer_t     *xfer;
    bool                gamepad;  /* else boot keyboard... */
    bool                midi;     /* ...or a USB-MIDI streaming interface */
    bool                mouse;    /* ...or a boot-protocol mouse */
    uint8_t             drop;     /* giving its channels up: 1 flushing, 2 cancelled, release me */
    uint32_t            reports;  /* completed IN transfers, and the last one raw */
    uint8_t             last[8], last_n;
    /* A MOUSE'S REPORT LAYOUT, read off its report descriptor: where the
     * buttons, X, Y and the wheel sit, in bits after the report id. A
     * mouse is left in REPORT protocol, what an OS does, because some
     * take SET_PROTOCOL(boot) and then send nothing at all (a 3151:3020
     * wireless receiver, 2026-12-19). boot=1 is the fallback for a mouse
     * whose descriptor could not be read: SET_PROTOCOL(boot) after all,
     * and the 3-byte boot layout. Until one or the other, reports are
     * dropped. */
    struct {
        uint8_t  ok, boot, id;               /* id 0: reports carry none */
        uint16_t btn, x, y, w;               /* bit offsets */
        uint8_t  btn_n, x_sz, y_sz, w_sz;    /* w_sz 0: no wheel */
        uint8_t  len;                        /* the X report's bytes, id included */
        uint8_t  ids[32];                    /* every input report id it declares */
    } ml;
    /* MIDI out: one bulk OUT transfer in flight at a time, fed from a
     * ring the output hook fills from whichever task AMY is on */
    usb_transfer_t     *out_xfer;
    volatile bool       out_busy;
    uint8_t             out_ep;
    uint8_t             oring[MIDI_ORING];
    volatile uint16_t   oh, ot;   /* head (write), tail (read) */
    /* keyboard state (HID boot reports carry state, not repeats) */
    uint8_t             prev[6];
    uint8_t             mods;
    uint8_t             held_usage, held_mods;
    int64_t             held_since_us, last_rep_us;
} hid_dev_t;

/* the registry: one row per device that enumerated, driven or not */
typedef struct {
    usb_device_handle_t dev;      /* NULL = free row */
    usb_input_dev_t     info;
    bool                driven;   /* a hid_dev_t below owns the handle */
} reg_dev_t;

static struct {
    usb_host_client_handle_t client;
    uint8_t                  addr_q[8];
    volatile uint8_t         addr_head, addr_tail;
    hid_dev_t                devs[MAX_HID_DEV];
    reg_dev_t                reg[USB_INPUT_MAX_DEVS];
    portMUX_TYPE             reg_mux;
    portMUX_TYPE             oring_mux;
    volatile bool            amy_up;   /* usb_input_amy_up(): AMY may be called */
    uint32_t                 midi_in, midi_in_sysex_dropped, midi_out, midi_out_dropped;
    /* THE MOUSE IS A POINTER, kept here in screen pixels: a boot-protocol
     * mouse reports deltas, so somebody has to hold the position, and it
     * is the driver because the panel port reads it into the touch feed
     * (a held left button is a finger, the right button a second one)
     * and tulip.py reads it to draw the arrow. Bounds come from the port
     * once it knows the screen; a mouse plugged in before that is
     * clamped to the default and moves on. */
    volatile int             mx, my;
    volatile uint8_t         mbuttons;
    int                      mw, mh;
    volatile int             mice;     /* mice present */
    volatile int             ext_mice; /* ...and mice from elsewhere (Bluetooth) */
    uint8_t                  retry_addr;   /* a claim to try again once a drop has freed channels */
} K = {.reg_mux = portMUX_INITIALIZER_UNLOCKED, .oring_mux = portMUX_INITIALIZER_UNLOCKED,
       .mx = 512, .my = 300, .mw = 1024, .mh = 600};

/* THE TAB5'S DOCKED KEYBOARD IS A KEYBOARD SLOT WITH NO USB DEVICE
 * BEHIND IT. tab5_kbd.c reads it over I2C and hands over boot reports;
 * they go through keyboard_report() like any USB keyboard's, so chords,
 * ^C, ^Tab, the held set and the repeat are the same code. */
static hid_dev_t kbd_dock;

void usb_input_mouse_bounds(int w, int h)
{
    K.mw = w;
    K.mh = h;
    if (K.mx >= w) K.mx = w - 1;
    if (K.my >= h) K.my = h - 1;
}

bool usb_input_mouse(int *x, int *y, uint8_t *buttons)
{
    if (x) *x = K.mx;
    if (y) *y = K.my;
    if (buttons) *buttons = K.mbuttons;
    return K.mice > 0 || K.ext_mice > 0;
}

void usb_input_mouse_present(bool on)
{
    if (on) {
        K.ext_mice++;
    } else if (K.ext_mice > 0) {
        K.ext_mice--;
        if (K.ext_mice == 0 && K.mice == 0)
            K.mbuttons = 0;      /* a mouse that went away is not still pressing */
    }
}

static void mouse_apply(int dx, int dy, uint8_t buttons, int wheel)
{
    int x = K.mx + dx, y = K.my + dy;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x >= K.mw) x = K.mw - 1;
    if (y >= K.mh) y = K.mh - 1;
    K.mx = x;
    K.my = y;
    K.mbuttons = buttons & 0x07;
    if (wheel != 0) {
        /* A MOUSE REPORTS NOTCHES AND surf_input_wheel TAKES PIXELS: a
         * notch is MOUSE_WHEEL_PX, and positive (rolled away) scrolls the
         * content down the way the SDL hal's WHEEL_PX does, so a wheel
         * means the same on the desktop and the board. Passing the
         * notch count through moved a list one pixel a click. */
        int px = -wheel * MOUSE_WHEEL_PX;
        if (px > 32767) px = 32767;
        if (px < -32767) px = -32767;
        surf_input_wheel((int16_t)x, (int16_t)y, 0, (int16_t)px);
    }
}

void usb_input_mouse_move(int dx, int dy, uint8_t buttons, int wheel)
{
    mouse_apply(dx, dy, buttons, wheel);
}

/* A TEXT DUMP OF THE HOST PORT for when a device does not do what it
 * should: every interface of every listed device (number, class,
 * subclass, protocol, interrupt/bulk endpoints), then every driven slot
 * with its reports in and the last one raw. */
int usb_input_debug(char *buf, int len)
{
    int o = 0;
#define P(...) do { if (o < len) o += snprintf(buf + o, len - o, __VA_ARGS__); } while (0)
    for (int i = 0; i < USB_INPUT_MAX_DEVS; i++) {
        usb_device_handle_t dev = K.reg[i].dev;
        const usb_config_desc_t *cfg;
        if (!dev || usb_host_get_active_config_descriptor(dev, &cfg) != ESP_OK)
            continue;
        P("dev %u %04x:%04x\n", K.reg[i].info.addr, K.reg[i].info.vid, K.reg[i].info.pid);
        int off = 0;
        const usb_standard_desc_t *d = (const usb_standard_desc_t *)cfg;
        while ((d = usb_parse_next_descriptor(d, cfg->wTotalLength, &off)) != NULL) {
            if (d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_INTERFACE) {
                const usb_intf_desc_t *f = (const usb_intf_desc_t *)d;
                P(" if%u.%u %02x/%02x/%02x", f->bInterfaceNumber, f->bAlternateSetting,
                  f->bInterfaceClass, f->bInterfaceSubClass, f->bInterfaceProtocol);
            } else if (d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_ENDPOINT) {
                const usb_ep_desc_t *e = (const usb_ep_desc_t *)d;
                P(" ep%02x/%u/%u", e->bEndpointAddress,
                  e->bmAttributes & USB_BM_ATTRIBUTES_XFERTYPE_MASK, e->wMaxPacketSize);
            } else if (d->bDescriptorType == 0x21) {
                const uint8_t *h = (const uint8_t *)d;
                if (h[0] >= 9)
                    P(" rd%u", h[7] | (h[8] << 8));
            }
        }
        P("\n");
    }
    for (int i = 0; i < MAX_HID_DEV; i++) {
        hid_dev_t *hd = &K.devs[i];
        if (!hd->dev)
            continue;
        P("slot %d addr %u if%u %s n=%lu last=", i, hd->addr, hd->iface,
          hd->midi ? "midi" : hd->mouse ? "mouse" : hd->gamepad ? "pad" : "kbd",
          (unsigned long)hd->reports);
        for (int j = 0; j < hd->last_n; j++)
            P("%02x", hd->last[j]);
        if (hd->mouse)
            P(" ml ok%u boot%u id%u len%u btn%u@%u x%u@%u y%u@%u w%u@%u", hd->ml.ok, hd->ml.boot,
              hd->ml.id, hd->ml.len, hd->ml.btn_n, hd->ml.btn, hd->ml.x_sz, hd->ml.x, hd->ml.y_sz,
              hd->ml.y, hd->ml.w_sz, hd->ml.w);
        P("\n");
    }
#undef P
    return o < len ? o : len;
}

void usb_input_midi_stats(uint32_t *in, uint32_t *sysex_dropped,
                          uint32_t *out, uint32_t *out_dropped)
{
    *in = K.midi_in;
    *sysex_dropped = K.midi_in_sysex_dropped;
    *out = K.midi_out;
    *out_dropped = K.midi_out_dropped;
}

const char *usb_input_kind_name(uint8_t kind)
{
    static const char *const names[] = {"other", "keyboard", "mouse", "gamepad",
                                        "hid", "midi", "audio", "storage",
                                        "serial", "hub"};
    return kind < sizeof names / sizeof names[0] ? names[kind] : "other";
}

int usb_input_devices(usb_input_dev_t *out, int max)
{
    int n = 0;
    portENTER_CRITICAL(&K.reg_mux);
    for (int i = 0; i < USB_INPUT_MAX_DEVS && n < max; i++)
        if (K.reg[i].dev)
            out[n++] = K.reg[i].info;
    portEXIT_CRITICAL(&K.reg_mux);
    return n;
}

/* What a device IS, from its interfaces: the most specific class wins,
 * and a composite (a keyboard with a mouse interface, say) is named for
 * the first thing this driver would care about. */
static uint8_t classify(const usb_config_desc_t *cfg)
{
    uint8_t kind = USB_INPUT_KIND_OTHER;
    int off = 0;
    const usb_standard_desc_t *d = (const usb_standard_desc_t *)cfg;
    while ((d = usb_parse_next_descriptor(d, cfg->wTotalLength, &off)) != NULL) {
        if (d->bDescriptorType != USB_B_DESCRIPTOR_TYPE_INTERFACE)
            continue;
        const usb_intf_desc_t *i = (const usb_intf_desc_t *)d;
        uint8_t k = USB_INPUT_KIND_OTHER;
        if (i->bInterfaceClass == USB_CLASS_HID) {
            k = i->bInterfaceProtocol == 1 ? USB_INPUT_KIND_KEYBOARD
              : i->bInterfaceProtocol == 2 ? USB_INPUT_KIND_MOUSE : USB_INPUT_KIND_HID;
        } else if (i->bInterfaceClass == 0xff && i->bInterfaceSubClass == 0x5d) {
            k = USB_INPUT_KIND_GAMEPAD;          /* XInput */
        } else if (i->bInterfaceClass == 0x01) {
            k = i->bInterfaceSubClass == 0x03 ? USB_INPUT_KIND_MIDI : USB_INPUT_KIND_AUDIO;
        } else if (i->bInterfaceClass == 0x08) {
            k = USB_INPUT_KIND_STORAGE;
        } else if (i->bInterfaceClass == 0x02 || i->bInterfaceClass == 0x0a) {
            k = USB_INPUT_KIND_SERIAL;
        } else if (i->bInterfaceClass == 0x09) {
            k = USB_INPUT_KIND_HUB;
        }
        /* keyboard/mouse/gamepad/midi outrank a generic hid or audio,
         * which outrank other; the first specific answer stands */
        if (k != USB_INPUT_KIND_OTHER
            && (kind == USB_INPUT_KIND_OTHER || kind == USB_INPUT_KIND_HID
                || kind == USB_INPUT_KIND_AUDIO))
            kind = k;
    }
    return kind;
}

static reg_dev_t *reg_add(usb_device_handle_t dev, uint8_t addr,
                          const usb_config_desc_t *cfg)
{
    const usb_device_desc_t *dd = NULL;
    usb_host_get_device_descriptor(dev, &dd);
    reg_dev_t *r = NULL;
    portENTER_CRITICAL(&K.reg_mux);
    for (int i = 0; i < USB_INPUT_MAX_DEVS; i++) {
        if (!K.reg[i].dev) {
            r = &K.reg[i];
            r->dev = dev;
            r->driven = false;
            r->info.idle = 0;
            r->info.addr = addr;
            r->info.vid = dd ? dd->idVendor : 0;
            r->info.pid = dd ? dd->idProduct : 0;
            r->info.kind = classify(cfg);
            break;
        }
    }
    portEXIT_CRITICAL(&K.reg_mux);
    return r;
}

static reg_dev_t *reg_find(usb_device_handle_t dev)
{
    for (int i = 0; i < USB_INPUT_MAX_DEVS; i++)
        if (K.reg[i].dev == dev)
            return &K.reg[i];
    return NULL;
}

#define KBD_REPEAT_DELAY_US  350000
#define KBD_REPEAT_RATE_US    55000

/* HID usage id → lowercase ascii (0 = not printable) for 0x04..0x38 */
static const char base_map[0x39] = {
    [0x04] = 'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm',
    'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v', 'w', 'x', 'y', 'z',
    [0x1e] = '1', '2', '3', '4', '5', '6', '7', '8', '9', '0',
    [0x2c] = ' ',
    [0x2d] = '-', '=', '[', ']', '\\',
    [0x33] = ';', '\'', '`', ',', '.', '/',
};
static const char shift_map[0x39] = {
    [0x04] = 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M',
    'N', 'O', 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z',
    [0x1e] = '!', '@', '#', '$', '%', '^', '&', '*', '(', ')',
    [0x2c] = ' ',
    [0x2d] = '_', '+', '{', '}', '|',
    [0x33] = ':', '"', '~', '<', '>', '?',
};

/* usage id + modifiers → surfer_key; false when it maps to nothing */
static bool usage_to_key(uint8_t u, uint8_t mods, surfer_key *out)
{
    bool shift = (mods & 0x22) != 0;
    memset(out, 0, sizeof *out);
    out->shift = shift;
    /* ONLY THE NAMED KEYS BELOW CARRY IT — cleared again on the base_map
     * path, and never reached by ctrl+letter, which emit_usage has
     * already turned into a control character. It is the same set the
     * SDL hal flags, and the two agreeing is the whole point: a chord
     * that works on one platform and not the other is the exact shape of
     * the ctrl+letter bug this driver already carries a note about.
     * 0x11 = LCtrl|RCtrl. */
    out->ctrl = (mods & 0x11) != 0;
    switch (u) {
    case 0x28: out->kind = SURFER_KEY_ENTER; return true;
    /* HID Escape. The SDL hal delivers this too and the two must agree:
     * a chord that works on one platform and not the other is the exact
     * shape of the old ctrl+letter bug. */
    case 0x29: out->kind = SURFER_KEY_ESC; return true;
    case 0x2a: out->kind = SURFER_KEY_BACKSPACE; return true;
    case 0x2b: out->kind = SURFER_KEY_TEXT;  /* tab, as a terminal sends it */
               /* SHIFT IS KEPT, and it was being cleared here while the
                * SDL hal passed it straight through — the two drivers
                * disagreeing about one key, which is how shift+Tab
                * (pye's KEY_BACKTAB) worked on a laptop and not on the
                * panel. There is nothing about Tab that wants the
                * modifier dropped; ctrl+Tab never arrives here at all,
                * since emit_usage takes that chord first. */
               out->utf8[0] = '\t';
               return true;
    case 0x4a: out->kind = SURFER_KEY_HOME; return true;
    case 0x4b: out->kind = SURFER_KEY_PGUP; return true;
    case 0x4c: out->kind = SURFER_KEY_DELETE; return true;
    case 0x4d: out->kind = SURFER_KEY_END; return true;
    case 0x4e: out->kind = SURFER_KEY_PGDN; return true;
    case 0x4f: out->kind = SURFER_KEY_RIGHT; return true;
    case 0x50: out->kind = SURFER_KEY_LEFT; return true;
    case 0x51: out->kind = SURFER_KEY_DOWN; return true;
    case 0x52: out->kind = SURFER_KEY_UP; return true;
    }
    if (u < sizeof base_map) {
        char ch = shift ? shift_map[u] : base_map[u];
        if (ch) {
            out->kind = SURFER_KEY_TEXT;
            /* ctrl+DIGIT and ctrl+PUNCTUATION reach here, and the SDL hal
             * drops them entirely (its scancode switch has no case for
             * either). Reporting a flag the desktop cannot is how one
             * platform grows a chord the other has never heard of, so
             * this path stays plain text on both. */
            out->ctrl = false;
            out->utf8[0] = ch;
            return true;
        }
    }
    return false;
}

static void emit_usage(uint8_t u, uint8_t mods)
{
    /* Ctrl-C on the USB keyboard = the same universal interrupt serial
     * Ctrl-C is: schedule KeyboardInterrupt in the MicroPython VM. This
     * is how you leave `import parallax` (any app loop, any runaway
     * code) and land back at the tulip REPL without the RST button.
     * tulip.py catches it and re-fronts the console. The key does NOT
     * also go to surfer's queue — apps never see the ^C. 0x06 = HID
     * usage for C; 0x11 = LCtrl/RCtrl modifier bits. */
    /* ctrl OR alt + Tab: switch app. Handled before the ctrl block
     * because alt alone must reach it too — the SDL hal accepts both for
     * the same reason (alt+Tab is the window manager's on Linux and
     * Windows but reaches the app on macOS; ctrl+Tab is free
     * everywhere). 0x2b = Tab, 0x44 = LAlt|RAlt. */
    if ((mods & 0x55) != 0 && u == 0x2b) {
        surfer_key c;
        memset(&c, 0, sizeof c);
        c.kind = SURFER_KEY_TEXT;
        c.utf8[0] = 0x1e;
        surf_key_event(&c);
        return;
    }
    if ((mods & 0x11) != 0) {
        surfer_key c;
        memset(&c, 0, sizeof c);
        switch (u) {
        case 0x06:                      /* ^C */
            mp_sched_keyboard_interrupt();
            return;
        /* readline's line editing, delivered as the named keys so nothing
         * downstream needs chord handling (0x04 = A, 0x08 = E) */
        case 0x04:                      /* ^A -> start of line */
            c.kind = SURFER_KEY_HOME;
            surf_key_event(&c);
            return;
        case 0x08:                      /* ^E -> end of line */
            c.kind = SURFER_KEY_END;
            surf_key_event(&c);
            return;
        default:
            /* Every other ctrl+letter is its CONTROL CHARACTER, which is
             * what a terminal puts on the wire: ^S is 0x13, ^Q 0x11. The
             * desktop SDL hal has always done this; this path did not,
             * and fell through to the plain map below — so ^S on a USB
             * keyboard typed an 's' into the buffer and the editor's
             * whole command set was unreachable ON DEVICE ONLY, which is
             * exactly the split that makes a bug like this survive.
             * 0x04..0x1d is HID's A..Z, so the character is usage - 3. */
            if (u >= 0x04 && u <= 0x1d) {
                c.kind = SURFER_KEY_TEXT;
                c.utf8[0] = (char)(u - 0x04 + 1);
                surf_key_event(&c);
                return;
            }
            break;                      /* ctrl+arrow etc: plain keys */
        }
    }
    surfer_key k;
    if (usage_to_key(u, mods, &k))
        surf_key_event(&k);   /* -> surfer's key queue (surfer.keys()) */
}

/* re-snapshot the merged held set from every keyboard slot into surfer */
static void push_held(void)
{
    surfer_key held[8];
    int n = 0;
    for (int d = 0; d <= MAX_HID_DEV && n < 8; d++) {
        hid_dev_t *hd = d < MAX_HID_DEV ? &K.devs[d] : &kbd_dock;
        if ((d < MAX_HID_DEV && !hd->dev) || hd->gamepad)
            continue;
        for (int i = 0; i < 6 && n < 8; i++)
            if (hd->prev[i] >= 4 && usage_to_key(hd->prev[i], hd->mods, &held[n]))
                n++;
    }
    surf_key_set_held(held, n);
}

/* XInput 20-byte input report -> pad slot 0 (source 0) */
static void gamepad_report(const uint8_t *r)
{
    uint8_t b1 = r[2], b2 = r[3];
    uint8_t dpad = 0;
    if (b1 & 0x01) dpad |= SURF_DPAD_UP;
    if (b1 & 0x02) dpad |= SURF_DPAD_DOWN;
    if (b1 & 0x04) dpad |= SURF_DPAD_LEFT;
    if (b1 & 0x08) dpad |= SURF_DPAD_RIGHT;
    uint16_t btn = 0;
    if (b1 & 0x10) btn |= SURF_BTN_START;
    if (b1 & 0x20) btn |= SURF_BTN_SELECT;   /* Back */
    if (b2 & 0x01) btn |= SURF_BTN_L;        /* LB */
    if (b2 & 0x02) btn |= SURF_BTN_R;        /* RB */
    if (b2 & 0x10) btn |= SURF_BTN_A;
    if (b2 & 0x20) btn |= SURF_BTN_B;
    if (b2 & 0x40) btn |= SURF_BTN_X;
    if (b2 & 0x80) btn |= SURF_BTN_Y;
    surf_pad_set_dpad(0, dpad);
    surf_pad_set_buttons(0, btn);
    /* sticks: int16 LE, scale to Q16 (x2); invert Y so stick-up is
     * negative, matching screen coordinates */
    int16_t lx = (int16_t)(r[6] | (r[7] << 8));
    int16_t ly = (int16_t)(r[8] | (r[9] << 8));
    int16_t rx = (int16_t)(r[10] | (r[11] << 8));
    int16_t ry = (int16_t)(r[12] | (r[13] << 8));
    surf_pad_set_axis(0, 0, 0, (int32_t)lx * 2);
    surf_pad_set_axis(0, 0, 1, (int32_t)(-ly) * 2);
    surf_pad_set_axis(0, 1, 0, (int32_t)rx * 2);
    surf_pad_set_axis(0, 1, 1, (int32_t)(-ry) * 2);
}

/* n bits at bit offset off of a little-endian report, sign-extended */
static int report_bits(const uint8_t *r, int len, int off, int n)
{
    uint32_t v = 0;
    for (int i = 0; i < n; i++) {
        int b = off + i;
        if ((b >> 3) < len && (r[b >> 3] >> (b & 7)) & 1)
            v |= 1u << i;
    }
    if (n > 0 && n < 32 && (v >> (n - 1)) & 1)
        v |= ~0u << n;
    return (int)v;
}

/* a mouse report -> deltas into the held position, clamped to the
 * screen; the wheel goes straight to surfer's wheel feed (what a
 * scrollview and pixie's zoom already read from the SDL hal's trackpad).
 * Laid out by the report descriptor (hd->ml), or the 3-byte boot report:
 * buttons, dx, dy, and a wheel where the mouse has one. */
static void mouse_report(hid_dev_t *hd, const uint8_t *r, int n)
{
    if (hd->ml.boot) {
        if (n >= 3)
            mouse_apply((int8_t)r[1], (int8_t)r[2], r[0], n > 3 ? (int8_t)r[3] : 0);
        return;
    }
    if (!hd->ml.ok)
        return;                           /* the descriptor is still on its way */
    if (hd->ml.id) {
        if (n < 1)
            return;
        if (!(hd->ml.ids[r[0] >> 3] & (1u << (r[0] & 7)))) {
            /* A FIRST BYTE THAT IS NO REPORT ID: the mouse is sending
             * the boot layout whatever its descriptor says (a 05ac:0257
             * keyboard-and-touchpad receiver, 2026-12-19, declares id 1
             * with 16-bit X/Y and sends 4-byte boot reports). 0 is never
             * an id, so the first report with no button down settles it. */
            ESP_LOGI(TAG, "mouse %u: reports carry no id, reading the boot layout", hd->addr);
            hd->ml.boot = 1;
            mouse_report(hd, r, n);
            return;
        }
        if (r[0] != hd->ml.id || n < hd->ml.len)
            return;                       /* another report: consumer keys, a battery */
        r++;
        n--;
    }
    uint8_t b = 0;
    for (int i = 0; i < hd->ml.btn_n && i < 8; i++)
        if (report_bits(r, n, hd->ml.btn + i, 1) & 1)
            b |= 1 << i;
    mouse_apply(report_bits(r, n, hd->ml.x, hd->ml.x_sz),
                report_bits(r, n, hd->ml.y, hd->ml.y_sz), b,
                hd->ml.w_sz ? report_bits(r, n, hd->ml.w, hd->ml.w_sz) : 0);
}

/* WHERE A MOUSE'S FIELDS ARE, from its HID report descriptor. Only what
 * a pointer needs: the Button page's first buttons, Generic Desktop X,
 * Y and Wheel, all in the one report that carries X. Offsets count per
 * report id. Push/pop and long items are stepped over. */
static bool mouse_layout(const uint8_t *d, int len, hid_dev_t *hd)
{
    uint32_t page = 0, rsize = 0, rcount = 0;
    uint8_t rid = 0;
    uint32_t usages[16];
    int nu = 0;
    uint32_t umin = 0, umax = 0;
    bool have_range = false;
    uint8_t ids[16] = {0};
    uint16_t offs[16] = {0};
    int nids = 1;                          /* ids[0] = 0: no report id */
    int xid = -1;
    uint16_t btn = 0, x = 0, y = 0, w = 0;
    uint8_t btn_n = 0, x_sz = 0, y_sz = 0, w_sz = 0;
    bool got_btn = false, got_y = false, got_w = false;
    for (int i = 0; i < len;) {
        uint8_t p = d[i];
        if (p == 0xfe) {                   /* long item */
            i += 3 + (i + 1 < len ? d[i + 1] : 0);
            continue;
        }
        int sz = p & 3;
        if (sz == 3)
            sz = 4;
        if (i + 1 + sz > len)
            break;
        uint32_t u = 0;
        for (int k = 0; k < sz; k++)
            u |= (uint32_t)d[i + 1 + k] << (8 * k);
        int type = (p >> 2) & 3, tag = p >> 4;
        i += 1 + sz;
        if (type == 1) {                   /* global */
            if (tag == 0)
                page = u;
            else if (tag == 7)
                rsize = u;
            else if (tag == 9)
                rcount = u;
            else if (tag == 8)
                rid = (uint8_t)u;
        } else if (type == 2) {            /* local */
            if (tag == 0) {
                if (nu < 16)
                    usages[nu++] = sz == 4 ? u : (page << 16) | u;
            } else if (tag == 1) {
                umin = sz == 4 ? u : (page << 16) | u;
                have_range = true;
            } else if (tag == 2) {
                umax = sz == 4 ? u : (page << 16) | u;
            }
        } else if (type == 0) {            /* main */
            if (tag == 8) {                /* Input */
                int slot = 0;
                while (slot < nids && ids[slot] != rid)
                    slot++;
                if (slot == nids) {
                    if (nids == 16)
                        return false;
                    ids[nids] = rid;
                    offs[nids] = 0;
                    nids++;
                }
                uint16_t off = offs[slot];
                if (!(u & 1) && (u & 2)) { /* data, variable */
                    for (uint32_t k = 0; k < rcount; k++) {
                        uint32_t us = 0;
                        if ((int)k < nu)
                            us = usages[k];
                        else if (have_range && umin + k <= umax)
                            us = umin + k;
                        else if (nu)
                            us = usages[nu - 1];
                        uint16_t at = off + k * rsize;
                        uint16_t pg = us >> 16, id16 = us & 0xffff;
                        if (pg == 0x09 && id16 == 1 && !got_btn) {
                            btn = at;
                            btn_n = rcount - k > 8 ? 8 : rcount - k;
                            got_btn = true;
                        } else if (pg == 0x01 && id16 == 0x30 && xid < 0) {
                            x = at;
                            x_sz = rsize;
                            xid = rid;
                        } else if (pg == 0x01 && id16 == 0x31 && rid == xid && !got_y) {
                            y = at;
                            y_sz = rsize;
                            got_y = true;
                        } else if (pg == 0x01 && id16 == 0x38 && rid == xid && !got_w) {
                            w = at;
                            w_sz = rsize;
                            got_w = true;
                        }
                    }
                }
                offs[slot] = off + rsize * rcount;
            }
            nu = 0;                        /* locals end with any main item */
            have_range = false;
        }
    }
    if (xid < 0 || !got_y || x_sz == 0 || x_sz > 32 || y_sz == 0 || y_sz > 32)
        return false;
    memset(hd->ml.ids, 0, sizeof hd->ml.ids);
    for (int k = 0; k < nids; k++) {
        if (ids[k])
            hd->ml.ids[ids[k] >> 3] |= 1u << (ids[k] & 7);
        if (ids[k] == xid) {
            int bytes = (offs[k] + 7) / 8 + (xid ? 1 : 0);
            hd->ml.len = bytes > 255 ? 255 : (uint8_t)bytes;
        }
    }
    hd->ml.id = (uint8_t)xid;
    hd->ml.btn = btn;
    hd->ml.btn_n = got_btn ? btn_n : 0;
    hd->ml.x = x;
    hd->ml.x_sz = x_sz;
    hd->ml.y = y;
    hd->ml.y_sz = y_sz;
    hd->ml.w = w;
    hd->ml.w_sz = got_w && w_sz <= 32 ? w_sz : 0;
    hd->ml.ok = 1;
    return true;
}

/* boot keyboard report -> key events + held snapshot */
static void keyboard_report(hid_dev_t *hd, const uint8_t *r)
{
    for (int i = 2; i < 8; i++) {
        uint8_t u = r[i];
        if (u < 4)
            continue;
        bool was = false;
        for (int j = 0; j < 6; j++)
            was |= hd->prev[j] == u;
        if (!was) {
            emit_usage(u, r[0]);
            hd->held_usage = u;
            hd->held_mods = r[0];
            hd->held_since_us = esp_timer_get_time();
            hd->last_rep_us = hd->held_since_us;
        }
    }
    if (hd->held_usage) {   /* release of the held key stops the repeat */
        bool still = false;
        for (int i = 2; i < 8; i++)
            still |= r[i] == hd->held_usage;
        if (!still)
            hd->held_usage = 0;
    }
    memcpy(hd->prev, r + 2, 6);
    hd->mods = r[0];
    push_held();
}

/* USB-MIDI: the low nibble of byte 0 is the Code Index Number, which
 * says how many of the three bytes after it are the message. 4..7 are
 * sysex (5 doubles as a one-byte system common), which is dropped and
 * counted; 0xF is a one-byte realtime message. The gadget carries the
 * identical table. */
static const uint8_t cin_len[16] = {0, 0, 2, 3, 0, 0, 0, 0, 3, 3, 3, 3, 2, 2, 3, 1};

/* a bulk IN transfer's worth of packets -> AMY, one message at a time */
static void midi_report(const uint8_t *r, int n)
{
    for (int i = 0; i + 4 <= n; i += 4) {
        const uint8_t *pkt = r + i;
        uint8_t cin = pkt[0] & 0x0F;
        uint8_t len = cin_len[cin];
        if (len == 0) {
            if (cin >= 4 && cin <= 7)
                K.midi_in_sysex_dropped++;
            continue;
        }
        K.midi_in++;
        if (K.amy_up)
            amy_event_midi_message_received_port((uint8_t *)pkt + 1, len, 0,
                                                 AMY_MIDI_PORT_USB);
    }
}

/* a MIDI message -> its USB-MIDI packet; 0 for what cannot ride (sysex,
 * a runt). Channel voice is CIN = status high nibble; the system
 * messages each have their own. */
static int midi_pack(const uint8_t *m, int len, uint8_t pkt[4])
{
    uint8_t st = m[0];
    uint8_t cin;
    int want;
    if (st >= 0xF8)             { cin = 0xF; want = 1; }
    else if (st >= 0x80 && st < 0xF0) {
        cin = st >> 4;
        want = (cin == 0xC || cin == 0xD) ? 2 : 3;
    } else if (st == 0xF1 || st == 0xF3) { cin = 0x2; want = 2; }
    else if (st == 0xF2)        { cin = 0x3; want = 3; }
    else if (st == 0xF6)        { cin = 0x5; want = 1; }
    else return 0;              /* F0/F7 sysex, F4/F5 undefined, a data byte */
    if (len < want)
        return 0;
    pkt[0] = cin;               /* cable 0 */
    pkt[1] = m[0];
    pkt[2] = want > 1 ? m[1] : 0;
    pkt[3] = want > 2 ? m[2] : 0;
    return want;
}

/* AMY's MIDI out, chained after the gadget's: every message goes to
 * every MIDI device on the host port. Any task: the ring write is a
 * critical section, the wire is the driver task's. */
static void (*midi_out_prev)(uint8_t *bytes, uint16_t len);

/* A send meant for the DIN jack alone. amy's per-port send still calls
 * the output hook, which is how both USB paths get their bytes and which
 * carries no port, so c_amy.midi_out(b, TRS) names its own task here for
 * the length of the call and the two USB hooks stand aside for that task
 * only. A task rather than a flag: the hook also runs on AMY's render
 * task, whose MIDI must not be dropped because a send was in flight. */
volatile void *tulip_midi_usb_skip_task;

static void midi_out_hook(uint8_t *bytes, uint16_t len)
{
    if (midi_out_prev)
        midi_out_prev(bytes, len);
    if (tulip_midi_usb_skip_task == (void *)xTaskGetCurrentTaskHandle())
        return;
    uint8_t pkt[4];
    int i = 0;
    while (i < len) {
        int used = midi_pack(bytes + i, len - i, pkt);
        if (used == 0)
            return;             /* something this path does not carry: stop */
        i += used;
        for (int d = 0; d < MAX_HID_DEV; d++) {
            hid_dev_t *hd = &K.devs[d];
            if (!hd->dev || !hd->midi)
                continue;
            portENTER_CRITICAL(&K.oring_mux);
            uint16_t nh = (uint16_t)((hd->oh + 4) % MIDI_ORING);
            if (nh == hd->ot) {
                K.midi_out_dropped++;
            } else {
                memcpy(hd->oring + hd->oh, pkt, 4);
                hd->oh = nh;
                K.midi_out++;
            }
            portEXIT_CRITICAL(&K.oring_mux);
        }
    }
}

static void midi_out_cb(usb_transfer_t *t)
{
    hid_dev_t *hd = t->context;
    hd->out_busy = false;
}

/* driver task: whatever the ring holds goes out in one transfer, once
 * the last one has landed */
static void pump_midi_out(void)
{
    for (int d = 0; d < MAX_HID_DEV; d++) {
        hid_dev_t *hd = &K.devs[d];
        if (!hd->dev || !hd->midi || hd->out_busy || !hd->out_xfer)
            continue;
        int n = 0;
        portENTER_CRITICAL(&K.oring_mux);
        while (hd->ot != hd->oh && n + 4 <= 64) {
            memcpy(hd->out_xfer->data_buffer + n, hd->oring + hd->ot, 4);
            hd->ot = (uint16_t)((hd->ot + 4) % MIDI_ORING);
            n += 4;
        }
        portEXIT_CRITICAL(&K.oring_mux);
        if (n == 0)
            continue;
        hd->out_xfer->num_bytes = n;
        hd->out_busy = true;
        if (usb_host_transfer_submit(hd->out_xfer) != ESP_OK)
            hd->out_busy = false;
    }
}

static void report_cb(usb_transfer_t *t)
{
    hid_dev_t *hd = t->context;
    if (t->status == USB_TRANSFER_STATUS_COMPLETED) {
        const uint8_t *r = t->data_buffer;
        hd->reports++;
        hd->last_n = t->actual_num_bytes > 8 ? 8 : t->actual_num_bytes;
        memcpy(hd->last, r, hd->last_n);
        if (hd->midi) {
            midi_report(r, t->actual_num_bytes);
        } else if (hd->mouse) {
            mouse_report(hd, r, t->actual_num_bytes);
        } else if (hd->gamepad) {
            if (t->actual_num_bytes >= 14 && r[0] == 0x00)
                gamepad_report(r);
        } else if (t->actual_num_bytes >= 8) {
            keyboard_report(hd, r);
        }
    }
    if (hd->drop) {
        hd->drop = 2;                  /* the flush landed; finish_drops releases */
        return;
    }
    if (hd->dev)
        usb_host_transfer_submit(t);   /* keep listening */
}

static void ctrl_done_cb(usb_transfer_t *t)
{
    usb_host_transfer_free(t);
}

/* interrupt-IN endpoint of the first interface matching (class, sub,
 * proto); sub/proto < 0 means "any". Returns the interface + ep. */
static const usb_intf_desc_t *find_iface(const usb_config_desc_t *cfg,
                                         int cls, int sub, int proto,
                                         const usb_ep_desc_t **ep_out)
{
    const usb_intf_desc_t *want = NULL, *cur = NULL;
    const usb_ep_desc_t *ep = NULL;
    int off = 0;
    const usb_standard_desc_t *d = (const usb_standard_desc_t *)cfg;
    while ((d = usb_parse_next_descriptor(d, cfg->wTotalLength, &off)) != NULL) {
        if (d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_INTERFACE) {
            const usb_intf_desc_t *i = (const usb_intf_desc_t *)d;
            bool match = i->bInterfaceClass == cls &&
                         (sub < 0 || i->bInterfaceSubClass == sub) &&
                         (proto < 0 || i->bInterfaceProtocol == proto);
            cur = match ? i : NULL;
        } else if (cur && !ep &&
                   d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_ENDPOINT) {
            const usb_ep_desc_t *e = (const usb_ep_desc_t *)d;
            if ((e->bEndpointAddress & 0x80) &&
                (e->bmAttributes & USB_BM_ATTRIBUTES_XFERTYPE_MASK) ==
                    USB_BM_ATTRIBUTES_XFER_INT) {
                ep = e;
                want = cur;
            }
        }
    }
    *ep_out = ep;
    return ep ? want : NULL;
}

/* The MIDI streaming interface (audio class 1, subclass 3) and its IN
 * and OUT endpoints -- bulk on every device made this century, but the
 * spec allows interrupt and a few old ones use it, so both are taken.
 * Returns NULL without an IN endpoint: a device that only listens is
 * nothing this driver can hear. */
static const usb_intf_desc_t *find_midi(const usb_config_desc_t *cfg,
                                        const usb_ep_desc_t **in_out,
                                        const usb_ep_desc_t **out_out)
{
    const usb_intf_desc_t *cur = NULL, *want = NULL;
    const usb_ep_desc_t *in = NULL, *out = NULL;
    int off = 0;
    const usb_standard_desc_t *d = (const usb_standard_desc_t *)cfg;
    while ((d = usb_parse_next_descriptor(d, cfg->wTotalLength, &off)) != NULL) {
        if (d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_INTERFACE) {
            const usb_intf_desc_t *i = (const usb_intf_desc_t *)d;
            if (want)
                break;                    /* the first streaming interface won */
            cur = (i->bInterfaceClass == 0x01 && i->bInterfaceSubClass == 0x03) ? i : NULL;
        } else if (cur && d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_ENDPOINT) {
            const usb_ep_desc_t *e = (const usb_ep_desc_t *)d;
            uint8_t type = e->bmAttributes & USB_BM_ATTRIBUTES_XFERTYPE_MASK;
            if (type != USB_BM_ATTRIBUTES_XFER_BULK && type != USB_BM_ATTRIBUTES_XFER_INT)
                continue;
            if ((e->bEndpointAddress & 0x80) && !in) {
                in = e;
                want = cur;
            } else if (!(e->bEndpointAddress & 0x80) && !out) {
                out = e;
                want = cur;
            }
        }
    }
    *in_out = in;
    *out_out = out;
    return in ? want : NULL;
}

/* THE FS CONTROLLER HAS EIGHT HOST CHANNELS, and every device's control
 * pipe plus every claimed endpoint spends one. The hub is two, a
 * keyboard two, a mouse two, and a USB-MIDI device with IN and OUT is
 * three -- nine, so with all four on the hub the last to enumerate has
 * its claim refused ("No more HCD channels available") and, before
 * this, the driver gave up in silence: listed, powered, playing
 * nothing. Hub port order puts the Minilab last every boot. The policy
 * is that an instrument outranks a pointer: a MIDI claim that fails
 * for channels drops the mouse's interface (halt + flush its IN, and
 * release once the cancel has landed, from the task loop), then tries
 * again. The mouse stays LISTED and marked idle, so the Devices tab
 * says why the arrow went. A keyboard is never dropped. */
static hid_dev_t *mouse_to_drop(void)
{
    for (int i = 0; i < MAX_HID_DEV; i++)
        if (K.devs[i].dev && K.devs[i].mouse && !K.devs[i].drop)
            return &K.devs[i];
    return NULL;
}

static void begin_drop(hid_dev_t *hd)
{
    hd->drop = 1;
    uint8_t ep = hd->xfer->bEndpointAddress;
    usb_host_endpoint_halt(hd->dev, ep);
    usb_host_endpoint_flush(hd->dev, ep);   /* the IN comes back CANCELED via report_cb */
}

/* a slot whose cancel has landed: give its channels back, keep its row */
static void finish_drops(void)
{
    for (int i = 0; i < MAX_HID_DEV; i++) {
        hid_dev_t *hd = &K.devs[i];
        if (!hd->dev || hd->drop != 2)
            continue;
        usb_host_endpoint_clear(hd->dev, hd->xfer->bEndpointAddress);
        usb_host_interface_release(K.client, hd->dev, hd->iface);
        usb_host_transfer_free(hd->xfer);
        reg_dev_t *r = reg_find(hd->dev);
        if (r) {
            /* still driven if the device's other half (the keyboard of
             * a keyboard-and-mouse receiver) holds the handle */
            bool other = false;
            for (int j = 0; j < MAX_HID_DEV; j++)
                if (j != i && K.devs[j].dev == hd->dev)
                    other = true;
            r->driven = other;
            r->info.idle = 1;
        }
        bool was_mouse = hd->mouse;
        ESP_LOGW(TAG, "%s dropped: the host port is out of channels",
                 was_mouse ? "mouse" : "device");
        memset(hd, 0, sizeof *hd);           /* the handle stays open in the registry */
        if (was_mouse && K.mice > 0) {
            K.mice--;
            if (K.mice == 0)
                K.mbuttons = 0;
        }
        if (K.retry_addr) {
            uint8_t nt = (uint8_t)((K.addr_tail + 1) % 8);
            if (nt != K.addr_head) {
                K.addr_q[K.addr_tail] = K.retry_addr;
                K.addr_tail = nt;
            }
            K.retry_addr = 0;
        }
    }
}

/* Claim one interface of an open device into a free slot and start its
 * IN: 1 claimed, 0 not (logged), -1 deferred -- a MIDI claim waiting for
 * a mouse to give its channels up, which finish_drops retries. The
 * handle is the caller's either way. */
/* a control request on endpoint 0; cb frees the transfer (ctrl_done_cb
 * when nothing comes back worth reading). An IN's buffer is rounded up
 * to whole 64-byte packets. */
static void ctrl_send(usb_device_handle_t dev, uint8_t type, uint8_t req,
                      uint16_t value, uint16_t index, uint16_t len,
                      usb_transfer_cb_t cb, void *ctx)
{
    usb_transfer_t *ctrl;
    size_t sz = sizeof(usb_setup_packet_t) + ((len + 63) & ~63);
    if (usb_host_transfer_alloc(sz, 0, &ctrl) != ESP_OK)
        return;
    usb_setup_packet_t *s = (usb_setup_packet_t *)ctrl->data_buffer;
    s->bmRequestType = type;
    s->bRequest = req;
    s->wValue = value;
    s->wIndex = index;
    s->wLength = len;
    ctrl->num_bytes = sizeof *s + len;
    ctrl->device_handle = dev;
    ctrl->bEndpointAddress = 0;
    ctrl->callback = cb;
    ctrl->context = ctx;
    if (usb_host_transfer_submit_control(K.client, ctrl) != ESP_OK)
        usb_host_transfer_free(ctrl);
}

#define SET_PROTOCOL_BOOT(dev, iface) \
    ctrl_send(dev, 0x21, 0x0b /* SET_PROTOCOL */, 0 /* boot */, iface, 0, ctrl_done_cb, NULL)

/* a mouse's report descriptor has landed: lay its reports out, or fall
 * back to asking for the boot protocol */
static void rd_done_cb(usb_transfer_t *t)
{
    hid_dev_t *hd = t->context;
    if (hd->dev == t->device_handle && hd->mouse && !hd->ml.ok && !hd->ml.boot) {
        int n = t->actual_num_bytes - (int)sizeof(usb_setup_packet_t);
        if (t->status == USB_TRANSFER_STATUS_COMPLETED && n > 0 &&
            mouse_layout(t->data_buffer + sizeof(usb_setup_packet_t), n, hd)) {
            ESP_LOGI(TAG, "mouse %u: report %u, buttons %u@%u, x %u@%u, y %u@%u, wheel %u@%u",
                     hd->addr, hd->ml.id, hd->ml.btn_n, hd->ml.btn, hd->ml.x_sz, hd->ml.x,
                     hd->ml.y_sz, hd->ml.y, hd->ml.w_sz, hd->ml.w);
        } else {
            ESP_LOGW(TAG, "mouse %u: no usable report descriptor, asking for boot", hd->addr);
            hd->ml.boot = 1;
            SET_PROTOCOL_BOOT(hd->dev, hd->iface);
        }
    }
    usb_host_transfer_free(t);
}

/* the length of an interface's HID report descriptor, from the HID
 * descriptor that follows it in the configuration; 0 if there is none */
static uint16_t hid_rd_len(const usb_config_desc_t *cfg, uint8_t iface)
{
    int off = 0;
    bool in = false;
    const usb_standard_desc_t *d = (const usb_standard_desc_t *)cfg;
    while ((d = usb_parse_next_descriptor(d, cfg->wTotalLength, &off)) != NULL) {
        if (d->bDescriptorType == USB_B_DESCRIPTOR_TYPE_INTERFACE) {
            if (in)
                break;
            in = ((const usb_intf_desc_t *)d)->bInterfaceNumber == iface;
        } else if (in && d->bDescriptorType == 0x21) {
            const uint8_t *h = (const uint8_t *)d;
            return h[0] >= 9 && h[6] == 0x22 ? (uint16_t)(h[7] | (h[8] << 8)) : 0;
        }
    }
    return 0;
}

static int claim_one(usb_device_handle_t dev, uint8_t addr, reg_dev_t *reg,
                     const usb_config_desc_t *cfg, const usb_intf_desc_t *intf, const usb_ep_desc_t *ep,
                     const usb_ep_desc_t *out_ep, bool gamepad, bool midi, bool mouse)
{
    hid_dev_t *hd = NULL;
    for (int i = 0; i < MAX_HID_DEV; i++)
        if (!K.devs[i].dev) {
            hd = &K.devs[i];
            break;
        }
    if (!hd) {
        ESP_LOGW(TAG, "device %u: no free slot for iface %u", addr, intf->bInterfaceNumber);
        return 0;
    }
    uint8_t iface = intf->bInterfaceNumber;
    if (usb_host_interface_claim(K.client, dev, iface, 0) != ESP_OK) {
        /* almost always "No more HCD channels available" (see above) */
        hid_dev_t *m = midi ? mouse_to_drop() : NULL;
        if (m && reg) {
            ESP_LOGW(TAG, "midi %u: no channel left, dropping the mouse for it", addr);
            K.retry_addr = addr;
            begin_drop(m);
            return -1;
        }
        ESP_LOGW(TAG, "device %u: iface %u claim failed (host port out of channels?)",
                 addr, iface);
        return 0;
    }

    uint16_t rd_len = mouse ? hid_rd_len(cfg, iface) : 0;
    /* a bulk IN must be asked for in whole packets, so the buffer IS
     * the endpoint's packet size (64 at Full Speed) */
    uint16_t mps = ep->wMaxPacketSize;
    usb_transfer_t *xfer;
    if (usb_host_transfer_alloc(mps < 8 ? 8 : mps, 0, &xfer) != ESP_OK) {
        usb_host_interface_release(K.client, dev, iface);
        return 0;
    }
    usb_transfer_t *out_xfer = NULL;
    if (midi && out_ep && usb_host_transfer_alloc(64, 0, &out_xfer) != ESP_OK)
        out_xfer = NULL;              /* a keyboard that cannot be written to still plays */
    memset(hd, 0, sizeof *hd);
    hd->dev = dev;
    hd->addr = addr;
    hd->iface = iface;
    hd->xfer = xfer;
    hd->gamepad = gamepad;
    hd->midi = midi;
    hd->mouse = mouse;
    hd->out_xfer = out_xfer;
    if (out_xfer) {
        hd->out_ep = out_ep->bEndpointAddress;
        out_xfer->device_handle = dev;
        out_xfer->bEndpointAddress = hd->out_ep;
        out_xfer->callback = midi_out_cb;
        out_xfer->context = hd;
        out_xfer->timeout_ms = 100;
    }
    xfer->device_handle = dev;
    xfer->bEndpointAddress = ep->bEndpointAddress;
    xfer->num_bytes = mps;
    xfer->callback = report_cb;
    xfer->context = hd;
    xfer->timeout_ms = 0;
    if (usb_host_transfer_submit(xfer) == ESP_OK) {
        if (mouse) {
            K.mbuttons = 0;
            K.mice++;
            /* report protocol, laid out by the descriptor (see ml) */
            ctrl_send(dev, 0x21, 0x0a /* SET_IDLE */, 0, iface, 0, ctrl_done_cb, NULL);
            if (rd_len) {
                ctrl_send(dev, 0x81, 0x06 /* GET_DESCRIPTOR */, 0x2200 /* report */,
                          iface, rd_len, rd_done_cb, hd);
            } else {
                hd->ml.boot = 1;
                SET_PROTOCOL_BOOT(dev, iface);
            }
        } else if (!gamepad && !midi) {
            SET_PROTOCOL_BOOT(dev, iface);    /* a keyboard: the boot report */
        }
        ESP_LOGI(TAG, "%s connected (addr %u, iface %u%s)",
                 midi ? "midi" : mouse ? "mouse" : gamepad ? "gamepad" : "keyboard",
                 addr, iface, midi ? (out_xfer ? ", in+out" : ", in only") : "");
        return 1;
    }
    usb_host_transfer_free(xfer);
    if (out_xfer)
        usb_host_transfer_free(out_xfer);
    usb_host_interface_release(K.client, dev, iface);
    memset(hd, 0, sizeof *hd);
    return 0;
}

static void open_device(uint8_t addr)
{
    hid_dev_t *hd = NULL;
    for (int i = 0; i < MAX_HID_DEV; i++) {
        if (K.devs[i].dev && K.devs[i].addr == addr)
            return;                       /* already open */
        if (!hd && !K.devs[i].dev)
            hd = &K.devs[i];
    }
    /* a retry: the registry already holds this device's handle open */
    reg_dev_t *reg = NULL;
    usb_device_handle_t dev = NULL;
    for (int i = 0; i < USB_INPUT_MAX_DEVS; i++)
        if (K.reg[i].dev && K.reg[i].info.addr == addr && !K.reg[i].driven) {
            reg = &K.reg[i];
            dev = reg->dev;
            break;
        }
    if (!dev && usb_host_device_open(K.client, addr, &dev) != ESP_OK)
        return;
    if (!hd) {                            /* no free HID slot: list it, drive nothing */
        const usb_config_desc_t *cfg;
        if (!reg && (usb_host_get_active_config_descriptor(dev, &cfg) != ESP_OK
                     || !reg_add(dev, addr, cfg)))
            usb_host_device_close(K.client, dev);
        return;
    }
    const usb_config_desc_t *cfg;
    if (usb_host_get_active_config_descriptor(dev, &cfg) != ESP_OK) {
        if (!reg)
            usb_host_device_close(K.client, dev);
        return;
    }
    /* Into the registry whatever it is. A device this driver does not
     * drive keeps its handle OPEN and idle, because DEV_GONE only comes
     * for a device the client holds -- close it and its unplug would
     * never be seen, and the tab would list a mouse for ever. */
    if (!reg)
        reg = reg_add(dev, addr, cfg);

    /* A DEVICE CAN BE A KEYBOARD AND A MOUSE AT ONCE, and both halves
     * are driven: a wireless receiver carries the two, and many mice
     * carry a keyboard interface for their extra buttons. One interface
     * per device, keyboard first, made such a mouse a keyboard that
     * never typed. So the boot keyboard (HID/1/1) and the boot mouse
     * (HID/1/2) are each claimed into a slot of their own, sharing the
     * handle; failing both, an XInput gamepad (ff/5d), else a USB-MIDI
     * streaming interface (audio/3). */
    int got = 0;
    const usb_ep_desc_t *ep = NULL, *out_ep = NULL;
    const usb_intf_desc_t *kbd = find_iface(cfg, USB_CLASS_HID, 1, 1, &ep);
    if (kbd && claim_one(dev, addr, reg, cfg, kbd, ep, NULL, false, false, false) > 0)
        got++;
    const usb_ep_desc_t *mep = NULL;
    const usb_intf_desc_t *mse = find_iface(cfg, USB_CLASS_HID, 1, 2, &mep);
    if (mse && claim_one(dev, addr, reg, cfg, mse, mep, NULL, false, false, true) > 0)
        got++;
    if (!kbd && !mse) {
        bool gamepad = false, midi = false;
        const usb_intf_desc_t *intf = find_iface(cfg, 0xff, 0x5d, -1, &ep);
        gamepad = intf != NULL;
        if (!intf) {
            intf = find_midi(cfg, &ep, &out_ep);
            midi = intf != NULL;
        }
        if (!intf) {
            ESP_LOGW(TAG, "device %u: no keyboard, mouse, XInput or MIDI interface", addr);
            if (!reg)
                usb_host_device_close(K.client, dev);   /* no row to remember it by */
            return;
        }
        int r = claim_one(dev, addr, reg, cfg, intf, ep, out_ep, gamepad, midi, false);
        if (r < 0)
            return;                       /* finish_drops re-queues this address */
        if (r > 0)
            got++;
    }
    if (got) {
        if (reg) {
            reg->driven = true;
            reg->info.idle = 0;
        }
    } else if (reg) {
        reg->info.idle = 1;
    } else {
        usb_host_device_close(K.client, dev);
    }
}

static void client_cb(const usb_host_client_event_msg_t *msg, void *arg)
{
    (void)arg;
    if (msg->event == USB_HOST_CLIENT_EVENT_NEW_DEV) {
        uint8_t nt = (uint8_t)((K.addr_tail + 1) % 8);
        if (nt != K.addr_head) {   /* drop only if the ring is full */
            K.addr_q[K.addr_tail] = msg->new_dev.address;
            K.addr_tail = nt;
        }
    } else if (msg->event == USB_HOST_CLIENT_EVENT_DEV_GONE) {
        reg_dev_t *r = reg_find(msg->dev_gone.dev_hdl);
        if (r) {
            bool driven = r->driven;
            portENTER_CRITICAL(&K.reg_mux);
            r->dev = NULL;
            portEXIT_CRITICAL(&K.reg_mux);
            if (!driven) {
                usb_host_device_close(K.client, msg->dev_gone.dev_hdl);
                return;                       /* nothing below holds it */
            }
        }
        /* a keyboard-and-mouse device holds two slots on one handle:
         * release every interface, close the handle once */
        bool held = false;
        for (int i = 0; i < MAX_HID_DEV; i++) {
            hid_dev_t *hd = &K.devs[i];
            if (hd->dev != msg->dev_gone.dev_hdl)
                continue;
            held = true;
            usb_host_interface_release(K.client, hd->dev, hd->iface);
            if (hd->xfer)
                usb_host_transfer_free(hd->xfer);
            if (hd->out_xfer)
                usb_host_transfer_free(hd->out_xfer);
            bool was_gamepad = hd->gamepad, was_midi = hd->midi, was_mouse = hd->mouse;
            ESP_LOGI(TAG, "%s disconnected",
                     was_midi ? "midi" : was_mouse ? "mouse" : was_gamepad ? "gamepad" : "keyboard");
            memset(hd, 0, sizeof *hd);
            if (was_mouse) {
                if (K.mice > 0)
                    K.mice--;
                if (K.mice == 0)
                    K.mbuttons = 0;       /* a button held as it left is not held */
            } else if (was_gamepad) {
                surf_pad_reset(0);
            } else if (!was_midi) {
                push_held();
            }
        }
        if (held)
            usb_host_device_close(K.client, msg->dev_gone.dev_hdl);
    }
}

/* typematic repeats: push a repeat event per held keyboard (350 ms
 * delay, ~18 Hz) from the driver task */
static void pump_repeats(void)
{
    int64_t now = esp_timer_get_time();
    for (int d = 0; d <= MAX_HID_DEV; d++) {
        hid_dev_t *hd = d < MAX_HID_DEV ? &K.devs[d] : &kbd_dock;
        if ((d < MAX_HID_DEV && !hd->dev) || hd->gamepad || !hd->held_usage)
            continue;
        if (now - hd->held_since_us > KBD_REPEAT_DELAY_US &&
            now - hd->last_rep_us > KBD_REPEAT_RATE_US) {
            hd->last_rep_us = now;
            emit_usage(hd->held_usage, hd->held_mods);
        }
    }
}

#ifdef TULIP_USB_HOST_DEBUG
/* A DIAGNOSTIC KNOB, off by default: tee the ESP log's USB-host lines
 * into the gadget's in-memory ring (c_usb.log()) and raise the host
 * stack's tags to DEBUG. The ring is what makes it useful: a hub port
 * enumerates in the first three seconds after reset, before the Mac
 * has re-opened the board's serial port, so a serial listener sees
 * only the tail. To turn it on, add to micropython.cmake:
 *   idf_component_get_property(l usb COMPONENT_LIB)
 *   target_compile_definitions(${l} PRIVATE LOG_LOCAL_LEVEL=4)
 *   target_compile_definitions(usermod_surfer INTERFACE TULIP_USB_HOST_DEBUG=1)
 * (+10 KB of flash, and D lines on the serial console at every plug).
 * It is how a hub port that never answered the first GET_DESCRIPTOR was
 * told apart from a device the driver could not drive -- CLAUDE.md,
 * the host-port MIDI paragraph. */
#include <stdarg.h>
#include <stdio.h>
extern int tulip_tusb_printf(const char *fmt, ...);
static vprintf_like_t prev_vprintf;
static int tee_vprintf(const char *fmt, va_list ap)
{
    va_list ap2;
    va_copy(ap2, ap);
    char line[200];
    int n = vsnprintf(line, sizeof line, fmt, ap2);
    va_end(ap2);
    if (n > 0 && (strstr(line, "USBH") || strstr(line, "ENUM") || strstr(line, "HUB")
                  || strstr(line, "EXT_") || strstr(line, "HCD") || strstr(line, "tulip_usb")))
        tulip_tusb_printf("%s", line);
    return prev_vprintf ? prev_vprintf(fmt, ap) : 0;
}
#endif

/* THE ON-BOARD HUB MUST NEVER STAY GONE. On the ELECROW_V1 the CH334F is
 * soldered to the FS host port, so "no devices at all" can only mean the
 * hub dropped off. Found 2026-12-14 after the low-battery test: the
 * supply sagged, the hub went away and came back, and the host listed
 * nothing until a reboot -- not even the hub -- while a deliberate hub
 * reset recovers by itself in four seconds. IDF's root port has a path
 * that never retries: a device that connects but fails its reset or
 * enumeration leaves the port DISABLED with the device still attached,
 * and only a disconnect (which a hub that stays powered never makes)
 * moves it on. So: nothing listed for HUB_GONE_US, power-cycle the root
 * port and pulse the hub's reset (GPIO 28), and back off between tries
 * so a hub that is truly dead costs one cycle every HUB_RETRY_US. */
#ifdef BOARD_HUB_RST
#define HUB_GONE_US  3000000
#define HUB_BOOT_US  15000000   /* before the hub has ever been seen */
#define HUB_RETRY_US 10000000
#define HUB_OFF_US   200000
static uint32_t hub_recoveries, hub_power_fails;

/* TWO PHASES, ACROSS PASSES OF THE TASK LOOP, and the first version that
 * did it in one call stranded the port for the session: powering the root
 * port off raises a disconnect event, IDF's hcd_port_command() refuses
 * every command while an event is unhandled, and the event is only handled
 * by usb_host_lib_handle_events() -- on the NEXT pass of this same loop. So
 * a power-on 50 ms after the power-off came back ESP_ERR_INVALID_STATE,
 * the port stayed unpowered (HPRT PrtPwr 0), and every later cycle repeated
 * it. Now: off + reset low, let the loop handle the event, then reset high
 * + on, retried each pass until IDF takes it. And the watchdog waits
 * HUB_BOOT_US for a hub it has never seen, so a slow first enumeration at
 * boot is not cut off at three seconds. */
static void hub_watch(void)
{
    static int64_t empty_since, last_try, off_at, boot_at;
    static bool seen;
    int64_t now = esp_timer_get_time();
    if (!boot_at)
        boot_at = now;
    if (off_at) {
        if (now - off_at < HUB_OFF_US)
            return;
        gpio_set_level(BOARD_HUB_RST, 1);
        esp_err_t r = usb_host_lib_set_root_port_power(true);
        if (r == ESP_OK) {
            off_at = 0;
        } else {
            hub_power_fails++;
            if (hub_power_fails < 20 || (hub_power_fails % 100) == 0)
                ESP_LOGW(TAG, "root port power on: %s", esp_err_to_name(r));
        }
        return;
    }
    uint8_t addrs[8];
    int n = 0;
    if (usb_host_device_addr_list_fill(sizeof addrs, addrs, &n) != ESP_OK)
        return;
    if (n > 0) {
        empty_since = 0;
        seen = true;
        return;
    }
    if (!empty_since) {
        empty_since = now;
        return;
    }
    if (now - empty_since < HUB_GONE_US ||
        (!seen && now - boot_at < HUB_BOOT_US) ||
        (last_try && now - last_try < HUB_RETRY_US))
        return;
    last_try = now;
    hub_recoveries++;
    ESP_LOGW(TAG, "no USB devices: power-cycling the root port and the hub");
    usb_host_lib_set_root_port_power(false);
    gpio_set_level(BOARD_HUB_RST, 0);
    off_at = now;
}

uint32_t usb_input_hub_power_fails(void) { return hub_power_fails; }
uint32_t usb_input_hub_recoveries(void) { return hub_recoveries; }
#else
uint32_t usb_input_hub_recoveries(void) { return 0; }
uint32_t usb_input_hub_power_fails(void) { return 0; }
#endif

#if BOARD_USB_HOST_HS
/* FSLSSupp in HCFG must be set before every port reset, and a core soft
 * reset (the root port's recovery after a disconnect) clears it -- so it
 * is put back whenever the port is not enabled, which is cheap and is
 * what IDF's newer HAL does for its fsls_only flag (that flag needs a
 * HAL hook IDF 5.5 does not have). tulipcc's Tab5 port, verbatim. */
static void force_fs(void)
{
    if (!USB_DWC_HS.hprt_reg.prtena && !USB_DWC_HS.hcfg_reg.fslssupp)
        USB_DWC_HS.hcfg_reg.fslssupp = 1;
}
#endif

static void usb_task(void *arg)
{
    (void)arg;
#ifdef TULIP_USB_HOST_DEBUG
    prev_vprintf = esp_log_set_vprintf(tee_vprintf);
    for (const char **t = (const char *[]){"USBH", "ENUM", "HUB", "EXT_HUB", "EXT_PORT", "HCD DWC", "USB HOST", TAG, NULL}; *t; t++)
        esp_log_level_set(*t, ESP_LOG_DEBUG);
#endif
#if BOARD_USB_HOST_HS
    /* THE TAB5'S USB-A IS THE HIGH-SPEED CONTROLLER (peripheral 0, the
     * UTMI PHY) -- its FS PHY pins are the codec's I2S -- and its 5V is a
     * switch on an IO expander. Two things follow, both from tulipcc's
     * Tab5 port, which measured them:
     *
     * - VBUS OFF FIRST, for a second, and on only once the host is
     *   listening. A device plugged in before boot announces itself once,
     *   when VBUS arrives; into a port not yet installed that edge is
     *   lost and the device never enumerates. A KORG microKEY-37 also
     *   rode out 130 and 300 ms off and came back half-initialised; 1000
     *   worked.
     * - THE PORT RUNS FULL-SPEED ONLY (force_fs below): IDF's hub driver
     *   has no transaction translator, so a keyboard behind a hub that
     *   came up at High Speed is refused. With FSLSSupp set a hub falls
     *   back to Full Speed and needs no TT. */
    tab5_usb_vbus(false);
    int64_t vbus_off_at = esp_timer_get_time();
    /* NOT force_fs() yet: until usb_host_install has clocked the
     * controller, touching HCFG/HPRT is a load access fault (measured:
     * MTVAL 0x50000440, the HPRT register). It goes on before VBUS does,
     * which is before any device can connect and be reset. */
    usb_host_config_t host_cfg = {.intr_flags = 0, .peripheral_map = BIT0};
#else
    /* peripheral 1 = the P4's Full-Speed OTG, internal PHY on GPIO
     * 26/27 (LCD backlight/reset are on GPIO 4/5 to free them). */
    usb_host_config_t host_cfg = {.intr_flags = 0, .peripheral_map = BIT1};
#endif
    if (usb_host_install(&host_cfg) != ESP_OK) {
        ESP_LOGE(TAG, "usb_host_install failed");
        vTaskDelete(NULL);
        return;
    }
    usb_host_client_config_t cli_cfg = {
        .max_num_event_msg = 8,
        .async = {.client_event_callback = client_cb},
    };
    if (usb_host_client_register(&cli_cfg, &K.client) != ESP_OK) {
        ESP_LOGE(TAG, "client register failed");
        vTaskDelete(NULL);
        return;
    }
#if BOARD_USB_HOST_HS
    int64_t off_for = esp_timer_get_time() - vbus_off_at;
    if (off_for < 1000000)
        vTaskDelay(pdMS_TO_TICKS((1000000 - off_for) / 1000));
    force_fs();
    tab5_usb_vbus(true);
    ESP_LOGI(TAG, "USB host up (HS peripheral 0, run Full-Speed)");
#else
    ESP_LOGI(TAG, "USB host up (FS peripheral 1)");
#endif
#ifdef BOARD_HUB_RST
    /* the hub's reset line was left floating (it read low); drive it
     * high so the hub is out of reset on purpose, not by luck */
    gpio_config_t hr = {.pin_bit_mask = 1ULL << BOARD_HUB_RST,
                        .mode = GPIO_MODE_OUTPUT};
    gpio_config(&hr);
    gpio_set_level(BOARD_HUB_RST, 1);
#endif
    for (;;) {
        uint32_t flags;
#if BOARD_USB_HOST_HS
        force_fs();
#endif
        usb_host_lib_handle_events(1, &flags);
        usb_host_client_handle_events(K.client, 1);
        finish_drops();
        while (K.addr_head != K.addr_tail) {
            uint8_t a = K.addr_q[K.addr_head];
            K.addr_head = (uint8_t)((K.addr_head + 1) % 8);
            open_device(a);
        }
        {
            uint8_t r[8];
            while (tab5_kbd_take(r))
                keyboard_report(&kbd_dock, r);
        }
        pump_repeats();
        pump_midi_out();
#ifdef BOARD_HUB_RST
        hub_watch();
#endif
    }
}

/* AMY is running: MIDI may be handed to it, and its output hook is
 * ours to chain. Called from tulip_amy_start() after amy_start() --
 * after the gadget's usb_gadget_amy_up(), so this hook calls the
 * gadget's, which calls amy's own. The same reason midi_q_install()
 * waits: amy_start() overwrites the hook slots. */
void usb_input_amy_up(void)
{
    static bool hooked;
    if (hooked)
        return;
    hooked = true;
    midi_out_prev = amy_global.config.amy_external_midi_output_hook;
    amy_global.config.amy_external_midi_output_hook = midi_out_hook;
    K.amy_up = true;
}

void usb_input_init(void)
{
    static bool started;
    if (started)
        return;
    started = true;
    xTaskCreate(usb_task, "tulip_usb", 4096, NULL, 5, NULL);
    tab5_kbd_start();             /* a no-op on every other board */
}
