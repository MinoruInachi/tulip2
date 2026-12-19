"""amyworld — AMYboard World, on the amyboard app's third page.

An AMYboard is a synth with a 128x128 OLED, a rotary encoder and a
`sketch.py` whose `loop()` the sequencer calls every 32nd note. AMYboard
World is where people put those sketches, and amyboard.com's editor is
where they browse them. This is that browser, and that board, on Tulip:
search the same API, tap a sketch, and it downloads and RUNS — with the
OLED emulated on screen (`amyoled`) and three buttons standing in for the
encoder.

WHAT MAKES A SKETCH RUN HERE IS FOUR THINGS, and each is a decision:

- **`loop()` is fed from AMY's own sequencer tick, not from the frame.**
  tulipcc schedules it with `tulip.seq_add_callback`, a C callback tulip2
  has not got — so `tick()` reads `synth.seq_tick()` (48 PPQ) and calls
  `loop()` once per 6 ticks elapsed. That is the same clock the notes are
  on, so a sketch stays in time with anything else the machine is
  playing, and it also means **Stop really stops it**: the tick counter
  only advances while the transport runs (amy's `sequencer_check_and_fill`),
  so a stopped sequencer is a stopped sketch with nothing here to
  arrange. Falling behind SKIPS rather than bursting — a frame that took
  200 ms must not then fire three loops back to back.

- **The frame is the host's, so a backgrounded sketch pauses.** `frame()`
  is not called for an app that is not on screen, which is the app
  model's rule and not a limitation of this. Notes already scheduled in
  AMY's C sequencer keep sounding; the sketch's own `loop()` waits. That
  is the same bargain gamma9001 makes, in reverse.

- **A sketch means `import amyboard` — which HERE is this app.** tulip2's
  own `apps/amyboard.py` owns that name and importing it presents a
  screen, so the runner puts a shim in `sys.modules["amyboard"]` for as
  long as a sketch is loaded and puts the app back when it stops. The
  shim is the board's API over Tulip's: `display` is the emulated OLED,
  `encoder()` is the three buttons, the neopixel and CV calls are
  no-ops that return something sensible.

- **The host modules are PATCHED ADDITIVELY, never replaced.** Sketches
  also reach for `tulip.amy_ticks_ms()` and `midi.add_callback()`, which
  are tulipcc's spellings of things tulip2 has under other names. Those
  names are added to the live modules if and only if they are missing,
  once, so nothing tulip2 does can change under it — `sys.modules["tulip"]`
  is the running machine and swapping it would take the machine with it.

WHAT A SKETCH CANNOT DO, said out loud rather than discovered: read the
OLED framebuffer back (`amyoled` explains why), drive real CV or
neopixels, or wipe the machine's sequencer — `sequencer.clear()` clears
only the sketch's own scheduled callbacks here, because a downloaded
sketch taking out the drum machine in the next window is not a thing to
let happen quietly.

**The list is the web editor's, filters and all.** Same endpoint, same
`item_type=environment&latest_per_user_env=true`, same five tag chips —
and `#generated` is the same shortcut for `username=generator` rather
than a real tag. The twenty most recent come up before anything is
typed, because a browser that opens empty asks you to guess what is in
it.

Only `.py` sketches are listed. The legacy `.tar` environments are a
package this has no way to unpack, and a row that cannot be tapped is
worse than a row that is not there.
"""
import json
import sys

import surfer

import midi
import net
import synth
import ui

from amyoled import Display

# The same service amyboard.com/editor/ talks to (its DEFAULT_BASE).
API = "https://tulipcc-production.up.railway.app"

# The web editor's filter pills, in its order. "generated" is not a tag:
# it means every sketch by the `generator` user, which is what the
# server's own UI does with it too.
TAGS = ("featured", "official", "generated", "display", "encoder")
GENERATED_USER = "generator"

RECENT = 20              # what the list shows before anything is typed
FOUND = 40               # ...and how deep a search goes

# AMY's sequencer is 48 PPQ, so a 32nd note — what an AMYboard calls
# loop() on — is six ticks.
PPQ = 48
LOOP_TICKS = PPQ // 8
# More than this many 32nds behind and the run is skipped rather than
# replayed: a long frame (a download landing, a page of text drawn) must
# not turn into a burst of loops all firing at once.
MAX_CATCHUP = 4

TEMPO_MIN, TEMPO_MAX = 40.0, 240.0

# ---- colours, the panel's (apps/amyboard.py's, so the page matches) ----
C_BG = surfer.rgb(18, 19, 24)
C_BAR = surfer.rgb(40, 43, 52)
C_PANEL = surfer.rgb(28, 31, 40)
C_WELL = surfer.rgb(12, 13, 17)
C_INK = surfer.rgb(232, 234, 240)
C_DIM = surfer.rgb(150, 155, 168)
C_SEL = surfer.rgb(64, 92, 132)
C_OK = surfer.rgb(134, 239, 172)
C_WARN = surfer.rgb(252, 211, 77)
C_BEZEL = surfer.rgb(58, 62, 74)

UI = ui.FONT_SMALL
MID = ui.FONT_MID

