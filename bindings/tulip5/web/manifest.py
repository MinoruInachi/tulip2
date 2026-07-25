# What tulip5 freezes into the web build. Mirrors boards/TULIP_P4/
# manifest.py — same environment, same apps — minus what the browser has
# no hardware for: no c_amy module is built for web, so the amy package
# would import but never sound.
include("$(PORT_DIR)/variants/manifest.py")

# the Tulip 5 environment itself: `import tulip` boots it, the host page
# then drives tulip.frame() per animation frame
module("tulip.py", base_path="../../..")
# the user filesystem (IDBFS here) and the shell that browses it
module("fs.py", base_path="../../..")
module("pysh.py", base_path="../../..")
# the editor. NOTE it blocks in its own key loop, which on web means the
# tab stops painting — usable only once that loop is driven by frames.
module("vt.py", base_path="../../..")
module("edit.py", base_path="../../..")
module("tulip_pye.py", base_path="../../..")

# apps. gamma9001/voices need AMY, which the web build has no driver for;
# fontshow and the surfer demos are all silent, so those come along.
module("fontshow.py", base_path="../../..")
module("space.py", base_path="../../../surfer/bindings/surfer/examples")
module("space_assets.py", base_path="../../../surfer/bindings/surfer/examples")
module("forest.py", base_path="../../../surfer/bindings/surfer/examples")
module("forest_assets.py", base_path="../../../surfer/bindings/surfer/examples")
module("pulse.py", base_path="../../../surfer/bindings/surfer/examples")
module("padtest.py", base_path="../../../surfer/bindings/surfer/examples")
