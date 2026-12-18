# Same frozen payload as TULIP_P4. $(BOARD_DIR) stays pointed at THIS
# board while the included manifest runs, so main.py comes from here (a
# copy of the EV boards' -- the boot is the same) and tulip.py / the
# apps still resolve to the repo root.
include("$(BOARD_DIR)/../TULIP_P4/manifest.py")
