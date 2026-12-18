set(IDF_TARGET esp32p4)

# TAB5: M5Stack Tab5. ESP32-P4 rev v1.x silicon (the unit here reports
# v1.3), 16 MB flash, 32 MB PSRAM -- so it is TULIP_P4's config, rev1
# toolchain and all, with the radio's pins redone on top in
# sdkconfig.tab5, LAST, so it wins.
#
# The pins that differ in C are drivers/board.h, selected by
# micropython.cmake on this board's NAME; the panel, touch, codec and
# IO expanders are drivers/port_p4.c and drivers/tab5.c.
set(SDKCONFIG_DEFAULTS
    boards/sdkconfig.base
    boards/sdkconfig.p4
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.surfer
    boards/sdkconfig.p4_wifi_common
    boards/sdkconfig.p4_wifi_c6
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.wifi
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.rev1
    ${MICROPY_BOARD_DIR}/sdkconfig.tab5
)

set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)
