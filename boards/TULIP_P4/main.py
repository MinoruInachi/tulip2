# SURFER_P4 boots straight into tulip mode on the panel. The serial
# console is a full second terminal while it runs; DOUBLE Ctrl-C bails
# to the raw REPL (Ctrl-D there soft-reboots back into tulip — a plain
# `import tulip` is a no-op, the module is already in sys.modules); any
# import error falls through to the serial REPL instead of wedging.
import tulip
