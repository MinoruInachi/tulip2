/* tulip5 USB-host input driver: reads USB HID keyboards + XInput
 * gamepads and PUSHES abstract input into surfer's feed API
 * (surf_key_* and surf_pad_* in surfer.h). surfer never learns it was
 * USB. Start the driver task once at boot. */
#ifndef TULIP_USB_INPUT_H
#define TULIP_USB_INPUT_H

void usb_input_init(void);

#endif /* TULIP_USB_INPUT_H */
