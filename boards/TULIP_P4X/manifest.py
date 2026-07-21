# Same frozen payload as TULIP_P4. $(BOARD_DIR) stays pointed at THIS
# board while the included manifest runs, so main.py comes from here and
# tulip.py / the examples still resolve to the repo root.
include("$(BOARD_DIR)/../TULIP_P4/manifest.py")
