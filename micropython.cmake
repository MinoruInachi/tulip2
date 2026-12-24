# tulip2 device build (ESP32-P4): the surfer UI library + tulip2's own
# hardware drivers, as one MicroPython user C module. Built by
# `make esp32-p4`. surfer is a pure lib here — core + hal + the `surfer`
# Python module; the USB/i2c/panel drivers are tulip2's.
set(TULIP_DIR ${CMAKE_CURRENT_LIST_DIR})
set(SURFER_DIR ${TULIP_DIR}/surfer)
set(SURFER_MOD_DIR ${SURFER_DIR}/bindings/surfer)
set(DRIVERS_DIR ${TULIP_DIR}/drivers)
set(AMY_DIR ${TULIP_DIR}/amy)

add_library(usermod_surfer INTERFACE)

# ---- the NES (nofrendo), vendored under drivers/nofrendo ----
# The make-side twin of this block is in bindings/tulip2/micropython.mk and the
# two lists have to agree, for the reason the frozen manifests do: an app that
# builds on a laptop and not on the board is the failure nobody notices.
#
# GLOB for the mappers and the sound hardware because there are 47 of the
# former; a hand-kept list rots the first time one is added. The same NOTE as
# AMY's applies here and is why nofrendo compiles with the build's own warning
# flags and no relaxation: per-file properties reach only one of MP's two
# targets. Every warning that pointed at a real defect was fixed in the
# vendored source instead (see drivers/nofrendo/README.tulip.md).
file(GLOB NOFRENDO_MAPPERS ${DRIVERS_DIR}/nofrendo/mappers/*.c)
file(GLOB NOFRENDO_SNDHRDW ${DRIVERS_DIR}/nofrendo/sndhrdw/*.c)
set(NOFRENDO_SOURCES
    ${DRIVERS_DIR}/nofrendo/bitmap.c
    ${DRIVERS_DIR}/nofrendo/log.c
    ${DRIVERS_DIR}/nofrendo/memguard.c
    ${DRIVERS_DIR}/nofrendo/vid_drv.c
    ${DRIVERS_DIR}/nofrendo/cpu/nes6502.c
    ${DRIVERS_DIR}/nofrendo/nes/nes.c
    ${DRIVERS_DIR}/nofrendo/nes/nes_mmc.c
    ${DRIVERS_DIR}/nofrendo/nes/nes_pal.c
    ${DRIVERS_DIR}/nofrendo/nes/nes_ppu.c
    ${DRIVERS_DIR}/nofrendo/nes/nes_rom.c
    ${DRIVERS_DIR}/nofrendo/nes/nesinput.c
    ${DRIVERS_DIR}/nofrendo/nes/mmclist.c
    ${NOFRENDO_MAPPERS}
    ${NOFRENDO_SNDHRDW}
)

# ---- AMY (the synth): the pinned submodule, compiled as-is ----
# NOTE no set_source_files_properties here, ever: the MP esp32 build
# compiles usermod sources into TWO targets in different cmake directory
# scopes (main component + elf), and a directory-scoped file property
# reaches only one — the copies then differ and the link fails with
# multiple definitions. Per-file defines go via wrapper TUs instead
# (drivers/amy_i2s.c); global ones via target_compile_definitions below.
# amy/src/i2s.c is compiled ONLY through the wrapper.
set(AMY_SOURCES
    ${AMY_DIR}/src/amy.c
    ${AMY_DIR}/src/api.c
    ${AMY_DIR}/src/algorithms.c
    ${AMY_DIR}/src/custom.c
    ${AMY_DIR}/src/patches.c
    ${AMY_DIR}/src/instrument.c
    ${AMY_DIR}/src/amy_midi.c
    ${AMY_DIR}/src/parse.c
    ${AMY_DIR}/src/delay.c
    ${AMY_DIR}/src/envelope.c
    ${AMY_DIR}/src/filters.c
    ${AMY_DIR}/src/oscillators.c
    ${AMY_DIR}/src/transfer.c
    ${AMY_DIR}/src/sequencer.c
    ${AMY_DIR}/src/pcm.c
    ${AMY_DIR}/src/log2_exp2.c
    ${AMY_DIR}/src/interp_partials.c
    ${AMY_DIR}/src/midi_mappings.c
    ${AMY_DIR}/src/cv_trigger.c
    ${AMY_DIR}/src/note_output.c
)
# AMY_WAVETABLE is amy's wavetable-oscillator feature flag; INTERFACE so
# every target that compiles amy sources sees the same value (see NOTE).
# Only amy checks it, so the rest of the firmware is unaffected.
#
# ESP_PLATFORM: IDF defines it for COMPONENT compiles only, but MP's
# esp32 build also compiles usermod sources into the elf target, which
# doesn't inherit it. amy's platform code is #ifdef ESP_PLATFORM-gated,
# so without this the elf copies compile hollow, the linker pulls the
# component archive's full copies to fill the holes, and every shared
# symbol turns into a multiple-definition error. (surfer/drivers never
# hit this: they don't test ESP_PLATFORM.)
target_compile_definitions(usermod_surfer INTERFACE
    AMY_WAVETABLE=1
    ESP_PLATFORM=1
    # Gamma9001 drum banks: gates the gamma PCM preset range in amy
    # (256+ from the mmapped drums partition; the TR-808 kit is baked)
    GAMMA9001=1
    # A 128-sample block, chosen in BITS (amy #1152). Must agree with the
    # desktop (bindings/tulip2/micropython.mk) and the web archive
    # (tulip2's Makefile); see the note beside the desktop one.
    BLOCK_SIZE_BITS=6
    # A THIRD CV input for amy's cv_trigger: 0 and 1 are the ADS1015's
    # jacks, 2 is GATE IN read as 0 or 5 V (drivers/amy_p4.c's coef
    # hook), so a gate can fire a note with no analog input spent on it.
    # Same value on every target, the pools' rule.
    AMY_MAX_CV_IN=3
    # ...and ten control OUTPUTS: the two DACs, the two gates, and six
    # phantoms that only stamp (cvbench parks note outputs there)
    AMY_MAX_CV_OUT=10
    # amy's render and fill tasks one BELOW FreeRTOS's ceiling (25
    # priorities, so 23), because the USB gadget's packet pump sits AT
    # it: an isochronous IN packet is armed from that task once a
    # millisecond, and a render that outranks it holds it off for the
    # length of a block under a chord -- measured 2026-09-15 at 16 DX7
    # voices as a third of the capture dropped. amy's own default is
    # ESP_TASK_PRIO_MAX - 1 (amy.h, now #ifndef); the value is spelled
    # as a number because a parenthesised expression does not survive
    # cmake's definition quoting.
    AMY_RENDER_TASK_PRIORITY=23
    AMY_FILL_BUFFER_TASK_PRIORITY=23
)

# Which board's pins drivers/board.h hands out. Keyed on the board NAME,
# which is safe as a cached definition only because every board builds
# in its own build-<BOARD> directory -- see board.h.
if(MICROPY_BOARD STREQUAL "ELECROW_V1")
    target_compile_definitions(usermod_surfer INTERFACE TULIP_BOARD_ELECROW_V1=1)
    # 48 kHz ON THE FIRST PROTOTYPES: the codec is the I2S master and its
    # rate is oscillator T1 / 512. The schematic gives T1 no frequency and
    # the boards carry 24.576 MHz, where 44.1 kHz wants 22.5792 (measured
    # 2026-12-10; the dividers are powers of two, so no register fixes it).
    # Delete this when Elecrow fits the right part.
    set(TULIP_AUDIO_RATE 48000)
endif()
# M5Stack Tab5: drivers/board.h's TAB5 pins, drivers/tab5.c's expanders and
# codec, the panel and touch in port_p4.c. The ES8388 is a slave on the
# P4's own clocks, so 44.1 kHz is exact here.
if(MICROPY_BOARD STREQUAL "TAB5")
    target_compile_definitions(usermod_surfer INTERFACE TULIP_BOARD_TAB5=1)
endif()
if(TULIP_AUDIO_RATE)
    target_compile_definitions(usermod_surfer INTERFACE
        AMY_SAMPLE_RATE=${TULIP_AUDIO_RATE}
        TULIP_AUDIO_RATE=${TULIP_AUDIO_RATE})   # usb_gadget_cfg.h's literal
endif()

target_sources(usermod_surfer INTERFACE
    # ---- surfer: the MicroPython module + core + hal + widgets ----
    ${SURFER_MOD_DIR}/modsurfer.c
    ${SURFER_DIR}/src/core/rect.c
    ${SURFER_DIR}/src/core/node.c
    ${SURFER_DIR}/src/core/image.c
    ${SURFER_DIR}/src/core/shape.c
    ${SURFER_DIR}/src/core/mesh.c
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
    ${SURFER_DIR}/src/text/fontload.c
    # surfer's built-in font registry (surf_font_builtin*): ONE generated
    # TU owning every baked atlas, because font headers declare their
    # pixels static const — a second includer would duplicate 1.25 MiB.
    # `make -C surfer gen` (run by device_build) produces it.
    ${SURFER_DIR}/build/gen/font_registry.c
    # every widget surfer has: modsurfer.c binds the lot unconditionally,
    # so a face missing here is a LINK error, not a smaller module. The
    # desktop build never catches it — it links surfer's own libsurfer.a,
    # built from src/widgets/*.c — so this list is the one that rots.
    ${SURFER_DIR}/src/widgets/knob.c
    ${SURFER_DIR}/src/widgets/slider.c
    ${SURFER_DIR}/src/widgets/checkbox.c
    ${SURFER_DIR}/src/widgets/dropdown.c
    ${SURFER_DIR}/src/widgets/button.c
    ${SURFER_DIR}/src/widgets/scrollbar.c
    ${SURFER_DIR}/src/widgets/led.c
    ${SURFER_DIR}/src/widgets/selector.c
    ${SURFER_DIR}/src/widgets/tabs.c
    ${SURFER_DIR}/src/widgets/radio.c
    ${SURFER_DIR}/src/widgets/colorpicker.c
    ${SURFER_DIR}/src/widgets/art.c   # the knob strips, baked at first use
    ${SURFER_DIR}/src/hal/p4/hal_p4.c
    # ---- tulip2: the hardware drivers (device bringup + input) ----
    ${DRIVERS_DIR}/port_p4.c
    ${DRIVERS_DIR}/usb_input.c    # the FS OTG port as a HOST (keyboard, pad)
    ${DRIVERS_DIR}/usb_gadget.c   # the HS OTG port as a DEVICE (CDC/MIDI/audio)
    ${DRIVERS_DIR}/i2c_shell.c    # shared bus: AMY's CV chips + the pad
    ${DRIVERS_DIR}/qwstpad.c
    ${DRIVERS_DIR}/minijoy.c      # the nulllab i2c thumbstick, same bus and same API
    ${DRIVERS_DIR}/ble_p4.c       # the C6's Bluetooth, and NimBLE's restart
    ${DRIVERS_DIR}/hosted_mem.c   # the radio link's packet memory -- see the file
    ${DRIVERS_DIR}/sdcard_p4.c    # the card slot's power rail -- see the file
    ${DRIVERS_DIR}/tab5.c         # M5Stack Tab5: IO expanders + ES8388 (no-op elsewhere)
    ${DRIVERS_DIR}/tab5_kbd.c     # M5Stack Tab5 Keyboard over I2C (no-op elsewhere)
    ${DRIVERS_DIR}/tab5_cam.c     # M5Stack Tab5 camera: CSI + ISP (no-op elsewhere)
    # ---- AMY: the synth + the AMYboard-shell driver / c_amy module ----
    ${DRIVERS_DIR}/amy_p4.c
    ${DRIVERS_DIR}/amy_i2s.c
    ${AMY_SOURCES}
    # ---- the NES: nofrendo + tulip2's host layer + the c_nes module ----
    ${DRIVERS_DIR}/nes_host.c
    ${DRIVERS_DIR}/nes.c
    # ---- c_fire: a fragment shader per pixel, in C ----
    ${DRIVERS_DIR}/fire.c
    ${DRIVERS_DIR}/shade.c
    # ---- c_cc: a C compiler on the machine (rcc700t.c rides inside) ----
    ${DRIVERS_DIR}/cc.c
    # ---- c_media: MP3, WAV and AIFF into AMY's external input ----
    ${DRIVERS_DIR}/media.c
    # ---- c_bus: one app's sound as another app's input ----
    ${DRIVERS_DIR}/bus_tap.c
    ${DRIVERS_DIR}/bus_seq.c
    # ---- exclusive apps: the BIOS, the program thread, the demo ----
    ${DRIVERS_DIR}/exec.c
    ${DRIVERS_DIR}/exec_demo.c
    # ...and the PIE spike beside it. Assembly, so DEVICE ONLY --
    # the desktop/web fragment deliberately does not list it.
    ${DRIVERS_DIR}/pie_spike.S
    ${NOFRENDO_SOURCES}
)

target_include_directories(usermod_surfer INTERFACE
    ${SURFER_MOD_DIR}
    ${SURFER_DIR}/include
    ${SURFER_DIR}/src/core
    ${SURFER_DIR}/src/hal/p4
    ${SURFER_DIR}/build/gen
    ${TULIP_DIR}/build/gen        # tulip_panel.h: the PANEL= choice
    ${SURFER_DIR}/tools
    ${DRIVERS_DIR}
    ${DRIVERS_DIR}/nofrendo/include
    ${AMY_DIR}/src
    # esp_async_fbcpy (DMA2D rect copy) ships in esp_lcd's priv_include
    $ENV{IDF_PATH}/components/esp_lcd/priv_include
)

target_link_libraries(usermod_surfer INTERFACE
    idf::esp_driver_ppa
    idf::esp_lcd
    idf::esp_driver_i2c
    idf::usb
    idf::espressif__esp_hosted   # hosted_mem.c, ble_p4.c
    idf::esp_driver_jpeg     # the UVC camera's encoder (usb_gadget.c)
    idf::esp_driver_cam      # the Tab5's camera: MIPI CSI (tab5_cam.c)
    idf::esp_driver_isp      # ...and the ISP that demosaics it
    # AMY: I2S audio + MIDI UART
    idf::esp_driver_i2s
    idf::esp_driver_uart
)

target_link_options(usermod_surfer INTERFACE    # drivers/ble_p4.c
    -Wl,--wrap=nimble_port_init
    -Wl,--wrap=nimble_port_deinit)

target_link_libraries(usermod INTERFACE usermod_surfer)

# ---- the USB gadget's configuration has to reach the tinyusb LIBRARY ----
# The MicroPython port compiles espressif__tinyusb against its own
# shared/tinyusb/tusb_config.h, which is first on the library's private
# include path and empty for this build (MICROPY_HW_ENABLE_USBDEV is 0)
# -- but it begins with `#include "py/mpconfig.h"`, and that reaches
# boards/TULIP_P4/mpconfigboard.h, which includes drivers/usb_gadget_cfg.h,
# which includes build/gen/tulip_usb.h. So the library only needs those
# two directories on its path to compile its class drivers in or out on
# the same CFG_TUD_* the driver and MicroPython see. This runs before the
# port's own tinyusb block (usermod.cmake is included first), which is
# fine: the component target already exists by the time either runs.
# See usb_gadget_cfg.h for why the config lives where it does.
idf_build_get_property(tulip_components BUILD_COMPONENTS)
if("espressif__tinyusb" IN_LIST tulip_components)
    idf_component_get_property(tulip_tusb_lib espressif__tinyusb COMPONENT_LIB)
    target_include_directories(${tulip_tusb_lib} PRIVATE
        ${DRIVERS_DIR}
        ${TULIP_DIR}/build/gen)
    if(TULIP_AUDIO_RATE)
        target_compile_definitions(${tulip_tusb_lib} PRIVATE
            TULIP_AUDIO_RATE=${TULIP_AUDIO_RATE})
    endif()
endif()
