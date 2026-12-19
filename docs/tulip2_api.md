# The Tulip 2 API

Everything Tulip 2 gives you from Python. It follows the shape of
[tulipcc's `tulip_api.md`](https://github.com/shorepine/tulipcc/blob/main/docs/tulip_api.md),
but Tulip 2 is a rewrite: LVGL is gone, and drawing is done by
[surfer](https://github.com/shorepine/surfer), a small retained-mode
compositor with a handful of widgets.

The same Python runs on the desktop app, in a web browser and on the
Tulip hardware. Where something only works on one of them, the section
says so.

![midicontrol](img/midicontrol.png)

- [Which kind of app to build](#which-kind-of-app-to-build)
- [General](#general)
- [The filesystem and the shell](#the-filesystem-and-the-shell)
- [The editor](#the-editor)
- [Your first app](#your-first-app)
- [The app model](#the-app-model)
- [Timers that belong to your app](#timers-that-belong-to-your-app)
- [Alerts, file dialogs and text fields](#alerts-file-dialogs-and-text-fields)
- [Saving an app's data](#saving-an-apps-data)
- [Shared data: the TULIP WORLD kv store](#shared-data-the-tulip-world-kv-store)
- [An app's pictures and icon](#an-apps-pictures-and-icon)
- [Drawing](#drawing)
- [Images and shapes](#images-and-shapes)
- [3D models](#3d-models)
- [Opacity, fades and tweens](#opacity-fades-and-tweens)
- [Hitboxes](#hitboxes)
- [Fonts and text](#fonts-and-text)
- [Widgets](#widgets)
- [Input](#input)
- [Sound](#sound)
- [C on the machine](#c-on-the-machine)
- [Exclusive apps](#exclusive-apps)
- [Looking at the audio](#looking-at-the-audio)
- [MIDI](#midi)
- [Slow work: tasks](#slow-work-tasks)
- [What time it is](#what-time-it-is)
- [WiFi](#wifi)
- [Fetching things](#fetching-things)
- [Settings](#settings)
- [Screenshots](#screenshots)
- [Hardware only](#hardware-only)
- [Building and testing](#building-and-testing)
- [The apps that ship](#the-apps-that-ship)

---

## Which kind of app to build

**If you are an agent or a model deciding how to build something for
Tulip 2, read this section first.** There are four ways to put code on a
Tulip. Start at the first and move down only when it cannot do the job.

| | you write | it runs | can share with other Tulip apps | others can read and change it |
|---|---|---|---|---|
| 1. A Python app | Python | on every Tulip 2: hardware, desktop, web | yes | yes |
| 2. Python with C on the machine | Python, plus small `.c` files | on every Tulip 2: hardware, desktop, web | yes | yes |
| 3. An exclusive app | C, compiled on your computer | on the hardware at full speed; interpreted, slower, on the desktop and web | no, it takes all of it | no, it is a binary |
| 4. Your own firmware | anything | on the hardware | Tulip is gone | not through Tulip |

**1. A Python app. This is the default, and the right answer for nearly
everything.** A `ui.App` in a folder: widgets, sprites, AMY synths, the
sequencer, MIDI, files, the network. It runs beside other apps, it runs
the same on the hardware, the desktop and the web, and anyone who
downloads it from TULIP WORLD can open it in the editor or hand it to
Tulip Friend. Python was a real cost on the first Tulip and on AMYboard,
where the interpreter competed with the sound and the screen. On Tulip 2
the processor and memory are much bigger, and every app that ships with
it is Python. Start at [Your first app](#your-first-app).

**2. Python with C on the machine, when Python cannot run the loop.**
Python cannot visit every pixel of a frame or every sample of audio in
real time. So an app can carry `.c` files that the Tulip compiles itself,
in milliseconds, when the app runs: a shader that writes an image, an
effect on the audio, an oscillator for AMY. The app is still a Python app
in every other way, and the C ships as source. See
[C on the machine](#c-on-the-machine). For sound, look at
[what AMY can already make](#making-a-sound-of-your-own) first: plucked
strings, FM, samples, filters and echo need no C.

**3. An exclusive app, when you want every cycle and the whole screen.**
A program compiled on your own computer with the ESP-IDF compiler, which
takes the entire Tulip while it runs: the other apps pause, the sound
stops, the task bar goes away, and your loop owns the frame. Tulip gives
it a small "BIOS": the screen as a raw framebuffer, AMY, the keyboard,
joypads and touch, a clock, memory, a folder for its files and a high
score table on TULIP WORLD. Think of running a DOS game from
Windows 3.11. What you give up: it cannot share anything with other apps
(no shared sequencer, no running beside a drum machine), it runs at
full speed on the hardware only, and it ships as a binary, so nobody can learn from it or
change it in the editor. See [Exclusive apps](#exclusive-apps), and read
what is not built yet before choosing it.

**4. Your own firmware.** The hardware is an ESP32-P4 board, and you can
flash it with anything you build in ESP-IDF or Arduino. That removes
Tulip entirely. It is your board and that is fine, but nothing else in
this document applies and we cannot support it. What you can start from:

- **The schematic**,
  [`docs/hardware/elecrow_tulip2_schematic_2026-10-28.pdf`](hardware/elecrow_tulip2_schematic_2026-10-28.pdf),
  and [`drivers/board.h`](../drivers/board.h), which lists every pin
  Tulip uses on the board.
- **[surfer](https://github.com/shorepine/surfer)**, the graphics library
  Tulip draws with. It is a C library with no Tulip in it, and it runs on
  the P4's display hardware.
- **[AMY](https://github.com/shorepine/amy)**, the synthesizer. Also a
  plain C library, with Arduino and ESP-IDF examples of its own.

Choosing, in short:

- A tool, an instrument, a game with sprites, anything with widgets or
  the network: **1**.
- The same, but one inner loop is too slow in Python (a per-pixel effect,
  per-sample audio): **2**. Keep everything else in Python.
- A full-screen program that redraws every pixel every frame from its own
  loop, and needs nothing from other apps: **3**.
- If you are unsure, it is **1**.

---

## General

Tulip 2 boots into a Python prompt drawn on its own screen: an SDL
window on the desktop, a canvas in a browser, the panel on the
hardware. Several apps can be alive at once; one is on screen, and the
task bar along the bottom switches between them.

| key | |
|---|---|
| `^Q` | quit the app on screen (the same as its red x) |
| `^Tab` | switch to the next app, wrapping round to the REPL (alt+Tab too, where the OS lets it through) |
| `^C` | interrupt whatever is running at the prompt; twice quickly always gets you out |

The REPL is app #0. It is what "no app running" looks like, and it has
no close box because there is nothing to quit to.

**Words at the prompt.** These work bare, with no brackets:

| word | |
|---|---|
| `run("name")` | start an app, or bring it forward if it is running. To pick up an edit, quit the app (`^Q`) and run it again |
| `edit` / `edit("file.py")` | the editor, empty or on a file. `edit("myapp")` opens `myapp/main.py` |
| `hexdump("x.bin")` | the bytes in a file, in hex and as text, read only. Arrows, PgUp/PgDn, Home/End or a drag to scroll; `q` closes it |
| `files`, `pixie`, `atlas`, `voices`, `rack`, `settings` | open those apps. `settings("world")` opens a tab by name |
| `friend` | the coding assistant. `friend("dir")` changes to that directory first |
| `fix` | hand the last app crash to friend for repair |
| `world` | TULIP WORLD, the shared board. `world.files()`, `world.download(3)`, `world.upload("myapp")`, `world.say("hi")`, `world.chat()`, `world.login(...)` work without opening the app; answers arrive a moment later |
| `shot` | save a PNG of the screen into the current directory, and say where |
| `reboot` | restart the machine. On the web it reloads the page; on the desktop it tells you to close the window |
| `clear` | clear the console |
| `ls`, `cd(...)`, `cat(...)`, ... | the shell; see [the filesystem](#the-filesystem-and-the-shell) |
| `share` / `unshare` | hardware only: lend the SD card to a computer on the USB port, and take it back |
| `format_sd` | hardware only: erase the SD card and make it FAT32. Bare, it explains; `format_sd("erase")` does it. Also a button in settings, under Devices |

`tulip`, `amy` and `midi` are imported at the prompt already.

### The screen

Tulip 2's screen is **1024x600**, on the hardware, the desktop and the
web alike. The task bar takes a strip along the bottom, so an app gets
the rest:

```python
import ui
ui.W, ui.H       # 1024, 600: the whole screen
ui.BAR_H         # the task bar's strip along the bottom
ui.APP_H         # ui.H - ui.BAR_H: the height an app may draw in

W, H = ui.W, ui.APP_H     # every app starts like this
```

Use these names rather than the numbers. In a browser the screen is
scaled to fit the window, but your app always sees 1024x600.

A port to a bigger screen (the M5Stack Tab5 is 1280x720) runs the same
apps. Lay yours out for 1024x546 and pass each length through
`ui.fit()`, and it fills the bigger screen too:

```python
ui.FIT            # 1.0 at 1024x600; 1.2 on the Tab5
ui.fit(40)        # a length from the 1024 layout, on this screen
ui.face("ui12")   # the face that size becomes, for a face named by hand
```

At 1024x600 `ui.fit(n)` is `n` and `ui.face(f)` is `f`, so nothing
changes there. `ui.FONT_SMALL`, `ui.FONT_MID` and `ui.FONT_BIG` are
already the right size for the screen.

---

## The filesystem and the shell

Every target has one user directory, and Tulip starts in it, so a `.py`
you put there can be run or imported by name.

| | where |
|---|---|
| desktop | `~/.local/share/tulipcc2/` (or `~/Documents/tulipcc2/`) |
| web | `/tulipcc2/`, stored in the browser, so files survive a reload |
| hardware | `/` on the internal flash, plus `/sd` when a card is in |

The shell is always there at the prompt:

```python
ls                      # bare, no brackets
ls("/some/dir")
pwd
cd("mydir")
cat("notes.txt")
head("long.py", 20)
cp("a.py", "b.py")
mv("a.py", "b.py")
rm("old.py")            # rm("tree", recursive=True) for a directory
mkdir("stuff")
rmdir("stuff")
df                      # free space
man                     # the list of all of these
clear
```

```python
import fs
fs.root()               # this target's user directory, with a trailing /
fs.roots()              # every place apps live: the user directory, and /sd if mounted
fs.exists("f.py")
fs.mkdir("d")           # tolerant: already there is fine
fs.sync()               # web: flush writes to the browser's storage. Harmless elsewhere
```

**On the web, dragging a file onto the page saves it** into the current
directory. That is how you get a `.py` or a `.nes` onto a machine that
is a browser tab. Folders work too. An existing file is replaced, and
the console says what arrived.

---

## The editor

`edit` opens **tulip-pye**, a fork of robert-hh's Micropython-Editor
with syntax colouring for Python and C, a toolbar and a file dialog.

![editor](img/editor.png)

```python
edit                    # an empty buffer that asks for a name on save
edit("myapp.py")
edit("myapp")           # a folder app: opens myapp/main.py
```

| key | |
|---|---|
| `^S` | save (a named buffer just writes) |
| `^Q` | quit (asks in a window if there are unsaved changes) |
| `^O` | open a file into this editor; the toolbar's Files opens it in a new one |
| `^R` | read a file in at the cursor |
| `^F` / `^N` | find / find again |
| `^H` | replace |
| `^G` | go to line |
| `^C` / `^X` / `^V` | copy / cut / paste |
| `^Z` / `^Y` | undo / redo |
| `^L` | start a selection; shift+arrows select too |
| `^P` | comment or uncomment |
| `^K` | jump to the matching bracket |
| PgUp / PgDn | page |
| ctrl+arrows | move by word; ctrl+Home/End go to the start/end of the file |
| ctrl+Del / shift+Del | delete a word / a line |
| Tab | indent by 4 spaces; Backspace removes all four |

Save As is on the toolbar. Several editors can run at once, each with
its own task-bar slot showing the file's name. Drag with a finger to
scroll; letting go puts the cursor where you pointed.

---

## Your first app

Here is a complete Tulip 2 app. It is [`docs/hello.py`](hello.py) in
this repo: put it in your user directory and type `run("hello")`. For a
slower walk through a smaller app, see [your first app](first_app.md).

![hello](img/hello.png)

```python
# hello.py - the smallest Tulip 2 app that is still a real one.
import surfer
import ui

# The screen an app gets: the task bar owns the bottom ui.BAR_H, so
# anything drawn below ui.APP_H is behind it.
W, H = ui.W, ui.APP_H

BG = surfer.rgb(16, 18, 24)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(130, 138, 156)
VAL = surfer.rgb(120, 200, 255)


# An app is a class. Its name on the task bar is the class name,
# lower-cased, and what it remembers is attributes on self.
class Hello(ui.App):

    # build() runs once, while the screen is being made.
    def build(self):
        self.beats = 0
        self.level = 0.5
        # ...and it remembers what it had. load_data returns the default
        # when nothing is saved yet.
        d = self.ui.load_data({})
        self.level = d.get("level", self.level)
        self.beats = d.get("beats", self.beats)

        # The machine is on self.ui: the group to build into, saving,
        # quitting. Every other attribute is yours.
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.label("hello, tulip", 40, 36, INK, ui.FONT_BIG))
        self.ui.add(surfer.label("a slider, a button and a beating dot",
                                 40, 76, DIM, ui.FONT_SMALL))

        self.readout = surfer.label("", 40, 300, VAL, ui.FONT_MID)
        self.ui.add(self.readout)

        # A slider is vertical when it is taller than it is wide, and
        # horizontal when it is wider.
        self.slider = surfer.slider(40, 130, 320, 40)
        self.ui.add(self.slider)
        self.slider.callback = self.moved
        self.slider.value = self.level

        b = surfer.button(40, 200, 160, 48, "reset")
        b.callback = self.reset
        self.ui.add(b)

        # Moving a node is just setting its position; the compositor
        # repaints what it uncovers.
        self.dot = surfer.rect(420, 140, 24, 24, VAL)
        self.ui.add(self.dot)

        self.moved(self.level)

    def moved(self, v):
        self.level = v
        self.readout.set_text("level %.2f   beats %d" % (v, self.beats))

    def reset(self, _pressed):
        self.beats = 0
        self.moved(self.slider.value)

    def frame(self):
        """Called once a frame while the app is on screen. Return False
        to quit."""
        self.beats += 1
        n = self.beats // 20 % 8
        self.dot.y_pos = 140 + n * 12
        if self.beats % 20 == 0:
            self.moved(self.slider.value)
        return True

    def closing(self):
        """Going away for good."""
        self.ui.save_data({"level": self.level, "beats": self.beats})


# These three lines let the same file run under Tulip (run("hello")) and
# on its own (`micropython hello.py`). Leave them as they are.
if __name__ == "__main__":
    surfer.init(W, ui.H)
Hello().present()
if __name__ == "__main__":
    ui.run_standalone()
```

Four things in there are the whole model:

1. **Tulip runs the loop, not your app.** An app builds its screen and
   returns. It must never sit in `while surfer.tick()`, because then no
   other app could run beside it.
2. **`frame` is called once a frame, only while your app is on screen.**
   An app in the background is paused. Return `False` from `frame` to
   quit.
3. **Don't call `surfer.init()` inside Tulip.** The `__name__` guard is
   what stops it; calling it while Tulip is running tears down the
   screen, the console included.
4. **Keep state on `self`, not in module globals**, because a second
   copy of your app may be running.

---

## The app model

**Subclass `ui.App`.** The machine lives on `self.ui`; every other name
on `self` is yours.

```python
import surfer
import ui


class Bounce(ui.App):
    def build(self):                    # once, while the screen is made
        self.x, self.vx = 40.0, 3.0
        self.dot = surfer.rect(40, 60, 20, 20, surfer.rgb(255, 80, 80))
        self.ui.add(self.dot)

    def frame(self):                    # every frame; False quits
        self.x += self.vx
        if not 0 < self.x < ui.W - 20:
            self.vx = -self.vx
        self.dot.x_pos = int(self.x)    # a node's position is an int
        return True


Bounce().present()
```

The app's name is the class name lower-cased: `Bounce` is `bounce` on
the task bar, and `bounce` is what its saved data is filed under. A
folder app (`bounce/main.py`) is named after its folder instead. To
choose a name yourself: `Bounce(name="bouncer").present()`.

Five hooks, all optional:

| | |
|---|---|
| `build(self)` | once, while the screen is being made |
| `frame(self)` | every frame while on screen; return `False` to quit |
| `activate(self)` | came to the front |
| `deactivate(self)` | went to the back, still running |
| `closing(self)` | going away for good; return `False` to refuse (the editor does this to ask about unsaved changes) |

**Don't use these names for your own attributes:** `ui`, the five hooks,
`present` and `quit`.

Everything the machine gives your app is on `self.ui`:

| | |
|---|---|
| `self.ui.add(node)` | put a node (or widget) on your screen; `add(node, x, y)` also positions it |
| `self.ui.quit()` / `self.quit()` | quit, exactly like the red x |
| `self.ui.save_data(obj)` / `load_data(default)` | this machine's saved data for your app ([below](#saving-an-apps-data)) |
| `self.ui.kv_get` / `kv_set` | shared data on TULIP WORLD ([below](#shared-data-the-tulip-world-kv-store)) |
| `self.ui.after` / `soon` / `every` / `cooldown` / `now` / `tween` | timers ([below](#timers-that-belong-to-your-app)) |
| `self.ui.own(img)` | free this image when the app quits ([below](#images-and-shapes)) |
| `self.ui.retitle("text")` | a second, dim line under the name on the task bar |
| `self.ui.name` | the task bar's name (`edit 2` for a second editor) |
| `self.ui.app` | the app's name (`edit` for every editor) |
| `self.ui.active` / `running` | on screen now? / still alive? |
| `self.ui.holds_quit_key` | a function; while it returns True, `^Q` goes to your app instead of quitting it (for a dialog where `^Q` means cancel) |
| `self.ui.wants_interrupt` | True: a single `^C` arrives as a key (`"\x03"`) instead of interrupting. Pressing it twice quickly still interrupts |
| `self.ui.on_paste` | a function given pasted text whole (cmd-V on the web). Return True if you used it, or a string to be typed instead. Without one, a paste arrives as typing |

**One copy, unless you say otherwise.** Launching an app that is already
running brings the running one forward. An app that can hold several
different things at once says so, and then each launch opens another
copy:

```python
class Myterm(ui.App):
    def __init__(self):
        super().__init__(multi=True)

    def build(self):
        self.ui.retitle("prod1")   # say what this copy holds, or the bar's slots all look the same
```

`ui.App(..., game=True)` marks a game. To run at a steady rate below 60,
ask for it when you come to the front and hand it back when you leave:

```python
def activate(self):
    self.hz = ui.frame_rate(30)     # the rate you actually got

def deactivate(self):
    ui.release_frame_rate()
```

Use `ui.frame_rate`, not `surfer.frame_rate`: the browser ignores the
second one.

**An app's exception quits that app, not the machine.** The traceback
prints at the prompt, the app quits, and you are back where you were.
`fix` at the prompt hands the crash to friend.

### Starting and finding apps

```python
ui.run("gamma9001")        # start it, or bring it forward if it's running
ui.start("gamma9001")      # the same, for code
ui.current()               # the screen on screen, or None
ui.apps()                  # every running screen
ui.available()             # every app you could start that isn't running
ui.modules()               # everything importable, app or not
ui.is_app("gamma9001")     # does it follow the app protocol?
ui.last_crash()            # what died last: {app, name, tb, n}, or None
ui.clear_crash()
ui.repairable("myapp")     # is it a folder in your drawer that could be fixed?
ui.MAX_APPS                # 12: how many can run at once
ui.full()                  # ...and are we there?
```

### A screen without a class

`ui.App` is a thin wrapper over `ui.UIScreen`, which you can use
directly. The hooks are then callbacks, and **every one takes the
screen as its argument**:

```python
scr = ui.UIScreen("myapp",
                  activate=lambda s: ...,
                  deactivate=lambda s: ...,
                  quit=lambda s: ...,        # the closing hook
                  frame=lambda s: ...,
                  game=False,
                  multi=False)

scr.add(node)
scr.present()              # put it on screen
scr.quit()
scr.switch()               # the next app, wrapping
scr.frame_cb = frame       # def frame(scr): ...  (and activate_cb, deactivate_cb, quit_cb)
```

A `frame` callback written without the argument crashes the app on its
first frame.

---

## Timers that belong to your app

```python
t = self.ui.after(500, fn)          # fn() in half a second
t = self.ui.after(500, fn, a, b)    # ...extra arguments are passed along
t = self.ui.soon(fn)                # next frame
t = self.ui.every(1000, fn)         # repeats until fn returns False
t.cancel()                          # safe to call twice; t.active says which

if self.ui.cooldown("hit", 300):    # True, and locks out for 300 ms
    self.bounce(a, b)

self.ui.now()                       # seconds since the app started
self.ui.tween(0, 360, 1000, lambda v: setattr(self, "angle", v))
```

These run on **app time**: they pause while your app is in the
background, the way `frame` does, and they die when it quits. A repeat
that comes due late fires once and carries on; it never fires a
backlog.

- **Time things with `self.ui.now()`, not `time.time()`.** On the
  hardware, floats are single precision, and `time.time() + 9.4` is
  rounded to `time.time()` itself. That works on a laptop and fires
  every frame on the board. `now()` counts from your app's start, so the
  numbers stay small.
- **A timer callback may destroy nodes.** A touch handler must not (it
  runs while surfer is walking those nodes), so `self.ui.soon(fn)` from
  a touch handler is the way to act on a tap.
- **Capture loop variables** with a default argument
  (`lambda m=mark: m.destroy()`) or pass them as arguments, or every
  callback sees the last one.

For a timer that keeps running while your app is hidden, use
[`task.after`](#slow-work-tasks). For music, use the
[sequencer](#sound).

---

## Alerts, file dialogs and text fields

### Telling the user something

```python
ui.alert("Saved.")                  # over everything; a tap dismisses it
ui.alert("Delete it?", ok="Sure")   # ...with your own button label
ui.alert_open()                     # is one up?
ui.dismiss_alert()
```

One at a time: a second alert replaces the first. Starting a thirteenth
app puts one up rather than doing nothing.

### Asking for a file

`ui.pick()` is the machine's file dialog. Use it rather than building
your own.

```python
ui.pick(self.load, title="Open a picture", ok="Open", exts=(".png",))
ui.pick(self.save_into, title="Save where?", ok="Save here",
        exts=(), dirs=True)
```

- `on_ok(path)` gets one argument, an absolute path, a moment after the
  button is pressed. Cancel calls nothing.
- **A tap selects, the button commits.** A folder opens on a tap.
- `exts=None` accepts any file, a tuple accepts those extensions, and
  `exts=()` accepts no files (and lists none). `dirs=True` makes the
  folder you are in a valid answer.
- Files that don't match are shown but can't be picked. Dot-files are
  hidden.
- `..` stops at your user directory; `floor="/"` lifts that, `start=`
  picks where it opens.
- `ui.pick_open()` / `ui.dismiss_pick()`.

### Text fields, and Tab between them

A `surfer.textinput` has no keyboard of its own: something has to feed it
`surfer.keys()` every frame, or it shows a cursor and accepts nothing.
`ui.Fields` does that for a set of fields, with Tab and shift+Tab moving
between them:

```python
ON, OFF = surfer.rgb(70, 76, 96), surfer.rgb(40, 44, 56)

def build(self):
    self.ring = ui.Fields(on=ON, off=OFF)       # plate colours: focused, not
    for i, label in enumerate(("name", "email")):
        plate = surfer.rect(40, 40 + i * 50, 300, 36, OFF)
        ti = surfer.textinput(48, 48 + i * 50, 284)
        self.ui.add(plate)
        self.ui.add(ti)
        self.ring.add(ti, plate=plate, on_enter=self.save if i else None)

def frame(self):
    for k in surfer.keys():
        if not self.ring.key(k):
            ...                                   # keys the fields didn't want
    return True
```

Order is top to bottom, then left to right. Enter calls `on_enter` if
the field has one, and otherwise moves to the next field. `live=` takes
a function saying whether the field is showing (a field on a hidden tab
should not get the keys).

---

## Saving an app's data

One file per app under `data/` in your user directory, holding a Python
literal you can open in the editor.

```python
self.ui.save_data({"cc": [1, 2, 3], "on": True})   # True if it saved
d = self.ui.load_data({})                          # the default when nothing is saved
```

```python
import appdata
appdata.save("myapp", obj)      # the same, without a screen
appdata.load("myapp", default)
appdata.forget("myapp")         # delete it
appdata.apps()                  # every app with something saved
appdata.path("myapp")           # the file's absolute path
appdata.saveable(obj)           # would it save?
```

- **Only what `repr` round-trips can be saved:** dicts, lists, tuples,
  strings, numbers, bools and None. `save` refuses anything else (and
  prints why) rather than writing a file that fails to load next time.
- **It is filed under the app, not the task-bar name**, so a second
  editor (`edit 2`) shares the editor's saved data.

This is not `prefs`, which holds the machine's own settings.

---

## Shared data: the TULIP WORLD kv store

`save_data` is this machine's drawer. The kv store is your app's shelf
on TULIP WORLD: a high-score table every player of your game reads and
writes.

```python
import ui

class Brick(ui.App):
    def build(self):
        self.scores = {}
        self.player = ui.world_user()        # the signed-in name, or ""
        self.ui.kv_get("high_scores", done=self.got_scores)

    def got_scores(self, value, err):
        # value: what was last set, or None. err: None, or a sentence
        # ("not connected" when offline)
        self.scores = value or {}

    def game_over(self, score):
        if not self.player:
            return                            # offer ui.world_login() instead
        self.scores[self.player] = max(score, self.scores.get(self.player, 0))
        self.ui.kv_set("high_scores", self.scores)
```

- **Nothing blocks.** Both calls return at once and answer in `done` a
  moment later. Offline, the answer is immediate: `err` is
  `"not connected"`. Carry on without the scores; it is not a crash.
- **Values are JSON**: dicts, lists, strings, numbers, bools, None. Up
  to 16 KB a value and 64 keys an app. A key is 1 to 64 letters,
  digits or `_-.`.
- **Writes are limited to 240 an hour**, so save at game over, not
  every frame.
- **Reading is open; writing needs a signed-in machine** (`kv_set`
  answers `"not signed in"`). That is the moment for *"Log in to save
  your high score?"* with a button that calls `ui.world_login()`, which
  opens settings on its World tab. It is safe to call from the button's
  own callback.
- **High scores are a convention every game should follow:** the key is
  `"high_scores"` and the value is a dict of player name to that
  player's best score, `{"douglas": 4200, "brian": 3100}`. TULIP
  WORLD's games tab lists every table in that shape. The top five are
  `sorted(self.scores.items(), key=lambda kv: -kv[1])[:5]`.

```python
ui.world_user()                        # the signed-in name, or ""
ui.world_login()                       # settings, open on the World tab
ui.open_settings("world")              # ...or any tab by name
ui.world_scores("plop_splat", done)    # ANOTHER app's high_scores table, read-only
```

---

## An app's pictures and icon

An app with pictures is a **folder**: `main.py` and its PNGs beside it.

```
myapp/
  main.py
  ship.png
  walker.png
  icon.png        <- the app's own icon: 32x32, with alpha
```

```python
import art

self.ui.add(art.node("ship.png", 100, 80))     # a sprite
self.ui.add(art.node("walker.png", 40, 200))   # ...and this one animates
```

**One call, and the file decides what it is.** `art.node()` reads the
PNG's own `Animation` chunk and gives you a playing `surfer.filmstrip`
when there is one, and a plain `surfer.sprite` when there isn't. Save
an animation from `pixie` (or atlas, from the Kenney library) and it
carries that chunk.

```python
art.image("ship.png")      # the surfer Image, decoded once and cached
art.frames("walker.png")   # 5, or 1 for an ordinary picture
art.load("ship.png")       # the raw bytes
art.forget("ship.png")     # free one (remove its nodes first); art.forget() frees all
```

A plain sprite sheet with no Animation chunk (what Piskel and most
editors export) plays when you say how to cut it:

```python
guy = art.image_anim("sheet.png", 24, 24, fps=12)   # 24x24 frames, left to right
```

Give a frame height smaller than the image and a grid sheet plays row by
row. Or open it in `pixie`, press `Cels`, and save: after that
`art.node()` is enough.

Pictures are found in the app's folder, then the current directory, then
`sys.path`. They stay in memory for the session (a PNG changed on disk is
reloaded the next time the app starts).

Atlas saves pictures under their five-letter asset id (`NM4KP.png`), so
you can always find the original again. Give it a readable name in your
code: `SHIP = "NM4KP.png"`.

### The icon

The 32x32 picture in the launcher, on the task bar and on TULIP WORLD
is `myapp/icon.png`. There is no other place for it, so a single loose
`myapp.py` has no icon. Give it an alpha channel: the task bar is light
grey, and a square picture reads as a sticker. Other sizes are scaled
to 32 pixels wide.

```python
import appicon
appicon.have("solitaire")                 # is there one?
n = appicon.node("solitaire", 8, 8)       # a sprite, or None
n = appicon.node("nosuch", 8, 8, default=True)   # ...or the generic folder
```

---

## Drawing

surfer keeps a tree of **nodes**. You make nodes, add them to a parent,
and the compositor repaints only what changed. There is no "draw this
now": moving a node is setting its position.

```python
import surfer

surfer.rgb(r, g, b)                 # a colour

g  = surfer.group(x, y)             # positions its children; draws nothing
g.set_clip(w, h)                    # ...now it clips, and can be tapped
r  = surfer.rect(x, y, w, h, color) # a solid rectangle
s  = surfer.sprite(img, x, y)       # an image
l  = surfer.label("text", x, y, color, font)
tg = surfer.textgrid(cols, rows, fg, bg, font)
sv = surfer.scrollview(x, y, w, h)  # drag and flick, with momentum
ly = surfer.layer(img, x, y, view_w)    # a scrolling window onto a wide image
film = surfer.filmstrip(img, frame_w, frame_h, x, y)   # an animation
```

Every node:

```python
n.x_pos, n.y_pos          # position relative to the parent: integers
n.w, n.h                  # size, read only (a node can't be resized)
n.hidden = True           # write only; remember what you hid
n.add(child)
n.detach()                # out of the tree, still alive
n.destroy()
n.damage()                # repaint it (after you drew into its image, say)
n.hits(other)             # do they overlap where the pixels are drawn?
n.on_touch = fn           # fn(phase, x, y), screen coordinates
n.on_finger = fn          # fn(phase, x, y, id): the same, per finger
n.set_color(c)            # rects only: silently ignored on anything else
n.set_text("...")         # labels
```

A **scrollview** scrolls whatever you add to it, by drag, flick or wheel:

```python
sv = surfer.scrollview(20, 20, 300, 400)
self.ui.add(sv)
for i in range(50):
    sv.add(surfer.label("row %d" % i, 0, i * 40, INK, ui.FONT_MID))
sv.scroll_to(0, 200)
sv.scroll_offset()        # (x, y)
sv.fast_scroll(True)      # cheaper scrolling, when nothing is drawn on top of it
```

`hits()` is collision detection. It compares the two nodes' boxes and
then, for sprites and filmstrips, the pixels: transparent corners don't
collide. It works in screen coordinates and a hidden node never hits.
Use it rather than your own rectangle arithmetic. See
[Hitboxes](#hitboxes) for boxes of your own.

Rules that account for most surprises:

- **A tap goes to the topmost node and walks up its parents.** A
  handler on a full-screen rect behind some cards never fires: the rect
  is their sibling, not their ancestor. Put the handler on a group that
  contains them.
- **A row you can tap is a group with the handler on the group**,
  sized with `set_clip`. A handler on a background rect with labels on
  top leaves the labels dead.
- **A label's colour is fixed when it is made.** `set_color` does
  nothing to a label. If a colour has to change, use a rect.
- **A rect is always opaque.** For a translucent rectangle, draw it into
  an image ([next section](#images-and-shapes)).
- **Positions are integers.** `n.x_pos = 3.7` raises `TypeError`, and
  so does `n.x_pos += 0.5`. Keep a float in your own state and write
  `int()` of it.
- **Nodes you can't resize or read back**: show and hide several
  instead, and remember what is up.

---

## Images and shapes

A **node** is something in the scene. **Drawing into an image** writes
pixels into a buffer, once, and a sprite shows the image. Transparency
lives in images: a translucent rectangle is drawn into an image with
alpha and shown on a sprite.

```python
img = surfer.image_new(48, 48, True)          # True: ARGB, with alpha
img.poly([(0, 0), (48, 0), (48, 48), (0, 48)],
         (surfer.rgb(0, 0, 255), 140))        # a (colour, alpha) paint
box = surfer.sprite(img, x, y)
self.ui.add(box)
self.ui.own(img)                              # freed when the app quits
```

(Use alpha 128 or more if the box also collides: `hits()` ignores pixels
below that.)

Make an image once and draw into it once. Don't draw into images every
frame.

```python
img = surfer.image(png_bytes)            # decode a PNG
img = surfer.image(png_bytes, True)      # ...as an A8 tintable mask
img = surfer.image_new(w, h)             # blank, opaque RGB565 (starts black)
img = surfer.image_new(w, h, True)       # blank ARGB (starts transparent)
img = surfer.image_new(w, h, surfer.A8)  # blank mask
img.w, img.h
img.destroy()
surfer.image_scale(dst, src)             # scale src to fill dst (hardware on the device)
```

`image()` decodes PNG bytes; `image_new()` makes a blank image. Mixing
them up gives a confusing TypeError.

**An image is not freed when Python forgets it.** `self.ui.own(img)`
frees it after your nodes when the app quits (it returns the image, so
`sky = self.ui.own(surfer.image_new(W, H))` works). To free one sooner,
destroy the sprites showing it first, then the image; the other order
draws from freed memory.

### Drawing into an image

The shape calls take a **paint**: a colour, a `(colour, alpha)` pair
with alpha 0..255, or a two-stop gradient
`((x0, y0, c0[, a0]), (x1, y1, c1[, a1]))`. They are anti-aliased and
blend over what is there. **All arguments are positional**; `width=`
as a keyword raises.

```python
img.fill(color)                            # the whole image, opaque
img.fill(color, x, y, w, h)                # one rectangle of it, opaque
img.poly([(x, y), ...], paint)             # filled polygon
img.line(x0, y0, x1, y1, paint[, width])   # width defaults to 1
img.lines([(x, y), ...], paint[, width])   # a polyline
img.circle(cx, cy, r, paint[, width])      # no width, or 0: filled
img.ellipse(cx, cy, rx, ry, paint[, width])
img.bezier([(x0, y0), (x1, y1), (x2, y2)[, (x3, y3)]], paint[, width])   # width defaults to 2
img.blit(src, x, y[, rot])                 # paste src with its alpha; rot in quarter turns
```

`fill` overwrites pixels without blending. There is no `img.rect`: use
`fill` for an opaque one and `poly` for anything else. A colour is
always `surfer.rgb(r, g, b)`; `rgb` takes three arguments, not four.

### Sprites

```python
sp = surfer.sprite(img, x, y)
sp.set_src(x, y, w, h)     # show one cell of an image (a sprite sheet)
sp.scale = 2.0             # 1/16 .. 16; whole numbers stay crisp
sp.rot = 90                # quarter turns only; anything else raises
sp.mirror_x = True
sp.mirror_y = True
sp.set_image(other_img)    # shows all of it: call set_src again after this
```

`scale`, `rot` and the mirrors are for sprites and filmstrips; setting
them on anything else raises.

**An A8 image is a silhouette you colour with `tint`.** One mask can be
any colour, and changing it costs nothing:

```python
mask = surfer.image(png_bytes, True)
mask.tint = surfer.rgb(255, 0, 0)    # the IMAGE's colour: every sprite showing it changes
sp.damage()
```

### Filmstrips

```python
film = surfer.filmstrip(img, 48, 36, x, y)   # frames left to right (and row by row)
film.play(10)                # 10 frames a second; play() uses film.fps
film.stop()
film.playing
film.frame = 3               # show one frame
film.fps = 0                 # 0: you step .frame yourself
```

### Your own pixels

An image supports the buffer protocol, for code that computes pixels
(an emulator, a video decoder):

```python
mv = memoryview(img)       # img.stride bytes a row; img.format is 0 RGB565, 1 ARGB, 2 A8
...                        # write pixels
img.flush()                # publish them (needed on the device)
sp.damage()                # and repaint the sprite showing it
```

---

## 3D models

![lowpoly](img/lowpoly.png)

Tulip can load a low-poly `.glb` model and draw it into an image, shaded,
at any angle. Put `coin.glb` in your app's folder (atlas's `3d` search
saves them there) and:

```python
import art

def build(self):
    self.coin = art.mesh("coin.glb")                        # loaded once and cached
    self.img = self.ui.own(surfer.image_new(96, 96, True))  # with alpha
    self.clear = bytes(len(memoryview(self.img)))
    self.spr = surfer.sprite(self.img, 100, 100)
    self.spr.scale = 2.0
    self.ui.add(self.spr)
    self.spin = 0

def frame(self):
    self.spin += 3
    memoryview(self.img)[:] = self.clear                    # back to transparent
    self.coin.render(self.img, 20, self.spin, 0, 44)
    self.img.flush()
    self.spr.damage()
    return True
```

- `mesh.render(img, rx, ry, rz, size[, cx, cy[, cull]])`: the three
  rotations in degrees (`rx` tilts, `ry` spins, `rz` rolls), then the
  model's radius in pixels. It is centred in the image unless you give
  `cx, cy`. `cull=True` skips back faces, which is faster for a closed
  model.
- **Render small and scale the sprite.** The cost is in the pixels you
  render; the scaling is done by the hardware.
- If the model only needs to turn now and then, render it only then.
- `art.mesh("thing.glb", textured=True)` keeps a painted model's texture
  sharp. It is slower, and makes no difference to flat-coloured models.
- `art.mesh("car.glb", palette={...})` repaints a model's colours.
- `surfer.mesh(glb_bytes)` is the same without the folder and the cache.

`apps/lowpoly.py` and `apps/isostage.py` are worked examples.

---

## Opacity, fades and tweens

```python
sp.opacity = 0.4           # 0.0 gone .. 1.0 solid
sp.fade_out(300)           # over 300 ms
sp.fade_in(300)
sp.fade_to(0.4, 200)
sp.fade_cancel()
sp.fading                  # is a fade running?
```

Sprites, filmstrips, layers and labels have opacity. **A group, a rect
and a textgrid don't**, and fading one raises: fade the children
instead. Opacity is only visual; taps and `hits()` ignore it.

Four properties can **tween**: `x_pos`, `y_pos`, `scale` and `opacity`.

```python
sp.tween("x_pos", 300, 1000, ease="out")   # to 300 over a second
sp.tween("scale", 2.0, 400, ease="in_out")
sp.tween("y_pos", 40, 600, start=200)      # start= sets where it begins
sp.tween_cancel("x_pos")                   # or tween_cancel() for all
sp.tweening("x_pos")                       # or tweening() for any
```

The property name is a string. `ms` defaults to 250; `ease` is
`"linear"` (the default), `"in"`, `"out"` or `"in_out"`. Several tweens
can run on one node at once, and setting a property yourself cancels
only that property's tween. Tweens run in C, so they keep going while
your app is in the background.

For a value that isn't a node property (an angle, a volume), use the
app's own tween: `self.ui.tween(start, end, ms, fn)`.

---

## Hitboxes

A sprite or filmstrip can carry its own collision boxes, and they follow
the sprite's scale, mirror and rotation.

```python
kitty = art.node("kitty.png", 0, 0)
self.ui.add(kitty)
head = kitty.hitboxes.add(0, 8, 8, 8)    # x, y, w, h in the unrotated picture
back = kitty.hitboxes.add(-16, 8, 8, 8)  # boxes may reach outside the picture
len(kitty.hitboxes)                      # 2
kitty.hitboxes[0].x = 4                  # edit in place
head.visible = True                      # draw its outline (add the sprite first)
head.visible_color = surfer.rgb(0, 255, 0)
back.remove()                            # later boxes shift down
kitty.hitboxes.clear()

which = kitty.hits(food)                 # a tuple of box indices: (0,)
if kitty.hits(food): ...                 # an empty tuple is False
```

- While a node has hitboxes they **are** its collision shape. The other
  node's pixels still count.
- `hits()` returns a tuple of this node's box indices (`item.index`)
  when it has boxes, and True/False when it doesn't.
- At most 32 boxes a node.
- **A PNG can carry them.** Draw them in pixie's Hitboxes tab and save;
  `art.node()` applies them. From code: `anim.tag_hitboxes(data, [(x, y,
  w, h), ...])` and `anim.hitboxes(data)`.
- The outlines are drawn in the sprite's parent, so add the sprite
  before turning them on. They follow moves you make from Python, but
  not a tween.

A clipped group with no picture also collides as its box, which is handy
for an invisible trigger zone.

---

## Fonts and text

Tulip ships no font files; every face is built into surfer and named.
The house faces are **the user's choice** (in settings), so always use
the `ui` names rather than the strings:

```python
ui.FONT_SMALL   # default "ui12"  (Roboto)
ui.FONT_MID     # default "ui16"
ui.FONT_BIG     # default "ui28"
ui.FONT_MONO    # default "mono16" (DejaVu Sans Mono): the console and the editor

surfer.fonts()          # every face
surfer.fonts(True)      # ...the monospace ones
f = surfer.font("mono16")
f.cell_w, f.cell_h      # a mono face's cell: lay a grid out FROM this
f.codepoints()          # every character it has
```

![fontshow](img/fontshow.png)

**Centre a label by measuring it.** A label knows its width once made:
`x = cx - n.w // 2`. Or give it a width to wrap in and an alignment:

```python
n = surfer.label("a longer piece of text", x, y, INK, ui.FONT_SMALL)
n.set_wrap(200)                        # wrap at 200 pixels
n.set_align(surfer.ALIGN_CENTER)       # or ALIGN_LEFT, ALIGN_RIGHT
```

**Big chunky text is a baked image, not a bigger label.** A label can't
scale, but text can be baked into an image and shown on a sprite, and a
sprite scales:

```python
img = surfer.text_image("GAME OVER", surfer.rgb(255, 60, 60), ui.FONT_BIG)
sp = surfer.sprite(img, 200, 180)
sp.scale = 4.0
self.ui.add(sp)
self.ui.own(img)
```

`text_image(text, color, font, wrap_w)` draws exactly what a label
would, wrapped at `wrap_w` pixels if you give it.

A **textgrid** is a grid of character cells; the console and the editor
are both one. It needs a monospace face.

```python
tg = surfer.textgrid(cols, rows, fg, bg, ui.FONT_MONO)
tg.set_row(row, "a whole line")
tg.set_cell(col, row, "x", fg, bg)
tg.set_cells(col, row, "a run", fg, bg)   # one call for a run of cells
tg.set_colors(fg, bg)
tg.grid_scroll(rows)
tg.scrollback(10)          # keep 10 screens of history
tg.view(), tg.history()
```

**Emoji are characters.** `surfer.emoji("fire")` gives you the
character, so it goes in any label or textgrid:

```python
surfer.label("build " + surfer.emoji("check"), 10, 10, INK, ui.FONT_MID)
surfer.emoji()             # every name
```

An emoji takes two cells in a textgrid. `set_row` allows for that;
`set_cells` does not. `fontshow`'s third tab shows the whole set.

---

## Widgets

Controls report through `.callback` and hold their state in `.value`.
**Setting `.value` from code does not call the callback.**

![widgets](img/widgets.png)

```python
b  = surfer.button(x, y, w, h, "label")      # callback(True) on release
c  = surfer.checkbox(x, y)                   # value: bool
sl = surfer.slider(x, y, w, h)               # value: 0..1
kn = surfer.knob(x, y, size=64)              # value: 0..1; 40px if size < 52, else 64px
dd = surfer.dropdown(x, y, w, ["a", "b"])    # value: the index
se = surfer.selector(x, y, n)                # a knob with n positions; value: the index
cp = surfer.colorpicker(x, y, size)          # value: a colour
ld = surfer.led(x, y, color)                 # value: True/False or brightness 0..1; no callback
sb = surfer.scrollbar(x, y, length, vertical=True)
sb.set_range(total, visible, pos)            # needed before it does anything
ti = surfer.textinput(x, y, w, color, font)  # one line of text (below)

w.callback = fn            # fn(value)
w.value = 0.5
w.color = surfer.rgb(...)  # knob, selector, slider cap, led, tabs
w.node                     # the node underneath: w.node.hidden = True
b.label = "new"            # relabel a button
kn.on_tap = fn             # a tap (not a drag) on a knob: fn(where 0..1)
self.ui.add(w)             # widgets go on screen like nodes
```

**A slider's shape is its orientation**: wider than tall is horizontal,
taller than wide is vertical. A slider thinner than 30 pixels gets
compact art.

**The size you give is the touch area.** Keep controls at least about
46 pixels (7 mm) across. The desktop window is coarser than the
hardware panel, so a control that is easy to click with a mouse can be
too small for a finger.

A **textinput** draws the text and cursor and nothing else, so a field
is usually a rect with one on top. It has no keyboard of its own: feed
it keys every frame (or use [`ui.Fields`](#text-fields-and-tab-between-them)):

```python
ti.text, ti.caret          # both settable
ti.focus(True)
ti.mask = "*"              # a password field; None shows the text again
for k in surfer.keys():
    if not ti.key(k):      # False if it didn't use the key
        ...                # Enter and hotkeys fall through to you
```

For a paragraph, **`surfer.textarea`** is the multiline version:

```python
box = surfer.textarea(x, y, w, 5, INK, ui.FONT_SMALL)   # 5 lines tall
box.text = "hello\nthere"
box.rows                   # lines it shows
box.lines                  # lines the text takes, wrapped
box.scroll_y               # settable
```

It wraps on words. Enter inserts a new line (in a one-line textinput,
`key()` returns False for Enter so your app can treat it as submit).
Taps place the cursor and drags select.

### Radio: one of N

```python
r = surfer.radio(x, y, ("Automatically", "When scrolling", "Always"))
row = surfer.radio(x, y, ("AMY out", "Audio in"), False)   # a row
r.value = 1
r.callback = lambda i: print("chose", i)
row.node.w                 # a row is as wide as its labels
```

### Tabs

```python
t = surfer.tabs(x, y, w, h, ("Fonts", "Colours", "Synth"), 40,   # 40: the strip's height
                PAGE_BG, DARKER)     # the current tab's colour, and the others'
self.ui.add(t)
page = t.page(0)                # a group to fill; the widget hides the others
page.add(surfer.label("hello", 20, 20, INK))
t.value = 2
t.callback = lambda i: print("page", i)
t.set_label(0, "Faces")
t.set_face(1, c)                # one tab's own colours
t.set_dim(1, c)
```

`h` includes the tab strip. **Give the tab your page's background
colour**, so the current tab and its page read as one piece. Never set
`hidden` on the pages yourself. Two more optional arguments set the
label colours, for light tab colours: `tabs(x, y, w, h, labels, tab_h,
face, dim, text, text_active)`.

`surfer.widget_font()` names the face buttons, dropdowns, tabs and radios
draw with. Tulip sets it to `ui.FONT_SMALL`; it applies to widgets made
after the call.

---

## Input

**Input goes to the app on screen.** Every app reads the same queue.

```python
for kind, text, shift, ctrl in surfer.keys():
    if kind == surfer.KEY_TEXT:
        print(text)                   # a character; Tab is "\t"
    elif kind == surfer.KEY_LEFT:
        ...
# KEY_TEXT LEFT RIGHT UP DOWN PGUP PGDN HOME END BACKSPACE DELETE ENTER ESC

surfer.keys_held()          # ((kind, text), ...): keys down right now, for games
surfer.wheel()              # [(x, y, dx, dy), ...]: scroll-wheel moves nothing else used
surfer.has_touch()
surfer.touches()            # ((id, x, y), ...): every finger, ids stable while held
```

Always unpack all four: `kind, text, shift, ctrl`.

**ctrl+letter arrives as its control character** in a `KEY_TEXT`
(`^S` is `"\x13"`), with `ctrl` False. The exceptions: `^C` is the
interrupt and never arrives, `^A`/`^E` arrive as `KEY_HOME`/`KEY_END`,
and Tulip keeps `^Q` and ctrl+Tab for itself. The `ctrl` flag is for
keys with no control character: ctrl+arrows, ctrl+Home/End,
ctrl+PgUp/PgDn, ctrl+Delete.

**Touch** reaches widgets and node handlers one finger at a time:

```python
def on_touch(phase, x, y):          # screen coordinates
    if phase == surfer.TOUCH_DOWN:
        ...
    # TOUCH_MOVE, TOUCH_UP
node.on_touch = on_touch
```

Widgets are multitouch: three fingers on three sliders are three
separate drags. For several fingers on one node of your own, set
`on_finger`, which is the same callback with the finger's id on the end:

```python
def on_finger(phase, x, y, id):     # id stays the same from DOWN to UP
    ...
node.on_finger = on_finger
```

Each finger that lands on the node is followed until it lifts. A node can
have both callbacks; `on_touch` hears the same events without the id.
`surfer.touches()` is still there for reading every finger on the screen
each frame.

**Gamepads** (USB, the i2c Qw/ST Pad) and the keyboard share four pad
slots, so one read serves both:

![padtest](img/padtest.png)

```python
p = surfer.pad(0)                    # 0..3
p.up, p.down, p.left, p.right        # d-pad
p.a, p.b, p.x, p.y, p.l, p.r, p.start, p.select
p.lx, p.ly, p.rx, p.ry               # sticks, -1..1
p.dpad, p.buttons                    # as bitmasks: surfer.DPAD_UP, surfer.BTN_A, ...
surfer.pad_keys(0)                   # which slot the keyboard drives; -1 for none
```

The keyboard's pad map: arrows or WASD are the d-pad, space or Z is A,
X is B, C is X, V is Y, Q and E are L and R. Nothing maps START or
SELECT.

**A mouse is a finger.** On the desktop and the web, and with a USB or
Bluetooth mouse on the hardware, a click is a tap and a drag is a drag.

`ui.PadCursor()` turns a d-pad into arrow keys, for a text app a
controller should be able to drive:

```python
cur = ui.PadCursor()
for k in cur.poll():                 # tuples shaped like surfer.keys()
    ...
```

On the web, touch devices get an on-screen d-pad and buttons that drive
pad 0.

---

## Sound

AMY is the synth, and its numbers (synths, oscillators, sequencer slots)
are shared by the whole machine. Several apps can be alive at once, so
`synth.py` hands the numbers out; an app never writes one down.

![gamma9001](img/gamma9001.png)

The whole pattern:

```python
import synth
import ui

snd = synth.Group("myapp")               # this app's sounds, on its own mixer bus


class Myapp(ui.App):
    def build(self):
        self.lead = snd.Synth(polyphony=4, patch=1)   # a Juno patch

    def frame(self):
        for kind, text, shift, ctrl in surfer.keys():
            if kind == surfer.KEY_TEXT and text == "a":
                self.lead.send(note=60, vel=1)
        return True

    def activate(self):   snd.unmute()
    def deactivate(self): snd.mute()
    def closing(self):    snd.release()
```

Those three hooks are all the bookkeeping: `mute` silences the app and
remembers what it was doing, `unmute` puts it back, `release` gives the
numbers back. (What you forget to release is swept up when the app
quits anyway.)

### What a Group can hold

```python
bass  = snd.Synth(polyphony=2, patch=1)    # an instrument: a Juno (0-127) or DX7 (128-255) patch
drums = snd.DrumSynth(kit=0)               # a drum kit: the note picks the drum
clap  = snd.DrumHitSynth("TR-808 Clap")    # one sample, played with hit()
oscs  = snd.Oscs(7)                        # raw oscillators
song  = snd.Seq(64)                        # sequencer slots
tk    = snd.Ticks(schedule, ahead=48)      # a callback that decides what to play next

bass.send(note=60, vel=1)                  # ...and any other AMY keyword
bass.send(note=60, vel=0)                  # note off
bass.all_off()
bass.set_level(0.8)

drums.send(note=36, vel=1)                 # the kick
drums.set_kit(1)

clap.hit()                                 # at the sample's own pitch
clap.hit(vel=0.8, pan=-0.4, pitch=-5)      # pitch in semitones
clap.set_sample("909CLAP")

oscs.send(0, wave=synth.amy.NOISE, freq=200)
oscs.off(0)

snd.volume(0.6)                            # this app's level in the mix
snd.fx(echo=[0.4, 300, 500, 0.5])          # this app's own effects (all of them below)
snd.fade(2000, to=0.0)                     # a volume ramp
```

`synth.drum_hits()` lists the 155 samples `DrumHitSynth` can play (by
name or preset number); `synth.drum_hit_banks()` and
`synth.drum_hit_info(which)` describe them.

**A kit or a sample?** In a kit (`DrumSynth`) the note picks the drum,
which is right for a keyboard or a MIDI file. A drum machine with a
track per sound wants `DrumHitSynth`: the channel picks the sound and
the note is its pitch.

### Making a sound of your own

When no patch is right, build the sound from AMY's oscillators. A
plucked string takes one:

```python
amy = synth.amy                            # AMY's names: amy.KS, amy.SAW_DOWN...

string = snd.Synth(polyphony=4, patch_string=synth.patch(
    dict(osc=0, wave=amy.KS, feedback=0.996)))
string.send(note=57, vel=1)
```

`snd.Synth` with a `patch_string` gives you voices to play by note.
`snd.Oscs(n)` takes the same keywords and gives you `n` separate
oscillators, for when each has its own settings (its own pan, say).

**`wave`** is the kind of oscillator:

| | |
|---|---|
| `amy.SINE`, `TRIANGLE`, `SAW_DOWN`, `SAW_UP` | the plain shapes |
| `amy.PULSE` | a square; `duty=0.5` is its width |
| `amy.NOISE` | wind, hats, explosions |
| `amy.KS` | a plucked string. `feedback` is how long it rings (0.9 is a thud, 0.996 a guitar), and `duty` moves the pick: 0.5 is plain, 0.4 near the bridge, 0 the middle of the string. Its lowest note is 33 |
| `amy.AUDIO_IN0`, `AUDIO_IN1` | the audio input, left and right |
| `amy.CUSTOM` | [one you wrote in C](#c-on-the-machine) |

**`bp0`** is the volume envelope: pairs of *milliseconds, level*, one
after another, each time counted from the point before. The last pair is
the release, after the note off.

```python
bp0="0,1,150,0,10,0"           # instantly loud, gone in 150 ms: needs no note off
bp0="500,1,2000,0.4,600,0"     # half a second in, settling to 0.4, 600 ms out
```

**A filter** is `filter_type`, `filter_freq` in Hz and `resonance` (0.7 is
none, up to 16). The types are `amy.FILTER_LPF`, `FILTER_LPF24` (steeper),
`FILTER_BPF`, `FILTER_HPF`, `FILTER_NOTCH` and `FILTER_PHASER`. To make the
filter move with each note, give a dict and a second envelope, `bp1`,
which adds **octaves**:

```python
bass = snd.Synth(polyphony=1, patch_string=synth.patch(
    dict(osc=0, wave=amy.SAW_DOWN, bp0="4,1,500,0.35,300,0",
         filter_type=amy.FILTER_LPF24, resonance=1.5,
         filter_freq={"const": 180, "eg1": 3},     # opens 3 octaves, then closes
         bp1="0,1,350,0,0,0")))
```

`pan` runs from 0 (left) to 1 (right). `freq`, `amp`, `pan` and `duty` take
the same kind of dict as `filter_freq`.

**Effects** go on the whole Group, each as a list. Leave values off the
end to keep the defaults, and send a level of 0 to turn one off:

```python
snd.fx(echo=[0.4, 300, 500, 0.5, 0])    # level, delay ms, longest delay ms, feedback, tone
                                        #   tone: -1 thin, 0 as it is, 1 dark
snd.fx(reverb=[0.5, 0.85, 0.5, 3000])   # level, liveness, damping, crossover Hz
snd.fx(chorus=[1, 512, 0.5, 0.5])       # level, longest delay in samples, speed Hz, depth
snd.fx(eq=[3, 0, -3])                   # dB at 800, 2500 and 7000 Hz, -15 to 15
```

One Group is one set of effects. To echo the strings and not the bass, use
two Groups.

A complete example is [`docs/strings.py`](strings.py): twelve strings to
strum, over a bass and chords the sequencer plays. Put it in your user
directory and type `run("strings")`. AMY can do a lot more, FM and
sampling included: [its reference](https://github.com/shorepine/amy/blob/main/docs/api.md)
lists every keyword, and [its synthesis guide](https://github.com/shorepine/amy/blob/main/docs/synth.md)
explains them.

### Playing in time

The sequencer runs in C, and keeps
playing while your app is in the background.

```python
start = synth.downbeat()                   # the next bar line everybody shares
song.set(0, tick=start, period=192, synth=drums.number, note=36, vel=1)   # a kick every bar
song.set_many(1, [dict(synth=bass.number, note=60, vel=1),               # one slot, a chord
                  dict(synth=bass.number, note=64, vel=1)],
              tick=start + 96, period=192)
song.clear(0)
song.clear_all()

synth.tempo()              # the shared tempo: READ it and use it
synth.tempo(120)           # only a tempo control should set it
synth.seq_tick()           # the sequencer's clock: 48 ticks a quarter note
synth.ticks_ms()
```

- **Don't stop when you switch away**, if you are a music app: a drum
  machine and a bass line in two apps play together, in sync. Games and
  instruments do stop (`mute` in `deactivate`).
- **Never send `sequencer_run=0`.** It stops every app's music. Mute
  your own `Seq`.
- **The tempo is shared.** Read `synth.tempo()` and follow it, or have
  [a sequencer of your own](#the-common-sequencer-or-one-of-your-own).
- **Slots are the scarce thing.** One slot can play several messages at
  once (`set_many`), so a chord costs one slot, not three.

#### The common sequencer, or one of your own

Everything above is on the **common sequencer**, which every Group plays on
unless it says otherwise. It is what a music app wants: apps that share it
are in time with each other.

Give a Group a tempo and it has **a sequencer of its own**, which plays at
that tempo whatever the common one does, and changes nobody else's. Use it
for music that belongs to one app, such as a game's song:

```python
snd  = synth.Group("mygame", bpm=132)
song = snd.Seq(64)                    # on it, and so are Ticks and fade()
song.set(0, tick=0, period=192, synth=drums.number, note=36, vel=1)

snd.sequencer.tempo()                 # 132
snd.sequencer.tempo(140)              # yours to change
snd.sequencer.tick()                  # where it is
snd.sequencer.soon()                  # the soonest tick that plays on time
snd.sequencer.downbeat()              # its bar line
snd.sequencer.ms_ticks(45)            # milliseconds in its ticks
```

`snd.sequencer` is always the one a Group plays on. With no `bpm=` it is
`synth.common`, and `synth.tempo()`, `seq_tick()`, `soon()`, `downbeat()`
and `ms_ticks()` are that one's. Use `snd.sequencer` for anything on your
own: their ticks are different numbers.

- A second Group can join the first one's: `synth.Group("mygame bass",
  sequencer=snd.sequencer)`.
- `ticks=` in a `send()` is on the common one. A fourth number puts it on
  another: `ticks=[tick, period, tag, snd.sequencer.number]`.
- `synth.sequencer_of("parallax")` is the one an app is playing from now, or
  `None` if it is stopped or plays some other way.

### A sound effect

A coin, a laser, a door: a `Synth` subclass with a `play()`.

```python
snd = synth.Group("coingame")


class Coin(synth.Synth):
    def __init__(self, tag=None):
        super().__init__(polyphony=1, tag=tag or snd.name,
                         patch_string=synth.patch(
                             dict(osc=0, wave=synth.amy.PULSE),
                             dict(osc=0, bp0="0,1,40,0.6,90,0")))

    def play(self, vel=0.6, gap_ms=45, tail_ms=170):
        t = synth.soon()                          # read the clock once
        gap, tail = synth.ms_ticks(gap_ms), synth.ms_ticks(tail_ms)
        self.send(note=83, vel=vel, ticks=t)
        self.send(note=83, vel=0,   ticks=t + gap)
        self.send(note=88, vel=vel, ticks=t + gap)
        self.send(note=88, vel=0,   ticks=t + gap + tail)
```

`play()` schedules four events and returns; they play on time whatever
your frames are doing.

- `ticks=` is an absolute sequencer tick. `synth.soon()` is the soonest
  tick that plays on time.
- `synth.ms_ticks(ms)` turns milliseconds into ticks at the current
  tempo, so an effect sounds the same at any tempo.
- `synth.patch(dict(...), ...)` builds a patch from keywords, so you
  never write AMY's wire strings by hand.
- **Make one per app, not one per object.** A coin sound per coin is a
  synth per coin, and its last note may outlive the coin.
- **Play on the change, not the condition.** "Touching the coin" is true
  for many frames; "just picked up the coin" is true once. Keep a flag,
  or use `self.ui.cooldown("coin", 150)`.

**A patch brings its own effects.** Juno patch 0 carries chorus, and
loading it puts chorus on everything on your Group's bus. Keep effects
dry with a second Group:

```python
snd = synth.Group("mygame")          # patched instruments
sfx = synth.Group("mygame sfx")      # effects, dry
theme = snd.Synth(polyphony=1, patch=0)
coin  = Coin(tag=sfx.name)
```

### Music you can't write down in advance

`Seq` plays a fixed pattern. `Ticks` asks your code what to play, just
ahead of time, for ever: probabilities, generative rules.

```python
ring = [0]

def schedule(t0, t1):
    """every tick in [t0, t1) is in the future: write into it"""
    for t in range(t0, t1):
        if t % 12 == 0 and random.random() < 0.5:
            ring[0] = (ring[0] + 1) % 64
            song.oneshot(ring[0], t, synth=clap.number, note=clap.note(), vel=1)

tk = snd.Ticks(schedule, ahead=48)   # a quarter note of lookahead
```

The handler **schedules**; it doesn't play sounds itself. It keeps
running while your app is in the background.

### Playing an MP3, WAV or AIFF

```python
import audiofile

self.song = audiofile.play("song.mp3", loop=True, volume=0.8)
self.song.pause()
self.song.resume()
self.song.seek(30)          # seconds
self.song.volume(0.5)       # 0..2.2, 1 is normal
self.song.stop()
self.song.position          # seconds in; .duration, .playing, .live
```

At the prompt it is `play("song.mp3")`, and `audiofile.stop()`,
`audiofile.pause()` and `audiofile.resume()`.

The `player` app does all this with a folder list and a playlist.

To put a file through effects, type `rack`, choose REPL in its menu (or the app that is playing it) and tick an effect.

### Using another app's sound

`synth.Tap(name)` takes an app's sound as an input for yours. While two of
your oscillators play it, that app is heard only through them:

```python
synth.sources()                  # ["REPL", "tb303", ...]
t = synth.Tap("tb303")
o = snd.Oscs(2)
o.send(0, wave=amy.CUSTOM, preset=t.left, vel=1, amp=1, pan=0)
o.send(1, wave=amy.CUSTOM, preset=t.right, vel=1, amp=1, pan=1)
```

They are ordinary oscillators, so they take a filter, and your group's
effects. The app keeps its own effects and its level in the mixer. Stop
your oscillators, or quit, and it is heard as it was. `t.release()`
ends it. You can tap up to eight apps at once, each only once.

`t.beat()` is a beat tracker on that app's sound, the same numbers as
`c_amy.beat()`. Keep asking, a few times a second, or it stops. It works
whether or not you play the Tap, and takes nothing if you do not. The
tempo is 0 for the first few seconds. If `synth.sequencer_of(name)` is
not None the app plays from a sequencer, and `.tempo()` on that is exact.

`t.bar()` is its guess at the bar: `(one, confidence, sums)`. The beat `beat()`
gives `next_ms` for is number `beats`, and it starts a bar when
`(beats - one) % 4 == 0`. It is a guess from where the bass and the loud
onsets fall, often two beats out, and under 0.1 it means nothing: give
the user a way to correct it. `c_amy.bar()` is the same for the input.

`"REPL"` is whatever was played at the prompt, and anything on AMY's shared
bus, which is where a MIDI keyboard plays.

The file is read and decoded as it plays, so a long one takes no more
memory than a short one, and it mixes with every synth. A name is looked
for in your app's folder. `at=30` starts 30 seconds in, and `done=fn` calls
`fn()` when the file reaches its end.

- **One file plays at a time**; a second `play()` replaces the first. For
  short sounds that overlap, use `DrumHitSynth` or `amy.load_sample`.
- A file your app starts keeps playing in the background and stops when the
  app quits. Pause it in `deactivate()` if it should not.
- MP3 plays at any rate, constant or variable. WAV and AIFF play in 8, 16,
  24 or 32 bits or 32-bit float. Mono and stereo; of more channels, the
  first two. M4A, Ogg and FLAC do not play, and `play()` raises
  `AudioFileError` saying so.
- A seek is exact in a WAV or AIFF and close in an MP3.
- On the board an MP3 takes about 15% of the core your app runs on. If the
  main loop stops for more than two and a half seconds, so does the music.

### Everything else

```python
synth.send(volume=1.0)     # machine-wide: the master volume
synth.report()             # who holds what
synth.mixer()              # every app's bus and level
synth.app_volume("tb303", 0.5)   # a whole app's volume, over its own levels
synth.meter("tb303")       # how loud it is: (left, right), 1 is full; vumeter draws it
synth.adopt(1)             # share one of AMY's standing synths
synth.limits()             # oscs, voices, synths, slots, buses, pcm, block, audio_in
```

[`docs/synth.md`](synth.md) is the complete reference to `synth.py`, and
[AMY's own](https://github.com/shorepine/amy/blob/main/docs/api.md) is the
reference to the keywords `send` takes.

---

## C on the machine

Python can't run a loop over every pixel or every audio sample. A small C
compiler on the Tulip can: write a `.c` file in the editor, and it compiles
in milliseconds and runs. It works on every version of Tulip 2.

![shaders](img/shaders.png)

```python
import cc

p = cc.load("shader.c")        # ValueError names the file, line and reason
p.call("shade", img, img.w, img.h, img.stride, t, params)

cc.effect("effect.c")          # an audio effect, on the whole mix
cc.effect("effect.c", bus=2)   # ...or one mixer bus
cc.effect_off()

cc.osc("osc.c")                # an AMY oscillator written in C
v = cc.voice()                 # a four-voice synth that plays it
v.send(note=60, vel=1)
cc.osc_off()
```

The quickest ways in: the `shaders` app's last row, **your C**, recompiles
`shader.c` each time you save it, and `oscdemo` plays `examples/osc.c` as a
choir. Tulip puts an `examples/` folder in your directory with one of each
kind.

`friend` writes this kind of C too: ask it for a shader, an oscillator or
an effect and it puts one in an app. It does not make
[exclusive apps](#exclusive-apps), which you build on your computer.

It is a small C: 32-bit integers only, no floats, structs or preprocessor.
[C on the machine](c_cc.md) has the whole language, the function shapes
and what an oscillator can read from AMY. [`docs/formant`](formant/main.py)
is an app with its own oscillator: a singing voice, and a pad that moves
its mouth.

On the hardware your C runs directly on the processor, so a bad pointer is
a crash. On the desktop and the web the same mistake raises
`RuntimeError`, so try new code there first.

---

## Exclusive apps

An exclusive app is a C program that takes the whole Tulip until it
exits. No task bar, no other app, no compositor: it draws every pixel
itself, straight into the panel's own buffers, and calls AMY directly.
[Which kind of app to build](#which-kind-of-app-to-build) says when this
is the right choice. Most of the time it is not.

**This is new.** The contract below is version 0.5 and will grow.

The same `.tx` file runs everywhere. On the hardware it is the
processor's own code. On the desktop and in a browser Tulip interprets
it, an instruction at a time: slower (the built-in demo's file runs at
about 30 frames a second in a browser), but with nothing rebuilt, and
with every memory access checked, so a bad pointer ends the program with
a message instead of a crash. Try a program there first.

```python
tulip.exclusive("demo")            # the one built into Tulip
tulip.exclusive("game.tx")         # one you built, from a file
tulip.exclusive("game.tx", scale=2)  # override the size it draws at
```

The call returns the program's exit code when it ends. **Ctrl-Q** asks
the program to leave. One that does not go within a second and a half is
stopped anyway. When it ends, every other app's synths and patterns are
put back and the screen that was up is redrawn.

### What the program is given

It includes one header, [`drivers/tulip_bios.h`](../drivers/tulip_bios.h),
and defines one function. It is handed a pointer to a table of calls, and
it may call nothing else: there is no C library.

```c
#include "tulip_bios.h"

int tx_main(const tulip_bios_t *b) {
    int x = 0;
    b->amy("v0w0f220l0.5");                       /* a sine, sounding */
    while (!b->should_exit()) {
        uint16_t *fb = b->fb;                     /* read it every frame */
        for (int y = 0; y < b->height; y++) {
            uint16_t *row = (uint16_t *)((char *)fb + y * b->stride);
            for (int i = 0; i < b->width; i++)
                row[i] = (i == x) ? 0xffff : 0x0010;
        }
        tulip_pad_t pad;
        b->pad(0, &pad);
        if (pad.buttons & TULIP_PAD_RIGHT) x++;
        if (pad.buttons & TULIP_PAD_LEFT) x--;
        b->present();                             /* show it, wait a frame */
    }
    return 0;
}
```

| | |
|---|---|
| `fb`, `width`, `height`, `stride` | the screen, RGB565. A row is `stride` **bytes** after the one above, which may be more than `width * 2` |
| `present()` | shows the frame, waits for the panel, and brings in the input that arrived. Call it once a frame |
| `key(&k)` | the next key press; returns 0 when there are no more. A printable key is its Unicode codepoint, the rest are `TULIP_KEY_*`, with `TULIP_MOD_SHIFT` / `TULIP_MOD_CTRL` |
| `pad(slot, &p)` | a joypad: `TULIP_PAD_*` buttons and two sticks. Slot 0 is player one, and the arrow keys, WASD and space are already merged into it |
| `touches(out, max)` | fingers on the screen, each with a stable id |
| `amy(wire)` | an AMY wire message, the text `amy.send()` builds |
| `amy_ms()` | AMY's clock in milliseconds, for scheduling notes |
| `audio_write(frames, n)`, `audio_queued()`, `audio_rate()` | play samples of your own ([below](#your-own-samples)) |
| `audio_read(frames, n)` | the audio input, as samples |
| `millis()`, `micros()` | time since the program started counting |
| `file_read`, `file_write`, ... | the program's own files ([below](#files)) |
| `high_scores(score)`, `kv_get`, `kv_set`, `poll`, `user` | TULIP WORLD's shared store ([below](#high-scores-and-the-shared-store)) |
| `http_get(url)`, `http_post(url, type, data, n)` | any web server ([below](#pages-off-the-web)) |
| `midi_read`, `midi_write`, `cv_out`, `cv_in`, `gate_out`, `gate_in` | the jacks ([below](#midi-cv-and-gate)) |
| `alloc(bytes)`, `release(p)` | memory, all of it freed when the program exits |
| `should_exit()`, `exit(code)` | whether the person asked to leave, and leaving |
| `log(line)` | a line on Tulip's console, seen after the program exits |

Three rules that are easy to break:

- **Read `b->fb` again after every `present()` and draw the whole
  screen.** The panel has three buffers and the program is handed them in
  turn, so the buffer you get holds an older frame, not the one you just
  drew. A program that redraws only what moved flickers.
- **Every argument and result is an integer or a pointer.** There are no
  floats in the table. Your own code may use them.
- **The program starts with a silent AMY** and every oscillator free, and
  whatever it leaves sounding is cleared when it exits. It does not go
  through `synth.py`, and it cannot see another app's synths.

The header's `version` and `size` fields say what the firmware provides.
Calls are only ever added at the end, so a program can check before using
one newer than it was written for.

### Your own samples

A program can use AMY, write its own audio, or do both at once.

```c
static int16_t buf[512 * 2];                /* left, right, left, right... */

/* once a frame: keep about 45 ms queued */
while (b->audio_queued() < 2048) {
    fill(buf, 512);                         /* your synth, decoder, mixer */
    b->audio_write(buf, 512);
}
```

Samples are 16-bit stereo and full scale in is full scale out. **Ask
`b->audio_rate()` how many there are in a second.** It is 44100 on some
Tulips and 48000 on others, the web among them, and a program that assumes
one plays out of tune on the other. `audio_write()` never waits: it returns how
many frames it took, fewer when the queue (8192 frames) is full. If the
queue runs dry you hear a gap, so keep more queued than your slowest frame
lasts. What is queued is also the delay before a new sample is heard.

**What you write is an AMY oscillator.** The first write starts a pair,
1000 for the left and 1001 for the right (`TULIP_AUDIO_OSC`), on bus 1
(`TULIP_AUDIO_BUS`). They mix with whatever else AMY is playing and take
its filters and effects:

```c
b->amy("v1000G4F800R2");                    /* low-pass the left */
b->amy("v1001G4F800R2");                    /* and the right */
b->amy("y1M0.6,300,,0.5");                  /* an echo on your samples only */
b->amy("y1V0.5");                           /* their level */
```

Send those after the first write. Bus 0, where AMY's other sounds play
unless you move them, is not touched. Oscillators 1000 and 1001 are taken
only if you write samples.

**The input** is `audio_read()`, which gives whatever has arrived since
you last asked:

```c
int n;
while ((n = b->audio_read(buf, 512)) > 0)
    listen(buf, n);
```

The first call starts it and returns 0. Read all there is every frame; a
program about 160 ms behind loses the oldest. On the hardware the input is
line in, or on a board without one the computer's audio over USB. On the
desktop and in a browser it is silence until an input is chosen (the
Devices menu on a Mac, the checkbox under the page on the web). To hear
the input through AMY without touching the samples, play its input
oscillators: `b->amy("v10w12a10Q0l1")` is the left and `w13` the right.

`tools/tx/samples.c` is a complete example of all of it, and
`tools/tx/strings.c` is one to play: plucked strings the program makes
itself, over a bass and chords from AMY. It is on TULIP WORLD as
`strings.tx`.

### Files

A program has one folder, named after it and beside it: `game.tx` keeps
its files in `game/`, on the SD card if that is where the program is. Put
levels and pictures in there, and save into it. Names are relative to it
(`"save.dat"`, `"levels/one.bin"`), and one that would lead anywhere else
is refused.

```c
static uint8_t level[4096];
int32_t n = b->file_read("levels/one.bin", level, sizeof(level), 0);
if (n < 0) { /* TULIP_NOT_FOUND */ }

b->file_write("save.dat", &state, sizeof(state));    /* the whole file */
```

| | |
|---|---|
| `file_size(name)` | bytes, or `TULIP_NOT_FOUND` |
| `file_read(name, out, max, offset)` | reads from `offset`; returns how many bytes it got, 0 at the end |
| `file_write(name, data, n)` | replaces the whole file, making it and any folders it needs |
| `file_append(name, data, n)` | adds to the end |
| `file_delete(name)` | |
| `file_list(out, max)` | the names in the folder, one a line |

These wait for the disk, and a write can take longer than a frame: save
between levels, not in the middle of one. Errors are negative:
`TULIP_NOT_FOUND`, `TULIP_BAD_NAME`, or `TULIP_FAILED` when the disk is
full or read only.

A `.tx` on TULIP WORLD is one file, so a folder of levels does not travel
with it. Build what a program cannot run without into the program.

### High scores and the shared store

A program can post to the same store Python apps do
([Shared data](#shared-data-the-tulip-world-kv-store)). It asks, and
Tulip makes the request. The answer takes a moment, so asking gives you a
**ticket**, and you check it once a frame while your loop carries on.

```c
static char table[1024];
static int32_t ticket;

/* at game over: post it if it is this player's best, and get the table */
ticket = b->high_scores(score);

/* once a frame */
if (ticket > 0) {
    int32_t n = b->poll(ticket, table, sizeof(table));
    if (n != TULIP_PENDING) {
        ticket = 0;
        if (n >= 0) { /* table is "4200 brian\n3100 douglas\n", best first */ }
        else        { /* TULIP_OFFLINE, TULIP_SIGNED_OUT, TULIP_REFUSED */ }
    }
}
```

`high_scores(0)` only fetches the table. Those scores are what TULIP
WORLD's leaderboard shows for the program.

| | |
|---|---|
| `high_scores(score)` | posts and fetches, as above |
| `kv_get(key)`, `kv_set(key, json)` | any other value, as JSON text up to 16 KB. `kv_get` answers with empty text when nobody has written it |
| `poll(ticket, out, max)` | `TULIP_PENDING`, an error, or the length of the answer. `max` or more means it did not all fit: ask again with a bigger buffer |
| `user(out, max)` | the name signed in; returns 0 when nobody is |

- **Reading needs no account. Writing does**, and signing in happens in
  settings, outside the program. Play on without it.
- **The shelf is named after the file.** `game.tx` and `game2.tx` are two
  tables, so do not rename one people are playing.
- **Writes are limited to 240 an hour.** Post at game over, not as the
  score goes up.
- **You can post and leave.** What is still on its way when the program
  ends is finished after it.
- While TULIP WORLD is running a program to take its picture, every one
  of these answers `TULIP_OFFLINE`, so an upload cannot post a score.

`tools/tx/scores.c` is a small game that does all of this.

### Pages off the web

`http_get` and `http_post` reach any server, and work the same way: a
ticket now, the answer from `poll()` when it is in.

```c
static char page[8192];
static int32_t ticket;

ticket = b->http_get("https://example.com/levels.json");

/* or send something */
ticket = b->http_post("https://example.com/turn", "application/json",
                      "{\"move\": 7}", 11);

/* once a frame */
if (ticket > 0) {
    int32_t n = b->poll(ticket, page, sizeof(page));
    if (n != TULIP_PENDING) {
        ticket = 0;
        if (n == TULIP_HTTP(404)) { /* the server's own error */ }
        else if (n >= 0)          { /* n bytes in page */ }
    }
}
```

- The answer is bytes, so pictures and other files work too, up to 1 MB.
  `poll()` returns how many there are; when that is `sizeof(page)` or
  more it did not all fit, and you can ask again with a bigger buffer.
- An answer that is not a 2xx is `TULIP_HTTP(status)`, without its page.
  Nobody there, or nothing back in 15 seconds, is `TULIP_OFFLINE`.
- Up to six requests at once. Redirects are followed for `http_get`.
- You cannot set other headers, and nothing about the person using the
  Tulip is sent.
- **When the program ends, the console lists the sites it contacted.**
  A `.tx` is a binary, so this is how anyone running it can tell.
- In a browser the other server has to allow requests from other sites,
  the rule any web page lives under.

There are no raw sockets: a browser has none, and a `.tx` runs there too.

Files and the store came with version 0.3 of the table, the web with 0.4,
MIDI, CV and gate with 0.5.
A program is built for the version in the header it includes, and a Tulip
older than that says to update instead of running it.

### MIDI, CV and gate

A program reads and writes the jacks directly, whenever it likes, without
waiting for a frame.

```c
tulip_midi_t m;
while (b->midi_read(&m)) {                      /* every message waiting */
    if ((m.bytes[0] & 0xf0) == 0x90 && m.bytes[2]) {
        b->cv_out(0, (m.bytes[1] - 36) * 1000 / 12, 0);  /* CV 1, 1V/oct */
        b->gate_out(1, 0);
    }
}

static const uint8_t note[] = {0x90, 60, 100};
b->midi_write(note, 3, TULIP_MIDI_ALL);

/* a gate 20 ms long, a tenth of a second from now, to the millisecond */
uint32_t at = b->amy_ms() + 100;
b->gate_out(1, at);
b->gate_out(0, at + 20);
```

| | |
|---|---|
| `jacks()` | what this Tulip has: `TULIP_HAS_MIDI(port)`, `TULIP_HAS_CV_OUT`, `TULIP_HAS_CV_IN`, `TULIP_HAS_GATE` |
| `midi_read(&m)` | the next message in: 1, or 0 when there are no more. `m.bytes` and `m.n`, the `m.port` it came in on, and `m.us`, when it did |
| `midi_write(bytes, n, port)` | one message or several, to `TULIP_MIDI_TRS`, `_USB`, `_BLE` or `_ALL`. Returns how many bytes went |
| `cv_out(jack, mv, when)` | -10000 to 10000 millivolts on jack 0 or 1, which are CV 1 and CV 2 |
| `cv_in(jack)` | the millivolts there now |
| `gate_out(on, when)` | high or low |
| `gate_in(&g)` | the level, with every rise counted (`g.rises`) and timed (`g.rise_us`) |

- **`when` is 0 for now, or a moment on `b->amy_ms()`.** A booked change
  lands within about a millisecond and a half of it, however slowly the
  program is drawing, so book anything that has to keep time. Up to 64 can
  be waiting, and one cannot be taken back.
- **Times in.** `m.us` and `g.rise_us` are on `b->micros()`'s clock, and
  are when the thing happened rather than when you looked.
- **Only the hardware has CV and gate.** A computer or a browser has MIDI
  alone: the other calls return `TULIP_NO_JACK`, and `cv_in` returns
  `TULIP_NO_JACK_CV`. Check `jacks()`.
- CV in follows the jack about 250 times a second. How far it can read
  depends on the board: about -5 to +5 V on Tulip 2's own.
- MIDI in comes from every port, always as whole messages with their
  status byte. System exclusive does not arrive, though you can send it.
  MIDI clock (`0xF8`) arrives over USB and in a browser, but **not from
  the TRS jack**, where AMY keeps it.
- While the program runs, MIDI in plays nothing by itself and reaches no
  other app.
- **When it ends**, the gate goes low, anything still booked is dropped,
  and notes it left on are turned off. CV stays where it was.

`tools/tx/jacks.c` is a MIDI to CV converter with a clock, in about a
hundred lines.

### Frame rate, and `scale=`

Writing every pixel of the 1024x600 screen takes the processor about 24
ms, so a program that redraws the whole screen each frame tops out near
38 frames a second, and the built-in demo runs at 26.

A program can ask for a smaller screen, which the display hardware
enlarges to fill the panel. One line at the top of its source:

```c
#include "tulip_bios.h"
TULIP_TX_SCALE(2);          /* draw 512x300; the hardware doubles it */
```

That is a quarter of the pixels to draw. Nothing else changes: the
program sees a smaller `width` and `height`, and touch positions arrive
in its own pixels. The enlarging smooths, so edges are soft rather than
blocky. The number (1 to 8) is stored in the `.tx` file, so it applies
wherever the file is run from: the prompt, the launcher, TULIP WORLD.

| the demo, on the hardware | frames a second |
|---|---|
| full size | 26 |
| `scale=2`, 512x300 | 54 |
| `scale=3`, 341x200 | 60 |

`tulip.exclusive(name, scale=n)` overrides what the file asks for, and
`python3 tools/mktx.py game.c --scale 2` sets it without touching the
source. The built-in `demo` has no file, so it takes `scale=` only.

### Building one

You need the RISC-V compiler that ESP-IDF installs (run IDF's `export.sh`
first) and a checkout of this repository.

```bash
python3 tools/mktx.py game.c -o game.tx
```

That writes a `.tx` file: the compiled program, position-independent, with
a short header and a checksum. Copy it onto the Tulip, on the SD card or in its own storage, and
run it by its path.

**Give it an icon** with `--icon`, a square PNG (32x32 is best):

```bash
python3 tools/mktx.py game.c --icon icon.png -o game.tx
```

The picture is built into the file. The launcher and TULIP WORLD both show
it, and a Tulip too old to know about icons still runs the program.

`drivers/exec_demo.c` is a complete example: bouncing balls, a ship on
the joypad, a bass line it times itself.

### What is not there yet

- **The interpreter is a first version.** It covers what the C compiler
  emits (integers, single floats, the compressed instructions) and has
  run the demo and little else. `scale=` works with it. On the web
  `tulip.exclusive()` returns at once and the program runs from the next
  frame; its exit code is printed when it ends. The built-in `demo` runs
  on the hardware and the desktop but not in a browser, where only a
  `.tx` file does.
- **No 64-bit division.** It does not link; keep the sums in 32 bits.
- **C only.** Anything that can produce the same kind of binary would
  work (Rust, Zig, C++ without exceptions), but `tools/mktx.py` drives the
  C compiler alone today.
- **No raw sockets**, no MIDI clock in from the TRS jack, and no system
  exclusive in.
- **No audio callback.** Samples go through a queue the program fills once
  a frame, so a sound that has to answer an input in a few milliseconds is
  better played as an AMY note.
- **No drawing calls.** The program gets pixels and writes them itself.
  `scale=` is the one piece of hardware drawing help so far.
- **TULIP WORLD knows them by the file name.** Upload a `.tx` from the
  `world` app like any file and its row gets an orange `tx` tag.
  **Download and run** starts it, at full speed on the hardware and
  interpreted elsewhere. Uploading runs the program for a second or two
  first, takes a picture of its screen and sends that along, with the
  icon if it was built with one.

---

## Looking at the audio

```python
import c_amy
c_amy.scope(256)      # (left, right): up to 256 recent samples, -32768..32767
c_amy.levels()        # (left, right): 0..1, the peak since you last asked
c_amy.spectrum(64)    # (left, right): 0..255 each (dB), up to 128 bins
c_amy.blocks()        # blocks rendered: a clock (689 a second)
c_amy.beat()          # beat tracking on the audio input: (beats, bpm, confidence,
                      #   last_ms, next_ms, onsets, level, now_ms)
c_amy.bar()           # ...and its guess at the bar: (one, confidence, sums)
```

`levels()` catches every peak between frames, which a per-frame sample
of the waveform would miss. `apps/audioview.py` draws all of these.

---

## MIDI

![midimon](img/midimon.png)

```python
import midi

@midi.add                     # called once a frame for each message
def got(m):
    print(m.kind, m.chan, m.a, m.b)   # chan is 1-16
    if m.cc:
        controller, value = m.cc
    if m.note:
        note, velocity = m.note       # a note-on with velocity 0 counts as a note-off

midi.remove(got)

midi.send(midi.cc_bytes(74, 100, chan=1))     # out of the machine
midi.inject(midi.cc_bytes(74, 100, chan=1))   # into it, as if it had arrived
```

`m.kind` is one of `midi.NOTE_ON`, `NOTE_OFF`, `CC`, `PROGRAM`, `BEND`,
`TOUCH`, `POLY_TOUCH`, `SYSTEM`; `m.data` is the raw bytes. A callback
that raises is removed after one traceback.

**AMY hears incoming MIDI first:** MIDI channel *n* plays AMY synth *n*,
so a keyboard makes sound with no app running. `midi.add` listens; it
doesn't intercept.

`inject` makes an on-screen control play the machine it runs on: AMY
plays it and every subscriber hears it. `midicontrol`'s "to Tulip apps"
checkbox does exactly this.

**Which port.** Every message says where it came in, and a send can
name one port:

| | |
|---|---|
| `midi.TRS` | the MIDI jack. On the desktop and the web, the MIDI port you picked |
| `midi.USB` | USB on the hardware: the computer on the Tulip's USB port, and a controller plugged into the Tulip |
| `midi.LOCAL` | made on this machine with `midi.inject()` |
| `midi.BLE` | [Bluetooth MIDI](#bluetooth-midi) |

```python
midi.add(fn, port=midi.USB)              # only what came in over USB
midi.add(fn, port=(midi.TRS, midi.BLE))  # or several
midi.add(lambda m: print(m.port, m))     # m.port is always there
midi.add(fn, with_port=True)             # calls fn(m, port)

midi.send(data)                          # out every port
midi.send(data, port=midi.TRS)           # out the jack only
midi.send(data, port=midi.USB)           # False if this machine has no such port

midi.to_synth(midi.USB, False)           # USB still reaches your app, but stops playing AMY
midi.to_synth(midi.USB)                  # -> False
```

The names and numbers match Tulip CC's and AMYboard's. The desktop and
the web have one MIDI port, which counts as `midi.TRS`.

**Picking ports.** On a Mac the menu bar has a **Devices** menu for MIDI
in and out and the audio devices. On the web the page draws menus under
the screen (and the browser asks permission first); `midi.ports()`
returns `(inputs, outputs, error)` there. From code on the desktop:

```python
import audiodev
audiodev.lists()                          # (audio out, audio in, midi in, midi out)
audiodev.choose(audiodev.MIDI_IN, 2)      # -1: default / every port / off; remembered
```

---

## Slow work: tasks

**Tulip runs the frame loop**, so anything that blocks freezes the
screen and every app. `task` is how to say "start this, tell me when
it's done".

```python
import task

task.after(500, fn, *args)      # once, about half a second from now
task.soon(fn, *args)            # next frame
h = task.every(1000, fn)        # until fn returns False, or task.cancel(h)
task.cancel(h)
task.pending()                  # (timers, tasks) still waiting
```

These run on wall-clock time for the whole machine: they keep firing
while your app is in the background, and even after it quits. For
timers that belong to your app, use [`self.ui.after`](#timers-that-belong-to-your-app).

A sequence of slow steps is a generator:

```python
def load():
    r = yield net.get("https://example.com")     # waits for it
    label.set_text(r.text[:40])
    yield task.wait(1000)                        # a second
    label.set_text("done")

t = task.run(load())
t.then(lambda result: print("finished", result))
t.cancel()
t.finished, t.result, t.error
```

A task yields `None` (carry on next frame) or anything with a `done()`
method (carry on when it is done, receiving its `value()`). `net.get()`
and `task.wait()` are both like that, and so can your own objects be.
Tasks are generators rather than asyncio so the same code runs on every
target, the browser included.

- **A helper that yields must be called with `yield from`.** Called
  plainly it returns a generator object, silently. If a value is
  mysteriously a generator, that's why.
- **Never `time.sleep()`.** It freezes the machine. Use
  `yield task.wait(ms)`.

A task that raises stops and prints once.

---

## What time it is

```python
import clock

clock.local()                  # a localtime tuple in this machine's zone
clock.offset()                 # minutes east of UTC (0 where the OS knows the zone)
clock.set_offset(-5 * 60)      # prefs.save() keeps it
clock.offset_text()            # "UTC-05:00"
clock.host_zone()              # does the OS handle the zone?
clock.sync(done=lambda ok: ...)   # ask NTP; returns at once
clock.synced(), clock.error()
```

On the desktop and the web the OS already knows the time and zone, and
`clock.local()` just passes it through. The hardware has no clock
battery: it learns UTC from the network (automatically, when wifi comes
up) and takes its zone from settings.

For timing inside an app, use [`self.ui.now()`](#timers-that-belong-to-your-app),
not the wall clock.

---

## WiFi

Hardware only. The desktop and the browser are already online:
`wifi.supported()` is False there, `scan()` is `[]`, `ip()` is None and
`connect()` reports success at once.

```python
import wifi

wifi.supported()
wifi.scan()                             # [(ssid, rssi, secure), ...], strongest first; takes a second
wifi.connect("ssid", "password", done=lambda ok: ...)   # returns at once
wifi.status()                           # "off" "connecting" "on" "failed"
wifi.connected()
wifi.ip()                               # "192.168.1.44", or None
wifi.error()                            # why the last attempt failed
wifi.forget()                           # disconnect and stop the radio
```

A wrong password gives up after 20 seconds with an error rather than
waiting for ever. The settings app has the fields and saves them, and a
saved network is joined at boot.

---

## Fetching things

Use **`net`** inside apps. It never blocks the screen:

```python
import net

r = net.get("https://example.com")            # returns at once
net.get(url, done=lambda r: print(r.status))  # ...or call me back
net.get(url, into="big.bin")                  # stream the body to a file
r = net.post(url, body=b"...", headers={"Content-Type": "application/json"})

r.done(); r.ok; r.status; r.text; r.json(); r.data; r.headers; r.error
r.progress()                                  # (received, total or None)
r.cancel()
net.pending()
```

A request is yieldable, so it drops into a task:

```python
def load():
    r = yield net.get("https://example.com")
    if r.ok:
        label.set_text(r.json()["name"])
task.run(load())
```

- **Timeouts** default to 15 seconds; pass `timeout_ms=` for slow
  servers.
- **Header names are lower case** in `r.headers`. On the web only
  content-type and content-length come through.
- **Nothing blocks, the name lookup included.** It runs on a thread and
  is remembered per host for the session.
- **Certificates are not checked**: the connection is encrypted but the
  server is not authenticated.
- **On the web** a relative URL (`net.get("/x.json")`) always works; an
  absolute one reaches another server only if that server allows it
  (CORS), and a refusal says so in `r.error`.

`requests` is also there on the desktop and hardware (not the web). It
**blocks**, so use it at the prompt, not in an app:

```python
import requests
r = requests.get("https://example.com")
print(r.status_code, r.text)
r.close()
```

---

## Settings

`settings` is the app; `prefs` is the file behind it, `tulip_settings.py`
in your user directory: plain Python you can open with `edit`.

![settings](img/settings.png)

Nine pages:

| | |
|---|---|
| **Fonts** | the house faces |
| **Colours** | the console and task-bar colours, screen brightness |
| **Startup** | the startup sound and screen, on or off |
| **WiFi & Time** | networks, the time zone |
| **World** | your TULIP WORLD account and public "about" |
| **Taskbar** | which launcher folder each app goes in |
| **Update** | is there a newer Tulip, and how to get it on this machine |
| **Devices** | USB, the SD card, a Bluetooth keyboard and mouse, Bluetooth MIDI, what is plugged in (mostly for the hardware) |

Fonts apply to anything drawn after the change; colours, brightness and
volume apply at once. Save writes the file.

```python
import prefs
prefs.get("volume")
prefs.set("volume", 1.5)     # in memory, for this session
prefs.save()                 # ...written for next boot
prefs.all()
prefs.DEFAULTS
```

Only keys in `prefs.DEFAULTS` are saved: a `prefs.set()` on any other
name is gone after a restart. An app's own data belongs in
[`self.ui.save_data()`](#saving-an-apps-data).

---

## Screenshots

```python
shot                        # at the prompt: a PNG of the screen, saying where it went
tulip.screenshot()          # the same from code; returns the path
tulip.screenshot("a.png")   # named; refuses to overwrite...
tulip.screenshot("a.png", replace=True)   # ...unless told
tulip.screenshot(app=True)  # just your app's area, without the task bar
tulip.screenshot(max_w=320, max_h=240)    # scaled down to fit; never up
```

With no name it uses the first free `shot.png`, `shot-1.png`, ...

The bytes, without a file:

```python
import appshot
png = appshot.capture()                    # your app's area, as PNG bytes
png = appshot.capture(max_w=320)

img = surfer.fb_image()                    # the screen as an Image (a copy)
img = surfer.fb_image(0, 0, 320, 240)      # ...or part of it
open("s.png", "wb").write(surfer.write_png(img))
img.destroy()
```

`appshot.shoot("myapp")` runs a folder app for a few frames and
photographs it; TULIP WORLD does that to every uploaded app.

---

## Hardware only

Everything in this section needs the Tulip hardware. On the desktop and
the web these modules are missing or report that there is nothing there.

### The USB gadget

Plug the board's USB-C "USB 2.0" port into a computer and the Tulip
appears as a serial port (a second REPL), a MIDI interface, a sound card,
a disk and a camera, all at once. Which of those it offers is a setting
in settings' Devices tab.

- **Serial**: a terminal like the main one; what you type goes to the
  app on screen.
- **MIDI**: notes from the computer play AMY and reach `midi.add`;
  `midi.send()` goes to the computer too.
- **Audio**: the computer records the Tulip's output. What the computer
  plays arrives as the Tulip's audio input, heard through an app that
  listens to the input (like `rack`), or directly with
  `c_usb.audio_monitor(True)`.
- **Disk**: `share` hands the SD card to the computer. While it is
  shared, `/sd` is read-only here, and files the computer saves appear
  a moment later. Eject it on the computer (or type `unshare`) to get it
  back. The internal flash is never shared.
- **A camera**, from an app (below).

```python
import c_usb
c_usb.classes()          # what this build can do
c_usb.config()           # what is switched on
c_usb.status()           # is a computer connected, at what speed
c_usb.stats()            # counters; cap_dropped and play_underruns matter when it sounds wrong
c_usb.audio_monitor(True)   # play the computer's audio straight out
c_usb.host()             # what is plugged into the Tulip's own USB-A port
```

**A window of your app as a USB camera:**

```python
import tulip
tulip.usb_display(40, 80)                        # a 320x240 window at 40,80
tulip.usb_display(40, 80, 640, 480, quality=60, fps=30)
tulip.usb_display()                              # off
c_usb.video_window(x, y)                         # move it without a pause
```

Draw into that rectangle and the computer sees a camera called
`Tulip 2 Screen` showing just that. Small windows are cheap; the whole
screen is not. The size rounds down to 16x8 blocks, and it returns the
`(x, y, w, h)` used (None where there is no gadget). The window goes
away when your app quits. `apps/lifetv.py` is the worked example.

**On a TV.** A USB-camera-to-HDMI converter on the same port shows the
window on any HDMI screen, with the Tulip's sound:

```python
tulip.usb_display(0, 0, 1024, 600, quality=40, hdmi=True)
```

`hdmi=True` turns the sound on and USB MIDI off while the window is up,
because a converter may ignore the sound when MIDI is there; your
settings come back when it goes. It takes about ten seconds to appear.
The picture is stretched to fill the screen, so 640x360 keeps its shape
and 320x240 does not. A lower quality sends a busy screen faster.

### Control voltage

With the AMYboard shell attached, the Tulip has two CV outputs and two
CV inputs.

```python
import tulip
tulip.cv_out(3.5, 0)          # volts, then channel 0 or 1 (about -10..+10 V)
tulip.cv_at(when_ms, 1.0, 0)  # ...at a moment, on AMY's clock
tulip.cv_in(1)                # volts, read about 250 times a second
```

Both raise where there is no CV hardware. How far the inputs read is the
board's: `c_amy.pins()["cv_in"]` (about -5 to +5 V on ELECROW_V1).

### Gate

A gate output and a gate input on plain pins, no shell needed:

```python
import gate
gate.out(True)                 # high
gate.pulse(10)                 # a 10 ms trigger
gate.at(gate.ticks_ms() + 500, True)   # booked for an exact moment
gate.clear()                   # drop everything booked, on gate and CV
gate.read()                    # is the input high?
gate.edges()                   # (count, time of the last) rising edges
```

### A synth played from gate and CV

```python
import gate, synth
snd = synth.Group("myapp")
voice = snd.Synth(polyphony=1, patch=0)
voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=0)             # gate jack + 1V/oct on CV in 1
voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=None, note=36) # a drum per trigger
voice.cv_gate_off()
```

AMY watches the inputs itself, so a note lands within a couple of
milliseconds of the gate whatever the app is doing. 12 semitones a
volt, C1 at 0 V; `scale=`, `offset=`, `high=`, `low=` and `vel=` change
that.

### Bluetooth keyboard and mouse

One Bluetooth **LE** keyboard and one LE mouse. Older Bluetooth Classic
devices, which includes many keyboards sold as "Bluetooth 5", can't
connect. It is off until you turn it on in settings' Devices page, where
pairing is too. From the prompt:

```python
import bt
bt.supported()
bt.pair()           # then hold the device's pair button
bt.status()
bt.devices()        # [(name, kind, address, connected), ...]
bt.forget()         # everything; or forget("mouse")
```

Once paired, a device reconnects by itself.

### Bluetooth MIDI

Turn on **Bluetooth MIDI** in settings' Devices page and the hardware
shows up as a Bluetooth MIDI device called `Tulip 2`. It uses the
standard Bluetooth LE MIDI that macOS, iOS and iPadOS have built in.

- **Mac:** open Audio MIDI Setup, choose Window > Show MIDI Studio, press
  the Bluetooth button and connect to `Tulip 2`.
- **iPhone or iPad:** use an app's Bluetooth MIDI devices screen
  (GarageBand has one under Settings > Advanced).

After that it is a MIDI port both ways. Notes from the computer or phone
play AMY and reach `midi.add` tagged `midi.BLE`; `midi.send()` goes to it
too, and `midi.send(data, port=midi.BLE)` goes to it alone. One computer
or phone at a time, and no sysex.

```python
import btmidi
btmidi.status()
btmidi.stats()      # messages in and out, and whether something is connected
```

### The SD card

A card is mounted at `/sd` at boot, and apps in it show up in the launcher.

```python
import sd
sd.mounted()
sd.info()           # (total, free) in bytes
```

`format_sd` at the prompt, or the button in settings, erases one.

### Battery

```python
import tulip
tulip.battery()     # {"percent": 70, "state": "charging", "charging": True, "mv": 3987, "led": 1}
```

None on a machine that has no battery to report, or for the first moment
after the first call. `percent` is an estimate from the voltage.

---

## Building and testing

You don't need to build anything to write apps:
[download Tulip 2](../README.md#get-it) for Mac, Windows or Linux, or use it
[in a browser](https://tulip.computer/2). To build it yourself on a Mac
([building from source](building.md) has Linux, Windows and the boards):

```
make submodules   # once, after cloning
make run          # build Tulip 2.app and start it (output stays in the terminal)
make app          # just build it: build/Tulip 2.app
make run-src      # start Tulip straight off the source tree, no app bundle
make web          # the browser version (needs emscripten)
make web-run      # ...served on http://localhost:8000
```

For the hardware: `make esp32-p4x`, then `make esp32-p4x-flash
PORT=/dev/...`. It needs ESP-IDF 5.5.3.

To work on it:

```
make test         # boots, runs an app, takes a screenshot: the acceptance test
make lint         # checks every call against its definition; no build, no run
make shots        # the screenshots for these docs
```

There is a headless test per area (`grep '^test-' Makefile` lists them),
and `make test-web` boots the web build in a headless Chrome.

Environment variables for the desktop build:

```
TULIP_HOME=/tmp/x         use another user directory
SURF_SCALE=2              make the window N times bigger
SURF_NATIVE=1             one pixel per physical display pixel
SURF_SHOT=out.ppm         dump the screen...
SURF_SHOT_FRAME=60        ...on this frame (default 10)
SURF_REPL_FEED=$'import x\n'   type into the on-screen REPL
```

---

## The apps that ship

Grouped the way the launcher groups them. Many more are on TULIP WORLD,
one tap away in the `world` app. [Pictures of all of them](gallery.md).

| | |
|---|---|
| **[files](img/files.png)** | a two-panel file manager |
| **[friend](img/friend.png)** | the coding assistant: writes, runs and repairs apps (needs a TULIP WORLD account) |
| **[settings](img/settings.png)** | the nine pages above |
| **[world](img/world.png)** | TULIP WORLD: shared files, a games tab with high scores, and a chat room |
| *Music* | |
| **[amyboard](img/amyboard.png)** | the AMYboard synth panel, with a page that runs AMYboard sketches |
| **[audioview](img/audioview.png)** | scope, waveform, spectrum and spectrogram |
| **[gamma9001](img/gamma9001.png)** | the drum machine: 8 channels x 16 steps, with beat export |
| **[midicontrol](img/midicontrol.png)** | ten faders and ten knobs sending MIDI CC |
| **[midimon](img/midimon.png)** | incoming MIDI, as hex beside plain English |
| **[pattern](img/pattern.png)** | a four-voice piano-roll sequencer |
| **[player](img/player.png)** | sound files: your folders, a playlist and a level meter |
| **[rack](img/rack.png)** | volume and effects for each app that makes sound, in time with it |
| **[tb303](img/tb303.png)** | a Roland TB-303 bass line |
| **[voices](img/voices.png)** | Juno-6 and DX7 patches on a multitouch keyboard |
| *Demos* | |
| **[forest](img/forest.png)** | an elf in a scrolling forest |
| **[isostage](img/isostage.png)** | an isometric platformer diorama that plays itself |
| **[lifetv](img/lifetv.png)** | Conway's Life, sent out as a USB camera |
| **[lowpoly](img/lowpoly.png)** | spinning low-poly 3D models |
| **[oscdemo](img/oscdemo.png)** | a choir sung by an oscillator written in C (`examples/osc.c`) |
| **[pulse](img/pulse.png)** | colour cycling with A8 tints |
| **[shaders](img/shaders.png)** | procedural drawing demos and what each costs |
| **[tweens](img/tweens.png)** | `node.tween()` at work |
| **[widgets](img/widgets.png)** | every widget, with live readouts |
| **[parallax](img/parallax.png)** | a scrolling shooter with music |
| *Games* | |
| **[nes](img/nes.png)** | a NES in a window (Chase is included; drop a `.nes` in your directory) |
| **[solitaire](img/solitaire.png)** | Klondike and Golf |
| *Dev* | |
| **[atlas](img/atlas.png)** | search the Kenney library (48k sprites, 4.8k 3D models) and save into your apps |
| **[editor](img/editor.png)** | the text editor |
| **[pixie](img/pixie.png)** | the pixel editor: zoom, animation cels, hitboxes |
| **[ssh](img/ssh.png)** | a terminal on another computer (not on the web) |
| **[tasks](img/tasks.png)** | what is running and what it costs |
| **[padtest](img/padtest.png)** | test a gamepad |
| **[fontshow](img/fontshow.png)** | every font, and the emoji |
| **[screenshare](img/screenshare.png)** | your screen, or a crop of it, as a USB camera on a computer |
| **sting** | the startup sound, with a knob for everything |
| **hwtest** | a hardware test, one page per part of the board |
| **cvscope**, **cvgate**, **cvnote**, **cvbench** | see, drive and time the CV and gate jacks (hardware only) |
