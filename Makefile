# tulip2 — the Tulip "OS" / application layer.
# surfer (submodule) owns widgets, drawing, and the MicroPython UI API.
# amy (submodule) owns the synth. micropython (submodule) is pinned to
# v1.28.0 (first release with ESP32-P4 support; surfer's P4 board needs it).

SHELL := /bin/bash

# BUILD ON EVERY CORE. Nothing here is serial by nature — the ports are
# hundreds of independent .c files and this is a laptop with ten of them
# — but make defaults to one job, so every build was paying for it.
#
# MAKEFLAGS rather than a -j on each recipe line: it carries the
# JOBSERVER into every sub-make (mpy-cross, the unix and webassembly
# ports, surfer), which is the whole build, and a `make -j4` on the
# command line still overrides it. Recipe LINES inside one rule stay in
# order — parallelism is between prerequisites and inside the sub-makes,
# which is where the time is.
#
# The device build is untouched by this: idf.py drives ninja, which has
# been using every core all along.
JOBS ?= $(shell sysctl -n hw.ncpu 2>/dev/null || nproc 2>/dev/null || echo 4)
MAKEFLAGS += -j$(JOBS)

SURFER := $(abspath surfer)
AMY    := $(abspath amy)
MPY    := $(abspath micropython)

MPY_UNIX := $(MPY)/ports/unix/build-standard/micropython
# THE DESKTOP'S GC HEAP, and it has to be said out loud: the unix
# port's default is 2 MiB, FIXED — while the device auto-grows into
# 32 MB of PSRAM and the web page passes 64 MiB — so an unflagged mac
# Tulip was the smallest-heap Tulip by thirty times, and a World
# upload died tarring a modest folder ("MemoryError: memory allocation
# failed, allocating 32257 bytes"). 64m matches the web build; the
# same-answer-on-every-target rule, applied to the biggest pool there
# is. Every recipe that RUNS the binary goes through MPY_RUN.
MPY_HEAP := -X heapsize=64m
MPY_RUN  := $(MPY_UNIX) $(MPY_HEAP)

# runtime import path for tulip mode. The repo's own Python is split:
#   python/  the environment — tulip, ui, fs, pysh, the editor
#   apps/    what a user runs, and what the launcher lists
# surfer's examples dir stays on the path for the ASSET modules our
# copies of space/forest/parallax import.
#
# amy/ FIRST, then the repo root: `import amy` must find the package at
# amy/amy/__init__.py, and the repo root contains a DIRECTORY named amy
# (the submodule) that MicroPython otherwise imports as an empty module —
# `amy.send` then doesn't exist. On device the manifest freezes the
# package, so this is a desktop-only trap.
# Repo root still precedes surfer's dirs: tulip2's parallax.py (AMY
# sound) shadows surfer's copy.
TULIP_PATH := .frozen:$(abspath amy):$(abspath python):$(abspath apps):$(abspath build/gen):$(SURFER)/bindings/surfer:$(SURFER)/bindings/surfer/examples
# worldapps/ is the source of the apps the shorepine account publishes to
# TULIP WORLD (tools/world_publish.py). Not shipped, so not on the path a
# Tulip boots with -- only the tests of those apps add it.
WORLDAPPS_PATH := $(TULIP_PATH):$(abspath worldapps)

# ---- fonts: NONE are baked here ----
#
# Every font tulip2 draws is a surfer built-in, reached by name:
# surfer.label(s, x, y, c, "helvR18"), surfer.textgrid(..., "bigblue12").
# surfer's `gen` (a prerequisite of both `mpy` and the device build)
# bakes the whole registry, so there is nothing for this Makefile to do
# and no font module to freeze. Adding a size is a rule in surfer's
# Makefile plus its name in TTF_NAMES — never a bake here.
#
# tulip2's own conventions, applied across the app layer:
#   helvR08  small labels          bigblue12  the console textgrid
#   helvR18  titles / big readouts

# Gamma9001 chooser list: sample names/presets from amy's manifest
# NOTE the docs/ manifest, not sounds/: preset numbers are assigned at
# bake time and synced into the docs copy (sync_presets.py); the source
# manifest has none.
GAMMA_SOUNDS := build/gen/gamma_sounds.py
$(GAMMA_SOUNDS): $(AMY)/docs/gamma9001/samples/manifest.json tools/gen_gamma_sounds.py
	@mkdir -p build/gen
	python3 tools/gen_gamma_sounds.py $< $@

# Voices app: Juno/DX7 patch names from amy's patches.h
VOICES_PATCHES := build/gen/voices_patches.py
$(VOICES_PATCHES): $(AMY)/src/patches.h tools/gen_voices_patches.py
	@mkdir -p build/gen
	python3 tools/gen_voices_patches.py $< $@

# WHICH BUILD THIS IS: one banner line, the same on every target.
# FORCE, not a dependency list -- a build stamp that is only as fresh as
# whatever happened to change is not a build stamp. See the note in
# tools/gen_build_info.py about what that costs.
# Which target asked, so the banner can say "web" on the page and
# "TULIP_P4X" on the board. Target-specific variables reach a target's
# PREREQUISITES in GNU make, which is what makes one rule serve all of
# them; anything not listed here stamps an empty label.
mac run run-src test app shots: BUILD_LABEL := desktop
appimage linux-appimage: BUILD_LABEL := linux
windows-zip: BUILD_LABEL := windows
web web-run web-deploy: BUILD_LABEL := web
esp32-p4 esp32-p4-flash: BUILD_LABEL := TULIP_P4
esp32-p4x esp32-p4x-flash: BUILD_LABEL := TULIP_P4X
elecrow-v1 elecrow-v1-flash elecrow-v1-image: BUILD_LABEL := ELECROW_V1
tab5 tab5-flash tab5-image: BUILD_LABEL := TAB5

BUILD_INFO := build/gen/build_info.py

# ---- WHICH DISPLAY the device build is for --------------------------
# `make esp32-p4 PANEL=wide` for the other panel; plain is 1024x600.
#
#   normal  7"  1024x600  (the EV board's own, EK79007) -- the default,
#           and the only resolution Tulip 2 supports
#   wide    8.8" 1920x480 (Waveshare, OTA7290B), kept for the bench
#
# It is a generated HEADER rather than a -D because MicroPython's build
# does not rebuild for a flag change: a cmake definition is read at
# configure time and cached, so a changed PANEL would relink the
# previous panel's binary in silence. Getting this wrong is a memory
# bug, not a layout one -- see tools/gen_panel.py, which also refuses a
# name it does not recognise rather than falling back to the default.
PANEL ?= normal
PANEL_H := build/gen/tulip_panel.h

# ---- tulip2's patches to MicroPython, applied at build time ---------
#
# patches/micropython/*.patch go into the pinned submodule's WORKING TREE
# (never a commit there) before anything compiles it: tools/
# apply_patches.sh applies each one, skips one already in, and fails the
# build on one that no longer fits. A prerequisite of every target that
# builds MicroPython -- mac, web, the device builds and flashes --
# so a fresh checkout and CI get the same interpreter as this bench.
# See patches/micropython/README.md for what is carried and why.
mpy-patches:
	@sh tools/apply_patches.sh $(MPY) patches/micropython
	@sh tools/apply_patches.sh $(AMY) patches/amy
.PHONY: mpy-patches

.PHONY: FORCE
FORCE:
$(PANEL_H): FORCE
	@mkdir -p build/gen
	@python3 tools/gen_panel.py $@ "$(PANEL)"

# ---- WHICH USB DEVICE CLASSES the device build offers ---------------
# `make esp32-p4x USB=cdc,midi,audio` (the default), `USB=midi`,
# `USB=none`. The P4's High-Speed OTG port becomes a DEVICE -- a serial
# terminal, a USB-MIDI interface, a UAC2 sound card -- while the Full-
# Speed port stays the keyboard's host. Same generated-header shape as
# PANEL, and needed more: this choice reaches the tinyusb library, the
# driver and MicroPython's config, and all three must agree.
# tools/gen_usb.py refuses a word it does not know.
USB ?= all
USB_H := build/gen/tulip_usb.h
$(USB_H): FORCE
	@mkdir -p build/gen
	@python3 tools/gen_usb.py $@ "$(USB)"
# THE TAB5 IS NUMBERED BY ITS ROLLING RELEASES (tools/tab5_version.sh),
# a local build included, so the board says the same name the release
# page does. A TULIP_VERSION already in the environment (the release
# script's) wins; an empty answer (no gh, offline) leaves the commit's.
$(BUILD_INFO): FORCE
	@mkdir -p build/gen
	@TULIP_VERSION="$${TULIP_VERSION:-$(if $(filter TAB5,$(BUILD_LABEL)),$$(tools/tab5_version.sh))}" \
		python3 tools/gen_build_info.py $@ "$(BUILD_LABEL)"

# The nes app's fallback cart: Chase (Shiru, public domain -- the
# provenance is assets/chase/README.md), baked to a frozen module so a
# machine with no .nes of its own still boots something on every target.
NES_FALLBACK := build/gen/nes_fallback.py
$(NES_FALLBACK): assets/chase/Chase.nes tools/gen_nes_fallback.py
	@mkdir -p build/gen
	python3 tools/gen_nes_fallback.py $< $@

