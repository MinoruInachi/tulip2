/* The USB gadget: Tulip 5 as a DEVICE on the P4's High-Speed OTG port.
 * See usb_gadget.c. Both are no-ops on a USB=none build. */
#ifndef TULIP_USB_GADGET_H
#define TULIP_USB_GADGET_H

/* Bring the device stack up on its own task. Called from the port's
 * init beside usb_input_init(), which is the HOST on the other port. */
void usb_gadget_init(void);

/* AMY is running: take its MIDI-out and audio hooks. Called ONCE from
 * tulip_amy_start() after amy_start(), for midi_q_install()'s reason --
 * amy_start() overwrites hook slots, so a hook set in the config
 * beforehand is not a hook. */
void usb_gadget_amy_up(void);

#endif
