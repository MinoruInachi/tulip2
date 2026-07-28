"""editor — the text editor, as something you can start from the Apps list.

`edit("file.py")` at the prompt is the way in when you already know what
you want to open. This is the other way: tap it in the launcher and get an
empty buffer with the file tree beside it, then tap a file to open it.

It is two lines because that is all it should be. Everything the editor
is lives in `python/edit.py` — the library, the REPL entry point and the
UIScreen. This is only the module the LAUNCHER can import, which is how
`ui.start()` runs an app: it imports the module, and the module builds its
screen. python/edit.py cannot do that at import time, because tulip.py
imports it at boot to bind the `edit` name.

NOTE for the launcher: `is_app()` decides by scanning the source for
`ui.UIScreen(` in code, and this module has none — edit() builds the
screen over in python/edit.py. So "editor" is named in `ui.FROZEN_APPS`,
which is exactly the escape hatch for a module the scan cannot judge.
"""
from edit import edit

edit()
