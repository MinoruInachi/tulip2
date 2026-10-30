set(IDF_TARGET esp32p4)

# ELECROW_V1: Elecrow's first Tulip 2 board, the 9.0" CrowPanel Advanced
# with the AMYboard analog section added (schematic of 2026-10-13). P4X
# silicon (P4NRW32, rev v3.x), so it is TULIP_P4X's config with the
# radio's pins redone on top -- sdkconfig.elecrow, LAST, so it wins.
#
# The pins that differ in C are drivers/board.h, selected by
# micropython.cmake on this board's NAME.
set(SDKCONFIG_DEFAULTS
    boards/sdkconfig.base
    boards/sdkconfig.p4
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.surfer
    boards/sdkconfig.p4_wifi_common
    boards/sdkconfig.p4_wifi_c6
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.wifi
    ${MICROPY_BOARD_DIR}/../TULIP_P4X/sdkconfig.rev3
    ${MICROPY_BOARD_DIR}/sdkconfig.elecrow
)

set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)