# ---- geometry. The page is everything under amyboard's own bar ----
# 2x, and it is 2 rather than 1.5 because the scale must be a WHOLE
# number: the face is an 8px bitmap, and a fractional scale resamples it
# into grey edges — the one thing a pixel display must not look like.
# The board at 3x dominated a page whose other half is the library, and
# the 128 px it gives back all go to the sketch list.
# On a bigger screen everything else grows by ui.FIT and the board does
# NOT: 2.4x is not a whole number, and 2 is nearer it than 3. The browser
# column takes the width the board leaves.
F = ui.fit                           # a length from the 1024x546 layout
OLED_SCALE = 2                       # WHOLE pixels: see amyoled
OLED_PX = 128 * OLED_SCALE           # 256
LEFT = F(16)
LEFT_W = OLED_PX + F(12)             # the board column: bezel-wide, 268
RIGHT = LEFT + LEFT_W + F(16)        # where the browser column starts
COL_W = (ui.W if ui.FIT > 1.0 else 1024) - RIGHT - F(16)
ROW_H = F(46)                        # a list row: 6.9 mm on the panel
CHIP_GAP = F(6)
CHIP_W = (COL_W - CHIP_GAP * (len(TAGS) - 1)) // len(TAGS)
TAP_SLOP = 6                         # under surfer's 8px scroll steal


def _arity_error(e):
    """Does this TypeError look like "wrong number of arguments"?

    A MESSAGE SNIFF, and it earns its place because it decides nothing:
    it is used only to choose which of TWO real exceptions to put on the
    one-line status bar when both forms of a call threw. Both are
    printed. "positional" is in the message on CPython and MicroPython
    alike ("takes 1 positional arguments but 0 were given"), and a
    version that changed it would cost a headline and nothing else."""
    return "positional" in str(e)


def quote(s):
    """Percent-encode a query. MicroPython has no urllib.parse and the
    common search has a space in it — atlas's function, same reason."""
    safe = ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
            "0123456789-_.~")
    out = []
    for ch in s:
        if ch in safe:
            out.append(ch)
        else:
            for b in ch.encode("utf-8"):
                out.append("%%%02X" % b)
    return "".join(out)


# ======================================================================
# the board a sketch thinks it is running on
# ======================================================================

class Encoder:
    """The AMYboard's rotary encoder, as three buttons.

    Same surface as `amyboard.Encoder`: `read()` is a cumulative
    position that starts at 0, `button()` is True WHILE HELD. A tap on
    the click button is not held for any time at all, so it latches for
    a few frames instead — `loop()` runs every ~69 ms at 108 BPM and
    polls the button once, so a press that lasted one 16 ms frame would
    be missed by the code that wanted it."""

    HOLD = 12            # frames a tapped click stays down (~200 ms)

    def __init__(self):
        self.type = "tulip"
        self.encoders = 1
        self.leds = 1
        self.pos = 0
        self._held = 0
        self._offset = 0
        self.led_rgb = (0, 0, 0)

    # -- what the UI does to it
    def turn(self, delta):
        self.pos += delta

    def click(self):
        self._held = self.HOLD

    def frame(self):
        if self._held:
            self._held -= 1

    # -- what a sketch asks of it
    def read(self, i=0):
        return 0 if i else self.pos - self._offset

    def button(self, i=0):
        return bool(self._held) and not i

    def led(self, i, r, g, b):
        if not i:
            self.led_rgb = (r, g, b)

    def reset(self, i=None):
        self._offset = self.pos

    def switch(self):
        return False


class _Amyboard:
    """`import amyboard`, for a sketch.

    Not a module object — MicroPython's import returns whatever is in
    `sys.modules` under the name, whatever type it is (py/builtinimport.c
    returns `elem->value` before it looks at anything else), so an
    instance with the right attributes IS the module as far as a sketch
    can tell."""

    def __init__(self, display, encoder):
        self.display = display
        self.Display = Display
        self.Encoder = Encoder
        self._enc = encoder

    def web(self):
        return False

    # -- the display
    def init_display(self, rotate=None):
        return self.display

    def display_refresh(self):
        self.display.show()

    def display_rotation(self):
        return 0

    def set_display_rotation(self, degrees):
        pass

    # -- the encoder, both spellings: the class and the old free functions
    def encoder(self, type=None):
        return self._enc

    def read_encoder(self, encoder=0, seesaw_dev=0x49, delay=0.008):
        return self._enc.read(encoder)

    def init_buttons(self, pins=(12, 14, 17, 9), seesaw_dev=0x49):
        pass

    def read_buttons(self, pins=(12, 14, 17, 9), seesaw_dev=0x49,
                     delay=0.008):
        return [self._enc.button(0)] * len(pins)

    def init_neopixels(self, num=4, pin=18, seesaw_dev=0x49):
        pass

    def set_neopixel(self, index, r, g, b, seesaw_dev=0x49):
        self._enc.led(index, r, g, b)

    def show_neopixels(self, seesaw_dev=0x49):
        pass

    # -- the analog board. REAL where the machine has one — these
    # forward to tulip's own pair, so a sketch drives the AMYboard
    # shell's jacks exactly as it does on tulipcc — and quiet where it
    # has not: answering zero rather than raising is the same bargain
    # amyboard.py already makes for a board with no seesaw on the bus,
    # so a sketch that reads CV still RUNS on a laptop, it just reads
    # nothing. That softness belongs here, on the compat object, and
    # not on `tulip` itself: a person typing cv_out at the prompt is
    # asking the machine a question and deserves the error.
    def cv_out(self, volts, channel=0):
        t = sys.modules.get("tulip")    # never `import tulip` — it BOOTS one
        if t is None:
            return
        try:
            t.cv_out(volts, channel)
        except RuntimeError:
            pass                        # no CV on this bench

    def cv_in(self, channel=0):
        t = sys.modules.get("tulip")
        if t is None:
            return 0.0
        try:
            return t.cv_in(channel)
        except RuntimeError:
            return 0.0

    def ads1015_raw(self, channel=0):
        return 0

    def cv_cal(self, channel=0):
        return (0.0, 1.0)

    def set_cv_out(self, channel=0, synth=1):
        pass

    def get_i2c(self):
        return None

    def mount_sd(self):
        return False