# The lowpoly demo's three Kenney .glb models (MIT, vendored in
# assets/lowpoly with provenance), repacked to only what surfer.mesh
# reads — still real .glb bytes, about half the size.
LOWPOLY_MODELS := build/gen/lowpoly_models.py
# The isostage demo's twelve Platformer Kit models (CC0, vendored in
# assets/isostage with provenance) — already stripped+embedded, so the
# generator only bakes bytes to a module.
ISOSTAGE_MODELS := build/gen/isostage_models.py
$(ISOSTAGE_MODELS): tools/gen_isostage.py $(wildcard assets/isostage/*.glb)
	@mkdir -p build/gen
	python3 tools/gen_isostage.py assets/isostage $@

# The track demo's four Car Kit vehicles in their liveries, plus a
# tree and a flag from the Racing Kit (CC0, vendored in assets/track
# with provenance). The circuits themselves are waypoint lists in the
# app, drawn as a projected ribbon — see apps/track.py.
TRACK_MODELS := build/gen/track_models.py
$(TRACK_MODELS): tools/gen_track.py $(wildcard assets/track/*.glb)
	@mkdir -p build/gen
	python3 tools/gen_track.py assets/track $@

$(LOWPOLY_MODELS): tools/gen_lowpoly.py assets/lowpoly/coin.glb \
		assets/lowpoly/character.glb assets/lowpoly/building-small-a.glb \
		assets/lowpoly/colormap.png
	@mkdir -p build/gen
	python3 tools/gen_lowpoly.py assets/lowpoly $@

# The tweens demo's four animals (Kenney CC0, vendored in assets/tweens
# with the provenance — they came through the asset service, so they are
# not the library's bytes), baked into one byte-literal module.
TWEENS_ASSETS := build/gen/tweens_assets.py
$(TWEENS_ASSETS): tools/gen_tweens_assets.py assets/tweens/bear.png \
		assets/tweens/duck.png assets/tweens/frog.png \
		assets/tweens/parrot.png
	@mkdir -p build/gen
	python3 tools/gen_tweens_assets.py assets/tweens $@

# Solitaire: Kenney's playing cards (CC0, in surfer's sprite library)
# downscaled and packed into ONE atlas PNG. Stdlib only — there is no PIL
# on the build machines, so the tool carries its own PNG codec.
CARD_ASSETS := build/gen/card_assets.py
CARDS_DIR := assets/kenney-picks/2d/Boardgame Pack/Cards
$(CARD_ASSETS): tools/gen_cards.py
	@mkdir -p build/gen
	python3 tools/gen_cards.py "$(CARDS_DIR)" > $@

# Pipes (Pipe Dream): Kenney's Puzzle Pack 2 pipes (CC0, in surfer's
# sprite library), re-registered onto square cells — the trimmed PNGs
# record their registration nowhere, anim.py's lesson — and packed into
# ONE atlas: empty row, filled row, the four composed start stubs and
# the water-head particle. Same stdlib-only rule as the cards.
PIPES_ASSETS := build/gen/pipes_assets.py
PIPES_DIR := assets/kenney-picks/2d/Puzzle Pack 2
$(PIPES_ASSETS): tools/gen_pipes.py tools/pnglite.py
	@mkdir -p build/gen
	python3 tools/gen_pipes.py "$(PIPES_DIR)" > $@

# The task bar's two square buttons: the app icon's own flower (drawn by
# tools/gen_icon.py, so the bar and the Dock are one picture) and a Kenney
# CRT for the REPL. Same stdlib-only rule as the cards.
TASKBAR_ASSETS := build/gen/taskbar_assets.py
$(TASKBAR_ASSETS): tools/gen_taskbar_icons.py tools/gen_icon.py
	@mkdir -p build/gen
	python3 tools/gen_taskbar_icons.py assets/kenney-picks > $@

# amy's keyword map as a C table, for c_amy.message(). Generated from
# amy's own _KW_MAP_LIST so a fourth hand-copy cannot drift -- see
# tools/gen_amy_kwmap.py. A build prerequisite, not a checked-in file.
AMY_KWMAP := build/gen/amy_kwmap.h
$(AMY_KWMAP): tools/gen_amy_kwmap.py amy/amy/__init__.py
	@mkdir -p build/gen
	python3 tools/gen_amy_kwmap.py > $@

# One 32px icon per shipped app, in a single atlas (see appicon.py for
# why one, and for where a THIRD-PARTY app's icon comes from instead).
# Kenney art, stand-ins; tools/pnglite.py is the shared codec.
APP_ICONS := build/gen/app_icons.py
$(APP_ICONS): tools/gen_app_icons.py tools/pnglite.py tools/gen_icon.py
	@mkdir -p build/gen
	python3 tools/gen_app_icons.py assets/kenney-picks > $@

# pixie's Edit-palette tool icons: piskel's own art (assets/piskel,
# Apache-2.0), one 46px cell per tool in one atlas.
PIXIE_ICONS := build/gen/pixie_icons.py
$(PIXIE_ICONS): tools/gen_pixie_icons.py tools/pnglite.py \
		$(wildcard assets/piskel/*.png)
	@mkdir -p build/gen
	python3 tools/gen_pixie_icons.py > $@

# The editor tree's row icons: a Kenney folder and a lined page.
EDITOR_ASSETS := build/gen/editor_assets.py
$(EDITOR_ASSETS): tools/gen_editor_icons.py
	@mkdir -p build/gen
	python3 tools/gen_editor_icons.py assets/kenney-picks > $@

# ---- the mac .app ----------------------------------------------------
#
# The desktop build is a MicroPython binary plus a tree of .py (nothing is
# frozen here, unlike the device), so the bundle carries both and a shell
# launcher points MICROPYPATH at the copy in Resources.
#
# NOT signed with an identity and NOT notarized — that is a release step,
# not a build step. It IS re-signed ad-hoc, because rewriting the SDL2
# load command invalidates the linker's own signature and an unsigned
# arm64 binary will not start at all.
APP_DIR := build/Tulip 2.app
ICONSET := build/gen/tulip2.iconset
ICNS := build/gen/tulip2.icns
# (SDL_DYLIB used to be resolved here with a parse-time := — which on a
# CLEAN build reads a binary the `mac` prerequisite has not built yet,
# so the bundling silently skipped on every CI build and every first
# build anywhere, shipping an .app that needs the build machine's brew.
# It is resolved inside the app recipe now, after the binary exists.)

$(ICNS): tools/gen_icon.py
	@mkdir -p build/gen
	python3 tools/gen_icon.py "$(ICONSET)"
	iconutil -c icns "$(ICONSET)" -o $@

.PHONY: app app-run test-fonts-missing
app: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(ICNS)
	rm -rf "$(APP_DIR)"
	mkdir -p "$(APP_DIR)/Contents/MacOS" \
	         "$(APP_DIR)/Contents/Resources/lib" \
	         "$(APP_DIR)/Contents/Frameworks"
	cp macos/Info.plist "$(APP_DIR)/Contents/"
	@# The build's own VERSION (YYYYMMDD-N) as CFBundleVersion, so About
	@# says which build this is: "20260925-3" -> "20260925.3", which is
	@# the dotted-integers shape macOS wants there (a dirty tree's "+" goes)
	V=$$(sed -n 's/^VERSION = .\([0-9]*\)-\([0-9]*\).*/\1.\2/p' $(BUILD_INFO)); \
	if [ -n "$$V" ]; then \
	    plutil -replace CFBundleVersion -string "$$V" "$(APP_DIR)/Contents/Info.plist"; \
	fi
	cp $(ICNS) "$(APP_DIR)/Contents/Resources/tulip2.icns"
	cp macos/launch.sh "$(APP_DIR)/Contents/MacOS/tulip2"
	chmod +x "$(APP_DIR)/Contents/MacOS/tulip2"
	cp $(MPY_UNIX) "$(APP_DIR)/Contents/MacOS/micropython"
	cp -R python "$(APP_DIR)/Contents/Resources/lib/python"
	cp -R apps "$(APP_DIR)/Contents/Resources/lib/apps"
	mkdir -p "$(APP_DIR)/Contents/Resources/lib/gen" \
	         "$(APP_DIR)/Contents/Resources/lib/amy" \
	         "$(APP_DIR)/Contents/Resources/lib/examples"
	cp build/gen/*.py "$(APP_DIR)/Contents/Resources/lib/gen/"
	cp -R $(AMY)/amy "$(APP_DIR)/Contents/Resources/lib/amy/amy"
	cp $(SURFER)/bindings/surfer/examples/*_assets.py \
	   "$(APP_DIR)/Contents/Resources/lib/examples/"
	find "$(APP_DIR)/Contents/Resources/lib" -name '__pycache__' -type d \
	   -exec rm -rf {} + 2>/dev/null || true
	@# SDL2 comes from homebrew; carry it so the .app runs on a machine
	@# that has never heard of brew, and point the binary at our copy.
	@# Resolved AT RECIPE TIME (see the note at the old SDL_DYLIB :=),
	@# and a binary with no libSDL2 is a hard stop rather than a skip:
	@# an .app without its SDL2 runs only where brew is, which is the
	@# broken artifact CI shipped before this was loud.
	SDL=$$(otool -L $(MPY_UNIX) | awk '/libSDL2/ {print $$1; exit}'); \
	if [ -z "$$SDL" ] || [ ! -f "$$SDL" ]; then \
	    echo "no libSDL2 dylib found via $(MPY_UNIX) - cannot bundle"; \
	    exit 1; \
	fi; \
	cp "$$SDL" "$(APP_DIR)/Contents/Frameworks/"; \
	chmod u+w "$(APP_DIR)/Contents/Frameworks/$${SDL##*/}"; \
	install_name_tool -change "$$SDL" \
	    "@executable_path/../Frameworks/$${SDL##*/}" \
	    "$(APP_DIR)/Contents/MacOS/micropython"
	@# ...AND THE SDL3 UNDERNEATH IT, when the SDL2 is really
	@# sdl2-compat -- which is what brew's `sdl2` installs now: an SDL2
	@# API over SDL3 that it DLOPENS at runtime, trying
	@# @loader_path/libSDL3.dylib first (read out of the shim's own
	@# string table). Bundling the shim without the SDL3 under it ships
	@# an app that dies with "Failed loading SDL3 library." on any
	@# machine without brew's sdl3 -- reported from the first
	@# downloaded CI build, which ran fine on the runner that built it.
	@# The test is the shim's own strings, so a machine whose sdl2 is
	@# still CLASSIC bundles nothing extra; needing SDL3 and finding
	@# none is the hard stop the missing-shim case already earns.
	SDL=$$(otool -L $(MPY_UNIX) | awk '/libSDL2/ {print $$1; exit}'); \
	if strings -a "$(APP_DIR)/Contents/Frameworks/$${SDL##*/}" \
	        | grep -q 'libSDL3'; then \
	    SDL3="$$(brew --prefix sdl3 2>/dev/null)/lib/libSDL3.0.dylib"; \
	    if [ ! -f "$$SDL3" ]; then \
	        echo "this SDL2 is sdl2-compat and needs libSDL3," \
	             "which brew has not got - cannot bundle"; \
	        exit 1; \
	    fi; \
	    cp "$$SDL3" "$(APP_DIR)/Contents/Frameworks/libSDL3.dylib"; \
	    chmod u+w "$(APP_DIR)/Contents/Frameworks/libSDL3.dylib"; \
	fi
	codesign --force --sign - --timestamp=none \
	    "$(APP_DIR)/Contents/MacOS/micropython" 2>/dev/null || true
	codesign --force --deep --sign - --timestamp=none "$(APP_DIR)" \
	    2>/dev/null || true
	@echo "→ $(APP_DIR)   (open it, or: make app-run)"

app-run: app
	open "$(APP_DIR)"

# Everything the Python side imports that a generator makes -- what a
# build that freezes or packages the tree needs beyond the binary.
.PHONY: desktop-assets
desktop-assets: $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_DRUMS_C)

# ---- Windows: a zip holding tulip2.exe and SDL2.dll -----------------------
#
# Cross-compiled with MinGW-w64 in Docker, from a copy of the tree (the
# AppImage's reasoning) -- windows/build.sh is the recipe and
# windows/README.md the design. MicroPython's windows port with tulip2's C
# modules, Tulip's Python frozen in, WinHTTP for networking.
.PHONY: windows-zip
windows-zip: $(BUILD_INFO)
	sh windows/build-in-docker.sh

# ---- Linux: an AppImage -----------------------------------------------
#
# `make appimage` ON LINUX packages the desktop build as
# build/appimage/Tulip_2-<arch>.AppImage (linux/make_appimage.sh has the
# why). `make linux-appimage` does the same FROM ANYWHERE WITH DOCKER, in
# an Ubuntu 22.04 container (linux/Dockerfile) -- the oldest glibc we
# support, since an AppImage runs on glibc as new as the one it was built
# on or newer. It builds from a COPY of the tree (build/linux-src), so the
# container's objects never land in micropython/ports/unix/build-standard
# where this machine's own build lives. LINUX_ARCH=amd64 or arm64.
.PHONY: appimage linux-appimage
appimage: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS)
	sh linux/make_appimage.sh

LINUX_ARCH ?= amd64
linux-appimage: $(BUILD_INFO)
	sh linux/build-in-docker.sh $(LINUX_ARCH)


