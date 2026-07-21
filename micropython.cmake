# tulip5 device build (ESP32-P4): the surfer UI library + tulip5's own
# hardware drivers, as one MicroPython user C module. Built by
# `make esp32-p4`. surfer is a pure lib here — core + hal + the `surfer`
# Python module; the USB/i2c/panel drivers are tulip5's.
set(TULIP_DIR ${CMAKE_CURRENT_LIST_DIR})
set(SURFER_DIR ${TULIP_DIR}/surfer)
set(SURFER_MOD_DIR ${SURFER_DIR}/bindings/surfer)
set(DRIVERS_DIR ${TULIP_DIR}/drivers)

add_library(usermod_surfer INTERFACE)

target_sources(usermod_surfer INTERFACE
    # ---- surfer: the MicroPython module + core + hal + widgets ----
    ${SURFER_MOD_DIR}/modsurfer.c
    ${SURFER_DIR}/src/core/rect.c
    ${SURFER_DIR}/src/core/node.c
    ${SURFER_DIR}/src/core/image.c
    ${SURFER_DIR}/src/core/shape.c
    ${SURFER_DIR}/src/core/pad.c
    ${SURFER_DIR}/src/core/keys.c
    ${SURFER_DIR}/src/core/compose.c
    ${SURFER_DIR}/src/core/hit.c
    ${SURFER_DIR}/src/core/input.c
    ${SURFER_DIR}/src/core/scroll.c
    ${SURFER_DIR}/src/text/font.c
    ${SURFER_DIR}/src/text/label.c
    ${SURFER_DIR}/src/text/textinput.c
    ${SURFER_DIR}/src/text/textgrid.c
    ${SURFER_DIR}/src/widgets/knob.c
    ${SURFER_DIR}/src/widgets/slider.c
    ${SURFER_DIR}/src/widgets/checkbox.c
    ${SURFER_DIR}/src/widgets/dropdown.c
    ${SURFER_DIR}/src/widgets/button.c
    ${SURFER_DIR}/src/hal/p4/hal_p4.c
    # ---- tulip5: the hardware drivers (device bringup + USB input) ----
    ${DRIVERS_DIR}/port_p4.c
    ${DRIVERS_DIR}/usb_input.c
)

target_include_directories(usermod_surfer INTERFACE
    ${SURFER_MOD_DIR}
    ${SURFER_DIR}/include
    ${SURFER_DIR}/src/core
    ${SURFER_DIR}/src/hal/p4
    ${TULIP_DIR}/build/gen   # tulip5's font_mono16.h (BigBlue) shadows surfer's
    ${SURFER_DIR}/build/gen
    ${SURFER_DIR}/tools
    ${DRIVERS_DIR}
    # esp_async_fbcpy (DMA2D rect copy) ships in esp_lcd's priv_include
    $ENV{IDF_PATH}/components/esp_lcd/priv_include
)

target_link_libraries(usermod_surfer INTERFACE
    idf::esp_driver_ppa
    idf::esp_lcd
    idf::esp_driver_i2c
    idf::usb
)

target_link_libraries(usermod INTERFACE usermod_surfer)
