#!/bin/sh
# Build Tulip 2 for Windows: build/windows/Tulip-2-windows.zip, holding
# "Tulip 2/tulip2.exe" and SDL2.dll beside it. Runs INSIDE windows/Dockerfile's
# container (make windows-zip); see windows/README.md.
#
# MicroPython's own windows port (ports/windows, MinGW-w64), with tulip5's C
# modules and Tulip's whole Python tree FROZEN in -- bindings/tulip5/windows
# is the variant. Cross-compiled: the tools that run DURING the build
# (mpy-cross, surfer's font baker, the asset generators) are built for this
# Linux container first, and only surfer and the program itself for Windows.
set -e
cd "$(dirname "$0")/.."
ROOT=$(pwd)
X=x86_64-w64-mingw32
OUT=build/windows

# SDL2's MinGW development package, cached in build/
SDL_VER=2.30.9
SDL_ROOT=$ROOT/$OUT/SDL2-$SDL_VER/$X
if [ ! -d "$SDL_ROOT" ]; then
    mkdir -p $OUT
    curl -sSL "https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VER/SDL2-devel-$SDL_VER-mingw.tar.gz" \
        | tar xz -C $OUT
fi

# host tools, and everything generated
make -C micropython/mpy-cross
make -C surfer gen
make desktop-assets BUILD_LABEL=windows

# surfer, for Windows
make -C surfer build/libsurfer.a CC=$X-gcc AR=$X-ar \
    SDL_CFLAGS="-I$SDL_ROOT/include/SDL2 -I$SDL_ROOT/include -D_REENTRANT"

# Tulip's icon, not MicroPython's: the port links build/micropython.res
# from its own .rc, so that .res is made first from ours and make, finding
# it newer than micropython.rc, leaves it alone
PORT=micropython/ports/windows
mkdir -p $PORT/build-tulip2 build/gen
python3 tools/gen_icon.py --ico build/gen/tulip2.ico
cp windows/tulip2.rc build/gen/tulip2.rc
$X-windres build/gen/tulip2.rc -O coff -o $PORT/build-tulip2/micropython.res

# the program
make -C micropython/ports/windows CROSS_COMPILE=$X- \
    VARIANT_DIR=$ROOT/bindings/tulip5/windows \
    USER_C_MODULES=$ROOT/bindings SURFER_DIR=$ROOT/surfer \
    SDL_ROOT=$SDL_ROOT BUILD=build-tulip2 PROG=tulip2.exe

# package: a folder a person unzips and double-clicks in
rm -rf "$OUT/Tulip 2" $OUT/Tulip-2-windows.zip
mkdir -p "$OUT/Tulip 2"
$X-strip -o "$OUT/Tulip 2/tulip2.exe" micropython/ports/windows/build-tulip2/tulip2.exe
cp "$SDL_ROOT/bin/SDL2.dll" "$OUT/Tulip 2/"
(cd $OUT && zip -qr Tulip-2-windows.zip "Tulip 2")
ls -la "$OUT/Tulip 2" $OUT/Tulip-2-windows.zip