.PHONY: run-src
.PHONY: submodules mac run test test-edit test-vt bench-edit shots test-rally fontshow test-fontshow test-fontshow-glyphs test-back test-reload test-timer test-ticks test-devices \
        web web-run \
        esp32-p4 esp32-p4-flash \
        esp32-p4x esp32-p4x-flash esp32-p4-drums esp32-p4x-drums clean \
        elecrow-v1 elecrow-v1-flash elecrow-v1-image \
        tab5 tab5-flash tab5-image \
        serial-log serial-log-install serial-log-uninstall \
        serial-log-pause serial-log-resume

# one-time setup. The list of what to check out lives in the script, not
# here, because a recursive clone is 767 MB of boards we do not build and
# the reasoning for each exception is worth more room than a recipe line.
submodules:
	tools/bootstrap.sh


# A QSTR ADDED IN A SHARED DRIVER HEADER IS INVISIBLE TO MICROPYTHON'S
# CACHE, and that is the trap CLAUDE.md tells you to answer by deleting
# the build directory. Answering it by hand fails the way hand-answered
# things do: adding c_amy.tap_source() broke the unix build and then the
# web build the same afternoon.
#
# So the targets do it, and what they do is DELETE THE BUILD DIRECTORY.
# Two gentler things were tried first and neither works:
#
#  - dropping genhdr alone: makeqstrdefs re-preprocesses only its CHANGED
#    sources ($? in mkrules.mk), and a header moving changes none of
#    them, so the scan re-ran and took the old QSTR set straight back out
#    of its per-source cache.
#  - touching the .c files as well: the new QSTR then appears, but the
#    incremental pool ends up with it twice — "redefinition of
#    enumerator", which is the failure CLAUDE.md already records three
#    times over.
#
# A full rebuild is ~9 s for web and ~6 s for the desktop now that both
# use every core, and it only happens when a driver header actually
# moved. QSTR_GLOBAL_DEPENDENCIES would be the tidy hook, but a usermod
# fragment is included after mkrules.mk has already expanded that rule's
# prerequisites, so it arrives too late to matter.
define drop_stale_qstrs
	@stamp=$(1)/genhdr/qstr.i.last; \
	if [ -f "$$stamp" ] && [ -n "$$(find drivers -name '*.h' -newer $$stamp 2>/dev/null)" ]; then \
	   echo "  QSTR  a driver header moved -- rebuilding $(notdir $(1)) from clean"; \
	   rm -rf $(1); \
	fi
endef

# ---- mac: MicroPython unix port + surfer, SDL2 window ----

# The unix port builds -Wall -Werror -Wextra; amy and the vendored
# miniaudio.h were written under a looser set (see amy/Makefile), so we
# relax exactly those. It has to be CFLAGS_EXTRA and not the usermod
# fragment's CFLAGS_USERMOD: the port appends CFLAGS_EXTRA last, and for
# warning flags the last one on the command line is the one that counts.
# -Wno-gnu-folding-constant is the older, unrelated one: newer clang vs
# MP v1.28's moductypes.c.
#
# The nofrendo half of this list is SHORT on purpose. That code is from 2000
# and the tree we vendored it from relaxed twenty-odd warnings to build it;
# every one that pointed at a real defect was fixed at the source instead (two
# files called malloc and free without declaring them, which is an ERROR under
# C99 and not merely a warning). What is left below is the genuinely stylistic
# residue -- unused locals, pointer/int casts, an unknown pragma -- and the
# whole point of keeping the list small is that these flags apply to the entire
# build, MicroPython's own sources included.
MAC_CFLAGS_EXTRA := -Wno-gnu-folding-constant \
	-Wno-double-promotion -Wno-float-conversion -Wno-strict-aliasing \
	-Wno-sign-compare -Wno-unused-but-set-variable -Wno-unused-function \
	-Wno-missing-declarations \
	-Wno-unused-variable -Wno-unused-parameter -Wno-unknown-pragmas \
	-Wno-pointer-to-int-cast -Wno-int-to-pointer-cast \
	-Wno-implicit-fallthrough

# ---- libffi, and why `make mac` used to fail on a clean machine -------
#
# The unix port's `ffi` module finds its headers with
#
#     LIBFFI_CFLAGS := $(shell pkg-config --cflags libffi)
#
# and $(shell) FAILS SILENTLY: with no pkg-config, or no libffi.pc it can
# see, that expands to nothing, make carries on, and modffi.c then
# compiles with no include path at all. What a collaborator sees is
#
#     modffi.c:40:10: fatal error: 'ffi.h' file not found
#
# which points at a header rather than at the missing tool, so the
# obvious move -- `brew install libffi` -- does not help. It is also why
# this never showed up here: macOS ships a libffi.pc inside the Command
# Line Tools SDK, so a machine with those installed resolves it with no
# PKG_CONFIG_PATH set and the whole problem is invisible.
#
# Three steps, in the order that keeps the most working:
#   1. use the system libffi if pkg-config can find it, as before;
#   2. otherwise add Homebrew's, which is KEG-ONLY -- brew deliberately
#      does not symlink libffi, because macOS ships its own, so its .pc
#      is somewhere pkg-config will never look unaided;
#   3. otherwise build with MICROPY_PY_FFI=0 and SAY SO. Nothing in
#      tulip2 imports ffi (checked), so this costs the desktop REPL a
#      module nobody here uses and buys a machine that builds with no
#      setup at all. Better than a fatal error about the wrong file.
MAC_HAS_FFI := $(shell pkg-config --exists libffi 2>/dev/null && echo yes)
ifneq ($(MAC_HAS_FFI),yes)
  BREW_FFI_PC := $(shell brew --prefix libffi 2>/dev/null)/lib/pkgconfig
  MAC_HAS_FFI := $(shell PKG_CONFIG_PATH=$(BREW_FFI_PC) pkg-config --exists \
                   libffi 2>/dev/null && echo yes)
  ifeq ($(MAC_HAS_FFI),yes)
    export PKG_CONFIG_PATH := $(BREW_FFI_PC):$(PKG_CONFIG_PATH)
  else
    MAC_FFI := MICROPY_PY_FFI=0
  endif
endif

# amy's CoreMIDI backend, the one Objective-C file in the build. MP's
# make rules compile .c only, so it becomes a one-object archive that
# bindings/tulip2/micropython.mk passes to the linker. Not built (or
# needed) off macOS: amy_midi.c stubs run_midi there itself.
ifeq ($(shell uname -s),Darwin)
# THE OLDEST macOS THE APP RUNS ON. Left alone, clang targets whatever
# macOS it is running on, and the released app was built on a macOS 26
# runner -- so it would not open on 15 or earlier, whatever Info.plist's
# LSMinimumSystemVersion claimed. 15 is the floor anyway: the SDL2 we
# bundle comes from Homebrew, whose bottles target the runner's release
# and the one before it. Keep macos/Info.plist's LSMinimumSystemVersion
# in step.
MACOS_MIN := 15.0
export MACOSX_DEPLOYMENT_TARGET := $(MACOS_MIN)
# ...and MicroPython's build does not rebuild for a changed flag, while
# the runner reuses its build directories -- so objects built for another
# target would be linked in silently. This stamp is rewritten only when
# MACOS_MIN changes, clears what make cannot see (MicroPython's and
# surfer's object dirs), and the two archives below depend on it.
MACOS_STAMP := build/.macos_min
$(MACOS_STAMP): FORCE
	@mkdir -p build
	@if [ "$$(cat $@ 2>/dev/null)" != "$(MACOS_MIN)" ]; then \
	    echo "macOS target -> $(MACOS_MIN): rebuilding the desktop objects"; \
	    rm -rf $(MPY)/ports/unix/build-standard $(SURFER)/build/obj \
	           $(SURFER)/build/libsurfer.a; \
	    echo "$(MACOS_MIN)" > $@; \
	fi

AMY_MIDI_LIB := build/libamy_macos_midi.a
$(AMY_MIDI_LIB): $(AMY)/src/macos_midi.m $(MACOS_STAMP)
	@mkdir -p build
	clang -c -O2 -DMACOS -I$(AMY)/src -o build/amy_macos_midi.o $<
	ar rcs $@ build/amy_macos_midi.o

# ...and tulip2's own Objective-C file, the Devices menu in the mac menu
# bar (drivers/mac_menu.m), on the same terms and for the same reason.
# Its MicroPython module is drivers/mac_menu.c and is a usermod SOURCE:
# the QSTR scan only walks .c and would never see this archive. See
# drivers/mac_menu.h for the seam between the two.
MAC_MENU_LIB := build/libmac_menu.a
$(MAC_MENU_LIB): drivers/mac_menu.m drivers/mac_menu.h $(MACOS_STAMP)
	@mkdir -p build
	clang -c -O2 -DMACOS -Idrivers -I$(AMY)/src -o build/mac_menu.o $<
	ar rcs $@ build/mac_menu.o
endif

# the Gamma 9001 drum banks as C data (3.7 MB), linked into the desktop
# build the way the web build does it — the device reads the same bytes
# from its `drums` flash partition instead. One generator makes both.
AMY_DRUMS_C := $(AMY)/build/drums_bin.c
$(AMY_DRUMS_C): $(AMY)/sounds/gamma9001/manifest.json
	cd $(AMY) && python3 -m amy.headers gamma9001

# tulip2 drives this build (bindings/tulip2/micropython.mk), the same way
# micropython.cmake drives the device one: surfer comes in as a pure
# library, AMY and tulip2's c_amy ride alongside it. surfer's own `mpy`
# target still works standalone — it just has no AMY in it.
# MP only knows libsurfer.a as a linker flag, not a dependency, so drop
# the binary to force a relink when the lib changes.
mac: $(MACOS_STAMP) $(AMY_MIDI_LIB) $(MAC_MENU_LIB) $(AMY_DRUMS_C) $(BUILD_INFO) mpy-patches
	$(call drop_stale_qstrs,$(MPY)/ports/unix/build-standard)
	$(MAKE) -C $(MPY)/mpy-cross
	$(MAKE) -C $(SURFER) gen build/libsurfer.a
	rm -f $(MPY_UNIX)
	@if [ -n "$(MAC_FFI)" ]; then \
	  echo "note: no libffi through pkg-config, building without the"; \
	  echo "      ffi module (nothing in tulip2 uses it). To get it:"; \
	  echo "      brew install pkg-config libffi"; \
	fi
	$(MAKE) -C $(MPY)/ports/unix USER_C_MODULES=$(abspath bindings) \
		SURFER_DIR=$(SURFER) $(MAC_FFI) \
		CFLAGS_EXTRA="$(MAC_CFLAGS_EXTRA)"
	@echo "→ $(MPY_UNIX)"

# `-c 'import tulip'` rather than running python/tulip.py as a script, so
# the name `tulip` is claimed by the real module before anything else can
# claim it. amy's C-API resolver does `import tulip` at import (it wants
# tulipcc's C module) — as a script this file is __main__, the name is
# free, and that import RE-EXECUTES it, booting a second Tulip on top of
# the first. Importing it by name is also what device and web do.
ifeq ($(shell uname -s),Darwin)
run: app
	@# THE APP, not the bare binary: the Dock, the menu bar and Cmd-Tab
	@# then say "Tulip 2" with its icon, and the Devices menu and
	@# Settings... are there. Run in the foreground, so the terminal still
	@# gets the output and still works as a second keyboard (_Stdin).
	@# TULIP_DEV tells launch.sh this is a checkout, not an installed app,
	@# so settings' Update tab says git pull rather than offering to swap
	@# build/Tulip 2.app for a download.
	TULIP_DEV=1 "$(APP_DIR)/Contents/MacOS/tulip2"
