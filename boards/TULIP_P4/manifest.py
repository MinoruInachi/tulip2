# What the ESP32-P4 board freezes. The Tulip payload — the environment,
# every app, the baked art — is in ONE shared file that the web build
# includes too (bindings/tulip_manifest.py); only what is genuinely
# device-only lives here.
#
# It is shared because the two lists diverged silently and the desktop
# cannot see it: `make mac` freezes nothing, so an app missing from both
# manifests works on a laptop and does not exist anywhere else.
include("$(PORT_DIR)/boards/manifest.py")

# boot straight into tulip mode (frozen main.py runs after boot.py).
# Device-only by definition: the web build is booted by its host page.
module("main.py", base_path="$(BOARD_DIR)")

include("$(BOARD_DIR)/../../bindings/tulip_manifest.py")

# ---- device-only, and each for its own reason -------------------------
# where a frame's milliseconds go, in the real host loop. It measures a
# panel and a compositor, so it is only meaningful on the board.
module("framebench.py", base_path="$(BOARD_DIR)/../../python")
# the canned no-vsync parallax benchmark: `import bench` (board compare)
module("bench.py", base_path="$(BOARD_DIR)/../../apps")
# AMY polyphony ramp: `import amybench` (voices vs render load vs CPU)
module("amybench.py", base_path="$(BOARD_DIR)/../../apps")
# Neither of those two is in ui.FROZEN_APPS and neither should be: they
# PRINT rather than present, so they are not apps and the launcher is
# right not to list them.
