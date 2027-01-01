# tulip2's usermod fragment for iOS — the make-side sibling of
# bindings/tulip2/micropython.mk, with three differences: SDL2 is the
# static library ios/build.sh compiles from source (homebrew's dylib is
# a mac binary), surfer is the per-flavor libsurfer archive from the
# same script, and the link pulls the iOS frameworks SDL and miniaudio
# want. IOS_FLAVOR (sim | dev) rides in from ios/build.sh's make
# invocation and picks the artifact set; the source lists are the
# desktop fragment's, and a file added there has to be added here —
# the price CLAUDE.md's "one manifest" section already names for lists
# that cannot include each other.

TULIP2   := $(abspath $(USERMOD_DIR)/../..)
SURFER   := $(TULIP2)/surfer
AMY      := $(TULIP2)/amy
IOSB     := $(TULIP2)/build/ios
IOS_FLAVOR ?= sim
SDL2B    := $(IOSB)/sdl2/build-$(IOS_FLAVOR)

# ---- surfer's MicroPython binding, against the iOS SDL2 headers ----
SRC_USERMOD_C += $(SURFER)/bindings/surfer/modsurfer.c
SRC_USERMOD_C += $(SURFER)/bindings/surfer/port_sdl.c
CFLAGS_USERMOD += -I$(SURFER)/include -I$(SURFER)/src/hal/sdl \
                  -I$(SURFER)/build/gen \
                  -I$(SDL2B)/include-config-release/SDL2 \
                  -I$(SDL2B)/include-config-release \
                  -I$(IOSB)/sdl2/include

# ---- the host's own key bar (ios_bar.m) ----
# The C half carries the module and its QSTRs and rides the usermod
# path; the UIKit half is prebuilt by ios/build.sh, the macos_midi.m
# treatment, because MP's build compiles .c only.
SRC_USERMOD_C += $(TULIP2)/drivers/ios_ui.c

# ---- the NES, same list as the desktop ----
NOFRENDO := $(TULIP2)/drivers/nofrendo
SRC_USERMOD_C += $(TULIP2)/drivers/nes.c
SRC_USERMOD_C += $(TULIP2)/drivers/fire.c
SRC_USERMOD_C += $(TULIP2)/drivers/shade.c
CFLAGS_USERMOD += -I$(NOFRENDO)/include -I$(TULIP2)/drivers
SRC_USERMOD_C += \
	$(NOFRENDO)/bitmap.c \
	$(NOFRENDO)/log.c \
	$(NOFRENDO)/memguard.c \
	$(NOFRENDO)/vid_drv.c \
	$(NOFRENDO)/cpu/nes6502.c \
	$(NOFRENDO)/nes/nes.c \
	$(NOFRENDO)/nes/nes_mmc.c \
	$(NOFRENDO)/nes/nes_pal.c \
	$(NOFRENDO)/nes/nes_ppu.c \
	$(NOFRENDO)/nes/nes_rom.c \
	$(NOFRENDO)/nes/nesinput.c \
	$(NOFRENDO)/nes/mmclist.c \
	$(wildcard $(NOFRENDO)/mappers/*.c) \
	$(wildcard $(NOFRENDO)/sndhrdw/*.c) \
	$(TULIP2)/drivers/nes_host.c

# ---- AMY, same list as the desktop, minus miniaudio (below) ----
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
	note_output.c

# libminiaudio-audio.c is NOT in the list: on iOS miniaudio pulls
# Foundation/AVFoundation headers and must be compiled as Objective-C,
# which MP's build never does — ios/build.sh prebuilds it, the
# macos_midi.m treatment. No QSTRs in either, so both are safe outside
# the QSTR scan.
SRC_USERMOD_C += $(addprefix $(AMY)/src/, $(AMY_SRC))
SRC_USERMOD_C += $(TULIP2)/drivers/amy_desktop.c
SRC_USERMOD_C += $(TULIP2)/drivers/bus_seq.c
SRC_USERMOD_C += $(AMY)/build/drums_bin.c

# -DMACOS is amy_midi.h's switch to the HOST MIDI layer (macos_midi.m,
# CoreMIDI) — the same framework on iOS. SDL_MAIN_HANDLED keeps
# SDL_main.h from redefining `main`: CFLAGS_EXTRA already renames main
# to mp_ios_main, and the two macros colliding is a -Werror.
# main_ios.c runs SDL_UIKitRunApp itself.
CFLAGS_USERMOD += -I$(AMY)/src -DAMY_WAVETABLE=1 -DGAMMA9001=1 -DMACOS \
	-DAMY_MAX_CV_IN=3 -DAMY_MAX_CV_OUT=10 -DSDL_MAIN_HANDLED

# ---- the link ----
# main-$(IOS_FLAVOR).o carries the real main() -> SDL_UIKitRunApp ->
# tulip_main, and mp_ios_system.
LDFLAGS_USERMOD += $(IOSB)/main-$(IOS_FLAVOR).o \
	$(IOSB)/iosbar-$(IOS_FLAVOR).o \
	$(IOSB)/miniaudio-$(IOS_FLAVOR).o \
	$(IOSB)/libsurfer-$(IOS_FLAVOR).a \
	$(SDL2B)/libSDL2.a \
	$(IOSB)/libamymidi-$(IOS_FLAVOR).a \
	-framework UIKit -framework Foundation -framework CoreGraphics \
	-framework QuartzCore -framework Metal -framework OpenGLES \
	-framework AVFoundation -framework GameController -framework CoreMotion \
	-framework CoreHaptics -framework AudioToolbox -framework CoreAudio \
	-framework CoreMIDI -framework CoreBluetooth
