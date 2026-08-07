/* tulip5 USB-host input driver. Reads USB HID keyboards + XInput
 * gamepads (raw usb_host API, no managed components — builds inside the
 * MicroPython esp32 port) and pushes ABSTRACT input into surfer's feed
 * API: keyboards -> surf_key_event / surf_key_set_held, XInput pads ->
 * surf_pad_*. surfer never sees USB. Several devices at once (keyboard
 * AND gamepad behind a hub); runs on the P4's Full-Speed OTG
 * (peripheral 1, GPIO 26/27) so a hub enumerates at FS and needs no
 * Transaction Translator. */
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "usb/usb_host.h"

#include "surfer.h"       /* surf_key_* + surf_pad_* feed API */
#include "usb_input.h"

/* py/runtime.h drags in the whole MP config; this one prototype is all
 * the driver needs (safe to call from any task, like the UART ISR does) */
extern void mp_sched_keyboard_interrupt(void);

#define TAG "tulip_usb"
#define MAX_HID_DEV 4

typedef struct {
    usb_device_handle_t dev;      /* NULL = free slot */
    uint8_t             addr;
    uint8_t             iface;
    usb_transfer_t     *xfer;
    bool                gamepad;  /* else boot keyboard */
    /* keyboard state (HID boot reports carry state, not repeats) */
    uint8_t             prev[6];
    uint8_t             mods;
    uint8_t             held_usage, held_mods;
    int64_t             held_since_us, last_rep_us;
} hid_dev_t;

