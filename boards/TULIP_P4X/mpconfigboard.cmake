set(IDF_TARGET esp32p4)

# Same board as TULIP_P4 apart from the silicon revision, so the shared
# config is referenced in place — one source of truth for PSRAM, flash,
# partitions, USB hub and run-time stats.
set(SDKCONFIG_DEFAULTS
    boards/sdkconfig.base
    boards/sdkconfig.p4
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.surfer
    boards/sdkconfig.p4_wifi_common
    boards/sdkconfig.p4_wifi_c6
    ${MICROPY_BOARD_DIR}/../TULIP_P4/sdkconfig.wifi
    ${MICROPY_BOARD_DIR}/sdkconfig.rev3
)

set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)
