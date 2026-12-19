# Patches to the pinned AMY

Same arrangement as `patches/micropython`: applied to the submodule's
working tree by `make mpy-patches`, refused loudly when one no longer fits.

| patch | what | upstream |
|---|---|---|
| `sample-rate-override.patch` | `-DAMY_SAMPLE_RATE=` wins over amy.h's own. (Its second half, sizing the Karplus-Strong buffer from the rate, is upstream as of 1.2.189.) For the Elecrow prototypes, whose codec is clocked at 48 kHz. | not yet filed |