else
# Linux (and anything else): straight off the source tree -- the .app is a
# mac thing, and `make appimage` is the packaged Linux build
run: run-src
endif

# The old way, straight off the source tree with no bundle: nothing is
# copied, so it starts a second or two sooner. `micropython` in the Dock.
run-src: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) -c 'import tulip'

# smoke test: boot tulip mode, type `import gamma9001` into the on-screen
# REPL, screenshot, exit. Passing = the gamma9001 UI came up.

#
# A screenshot alone is NOT enough, learned the hard way: an app that
# throws part way through building its scene still leaves a plausible
# half-built UI on the glass, and the file was non-empty, so this target
# went green while the drum machine was dead. tulip.py mirrors every
# traceback to stdout, so fail on that too.
test: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'import gamma9001\n' \
		SURF_SHOT=$(abspath build)/tulip2_smoke.ppm \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/smoke.log
	@test -s build/tulip2_smoke.ppm || { echo "FAIL: no screenshot"; exit 1; }
	@if grep -q Traceback build/smoke.log; then \
		echo "FAIL: the app raised —"; cat build/smoke.log; exit 1; fi
	@echo "OK → build/tulip2_smoke.ppm"

# A Python exception in an app must kill THAT APP, not the machine. Fed
# in at the prompt rather than run as a script, because what is under
# test is tulip's own host loop -- see tools/test_crash.py. The
# screenshot is the proof the loop survived: it is taken at frame 10,
# several frames after the crash.
.PHONY: test-crash test-stdin
test-stdin: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" TULIP_STDIN=0 \
		SURF_REPL_FEED=$$'exec(open("$(abspath tools/test_stdin.py)").read())\n' \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/stdin.log
	@grep -q "STDIN-TEST OK" build/stdin.log || { \
		echo "FAIL:"; cat build/stdin.log; exit 1; }
	@echo "OK → the terminal is a keyboard, metered under surfer's ring"

test-crash: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'exec(open("$(abspath tools/test_crash.py)").read())\n' \
		SURF_SHOT=$(abspath build)/crash.ppm \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/crash.log
	@test -s build/crash.ppm || { echo "FAIL: the machine died with the app"; exit 1; }
	@grep -q "CRASH-TEST OK" build/crash.log || { \
		echo "FAIL: —"; cat build/crash.log; exit 1; }
	@grep -q "crasher crashed" build/crash.log || { \
		echo "FAIL: the crash was not reported to the console"; exit 1; }
	@echo "OK → an app took itself down and nothing else"

# Rally's HAND, driven by real taps through surfer's touch queue: the
# two badges on a card you have picked up, and the three ways out of it.
# The rules engine is make test-rally; this is the finger.
.PHONY: test-rally-ui
test-rally-ui: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(WORLDAPPS_PATH)" \
		SURF_REPL_FEED=$$'exec(open("$(abspath tools/test_rally_ui.py)").read())\n' \
		SURF_SHOT=$(abspath build)/rally_ui.ppm \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/rally_ui.log
	@grep -q "RALLY-UI OK" build/rally_ui.log || { \
		echo "FAIL: —"; cat build/rally_ui.log; exit 1; }
	@if grep -q Traceback build/rally_ui.log; then \
		echo "FAIL: it raised —"; cat build/rally_ui.log; exit 1; fi
	@echo "OK → the badges, and the three ways out"

