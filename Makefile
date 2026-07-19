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
TULIP_PATH := .frozen:$(SURFER)/bindings/surfer:$(SURFER)/bindings/surfer/examples

.PHONY: submodules mac run test web web-run esp32-p4 esp32-p4-flash clean

# one-time setup: pull the sub-submodules the unix build needs
submodules:
	git submodule update --init
	$(MAKE) -C $(MPY)/ports/unix submodules

# ---- mac: MicroPython unix port + surfer, SDL2 window ----

mac:
	$(MAKE) -C $(MPY)/mpy-cross
	$(MAKE) -C $(SURFER) mpy MPY_DIR=$(MPY)

run: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_UNIX) bindings/surfer/tulip.py

# smoke test: boot tulip mode, type `import gamma9001` into the on-screen
# REPL, screenshot, exit. Passing = the gamma9001 UI came up.
test: mac
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'import gamma9001\n' \
		SURF_SHOT=$(abspath build)/tulip5_smoke.ppm \
		$(MPY_UNIX) bindings/surfer/tulip.py
	@test -s build/tulip5_smoke.ppm && echo "OK → build/tulip5_smoke.ppm"

# ---- web: tulip mode in the browser ----
# micropython webassembly port + surfer, via surfer's web variant.
# Needs emscripten (brew install emscripten).

web:
	$(MAKE) -C $(SURFER) mpy-web MPY_DIR=$(MPY)

web-run: web
	@echo "→ http://localhost:8000/index.html"
	python3 -m http.server 8000 -d $(SURFER)/build/web

# ---- esp32-p4: MicroPython esp32 port, SURFER_P4 board ----
# needs IDF v5.5.1 (micropython v1.28's recommended IDF; its P4 code
# expects 5.5 APIs)

IDF_EXPORT ?= $(HOME)/esp/esp-idf-v5.5.1/export.sh

esp32-p4:
	$(MAKE) -C $(SURFER) mpy-p4 MPY_P4_DIR=$(MPY) IDF_EXPORT=$(IDF_EXPORT)

esp32-p4-flash:
	$(MAKE) -C $(SURFER) mpy-p4-flash MPY_P4_DIR=$(MPY) IDF_EXPORT=$(IDF_EXPORT) PORT=$(PORT)

clean:
	rm -rf build
