"""editor — the text editor, as something you can start from the Apps list.

`edit("file.py")` at the prompt is the way in when you already know what
you want to open. This is the other way: tap it in the launcher and get an
empty buffer, then reach a file through the toolbar's Files button.

Tapping it again opens ANOTHER editor rather than switching to the one
already running — which is what you want from a launcher entry called
"editor", and what makes several files open at once. The editor's
screen declares `multi=True` now, the flag every such app carries; it
also still falls out of `ui.start()`'s lookup by accident — `running`
is keyed by the SCREEN's name, and the screen edit() builds is called
"edit", not "editor" — but an accident is not an API, and the flag is.
Each one puts its filename on the second line of its own task-bar slot.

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
