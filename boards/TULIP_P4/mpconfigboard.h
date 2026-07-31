#define MICROPY_HW_BOARD_NAME "tulip5 (ESP32-P4-Function-EV)"
#define MICROPY_HW_MCU_NAME   "ESP32P4"

// The P4 has no radio of its own; both EV boards carry an ESP32-C6 over
// SDIO running ESP-Hosted, and esp_wifi_remote presents the ordinary
// esp_wifi API on this side — so network.WLAN is the real thing. See
// sdkconfig.wifi for what is enabled and what is deliberately not.
#define MICROPY_PY_NETWORK_WLAN  (1)
// Bluetooth is off in sdkconfig.wifi too: nothing here uses it and the
// 6 MiB app partition was already 5.4 MB full before WiFi went in.
#define MICROPY_PY_BLUETOOTH     (0)
#define MICROPY_PY_ESPNOW        (0)

// the OTG port is surfer's USB *host* (keyboard); MP must not claim the
// PHY for a CDC device — the REPL uses USB-Serial-JTAG / UART instead
#define MICROPY_HW_ENABLE_USBDEV (0)

#define MICROPY_HW_ENABLE_SDCARD (1)
#define MICROPY_HW_ENABLE_UART_REPL (1)

#ifndef USB_SERIAL_JTAG_PACKET_SZ_BYTES
#define USB_SERIAL_JTAG_PACKET_SZ_BYTES (64)
#endif
