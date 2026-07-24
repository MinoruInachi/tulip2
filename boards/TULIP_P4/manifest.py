include("$(PORT_DIR)/boards/manifest.py")
# boot straight into tulip mode (frozen main.py runs after boot.py)
module("main.py", base_path="$(BOARD_DIR)")
# Tulip 5 environment (tulip5's own tulip.py): boots on the panel
module("tulip.py", base_path="$(BOARD_DIR)/../..")
# the Gamma 9001 drum machine — TULIP5's real one (AMY sequencer +
# gamma drum banks); surfer keeps the silent UI demo.
module("gamma9001.py", base_path="$(BOARD_DIR)/../..")
module("gamma_sounds.py", base_path="$(BOARD_DIR)/../../build/gen")
# Voices: multitouch piano + patch browser: `import voices`
module("voices.py", base_path="$(BOARD_DIR)/../..")
module("voices_patches.py", base_path="$(BOARD_DIR)/../../build/gen")
# the sprite demo (Kenney CC0 art): `import space`
module("space.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
module("space_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# the parallax game — TULIP5's copy (plays music/sfx through AMY);
# surfer keeps a silent compositor-demo version. Assets stay in surfer.
module("parallax.py", base_path="$(BOARD_DIR)/../..")
module("parallax_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# the forest game (arrow keys / touch-drag the elf): `import forest`
module("forest.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
module("forest_assets.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# A8 tint color cycling (hardware one-entry palette): `import pulse`
module("pulse.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")

module("padtest.py", base_path="$(BOARD_DIR)/../../surfer/bindings/surfer/examples")
# the canned no-vsync parallax benchmark: `import bench` (board compare)
module("bench.py", base_path="$(BOARD_DIR)/../..")
# AMY polyphony ramp: `import amybench` (voices vs render load vs CPU)
module("amybench.py", base_path="$(BOARD_DIR)/../..")
# AMY's Python package from the pinned submodule: `import amy` ->
# amy.send(...). It binds the c_amy C module (drivers/amy_p4.c).
package("amy", base_path="$(BOARD_DIR)/../../amy")
# TULIP console font (BigBlue Terminal Plus 8x12), loaded at runtime
module("bigblue_font.py", base_path="$(BOARD_DIR)/../../build/gen")
# SF Mono Terminal textgrid ladder, named by cell width:
#   sfmono8  8x15 (128x40)   sfmono12 12x23 (85x26)   sfmono16 16x31 (64x19)
#   sfmono10 10x19 (102x31)  sfmono14 14x27 (73x22)
# surfer.font(sfmono12.FONT) -> surfer.textgrid(cols, rows, fg, bg, f)
for _w in (8, 10, 12, 14, 16):
    module("sfmono%d.py" % _w, base_path="$(BOARD_DIR)/../../build/gen")
