// TULIP_P4X: the ESP32-P4X-Function-EV-Board (chip rev v3.1). Identical
// to TULIP_P4 except for the board name — the revision difference is all
// in sdkconfig.rev3.
#include "../TULIP_P4/mpconfigboard.h"

#undef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "tulip5 (ESP32-P4X-Function-EV)"

#undef MICROPY_HW_MCU_NAME
#define MICROPY_HW_MCU_NAME   "ESP32P4 rev3"
