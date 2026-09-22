# The Tulip 5 API

Everything Tulip 5 gives you from Python. Modelled on
[tulipcc's `tulip_api.md`](https://github.com/shorepine/tulipcc/blob/main/docs/tulip_api.md),
and deliberately a different document: Tulip 5 is a rewrite, LVGL is gone,
and the drawing layer is [surfer](https://github.com/shorepine/surfer) — a
small retained-mode compositor — rather than a widget toolkit.

**Every picture below is a real framebuffer dump** from `make shots`, the
same headless path `make test` uses, so they cannot drift from what the
machine actually draws.

![tulip5](img/midicontrol.png)

- [General](#general)
- [The filesystem and the shell](#the-filesystem-and-the-shell)
- [The editor](#the-editor)
- [Your first app](#your-first-app)
- [The app model](#the-app-model)
- [Saving an app's data](#saving-an-apps-data)
- [Drawing](#drawing)
- [Images and shapes](#images-and-shapes)
- [Fonts and text](#fonts-and-text)
- [Widgets](#widgets)
- [Input](#input)
- [Sound](#sound)
- [MIDI](#midi)
- [Slow work: timers and tasks](#slow-work-timers-and-tasks)
- [WiFi](#wifi)
- [Fetching things](#fetching-things)
- [Settings](#settings)
- [Building and testing](#building-and-testing)
- [The apps that ship](#the-apps-that-ship)

---

## General

Tulip 5 boots into a Python prompt drawn on the panel itself. On the
desktop that panel is an SDL window; on the device it is the 1024x600
DSI screen; in a browser it is a canvas. The same code runs on all three.

```python
# Several apps are alive at once and one is on screen.
#   ^Q      quits the app you are looking at (same as the red x)
#   ^Tab    moves to the next one, wrapping, the REPL included
# The REPL is app #0 — the thing there is nothing to quit to, which is
# why its task-bar button has no close box.

# Reboot the machine. TWO taps in the settings app, and at the prompt it
# returns a message instead of resetting on a build whose `machine` has
# no reset (desktop, web).
reboot()

# Clear the console.
clear

# The coding assistant, in a window. friend("dir") cds there first, the
# way typing `claude` in a terminal means "work here".
friend

# Hand the machine's last app crash to friend for repair — the offer the
# crash handler prints at the prompt.
fix

# TULIP WORLD, the BBS. `world` bare opens the app; the verbs work with
# it never opened, and the answers arrive on a later tick.
world.files(); world.download(3); world.say("hello")
```

The screen an app gets is **not** the whole panel. The task bar owns the
bottom `ui.BAR_H` permanently:

```python
import ui
ui.W        # 1024 — the panel's width
ui.H        # 600  — the PHYSICAL height, which only surfer.init() wants
ui.BAR_H    # 54   — the task bar's strip along the bottom
ui.APP_H    # 546  — ui.H - ui.BAR_H: what an app may draw into

W, H = ui.W, ui.APP_H     # every app starts like this
```

---

## The filesystem and the shell

Every target gets one user directory and boots into it, so a `.py` you
drop there is importable by name.

| | where |
|---|---|
| desktop | `~/.local/share/tulipcc2/` (or `~/Documents/tulipcc2/`) |
| device | `/` — the board's `vfs` FAT partition |
| web | `/tulipcc2/`, on IndexedDB, so files survive a reload |

`pysh` is the shell, and it is always imported at the prompt:

```python
ls                      # bare, no parens — it is an object with a repr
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
fs.setup()              # make it, chdir into it, put it on sys.path (boot does this)
fs.sync()               # web only: flush writes to IndexedDB. A no-op elsewhere.
fs.exists("f.py")
fs.mkdir("d")           # mkdir -p for one component; already-there is success
fs.take_drops()         # web only: take in what was dragged onto the window
```

**On web, dragging a file onto the page saves it** into the working
directory — which is how you get a `.py` or a `.nes` onto a machine that
is a browser tab. A whole folder works too. An existing file is
replaced, and what landed is printed on the console (and put up as a
modal when an app is covering it). Nothing to call: the page does it.
`fs.take_drops()` is the half that moves the files, and returns one
`(name, size, note)` per file.

---

## The editor

`edit()` opens **tulip-pye**, a fork of robert-hh's Micropython-Editor
with syntax colouring, a toolbar and a file dialog.

![editor](img/editor.png)

```python
edit("myapp.py")        # ...or edit() for an empty buffer that asks on save
```

| key | |
|---|---|
| `^S` | save (a named buffer just writes — no prompt) |
| `^Q` | quit (asks in a window if the buffer is dirty) |
| `^O` | open a file into this buffer |
| `^R` | read a file IN at the caret |
| `^F` | find, `^H` replace |
| `^Z` | undo |
| `^V` / `^Y` | page down / up (nano's keys, for a laptop with no PgUp) |
| tab | indent by one unit of 4, and backspace removes all four |

Several editors run at once, each with its own task-bar slot; the bar
draws the filename under the app name so you can tell them apart. A
finger drags the view one line per cell of travel, and letting go puts
the caret where you pointed.

---

## Your first app

Here is a complete Tulip 5 app. It is [`docs/hello.py`](hello.py) in this
repo — put it in your user directory and `import hello`.

![hello](img/hello.png)

```python
# hello.py - the smallest Tulip 5 app that is still a real one.
import surfer
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H permanently, so anything drawn below ui.APP_H is behind it.
W, H = ui.W, ui.APP_H

BG = surfer.rgb(16, 18, 24)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(130, 138, 156)
VAL = surfer.rgb(120, 200, 255)


# An app is a class. Its name on the task bar comes from the class name,
# lower-cased, and everything it wants to remember is an attribute on it
# -- several apps run at once and one of them may be a second copy of
# you, so nothing here is a module-level global.
class Hello(ui.App):

    # build() runs once, while the screen is being made.
    def build(self):
        self.beats = 0
        self.level = 0.5
        # ...and it remembers what it had. load_data returns the default
        # when there is nothing saved yet, and never raises.
        d = self.ui.load_data({})
        self.level = d.get("level", self.level)
        self.beats = d.get("beats", self.beats)

        # THE MACHINE IS ON self.ui: the group to build into, the name,
        # save_data, quit. Six names are reserved -- `ui` and the five
        # hooks -- and every other attribute is yours.
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.label("hello, tulip", 40, 36, INK, ui.FONT_BIG))
        self.ui.add(surfer.label("a slider, a button and a beating dot",
                                 40, 76, DIM, ui.FONT_SMALL))

        self.readout = surfer.label("", 40, 300, VAL, ui.FONT_MID)
        self.ui.add(self.readout)

        # A slider is VERTICAL when it is taller than it is wide,
        # horizontal when it is wider. The shape is the orientation;
        # there is no flag.
        self.slider = surfer.slider(40, 130, 320, 40)
        self.ui.add(self.slider)
        self.slider.callback = self.moved
        self.slider.value = self.level

        b = surfer.button(40, 200, 160, 48, "reset")
        b.callback = self.reset
        self.ui.add(b)

        # A rect is a node like any other, and moving one is just a
        # position: the compositor repaints what it uncovers.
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
        """Called once a frame while the app is on screen. THE HOST OWNS
        THE LOOP -- an app builds its UI and returns, it never sits in
        `while surfer.tick()`. Return False to quit."""
        self.beats += 1
        n = self.beats // 20 % 8
        self.dot.y_pos = 140 + n * 12
        if self.beats % 20 == 0:
            self.moved(self.slider.value)
        return True

    def closing(self):
        """Going away for good. The other two hooks are activate() (came
        to the front) and deactivate() (went to the back, still alive)."""
        self.ui.save_data({"level": self.level, "beats": self.beats})


# Imported by the launcher (or by `import hello`) -> build and present.
# Run as a script (`micropython hello.py`) -> bring up our own window and
# host the loop ourselves. An app must NOT call surfer.init() when tulip
# is already running: that is the soft-reset path and it invalidates
# every node the host still holds, console included.
if __name__ == "__main__":
    surfer.init(W, ui.H)
Hello().present()
if __name__ == "__main__":
    ui.run_standalone()
```

Four things in there are the whole model, and getting any of them wrong
is the usual way a first app misbehaves:

1. **The host owns the loop.** An app builds its UI and *returns*. It may
   not sit in `while surfer.tick()`, because a loop that never returns is
   a loop no other app can run beside.
2. **`frame` is called once a frame, only while your app is on screen.**
   A backgrounded app is fully suspended — hidden, and `frame` stops
   being called. Return `False` from it to quit.
3. **`surfer.init()` is guarded by `__name__`.** Calling it while a host
   is running is the *soft-reset* path: it tears the scene down and
   invalidates every node the host still holds, console included.
4. **State lives on `self`, not in globals**, because a second instance
   of your app is one launcher tap away and would tread on the first.

---

## The app model

**Subclass `ui.App`.** Your attributes are your own; the machine lives
on `self.ui`.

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

The name comes from the class, lower-cased — `Bounce` is the `bounce`
app in the task bar and `bounce` is what its saved data is keyed by.
`ui.App("another name")` if you want a different one.

**One copy, unless you say otherwise.** Launching an app that is
already running focuses the running one — the launcher, `run()` at the
prompt and the task bar all agree. An app that can genuinely hold
several things at once declares it:

```python
class Myterm(ui.App):
    def __init__(self):
        super().__init__(multi=True)
```

and launching it then opens ANOTHER copy — the editor, ssh, pixie,
files and friend all do this. A multi app owes the bar a second line,
or its slots are identical buttons: `self.ui.retitle("prod1")` — the
server for a terminal, the file for an editor, the folder for a
browser. Set it whenever what the copy holds changes; it dedupes.

Five hooks, all optional, all doing nothing by default:

| | |
|---|---|
| `build(self)` | once, while the screen is being made |
| `frame(self)` | every frame while on screen; `False` quits the app |
| `activate(self)` | came to the front |
| `deactivate(self)` | went to the back, still alive |
| `closing(self)` | going away for good; `False` REFUSES to quit |

`closing` rather than `quit`, because quitting is a thing you *do*
(`self.ui.quit()`) as well as a thing you are told about, and one name
cannot be both.

**Why `self.ui` and not a subclass of UIScreen.** A UIScreen owns
nineteen ordinary names — `name`, `app`, `group`, `game`, `running`,
`active`, `add`, `present`, `quit`, `switch`, `retitle`… — and an app
subclassing it would share one namespace with all of them.
`self.name = "player one"` breaks the task bar; `self.app = "wizard"`
silently corrupts which file your saved data goes in; `self.game` is
both a flag the host reads and the first word anybody writing a game
reaches for. This way six names are reserved — `ui` and the five hooks
— and the rest are yours.

Everything a screen can do is on `self.ui`: `self.ui.add(node)`,
`self.ui.save_data({...})`, `self.ui.retitle("file.py")`,
`self.ui.name`, `self.ui.quit()`.

### The screen underneath

`ui.App` is a thin wrapper over `ui.UIScreen`, which is still there and
still works. Use it directly when you want a screen without a class —
the hooks are then callbacks that take the screen:

```python
import ui

scr = ui.UIScreen("myapp",
                  activate=lambda s: ...,    # came to the front
                  deactivate=lambda s: ...,  # went to the back, still alive
                  quit=lambda s: ...,        # going away for good
                  frame=lambda s: ...,       # once a frame while on screen
                  game=False,                # True: wants the frame-rate lock
                  multi=False)               # True: several copies may run

scr.add(node)              # add to the app's group; add(node, x, y) sets pos too
scr.present()              # make this the app on screen
scr.deactivate()           # off screen, still alive
scr.quit()                 # gone: hooks run, nodes freed, slot released
scr.switch()               # the next app in start order, wrapping
scr.retitle("file.py")     # a second, dim line under the name on the bar
scr.name                   # "myapp", or "myapp 2" for a second instance
scr.app                    # "myapp" always — what saved data is keyed by
```

**EVERY HOOK TAKES THE SCREEN**, including the ones that ignore it —
`def frame(scr)`, `def activate(scr)`, and so on. The `lambda s: ...`
above is not decoration. Assigning after the fact is the same:

```python
scr.frame_cb = frame          # def frame(scr): ...
scr.activate_cb = activate    # def activate(scr): ...
scr.deactivate_cb = deactivate
scr.quit_cb = bye
```

A hook written `def activate():` raises `TypeError: activate() takes 1
positional arguments but 2 were given` — and it raises the moment the
app is switched away from rather than at startup, so it presents as a
switching bug rather than as a typo in the app.

```python
ui.current()               # the UIScreen on screen, or None
ui.apps()                  # every running UIScreen
ui.start("tracker")        # focus it if running, else import it
                           # (a multi=True app opens another copy instead)
ui.run("tracker")          # the same, spelled the way a prompt spells it
ui.available()             # every app the launcher would list
ui.modules()               # everything importable, app or not
ui.is_app("tracker")       # does it follow the protocol?
ui.last_crash()            # what died last: {app, name, tb, n} — or None
ui.repairable("myapp")     # is it a folder here, so something could fix it?
```

**The machine remembers the last app crash.** An exception in an app's
frame or touch handler is caught by the host, printed at the prompt and
quits that app — and `ui.last_crash()` is what is left behind, so a tool
that did not see it happen can still read the traceback. `friend` uses
it to offer a repair, and `fix` at the prompt hands it over. `n` counts
up, so a reader can tell a crash it has already acted on from an
identical one that has just happened again; `ui.clear_crash()` forgets
it.

**An app may REFUSE to quit** by returning `False` from its quit hook —
nothing is torn down and it stays on screen. Exactly one app uses it: the
editor, which puts an unsaved-changes window up and acts on the answer.

**An app may hold `^Q`** by setting a predicate, for when `^Q` is the only
Cancel a modal has:

```python
scr.holds_quit_key = lambda: my_dialog_is_open
```

`^Tab` is never held: switching leaves the app alive and exactly where it
was.

**An app's exception kills THAT APP, not the machine.** The traceback
prints to the console, the app quits, and the screen goes back to the
REPL. It is still a crash — it just costs one app.

---

## Timers that belong to your app

```python
t = self.ui.after(500, fn)          # fn() in half a second of APP time
t = self.ui.soon(fn)                # next frame — the deferral idiom
t = self.ui.every(1000, fn)         # repeats until fn returns False
t.cancel()                          # idempotent; t.active says which

if self.ui.cooldown("hit", 300):    # am I allowed to do this again yet?
    self.bounce(a, b)               # yes — and armed the 300ms lockout
```

These run on **app time**: they freeze while your app is backgrounded,
the way `frame()` does, and they die when it quits — so a callback can
never fire into a destroyed screen. Milliseconds, like `task.after()`.

The split from `task.py`: `task.after()` is the MACHINE's timer — wall
clock, keeps running while you are hidden, survives your quit — which is
right for net callbacks and chrome and wrong for an X mark that should
fade half a second of *gameplay* later. Anything musical is neither:
`synth.Seq` keeps time backgrounded and on the machine's one tempo.

A timer callback fires from the host's tick, **after** surfer's touch
dispatch has returned, so it may destroy nodes — the thing a touch
handler must never do. `self.ui.soon(fn)` from a touch handler is the
ask-then-act rule with a name. Capture loop variables by default
argument (`lambda m=mark: m.destroy()`), or every callback in the loop
shares the last value.

A repeat that comes due late fires ONCE and re-anchors — it never
replays the backlog — and a callback that raises is a crash like any
other: that app quits, the traceback is recorded, `fix` is offered.

---

## Telling the user something

```python
ui.alert("You can only boot 12 Tulip apps.")   # over everything, tap to dismiss
ui.alert_open()                                 # is one up?
ui.dismiss_alert()                              # take it down yourself
```

The machine talking, not an app: no task-bar slot, nothing to switch to,
one at a time. The tap does not destroy it from inside its own handler —
it asks, and the next tick does it, which is the same rule every piece of
chrome here follows.

**There is a ceiling on running apps** — `ui.MAX_APPS`, twelve, which is
two pages of task-bar slots. `ui.start()` refuses past it and puts this
message up rather than doing nothing visible; `ui.full()` is the question
if you want to ask first.

---

## Asking for a file

`ui.pick()` is the machine's one file dialog — the editor, pixie, atlas
and world all open the same one, so use it rather than building a list
of rows.

```python
ui.pick(self.load, title="Open a picture", ok="Open", exts=(".png",))
ui.pick(self.save_into, title="Save where?", ok="Save here",
        exts=(), dirs=True)
```

`on_ok(path)` gets ONE argument, an absolute path — and it is called on
a later tick, never from the touch handler that asked for the dialog,
which is inside the very tree closing it destroys.

- **A tap selects, the button commits.** The caller names that button,
  so it is the point of the dialog. A folder is the exception and
  descends on the tap.
- `exts=None` accepts any file, a tuple accepts those, and `exts=()`
  accepts none — which also stops files being listed, since a dialog
  whose answer is a folder has no use for them.
- `dirs=True` makes the folder you are STANDING IN a valid answer —
  atlas's "Save here", world's "send this folder".
- A file that does not match is shown, and inert: you should be able to
  see the `.png` is there.
- It browses a private path, never `os.chdir`, and `..` stops at your
  user directory (`floor` moves that, `start` picks where it opens).

---

## Saving an app's data

One file per app under `data/`, named after the app, holding a Python
literal you can open in the editor.

```python
scr.save_data({"cc": [1, 2, 3], "on": True})
d = scr.load_data({})          # the default when there is nothing saved
```

```python
import appdata
appdata.save("myapp", obj)     # without a screen — same file
appdata.load("myapp", default)
appdata.forget("myapp")        # delete it; True if there was any
appdata.apps()                 # every app with something saved
appdata.path("myapp")          # "data/myapp.py"
```

Two things to know:

- **Only what `repr` round-trips can be saved** — dicts, lists, tuples,
  strings, numbers, bools, None. An object of your own comes back as
  `<Foo object at 0x…>`, so `save()` checks and refuses rather than
  leaving you a file that only fails next boot.
- **It is keyed by `scr.app`, not `scr.name`.** The bar calls a second
  editor `edit 2`; its settings are still the editor's.

This is *not* `prefs.py`, which is the machine's own settings — fonts,
volume, wifi — read at boot before there is a console.

---

## An app's SHARED data: the World kv store

The same idea one shelf up: `save_data` is this machine's drawer, the
kv store is your app's shelf on TULIP WORLD — a high-score table every
player of your game reads and writes. Keyed by the app's name like
`save_data`, and the name never crosses the API, so your app reaches its
own keys and nobody else's.

```python
import ui

class Brick(ui.App):
    def build(self):
        # who is this machine signed in as? "" when nobody is.
        self.player = ui.world_user()
        # read the table — value arrives LATER, in the callback
        self.ui.kv_get("high_scores", done=self.got_scores)

    def got_scores(self, value, err):
        # value: whatever was last set; None if nobody ever has.
        # err: None, or "not connected" (offline), or a sentence.
        self.scores = value or {}

    def game_over(self, score):
        if not self.player:
            return   # offer ui.world_login() instead — see below
        self.scores[self.player] = max(score,
                                       self.scores.get(self.player, 0))
        self.ui.kv_set("high_scores", self.scores,
                       done=lambda err: None)
```

The contract, all of it:

- **Nothing blocks, ever.** Both calls return at once and the answer
  lands in `done` on a later tick, so they are safe in `build()`, in a
  `frame()`, anywhere. A machine that is knowably offline answers
  *immediately* with `err = "not connected"` — a game-over screen never
  stalls on a socket. Cope with the error by carrying on; scores that
  did not save is not a crash.
- **Values are JSON** — dicts, lists, strings, numbers, bools, None.
  16 KB per value, 64 keys per app; both refuse rather than truncate.
- **Reading is open; writing needs a signed-in machine** (`kv_set`
  answers `"not signed in"` without a round trip). That is the hook for
  the classic screen: *"Log in to save your high score!"* — a **nah**
  button that does nothing and a **sure** button that calls
  `ui.world_login()`, which opens the settings app on its World tab,
  where accounts live. Safe to call straight from the button's own
  callback; it defers the app switch itself.
- **High scores are a CONVENTION, and every game should follow it**: the
  key is `"high_scores"` and the value is a dict of player name to that
  player's best score — `{"douglas": 4200, "brian": 3100}` — exactly
  what the example above reads and writes. One shape means every
  game's table works the same way, the dashboard can read any of them,
  and a second copy of your game keeps the first one's scores. A dict
  rather than a list of entries because a name can only hold one best
  score (writing is `max()`, never append), and the top of the table is
  one line: `sorted(self.scores.items(), key=lambda kv: -kv[1])[:5]`.
  Do not invent a `"global_high_score"` number beside it — the highest
  value in `"high_scores"` already is one.

```python
ui.world_user()     # the signed-in TULIP WORLD name, or "" — instant
ui.world_login()    # settings, open on the World (account) tab
ui.open_settings()  # ...or plain settings, any page
ui.world_scores("plop_splat", done)   # ANOTHER app's high_scores table
```

`world_scores` is the one read that crosses apps, and it exists because
`self.ui.kv_get` deliberately cannot: the screen's calls are keyed to
the calling app so a typo never lands in somebody else's drawer, which
also means a leaderboard VIEWER — an app whose whole job is reading
every game's table — needs a door with the app name on it. Read-only,
and only for the conventional `"high_scores"` key.

---

## An app's pictures

The PNGs in the app's own folder, beside `main.py`:

```python
import art

self.ui.add(art.node("NM4KP.png", 100, 80))   # a sprite
self.ui.add(art.node("7QW3Z.png", 40, 200))   # ...and this one WALKS
```

**A PICTURE IS NAMED AFTER THE SPRITE IT IS**, not after what you were
going to call it. `NM4KP` is the id atlas prints under the picture and
the first column a Kenney search answers with; `art.node` opens a file
like any other, so a name of your own works — but nothing else will
know what it is. Thirty-one files in that library are called
`tile_0106.png` and one of them is a slice of pizza, so a folder named
that way cannot say which picture it holds, and two sprites from two
packs collide on one name. Give a readable name to the CONSTANT
instead:

```python
SHIP, WALKER = "NM4KP.png", "7QW3Z.png"
```

**One call, and the file decides which kind it is.** `art.node()` reads
the PNG's own `Animation` chunk and gives you a playing
`surfer.filmstrip` when there is one and a plain `surfer.sprite` when
there is not — so drawing a walk cycle and drawing a rock are the same
line of code. That is what makes Tulip Friend able to ask for "an
animated walking guy" and use the answer without knowing what came back.

```python
art.image("NM4KP.png")     # the surfer Image, decoded once and cached
art.frames("7QW3Z.png")    # 5 -- or 1 for an ordinary picture
art.load("NM4KP.png")      # the raw bytes
art.forget()               # free the pixels (detach the nodes FIRST)
```

**A bare sprite sheet with no Animation chunk** — what Piskel and most
editors export — plays too, when the CALLER says how to cut it:

```python
guy = art.image_anim("sheet.png", 24, 24, fps=12)   # 24x24 frames
self.ui.add(guy)
```

The frame height defaults to the image's (one row); give both and a
grid sheet (columns x rows) plays row-major. Or open it in `pixie` and
press `Cels` to write the count into the file once, after which plain
`art.node()` is enough.

Images are cached and never freed on their own, `appicon`'s rule: a
surfer Image is not released when Python drops it. It looks in the
folder `ui` launched, then the working directory, then `sys.path`.

## An app's icon

Every app has a 32x32 picture: in the launcher list, on the left of its
task-bar button, and beside it on the TULIP WORLD board. The shipped ones
are baked into one atlas. **Yours goes in one place and there is no
other:**

```
myapp/
  main.py
  icon.png         <- 32x32, with an ALPHA CHANNEL
```

An app is a FOLDER — `ui.app_folder` runs `myapp/main.py`, Tulip Friend
writes that shape and World sends it — so its picture lives in the folder
with everything else it owns. A single loose `myapp.py` has no icon,
because it has nowhere to keep one; give it a folder and it has.

It used to also accept `myapp.png` beside the `.py` and `icons/myapp.png`.
Both are gone. Three spellings of one thing meant this paragraph had a
"works too" and a "looked at first" in it, and three `open()` calls per
app on every task-bar rebuild.

```python
import appicon

appicon.SIZE                              # 32
appicon.have("solitaire")                 # is there one?
n = appicon.node("solitaire", 8, 8)       # a sprite node, or None
n = appicon.node("nosuch", 8, 8, default=True)   # ...or a generic folder
```

Two things worth knowing:

- **Alpha, or it reads as a sticker.** The bar is a bevelled grey plate,
  and these sit on it. A white silhouette is a bad idea for the same
  reason — it disappears.
- **A PNG that is not 32x32 is scaled, not refused.** That costs a
  transformed blit where the baked ones cost a plain one, so bake yours
  at 32 if you care. It is keyed by the MODULE name, like `save_data` —
  the bar calls a second editor `edit 2` and its icon is still the
  editor's.

---

## Drawing

surfer is a retained-mode scene graph. You make nodes, add them to a
parent, and the compositor repaints only what changed. **There is no
draw-this-now call**: moving a node is a position change, and the
compositor repaints what it uncovers.

```python
import surfer

surfer.screen()                     # the root node
surfer.rgb(r, g, b)                 # a packed colour

g = surfer.group(x, y)              # positions its children; draws nothing
g.set_clip(w, h)                    # ...and now it clips AND is hittable
r = surfer.rect(x, y, w, h, color)
s = surfer.sprite(img, x, y)
l = surfer.label("text", x, y, color, font)
tg = surfer.textgrid(cols, rows, fg, bg, font)
sv = surfer.scrollview(x, y, w, h)  # drag/flick with momentum
ly = surfer.layer(img, x, y, view_w)   # a window onto a wide image
```

Every node:

```python
n.x_pos, n.y_pos          # position, settable — INTEGERS, see below
n.w, n.h                  # size — READ ONLY (a rect cannot be resized)
n.hidden = True           # WRITE ONLY: you cannot read back what is up
n.add(child)
n.detach()                # take it out of the tree, keep it alive
n.destroy()
n.damage()                # force a repaint (after retinting, say)
n.hits(other)             # COLLISION detection: do the two nodes overlap
                          # ON THE INK? Boxes first, then a sprite or
                          # filmstrip answers from its image's alpha, so
                          # transparent pixels do not collide — a sword
                          # collides where it is drawn, not at the empty
                          # corner of its square. Use this, never your
                          # own rectangle arithmetic: x_pos is parent-
                          # relative, hits() is absolute, and a hidden
                          # node correctly never collides
n.on_touch = fn           # fn(phase, x, y); phase is TOUCH_DOWN/MOVE/UP
n.set_color(c)            # RECTS only — a silent no-op on a label
n.set_text("...")         # labels
```

Five rules that account for most surprises:

- **A hit walks UP from the topmost node.** A handler on a full-screen
  rect *behind* some cards never fires — it is their sibling, not their
  ancestor. Put the handler on a common ancestor group.
- **A row of things you can tap is a GROUP with the handler on the
  group**, sized with `set_clip` — not a rect with labels stacked on top,
  which leaves the labels dead and only the gaps clickable.
- **A label's colour is baked when the node is made.** `set_color` guards
  on node type and silently does nothing to a label. If a colour must
  change, put it in a rect.
- **`hidden` is write-only.** Remember what you put up.
- **A node cannot be resized.** Show and hide N of them instead.
- **A rect node is OPAQUE, always.** Its colour is a plain rgb int and
  takes no alpha. A translucent anything is pixels, not a node: draw it
  into an ARGB image and show that on a sprite — the recipe opens the
  Images section below.
- **HITBOXES are native now** — see the Hitboxes section below. (The
  older idiom, a clipped GROUP as an invisible box collider, still
  works and is still the answer on a build without `sprite.hitboxes`:
  a group draws nothing and collides as its clip box.)

---

## Hitboxes

A sprite or filmstrip carries its own collision rects, and they RIDE
THE TRANSFORM: a box authored on the head stays on the head through
every `mirror_x` and quarter turn, with no app arithmetic — the whole
class of "reposition the hitbox when the sprite flips" code is gone.

```python
kitty = art.node("kitty.png", 0, 0)
head = kitty.hitboxes.add(0, 8, 8, 8)   # -> a Hitbox OBJECT, not an int
head.index                              # ...which knows its place: what
                                        # hits() reports it as
                                        # (offsets: the UNROTATED frame)
back = kitty.hitboxes.add(-16, 8, 8, 8) # negative / past w-h is legal:
                                        # a reach outside the picture
len(kitty.hitboxes)                     # 2
kitty.hitboxes[0].x = 4                 # edit in place
head.visible = True                     # debug outline, drawn for you
head.visible_color = surfer.rgb(0, 255, 0)   # default white
back.remove()                           # later boxes shift down
kitty.hitboxes.clear()

which = kitty.hits(food)                # a TUPLE of hit indices: (0,)
if kitty.hits(food): ...                # ...so `if` works exactly as before
```

The contract, all of it:

- **While a node has hitboxes they ARE its collision shape** — its own
  box and ink stop mattering, and the OTHER node's ink still counts, so
  a box only hits an edible where the edible is drawn.
- **`hits()` returns the indices** (a tuple, empty = falsy) when the
  receiver has hitboxes, and the plain bool it always did when it has
  none. Truthiness is identical either way. Correlate with
  `item.index` — and note `remove()` shifts later boxes down, so
  re-read `n.hitboxes[i]` after a removal rather than holding old
  items.
- **Offsets are authored in the unrotated source frame** and mapped
  through the transform with the same arithmetic the ink mask uses, so
  what collides is what is drawn.
- **Debug outlines are real nodes**, built and moved for you on the
  mutations that move things; they follow a parent group for free and
  cost nothing when not visible. At most 32 boxes per node.
- **The PNG can carry them**: a `Hitboxes` tEXt chunk beside the
  `Animation` one (`anim.tag_hitboxes(data, [(x, y, w, h), ...])` /
  `anim.hitboxes(data)`), and `art.node()` applies it automatically —
  boxes drawn once in an editor collide in every app that draws the
  file. An app that wants different ones calls `.clear()` and adds its
  own.

---

## Images and shapes

**Two different things get called "drawing", and telling them apart
answers most questions about alpha.**

1. **A NODE** — `surfer.rect(x, y, w, h, color)` and friends — is a
   thing IN THE SCENE, composited every frame. A rect node is a solid,
   OPAQUE rectangle, always: its colour is a plain `surfer.rgb(r, g,
   b)` int, it takes no alpha, and passing it a `(colour, alpha)`
   tuple is a TypeError. That is not a gap — a rect node is the hal's
   plain fill, the cheapest pixel there is.
2. **DRAWING INTO AN IMAGE** — `img.fill`, `img.circle`, `img.poly`
   and the rest below — writes PIXELS into a buffer, once, at load
   time. The image is not on screen until a `surfer.sprite(img, x, y)`
   shows it. This is where alpha lives: an ARGB image carries per-
   pixel transparency, and the shape calls can paint with it.

So the answer to "how do I make a semi-transparent rectangle?" is:
draw one into an ARGB image and show it on a sprite —

```python
img = surfer.image_new(48, 48, True)          # True = ARGB, with alpha
img.poly([(0, 0), (48, 0), (48, 48), (0, 48)],
         (surfer.rgb(0, 0, 255), 140))        # a (colour, alpha) PAINT
# 140, not 127, if this box also COLLIDES: hits() counts pixels with
# alpha >= 128, so at 127 a hitbox is half-visible and hits nothing.
box = surfer.sprite(img, x, y)                # ...and THIS goes on screen
```

(There is no `img.rect` — a rectangle is `poly` with four corners, or
`fill`'s region form below when it can be opaque.)

Images are made once, drawn into once, and then blitted. **Never draw
into an image in the frame path.**

```python
img = surfer.image(png_bytes)          # decode a PNG (at load time!)
img = surfer.image(bytes, True)        # ...as an A8 tintable mask
# `image()` DECODES png bytes; `image_new()` makes a blank one to draw
# into. Confusing them gives "TypeError: object with buffer protocol
# required", which does not name either.
img = surfer.image_new(w, h)           # 0/False = opaque 565
img = surfer.image_new(w, h, True)     # ARGB, with alpha
img = surfer.image_new(w, h, surfer.A8)   # a tintable mask
img.w, img.h
img.destroy()
```

**The SHAPE calls take a "paint"; `fill` and `blit` do not.** A paint
is a colour, a `(colour, alpha)` pair (0..255), or two gradient stops;
a COLOUR is always `surfer.rgb(r, g, b)` — three arguments, and
`surfer.rgb(r, g, b, a)` is a TypeError, the first thing anybody
tries. The shapes composite, anti-aliased, so they can lay 50% blue
OVER what is there. `fill` is different in kind: it *overwrites* raw
pixels with an opaque colour — no paint, no blending — and its region
form is the workhorse rectangle when transparency is not needed:

```python
img.fill(color)                            # the whole image
img.fill(color, x, y, w, h)                # one rectangle of it, opaque
# paint = color | (color, alpha) | ((x0,y0,c0[,a0]), (x1,y1,c1[,a1]))
# PAINT FIRST, then an OPTIONAL width. Leaving the width off gives a
# filled shape (a 1px line for the two line calls).
img.poly([(x, y), ...], paint)             # filled, anti-aliased
img.line(x0, y0, x1, y1, paint, width=1)
img.lines([(x, y), ...], paint, width=1)
img.circle(cx, cy, r, paint, width=0)      # width 0 / omitted = filled
img.ellipse(cx, cy, rx, ry, paint, width=0)
img.bezier([(x0,y0), (x1,y1), (x2,y2), (x3,y3)], paint, width=1)  # 3 or 4 points
img.blit(src, x, y)                        # composites src's own alpha

sp = surfer.sprite(img, x, y)
sp.set_src(x, y, w, h)                 # pick a cell out of an atlas
sp.scale = 2.0                         # uniform, 1/16..16
sp.rot = 90                            # quarter turns only
sp.tint = surfer.rgb(255, 0, 0)        # A8 images only
sp.mirror_x = True

sp.opacity = 0.4                       # 0.0 gone .. 1.0 solid
sp.fade_out(300)                       # ...or over 300 ms
sp.fade_in(300)
sp.fade_to(0.4, 200)
sp.fade_cancel()
sp.fading                              # is a fade running (read-only)
```

**ANY OF THOSE FOUR PROPERTIES TWEENS**, not just opacity:

```python
sp.tween("x_pos", 300, 1000, ease="out")   # to 300 over a second
sp.tween("scale", 2.0, 400, ease="in_out")
sp.tween("opacity", 0.0, 300)              # what fade_out is
sp.tween("y_pos", 40, 600, start=200)      # start= overrides where it begins
sp.tween_cancel("x_pos")                   # or tween_cancel() for all
sp.tweening("x_pos")                       # or tweening() for any
```

`prop` is a STRING and has to be: `sp.tween(sp.x_pos, ...)` is the
spelling everybody tries first and it hands over the integer 40, not the
slot it came from — Python cannot pass one by reference. `to` is in the
property's own units (pixels, 0..1, a multiplier). `ease` is `linear`
(default), `in`, `out` or `in_out`.

**SEVERAL RUN AT ONCE ON ONE NODE** — a dying enemy drifts up and fades,
which is two tweens — and a direct write cancels only that property's
tween, so moving something does not stop it fading. A group has a
position and no opacity or scale, so it can tween the first and RAISES
on the others. There is no `"rot"`: quarter turns are all the hardware
does, so a smooth rotate would be a four-frame flip-book, and asking
raises with that sentence.

**A VALUE NO NODE CARRIES** — your own angle, a volume, a colour
channel — uses the app's tween instead, which runs in Python on the
screen's timers and freezes with the app:

```python
self.ui.tween(0, 360, 1000, lambda v: setattr(self, "angle", v))
```

Node properties in C (no Python per frame, keeps running while
backgrounded), everything else in Python. Both land exactly on the end
value; neither needs anything in `frame()`.

**FADING IS `opacity`, AND IT IS NOT `beatexport`'s `fade_out`.** That
one ramps a BEAT's volume; this one is a picture's alpha. They are
unrelated and searching the corpus for "fade" finds both, so check which
object you have in your hand.

`opacity` multiplies everything the node draws, and `fade_out(ms)` &co
tween it from surfer's own tick — so an app writes one line and never
holds a clock, and the fade finishes rather than freezing when the app
is backgrounded. Writing `opacity` directly CANCELS a running fade,
which is what makes grabbing a slider mid-tween do what it looks like.

**IT IS THE NODES THAT DRAW A PICTURE**: sprite, filmstrip, ninepatch,
layer and label. A **group cannot fade and RAISES** — fading a group
needs an offscreen render target, and blending each child separately
gets the overlaps wrong, so fade the children. A rect and a textgrid
cannot either; they are solid fills with no opacity. Reads are lenient
and answer 1.0 on anything.

It is VISUAL ONLY — hit testing and `overlaps()` ignore it, so a fade
cannot change what a finger does halfway through. `hidden` is still what
takes a node out of both. And it multiplies the art's OWN alpha rather
than tinting: a multicolour sprite keeps its colours all the way down.

```python
sp.opacity = 0.5                 # a real sprite stays itself, half there
title.fade_in(400)               # a label fades: its glyphs are blends
enemy.fade_out(250)              # ...and dead things leave politely
```

Do not pre-bake alpha-scaled copies of an image to fade it. It was
measured against `opacity` on a 128x128 sprite over the same scene —
8.396 ms/frame against 8.335, i.e. no difference — for 704 KB of extra
image memory, because both are non-opaque and take the identical
compositor path.

**A NODE'S POSITION IS AN INTEGER.** `n.x_pos = 3.7` raises `TypeError:
can't convert float to int` — and animation code naturally carries a
float speed, so this is the commonest way a working-looking app dies on
its first frame. Keep the float in your own state and round on the way
out:

```python
st["x"] += st["vx"]              # float, yours
node.x_pos = int(st["x"])        # int, the node's
```

Reading `n.x_pos` back gives you the integer, so `n.x_pos += 0.5` is the
same bug written shorter — it never moves, and then it raises.

**A8 is the trick worth knowing.** An A8 image is a silhouette whose
`tint` colours it, so one asset is every colour on the panel and a
retint costs a repaint and no pixels. What it costs is *shading*: alpha
is coverage, not lightness, so a dark rim becomes see-through rather than
dark. A8 art is drawn for a dark background.

`rally` draws all fifteen of its card faces this way at load time, from
shape calls into one atlas image — no art files at all:

![rally](img/rally.png)

---

## Fonts and text

Tulip 5 ships **no fonts of its own**. Every face is a surfer built-in
reached by name, and the house faces live in one place, `ui.py`, so that
changing the house style is a single edit.

```python
ui.FONT_SMALL   # "ui12"    Roboto, antialiased
ui.FONT_MID     # "ui16"
ui.FONT_BIG     # "ui28"
ui.FONT_MONO    # "mono16"  JetBrains Mono — the console and the editor

surfer.fonts()          # every registered face
surfer.fonts(True)      # ...the monospace subset
f = surfer.font("mono16")
f.cell_w, f.cell_h      # a mono face's cell — compute layouts FROM this
surfer.widget_font("ui12")   # the face buttons and dropdowns draw with
```

![fontshow](img/fontshow.png)

**Centre labels by measuring them.** A label node carries the width of
its own text once built, so `x = cx - n.w // 2` is exact at any face.
Estimating px-per-glyph works right up until the house font changes.

**BIG CHUNKY TEXT is a BAKE, not a bigger label.** A label cannot
scale — text nodes have no transform — but a string can be baked into
an ARGB image and shown on a sprite, and a sprite scales on the
compositor's own path (the PPA's hardware block on the device):

```python
img = surfer.text_image("GAME OVER", surfer.rgb(255, 60, 60), ui.FONT_BIG)
sp = surfer.sprite(img, 200, 180)
sp.scale = 4.0                  # chunky: whole multiples stay crisp
self.ui.add(sp)
```

`text_image(str, color, font, wrap_w)` renders exactly what a label
would — colour, wrap, emoji fallback included — into an image that is
YOURS: destroy it when its sprites are gone (sprites first, then the
image), and note whole-number scales keep pixel edges crisp where
fractional ones resample.

A **textgrid** is a grid of character cells — the console and the editor
are both one. It sizes its cell from `M`, so it refuses a proportional
face.

```python
tg = surfer.textgrid(cols, rows, fg, bg, "mono16")
tg.set_cell(col, row, "x", fg, bg)
tg.set_cells(col, row, "a whole run", fg, bg)   # one call, ~4x faster
tg.set_colors(fg, bg)
tg.grid_scroll(rows)
tg.scrollback(10)          # keep 10 screens of history
tg.view(), tg.history()
```

`tracker` is *all* textgrid — one grid node and a backing rect, no widget
anywhere, because a tracker's screen genuinely is a grid of text:

![tracker](img/tracker.png)

**Emoji are characters.** `surfer.emoji("fire")` gives you the
CHARACTER, so it concatenates into any label or textgrid — emoji are a
fallback *face*, found for a codepoint no text face carries, so nothing
learns a second way to draw a picture:

```python
surfer.label("build " + surfer.emoji("check"), 10, 10, INK, ui.FONT_MID)
tg.set_row(0, "shipped " + surfer.emoji("rocket"))
```

An emoji is square and a cell is not, so it owns TWO cells in a
textgrid. `set_row` advances by display width; `set_cells` does not —
its callers keep their own column arithmetic (`files` counts the cells
itself). `fontshow`'s third tab is the whole set, searchable, with a
specimen of each picture beside every face the build has.

---

## Widgets

The widget set is deliberately small and does not grow casually. Every
one reports through `.callback` and holds its state in `.value`.

![widgets](img/widgets.png)

```python
b  = surfer.button(x, y, w, h, "label")   # .callback(True) on release; .label
c  = surfer.checkbox(x, y)                # .value is a bool
sl = surfer.slider(x, y, w, h)            # .value 0..1 float
kn = surfer.knob(x, y, size)              # .value 0..1; size < 52 gets the small art
dd = surfer.dropdown(x, y, w, ["a", "b"]) # .value is the index
sb = surfer.scrollbar(x, y, length, True)   # True = vertical (positional)
ti = surfer.textinput(x, y, w, color, font)
ld = surfer.led(x, y, color)              # .value is a BRIGHTNESS, so a blink can fade
se = surfer.selector(x, y, n)             # a knob with n detents; .value is an index
cp = surfer.colorpicker(x, y, size)       # .value is a packed colour

w.callback = fn            # fn(value)
w.value = 0.5
w.color = surfer.rgb(...)  # knob, selector, slider cap, led — one A8 asset, any colour
w.node                     # the underlying node: w.node.hidden = True
scr.add(w)                 # widgets go on a screen like nodes
```

**Orientation is the shape, not a flag.** `slider(x, y, 240, 40)` is
horizontal; `slider(x, y, 40, 240)` is vertical. And a cross-axis
narrower than 30px gets the *compact* art — a thin bar with a small
handle — for dense panels.

**The declared size is the grab area.** A slider clips its group to the
width you asked for, so that number is a *touch* number first. On the
169dpi panel a pixel is 0.15mm, and the guidelines are Apple's 6.9mm and
Google's 9.0mm — so a 24px control is 3.6mm and too small to hit,
however aimable it looks in the SDL window at 110dpi. **The desktop
window is always coarser than the panel, so chrome that feels fine under
a mouse is not evidence.** `SURF_NATIVE=1` gets closer.

A **textinput** draws the text and nothing else — no box, no border — so
a field in practice is a rect with one of these on top:

```python
ti.text, ti.caret
ti.focus(True)
ti.mask = "*"              # a password field; the buffer is untouched
for k in surfer.keys():
    if not ti.key(k):      # returns False if it did not consume the event
        ...                # ...so Enter and hotkeys fall through to you
```

---

## Radio: one of N

```python
r = surfer.radio(x, y, ("Automatically", "When scrolling", "Always"))
row = surfer.radio(x, y, ("AMY out", "Audio in"), False)   # ...or a row
scr.add(r)
r.value = 1                    # ...set it yourself (no callback)
r.callback = lambda i: print("chose", i)
row.node.w                     # a ROW is as wide as its labels: ask
```

The checkbox's sibling: a checkbox answers yes/no about itself, a radio
answers "which one" for a group. Vertical by default; pass False for a
row. `audioview`'s source switch and the `widgets` sheet both use it.

---

## Tabs

```python
t = surfer.tabs(x, y, w, h, ("Fonts", "Colours", "Synth"), 40,  # 40 = strip
                PAGE_BG, DARKER)      # the current tab's colour, and the rest
scr.add(t)
page = t.page(0)                # a group to fill; the widget hides the rest
page.add(surfer.label("hello", 20, 20, INK))
t.value = 2                     # ...set it yourself (no callback)
t.callback = lambda i: print("page", i)
t.set_label(0, "Faces")
```

`h` is the WHOLE height, tab strip included — a page gets `h - tab_h`,
which is what you know when you are laying a panel out.

**Pass your page's own background as the tab colour.** A tab is rounded
on top and flat at the foot, so drawing the current one in the page's
colour is what makes the two read as one object; anything else reads as a
button standing near a panel. `t.color = c` moves it later (for a theme),
and the label on the current tab is drawn brighter than the rest. **Nothing you
write ever touches `hidden`**: that is the point of it being a widget,
since `hidden` cannot be read back off a node and a caller doing this by
hand keeps its own shadow of which page is up. `settings` is the app it
was built for.

---

## Input

**Input goes to the app on screen**, and taking it is that app's choice —
every app drains the same queue.

```python
for kind, text, shift, ctrl in surfer.keys():
    if kind == surfer.KEY_TEXT:
        print(text)
    elif kind == surfer.KEY_LEFT:
        ...
# KEY_TEXT LEFT RIGHT UP DOWN PGUP PGDN HOME END BACKSPACE DELETE ENTER

surfer.keys_held()          # what is down right now
surfer.has_touch()
surfer.touches()            # ((id, x, y), ...) — up to 5 contacts, stable ids
```

**`ctrl+LETTER never sets `ctrl`.`** It arrives as `KEY_TEXT` holding its
control character — `^S` is `"\x13"` — which is what a terminal puts on
the wire and what the REPL and the editor already read. The flag is for
the keys that have no control character of their own: ctrl+Delete,
ctrl+arrow, ctrl+Home/End, ctrl+PgUp/PgDn. Before it existed those were
indistinguishable from the bare key, so an app simply could not bind
them.

The tuple **was three elements**. `kind, text, shift = k` raises now —
unpack the full width, or index.

Touch reaches widgets and node handlers as single-pointer events:

```python
def on_touch(phase, x, y):
    if phase == surfer.TOUCH_DOWN:
        ...
    # TOUCH_MOVE, TOUCH_UP
node.on_touch = on_touch
```

**Widgets are multitouch.** Capture is per CONTACT, so three fingers on
three sliders is three independent drags — the panel follows five at
once. A widget itself follows one finger: it claims the first contact
that presses it and ignores the rest until that one lifts, the way a
physical control does.

The `on_touch` callback stays `fn(phase, x, y)` — three arguments, no
contact id. Adding one would break every existing handler, and the place
multitouch pays is dispatch, which is C. Python that wants per-finger
data reads `surfer.touches()`, which reports every contact with its id
already; `paint` and `voices`' keyboard both work that way.

Gamepads — USB XInput and the i2c Qw/ST Pad — merge with the keyboard
onto four pad slots:

![padtest](img/padtest.png)

```python
p = surfer.pad(0)
p.up, p.down, p.left, p.right, p.a, p.b, p.x, p.y
p.start, p.select, p.l, p.r
p.lx, p.ly, p.rx, p.ry      # analog sticks
surfer.pad_keys(0)          # which slot the keyboard feeds (arrows + WASD)

cur = ui.PadCursor()        # a d-pad as arrow-key events, for text apps
for k in cur.poll():        # ...shaped exactly like surfer.keys() tuples
    ...
```

---

## Sound

AMY is the synth. **Its numbers are global** — synths, oscillators and
sequencer slots are machine-wide — and several apps are alive at once, so
`synth.py` hands them out rather than letting apps hardcode them.

![gamma9001](img/gamma9001.png)

```python
import synth

snd  = synth.Group("myapp")            # one app's holdings, under one name
bass = snd.Synth(polyphony=2, patch=1) # an AMY instrument
drums = snd.DrumSynth(kit=0)           # a drum KIT: the note picks the drum
clap = snd.DrumHitSynth("TR-808 Clap") # ...or ONE sample, played by hit()
oscs = snd.Oscs(7)                     # 7 oscs inside one private synth
song = snd.Seq(64)                     # sequencer slots
tk   = snd.Ticks(schedule, ahead=48)   # ...ask me what to play, in time

class Myapp(ui.App):
    def activate(self):     snd.unmute()
    def deactivate(self):   snd.mute()
    def closing(self):      snd.release()
```

Those three hooks are the point, and `unmute` really is the mirror of
`mute`: a `Seq` remembers every event it wrote and puts it back, `Oscs`
accumulates what each osc has been told, `Synth` restores its level.

```python
bass.send(note=60, vel=1)      # ...and every other amy keyword
bass.all_off()
bass.set_level(0.8)

drums.send(note=36, vel=1)     # the kick; note picks the DRUM, not a pitch
drums.set_kit(1)               # change kits live (index, or patch 384+)

oscs.send(0, wave=synth.amy.NOISE, freq=200)
oscs.off(0)
oscs.all_off()

song.set(0, tick=0, period=16, note=36, vel=1)   # one event in slot 0
song.set_many(1, [dict(note=60, vel=1),          # ONE slot, several
                  dict(note=64, vel=1)],         # messages — a chord
              tick=0, period=16)
song.clear(0)
song.clear_all()

synth.send(volume=1.0)         # what is genuinely machine-wide
synth.tempo()                  # READ the machine's tempo and adopt it
synth.tempo(120)               # ...only a tempo control should set it
synth.adopt(10)                # share one of AMY's standing synths
synth.report()                 # who holds what
synth.ticks_ms(), synth.seq_tick()
synth.soon(), synth.ms_ticks(45)     # scheduling a sound — see below
synth.patch(dict(osc=0, wave=synth.amy.PULSE))
synth.amy_state(17), synth.bus_line(17), synth.fx_level(17)
synth.live(), synth.limits()
```

Rules that are easy to break and hard to notice:

- **A music box does not stop when you switch away from it.** Load a drum
  machine and a bass line and they run together, on one clock, while you
  are off in the REPL. Games and instruments *do* stop — a held note is
  not music anyone asked to keep hearing.
- **Never `sequencer_run=0`.** That stops the whole machine, including
  every other app's pattern. Mute your own `Seq` instead.
- **Slots are the scarce thing, not messages.** One tag can fire several
  messages — that is what `set_many()` is — so a chord, or a note plus
  the filter move that shapes it, costs one slot rather than three. Reach
  for it whenever events share a tick.
- **There is one tempo.** Read it with `synth.tempo()` and adopt it;
  do not re-assert your own on activate, or switching windows drags the
  tempo around.
- **A drum kit is a `DrumSynth`**, as many as you like, each on its own
  number — NOT a bare `Synth(patch=384)`. A kit carries the flags that
  make it one inside its patch string, and amy applies an event's own
  `synth_flags` AFTER the patch load; `Synth`'s reconfigure always
  states flags, so a bare `patch=` strips the kit's and its notes play
  as PITCH on the first drum instead of picking drums. `DrumSynth`
  re-states the kit bits on every reconfigure, and takes a kit index
  or a raw patch number alike (`kit % 384`).
- **A drum MACHINE wants `DrumHitSynth`, not a kit**, and the question
  that decides it is whether the NOTE picks the sound or the CHANNEL
  does. A kit is one instrument played by note — right for a keyboard
  or a MIDI file. A pad grid or a track-per-sound wants one sample per
  channel, which is what this is:

  ```python
  clap = snd.DrumHitSynth("TR-808 Clap")   # by name, or by preset number
  clap.hit()                               # at the sample's own pitch
  clap.hit(vel=0.8, pan=-0.4, pitch=-5)    # pitch is semitones off root
  clap.set_sample("909CLAP")               # live
  clap.note()                              # the note, for a Seq event
  ```

  `synth.drum_hits()` is the catalogue an app draws its chooser from —
  all 155 samples, or one bank's — with `synth.drum_hit_banks()` and
  `synth.drum_hit_info(which)` beside it. Read those rather than
  carrying a copy of the table.

  A kit cannot do this job at all: its note is spoken for, so you can
  never ask it for a particular sample, and the kits between them reach
  only 96 of the 155. Sending a sample number as the note to a kit is
  the classic mistake — it is a legal note, so it plays a *different*
  drum, resampled far below its root: low and ringing for seconds. And
  a sample's ROOT is not always 60 (there are 26 different ones here),
  which is the other half of why this is a class and not a snippet.
- **A note you cannot write down in advance wants `Ticks`.** `Seq` plays
  a pattern; this asks your app what to play, on the machine's clock,
  for ever — the shape a probability, a generative rule or an improvised
  line needs, because a sequencer tag either fires or it does not and
  there is no randomness in it.

  ```python
  def schedule(t0, t1):
      """every tick in [t0, t1) is still in the FUTURE — write into it"""
      for t in range(t0, t1):
          if t % 12 == 0 and random.random() < 0.5:
              song.oneshot(next_slot(), t, synth=clap.number,
                           note=clap.note(), vel=1)

  tk = snd.Ticks(schedule, ahead=48)   # 48 PPQ, so 48 is a quarter note
  tk.mute()                            # stop scheduling; unmute re-anchors
  ```

  **A handler SCHEDULES; it does not sound.** It is called from the
  frame loop, so a `hit()` inside it lands with frame jitter and you
  have hand-rolled a clock again. It is handed a window that has not
  happened yet, and writes `Seq.oneshot()` into it — where being early
  by a frame or by ten costs nothing at all.

  `ahead` is your whole latency: an edit to the pattern lands that late,
  so make it as short as the worst frame the machine will have and no
  shorter. A quarter note is half a second at 120 BPM against a 17 ms
  frame. Below `synth`'s write lead it raises rather than quietly
  scheduling into the past.

  Two things fall out of it. It is polled from tulip's **host** tick, so
  it keeps running while your app is off screen — the code deciding the
  music does not stop just because `frame()` did. And **nothing is
  pre-written**, so nothing goes stale: change a probability, a pattern
  length or a sample and it simply applies one window later, with no
  invalidation to track. A stall longer than `ahead` drops the ticks it
  slept through rather than replaying them; a sequencer that catches up
  stutters.
- **A SOUND EFFECT is a `Synth` subclass with a `play()`** — a coin, a
  laser, a door. `DrumHitSynth` is the same shape one step further on.

  ```python
  snd = synth.Group("coingame")        # module level, above the class

  class Coin(synth.Synth):
      def __init__(self):
          super().__init__(polyphony=1, tag=snd.name,
                           patch_string=synth.patch(
                               dict(osc=0, wave=synth.amy.PULSE),
                               dict(osc=0, bp0="0,1,40,0.6,90,0")))

      def play(self, vel=0.6, gap_ms=45, tail_ms=170):
          t = synth.soon()                       # read the clock ONCE
          gap, tail = synth.ms_ticks(gap_ms), synth.ms_ticks(tail_ms)
          self.send(note=83, vel=vel, ticks=t)
          self.send(note=83, vel=0,   ticks=t + gap)
          self.send(note=88, vel=vel, ticks=t + gap)
          self.send(note=88, vel=0,   ticks=t + gap + tail)
  ```

  `play()` writes four future events into the C sequencer and returns.
  It needs no frame of its own to finish, so the bleeps land 45 ms apart
  whether your next frame is 16 ms away or 200.

  **`ticks=` is ABSOLUTE, and an event written AT the current tick is
  silently dropped.** There is no relative form: `synth.soon()` is
  "the soonest tick I may write", the clock plus the machine's write
  lead. Scheduling at `seq_tick()` itself loses the note with no error
  anywhere — amy plays an *overdue* tick immediately, but the tick you
  are standing on is spent. Read the clock once and offset from it;
  two `soon()` calls can land either side of a tick and reorder your
  events.

  **`synth.ms_ticks(ms)` because ticks are MUSICAL.** 48 PPQ at 108 BPM
  is 86.4 ticks a second, so four ticks is 46 ms at 108 and 25 ms at
  200 — right for a fade that should stay glued to its pattern, wrong
  for an effect that should sound the same whatever the tempo is doing.
  Ask in milliseconds at the moment it plays.

  **`synth.patch(*msgs)` so an app never contains a wire string.**
  `"v0w1Z"` is a patch, and `w1` is a magic number for PULSE — the day
  amy renumbers a wave, every hand-written patch is quietly a different
  sound. It is built once, at construction.

  **No tag, so no sequencer slot.** An event with no tag goes in amy's
  anonymous pool: it fires, it is just not cancellable — which is what
  fire-and-forget wants. A `Seq` block would spend a slot per bleep out
  of the machine's 1024 and need a ring to reuse them. Use
  `Seq.oneshot` only when the sound must be cancellable.

- **Trigger an effect on the state EDGE, not on the condition.** This is
  the bug every game writes once:

  ```python
  def frame(self):
      for i, (cx, cy) in enumerate(COINS):
          if self.taken[i]:
              continue                  # <- the guard IS the edge
          if self.overlapping(cx, cy):
              self.taken[i] = True      # flips exactly once
              self.score += 1
              self.coin.play()
      return True
  ```

  Without the flag, standing on the coin plays it every frame — twelve
  coin sounds in 200 ms. It does not look wrong in code; it sounds like
  a machine gun. When the condition cannot carry a flag (a button held,
  a wall being touched), `self.ui.cooldown("coin", 150)` is the same
  guard as a timer.

- **A PATCH LOAD PUTS ITS OWN EFFECTS ON YOUR GROUP'S BUS.** A Group
  holds one bus and that bus is cleared when it is allocated — but a
  patch brings its own rack with it, and Juno patch 0 carries chorus at
  level 1. Load it and everything else on that bus is chorused too: your
  drum hits, your bleeps, your raw oscillators.

  **The fix is a second Group**, not an ordering rule:

  ```python
  snd = synth.Group("mygame")          # patched instruments
  sfx = synth.Group("mygame sfx")      # bleeps and raw oscs: dry

  theme = snd.Synth(polyphony=1, patch=0)     # keeps its chorus
  coin  = Coin(tag=sfx.name)                  # stays dry
  ```

  A Group is one bus, so two Groups is two buses (1..15 are available).
  Both are swept at quit whether or not `closing()` releases them —
  the sweep is by the app that allocated them, not by group name.
  Clearing the rack after the patches works too, and is blunt: it also
  strips the chorus the Juno patch is supposed to have.

- **Ask AMY what is on a bus rather than trusting your own record:**

  ```python
  synth.fx_level(theme.number)         # 1.0 -- the Juno's chorus
  synth.fx_level(coin.number)          # 0.0 -- the dry bus
  synth.bus_line(coin.number)          # 'y2V1x0,0,0M0,...k0,320,0.5,0.5...'
  ```

  `fx_level` reads chorus by default; `'h'` is reverb and `'M'` echo.
  **Give it a rendered block first** — amy applies messages through its
  delta queue at render time, so reading straight after configuring
  returns the state before the change. On web these answer empty and
  None: there is no binding for it there yet.

- **With no AMY at all** every allocation still succeeds and every send
  is dropped, so an app has one code path instead of `if not SND` down
  every function. (Every target has AMY today, the browser included.)

---

## Looking at the audio

```python
import c_amy
c_amy.scope(256)      # (left, right): the last block, ints -32768..32767
c_amy.levels()        # (left, right): 0..1, the PEAK since you last asked
c_amy.spectrum(64)    # (left, right): 0..255 each, dB, from a 256-pt FFT
c_amy.blocks()        # blocks rendered — 172 a second, and a real time base
```

A tap on what AMY last rendered (`drivers/audio_tap.h`). `levels()` is
the one that needs the render hook rather than a poll: the render runs
three times faster than a frame loop, so a waveform sampled per frame
drops two blocks in three and the transients with them. `apps/audioview.py`
draws all four views from these.

---

## The USB gadget — the device as a serial port, a MIDI interface, a sound card, a disk and a camera

A DEVICE build only (`make esp32-p4x USB=all`, the default; any subset
of `cdc,midi,audio,msc,uvc`, or `USB=none`). Plug the board's High-Speed
OTG port — the "USB 2.0" Type-C — into a computer and the Tulip is a
serial port, a USB-MIDI device, a UAC2 sound card, a disk and a UVC
camera on one cable; the Full-Speed port stays the keyboard's host.
**Which of those it offers is a setting** — the Devices tab in
`settings`, or the prefs behind it — so a build with everything can
still show up as just a MIDI interface.

```python
import c_usb
c_usb.classes()       # ("cdc", "midi", "audio", "msc", "uvc") — what this BUILD can do
c_usb.config()        # what is switched ON: {"cdc", "midi", "audio_out", "audio_in",
                      #   "video", "msc", "quality", "fps", "host_fps", "x", "y", "w",
                      #   "h", "started"} -- fps is the ceiling asked for and what the
                      #   descriptor offers as fastest; host_fps what the computer chose
c_usb.start(cdc=True, midi=True, audio_out=True, audio_in=False, msc=True,
            video=True, quality=75, fps=60, x=40, y=80, w=320, h=240)
                      # a new set: re-enumerates (~1 s). Apps use tulip.usb_display instead
c_usb.status()        # {"mounted", "speed", "cdc", "midi", "capture", "playback", "video"}
c_usb.stats()         # counters since boot; what matters is what was DROPPED
c_usb.cdc()           # the stream os.dupterm() holds (tulip.py does this at boot)
c_usb.video_quality(60)   # the camera's JPEG quality, 1..100, live
c_usb.video_rate(15)      # ...and its frame ceiling; 0 = whatever the host asked
c_usb.video_window(x, y)  # move the camera's window on the screen, live
c_usb.host()          # what is on the Tulip's OWN host port:
                      #   [("keyboard", vid, pid, addr, note), ("midi", ...), ...]
                      # note is "" or why a device is idle: the FS host controller
                      # has 8 channels (hub 2, keyboard 2, mouse 2, MIDI in+out 3),
                      # and a MIDI device outranks the mouse when they do not fit
                      # a USB-MIDI device there plays AMY and hears midi.send();
                      # stats() counts it as host_midi_in / host_midi_out.
                      # a mouse draws a pointer: left button is a touch, right a
                      # second finger, the wheel is surfer.wheel(); c_panel.mouse()
c_usb.log()           # tinyusb's own log, for a control request a host refused

share                 # the flash drawer goes to the computer as a disk; it stays
                      # mounted here READ-ONLY, and what the computer saves shows
                      # up in ls a moment after it stops writing
share_sd              # the card, the same way: /sd stays readable here
unshare_sd            # ...and back. One word per disk: `unshare` with only
                      # the card shared says so and names unshare_sd. Eject on
                      # the computer is the clean way back: an unshare from here
                      # is a card pulled from a reader, and macOS parks its I/O
                      # on the vanished disk rather than failing it
unshare               # ...and back read-write (ejecting it on the computer does
                      # the same); a computer sits in the task bar's tray while
                      # a disk is shared, and tapping it opens settings > Devices
import usbdisk
usbdisk.convert()     # ONCE, a LittleFS drawer from an older build -> FAT, files kept
```

Nothing has to be called for it to work. The serial port is a second
terminal exactly like the USB-Serial-JTAG one — what you type lands in
the app on screen, what the console draws comes back out, double-^C
bails to the raw REPL. MIDI in plays AMY and reaches every `midi.add`
subscriber; `midi.send()` goes up the cable as well as out the DIN jack.
The sound card's capture is the mix on its way to the DAC, and its
playback is added to bus 0 at the master volume, so a computer's audio
comes out of the Tulip's jack with no app involved. `status()["speed"]`
is `"high"` on a working link; `stats()["cap_dropped"]` and
`stats()["play_underruns"]` are the two numbers to read when it sounds
wrong. The disks have ONE writer, the computer: while the flash is
shared it is read-only here (a save from an app or the editor fails
with EROFS until the eject or `unshare`), because two filesystems
writing one FAT would corrupt it, and `usbdisk.poll()` re-reads the
drawer once the computer's writes go quiet so a saved file is in `ls`
without an eject; the card does the same through `c_usb.sd_bdev()`, a
read-only block device over the gadget's own copy of the card.
`c_usb.msc_state()` is `((shared, ejected, blocks,
block_size, writes), ...)` per disk. A fresh board's drawer is FAT; a drawer from before
that policy is LittleFS, which no computer mounts, and `share` says so
and names `convert()`.

The prefs behind the Devices tab, all in `tulip_settings.py`:
`usb_cdc`, `usb_midi`, `usb_audio_out`, `usb_audio_in`, `usb_msc`.
tulip.py hands them to `c_usb.start()` at boot; the tab's save does the
same, and the computer sees the new set without a reboot. `usb_msc`
("Mount your Tulip disks on your computer") is whether the two disks
are OFFERED at all -- they still appear only after `share`; off, the
computer sees no drive and `share` says so.

### A window of your app as a USB camera

```python
import tulip
tulip.usb_display(40, 80)                        # a 320x240 window at 40,80
tulip.usb_display(40, 80, 640, 480, quality=60, fps=30)
tulip.usb_display()                              # off
```

Call it from `build()`, then draw into that rectangle with the ordinary
surfer calls: an image behind a sprite, shapes, text, anything. The
computer on the gadget port sees a camera called `Tulip 5 Screen`
showing that rectangle and nothing else, at the panel's own frame rate
or the `fps` you cap it at. It returns the `(x, y, w, h)` used — the
size rounds down to 16x8 blocks — or None on a desktop or the web,
where there is no gadget port; `apps/lifetv.py` is the worked example.

Small is the point. The encoder's time and the wire's bytes scale with
pixels: a 320x240 window costs the machine about a tenth of a frame at
60 fps, where the whole 1024x600 screen cost half of one at 30. Keep
the controls outside the window and only the picture goes out.

One camera at a time: a second call replaces the first and the port
re-enumerates for a second, because the frame size is in what the
computer enumerated. `c_usb.video_window(x, y)` moves the window
without that. The window belongs to the app that asked and is switched
off when that app quits; `closing` may call `usb_display()` to say so.

---

## A multiline text field

`surfer.textinput` is ONE line. For a paragraph:

```python
box = surfer.textarea(x, y, w, 5, INK, ui.FONT_SMALL)   # 5 LINES, not pixels
page.add(box)

box.focus(True)                    # draw the caret
box.key(k)                         # ...and feed it from surfer.keys()
box.text = "hello\nthere"          # set and read the whole thing
box.text
box.rows                           # what it SHOWS (0 = a one-line field)
box.lines                          # what the TEXT takes, wrapped
box.scroll_y                       # ...and where the window is; settable
```

Proportional, kerned and wrapped on words by the same layout the labels
use, so a long word is broken rather than dropped and an emoji falls
back exactly as it does anywhere else. `rows` is LINES of whatever face
you give it, because a face is a preference — ask for five and you get
five of them.

Enter inserts a newline here and is still the CALLER'S in a one-line
field, where it has always meant `submit`: `key()` returns False for
what it did not consume. Up and Down move by a wrapped line. A tap
places the caret and a drag runs the selection, which the widget wires
itself.

There is no read-only flag and none is needed: a text node has no
keyboard of its own, so a field nothing feeds cannot be typed into.

---

## Screenshots

```python
shot                        # at the prompt: a PNG of the screen, and
                            # it says where it went -- "saved shot.png"
shot("level3.png")          # ...named

tulip.screenshot()          # the same thing as a call -> the path it wrote
tulip.screenshot("a.png")   # named; REFUSES to overwrite
tulip.screenshot("a.png", replace=True)
tulip.screenshot(app=True)  # the app's rectangle, without the task bar
tulip.screenshot(max_w=320) # scaled down to fit -- never up
```

The whole screen by default, because that is what a person means by a
screenshot. With no name it takes the first free `shot.png`,
`shot-1.png`, `shot-2.png`, so pressing it twice gives you two pictures;
with a name it refuses to clobber unless you say `replace=True`.

The bytes, without a file, are one level down:

```python
import appshot
png = appshot.capture()                    # the app area -> PNG bytes
png = appshot.capture(max_w=320)           # ...scaled to fit a box
appshot.looks_like_app("myapp")            # a folder with a UIScreen in it?
png, note = appshot.shoot("myapp")         # ...RUN it and photograph it
```

`shoot()` is what TULIP WORLD does to an upload: it starts the folder,
runs `ui.smoke`'s few frames with the compositor on, and comes back with
a picture — because the only way to know an app works is to run it, and
the only way to know what it looks like is to look.

Underneath, both are surfer's:

```python
img = surfer.fb_image()          # the framebuffer as an Image (a copy)
img = surfer.fb_image(0, 0, 320, 240)      # ...a region
open("s.png", "wb").write(surfer.write_png(img))
img.destroy()                    # an Image is not freed when Python drops it
```

`fb_image` is a memcpy per row — the framebuffer is RGB565 and so is an
Image — so the capture costs nothing and the PNG encode is the whole
bill (19 ms for a 1024x546 screen, 22 KB out). `surfer.fb_read(x, y, w,
h)` is still there and answers in RGB888 bytes, which is what a test
comparing pixels wants.

---

## Control voltage

```python
import tulip
tulip.cv_out(3.5, 0)   # VOLTS first, then the channel (0 or 1)
tulip.cv_in(1)         # ...and back, in volts
```

The AMYboard shell's two jacks each way, on the P4 with the shell
attached. Out is nominal ±10 V through the GP8413; in is read by the
ADS1015 once per AMY block and cached, so `cv_in` never touches I2C and
is free to call every frame.

- **Volts first, channel second** — tulipcc's order, so a sketch written
  for an AMYboard reads the same here. The binding underneath
  (`c_amy.cv_out`) takes the CHANNEL first; this wrapper is the one to
  call.
- **Both RAISE where there is no CV** — no GP8413 answered at start, or
  a build with no CV path (desktop, web). That is deliberate: `tulip`
  carried a silent no-op `cv_out` for a while, and a DAC write that does
  nothing and says nothing is indistinguishable from one that worked.
  `amyboard.cv_out` inside a World sketch keeps the forgiving version.
- **The input reads to about +6.3 V, not +10.** The jack is safe to
  ±10 V but the ADC saturates above that, so a 1V/oct quantizer's top
  octaves read flat. Calibrated on the bench (tulipcc#1284); the
  constants are in `cv_read_task`, `drivers/amy_p4.c`.
- To have an OSCILLATOR drive a jack rather than writing volts by hand,
  `c_amy.set_cv_from_osc(channel, osc)` routes it and keeps it out of
  the audio mix; channel −1 clears.

### A synth played from gate in and CV in

```python
import gate, synth
snd = synth.Group("myapp")
voice = snd.Synth(polyphony=1, patch=0)
voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=0)   # gate jack + 1V/oct on CV in 1
voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=None, note=36)   # a drum per trigger
voice.cv_gate_off()
```

That is amy's own `cv_trigger`, inside the synth: once per rendered
block amy reads its CV inputs, and a gate rising past 2.5 V on
`gate_cv` fires a note-on pitched `offset + scale * volts` off
`pitch_cv` (12 semitones a volt, C1 at 0 V — the mirror of
`note_output`'s defaults, so a loopback round-trips a note); the fall
under 1.0 V is all-notes-off. Nothing in Python is in the path, so the
note lands within a block or two of the edge whatever the frame loop
is doing. The CV inputs are the board's: 0 and 1 are the ADC's jacks,
and **2 is gate in** (GPIO 3) read as 0 or 5 V, which is what
`gate.CV_IN` names. `scale`, `offset`, `high`, `low` and `vel` are
keywords. The wire, if you want amy's own spelling:
`amy.send(cv_trigger='2,2.5,1,0,1,-3.75,i20n%vl1')` — scale and offset
there are amy's OCTAVES with 0 at note 69, not semitones; the template
runs to the end of the message and `%v` is the note amy decoded.

`gate.in_state()` is the input's edge counter, stamped from a C ISR in
microseconds; `apps/cvbench.py` is the bench that puts those stamps
beside a USB MIDI note-on for the same key.

---

## MIDI

![midimon](img/midimon.png)

```python
import midi

# IN — a callback on top of a poll, because messages arrive on another
# thread and MicroPython is not reentrant. tulip.py drains the ring once
# a frame, before your app's frame(), so you see this frame's moves.
def got(m):
    print(m.kind, m.chan, m.a, m.b)   # chan is 1-BASED, like AMY's synths
    if m.cc:
        controller, value = m.cc
    if m.note:
        note, velocity = m.note       # a note-on with vel 0 IS a note-off
midi.add(got)
midi.remove(got)

# OUT — two exits, and they are different acts.
midi.send(midi.cc_bytes(74, 100, chan=1))     # onto the WIRE
midi.inject(midi.cc_bytes(74, 100, chan=1))   # ...as if it had ARRIVED
```

`inject` goes through AMY's own receive path, so AMY plays it and every
subscriber hears it and nothing can tell it from a controller on the
desk. That is what makes an on-screen control surface play the machine it
is running on — `midicontrol`'s "send to apps" checkbox is exactly this.

**AMY sees incoming MIDI too, and first.** MIDI channel *n* plays AMY
synth *n*, which is why a keyboard makes sound with no app running.
`midi.add` is a tap, not an interception.

**The same code works in a browser**, over Web MIDI. The one difference
is that a tab has to ASK — the answer arrives on a promise and may be
"no" — so `midi.ports()` reports `(inputs, outputs, error)` where the
backend can say, and counts of `-1` mean "still asking" rather than
"none found". Which port is live is the page's business, not an app's:
`make web`'s page draws menus for it under the canvas.

---

## Slow work: timers and tasks

**The host owns the frame loop**, so anything that blocks stops the
panel, the task bar and every other running app. `task.py` is the one way
to say "start this, tell me when it lands".

```python
import task

task.after(500, fn, *args)      # once, about half a second from now
task.soon(fn, *args)            # next frame
h = task.every(1000, fn)        # until fn returns False, or you cancel
task.cancel(h)
task.pending()                  # (timers, tasks) still live
```

...and the same thing for a *sequence* of slow steps, written as a
generator rather than a callback maze:

```python
def load():
    r = yield net.get("https://example.com")     # suspends until it lands
    label.set_text(r.text[:40])
    yield task.wait(1000)                        # ...and again
    label.set_text("done")

t = task.run(load())
t.then(lambda result: print("finished", result))
t.cancel()
```

**The protocol is one method.** A task yields either `None` (resume next
frame) or **anything with a `done()` method** — resumed when `done()` is
true, receiving whatever `value()` returns. That is the whole contract;
there is no base class. `net.get()` and `task.wait()` are yieldable
because they have those two methods, and so is anything you write.

**Generators, not `asyncio`, and that is a portability decision.** A
generator suspends by *returning* to its caller; asyncio's primitives can
suspend the interpreter itself, which is illegal on web — the MicroPython
VM must never suspend there. A `yield`-driven scheduler stepped from the
frame loop has no such problem, so the same app code runs on the P4, on
a laptop and in a browser. (tulip5 proved the pattern in the small
first: the editor's key-read `yield`s, so pye returns a generator the
app's `frame()` steps.)

Two rules, both learned the hard way:

- **Everything on the yield path must be `yield from`.** A helper that
  yields is a *generator*, and calling it plainly binds the generator
  object instead of running it — no error, a silently wrong value.
  `make test-task` reads the source for this.
- **`time.sleep()` cannot be fixed.** It is a C builtin that blocks the
  machine. Use `yield task.wait(ms)`; the advice about `sleep` is not to
  call it.

A task that raises kills *that task* and prints once — the same bargain
an app's exception makes.

---

## What time it is

```python
import clock

clock.local()                  # a localtime tuple in this machine's zone
clock.offset()                 # minutes east of UTC (0 where the host owns it)
clock.set_offset(-5 * 60)      # ...prefs.save() makes it last
clock.offset_text()            # "UTC-05:00"
clock.host_zone()              # is the zone the host OS's business?
clock.sync(done=lambda ok: ...)   # ask NTP; returns AT ONCE
clock.synced(), clock.error()
```

**Two machines, and picking the wrong one is the whole risk.** A laptop
and a browser already know the time and the zone — `time.localtime()` is
local, `host_zone()` is true, and an offset applied on top would just
make the clock wrong. The device boots at 2000-01-01, keeps **UTC** once
NTP has told it the time, and gets its zone from a setting, because a
zone cannot be derived from a network.

`sync()` sends one UDP datagram and returns; the answer lands on a later
tick, so a "sync now" button does not cost you a frame. It fires itself
when wifi comes up — a board that joins a network should not need telling
to find out what time it is — and once a day after that.

---

## WiFi

The desktop and the browser are already on a network, so this is a
device thing: `wifi.supported()` is False elsewhere and every call is a
harmless no-op.

```python
import wifi

wifi.supported()                        # is there a radio to drive?
wifi.scan()                             # [(ssid, rssi, secure), ...] strongest first
wifi.connect("ssid", "password")        # returns AT ONCE
wifi.status()                           # "off" "connecting" "on" "failed"
wifi.ip()                               # "192.168.1.44", or None
wifi.error()                            # why the last attempt failed
wifi.forget()                           # disconnect and stop the radio
```

**The P4 has no radio.** Both EV boards carry an **ESP32-C6 over SDIO**
running ESP-Hosted, and `esp_wifi_remote` presents the ordinary esp_wifi
API on this side — so `network.WLAN` here is the real thing and nothing
above it can tell.

**`connect()` does not block.** Associating plus DHCP takes seconds; it
starts the radio and returns, and `wifi.poll()` on the host's tick
watches it — the same shape as `midi.poll()`, for the same reason. Pass
`done=fn` or watch `status()`. What it adds over `network.WLAN` is a
deadline, because a wrong password never *fails* — it just never
associates, which looks exactly like a weak signal.

Credentials live in `tulip_settings.py` (see [Settings](#settings)); the
settings app has the fields, a connect button and a live status line, and
a saved network is rejoined at boot.

---

## Fetching things

`requests` is frozen into every build and works the moment wifi says
"on". It also **blocks**: measured on the P4X, a 559-byte HTTPS page
costs **384 ms** — twenty-three frames of a picture that does not move.
Fine at the REPL, fine in a button handler if you accept the pause,
ruinous in a `frame()`.

```python
import requests                       # blocking — fine at the prompt
r = requests.get("https://example.com")
print(r.status_code, r.text)
r.close()
```

`net` is the same request taken in slices, driven from the tick:

```python
import net

r = net.get("https://example.com")            # returns at once
r = net.post(url, body=b"...", headers={...})
net.get(url, done=lambda r: print(r.status))  # callback face

r.done(); r.ok; r.status; r.text; r.json(); r.headers; r.error
r.cancel()
net.pending()
```

...and because a Request has `done()`/`value()`, it drops straight into a
task:

```python
def load():
    r = yield net.get("https://example.com")
    if r.ok:
        label.set_text(r.json()["name"])
task.run(load())
```

Measured on the same board and page: **616 polls, worst single poll
45 ms**, against 384 ms in one lump.

Three things to know:

- **DNS still blocks**, and it is that 45 ms. `getaddrinfo` has no
  incremental form in MicroPython, so a lookup costs ~41 ms in one frame
  — three frames rather than twenty-three, and cached per host per
  session.
- **Certificates are not verified.** Same posture `requests` has here:
  this is encryption, not authentication.
- **Web works, through the same API.** A browser has no sockets, only
  `fetch`, and the VM must never suspend — so a callback is the only
  thing web can implement, which is why the API is shaped this way. On
  web `net` uses `fetch` and `poll()` has nothing to do (the browser
  drives the transfer and calls back); a Request still reports `done()`
  identically, so a task yielding one behaves the same on all three
  targets. Verified in a browser with the snippet above, unmodified.

  Two things only web has:

  - **A relative URL is the one that always works.** `net.get("/x.json")`
    is resolved against the page, so it is same-origin and CORS cannot
    refuse it. An absolute URL reaches a third-party server only if that
    server allows your origin — and a refusal arrives as an opaque
    failure with the real reason only in the devtools console, so `net`
    says as much in `.error`.
  - **The body is copied a byte at a time** out of the `ArrayBuffer`,
    because a JS proxy is not a buffer MicroPython can slice. Fine for
    JSON; worth knowing before fetching a megabyte.

---

## Settings

`settings` is the app; `prefs.py` is the file behind it — one file of
plain Python in your user directory, `tulip_settings.py`, which you can
`edit()` and read out loud.

![settings](img/settings.png)

```python
import prefs
prefs.get("volume")
prefs.set("volume", 1.5)     # in memory; the caller applies it live
prefs.save()                 # ...and written for next boot
prefs.all()
```

Fonts apply to anything drawn *after* the change, colour and volume apply
immediately, and wifi is device-only. The **Devices** tab is the USB
gadget's switches (what a computer on the OTG port sees; see the gadget
section), plus two read-only lists: what is plugged into the Tulip's
host port, and what answers on its i2c buses.

---

## Building and testing

```
make submodules   # one-time after clone
make mac          # mpy-cross + unix port + surfer (SDL2)
make run          # boot tulip mode
make test         # headless smoke test + screenshot — the acceptance test
make lint         # call arity, no build, no run
make shots        # every app's picture for the README gallery
make app          # a real macOS .app bundle
make esp32-p4x    # the device (chip rev v3.x); esp32-p4 for older v1.x
make web          # tulip mode in a canvas
```

Per-area headless tests, all of which must stay green: `test-synth`,
`test-edit`, `test-rally`, `test-rally-ui`, `test-taskbar`,
`test-tracker`, `test-midicontrol`, `test-task`, `test-clock`,
`test-api`, `test-crash`, `test-back`, `test-settings`, `test-emoji`,
`test-anim`, `test-pick`, `test-files`, `test-pixie`, `test-friend`,
`test-atlas`, `test-world`, `test-stdin`, `test-reload` — and
`test-nes`, which skips itself with a message where there is no ROM.
The three server services have their own: `test-friend-api`,
`test-asset-api`, `test-world-api`. And `test-web` boots the web build
in a headless Chrome, imports every app the launcher lists and fails on
a traceback.

**surfer nodes cannot be walked from Python**, so anything a test needs to
know has to be *reported*. That is why `taskbar.layout()`,
`scr.tools`/`scr.files` in the editor and `scr.view` in midicontrol
exist — each is an app saying what it drew.

Useful environment variables:

```
SURF_SHOT=out.ppm         dump the framebuffer
SURF_SHOT_FRAME=60        ...on this frame
SURF_REPL_FEED=$'import x\n'   type into the on-screen REPL
SURF_NATIVE=1             one framebuffer pixel per PHYSICAL display pixel
SURF_SCALE=2              an N x window, clamped to the desktop
SURF_STATS=1              frame time statistics
```

---

## The apps that ship

Every one is in the launcher, and every picture is a real framebuffer
dump.

| | |
|---|---|
| [friend](img/friend.png) | the coding assistant, 1990 vintage — writes, runs and repairs apps |
| [tracker](img/tracker.png) | four-channel pattern tracker, all textgrid |
| [midicontrol](img/midicontrol.png) | 10 faders + 10 knobs sending MIDI CC, each with a name |
| [amyboard](img/amyboard.png) | the AMYboard panel, with a World page that runs sketches |
| [tb303](img/tb303.png) | a Roland TB-303 over one AMY oscillator |
| [gamma9001](img/gamma9001.png) | the drum machine |
| [voices](img/voices.png) | Juno-6 and DX7 banks, multitouch keyboard |
| [midimon](img/midimon.png) | incoming MIDI as hex beside plain English |
| [editor](img/editor.png) | tulip-pye |
| atlas | 39,713 Kenney sprites, searched by word, size and colour |
| pixie | the pixel editor — a zoomable grid, and animation cels |
| files | two-panel file manager, Midnight Commander's shape |
| world | TULIP WORLD — shared files and folders, and one chat room |
| nes | a NES in a window (Chase ships; drop a `.nes` in your directory) |
| shaders | procedural drawing demos, and what each one costs |
| [audioview](img/audioview.png) | scope, waveform, spectrum and spectrogram |
| [parallax](img/parallax.png) | a scrolling shooter |
| [rally](img/rally.png) | Mille Bornes, card faces drawn at load time |
| [solitaire](img/solitaire.png) | Klondike and Golf |
| [forest](img/forest.png) / [space](img/space.png) | sprite demos |
| [pulse](img/pulse.png) | A8 tint cycling |
| [paint](img/paint.png) | multitouch scribble pad |
| [widgets](img/widgets.png) | every widget, with live readouts |
| [fontshow](img/fontshow.png) | every registered face — and the emoji sheet |
| [padtest](img/padtest.png) | gamepads |
| [settings](img/settings.png) | fonts, colour, volume, wifi & time |

---

## Still to come

Documented here so the gaps are honest rather than surprising:

- **Non-blocking DNS**, the one step of a transfer that still costs a
  frame or three.
- **On-device C** — compiled audio effects, oscillators and particle
  generators, the way tulipcc's C API works.
- **AMY effect buses.**
- **Per-contact `on_touch` in Python.** Widgets are multitouch, but the
  Python callback still gets three arguments; `surfer.touches()` is the
  route for per-finger app code.
