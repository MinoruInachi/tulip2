# Patches to the pinned AMY

Same arrangement as `patches/micropython`: applied to the submodule's
working tree by `make mpy-patches`, refused loudly when one no longer fits.

| patch | what | upstream |
|---|---|---|
| `sample-rate-override.patch` | `-DAMY_SAMPLE_RATE=` wins over amy.h's own, and the Karplus-Strong buffer is sized from the rate (802 was 44100/55, and 55 Hz at 48 kHz needs 872). For the Elecrow prototypes, whose codec is clocked at 48 kHz. | not yet filed |
