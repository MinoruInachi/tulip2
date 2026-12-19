/* tulip2 USB-host input driver: reads USB HID keyboards + XInput
 * gamepads and PUSHES abstract input into surfer's feed API
 * (surf_key_* and surf_pad_* in surfer.h). surfer never learns it was
 * USB. Start the driver task once at boot. */
#ifndef TULIP_USB_INPUT_H
#define TULIP_USB_INPUT_H

#include <stdbool.h>
#include <stdint.h>

void usb_input_init(void);

/* AMY is running: a MIDI device on this port may play it, and AMY's
 * output hook is chained so it hears what AMY sends. Called once from
 * tulip_amy_start() after amy_start(), after usb_gadget_amy_up(). */
void usb_input_amy_up(void);

/* THE MOUSE, as a pointer in screen pixels plus its buttons (bit 0 left,
 * 1 right, 2 middle); false when no mouse is on the port. The panel
 * port reads it into surfer's touch feed and tulip.py draws the arrow.
 * bounds() is what the position is clamped to -- the screen, once the
 * port knows it. */
bool usb_input_mouse(int *x, int *y, uint8_t *buttons);
void usb_input_mouse_bounds(int w, int h);

/* A mouse that is NOT on the USB host port -- a Bluetooth LE one, from
 * python/bt.py -- moves the SAME pointer: present() counts it in or out
 * (usb_input_mouse() answers true while any mouse is), and move() is a
 * report's worth of deltas, buttons and wheel, applied exactly as a
 * boot-protocol report is. So the arrow, a click as a touch and the
 * wheel need nothing new anywhere above this. */
void usb_input_mouse_present(bool on);
void usb_input_mouse_move(int dx, int dy, uint8_t buttons, int wheel);

/* MIDI on the host port, counted: messages in, sysex dropped on the
 * way in, packets queued out, packets dropped for a full ring. */
/* times the on-board hub was found gone and power-cycled (ELECROW_V1) */
uint32_t usb_input_hub_recoveries(void);
uint32_t usb_input_hub_power_fails(void);
void usb_input_midi_stats(uint32_t *in, uint32_t *sysex_dropped,
                          uint32_t *out, uint32_t *out_dropped);
/* the host port as text: interfaces of every device, reports per slot */
int usb_input_debug(char *buf, int len);

/* EVERYTHING ON THE HOST PORT, driven or not. The driver only DRIVES a
 * boot keyboard, an XInput pad and a USB-MIDI device, but it keeps every
 * device that enumerates in a registry -- a mouse, a stick it does not
 * understand -- so settings' Devices tab can say what is plugged in. Classified from the interface descriptors, no strings
 * fetched; a name is a control transfer this driver does not need. */
enum {
    USB_INPUT_KIND_OTHER = 0, USB_INPUT_KIND_KEYBOARD, USB_INPUT_KIND_MOUSE,
    USB_INPUT_KIND_GAMEPAD, USB_INPUT_KIND_HID, USB_INPUT_KIND_MIDI,
    USB_INPUT_KIND_AUDIO, USB_INPUT_KIND_STORAGE, USB_INPUT_KIND_SERIAL,
    USB_INPUT_KIND_HUB,
};
#define USB_INPUT_MAX_DEVS 8

typedef struct {
    uint8_t  addr, kind;
    uint16_t vid, pid;
    uint8_t  idle;      /* 1: enumerated, not driven -- the host port ran out of channels */
} usb_input_dev_t;

/* Copy the registry out; returns how many. Safe from any task. */
int usb_input_devices(usb_input_dev_t *out, int max);
const char *usb_input_kind_name(uint8_t kind);

#endif /* TULIP_USB_INPUT_H */
