#define MICROPY_HW_BOARD_NAME "tulip2 (ESP32-P4-Function-EV)"
#define MICROPY_HW_MCU_NAME   "ESP32P4"

// The P4 has no radio of its own; both EV boards carry an ESP32-C6 over
// SDIO running ESP-Hosted, and esp_wifi_remote presents the ordinary
// esp_wifi API on this side — so network.WLAN is the real thing. See
// sdkconfig.wifi for what is enabled and what is deliberately not.
#define MICROPY_PY_NETWORK_WLAN  (1)
// Bluetooth is ON: NimBLE over the C6 (sdkconfig.wifi has the story),
// MicroPython's `bluetooth` module on top, python/bt.py driving a BLE
// keyboard into surfer's key queue.
#define MICROPY_PY_BLUETOOTH     (1)
#define MICROPY_PY_ESPNOW        (0)

// MicroPython's OWN USB device stack stays off: the FS OTG port is the
// keyboard's HOST (drivers/usb_input.c), and the HS OTG port is tulip2's
// GADGET (drivers/usb_gadget.c) -- a CDC terminal, MIDI and a UAC2 sound
// card driven by tulip2's own tinyusb configuration, which is included
// HERE because this header is the one place the tinyusb library, the
// driver and MicroPython all read. The REPL's serial console is still
// USB-Serial-JTAG; the gadget's CDC is a second one. See
// drivers/usb_gadget_cfg.h for why MicroPython's stack cannot carry it.
#define MICROPY_HW_ENABLE_USBDEV (0)
#include "usb_gadget_cfg.h"

#define MICROPY_HW_ENABLE_SDCARD (1)
#define MICROPY_HW_ENABLE_UART_REPL (1)

#ifndef USB_SERIAL_JTAG_PACKET_SZ_BYTES
#define USB_SERIAL_JTAG_PACKET_SZ_BYTES (64)
#endif