class _Sequence:
    """One `sequencer.TulipSequence`: a callback on a note division.

    The runner drives these off the same tick the sketch's own `loop()`
    is on, so a division FINER than a 32nd note is called at the 32nd
    rate — there is no clock here between the two. Coarser ones are
    exact."""

    def __init__(self, owner, divider, func):
        self.divider = max(1, int(divider))
        self.func = func
        self.period = max(LOOP_TICKS, (4 * PPQ) // self.divider)
        self.owner = owner
        owner.append(self)

    def clear(self):
        try:
            self.owner.remove(self)
        except ValueError:
            pass


class _Slots:
    """The sketch's own block of AMY sequencer tags.

    **This is the whole reason `AMYSequence` is not a copy.** tulipcc
    hands out tags from a global counter starting at 0
    (`AMYSequenceEvent.SEQUENCE_TAG`), which is fine on a machine
    running one sketch and is exactly what synth.py exists to prevent
    here: tag 0 is gamma9001's kick drum. So the tags come out of a
    `synth.Seq` block, allocated from the machine's pool, and releasing
    the block is what stops a sketch's pattern when it stops.

    Allocated LAZILY and down a LADDER, tracker's idiom: most sketches
    never schedule anything, and one that does should still get
    something when another app already holds most of the pool."""

    LADDER = (128, 96, 64, 32)

    def __init__(self, say):
        self.say = say
        self.seq = None
        self.next = 0
        self.spare = []          # indices handed back by remove()

    def _block(self):
        if self.seq is None:
            for n in self.LADDER:
                try:
                    self.seq = synth.Seq(n, tag="amyworld")
                    break
                except MemoryError:
                    continue
        return self.seq

    def take(self):
        """An index into the block, or None with a complaint.

        A complaint and not an exception, tracker's rule: a note you
        scheduled that does not sound with no explanation is the worst
        thing a sequencer can do, and taking the whole sketch down for a
        full pool is worse than playing most of it."""
        if self.spare:
            return self.spare.pop()
        s = self._block()
        if s is None:
            self.say("no sequencer slots left on this machine", C_WARN)
            return None
        if self.next >= s.count:
            self.say("sketch wants more than %d sequencer slots" % s.count,
                     C_WARN)
            return None
        i = self.next
        self.next += 1
        return i

    def tag(self, i):
        s = self.seq
        return None if s is None else s.slot(i)

    def write(self, i, tick, period, kw):
        if self.seq is not None:
            self.seq.set(i, tick=tick, period=period, **kw)

    def give_back(self, i):
        if self.seq is not None and i is not None:
            self.seq.clear(i)
            self.spare.append(i)

    def clear_all(self):
        if self.seq is not None:
            self.seq.clear_all()
        self.next = 0
        del self.spare[:]

    def release(self):
        if self.seq is not None:
            self.seq.release()          # wipes every tag in the block
            self.seq = None
        self.next = 0
        del self.spare[:]


def _amy_send():
    """amy's own `send`, or None. Identity is the test — see _AMYEvent."""
    m = sys.modules.get("amy")
    return None if m is None else getattr(m, "send", None)


class _AMYEvent:
    """One scheduled AMY event: tulipcc's `AMYSequenceEvent`.

    **The wire moved and tulipcc's spelling of it did not.** There, the
    schedule rides on `amy.send(..., sequence="tick,period,tag")`; amy
    dropped that keyword in 1.2.111 and `ticks=` is the only scheduling
    primitive left (see CLAUDE.md on the sequencer ceiling). So when the
    `func` a sketch passed IS amy's send — which it is in every sketch in
    the library, tested by identity rather than by name — the event goes
    through `synth.Seq.set()`, which builds today's wire and keeps the
    slot in a block that can be wiped. Anything else is called the way
    tulipcc calls it and gets what it gets."""

    def __init__(self, sequence):
        self.sequence = sequence
        self.slots = sequence.slots
        self.index = None
        self.tag = None
        self.tick = 0

    def amy_sequence_string(self):
        return "%d,%d,%s" % (self.tick, self.sequence.period, self.tag)

    def update(self, position, func, args=(), amy_sequenceable=False, **kw):
        self.tick = self.sequence.event_length_ticks * int(position)
        self.func = func
        self.g_args = args
        self.g_kwargs = kw
        if self.index is None:
            self.index = self.slots.take()
            if self.index is None:
                return self               # complained already; play on
            self.tag = self.slots.tag(self.index)
        if func is _amy_send():
            self.slots.write(self.index, self.tick, self.sequence.period, kw)
        else:
            func(*args, sequence=self.amy_sequence_string(), **kw)
        return self

    def remove(self):
        self.slots.give_back(self.index)
        self.index = self.tag = None
        try:
            self.sequence.events.remove(self)
        except ValueError:
            pass


class _AMYSequence:
    """tulipcc's `sequencer.AMYSequence`: a bar of scheduled AMY events.

        seq = sequencer.AMYSequence(length=16, divider=16)
        seq.add(0, amy.send, synth=10, note=36, vel=1)

    `divider` is the note value of a step (16 = 16th notes) and `length`
    how many steps go round, so `period` is the loop in AMY ticks and
    `position` is which step. All of that is tulipcc's arithmetic,
    unchanged — only where the tag comes from is different (`_Slots`)."""

    def __init__(self, slots, live, length=1, divider=8):
        self.events = []
        self.divider = divider
        self.length = length
        self.event_length_ticks = int((4.0 / float(divider)) * float(PPQ))
        self.period = self.event_length_ticks * self.length
        self.slots = slots
        live.append(self)

    def add(self, position, func, args=(), amy_sequenceable=False, **kwargs):
        e = _AMYEvent(self)
        e.update(position, func, args, amy_sequenceable, **kwargs)
        self.events.append(e)
        return e

    def clear(self):
        # a copy, because remove() takes each one out of self.events
        for e in list(self.events):
            e.remove()


class _Sequencer:
    """`import sequencer`, for a sketch: tempo, transport, sequences.

    `clear()` is DELIBERATELY not tulipcc's. There it is
    `amy.send(reset=RESET_SEQUENCER)`, which wipes every scheduled event
    in the machine — on tulip2 that is the tracker's song and
    gamma9001's pattern as well as this sketch's, and a downloaded
    sketch is not something to hand that to. It clears the sketch's own
    scheduled callbacks and its own block of AMY tags, which is what a
    sketch calling it means and all it can have meant."""

    PPQ = PPQ
    AMYSequenceEvent = _AMYEvent

    def __init__(self, seqs, slots, amy_seqs):
        self._seqs = seqs
        self._slots = slots
        self._amy = amy_seqs

    def tempo(self, tempo=None):
        return synth.tempo(tempo)

    def start(self):
        synth.send(sequencer_run=1)

    def stop(self):
        synth.send(sequencer_run=0)

    def clear(self):
        del self._seqs[:]
        del self._amy[:]
        self._slots.clear_all()

    def TulipSequence(self, divider, func):
        return _Sequence(self._seqs, divider, func)

    def AMYSequence(self, length=1, divider=8):
        return _AMYSequence(self._slots, self._amy, length, divider)

    def Sequence(self, length=1, divider=8):
        """tulipcc's base class, which on its own schedules nothing —
        the same object as an AMYSequence with no events added."""
        return _AMYSequence(self._slots, self._amy, length, divider)


# ---------------------------------------------------------------- host
_patched = [False]


def patch_host():
    """Teach the LIVE `tulip` and `midi` modules tulipcc's spellings.

    Additive and once: every name is set only if the module has not got
    one already, so nothing tulip2 relies on can change under it. That
    is the whole reason this is a patch and not a shim — `import tulip`
    finds the running machine in `sys.modules`, and a stand-in put there
    would be a machine with no console.

    `midi.add_callback` is the one that is not just a rename: tulipcc
    hands a subscriber the RAW three bytes, tulip2 hands it a `Message`.
    The wrapper unpacks `m.data`, and the pair it is remembered by is
    what makes `remove_callback` work."""
    if _patched[0]:
        return
    _patched[0] = True

    t = sys.modules.get("tulip")
    if t is not None:
        if not hasattr(t, "amy_ticks_ms"):
            t.amy_ticks_ms = synth.ticks_ms
        if not hasattr(t, "seq_ticks"):
            t.seq_ticks = synth.seq_tick
        if not hasattr(t, "seq_bpm"):
            t.seq_bpm = synth.tempo
        if not hasattr(t, "midi_out"):
            t.midi_out = midi.send
        if not hasattr(t, "board"):
            t.board = lambda: "TULIP2"
        if not hasattr(t, "stderr_write"):
            t.stderr_write = lambda s: print(s)
        # NO cv_out/cv_in HERE, and that absence is the point. This used
        # to install `lambda volts, channel=0: None` — and since tulip
        # had no cv_out of its own, the guard always fired and the no-op
        # always won. So `tulip.cv_out(1.0, 0)` at the prompt of a
        # machine WITH a GP8413 on the bus silently did nothing, for as
        # long as the amyboard app had been opened once. tulip.py owns
        # both names now and raises where there is no hardware; the
        # forgiving version stays on `AmyBoard` below, which is the
        # spelling a sketch uses.

    if not hasattr(midi, "add_callback"):
        raw = {}

        def add_callback(fn):
            def wrapped(m):
                fn(m.data)
            raw[fn] = wrapped
            midi.add(wrapped)
            return fn

        def remove_callback(fn):
            w = raw.pop(fn, None)
            if w is not None:
                midi.remove(w)

        midi.add_callback = add_callback
        midi.remove_callback = remove_callback


# ======================================================================
# running one
# ======================================================================

class Runner:
    """One sketch: exec it, then call its `loop()` on the sequencer.

    `say` is how it reports — the World's status line, which is the only
    place a person is looking. Tracebacks also go to the console, where
    they can be read in full."""

    def __init__(self, display, encoder, say):
        self.display = display
        self.encoder = encoder
        self.say = say
        self.name = None
        self.loop = None
        self.seqs = []          # the sketch's TulipSequences (Python)
        self.amy_seqs = []      # ...and its AMYSequences (C sequencer)
        self.slots = _Slots(say)
        # fn -> 0 or 1, how many arguments it turned out to take. See
        # _call: it cannot be asked, only tried.
        self._arity = {}
        self.broken = False
        self.anchor = None
        self._ns = None
        self._subs = None       # midi subscribers before the sketch ran
        self._saved_mods = None

    # ---- the sys.modules swap ---------------------------------------
    def _install(self):
        """Put the board in front of the app for the sketch's lifetime.

        `amyboard` is BOTH the name of tulip2's own app module and the
        name of the board's API — and importing the app module presents
        a screen, so a sketch's `import amyboard` cannot be allowed to
        find it. Restored by `_restore()`, which every exit path runs,
        so the launcher can start the panel again afterwards."""
        board = _Amyboard(self.display, self.encoder)
        seq = _Sequencer(self.seqs, self.slots, self.amy_seqs)
        self._saved_mods = {}
        for name, obj in (("amyboard", board), ("sequencer", seq)):
            self._saved_mods[name] = sys.modules.get(name)
            sys.modules[name] = obj

    def _restore(self):
        if self._saved_mods is None:
            return
        for name, old in self._saved_mods.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
        self._saved_mods = None

    # ---- start / stop ------------------------------------------------
    def run(self, name, source):
        """Execute a sketch's source and take its `loop`.

        Top-level code runs HERE, once, exactly as it does on the board —
        it is where a sketch configures its synths and paints its first
        screen. An exception in it is reported and leaves nothing
        running, which is the honest outcome: an app that half-started is
        harder to reason about than one that did not."""
        self.stop(quiet=True)
        # Here and not only in the World's constructor: the patch is what
        # makes tulipcc's spellings resolve, and a sketch is the only
        # thing that needs them — so the runner owns asking for it.
        patch_host()
        self.name = name
        self._subs = midi.subscribers()
        self._install()
        ns = {"__name__": "sketch", "__file__": name + ".py"}
        try:
            exec(source, ns)
        except Exception as e:              # noqa: BLE001 — a sketch is code
            self._blame("%s did not load" % name, e)
            self.stop(quiet=True)
            return False
        self._ns = ns
        fn = ns.get("loop")
        self.loop = fn if callable(fn) else None
        self.broken = False
        # Start counting from NOW, so a sketch loaded halfway through a
        # bar does not get a burst of catch-up loops on its first frame.
        self.anchor = synth.seq_tick()
        if self.loop is None:
            self.say("%s: running (it has no loop())" % name, C_OK)
        else:
            self.say("%s: running" % name, C_OK)
        return True

    def stop(self, quiet=False):
        """Stop the sketch and put back everything it was given.

        Silence is by RANGE and not by what we think is sounding: a
        sketch plays on whichever of AMY's channel synths it likes and
        may have left a note held, a drum ringing, or a MIDI subscriber
        that closes over a namespace about to go away."""
        # `_saved_mods`, not `loop`: a sketch whose TOP LEVEL threw has
        # played notes and subscribed to MIDI without ever reaching its
        # `loop`, and it is the one that most needs cleaning up after.
        running = self._saved_mods is not None or self._ns is not None
        self.loop = None
        self._ns = None
        self.anchor = None
        self.broken = False
        del self.seqs[:]
        del self.amy_seqs[:]
        # RELEASE, not clear: the block wipes every tag it holds and
        # hands the slots back to the machine, which is what stops a
        # sketch's pattern playing on after the sketch is gone.
        self.slots.release()
        self._arity = {}
        if self._subs is not None:
            for fn in midi.subscribers():
                if fn not in self._subs:
                    midi.remove(fn)
            self._subs = None
        self._restore()
        if running:
            # every note the machine is holding, which is the only
            # question that can be answered without knowing what the
            # sketch used
            synth.send(reset=synth.amy.RESET_ALL_NOTES)
            if not quiet:
                self.say("%s: stopped" % (self.name or "sketch"), C_DIM)
        self.name = None

    # ---- the clock ---------------------------------------------------
    def tick(self):
        """Call `loop()` for every 32nd note that has gone by.

        The tick counter can also go BACKWARDS — `RESET_TIMEBASE` puts
        it back to zero for the whole machine — so an anchor ahead of it
        is re-seeded rather than producing a negative step that would
        never fire again."""
        if self.broken or self.anchor is None:
            return
        if self.loop is None and not self.seqs:
            return
        t = synth.seq_tick()
        if t < self.anchor:
            self.anchor = t
            return
        n = (t - self.anchor) // LOOP_TICKS
        if n <= 0:
            return
        if n > MAX_CATCHUP:
            self.anchor, n = t - LOOP_TICKS, 1
        base = self.anchor
        self.anchor += n * LOOP_TICKS
        for i in range(n):
            tk = base + (i + 1) * LOOP_TICKS
            if not self._call(self.loop, tk):
                return
            for s in list(self.seqs):
                if tk % s.period < LOOP_TICKS:
                    if not self._call(s.func, tk):
                        return

    def _call(self, fn, tick):
        """Run one of the sketch's callbacks, WITH THE TICK NUMBER.

        `def loop(tick)` is what a sketch takes now, and `def loop()` is
        what the older ones take, and there is no way to ASK which:
        MicroPython does not carry `co_argcount`, and `__code__` is
        behind a config option that is off here. So the tick is offered
        first — which serves `loop(tick)` and `loop(tick=0)` alike — and
        a TypeError on the FIRST call is retried with no arguments. The
        answer is latched per function, so the probe happens once.

        The retry is safe against a real TypeError from INSIDE the
        sketch. If BOTH forms throw then exactly one of the two is an
        arity complaint and the other is the sketch's actual bug, and
        `_arity_error` picks which to headline — both are printed
        either way, so a wrong guess costs a confusing first line and
        never any information. The cost of the probe itself is one
        repeated call, on the first tick only.

        False means it threw, and a thrower is STOPPED rather than called
        again — this is on the host's frame path, and a traceback sixty
        times a second buries the console and takes the frame with it
        (the crash handler's rule, one layer down)."""
        if fn is None:
            return True
        want = self._arity.get(fn)
        try:
            if want == 0:
                fn()
            else:
                fn(tick)
        except TypeError as e:
            first = e
            if want is None:
                try:
                    fn()
                except Exception as e2:     # noqa: BLE001
                    if _arity_error(first) and not _arity_error(e2):
                        self._fell_over(e2, first)
                    else:
                        self._fell_over(first, e2)
                    return False
                self._arity[fn] = 0
                return True
            self._fell_over(first)
            return False
        except Exception as e:              # noqa: BLE001
            self._fell_over(e)
            return False
        if want is None:
            self._arity[fn] = 1
        return True

    def _fell_over(self, e, also=None):
        self._blame("%s stopped" % (self.name or "sketch"), e)
        if also is not None:
            # the other half of the probe. On the console rather than the
            # status line, which has room for one thing.
            print("amyworld: the other form of the call said:")
            sys.print_exception(also)
        self.broken = True

    def _blame(self, headline, e):
        self.say("%s: %s: %s" % (headline, type(e).__name__, e), C_WARN)
        print("amyworld: %s" % headline)
        sys.print_exception(e)


# ======================================================================
# the page
# ======================================================================

class World:
    """The World page: the board on the left, the library on the right.

    Built into a group the app owns, so it hides and shows with every
    other page. Nothing here presents or destroys anything from inside a
    touch handler — a tapped row sets `pending` and `frame()` acts on
    it, which is the launcher's rule and the reason its own rows are
    safe to rebuild."""

    def __init__(self, parent, top, on_status=None):
        self.on_status = on_status
        self.busy = None            # the net.Request in flight, or None
        self.items = []
        self.rows = []
        self.pending = None         # a tapped row, waiting for frame()
        self.tag = ""

        patch_host()

        # ---- the board. Every y here is counted DOWN from `top` and the
        # last row has to land above ui.APP_H — 494 px in all, of which
        # the OLED at whole-pixel 2x is 256. Anything drawn past it is
        # behind the task bar, which is the trap CLAUDE.md's task-bar
        # section describes and it is just as easy to fall into here.
        parent.add(surfer.rect(LEFT - F(6), top + F(2), LEFT_W, LEFT_W,
                               C_BEZEL))
        self.display = Display(parent, LEFT, top + F(8), OLED_SCALE)
        self.encoder = Encoder()

        ey = top + OLED_PX + F(16)           # 324: clear of the bezel
        bw = (LEFT_W - F(12) - 2 * F(6)) // 3  # three across the column
        for i, (label, fn) in enumerate((
                ("< turn", lambda: self.encoder.turn(-1)),
                ("click", self.encoder.click),
                ("turn >", lambda: self.encoder.turn(1)))):
            # 81 x 44 is 12 x 6.6 mm on the panel, past every fingertip
            # guideline there is — this is the control you press over and
            # over while a sketch is running, so it is sized off the
            # COLUMN rather than given a number of its own.
            b = surfer.button(LEFT + i * (bw + F(6)), ey, bw, F(44), label)
            b.callback = lambda _v, f=fn: f()
            parent.add(b)

        # ---- the transport. `sequencer_run` is the MACHINE's, which is
        # what the web editor's Start/Stop is too — so this stops every
        # app's pattern, not only the sketch's. That is the button
        # AMYboard has and the one that makes a sketch stop, since the
        # loop is fed from the tick counter that goes with it.
        ty = ey + F(54)                         # 378, ending at 416
        self.running = True
        self.run_b = surfer.button(LEFT, ty, F(90), F(38), "Stop")
        self.run_b.callback = lambda _v: self.transport(not self.running)
        parent.add(self.run_b)
        self.tempo_k = surfer.knob(LEFT + F(100) + (F(40) - 40) // 2,
                                   ty - F(3) + (F(40) - 40) // 2, 44)
        parent.add(self.tempo_k)
        self.tempo_k.color = surfer.rgb(210, 214, 226)
        # ADOPT the machine's tempo rather than asserting one: there is
        # only one, and an app that re-asserts its own drags it around
        # every time you switch windows.
        self.bpm = synth.tempo()
        self.tempo_k.value = self.knob_of(self.bpm)
        self.tempo_k.callback = self.set_tempo
        self.tempo_out = surfer.label("", LEFT + F(154), ty + F(10), C_INK,
                                      MID)
        parent.add(self.tempo_out)
        self.show_tempo()
        # ITS OWN ROW, not beside the tempo: the board column is 268 wide
        # and the transport already fills it. There is room below now
        # that the OLED is 2x.
        self.enc_out = surfer.label("", LEFT, ty + F(50), C_DIM, UI)
        parent.add(self.enc_out)
        self._enc_shown = None

        # ---- the library. Widths are DERIVED from the column, which is
        # what a 2x board gave 128 px of: the two buttons are pinned to
        # its right edge and the box takes what is left.
        qw = COL_W - 2 * F(84) - 3 * F(8)
        parent.add(surfer.rect(RIGHT, top + F(8), qw, F(30), C_WELL))
        self.q = surfer.textinput(RIGHT + F(8), top + F(13), qw - F(16),
                                  C_INK, UI)
        parent.add(self.q)
        # A textinput draws text and a caret and nothing else, and the
        # caret is gated on focus — there is one field here, so it holds
        # focus for the life of the page.
        self.q.focus(True)
        go = surfer.button(RIGHT + COL_W - F(176), top + F(8), F(84), F(30),
                           "Search")
        go.callback = lambda _v: self.search()
        parent.add(go)
        rec = surfer.button(RIGHT + COL_W - F(84), top + F(8), F(84), F(30),
                            "Recent")
        rec.callback = lambda _v: self.recent()
        parent.add(rec)

        self.chips = []
        cy = top + F(46)
        for i, name in enumerate(TAGS):
            x = RIGHT + i * (CHIP_W + CHIP_GAP)
            g = surfer.group(x, cy)
            g.set_clip(CHIP_W, F(28))   # a group is hittable only with one
            plate = surfer.rect(0, 0, CHIP_W, F(28), C_PANEL)
            g.add(plate)
            lab = surfer.label("#" + name, 0, F(5), C_INK, UI)
            lab.x_pos = (CHIP_W - lab.w) // 2
            g.add(lab)
            g.on_touch = self.chipper(name)
            parent.add(g)
            self.chips.append((name, plate))

        # THREE LABELS, one shown. A label's colour is baked when the
        # node is made — `set_color` guards on the node type and is a
        # silent no-op on one — so a second label IS what a colour change
        # looks like here. rally's rule, atlas's disabled buttons, the
        # same trick a third time.
        self.says = []
        for col in (C_DIM, C_OK, C_WARN):
            lab = surfer.label("", RIGHT, top + F(82), col, UI)
            lab.hidden = col != C_DIM
            parent.add(lab)
            self.says.append((col, lab))
        # down to ten pixels short of the task bar: ui.APP_H is the
        # screen an app gets, and anything past it is behind the strip
        self.list = surfer.scrollview(RIGHT, top + F(104), COL_W,
                                      ui.APP_H - (top + F(104)) - F(10))
        parent.add(self.list)

        self.runner = Runner(self.display, self.encoder, self.say)
        self.splash()
        self.recent()

    # ---------------------------------------------------------- saying
    def say(self, msg, fg=C_DIM):
        for col, lab in self.says:
            if col == fg:
                lab.set_text(msg)
            lab.hidden = col != fg
        if self.on_status is not None:
            self.on_status(msg)

    def splash(self):
        """What the OLED shows with no sketch on it — the panel is
        blank on a real board too, and a blank square reads as broken.

        FIFTEEN CHARACTERS a line, and that is arithmetic rather than
        taste: the cell is 8px in a 128px panel, so sixteen fit and the
        8px left margin costs the last one. A line that runs off is
        silently clipped."""
        d = self.display
        d.fill(0)
        d.text("AMYboard World", 8, 12, 255)
        d.hline(8, 24, 112, 128)
        d.text("tap a sketch on", 8, 44, 200)
        d.text("the right to", 8, 54, 200)
        d.text("run it here.", 8, 64, 200)
        d.text("3 buttons are", 8, 88, 128)
        d.text("the encoder.", 8, 98, 128)
        d.show()

    # ------------------------------------------------------- transport
    def transport(self, on):
        self.running = bool(on)
        synth.send(sequencer_run=1 if self.running else 0)
        self.run_b.label = "Stop" if self.running else "Start"
        if not self.running:
            # the sketch's loop is fed from the tick counter, which has
            # just stopped — say so rather than leaving it looking hung
            self.say("sequencer stopped — the sketch is paused too", C_WARN)
        else:
            self.say("sequencer running", C_DIM)

    def knob_of(self, bpm):
        """A tempo as the knob's 0..1, CLAMPED — the machine's tempo is
        not this page's to bound, and something else may have set one
        outside the range this knob offers."""
        return max(0.0, min(1.0, (bpm - TEMPO_MIN)
                            / (TEMPO_MAX - TEMPO_MIN)))

    def set_tempo(self, v):
        self.bpm = TEMPO_MIN + (TEMPO_MAX - TEMPO_MIN) * float(v)
        synth.tempo(self.bpm)
        self.show_tempo()

    def show_tempo(self):
        self.tempo_out.set_text("%d BPM" % int(round(self.bpm)))

    # --------------------------------------------------------- the API
    def chipper(self, name):
        """Tap a chip: pick it, or put it back. One at a time — the
        server takes ONE `tag`, so a second selection is a replacement
        and not an AND nobody could satisfy."""
        def hit(phase, x, y):
            if phase != surfer.TOUCH_UP:
                return
            self.tag = "" if self.tag == name else name
            self.paint_chips()
            self.search()
        return hit

    def paint_chips(self):
        for name, plate in self.chips:
            plate.set_color(C_SEL if name == self.tag else C_PANEL)

    def recent(self):
        """The twenty newest, whatever they are. The list already comes
        back newest-first (`ORDER BY created_at_ms DESC`), so this is the
        same query with nothing in it."""
        self.q.text = ""
        self.tag = ""
        self.paint_chips()
        self.fetch(RECENT)

    def search(self):
        self.fetch(FOUND)

    def fetch(self, limit):
        if self.busy is not None:
            self.say("still fetching...", C_DIM)
            return
        parts = ["limit=%d" % limit, "latest_per_user_env=true",
                 "item_type=environment"]
        q = self.q.text.strip()
        if q:
            parts.append("q=" + quote(q))
        if self.tag == "generated":
            parts.append("username=" + GENERATED_USER)
        elif self.tag:
            parts.append("tag=" + quote(self.tag))
        self.say("looking...", C_DIM)
        # Guarded because the FIRST search runs while the page is being
        # built: a machine with no network yet must cost the list, not
        # the World tab. Everything after this reports through `listed`.
        try:
            self.busy = net.get("%s/api/amyboardworld/files?%s"
                                % (API, "&".join(parts)),
                                done=self.listed, timeout_ms=25000)
        except Exception as e:             # noqa: BLE001
            self.busy = None
            self.say("no network: %s: %s" % (type(e).__name__, e), C_WARN)

    def listed(self, r):
        self.busy = None
        if not r.ok:
            self.say("could not reach AMYboard World: %s"
                     % (r.error or "status %s" % r.status), C_WARN)
            return
        try:
            d = r.json() or {}
        except Exception:              # noqa: BLE001
            self.say("the server said something I could not read", C_WARN)
            return
        items = []
        for it in (d.get("items") or []):
            # BASENAME, both separators. It is a display string and it
            # also becomes a path under `sketches/` — a filename with a
            # slash in it should not choose where the file lands.
            fn = str(it.get("filename") or "").split("/")[-1].split("\\")[-1]
            # `.tar` environments are a package, not a sketch — see the
            # module docstring
            if fn.lower().endswith(".py"):
                it["filename"] = fn
                items.append(it)
        self.items = items
        self.fill()
        if not items:
            self.say("nothing matched", C_WARN)
        else:
            self.say("%d sketches — tap one to run it" % len(items), C_DIM)

    # ---------------------------------------------------------- the list
    def fill(self):
        """Rebuild the rows. Safe here and NOT from a row's own handler:
        this runs from a net callback or from `frame()`, never from
        inside the touch dispatch that is walking the tree it frees."""
        for row in self.rows:
            try:
                row.destroy()
            except Exception:          # noqa: BLE001 — already gone is fine
                pass
        self.rows = []
        y = 0
        for i, it in enumerate(self.items):
            g = surfer.group(0, y)
            g.set_clip(COL_W - F(12), ROW_H)
            g.add(surfer.rect(0, 0, COL_W - F(12), ROW_H - 2, C_PANEL))
            name = it["filename"][:-3]
            g.add(surfer.label(name, F(10), F(5), C_INK, MID))
            tags = [t for t in (it.get("tags") or []) if t]
            sub = "by %s" % (it.get("username") or "?")
            if tags:
                sub += "   " + " ".join("#" + str(t) for t in tags[:3])
            g.add(surfer.label(sub[:64], F(10), F(26), C_DIM, UI))
            kb = surfer.label("%.1fK" % ((it.get("size") or 0) / 1024.0),
                              0, F(15), C_DIM, UI)
            # right-aligned inside the ROW's own width, by MEASURING the
            # label rather than counting characters
            kb.x_pos = (COL_W - F(12)) - F(10) - kb.w
            g.add(kb)
            g.on_touch = self.tapper(i)
            self.list.add(g)
            self.rows.append(g)
            y += ROW_H
        # A refill that keeps its offset looks EMPTY when the new list is
        # shorter than the old scroll position — the editor's Files
        # dialog learned this one.
        self.list.scroll_to(0, 0)

    def tapper(self, i):
        """A tap ASKS; `frame()` acts. Downloading replaces the sketch
        and rebuilds this very list, and doing that from inside the
        touch dispatch frees the tree the dispatch is still walking.

        Six pixels, which must stay under surfer's eight: past that the
        scrollview steals the gesture and hands the row a synthetic UP,
        so a flick down the list would launch whatever it passed."""
        def hit(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                self._down = (x, y)
            elif phase == surfer.TOUCH_UP and getattr(self, "_down", None):
                dx, dy = x - self._down[0], y - self._down[1]
                if abs(dx) < TAP_SLOP and abs(dy) < TAP_SLOP:
                    self.pending = i
                self._down = None
        return hit

    def launch(self, i):
        if self.busy is not None or not (0 <= i < len(self.items)):
            return
        it = self.items[i]
        url = it.get("download_url") or ""
        if not url:
            self.say("that sketch has no file behind it", C_WARN)
            return
        if not url.startswith("http"):
            url = API + url
        name = it["filename"][:-3]
        self.say("downloading %s..." % name, C_DIM)
        self.busy = net.get(url, timeout_ms=25000,
                            done=lambda r, n=name: self.arrived(r, n))

    def arrived(self, r, name):
        self.busy = None
        if not r.ok:
            self.say("could not download %s: %s"
                     % (name, r.error or "status %s" % r.status), C_WARN)
            return
        source = r.text
        if not source.strip():
            self.say("%s came back empty" % name, C_WARN)
            return
        self.save(name, source)
        self.display.fill(0)
        self.display.show()
        if self.runner.run(name, source) and not self.running:
            # a sketch loaded onto a stopped transport never gets a tick
            self.transport(True)

    def save(self, name, source):
        """Keep the sketch, so `edit("sketches/<name>.py")` can open it.

        Best effort: a filesystem that will not take it costs the copy
        and not the run, because the source is already in hand."""
        try:
            import os
            try:
                os.mkdir("sketches")
            except OSError:
                pass
            with open("sketches/%s.py" % name, "w") as f:
                f.write(source)
            try:
                import fs
                fs.sync()          # web's IndexedDB is not durable until
            except Exception:      # noqa: BLE001
                pass
        except Exception as e:     # noqa: BLE001
            print("amyworld: could not save %s.py: %r" % (name, e))

    # ---------------------------------------------------------- the tick
    def frame(self):
        """The app's frame, on WHICHEVER page is up.

        A sketch is running on this board, so going back to the knob
        pages must not stop it — only the keyboard is page-gated, and
        the app does that gating because only it knows which page won."""
        self.encoder.frame()
        if self.pending is not None:
            i, self.pending = self.pending, None
            self.launch(i)
        self.runner.tick()
        # ONLY WHEN IT MOVED. This runs on every frame of the app,
        # including the frames where another page is on screen, and
        # set_text on a node damages it whether anything changed or not.
        enc = "encoder %d%s" % (self.encoder.read(),
                                "   click" if self.encoder.button() else "")
        if enc != self._enc_shown:
            self._enc_shown = enc
            self.enc_out.set_text(enc)
        # the tempo is the MACHINE's, so something else may have moved it
        bpm = synth.tempo()
        if abs(bpm - self.bpm) > 0.5:
            self.bpm = bpm
            self.tempo_k.value = self.knob_of(bpm)
            self.show_tempo()

    def keys(self, events):
        """The page's share of the keyboard: whatever is not a hotkey
        goes into the search box, and Enter runs the search. The app
        hands these over only while this page is up."""
        for ev in events:                # (kind, text, shift, ctrl)
            if ev[0] == surfer.KEY_ENTER:
                self.search()
            else:
                self.q.key(ev)

    # ---------------------------------------------------------- teardown
    def stop(self):
        """Stop and forget the sketch — what the panel's Clear does."""
        self.runner.stop()
        self.splash()

    def close(self):
        if self.busy is not None:
            self.busy.cancel()
            self.busy = None
        self.runner.stop(quiet=True)
        self.display.destroy()
