// iOS variant: the standard variant's feature level, reached by absolute
// include since this directory lives outside the micropython tree
// (never commit changes inside the submodule).
#define MICROPY_CONFIG_ROM_LEVEL (MICROPY_CONFIG_ROM_LEVEL_EXTRA_FEATURES)
#include "variants/mpconfigvariant_common.h"

// iOS links SDL2 STATICALLY into this binary, and MicroPython's internal
// printf exports the global symbols vsnprintf/snprintf — so SDL's
// SDL_vsnprintf bound to MicroPython's, whose mp_vprintf strlen()s a
// NULL %s where BSD libc prints "(null)". SDL builds its controller
// mapping strings through exactly that path at GameController attach,
// which segfaulted the app seconds after boot. On a hosted OS the libc
// printf is the right one anyway.
#undef MICROPY_USE_INTERNAL_PRINTF
#define MICROPY_USE_INTERNAL_PRINTF (0)
