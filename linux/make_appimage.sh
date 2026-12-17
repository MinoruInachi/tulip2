#!/bin/sh
# Package the Linux desktop build as an AppImage: build/Tulip_2-<arch>.AppImage
#
#   make appimage            (on Linux; `make linux-appimage` builds it in
#                             Docker from a Mac -- see the Makefile)
#
# ONE FILE a person downloads, marks executable and runs, on any distro,
# with nothing installed -- which is what "a Linux build" means to most
# people in 2026. Built on the oldest Ubuntu we support (22.04) because a
# binary runs on glibc as new as or newer than the one it was linked
# against, never older.
#
# Layout mirrors the mac .app (Makefile's `app` target): the binary, the
# Python tree it runs, and the libraries under it. linuxdeploy copies in the
# shared libraries the binary needs (SDL2 and what SDL2 needs) and leaves
# the ones every desktop has -- glibc, libasound, X11/Wayland, GL -- to the
# system, per the AppImage excludelist.
set -e
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ARCH=$(uname -m)
MPY_UNIX=micropython/ports/unix/build-standard/micropython
OUT=build/appimage
APPDIR=$OUT/Tulip2.AppDir
LIB=$APPDIR/usr/lib/tulip2

# An executable's exported symbols replace glibc's in every library it
# loads, so a printf family of our own reaches the GPU driver (see
# MICROPY_USE_INTERNAL_PRINTF in bindings/tulip2/micropython.mk).
if nm -D --defined-only "$MPY_UNIX" | grep -E ' (v?s?n?printf|puts|putchar)$'; then
    echo "make_appimage: $MPY_UNIX overrides the C library's functions above" >&2
    exit 1
fi

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$LIB/gen" "$LIB/amy" "$LIB/examples"
cp "$MPY_UNIX" "$APPDIR/usr/bin/tulip2"
cp -R python "$LIB/python"
cp -R apps "$LIB/apps"
cp build/gen/*.py "$LIB/gen/"
# the banner's target: `mac` (a prerequisite) stamps "desktop", and make's
# target-specific label reaches build_info through it first
sed -i "s/^TARGET = .*/TARGET = 'linux'/" "$LIB/gen/build_info.py"
cp -R amy/amy "$LIB/amy/amy"
cp surfer/bindings/surfer/examples/*_assets.py "$LIB/examples/"
find "$LIB" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

# the icon, out of the same generator the mac .icns comes from
python3 tools/gen_icon.py "$OUT/iconset" >/dev/null
cp "$OUT/iconset/icon_256x256.png" "$OUT/tulip2.png"

# linuxdeploy, cached beside the output and run EXTRACTED: a container
# has no FUSE to mount an AppImage with, and under emulation (an x86_64
# build on an arm64 Mac) the kernel refuses to exec an AppImage at all --
# its ELF header carries the "AI\2" marker in bytes 8-10, which binfmt's
# emulation handlers reject. Zeroing them is the documented workaround and
# harmless natively.
LD=$OUT/linuxdeploy-$ARCH
if [ ! -x "$LD/AppRun" ]; then
    curl -sSL -o "$LD.AppImage" \
      "https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-$ARCH.AppImage"
    dd if=/dev/zero of="$LD.AppImage" bs=1 count=3 seek=8 conv=notrunc 2>/dev/null
    chmod +x "$LD.AppImage"
    rm -rf "$OUT/squashfs-root" "$LD"
    (cd "$OUT" && "./linuxdeploy-$ARCH.AppImage" --appimage-extract >/dev/null)
    mv "$OUT/squashfs-root" "$LD"
    rm -f "$LD.AppImage"
fi

cd "$OUT"
rm -f Tulip_2-*.AppImage
APPIMAGE_EXTRACT_AND_RUN=1 LDAI_OUTPUT="Tulip_2-$ARCH.AppImage" \
  "./linuxdeploy-$ARCH/AppRun" \
    --appdir Tulip2.AppDir \
    --executable Tulip2.AppDir/usr/bin/tulip2 \
    --desktop-file "$ROOT/linux/tulip2.desktop" \
    --icon-file tulip2.png \
    --custom-apprun "$ROOT/linux/AppRun" \
    --output appimage
ls -la Tulip_2-*.AppImage