static struct {
    usb_host_client_handle_t client;
    uint8_t                  addr_q[8];
    volatile uint8_t         addr_head, addr_tail;
    hid_dev_t                devs[MAX_HID_DEV];
} K;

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
    for (int d = 0; d < MAX_HID_DEV && n < 8; d++) {
        hid_dev_t *hd = &K.devs[d];
        if (!hd->dev || hd->gamepad)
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

static void report_cb(usb_transfer_t *t)
{
    hid_dev_t *hd = t->context;
    if (t->status == USB_TRANSFER_STATUS_COMPLETED) {
        const uint8_t *r = t->data_buffer;
        if (hd->gamepad) {
            if (t->actual_num_bytes >= 14 && r[0] == 0x00)
                gamepad_report(r);
        } else if (t->actual_num_bytes >= 8) {
            keyboard_report(hd, r);
        }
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

static void open_device(uint8_t addr)
{
    hid_dev_t *hd = NULL;
    for (int i = 0; i < MAX_HID_DEV; i++) {
        if (K.devs[i].dev && K.devs[i].addr == addr)
            return;                       /* already open */
        if (!hd && !K.devs[i].dev)
            hd = &K.devs[i];
    }
    if (!hd)
        return;                           /* no free slot */

    usb_device_handle_t dev;
    if (usb_host_device_open(K.client, addr, &dev) != ESP_OK)
        return;
    const usb_config_desc_t *cfg;
    if (usb_host_get_active_config_descriptor(dev, &cfg) != ESP_OK) {
        usb_host_device_close(K.client, dev);
        return;
    }

    /* boot keyboard (HID/1/1), else XInput gamepad (ff/5d, any proto) */
    const usb_ep_desc_t *ep = NULL;
    const usb_intf_desc_t *intf = find_iface(cfg, USB_CLASS_HID, 1, 1, &ep);
    bool gamepad = false;
    if (!intf) {
        intf = find_iface(cfg, 0xff, 0x5d, -1, &ep);
        gamepad = true;
    }
    if (!intf) {
        ESP_LOGW(TAG, "device %u: no keyboard or XInput interface", addr);
        usb_host_device_close(K.client, dev);
        return;
    }
    uint8_t iface = intf->bInterfaceNumber;
    if (usb_host_interface_claim(K.client, dev, iface, 0) != ESP_OK) {
        usb_host_device_close(K.client, dev);
        return;
    }

    if (!gamepad) {
        /* SET_PROTOCOL(boot): fire and forget */
        usb_transfer_t *ctrl;
        if (usb_host_transfer_alloc(sizeof(usb_setup_packet_t), 0, &ctrl) == ESP_OK) {
            usb_setup_packet_t *s = (usb_setup_packet_t *)ctrl->data_buffer;
            s->bmRequestType = 0x21;
            s->bRequest = 0x0b;   /* SET_PROTOCOL */
            s->wValue = 0;        /* boot */
            s->wIndex = iface;
            s->wLength = 0;
            ctrl->num_bytes = sizeof *s;
            ctrl->device_handle = dev;
            ctrl->bEndpointAddress = 0;
            ctrl->callback = ctrl_done_cb;
            ctrl->context = NULL;
            if (usb_host_transfer_submit_control(K.client, ctrl) != ESP_OK)
                usb_host_transfer_free(ctrl);
        }
    }

    uint16_t mps = ep->wMaxPacketSize;
    usb_transfer_t *xfer;
    if (usb_host_transfer_alloc(mps < 8 ? 8 : mps, 0, &xfer) != ESP_OK) {
        usb_host_interface_release(K.client, dev, iface);
        usb_host_device_close(K.client, dev);
        return;
    }
    memset(hd, 0, sizeof *hd);
    hd->dev = dev;
    hd->addr = addr;
    hd->iface = iface;
    hd->xfer = xfer;
    hd->gamepad = gamepad;
    xfer->device_handle = dev;
    xfer->bEndpointAddress = ep->bEndpointAddress;
    xfer->num_bytes = mps;
    xfer->callback = report_cb;
    xfer->context = hd;
    xfer->timeout_ms = 0;
    if (usb_host_transfer_submit(xfer) == ESP_OK) {
        ESP_LOGI(TAG, "%s connected (addr %u, iface %u)",
                 gamepad ? "gamepad" : "keyboard", addr, iface);
        return;
    }
    usb_host_transfer_free(xfer);
    usb_host_interface_release(K.client, dev, iface);
    usb_host_device_close(K.client, dev);
    memset(hd, 0, sizeof *hd);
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
        for (int i = 0; i < MAX_HID_DEV; i++) {
            hid_dev_t *hd = &K.devs[i];
            if (hd->dev != msg->dev_gone.dev_hdl)
                continue;
            usb_host_interface_release(K.client, hd->dev, hd->iface);
            usb_host_device_close(K.client, hd->dev);
            if (hd->xfer)
                usb_host_transfer_free(hd->xfer);
            bool was_gamepad = hd->gamepad;
            ESP_LOGI(TAG, "%s disconnected", was_gamepad ? "gamepad" : "keyboard");
            memset(hd, 0, sizeof *hd);
            if (was_gamepad)
                surf_pad_reset(0);
            else
                push_held();
            break;
        }
    }
}

/* typematic repeats: push a repeat event per held keyboard (350 ms
 * delay, ~18 Hz) from the driver task */
static void pump_repeats(void)
{
    int64_t now = esp_timer_get_time();
    for (int d = 0; d < MAX_HID_DEV; d++) {
        hid_dev_t *hd = &K.devs[d];
        if (!hd->dev || hd->gamepad || !hd->held_usage)
            continue;
        if (now - hd->held_since_us > KBD_REPEAT_DELAY_US &&
            now - hd->last_rep_us > KBD_REPEAT_RATE_US) {
            hd->last_rep_us = now;
            emit_usage(hd->held_usage, hd->held_mods);
        }
    }
}

static void usb_task(void *arg)
{
    (void)arg;
    /* peripheral 1 = the P4's Full-Speed OTG, internal PHY on GPIO
     * 26/27 (LCD backlight/reset are on GPIO 4/5 to free them). */
    usb_host_config_t host_cfg = {.intr_flags = 0, .peripheral_map = BIT1};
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
    ESP_LOGI(TAG, "USB host up (FS peripheral 1)");
    for (;;) {
        uint32_t flags;
        usb_host_lib_handle_events(1, &flags);
        usb_host_client_handle_events(K.client, 1);
        while (K.addr_head != K.addr_tail) {
            uint8_t a = K.addr_q[K.addr_head];
            K.addr_head = (uint8_t)((K.addr_head + 1) % 8);
            open_device(a);
        }
        pump_repeats();
    }
}

void usb_input_init(void)
{
    static bool started;
    if (started)
        return;
    started = true;
    xTaskCreate(usb_task, "tulip_usb", 4096, NULL, 5, NULL);
}
