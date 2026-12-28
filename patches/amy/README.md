# Patches to the pinned AMY

Same arrangement as `patches/micropython`: applied to the submodule's
working tree by `make mpy-patches`, refused loudly when one no longer fits.

| patch | what | upstream |
|---|---|---|

None at the moment. `sample-rate-override.patch` (`-DAMY_SAMPLE_RATE=` wins over
amy.h's own) went when AMY took it upstream.
