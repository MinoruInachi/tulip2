# tulip5 — the Tulip "OS" / application layer.
# surfer (submodule) owns widgets, drawing, and the MicroPython UI API.
# amy (submodule) owns the synth. micropython (submodule) is pinned to
# v1.28.0 (first release with ESP32-P4 support; surfer's P4 board needs it).

SHELL := /bin/bash

SURFER := $(abspath surfer)
AMY    := $(abspath amy)
MPY    := $(abspath micropython)

MPY_UNIX := $(MPY)/ports/unix/build-standard/micropython

# runtime import path for tulip mode: surfer's binding dir (tulip.py) and
# examples (gamma9001.py), plus our app layer once it exists
TULIP_PATH := .frozen:$(abspath build/gen):$(SURFER)/bindings/surfer:$(SURFER)/bindings/surfer/examples

.PHONY: submodules mac run test web web-run esp32-p4 esp32-p4-flash \
        esp32-p4x esp32-p4x-flash clean

# one-time setup: pull the sub-submodules the unix build needs
submodules:
	git submodule update --init
	$(MAKE) -C $(MPY)/ports/unix submodules

# ---- mac: MicroPython unix port + surfer, SDL2 window ----

mac:
	$(MAKE) -C $(MPY)/mpy-cross
	$(MAKE) -C $(SURFER) mpy MPY_DIR=$(MPY)

run: mac $(TULIP_FONT)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_UNIX) $(abspath tulip.py)

# smoke test: boot tulip mode, type `import gamma9001` into the on-screen
# REPL, screenshot, exit. Passing = the gamma9001 UI came up.
test: mac $(TULIP_FONT)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'import gamma9001\n' \
		SURF_SHOT=$(abspath build)/tulip5_smoke.ppm \
		$(MPY_UNIX) $(abspath tulip.py)
	@test -s build/tulip5_smoke.ppm && echo "OK → build/tulip5_smoke.ppm"

# ---- web: tulip mode in the browser ----
# micropython webassembly port + surfer, via surfer's web variant.
# Needs emscripten (brew install emscripten).

web:
	$(MAKE) -C $(SURFER) mpy-web MPY_DIR=$(MPY)

web-run: web
	@echo "→ http://localhost:8000/index.html"
	python3 -m http.server 8000 -d $(SURFER)/build/web

# ---- esp32-p4 / esp32-p4x: MicroPython esp32 port, TULIP_P4* boards ----
#
# TWO devices, TWO toolchains, and the images are NOT interchangeable:
#
#   make esp32-p4    ESP32-P4-Function-EV-Board v1.4, chip rev v1.x,
#                    IDF v5.5.1, 360 MHz.
#   make esp32-p4x   ESP32-P4X-Function-EV-Board, chip rev v3.1,
#                    IDF v5.5.3, 400 MHz.
#
# Espressif made rev v1.x and v3.x mutually exclusive at the image level:
# v3.x silicon rejects a v5.5.1-built binary outright, and IDF >= 5.5.3
# defaults to a v3.1-only image. Hence a whole second IDF rather than a
# sdkconfig flag — 5.5.3 is a drop-in for micropython v1.28, which only
# requires IDF >= 5.4.
#
# Both need `make esp32-p4-idf` once to fetch the extra toolchain.

IDF_V1X ?= $(HOME)/esp/esp-idf-v5.5.1/export.sh
IDF_V3X ?= $(HOME)/esp/esp-idf-v5.5.3/export.sh

# default (esp32-p4) keeps the old board's toolchain; esp32-p4x overrides
IDF_EXPORT ?= $(IDF_V1X)
BOARD      ?= TULIP_P4

# tulip5 owns the device build: the TULIP_P4 board + drivers/ pull surfer
# (a pure lib) via micropython.cmake. surfer's gen builds its asset
# headers (build/gen) first.
# TULIP's console font: BigBlue Terminal Plus, 8x12, no antialiasing.
# Loaded at RUNTIME via surfer.font() (works on every port), baked from
# the TTF into a bytes module.
TULIP_FONT := build/gen/bigblue_font.py
$(TULIP_FONT): fonts/BigBlue_TerminalPlus.ttf
	$(MAKE) -C $(SURFER) build/tools/fontbake
	mkdir -p build/gen
	FONTBAKE_THRESHOLD=1 $(SURFER)/build/tools/fontbake \
		bigblue 12 fonts/BigBlue_TerminalPlus.ttf $(TULIP_FONT)

# the one recipe both boards use; BOARD + IDF_EXPORT select which
define device_build
	$(MAKE) -C $(SURFER) gen
	cp boards/TULIP_P4/partitions-surfer-16MiB.csv $(MPY)/ports/esp32/
	bash -c "source $(IDF_EXPORT) >/dev/null 2>&1 && \
		$(MAKE) -C $(MPY)/ports/esp32 \
		BOARD=$(BOARD) \
		BOARD_DIR=$(abspath boards/$(BOARD)) \
		USER_C_MODULES=$(abspath micropython.cmake) $(1)"
endef

esp32-p4: $(TULIP_FONT)
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make esp32-p4-flash PORT=...)"

esp32-p4-flash:
	$(call device_build,PORT=$(PORT) deploy)

# rev v3.1 silicon: same sources, different board def + IDF
esp32-p4x: BOARD := TULIP_P4X
esp32-p4x: IDF_EXPORT := $(IDF_V3X)
esp32-p4x: $(TULIP_FONT)
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make esp32-p4x-flash PORT=...)"

esp32-p4x-flash: BOARD := TULIP_P4X
esp32-p4x-flash: IDF_EXPORT := $(IDF_V3X)
esp32-p4x-flash:
	$(call device_build,PORT=$(PORT) deploy)

# one-time: the v3.x toolchain (v5.5.3 alongside the existing v5.5.1)
esp32-p4-idf:
	@test -d $(dir $(IDF_V3X)) || { \
		echo "clone esp-idf v5.5.3 to $(dir $(IDF_V3X)) first"; exit 1; }
	cd $(dir $(IDF_V3X)) && ./install.sh esp32p4

clean:
	rm -rf build