# Solitaire's stock and waste, off the FRAMEBUFFER: a deal of three fans
# three, the short packet at the end of a pass fans TWO (it used to fan
# the last three cards whatever had happened, which is a table that lies
# about where the packets fall), recycling restores the stock's order,
# and undo of a deal and of a recycle put things back the way they were.
# Plus the shuffle, chi-squared under the interpreter the app runs on.
.PHONY: test-solitaire
test-solitaire: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(CARD_ASSETS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'exec(open("$(abspath tools/test_solitaire.py)").read())\n' \
		SURF_SHOT=$(abspath build)/solitaire.ppm \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/solitaire.log
	@grep -q "SOLITAIRE OK" build/solitaire.log || { \
		echo "FAIL: —"; cat build/solitaire.log; exit 1; }
	@if grep -q Traceback build/solitaire.log; then \
		echo "FAIL: it raised —"; cat build/solitaire.log; exit 1; fi
	@echo "OK → the packet, the pass and the undo"

# The NES, in the machine: that a frame reaches the FRAMEBUFFER (a missing
# spr.damage() is a black window and a green test), that the picture moves,
# that START reaches the cart, that no cart is a message rather than a
# traceback, and that quitting frees the Image and can be done twice.
#
# A cart is somebody's copyrighted game, so none is committed: point NES_ROM
# at one, or drop a .nes in the user directory. With neither, this SKIPS —
# `make test-web` does the same where there is no browser.
.PHONY: test-nes
test-nes: mac $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@mkdir -p build
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(if $(NES_ROM),NES_ROM="$(abspath $(NES_ROM))",) \
		SURF_REPL_FEED=$$'exec(open("$(abspath tools/test_nes.py)").read())\n' \
		SURF_SHOT=$(abspath build)/nes_ui.ppm \
		$(MPY_RUN) -c 'import tulip' 2>&1 | tee $(abspath build)/nes_ui.log
	@grep -q "NES OK" build/nes_ui.log || { \
		echo "FAIL: —"; cat build/nes_ui.log; exit 1; }
	@if grep -q Traceback build/nes_ui.log; then \
		echo "FAIL: it raised —"; cat build/nes_ui.log; exit 1; fi
	@echo "OK → a NES frame on the glass, and a button that reaches it"

# The emulator with NO MicroPython and no window: loads a .nes, runs N
# frames, writes the last as a PPM. This is the thing to reach for when the
# window is black — it answers "is the 6502 running, is the palette right,
# is the stride right" in a build that takes a second, and leaves only the
# binding as a suspect. See tools/nes_harness.c.
NES_SRCS := $(wildcard drivers/nofrendo/*.c) \
	drivers/nofrendo/cpu/nes6502.c \
	$(wildcard drivers/nofrendo/nes/*.c) \
	$(wildcard drivers/nofrendo/mappers/*.c) \
	$(wildcard drivers/nofrendo/sndhrdw/*.c)

.PHONY: nes-harness
nes-harness: build/nes_harness
build/nes_harness: tools/nes_harness.c drivers/nes_host.c $(NES_SRCS)
	@mkdir -p build
	$(CC) -O2 -std=gnu11 -Idrivers/nofrendo/include -Idrivers \
		-Wno-unused-variable -Wno-unused-parameter -Wno-unknown-pragmas \
		-Wno-pointer-to-int-cast -Wno-int-to-pointer-cast \
		-Wno-unused-function -Wno-unused-but-set-variable \
		$^ -o $@
	@echo "→ $@   (build/nes_harness <rom.nes> [frames] [out.ppm])"

# Calls checked against the defs in the same file, without running any
# of it. Cheap, and it is the check that would have caught rally's say()
# before a tap did. Needs no build.
.PHONY: lint
lint:
	@python3 tools/check_calls.py
	@python3 tools/check_manifests.py

# A saved font that no longer exists must not brick the boot. Found on
# the bench: a P4X remembering `mono16g` from before the font cull came
# up black, because the settings file PARSED and prefs.py only guards
# against one that does not.
test-fonts-missing: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(abspath $(MPY))/ports/unix/build-standard/micropython \
		$(abspath tools/test_fonts_missing.py)


# the editor chain, headless: keys -> pye -> VT parser -> textgrid -> disk.
# Scripted keystrokes go in through the same io_device the keyboard uses,
# so what runs is what ships.
# Every app's picture, for the README gallery. One process per app; the
# list comes from ui.FROZEN_APPS so the gallery cannot drift from what the
# launcher offers.
shots: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_KWMAP) $(PIPES_ASSETS) $(TRACK_MODELS)
	TULIP_PATH="$(TULIP_PATH)" python3 tools/shoot_apps.py $(APPS)

test-edit: mac $(EDITOR_ASSETS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_edit.py)

# the VT parser on its own, which is what an ssh session is made of. A
# terminal fails in a way that still looks like text -- a dropped CSI G
# draws the same words with the gaps closed up, which reads as a font
# problem -- so this asserts the SHADOW buffer cell by cell, against
# literals captured off a real Claude Code session through a pty.
test-vt: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_vt.py)

# what the editor's redraw paths COST, on a real file. Desktop numbers,
# so read the ratios: a one-line scroll that costs a full screen is wrong
# on any machine, and that is what this is here to catch.
bench-edit: mac $(EDITOR_ASSETS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/bench_edit.py) \
		$(abspath apps/tb303.py)

# the AMY allocator, headless: gamma9001 and parallax alive at once, and
# the numbers they were handed checked for collisions -- plus a switch
# cycle, which is where the audio teardown/rebuild pair has to be
# symmetric. Captures the real wire messages.
.PHONY: test-synth
test-synth: mac $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_synth.py)

# The per-bus sequencer in the real build, audio running: tools/test_bus_seq.py.
# The sequencer alone, against amy with no MicroPython: make -C tests.
.PHONY: test-bus-seq
test-bus-seq: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_bus_seq.py)

# gamma9001's export: a beat as a self-contained .py module. The module
# it writes is imported from a scratch dir and driven for real against
# the same allocator gamma9001 holds — collisions are the whole point —
# and the panel is driven through surfer's touch and key queues, since a
# name field a test assigns to passes on an app nobody can type into.
.PHONY: test-gamma-export
test-gamma-export: mac $(GAMMA_SOUNDS) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS)
	@rm -rf $(abspath build/gexport_home)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/gexport_home)" \
		$(MPY_RUN) $(abspath tools/test_gamma_export.py)

# The task bar, headless: slot layout at every app count, which button is
# sunken, close boxes, and that a full node pool cannot break switching.
# Bare UIScreens rather than real apps -- eight real ones do not fit in
# surfer's node pool, and the bar cannot tell the difference.
.PHONY: test-taskbar
# what time the machine thinks it is: the two zone behaviours (a host
# owns its own, a device keeps UTC and applies an offset) and the NTP
# exchange, driven through a fake socket rather than the network -- a
# test that reaches the internet is a test that fails on a train.
# the settings app, which is what surfer's tabs widget was added for:
# the strip picks, and — the half a screenshot cannot show — the page you
# are not looking at is really gone, so a control on it cannot be tapped
# through the one in front.
# IT NEEDS ITS OWN DRAWER, because it presses SAVE. prefs is anchored at
# fs.root() (appdata's rule, and the reason a settings save survives a
# cd) -- so without TULIP_HOME this test writes the DEFAULTS over the
# real settings file: wifi ssid and password, fonts, colours, launcher
# groups and the World token, all reset, silently. Exactly the trap
# test-gamma-export records, arriving through prefs instead of appdata.
test-settings: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@rm -rf $(abspath build/settings_home)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/settings_home)" \
		$(MPY_RUN) $(abspath tools/test_settings.py)
.PHONY: test-settings

test-clock: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_clock.py)
.PHONY: test-clock

# `friend`, headless: the keyboard and the finger, which is everything a
# screenshot of a chat window cannot show — a typed line reaching the
# transcript, wrapping that neither drops a word nor eats the columns out
# of /help, scrolling clamped at both ends, and /quit going through the
# frame instead of tearing down the group it is drawing into.
test-friend: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_friend.py)
.PHONY: test-friend

# headless: emoji, which is fontshow's THIRD TAB rather than an app of
# its own — same question, so it was two names in the launcher for one
# specimen sheet. A screenshot cannot show any of this — the wrong
# atlas draws a plausible piece of a letter, a wide glyph clipped to one
# cell is a convincing narrow picture, and a name that is not in the set
# drawing anything at all would be undetectable downstream. So it reads
# the FRAMEBUFFER for the grid half and drives the sheet's taps through
# surfer's own touch queue.
test-emoji: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_emoji.py)

# headless: the ONE file picker. Everything is driven through surfer's
# real touch queue, because "is this reachable by a finger" is the whole
# question and calling the handler assumes the answer — a handler on the
# row's background rect leaves the name and icon dead and looks
# identical in a screenshot, which is how two apps shipped it.
# nodes -- the node editor. What a screenshot cannot show: a generator
# dragged out of the palette landing as a node, a cord rubber-banded from
# an output to an input through surfer's real touch queue, that cord
# FOLLOWING the node it is patched to when the node is dragged (read out
# of the paper's own pixels), a tap opening the inspector and its knob
# writing a param, and the audio graph reaching AMY only along a path
# that ends at audio out.
test-nodes: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	@rm -rf $(abspath build/nodes_home)
	cd $(SURFER) && MICROPYPATH="$(WORLDAPPS_PATH)" \
		TULIP_HOME="$(abspath build/nodes_home)" \
		$(MPY_RUN) $(abspath tools/test_nodes.py)
.PHONY: test-nodes

test-pick: mac $(TASKBAR_ASSETS) $(EDITOR_ASSETS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_pick.py)

# AT THREE SCREEN SHAPES, and that is the point of the loop rather than
# thoroughness for its own sake: the bar's numbers are all derived now —
# how many slots fit, how wide they are, how tall the strip is — and a
# derivation is only as good as the shapes it was tried on. The 7" panel
# (and the desktop, and a laptop browser), the 8.8" strip at 1.5 px per
# point, and a phone held upright, where the bar fits ONE slot and pages
# a dozen apps through it. TULIP_SCREEN is read in ui.py at import, so
# each shape is its own process.
TASKBAR_SHAPES := 1024x600:169 1920x480:224 402x874:163

test-taskbar: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	@for shape in $(TASKBAR_SHAPES); do \
		echo "---- $${shape%%:*} ----"; \
		cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
			TULIP_SCREEN=$${shape%%:*} TULIP_DPI=$${shape##*:} \
			$(MPY_RUN) $(abspath tools/test_taskbar.py) || exit 1; \
	done

# the file manager, headless, and it runs in a SCRATCH DIRECTORY because
# it deletes things: fs.setup() chdirs into the user's real Tulip
# directory at boot, so a driver that writes where it stands writes among
# somebody's actual apps and songs. Two halves a screenshot cannot show —
# the column arithmetic (an emoji owns two cells and set_cells advances
# by one, so an off-by-one draws a perfectly convincing listing with the
# first letter of every name under a picture), read back out of the
# FRAMEBUFFER; and what is on the disk after a question was answered no.
# the SSH client. The crypto half runs always, against published test
# vectors, and needs no network; the LIVE half needs an sshd and skips
# with a message when SSH_TEST_HOST is unset -- test-nes's bargain.
# It runs under the real MicroPython on purpose: three of these checks
# passed under CPython and failed on the VM (no hashlib.sha512, no
# int.bit_length, no `del bytearray[:n]`).
test-ssh: mac
	SSH_TEST_TMP="$(abspath build)" $(MPY_RUN) $(abspath tools/test_ssh.py)
.PHONY: test-ssh

test-files: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		FILES_TMP="$(abspath build/files_test)" \
		$(MPY_RUN) $(abspath tools/test_files.py)
.PHONY: test-files

# hexdump("x.bin"): its rows against the real `hexdump -C`, and that a
# scrolled screen holds what a freshly drawn one would.
test-hexdump: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	mkdir -p build/hexdump_test
	head -c 5003 $(MPY_UNIX) > build/hexdump_test/x.bin
	hexdump -v -C build/hexdump_test/x.bin > build/hexdump_test/x.txt
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		HEX_TMP="$(abspath build/hexdump_test)" \
		$(MPY_RUN) $(abspath tools/test_hexdump.py)
.PHONY: test-hexdump

# an exclusive app's files and its shelf on TULIP WORLD, against a real
# world_api on this machine. Runs the committed tools/tx/calls.tx, so it
# needs no RISC-V compiler.
test-tx: mac $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_PY) tools/test_tx.py
.PHONY: test-tx

# pixie's viewer: which SOURCE PIXEL landed in which cell, read back out
# of the grid box's own canvas and out of the framebuffer -- the two draw
# paths (a scaled sprite under BAKE_CELL, a fill per pixel at or above
# it) are two separate pieces of pan arithmetic, and an off-by-one in
# either draws a perfectly convincing grid of the wrong pixels. Plus the
# pinch invariant, which does not look broken when it is wrong: it looks
# slippery.
# the animated-asset FORMAT: an ordinary PNG reads as not-an-animation, a
# tagged one still decodes in a tool that ignores the chunk (the whole
# argument for this container), the frame size is derived rather than
# stored, re-tagging replaces, and the alignment arithmetic that exists
# because frames are trimmed to their ink and come in different sizes.
# audiofile.py: MP3, WAV and AIFF. Decodes a two-tone file in every format
# and measures it (length, pitch, side, noise), then plays through AMY.
test-audiofile: mac
	rm -rf build/audiofile_home && mkdir -p build/audiofile_home
	cd build/audiofile_home && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/audiofile_home)" \
		TEST_DATA="$(abspath tools/testfiles)" SDL_VIDEODRIVER=dummy \
		$(MPY_RUN) $(abspath tools/test_audiofile.py)
.PHONY: test-audiofile

# synth.tap() and rack: one app's sound through another's effects,
# measured at the output. Needs an audio device; skips without one.
test-rack: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	rm -rf build/rack_home && mkdir -p build/rack_home
	cd build/rack_home && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/rack_home)" SDL_VIDEODRIVER=dummy \
		$(MPY_RUN) $(abspath tools/test_rack.py)
.PHONY: test-rack

# the player app: its folders, its playlist, and going on in the background
test-player: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	rm -rf build/player_home && mkdir -p build/player_home
	cd build/player_home && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/player_home)" SDL_VIDEODRIVER=dummy \
		$(MPY_RUN) $(abspath tools/test_player.py)
.PHONY: test-player

# the beat tracker, and rack's use of it, on a loop of known tempo
test-beat: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	rm -rf build/beat_home && mkdir -p build/beat_home
	cd build/beat_home && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/beat_home)" SDL_VIDEODRIVER=dummy \
		$(MPY_RUN) $(abspath tools/test_beat.py)
.PHONY: test-beat

# c_cc, the on-machine C compiler: the language (the upstream subset plus
# for, op=, static, short, casts), the helpers, the error messages, and a
# shader and an audio effect run for real. The desktop INTERPRETS the RV32
# code the compiler emits, so this checks the instructions the device will
# execute -- everything but the device's own jump into executable RAM.
test-cc: mac $(TASKBAR_ASSETS) $(APP_ICONS)
	rm -rf build/cc_home
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME="$(abspath build/cc_home)" \
		$(MPY_RUN) $(abspath tools/test_cc.py)
.PHONY: test-cc

test-anim: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_anim.py)
.PHONY: test-anim

# surfer.mesh + the lowpoly demo: the binding's contract against a GLB
# built in the test, the BAKED models loading and spinning, and the app
# reaching the composed FRAMEBUFFER — a forgotten damage() is a black
# sprite and a green test everywhere short of it.
test-mesh: mac $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(TRACK_MODELS) $(TASKBAR_ASSETS) $(APP_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_mesh.py)
.PHONY: test-mesh

test-track: mac $(TRACK_MODELS) $(TASKBAR_ASSETS) $(APP_ICONS)
	cd $(SURFER) && MICROPYPATH="$(WORLDAPPS_PATH)" \
		$(MPY_RUN) $(abspath tools/test_track.py)
.PHONY: test-track

test-pixie: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_pixie.py)
.PHONY: test-pixie

# appdata (an app's own saved settings, the round trip and the three ways
# it may fail) and midicontrol -- what a screenshot cannot show: which
# control a tap on a readout picked, save vs cancel, the CC reaching the
# wire without repeating itself, and "send to apps" coming back round
# through amy's receive path to a midi.add subscriber. It chdirs into
# build/mcdata so it writes ITS app data and not the user's.
# every call docs/tulip2_api.md documents, actually executed -- plus every
# module name the markdown mentions, checked to exist. A doc whose
# examples do not run is a doc you stop trusting; this one found two
# plausible-looking wrong signatures on its first run.
# the deferred/coroutine scheduler: timers, drift, and the thing that
# would make the whole design a lie if it were wrong -- that a task
# really SUSPENDS between polls rather than running to completion.
test-task: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_task.py) $(abspath .)

test-api: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_api_doc.py) \
		$(abspath docs/tulip2_api.md)

test-midicontrol: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools/test_midicontrol.py)

# the tracker, headless: the keyboard (where `1` is a note cut and where
# it is the digit 1), the slot budget, the transport, and the two rules
# it could break in silence -- that a backgrounded music app keeps
# playing, and that a drum kit only sounds on a synth number that is
# also a MIDI channel.
.PHONY: test-tracker
test-tracker: mac $(VOICES_PATCHES) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(WORLDAPPS_PATH)" \
		$(MPY_RUN) $(abspath tools/test_tracker.py)

# Rally 1000's rule engine, headless: whole games played by the app's own
# AI on both sides. It counts the deck after every single card, which is
# the only way to catch a card played twice, and it needs the games rather
# than the assertions -- the rules that break are the ones that only come
# up when a Coup Fourre lands on the last card of an extended hand.
test-rally: mac
	cd $(SURFER) && MICROPYPATH="$(WORLDAPPS_PATH)" \
		$(MPY_RUN) $(abspath tools/test_rally.py)

# fontshow: every font in surfer's registry on screen at once, paged.
# Arrows or the buttons page. The list is enumerated, so a face added to
# surfer's TTF_NAMES shows up here with no edit.
fontshow: mac
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'import fontshow\n' \
		$(MPY_RUN) -c 'import tulip'

# headless: one screenshot per page, so a font rebake can be eyeballed
# without a window. Page count follows the fonts, hence the glob.
# An editor re-reads its file when friend rewrites it -- and refuses to,
# loudly, when the buffer has unsaved changes.
test-reload: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools)/test_reload.py

# Quitting an app returns to the one you came from, not to the REPL.
test-back: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools)/test_back.py

# The SCREEN timers: app time (frozen while backgrounded, dead with the
# quit), driven through the real ui.tick() with the clock stubbed at the
# documented seam -- the suspension claim is the whole design and is
# exactly what a screenshot cannot show.
# Which audio device and which MIDI port -- the mac Devices menu's other
# half (python/audiodev.py). The menu itself is AppKit's and cannot be
# pulled down headlessly, so the seam is c_macmenu.pick(), which sets the
# very latch a real click sets; everything below that runs for real.
#
# ITS OWN DRAWER, because it writes prefs and the real ones are somebody's
# actual settings -- make test-gamma-export was autosaving over a real
# song for a while before that was noticed.
test-devices: mac
	rm -rf build/devices_home && mkdir -p build/devices_home
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		TULIP_HOME=$(abspath build/devices_home) \
		$(MPY_RUN) $(abspath tools)/test_devices.py

test-timer: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools)/test_timer.py

# synth.Ticks -- the musical-clock callback an app schedules from. What
# it checks is what the app leaning on it cannot: that every tick handed
# over is in the FUTURE (a handler writes events, and an event in the
# past fires at once), that the windows tile the timeline exactly once
# (a gap is a dropped beat, an overlap a doubled one, and neither shows
# in anything but a ledger), and that a stall re-anchors instead of
# replaying four bars at you. Plus the one thing no scenario test can
# see: that it is polled from the HOST tick and not from ui.tick(),
# which is the entire reason it exists rather than being four lines in
# somebody's frame() -- read out of the source, test-edit's rule.
test-ticks: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools)/test_ticks.py

# The glyph tab, driven: picking a face rebuilds the table, the table
# matches Font.codepoints(), and a mono face really does carry CP437. A
# screenshot cannot show this -- a missing glyph draws as '?', which is
# indistinguishable from a font that has '?' there.
test-fontshow-glyphs: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS)
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		$(MPY_RUN) $(abspath tools)/test_fontshow_glyphs.py

test-fontshow: mac
	@mkdir -p build
	@rm -f build/tulip2_fontshow*.ppm
	cd $(SURFER) && MICROPYPATH="$(TULIP_PATH)" \
		SURF_REPL_FEED=$$'import fontshow\n' \
		SURF_SHOT=$(abspath build)/tulip2.ppm \
		$(MPY_RUN) -c 'import tulip'
	@ls build/tulip2_fontshow*.ppm

# ---- web: tulip mode in the browser ----
# micropython webassembly port + surfer, via surfer's web variant.
# Needs emscripten (brew install emscripten).

# tulip2 owns this build too (see `mac`): its own variant + manifest, with
# surfer pulled in as the UI library. The user filesystem is IDBFS, so a
# file written at the prompt is still there after a reload.
WEB_DIR := build/web
# amy's relaxations for the WEB port, and the same rule as the mac's:
# CFLAGS_EXTRA and not the usermod fragment's CFLAGS_USERMOD, because the
# port appends EXTRA last and for warning flags the last one wins.
#
# -Wno-macro-redefined is the one that actually blocks: amy.h defines
# `true`/`false` itself, the webassembly port compiles -std=c99 where
# stdbool.h has already defined them, and the port builds -Werror. The
# rest match what `make mac` relaxes, for the same reasons.
# -std=gnu11 FIRST, and it is the one that makes this possible at all:
# amy's sources use EM_ASM, which is a statement-expression macro that
# HARD-ERRORS outside -std=gnu* ("EM_ASM does not work in -std=c* modes").
# The webassembly port's Makefile sets -std=c99; CFLAGS_EXTRA is appended
# after it and the last -std wins. tulipcc's web build never hits this
# because its own Makefile sets no -std at all and inherits the
# compiler's gnu default.
WEB_CFLAGS_EXTRA := -std=gnu11 -Wno-macro-redefined -Wno-gnu-folding-constant \
	-Wno-double-promotion -Wno-float-conversion -Wno-strict-aliasing \
	-Wno-sign-compare -Wno-unused-but-set-variable -Wno-unused-function \
	-Wno-missing-declarations -Wno-unused-variable -Wno-unused-parameter

# amy for the browser, PRE-BUILT INTO AN ARCHIVE rather than handed to
# MicroPython as usermod sources — the same trick libamy_macos_midi.a
# already uses, and here it is the only thing that works.
#
# Two of amy's compile requirements cannot be met inside the webassembly
# port's build. Its sources use EM_ASM, which HARD-ERRORS outside
# -std=gnu* ("EM_ASM does not work in -std=c* modes"), and the port sets
# -std=c99. That port honours no late CFLAGS hook: CFLAGS_EXTRA is read
# only by dynruntime.mk, and $(VARIANT_DIR)/mpconfigvariant.mk is
# included at line 23 while -std=c99 lands at line 48, so anything a
# variant appends is overridden. Worse, the QSTR preprocessing pass runs
# over every usermod source with those same flags, so even a per-object
# override would not save the scan.
#
# An archive is compiled on our terms and merely linked, so none of that
# applies. NO MA_ENABLE_AUDIO_WORKLETS: miniaudio is not the output here.
# drivers/amy_web.c renders on the main thread and posts the samples to a
# worklet of its own, which needs no SharedArrayBuffer and so no COOP/COEP
# headers on whatever serves the page.
AMY_WEB_LIB := build/libamy_web.a
AMY_WEB_SRC := $(addprefix $(AMY)/src/, amy.c api.c algorithms.c custom.c \
	patches.c instrument.c amy_midi.c parse.c delay.c envelope.c \
	filters.c oscillators.c transfer.c sequencer.c pcm.c log2_exp2.c \
	interp_partials.c midi_mappings.c cv_trigger.c note_output.c libminiaudio-audio.c)

# ...and the Gamma 9001 drum banks, LINKED IN, which is what amy's own
# web build does (amy/Makefile's build/amy.js compiles drums_bin.c with
# -DGAMMA9001) and what tulipcc's desktop and web builds do. 3.7 MB of
# int16 in a data segment, out of 17 MB of generated C -- the source is
# huge and the payload is not, and it gzips on the wire like the sample
# data it is. Without it every gamma-bank preset (256+) falls through to
# ROM sample 0, so a bank pad plays a TR-808 bass drum: audible, wrong,
# and no error anywhere.
AMY_WEB_SRC += $(AMY_DRUMS_C)
# -DGAMMA9001=1 is NOT optional and NOT about the 3.7 MB banks: it is
# what makes amy.c bake the TR-808 set (pcm_gamma808.h, 19 samples) as
# its ROM bank instead of amy's generic pcm_tiny.h (11). gamma9001's own
# kit is presets 0..18 of that bank, so without the define presets 11..15
# land on the WAVETABLE entries and 16..18 clamp to 0 -- a drum machine
# playing raw wavetable data, which is exactly what "corrupt drum sounds"
# in the browser turned out to be. The desktop has always set it
# (bindings/tulip2/micropython.mk); this build did not, and the two must
# agree or a kit sounds different depending on where you opened it.
# ...and -DBLOCK_SIZE_BITS=6 -- the 64-sample block -- for the identical
# reason one flag along: the c_amy usermod (bindings/tulip2/micropython.mk)
# includes the same amy.h, and the two must not disagree about how long
# amy_out_block is.
AMY_WEB_CFLAGS := -std=gnu11 -Os -DNDEBUG -DAMY_WAVETABLE=1 -DGAMMA9001=1 \
	-DBLOCK_SIZE_BITS=6 -DAMY_MAX_CV_IN=3 -DAMY_MAX_CV_OUT=10 \
	-I$(AMY)/src \
	-Wno-macro-redefined -Wno-strict-aliasing -Wno-double-promotion \
	-Wno-float-conversion -Wno-sign-compare -Wno-unused-parameter \
	-Wno-unused-but-set-variable -Wno-unused-function \
	-Wno-missing-declarations -Wno-unused-variable

# One RULE per object rather than a shell loop, so -j applies: this is
# twenty-odd translation units and drums_bin.c alone is 17 MB of C.
# vpath is what lets one pattern rule serve both amy/src and amy/build.
#
# THE OBJECTS DEPEND ON THE HEADERS, and forgetting that built a machine
# that crashed at boot on one laptop and nowhere else. A submodule bump
# rewrites only the .c files that CHANGED, so a file untouched upstream
# (filters.c) kept its old object — compiled against the old amy.h. One
# field added mid-struct upstream (amy_config_t grew ram_caps_oscs in
# 1.2.145) shifts every later offset in amy_global, so the stale
# filters_init read amy_global.bus at the old offset and amy_start died
# with "memory access out of bounds" — a MIXED-LAYOUT archive, invisible
# to a clean checkout (CI deploys were fine) and blamed on the browser.
# Any header moving rebuilds every object, which -j prices at seconds.
AMY_WEB_HDRS := $(wildcard $(AMY)/src/*.h)
AMY_WEB_OBJ := $(addprefix build/amyweb/,$(notdir $(AMY_WEB_SRC:.c=.o)))
vpath %.c $(AMY)/src $(AMY)/build

# EVERY OBJECT WAITS FOR THE DRUMS GENERATOR (order-only), because it
# REWRITES amy's own pcm_gamma808.h / pcm_samples_gamma808.h in place
# as well as making drums_bin.c: under -j, amy.c compiled in a fresh
# checkout read the header half-written ("unterminated conditional
# directive"), which is how the first CI run after the repo rename --
# a new, empty workspace -- failed. drums_bin.o has its own rule since
# its source does not exist when make starts, so the pattern above
# cannot find it through vpath.
build/amyweb/%.o: %.c $(AMY_WEB_HDRS) | $(AMY_DRUMS_C)
	@mkdir -p build/amyweb
	@echo "  EMCC $(<F)"
	@emcc $(AMY_WEB_CFLAGS) -c $< -o $@

build/amyweb/drums_bin.o: $(AMY_DRUMS_C) $(AMY_WEB_HDRS)
	@mkdir -p build/amyweb
	@echo "  EMCC $(<F)"
	@emcc $(AMY_WEB_CFLAGS) -c $< -o $@

$(AMY_WEB_LIB): $(AMY_WEB_OBJ)
	emar rcs $@ $(AMY_WEB_OBJ)

# nofrendo for the browser, PRE-BUILT INTO AN ARCHIVE for exactly amy's
# reason above and not for a new one: the webassembly port honours no late
# CFLAGS hook, so the -Wno- list in WEB_CFLAGS_EXTRA never reaches a usermod
# source, and this is code from 2000 compiled by a build that runs -Werror
# over unused locals, unknown pragmas and float/double promotion. Everything
# that pointed at a real defect was fixed at the source (see
# drivers/nofrendo/README.tulip.md); what is left is style, and an archive is
# where style that is not ours belongs.
#
# drivers/nes.c is NOT in here and must not be: it carries MP_REGISTER_MODULE
# and the c_nes QSTRs, and the QSTR scan only walks usermod SOURCES. It is
# modern C and compiles clean under the port's own flags.
NES_WEB_LIB := build/libnes_web.a
NES_WEB_SRC := $(NES_SRCS) drivers/nes_host.c
NES_WEB_CFLAGS := -std=gnu11 -Os -DNDEBUG \
	-Idrivers/nofrendo/include -Idrivers \
	-Wno-unused-variable -Wno-unused-parameter -Wno-unknown-pragmas \
	-Wno-unused-function -Wno-unused-but-set-variable \
	-Wno-double-promotion -Wno-float-conversion -Wno-sign-compare \
	-Wno-pointer-to-int-cast -Wno-int-to-pointer-cast \
	-Wno-strict-aliasing -Wno-missing-declarations

# One RULE per object rather than a shell loop, so -j applies -- amy's note
# above, and this is 58 translation units. vpath is what lets one pattern rule
# serve five source directories; every basename across them is unique, which
# is what makes notdir safe here.
# The same header rule as amy's archive above, for the same stale-object
# reason: nofrendo's headers all live in include/, and nes_host.c is the
# one member that reaches into drivers/ (nes_host.h).
NES_WEB_HDRS := $(wildcard drivers/nofrendo/include/*.h) drivers/nes_host.h
NES_WEB_OBJ := $(addprefix build/nesweb/,$(notdir $(NES_WEB_SRC:.c=.o)))
# `drivers` is deliberately NOT on this vpath. drivers/nes.c and
# drivers/nofrendo/nes/nes.c share a basename, so a vpath that saw both would
# resolve nes.o to whichever came first -- and it picked the MicroPython
# module, which then failed on <py/obj.h> inside an emcc line that has no
# MicroPython include path. nes_host.c gets a rule of its own instead.
vpath %.c drivers/nofrendo drivers/nofrendo/cpu drivers/nofrendo/nes \
	drivers/nofrendo/mappers drivers/nofrendo/sndhrdw

build/nesweb/nes_host.o: drivers/nes_host.c $(NES_WEB_HDRS)
	@mkdir -p build/nesweb
	@echo "  EMCC nes_host.c"
	@emcc $(NES_WEB_CFLAGS) -c $< -o $@

build/nesweb/%.o: %.c $(NES_WEB_HDRS)
	@mkdir -p build/nesweb
	@echo "  EMCC $(<F)"
	@emcc $(NES_WEB_CFLAGS) -c $< -o $@

$(NES_WEB_LIB): $(NES_WEB_OBJ)
	emar rcs $@ $(NES_WEB_OBJ)

web: $(AMY_DRUMS_C) $(AMY_WEB_LIB) $(NES_WEB_LIB) $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) mpy-patches
	$(call drop_stale_qstrs,$(MPY)/ports/webassembly/build-web)
	$(MAKE) -C $(SURFER) build/libsurfer-web.a
	$(MAKE) -C $(MPY)/ports/webassembly \
		VARIANT_DIR=$(abspath bindings/tulip2/web) \
		USER_C_MODULES=$(abspath bindings) \
		SURFER_DIR=$(SURFER) \
		CFLAGS_EXTRA="$(WEB_CFLAGS_EXTRA)"
	@mkdir -p $(WEB_DIR)
	cp $(MPY)/ports/webassembly/build-web/micropython.mjs \
	   $(MPY)/ports/webassembly/build-web/micropython.wasm \
	   bindings/tulip2/web/index.html bindings/tulip2/web/faq.html \
	   bindings/tulip2/web/vercel.json docs/img/social_preview.png $(WEB_DIR)/
	python3 tools/web_faq.py $(WEB_DIR)/faq.html
	python3 tools/web_stamp.py $(WEB_DIR)
	@echo "→ $(WEB_DIR)/index.html  (make web-run)"

web-run: web
	@echo "→ http://localhost:8000/index.html"
	python3 -m http.server 8000 -d $(WEB_DIR)

# Put the web build on the internet. Vercel serves a directory of static
# files, which is exactly what build/web is — three files, no server, no
# build step there.
#
# NO COOP/COEP HEADERS, unlike tulipcc's page, and that is deliberate:
# this build renders AMY on the main thread precisely so it needs no
# SharedArrayBuffer (see drivers/amy_web.c), which is what those
# headers exist to unlock. The only header that matters is the wasm's
# content type, and the immutable cache on it — it is 8 MB and it only
# changes when this repo does.
#
# `vercel login` once first; this deploys with no project set up and
# takes whatever URL it is given.
# Ship it. `web` has already content-stamped the two big files (see
# tools/web_stamp.py), so what goes up is a self-describing build: the
# wasm's URL changes when the wasm does and never otherwise, and
# index.html is the only thing a browser has to fetch again.
web-deploy: web
	@ls $(WEB_DIR)/micropython-*.wasm >/dev/null || \
		{ echo "FAIL: nothing stamped — is tools/web_stamp.py wired in?"; exit 1; }
	cd $(WEB_DIR) && vercel deploy --prod --yes
.PHONY: web-deploy

# The web build's smoke test, in a REAL browser (headless Chrome, driven
# over the DevTools protocol by node -- no npm install, see the header of
# tools/test_web.mjs). Nothing else can test this target: the failures it
# has are a module missing from the manifest, a QSTR the build did not
# rebuild for, a C entry point amy's package getattrs -- all of which
# print a traceback to the console and let the page carry on looking
# perfectly fine. It boots, imports every app the launcher lists, and
# fails on the first traceback.
#
# Skips itself with a message where there is no Chrome, rather than
# failing a build machine that has no browser.
test-web: web
	node tools/test_web.mjs
.PHONY: test-web

# Does the web build's sound have holes in it? Records what reaches the
# speakers under gamma9001 and strings.tx, at full speed and with the page
# slowed 4x (a phone), side by side. A bench: it prints, it does not fail.
bench-web-audio:
	node tools/bench_web_audio.mjs & node tools/bench_web_audio.mjs --slow 4; wait
.PHONY: bench-web-audio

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

# tulip2 owns the device build: the TULIP_P4 board + drivers/ pull surfer
# (a pure lib) via micropython.cmake. surfer's gen builds its asset
# headers (build/gen) first — including the font registry, which is where
# the console face (bigblue12) and every UI face now come from.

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

esp32-p4: $(PANEL_H) $(USB_H) $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_KWMAP) mpy-patches
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make esp32-p4-flash PORT=...)"

esp32-p4-flash: $(PANEL_H) $(USB_H) $(BUILD_INFO) mpy-patches
	@touch $(SERIAL_PAUSE); sleep 1
	$(call device_build,PORT=$(PORT) deploy)
	@rm -f $(SERIAL_PAUSE)

# rev v3.1 silicon: same sources, different board def + IDF
esp32-p4x: BOARD := TULIP_P4X
esp32-p4x: IDF_EXPORT := $(IDF_V3X)
esp32-p4x: $(PANEL_H) $(USB_H) $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_KWMAP) mpy-patches
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make esp32-p4x-flash PORT=...)"

esp32-p4x-flash: BOARD := TULIP_P4X
esp32-p4x-flash: IDF_EXPORT := $(IDF_V3X)
esp32-p4x-flash: $(PANEL_H) $(USB_H) $(BUILD_INFO) mpy-patches
	@touch $(SERIAL_PAUSE); sleep 1
	$(call device_build,PORT=$(PORT) deploy)
	@rm -f $(SERIAL_PAUSE)

# ---- ELECROW_V1: Elecrow's first Tulip 2 board -----------------------
#
# The 9.0" CrowPanel Advanced with the AMYboard analog section (their
# schematic of 2026-10-13). P4X silicon, so the v5.5.3 toolchain; its
# pins are drivers/board.h, its radio's are boards/ELECROW_V1/
# sdkconfig.elecrow. PANEL is pinned to normal -- the board has the one
# 1024x600 panel, and port_p4.c refuses anything else.
#
#   make elecrow-v1                     build
#   make elecrow-v1-flash PORT=...      build + flash the app (no drums)
#   make elecrow-v1-image               ONE file for a factory: bootloader,
#                                       partitions, app AND drum banks,
#                                       merged, flashed at 0x0
ELECROW_IMAGE := build/tulip2-elecrow-v1.bin

elecrow-v1 elecrow-v1-flash elecrow-v1-image: BOARD := ELECROW_V1
elecrow-v1 elecrow-v1-flash elecrow-v1-image: IDF_EXPORT := $(IDF_V3X)
elecrow-v1 elecrow-v1-flash elecrow-v1-image: PANEL := normal

elecrow-v1: $(PANEL_H) $(USB_H) $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_KWMAP) mpy-patches
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make elecrow-v1-flash PORT=...)"

elecrow-v1-flash: $(PANEL_H) $(USB_H) $(BUILD_INFO) mpy-patches
	@touch $(SERIAL_PAUSE); sleep 1
	$(call device_build,PORT=$(PORT) deploy)
	@rm -f $(SERIAL_PAUSE)

# The same flash_args idf.py writes for its own flash, so the offsets
# can never disagree with the partition table, plus drums.bin at the
# drums partition's offset. Flash it with:
#   esptool.py --chip esp32p4 -p PORT -b 921600 write_flash 0x0 tulip2-elecrow-v1.bin
elecrow-v1-image: elecrow-v1 $(AMY)/build/drums.bin
	bash -c "source $(IDF_EXPORT) >/dev/null 2>&1 && \
		cd $(MPY)/ports/esp32/build-$(BOARD) && \
		esptool.py --chip esp32p4 merge_bin -o $(abspath $(ELECROW_IMAGE)) \
		@flash_args 0xC10000 $(abspath $(AMY_DRUMS))"
	@echo "→ $(ELECROW_IMAGE)  (esptool.py --chip esp32p4 write_flash 0x0 it)"

# ---- TAB5: M5Stack Tab5 ----------------------------------------------
#
# ESP32-P4 rev v1.x, so the v1.x toolchain (IDF_V1X) and TULIP_P4's
# config; its pins are drivers/board.h, its radio's are boards/TAB5/
# sdkconfig.tab5, its panel/touch/codec are port_p4.c and tab5.c. Two
# knobs are pinned rather than chosen: PANEL (the Tab5 brings its own
# 720x1280 panel, which port_p4.c selects on the board, not on PANEL) and
# USB -- the High-Speed controller is the USB-A HOST on this machine, so
# there is no gadget to build.
#
#   make tab5                     build
#   make tab5-flash PORT=...      build + flash the app (no drums)
#   make esp32-p4-drums PORT=...  the drum banks, once (same 0xC10000)
tab5 tab5-flash tab5-image: BOARD := TAB5
tab5 tab5-flash tab5-image: IDF_EXPORT := $(IDF_V1X)
tab5 tab5-flash tab5-image: PANEL := normal
tab5 tab5-flash tab5-image: USB := none

tab5: $(PANEL_H) $(USB_H) $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(EDITOR_ASSETS) $(AMY_KWMAP) mpy-patches
	$(call device_build,)
	@echo "→ $(MPY)/ports/esp32/build-$(BOARD)/  (make tab5-flash PORT=...)"

tab5-flash: $(PANEL_H) $(USB_H) $(BUILD_INFO) mpy-patches
	@touch $(SERIAL_PAUSE); sleep 1
	$(call device_build,PORT=$(PORT) deploy)
	@rm -f $(SERIAL_PAUSE)

# The release files (tools/tab5_release.sh publishes them). TWO, because
# merge_bin pads the gap between the app and the drum banks with 0xFF and
# that gap IS the user drawer (vfs, 0x710000): the merged image is for a
# fresh or wiped Tab5, the app alone (at 0x10000) updates one in place.
#   esptool.py --chip esp32p4 write_flash 0x0 tulip2-tab5.bin
#   esptool.py --chip esp32p4 write_flash 0x10000 tulip2-tab5-app.bin
TAB5_IMAGE := build/tulip2-tab5.bin
TAB5_APP := build/tulip2-tab5-app.bin
tab5-image: tab5 $(AMY)/build/drums.bin
	bash -c "source $(IDF_EXPORT) >/dev/null 2>&1 && \
		cd $(MPY)/ports/esp32/build-$(BOARD) && \
		esptool.py --chip esp32p4 merge_bin -o $(abspath $(TAB5_IMAGE)) \
		@flash_args 0xC10000 $(abspath $(AMY_DRUMS))"
	cp $(MPY)/ports/esp32/build-$(BOARD)/micropython.bin $(TAB5_APP)
	@echo "→ $(TAB5_IMAGE) (0x0, wipes the drawer)  $(TAB5_APP) (0x10000)"

# ---- the always-on serial log ---------------------------------------
#
# A panic prints its Guru Meditation and its backtrace to the console and
# then RESETS, which closes the CDC device — so the moment worth recording
# is exactly the moment an `idf.py monitor` dies, and unless somebody was
# watching that window the evidence is gone. There is no coredump
# partition to fall back on (16MiB is fully allocated; adding one would
# reformat the board), so the console IS the record and something has to
# be holding it at all times.
#
# tools/serial_log.py is that something, run by a LaunchAgent so it comes
# back at login and after a crash. It never writes to the port (on the
# device sys.stdin is the REPL's own console) and never touches DTR/RTS
# (those reset an ESP32 — asserting them is what made the first version
# reboot the board every time it attached).
SERIAL_PAUSE  := /tmp/tulip2-serial-log.pause
SERIAL_LOG    := $(HOME)/Library/Logs/tulip2/serial.log
SERIAL_PLIST  := $(HOME)/Library/LaunchAgents/com.tulip2.seriallog.plist

serial-log:
	@tail -f "$(SERIAL_LOG)"

# The plist is GENERATED rather than checked in, because it has to carry
# an absolute path to this checkout and to $HOME — a hand-written one in
# ~/Library/LaunchAgents drifts silently the day the tree moves, and what
# it drifts into is a logger that is not running.
serial-log-install:
	@mkdir -p "$(dir $(SERIAL_PLIST))" "$(dir $(SERIAL_LOG))"
	@printf '%s\n' \
	  '<?xml version="1.0" encoding="UTF-8"?>' \
	  '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">' \
	  '<plist version="1.0"><dict>' \
	  '  <key>Label</key><string>com.tulip2.seriallog</string>' \
	  '  <key>ProgramArguments</key><array>' \
	  '    <string>/usr/bin/python3</string>' \
	  '    <string>$(CURDIR)/tools/serial_log.py</string>' \
	  '    <string>--quiet</string>' \
	  $(if $(SERIAL),'    <string>--serial</string>' '    <string>$(SERIAL)</string>',) \
	  '  </array>' \
	  '  <key>RunAtLoad</key><true/>' \
	  '  <key>KeepAlive</key><true/>' \
	  '  <key>ThrottleInterval</key><integer>10</integer>' \
	  '  <key>StandardErrorPath</key><string>$(dir $(SERIAL_LOG))serial_log.err</string>' \
	  '</dict></plist>' > "$(SERIAL_PLIST)"
	@launchctl bootout gui/$$(id -u)/com.tulip2.seriallog 2>/dev/null || true
	@launchctl bootstrap gui/$$(id -u) "$(SERIAL_PLIST)"
	@echo "→ logging to $(SERIAL_LOG)  (make serial-log to follow)"

serial-log-uninstall:
	@launchctl bootout gui/$$(id -u)/com.tulip2.seriallog 2>/dev/null || true
	@echo "→ stopped. The log is kept: $(SERIAL_LOG)"

# esptool cannot open a port somebody else is holding. The pause EXPIRES
# on the logger's side, so a flash that fails partway — which stops make
# where it stands and never reaches serial-log-resume — costs ten minutes
# of console rather than turning the log off until somebody notices.
serial-log-pause:
	@touch $(SERIAL_PAUSE); sleep 1

serial-log-resume:
	@rm -f $(SERIAL_PAUSE)

# Gamma9001 drum banks on the device: flash drums.bin into the `drums`
# partition (see partitions-surfer-16MiB.csv). Only needed once per board
# (or when amy's sample set changes). Same generator as $(AMY_DRUMS_C)
# above — one run writes both the binary and the C array.
AMY_DRUMS := $(AMY)/build/drums.bin
$(AMY_DRUMS): $(AMY_DRUMS_C)

# These take the port too, so they pause the serial log the same way the
# flash targets do — esptool cannot open a port the logger is holding,
# and the failure it gives says nothing about why.
esp32-p4-drums: $(AMY_DRUMS)
	@touch $(SERIAL_PAUSE); sleep 1
	bash -c "source $(IDF_V1X) >/dev/null 2>&1 && \
		esptool.py -p $(PORT) write_flash 0xC10000 $(AMY_DRUMS)"
	@rm -f $(SERIAL_PAUSE)

esp32-p4x-drums: $(AMY_DRUMS)
	@touch $(SERIAL_PAUSE); sleep 1
	bash -c "source $(IDF_V3X) >/dev/null 2>&1 && \
		esptool.py -p $(PORT) write_flash 0xC10000 $(AMY_DRUMS)"
	@rm -f $(SERIAL_PAUSE)

# one-time: the v3.x toolchain (v5.5.3 alongside the existing v5.5.1)
esp32-p4-idf:
	@test -d $(dir $(IDF_V3X)) || { \
		echo "clone esp-idf v5.5.3 to $(dir $(IDF_V3X)) first"; exit 1; }
	cd $(dir $(IDF_V3X)) && ./install.sh esp32p4

# ---- worldapps/: the shorepine account's apps on TULIP WORLD ----
#
# The apps that used to ship in the launcher and now live on the board.
# tools/world_publish.py builds each one's folder (main.py, icon.png,
# any generated table it imports), runs them all on one booted Tulip for
# a screenshot, and -- with ARGS=--apply -- uploads them as shorepine.
# The repo is the source of truth; re-running replaces what is up there.
world-publish: mac $(PIPES_ASSETS) $(TRACK_MODELS) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS)
	python3 tools/world_publish.py $(ARGS)
.PHONY: world-publish

# ---- Tulip Friend: the app-writing API (server/, its own Railway app) --
#
# It lives in THIS repo because the corpus is this repo — the generator
# reads apps/, docs/ and python/ with tools rather than being told about
# them, so what it knows and what the machine does are one commit. See
# server/README.md.
FRIEND_VENV ?= .venv-friend
FRIEND_URL ?= https://tulip-friend-production.up.railway.app
ASK ?= a ball that bounces off the walls
APP ?= ball
FRIEND_PY := $(FRIEND_VENV)/bin/python

$(FRIEND_VENV)/bin/uvicorn: server/requirements.txt
	python3 -m venv $(FRIEND_VENV)
	$(FRIEND_VENV)/bin/pip install -q -r server/requirements.txt

# The things that come from elsewhere. Railway clones without
# submodules, so they are vendored rather than read from surfer/ and
# amy/ — re-run this when either moves.
#
# The index is GENERATED, not cut: gen_kenney_index.py reads surfer's
# index.tsv and writes server/kenney_index.tsv (path, size, dominant
# colour, anim) AND server/kenney_anim.tsv (the frame list per
# animation). Colours already in the old index are reused, so a re-run
# after new art costs only the new art. A plain `cut` of surfer's index
# used to live here — it would clobber the colour and anim columns and
# silently break atlas's colour search and the animation dedup.
friend-refresh:
	@mkdir -p server/refdocs/amy
	python3 tools/gen_kenney_index.py build/kenney-repo
	cp amy/docs/*.md server/refdocs/amy/
	python3 tools/fetch_amyboard_sketches.py

# `.env` is sourced if it is there, which is how the key reaches a local
# run without being on anybody's command line (or in their shell
# history). It is gitignored; see server/README.md.
# The asset service. Same venv and same repo as friend -- they share
# server/assets.py, which is the index, the matcher and the downscaler --
# but its OWN process, because the two cost wildly different things: this
# one needs no API key, answers in milliseconds and is safe to hammer.
# On Railway it is a second service pointing at railway-assets.json.
asset-server: $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_VENV)/bin/uvicorn asset_api:app --host 127.0.0.1 --port 8078 \
		--app-dir server --reload

test-asset-api: $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_VENV)/bin/python tools/test_asset_api.py

# TULIP WORLD: the BBS and file board. The THIRD service in this repo,
# and the only one that holds state somebody would miss -- so on Railway
# it wants a VOLUME, with WORLD_DIR pointing into it. Locally it defaults
# to /tmp and says so on /health.
world-server: $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_VENV)/bin/uvicorn world_api:app --host 127.0.0.1 --port 8079 \
		--app-dir server --reload

# Runs against a temporary store, so it never touches a real one.
test-world-api: $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_VENV)/bin/python tools/test_world_api.py

# ...and the pair, end to end: the service on a port and python/worldnet.py
# driven against it from REAL MicroPython, because net.py is non-blocking
# and only a real poll loop exercises it.
test-world: mac $(FRIEND_VENV)/bin/uvicorn
	WORLD_TEST_PY=$(abspath $(FRIEND_VENV))/bin/python \
		$(FRIEND_VENV)/bin/python tools/test_world.py

# atlas end to end: the service on a port, the app driven against it, and
# a real sprite saved into a real folder. Needs the network -- the art is
# in surfer's repo -- and skips itself where fastapi is not installed.
test-atlas: mac $(TASKBAR_ASSETS) $(APP_ICONS) $(PIXIE_ICONS) $(FRIEND_VENV)/bin/uvicorn
	ATLAS_TEST_PY=$(abspath $(FRIEND_VENV))/bin/python \
		$(FRIEND_VENV)/bin/python tools/test_atlas.py

friend-server: $(FRIEND_VENV)/bin/uvicorn
	@set -a; [ -f .env ] && . ./.env; set +a; \
	$(FRIEND_VENV)/bin/uvicorn friend_api:app --host 127.0.0.1 --port 8077 \
		--app-dir server --reload

# Everything in the server that does not need the model: what counts as
# a valid app, what an answer is parsed out of, and the promise that art
# has to already exist. It also asserts every SHIPPED app would pass the
# validator, which is what caught the first version flagging all 21.
test-friend-api: $(FRIEND_VENV)/bin/uvicorn
	$(FRIEND_PY) tools/test_friend_api.py

# ...and the half that does: one real generation against a running
# server. Needs FRIEND_API_KEY set where the server runs.
# Ask for a batch of apps and RUN each one. Not a test — it costs real
# API calls and the model is not deterministic, so the number is a
# temperature reading. It is how every runtime failure so far was found:
# generating is not the hard part, running is.
# What real machines have reported breaking. Read it, decide which are
# worth a rule, and write that rule into server/pitfalls.md — which is
# appended to the prompt, so a push is the whole publish step.
friend-lessons:
	@curl -s $(FRIEND_URL)/api/friend/lessons | python3 -c "import json,sys; \
	  d=json.load(sys.stdin); \
	  print('%d curated rules in pitfalls.md' % d['curated']); \
	  [print('  %-10s %s' % (l['app'], l['error'][:90])) for l in d['lessons']] \
	  or print('  (nothing reported yet)')"

friend-eval:
	python3 tools/friend_eval.py

friend-try:
	curl -s localhost:8077/api/friend/generate 		-H 'content-type: application/json' 		-d '{"request":"$(ASK)","app":"$(APP)"}' | python3 -m json.tool
.PHONY: friend-refresh friend-server test-friend-api test-asset-api world-server test-world-api test-world test-atlas asset-server friend-try friend-eval friend-lessons

clean:
	rm -rf build
