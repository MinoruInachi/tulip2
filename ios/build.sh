#!/bin/sh
# Build Tulip 5 for iOS: SDL2, surfer, the two Objective-C prebuilds,
# the wrapper, the MicroPython port, and the .app bundle.
#
#   ios/build.sh sim    -> build/ios/app-sim/"Tulip 5.app"   (simulator)
#   ios/build.sh dev    -> build/ios/app-dev/"Tulip 5.app"   (device)
#
# Driven by `make ios-sim` / `make ios`, which supply the generated
# assets first. Needs full Xcode (xcode-select at Xcode.app, not the
# CommandLineTools). The device app leaves here AD-HOC signed —
# `make ios-install` re-signs it with the real certificate, because
# signing needs the shell project's profile and that is its own step.
set -e

FLAVOR=${1:-sim}
TULIP5=$(cd "$(dirname "$0")/.." && pwd)
IOSB=$TULIP5/build/ios
SDL=$IOSB/sdl2
SDL2_TAG=release-2.32.8
IOS_MIN=17.0

case "$FLAVOR" in
sim) SDK=iphonesimulator; TARGET="arm64-apple-ios$IOS_MIN-simulator" ;;
dev) SDK=iphoneos;        TARGET="arm64-apple-ios$IOS_MIN" ;;
*) echo "usage: ios/build.sh sim|dev" >&2; exit 2 ;;
esac
CC_BASE="xcrun --sdk $SDK clang"
SDLB=$SDL/build-$FLAVOR
mkdir -p "$IOSB"

# ---- 1. SDL2: shallow clone once, patch once, cmake per flavor ------
# The patch (ios/sdl2-tulip.patch) exports the keyboard height SDL
# already tracks; grep-guarded so a rebuild never double-applies it.
if [ ! -d "$SDL" ]; then
    git clone --depth 1 --branch $SDL2_TAG https://github.com/libsdl-org/SDL.git "$SDL"
fi
if ! grep -q SDL_tulip_kb_height_pt "$SDL/src/video/uikit/SDL_uikitviewcontroller.m"; then
    git -C "$SDL" apply "$TULIP5/ios/sdl2-tulip.patch"
fi
if [ ! -f "$SDLB/CMakeCache.txt" ]; then
    cmake -S "$SDL" -B "$SDLB" -G Ninja \
        -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT=$SDK \
        -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=$IOS_MIN \
        -DSDL_STATIC=ON -DSDL_SHARED=OFF -DSDL_TEST=OFF \
        -DCMAKE_BUILD_TYPE=Release > /dev/null
fi
cmake --build "$SDLB" -j > /dev/null

# ---- 2. surfer: the library, compiled per flavor -------------------
# surfer's own Makefile builds host tools with the same CC, so the
# cross build compiles the LIB_SRCS list by hand instead. build/gen
# must exist already (make -C surfer gen — the Makefile target does it).
SOBJ=$IOSB/surfer-obj-$FLAVOR
SDLINC="-I$SDLB/include-config-release/SDL2 -I$SDLB/include-config-release -I$SDL/include"
mkdir -p "$SOBJ"
cd "$TULIP5/surfer"
for f in src/core/*.c src/text/*.c src/widgets/*.c src/hal/sdl/*.c build/gen/font_registry.c; do
    o="$SOBJ/$(echo "$f" | tr / _ | sed 's/\.c$/.o/')"
    if [ ! -f "$o" ] || [ "$f" -nt "$o" ]; then
        $CC_BASE -target $TARGET -O2 -g -std=c11 -Wall -Wextra \
            -Iinclude -Itools $SDLINC -Isrc/core -Isrc/hal/sdl -Ibuild/gen \
            -c "$f" -o "$o"
    fi
done
xcrun ar rcs "$IOSB/libsurfer-$FLAVOR.a" "$SOBJ"/*.o
cd "$TULIP5"

# ---- 3. the Objective-C prebuilds ----------------------------------
# miniaudio must be compiled AS Objective-C on iOS (it includes
# AVFoundation headers there), and amy's CoreMIDI layer is .m — two
# things MP's build cannot compile, so they arrive as objects.
$CC_BASE -target $TARGET -x objective-c -O2 \
    -DMACOS -DAMY_WAVETABLE=1 -DGAMMA9001=1 -I"$TULIP5/amy/src" \
    -Wno-double-promotion -Wno-float-conversion -Wno-sign-compare \
    -Wno-unused-function -Wno-unused-variable \
    -c "$TULIP5/amy/src/libminiaudio-audio.c" -o "$IOSB/miniaudio-$FLAVOR.o"
$CC_BASE -target $TARGET -DMACOS \
    -include "$TULIP5/ios/cg_shim.h" -I"$TULIP5/amy/src" \
    -c "$TULIP5/amy/src/macos_midi.m" -o "$IOSB/amymidi-$FLAVOR.o"
# ...and tulip5's own UIKit: the key bar a soft keyboard lacks.
$CC_BASE -target $TARGET -fobjc-arc -O2 \
    -I"$TULIP5/surfer/include" \
    -c "$TULIP5/drivers/ios_bar.m" -o "$IOSB/iosbar-$FLAVOR.o"
xcrun ar rcs "$IOSB/libamymidi-$FLAVOR.a" "$IOSB/amymidi-$FLAVOR.o"

# ---- 4. the wrapper ------------------------------------------------
$CC_BASE -target $TARGET -DSDL_MAIN_HANDLED $SDLINC \
    -c "$TULIP5/ios/main_ios.c" -o "$IOSB/main-$FLAVOR.o"

# ---- 5. the port ---------------------------------------------------
# The wrapper and libraries ride in LDFLAGS, which make cannot see —
# remove the binary so the link always reruns (the spike shipped a
# stale binary once by trusting make here).
VARIANT=tulip-ios-$FLAVOR
rm -f "$TULIP5/micropython/ports/unix/build-$VARIANT/micropython"
make -C "$TULIP5/micropython/ports/unix" \
    VARIANT=$VARIANT VARIANT_DIR="$TULIP5/ios/variant" \
    USER_C_MODULES="$TULIP5/ios" IOS_FLAVOR=$FLAVOR \
    CC="$CC_BASE -target $TARGET" \
    MICROPY_PY_FFI=0 STRIP=true \
    CFLAGS_EXTRA="-Dmain=mp_ios_main -include $TULIP5/ios/ios_prefix.h \
        -Wno-gnu-folding-constant -Wno-double-promotion -Wno-float-conversion \
        -Wno-strict-aliasing -Wno-sign-compare -Wno-unused-but-set-variable \
        -Wno-unused-function -Wno-missing-declarations -Wno-unused-variable \
        -Wno-unused-parameter -Wno-unknown-pragmas -Wno-pointer-to-int-cast \
        -Wno-int-to-pointer-cast" \
    -j"$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"

# ---- 6. the bundle -------------------------------------------------
sh "$TULIP5/ios/makeapp.sh" "$FLAVOR"
