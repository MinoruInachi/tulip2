# Tulip 2 on Windows -- MicroPython's windows port, cross-compiled with
# MinGW-w64 by windows/build.sh (which sets SDL_ROOT). See windows/README.md.

# bindings/tulip2/micropython.mk reads this to pick its Windows branch
TULIP2_WIN := 1

# Everything Python is FROZEN into the .exe (the shared list the device and
# web builds use), so Tulip 2 for Windows is tulip2.exe and SDL2.dll.
FROZEN_MANIFEST ?= $(VARIANT_DIR)/manifest.py

# ports/unix/main.c becomes mp_unix_main; win_main.c (in this directory,
# which the port compiles) is the real entry and boots `import tulip`.
CFLAGS_EXTRA += -Dmain=mp_unix_main -DSDL_MAIN_HANDLED

# SDL2 from the MinGW development package, without sdl2-config's
# -Dmain=SDL_main and SDL2main: this build has its own main (above).
SURFER_SDL_CFLAGS := -I$(SDL_ROOT)/include/SDL2 -I$(SDL_ROOT)/include -D_REENTRANT
SURFER_SDL_LIBS := -L$(SDL_ROOT)/lib -lSDL2

# a window, not a console; and the GCC runtime linked in, so the only DLL
# beside the .exe is SDL2's
LDFLAGS_EXTRA += -mwindows -static-libgcc -static
LDFLAGS_EXTRA += -lwinhttp -lole32 -lwinmm -luuid -lsetupapi -limm32 \
                 -lversion -loleaut32 -lshlwapi

# The port builds with -Werror; amy and nofrendo are not written for GCC's
# full set. The same relaxations the desktop build (Makefile's
# MAC_CFLAGS_EXTRA) applies, for the same code.
CFLAGS_EXTRA += -Wno-double-promotion -Wno-float-conversion \
	-Wno-strict-aliasing -Wno-sign-compare -Wno-unused-but-set-variable \
	-Wno-unused-function -Wno-missing-declarations -Wno-unused-variable \
	-Wno-unused-parameter -Wno-unknown-pragmas -Wno-pointer-to-int-cast \
	-Wno-int-to-pointer-cast -Wno-implicit-fallthrough
