# tulip5's "web" variant of micropython's webassembly port: tulip mode in
# a canvas, on a filesystem that survives a reload. Built by `make web`
# from the tulip5 repo root — the make-side twin of what bindings/tulip5/
# micropython.mk does for the desktop.
#
# Read by surfer's bindings/surfer/micropython.mk to pick its emscripten
# branch — it can't test $(CC): the port sets CC=emcc after including py.mk
SURFER_WEB := 1

# NO ASYNCIFY, deliberately (surfer's variant explains it at length):
# everything here is synchronous — browser-driven frames, deferred GC, SDL
# sleeps disabled — so ASYNCIFY's failure modes are structurally
# impossible rather than merely avoided.
JSFLAGS += -s USE_SDL=2 -s ALLOW_MEMORY_GROWTH

# IDBFS: the user filesystem, backed by IndexedDB (drivers/fs_web.c).
# Without this link flag the mount in fs_web.c compiles fine and then
# throws "IDBFS is not defined" at runtime. FS itself is already in the
# port's EXPORTED_RUNTIME_METHODS.
JSFLAGS += -lidbfs.js

FROZEN_MANIFEST = $(VARIANT_DIR)/manifest.py
