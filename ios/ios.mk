# The iOS targets, parked. EXPERIMENTAL AND NOT KEPT UP TO DATE -- see
# ios/README.md. Nothing includes this file; to try the build again, add
#
#     include ios/ios.mk
#
# to the bottom of the top-level Makefile and expect to fix things.

ios ios-sim ios-install ios-testflight: BUILD_LABEL := ios
.PHONY: ios ios-sim ios-install ios-testflight

# ---- ios: the same machine as a real iPhone/iPad app ----
#
# ios/build.sh does the work (SDL2 from source, surfer compiled per
# flavor, the two Objective-C prebuilds, the port, the bundle); these
# targets supply the same generated assets `run` needs, because the
# bundle carries the whole Python tree. Needs full Xcode (and
# `xcode-select -s` pointing AT it, not at the Command Line Tools),
# plus cmake and ninja — SDL2 is built from source per flavor and its
# cmake generator is Ninja. A failed configure leaves a CMakeCache.txt
# behind with CMAKE_MAKE_PROGRAM-NOTFOUND in it, and build.sh skips
# configuring when that file exists: the next run then fails as
# `permission denied` from cmake trying to exec the empty program name.
# rm -rf build/ios/sdl2/build-{sim,dev} is the fix. See
# CLAUDE.md's iOS section for the design and the two bugs the port
# found (touches() mapping, MicroPython's libc-shadowing printf).
IOS_ASSETS := $(GAMMA_SOUNDS) $(VOICES_PATCHES) $(CARD_ASSETS) $(PIPES_ASSETS) $(TWEENS_ASSETS) $(LOWPOLY_MODELS) $(ISOSTAGE_MODELS) $(TRACK_MODELS) \
	$(NES_FALLBACK) $(BUILD_INFO) $(TASKBAR_ASSETS) $(APP_ICONS) \
	$(PIXIE_ICONS) $(EDITOR_ASSETS)

# The same stale-QSTR guard mac and web carry: the iOS build dirs live
# on a self-hosted runner and are REUSED between runs, so a QSTR added
# in a driver header's table (audio_tap.h's `overloads`, 2026-09-16)
# never reached the link there -- the scan re-preprocesses only sources
# it thinks changed, and a header is not one.
ios-sim: $(AMY_DRUMS_C) $(IOS_ASSETS) mpy-patches
	$(call drop_stale_qstrs,$(MPY)/ports/unix/build-tulip-ios-sim)
	$(MAKE) -C $(MPY)/mpy-cross
	$(MAKE) -C $(SURFER) gen
	sh ios/build.sh sim
	@echo "→ build/ios/app-sim/Tulip 2.app  (xcrun simctl install <sim> ...)"

ios: $(AMY_DRUMS_C) $(IOS_ASSETS) mpy-patches
	$(call drop_stale_qstrs,$(MPY)/ports/unix/build-tulip-ios-dev)
	$(MAKE) -C $(MPY)/mpy-cross
	$(MAKE) -C $(SURFER) gen
	sh ios/build.sh dev
	@echo "→ build/ios/app-dev/Tulip 2.app  (make ios-install puts it on a device)"

# First "available" device devicectl can see; override with
# IOS_DEVICE=<identifier>. The State column is compared EXACTLY —
# "unavailable" contains "available", and a substring match here once
# picked an unplugged phone over the connected iPad. Signing needs an
# Apple ID in Xcode once — ios/sign.sh explains itself when missing.
IOS_DEVICE ?= $(shell xcrun devicectl list devices 2>/dev/null \
	| awk '$$4 == "available" || $$4 == "connected" {print $$3; exit}')

ios-install: ios
	sh ios/sign.sh
	@test -n "$(IOS_DEVICE)" || { echo "no device — plug one in, or IOS_DEVICE=<id>"; exit 1; }
	xcrun devicectl device install app --device $(IOS_DEVICE) "build/ios/app-dev/Tulip 2.app"
	xcrun devicectl device process launch --device $(IOS_DEVICE) computer.tulip.tulip2

# Upload the device build to TestFlight. Needs the App Store Connect
# app record to exist and an Apple ID in Xcode; ios/testflight.sh has
# the whole story (icon, version stamp, archive, distribution signing,
# upload).
ios-testflight: ios
	sh ios/testflight.sh
