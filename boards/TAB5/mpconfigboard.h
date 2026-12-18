// TAB5: M5Stack Tab5. ESP32-P4 rev v1.x, so everything is TULIP_P4's;
// the pins that differ live in drivers/board.h. The HS USB controller is
// the USB-A HOST here (drivers/usb_input.c), so the gadget is built out
// (the Makefile pins USB=none) and MicroPython's own device stack stays
// off as it does on every board.
#include "../TULIP_P4/mpconfigboard.h"

#undef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "tulip2 (M5Stack Tab5)"
