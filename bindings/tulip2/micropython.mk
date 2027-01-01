# tulip2's desktop user C module: surfer's binding + AMY + tulip2's own
# c_amy. This is the make-side twin of micropython.cmake — same idea, same
# ownership rule: tulip2 drives its builds and pulls surfer in as a pure
# library, rather than letting surfer's `mpy` target drive ours (it knows
# nothing about AMY, and shouldn't).
#
# Used by `make mac`:  ports/unix USER_C_MODULES=<tulip2>/bindings
# py.mk globs $(USER_C_MODULES)/*/micropython.mk — one directory, one
# level deep, which is why this lives in bindings/tulip2/ rather than at
# the repo root.

TULIP2_DIR := $(abspath $(USERMOD_DIR)/../..)

SURFER_DIR ?= $(TULIP2_DIR)/surfer
AMY_DIR    := $(TULIP2_DIR)/amy

# ---- surfer: its own fragment, included rather than copied ----
# It reads USERMOD_DIR to find modsurfer.c / port_sdl.c, so pin that to
# surfer's binding dir across the include and put ours back after. Doing
# it this way means a source added on surfer's side arrives here for
# free — a copied file list would silently rot.
TULIP2_USERMOD_DIR := $(USERMOD_DIR)
USERMOD_DIR := $(SURFER_DIR)/bindings/surfer
include $(SURFER_DIR)/bindings/surfer/micropython.mk
USERMOD_DIR := $(TULIP2_USERMOD_DIR)

# The SDL window's title, which under emscripten is also the page's --
# SDL writes document.title from it, so leaving surfer's default here
# retitled the web build "surfer" the moment it booted.
CFLAGS_USERMOD += -DSURFER_WINDOW_TITLE='"Tulip 2"'

# ---- the NES: nofrendo, vendored, plus tulip2's own host layer ----
#
# Built for EVERY target, web included -- it is plain C with no platform in it
# once drivers/nes_host.c has answered nofrendo's "osd" hooks. Five files of
# the vendored tree are deliberately not here (nofrendo.c, gui.c, event.c,
# nesstate.c, libsnss.c); the head of nes_host.c says which and why, and the
# symbols they used to supply are defined there.
#
# The mappers and the sound hardware are wildcards on purpose: there are 47 of
# the former, and a hand-kept list is a list that rots the first time somebody
# adds one -- the same reasoning that put every build's frozen modules in one
# manifest (CLAUDE.md, "One manifest, and a lint that checks it").
NOFRENDO_DIR := $(TULIP2_DIR)/drivers/nofrendo

# drivers/nes.c is a usermod source on EVERY target and has to be: it carries
# MP_REGISTER_MODULE and the c_nes QSTRs, and the QSTR scan only walks usermod
# sources. It is modern C and compiles clean under each port's own flags.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/nes.c
# c_fire is a plain usermod source everywhere: one file, no vendored
# library behind it, and it carries its own MP_REGISTER_MODULE/QSTRs.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/fire.c
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/shade.c
# c_cc: the on-machine C compiler. One source -- it #includes the vendored
# rcc700t.c -- and it carries its own MP_REGISTER_MODULE/QSTRs.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/cc.c
# c_media: MP3, WAV and AIFF files into AMY's external input
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/media.c
# c_bus: one app's sound as another app's input
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/bus_tap.c
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/bus_seq.c

# exclusive apps (docs/exec_design.md): c_exec, and the program compiled in
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/exec.c
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/exec_demo.c
CFLAGS_USERMOD += -I$(NOFRENDO_DIR)/include -I$(TULIP2_DIR)/drivers

