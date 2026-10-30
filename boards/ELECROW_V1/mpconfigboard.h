// ELECROW_V1: the 9.0" CrowPanel Advanced with the AMYboard analog
// section (Elecrow schematic 2026-10-13). P4X silicon, so everything
// else is TULIP_P4's; the pins that differ live in drivers/board.h.
#include "../TULIP_P4/mpconfigboard.h"

#undef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "tulip2 (Elecrow V1)"

#undef MICROPY_HW_MCU_NAME
#define MICROPY_HW_MCU_NAME   "ESP32P4 rev3"
