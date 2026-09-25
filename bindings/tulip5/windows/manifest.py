# What Tulip 2 for Windows freezes: the shared Tulip payload, the same
# list the device and web builds use. Not the port's own variants/manifest.py,
# which requires `ssl` -- this build has no socket module for it to sit on
# (networking is drivers/winhttp.c, through net.py).
include("../../tulip_manifest.py")