ifneq ($(SURFER_WEB),1)
# Desktop: the vendored core rides along as usermod sources. The unix port
# DOES honour CFLAGS_EXTRA (appended last), so the handful of relaxations
# nofrendo still needs live in tulip2's Makefile with amy's.
SRC_USERMOD_C += \
	$(NOFRENDO_DIR)/bitmap.c \
	$(NOFRENDO_DIR)/log.c \
	$(NOFRENDO_DIR)/memguard.c \
	$(NOFRENDO_DIR)/vid_drv.c \
	$(NOFRENDO_DIR)/cpu/nes6502.c \
	$(NOFRENDO_DIR)/nes/nes.c \
	$(NOFRENDO_DIR)/nes/nes_mmc.c \
	$(NOFRENDO_DIR)/nes/nes_pal.c \
	$(NOFRENDO_DIR)/nes/nes_ppu.c \
	$(NOFRENDO_DIR)/nes/nes_rom.c \
	$(NOFRENDO_DIR)/nes/nesinput.c \
	$(NOFRENDO_DIR)/nes/mmclist.c \
	$(wildcard $(NOFRENDO_DIR)/mappers/*.c) \
	$(wildcard $(NOFRENDO_DIR)/sndhrdw/*.c) \
	$(TULIP2_DIR)/drivers/nes_host.c
else
# Web: the core is a PRE-BUILT ARCHIVE, for the same reason amy is one — the
# webassembly port honours no late CFLAGS hook, so a -Wno- put anywhere here
# never reaches the compiler and this build runs -Werror over code from 2000.
# tulip2's Makefile compiles it with emcc on our terms; see libnes_web.a there.
LDFLAGS_USERMOD += $(TULIP2_DIR)/build/libnes_web.a
endif

# ---- AMY: the pinned submodule, compiled as-is ----
# Same source list the device build uses (micropython.cmake), plus
# libminiaudio-audio.c — amy's desktop backend, which owns the output
# device and the render thread. The device's I2S driver is its opposite
# number; nothing else differs.
AMY_SRC := \
	amy.c \
	api.c \
	algorithms.c \
	custom.c \
	patches.c \
	instrument.c \
	amy_midi.c \
	parse.c \
	delay.c \
	envelope.c \
	filters.c \
	oscillators.c \
	transfer.c \
	sequencer.c \
	pcm.c \
	log2_exp2.c \
	interp_partials.c \
	midi_mappings.c \
	cv_trigger.c \
	note_output.c \
	libminiaudio-audio.c

# MIDI's HOST layer is per-platform and is not in that list: macOS is
# amy/src/macos_midi.m, pre-built into an archive below because MP's
# rules compile .c only, and linux is ALSA raw MIDI in a plain .c. amy's
# own amy_midi.c stubs neither any more -- it declares them extern -- so
# leaving this out is an undefined run_midi at link rather than a build
# with no MIDI in it. libasound is the one dependency it adds:
#   apt install libasound2-dev
# ...and it is DETECTED, not assumed, exactly as amy's own Makefile does
# it: a Linux box with no libasound2-dev built this before and must go on
# building it. Without the header, AMY_ALSA is unset, linux_midi.c is an
# empty translation unit and amy_midi.c keeps its own no-op run_midi.
ifeq ($(shell uname -s),Linux)
# glibc's printf family, not MicroPython's. With the internal one on, the
# executable EXPORTS printf/snprintf/vsnprintf/puts/putchar, and an ELF
# executable's symbols win over glibc's for EVERY library in the process:
# SDL, Pulse, the GPU driver. MicroPython's has no %zu, %llx, %hhu or %jd
# ("%zu" comes out as "zu"): the suspect in a segfault inside NVIDIA's GL
# on the first draw (2026-12-17, not reproduced here).
# linux/make_appimage.sh refuses a binary that exports them.
CFLAGS_USERMOD += -DMICROPY_USE_INTERNAL_PRINTF=0
TULIP2_HAVE_ALSA := $(shell echo 'int main(){return 0;}' | $(CC) -x c - -include alsa/asoundlib.h -lasound -o /dev/null >/dev/null 2>&1 && echo 1)
ifeq ($(TULIP2_HAVE_ALSA),1)
AMY_SRC += linux_midi.c
CFLAGS_USERMOD += -DAMY_ALSA
TULIP2_ALSA_LIB := -lasound
endif
endif

ifneq ($(SURFER_WEB),1)
SRC_USERMOD_C += $(addprefix $(AMY_DIR)/src/, $(AMY_SRC))

# tulip2's c_amy for this target (drivers/amy_p4.c is the device one)
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/amy_desktop.c

# c_macmenu — the Devices menu's MicroPython module. A SOURCE, not part
# of the archive its Objective-C half is in: the QSTR scan only walks
# sources, and a MP_REGISTER_MODULE inside the archive would link and
# then leave `import c_macmenu` failing with nothing to say why. The
# file is entirely inside `#if defined(MACOS)`, so it is an empty
# translation unit on linux rather than a target branch here.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/mac_menu.c

# The Gamma 9001 drum banks. Presets 256+ resolve out of a raw int16 blob
# the platform hands amy at boot; the device mmaps it from a flash
# partition, web and desktop link it in as C data (3.7 MB). Without it
# gamma9001's UI still runs and its baked TR-808 kit still sounds, but
# every gamma-bank pad is silent. Generated by tulip2's Makefile.
SRC_USERMOD_C += $(AMY_DIR)/build/drums_bin.c

# AMY_WAVETABLE matches the device build (micropython.cmake) so a patch
# sounds the same on both.
#
# The warning relaxations amy needs are NOT here: py.mk appends
# CFLAGS_USERMOD to CFLAGS *before* ports/unix appends its own -Wall
# -Werror -Wextra, and the last flag on the command line wins — a
# -Wno- put here is simply switched back on. They ride CFLAGS_EXTRA
# from tulip2's Makefile instead, which the port appends last.
#
# -DMACOS is load-bearing beyond the name: amy_midi.h turns it into
# AMY_HOST_MIDI, which switches amy's own device MIDI layer off in favour
# of the host's. That host layer is amy/src/macos_midi.m (CoreMIDI), and
# without the define the link fails on run_midi/stop_midi — amy_midi.c
# has branches for esp32/pico/teensy/linux and none for a mac.
#
# BLOCK_SIZE_BITS=6 is a 64-SAMPLE BLOCK (amy #1152: the block is chosen
# in bits, since amy's per-block ramps are shifts and not divides). It is
# one of the three numbers -- with the osc/voice pools and the sequencer
# ceiling -- that every target has to agree on, and for the same reason:
# a block is a latency and a scheduling granularity an app can hear.
# The device (micropython.cmake) and the web archive (tulip2's Makefile)
# say 7 too; drivers/audio_tap.h and drivers/nes_audio.h are sized in
# SAMPLES rather than blocks so that they do not halve with it.
CFLAGS_USERMOD += -I$(AMY_DIR)/src -DAMY_WAVETABLE=1 -DGAMMA9001=1 \
	-DBLOCK_SIZE_BITS=6 \
	-DAMY_MAX_CV_IN=3 -DAMY_MAX_CV_OUT=10
ifeq ($(shell uname -s),Darwin)
CFLAGS_USERMOD += -DMACOS
endif
endif        # ---- end of the desktop-only AMY block ----

# ---- web: no audio driver, but a real filesystem ----
# IDBFS (IndexedDB) under the user directory, so a file written at the
# prompt survives a reload. -lidbfs.js rides the variant's JSFLAGS.
ifeq ($(SURFER_WEB),1)
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/fs_web.c
# ...and the one thing about the SCREEN only the page can answer: how
# big the canvas it made is. ui.py asks before surfer.init.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/web_ui.c
# Web MIDI, behind the same surface c_amy offers elsewhere, so midi.py
# needs no branch above it. Independent of AMY on purpose: a browser can
# have a controller plugged in with no audio engine built.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/midi_web.c

# ---- AMY in the browser ------------------------------------------
#
# The same sources the desktop compiles, with drivers/amy_web.c in
# miniaudio's place. Three things had to be true for this to fit tulip2's
# web variant, and all three were checked rather than hoped:
#
#  * AMY RENDERS ON THE MAIN THREAD and an AudioWorklet plays what it is
#    posted. amy's own web build renders inside the worklet, with
#    -sAUDIO_WORKLET=1 -sWASM_WORKERS=1, and WASM_WORKERS means
#    SharedArrayBuffer, which means the page must be served with COOP and
#    COEP headers. Posting finished samples needs none of that.
#  * NO ASYNCIFY. amy's Makefile passes it, but nothing in amy/src calls
#    emscripten_sleep — it is miniaudio's device init that wants it, and
#    that is not used here. tulip2's variant has ASYNCIFY off
#    deliberately (a suspend inside the VM wedges it), so this had to be
#    true and it is.
#  * NO second main loop. amy_live_start_web() installs
#    emscripten_set_main_loop(main_loop__em), which would fight tulip's
#    rAF-driven tulip.frame(). main_loop__em is a three-line pump, so
#    drivers/amy_web.c opens the output itself and does that work
#    from tulip's own tick.
# amy itself is the PRE-BUILT ARCHIVE (tulip2's Makefile builds it with
# emcc's own flags -- see the long note there for why it cannot be a
# usermod source). Only our c_amy compiles here, and it is written to
# stay inside what the port allows: EM_JS rather than EM_ASM.
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/amy_web.c
# GAMMA9001 in step with the archive's own flags (tulip2's Makefile) and
# with the desktop above: it picks WHICH ROM bank amy bakes, and a build
# where half the flags say TR-808 and half say amy's tiny set is a build
# whose drum kit depends on which file a symbol came from. And
# BLOCK_SIZE_BITS for a worse version of the same split: amy_web.c and
# audio_tap.h size their buffers off AMY_BLOCK_SIZE, and a c_amy built
# for a different block than the archive it links against reads amy's
# out block short or long with no error anywhere.
CFLAGS_USERMOD += -I$(AMY_DIR)/src -DAMY_WAVETABLE=1 -DGAMMA9001=1 \
	-DBLOCK_SIZE_BITS=6 \
	-DAMY_MAX_CV_IN=3 -DAMY_MAX_CV_OUT=10
LDFLAGS_USERMOD += $(TULIP2_DIR)/build/libamy_web.a
endif

# miniaudio's macOS backend is CoreAudio; on Linux it dlopen()s ALSA and
# friends at runtime, so there is nothing to link there beyond libdl.
# The MIDI backend is Objective-C and MP's build only ever compiles .c,
# so tulip2's Makefile pre-compiles it to a one-object archive and we
# hand that to the linker (Foundation/CoreGraphics come with it).
# On Linux amy_midi.c's own __linux__ branch stubs run_midi, so there is
# nothing to link and nothing to build.
# WINDOWS (bindings/tulip2/windows, cross-built with MinGW): networking is
# WinHTTP rather than sockets -- the windows port has no socket module --
# and the system libraries are named in that variant's mpconfigvariant.mk.
ifeq ($(TULIP2_WIN),1)
SRC_USERMOD_C += $(TULIP2_DIR)/drivers/winhttp.c
endif

ifeq ($(SURFER_WEB),1)
# nothing: emscripten has no CoreAudio, and no amy to drive it
else ifeq ($(TULIP2_WIN),1)
# nothing here: mpconfigvariant.mk names the Windows system libraries
else ifeq ($(shell uname -s),Darwin)
# libmac_menu.a is the Devices menu (drivers/mac_menu.m) — an archive for
# libamy_macos_midi.a's reason, MP's rules compiling .c only. AppKit is
# what an NSMenu needs, and it is the only thing in this build that does.
LDFLAGS_USERMOD += $(TULIP2_DIR)/build/libamy_macos_midi.a \
	$(TULIP2_DIR)/build/libmac_menu.a \
	-framework AudioUnit -framework AudioToolbox -framework CoreAudio \
	-framework CoreMIDI -framework CoreFoundation -framework CoreGraphics \
	-framework Foundation -framework AppKit
else
LDFLAGS_USERMOD += -ldl $(TULIP2_ALSA_LIB)
endif
