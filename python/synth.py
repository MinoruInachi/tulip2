"""synth — who owns which AMY synth, oscillator and sequencer slot.

AMY's numbers are GLOBAL. `amy.send(synth=5, ...)` reconfigures synth 5
for the whole machine, and tulip2 runs several apps at once, so an app
that picks its own numbers is betting that nothing else picked the same
ones. That bet was already lost before this module existed: gamma9001
wrote sequencer tags 0..127 and parallax's song wrote 100+, so running
both wiped out half a drum pattern. This module hands the numbers out
instead.

    import synth

    bass = synth.Synth(polyphony=2, patch=1, tag="mygame")
    bass.send(note=36, vel=1, pan=0.1)
    bass.release()              # num_voices=0: the voices go back

    (DRUMS come two ways, and which one you want is decided by ONE
    question: does the note pick the sound, or does the channel?

        # a KIT — one instrument, the NOTE picks the drum. Right for
        # playing drums from a keyboard or a MIDI file.
        drums = synth.DrumSynth(kit=0, tag="mygame")   # TR-808
        drums.send(note=36, vel=1)                     # the kick

        # ONE SAMPLE as an instrument — the CHANNEL picks the sound.
        # Right for a drum machine, a pad grid, a track per sound.
        clap = synth.DrumHitSynth("TR-808 Clap", tag="mygame")
        clap.hit()                                     # no note at all

    A kit CANNOT do the second job: its note is spoken for, so you can
    never ask it for a particular sample, and the kits between them
    reach only 96 of the library's 155 sounds. Reaching for a kit and
    then sending a sample number as the note is the classic version of
    this mistake — every sound comes out as the same drum pitched into
    the basement, low and four seconds long, because a sample played
    below its root is resampled slower.

    Neither is a bare Synth(patch=384) — that loads a kit and then
    clobbers the flags that make it one — and neither is
    patch_string="v0w7p3Z", which is a wire message and belongs in this
    module rather than in an app.)

Three pools, because a real app needs all three:

    Synth(polyphony=n)   an AMY instrument — notes, patches, polyphony
    Oscs(n)              n oscillators inside one private AMY synth —
                         PCM one-shots, noise beds, per-frame voices
    Seq(n)               sequencer slots ("tags") — a pattern in C

Each takes a `tag`: a label, normally the app's name. A Group is that
label with the three constructors hanging off it, which is how an app
should do it:

    snd = synth.Group("parallax")
    bass = snd.Synth(polyphony=2, patch=1)
    song = snd.Seq(120)

    class Parallax(ui.App):
        def activate(self):     snd.unmute()
        def deactivate(self):   snd.mute()
        def closing(self):      snd.release()

Those three hooks are the point. unmute really is the mirror of mute:
Seq remembers the events it wrote and puts them back, Oscs re-drives
what it was last told, Synth restores its level. That symmetry is the
bug this repo has already written by hand twice — parallax's deactivate
deleted the song's sequencer tags and its activate never rebuilt them,
so the second visit was sfx over a silent loop.

But that shape is for a GAME (parallax) or an instrument (voices), whose
sound nobody asked to keep hearing. A MUSIC app — gamma9001, tb303 — has
no deactivate at all: two of them loaded together are meant to run on one
clock, in sync, while you are somewhere else entirely. Such an app stops
by muting its own Seq rather than by sending `sequencer_run=0`, which
would stop every other app on the machine as well (see send() below).

EVERY GROUP ALSO HOLDS ONE OF AMY'S 16 BUSES — its own volume and its
own reverb/chorus/echo/EQ, so per-app mixing costs nothing to anybody
else: `snd.volume(0.6)`, `snd.fx(reverb=[...])`, `snd.fade(400)`. Bus 0
is the machine's shared default (REPL, MIDI keyboard, adopted synths).
See the buses section below.

AND MUSIC APPS SHARE A DOWNBEAT: write pattern events at
`synth.downbeat() + step * TICK` with `period=loop` and a pattern
started over one already playing comes in on the shared bar instead of
asserting a bar of its own. See downbeat() below.

OR AN APP HAS A SEQUENCER OF ITS OWN. All of the above is the COMMON one,
which is what a Group is on unless it says otherwise and what a music app
wants. `synth.Group("parallax", bpm=132)` runs beside it at its own tempo,
moved by nobody and moving nobody: a game with a song in it, a demo. Either
way `snd.sequencer` is the one a Group plays from. See Sequencer below.

`synth.report()` prints who holds what. `synth.release_tag(name)` works
from the REPL when an app died without cleaning up.

WHERE THE NUMBERS COME FROM

    synths   17.. -- 0, 1, 2 and 10 are AMY's default synths, and 1..16
                     are the MIDI channels, so an allocator that handed
                     out 5 would answer to a MIDI keyboard. An Oscs block
                     takes a number out of this pool too — it IS a synth
                     underneath, one voice of `count` oscillators.
    oscs     amy's -- NOTHING HERE HANDS OUT A RAW OSC NUMBER ANY MORE.
                     Every oscillator on the machine belongs to some
                     synth's voice, amy places it, and an app addresses
                     `synth=n, osc=i` with i relative to the voice. The
                     old top-down carve of the pool's far end was a bet
                     that amy's own allocator would never reach it — a
                     bet, not a contract, and it is gone.
    slots    0.. -- contiguous blocks.

The ceilings are the running AMY's, read once from `c_amy.limits()`.
tulip2 sizes the pools the same on device and desktop (1024 oscs, 192
voices) so that an app allocating here behaves the same in both places —
amy's own defaults are 250/64. The voice count is sized to the osc pool
(a voice costs oscs_per_voice oscs, so 1024 oscs run dry around 204 Juno
voices), not to any limit of amy's.

EVERY USER OF THIS MODULE HAS AN AMY. The old no-AMY degradation path —
allocations succeed, sends dropped — is gone: no target ships without
the binding any more, and a machine that silently makes no sound is a
worse failure than an import error that says so. `live()` survives as an
always-True shim because shipped apps (and World downloads) still call
it as a gate.
"""

import sys


class _NotTulipcc:
    """Stand-in for the `tulip` module amy goes looking for.

    Since amy 1.2.94 its generated C-API resolver runs, at import:

        try:  import tulip as _capi_tulip
        except ImportError:  _capi_tulip = None

    and then getattrs `amy_send`, `amy_ticks_ms` and friends off it,
    preferring c_amy and falling back to that. It means tulipcc's C
    module. What it finds on sys.path here is python/tulip.py — an
    application entry point that BOOTS THE WHOLE MACHINE when imported.

    So `import amy` from a context that is not already a running Tulip
    (a headless test, `micropython apps/parallax.py`) built a second
    Tulip on top of the first: two consoles, two REPLs, and surfer's
    2048-node pool exhausted before the real app drew anything.

    Claiming the name for the duration of amy's import gives the
    resolver something inert — every `amy_*` getattr comes back None,
    which is right, because c_amy supplies all of them. Then we hand the
    name back, so `import tulip` at the REPL still boots Tulip the way
    it is documented to."""


_tulip_claimed = "tulip" in sys.modules
if not _tulip_claimed:
    sys.modules["tulip"] = _NotTulipcc()
try:
    # Every target ships these. A build where they are missing is a
    # build error, and raising here — with the real ImportError under
    # it — beats a machine that allocates happily and never sounds,
    # which is what the old degradation path amounted to.
    import c_amy
    import c_bus
    import amy
    # The sequencer is Tulip's (drivers/bus_seq.c), not AMY's, and so are its
    # wire codes. Teach amy.send() the keywords; ticks leads the message, as
    # it schedules everything after it. Keep in step with HOST_LEADING and
    # HOST_CODES in tools/gen_amy_kwmap.py, the C copy of the map.
    amy.add_wire_codes([("ticks", "HL")], leading=True)
    amy.add_wire_codes([("sequencer_run", "zYI")])
    # amy.load_sample() copies PCM into AMY through its C API. The package
    # finds that by name in c_amy, but c_amy.pcm_alloc / pcm_write are
    # Tulip's own (drivers/pcm_mem.h) and take other arguments, so hand it
    # AMY's pair.
    amy._pcm_alloc = c_amy.amy_pcm_alloc
    amy._pcm_write = c_amy.amy_pcm_write
finally:
    if not _tulip_claimed:
        del sys.modules["tulip"]

c_amy.start()

# amy's constants, reachable from an app that must not `import amy`
# itself: synth.amy.PCM, synth.amy.SINE, synth.amy.FILTER_LPF...
_wire = amy

# The don't-print-note-warnings bit every Synth here sends (see
# Synth.send). Read off amy where it has the name, with the number as
# the fallback for an amy that predates the constant.
_NO_NOTE_WARN = getattr(amy, "SYNTH_FLAGS_NO_NOTE_WARNINGS", 0) or 8

# The two bits that make a kit a kit (see DrumSynth): notes route
# through the MIDI note-command table — the note picks the DRUM — and
# note-offs are dropped so a drum rings out. Read off amy the same way.
_KIT_FLAGS = ((getattr(amy, "SYNTH_FLAGS_NOTES_VIA_MIDI", 0) or 1)
              | (getattr(amy, "SYNTH_FLAGS_IGNORE_NOTE_OFFS", 0) or 2))

# Where amy's baked drum-kit bank starts: patch 384 is kit 0.
FIRST_KIT = 384

# 0..16 are spoken for: AMY's default_synths claims 0 (bleeper), 1
# (Juno), 2 (DX7) and 10, and amy_midi.c routes MIDI channel n straight
# at synth n. Allocating from 17 keeps a plugged-in keyboard working.
# (What each CHANNEL should hold — per-channel patches, which one is
# drums — is unsettled; the half-built voices app is meant to own it.)
FIRST_SYNTH = 17

# Fallbacks for firmware whose c_amy predates limits(). These only have
# to match what the drivers ask for — see drivers/amy_desktop.c. `pcm`
# is the size of the ROM sample bank amy was BAKED with rather than a
# config field: 24 with -DGAMMA9001 (the TR-808 set plus five
# wavetables), 16 without, and a build that got the wrong one plays
# gamma9001's kit as wavetable data.
_LIMITS = {"oscs": 1024, "voices": 192, "synths": 64, "slots": 1024,
           "buses": 16, "pcm": 24, "block": 256}
try:
    _LIMITS = c_amy.limits()
except AttributeError:
    pass                # older firmware: the defaults above are amy's own

# THE BLOCK IS A BUILD FLAG, AND AMY'S OWN PYTHON DOES NOT KNOW IT. Every
# tulip2 target compiles amy with BLOCK_SIZE_BITS=6 -- a 64-sample block,
# 1.45 ms at 44100 -- but the frozen `amy` package carries a GENERATED
# constants.py that says AMY_BLOCK_SIZE=256 whatever the build was given,
# and amy.render() and amy.test count blocks with it. So the running C's
# answer (limits()["block"], reported by every driver) is written over the
# constant here, once, at import; `block` in the fallback above is what a
# firmware too old to report one was built with.
try:
    amy.AMY_BLOCK_SIZE = _LIMITS.get("block", 256)
    # the sample rate too: the web is 48 kHz, and so is a board whose
    # codec is clocked that way
    amy.AMY_SAMPLE_RATE = _LIMITS.get("rate", amy.AMY_SAMPLE_RATE)
except (AttributeError, TypeError):
    pass


def live():
    """Always True now — every build ships AMY, and importing this module
    on one that does not is an ImportError rather than a silent machine.
    Kept because shipped apps and World downloads still call it as a
    gate (`SND = synth.live()`)."""
    return True


def limits():
    """The running AMY's pool sizes: oscs, voices, synths, slots — plus
    `pcm`, how many samples are in its baked ROM bank."""
    return dict(_LIMITS)


def send(**kw):
    """An AMY message that belongs to nobody: tempo, volume, reverb,
    sequencer_run, reset. These really are machine-wide — there is one
    tempo and one reverb — so they are not allocated, just passed
    through.

    Two of them are sharper than they look, because tulip2 runs several
    apps at once and they are meant to play TOGETHER:

    `sequencer_run=0` stops the machine's clock, so it stops every other
    app's pattern too. A music app that wants to stop should mute its own
    Seq — the events go away, the clock keeps running, and the drum
    machine in the next window does not miss a beat. Nothing here should
    ever send 0; the C sequencer with no events costs nothing.

    `reset=RESET_TIMEBASE` restarts the bar for everyone — and NOTHING
    HERE SHOULD SEND IT ANY MORE, a start button included.

    THE REASON CHANGED UNDER THIS RULE AND THE RULE DID NOT. It used to
    be a THREAD RACE as well as a machine-wide act:
    amy_reset_sysclock() ran in the wire parse on the CALLING thread,
    zeroing the clocks while the render thread was inside
    sequencer_check_and_fill, and a reset sent at ~4 s of uptime smeared
    a live pattern into a continuous roll for a second or more,
    severity varying run to run. That is FIXED upstream
    (shorepine/amy#1081, in 1.2.146): the reset travels as an ordinary
    event and the counters restart at the next audio block boundary, so
    it cannot race the render thread and queued events keep their
    relative timing across it.

    What survives the fix is the part that was never about threads: the
    bar is SHARED. Rewinding it is right for the app that asked and
    wrong for every other app on the clock, which is why "the bar
    starts now" is done by PHASE instead — write every event at
    tick + (seq_tick() + 2) and subtract the same phase from the
    playhead, which is what gamma9001, its exported modules and the
    tracker all do.

    `volume` IS NOT MACHINE-WIDE IN AMY ANY MORE — since buses landed
    (amy 1.2.131) it is the addressed BUS's mixdown level, bus 0 when
    unaddressed. A bare `synth.send(volume=x)` therefore means the
    MASTER here: it is remembered and applied to every bus as
    master * that group's own volume, so settings' knob still turns the
    whole machine down without flattening the per-app levels under it.
    `send(bus=n, volume=x)` addresses one bus and passes through
    untouched, but a Group's volume() is the door an app should use.

    An app that sets one of these owns putting it back the way it wants
    it on activate, because the app it switched away from is just as
    entitled to have changed it."""
    if "tempo" in kw:
        try:
            common._bpm = float(kw["tempo"])
        except (TypeError, ValueError):
            pass
    if "volume" in kw and "bus" not in kw:
        try:
            _MASTER[0] = float(kw.pop("volume"))
        except (TypeError, ValueError):
            kw.pop("volume", None)
        _apply_master()
        if not kw:
            return
    _send(**kw)


# --------------------------------------------------------------- sequencers
class Sequencer:
    """A clock to play on: a tempo, a count of ticks, 48 to the quarter
    note, and a bar line. drivers/bus_seq.c has one for every bus.

        synth.common                            # the one everybody shares
        snd = synth.Group("gamma9001")          # plays on it
        snd = synth.Group("parallax", bpm=132)  # has its own
        snd.sequencer.tempo()                   # whichever that is

    THE COMMON ONE is what makes a drum machine in one app and a bass line
    in another play together, so it is what nearly every music app wants.
    Read its tempo and follow it; only a tempo control sets it.

    ONE OF YOUR OWN is for music that belongs to one app: a game's song is
    at the speed it was written at whatever the machine is doing, and
    opening the game does not change anybody else's tempo. It takes no
    more memory or time than sharing, but nothing lines up with it.

    A Group's Seq, Ticks and fade() are on its sequencer. `ticks=` in a
    send() is on the common one, unless a fourth number names another."""

    def __init__(self, number=0, bpm=None):
        self.number = number
        self._bpm = float(bpm or 108.0)     # what bus_seq.c starts at
        self._anchor = None
        self.held = False
        if number:
            c_amy.seq_tempo(number, self._bpm)

    def tempo(self, new=None, nudge=0.0):
        """Read it, or set it, in BPM."""
        if new is not None:
            # nudge= runs the clock that much fast or slow without saying
            # so: how something that keeps it on a beat moves it along
            # while everyone goes on reading the tempo it really is.
            if self.number:
                c_amy.seq_tempo(self.number, new * (1.0 + nudge))
            else:
                send(tempo=new * (1.0 + nudge))
            self._bpm = float(new)
        return self._bpm

    def tick(self):
        """Where it is now. A playhead is `(tick() - downbeat) % loop`."""
        return c_amy.seq_tick(self.number) if self.number else seq_tick()

    def soon(self, offset=0):
        """The earliest tick a write can land on: synth.soon() has why."""
        return self.tick() + _LEAD + offset

    def ms_ticks(self, ms):
        """Milliseconds as ticks at its tempo; synth.ms_ticks()."""
        return max(1, int(ms * self._bpm * 48.0 / 60000.0 + 0.5))

    def downbeat(self):
        """The tick everything on it counts bars from: synth.downbeat()."""
        if self.held:
            # somebody is keeping its bars on a song's (rack): the first
            # pattern to start joins that bar where it is, as a second one
            # always has, and does not begin one at the press
            if self._anchor is None:
                self._anchor = 0
        elif self._anchor is None or not self.playing():
            self._anchor = self.soon()
        return self._anchor

    def hold(self, on=True):
        """Keep the bar where it is while nothing is playing, or stop. For
        whoever is holding the count on something outside it; rack, on the
        beat of a song. An app does not call this."""
        self.held = bool(on)

    def turn(self, ticks):
        """Everything on it `ticks` EARLIER in its bar from now on: after
        turn(48) the beat that was coming is played a beat later. The count
        goes back, so what is repeated is a beat already played, and no
        note-off is stepped over. Nothing is rewritten, and every pattern
        turns together."""
        ticks = int(ticks)
        if ticks > 0 and self.tick() >= ticks:
            c_amy.seq_move_tick(self.number, -ticks)

    def downbeat_tick(self):
        """The tick bars are counted from, without starting one."""
        return self._anchor or 0

    def playing(self):
        """Is there a pattern on it, or a Ticks handler, not muted?"""
        for a in _owned:
            if a.kind in ("seq", "ticks") and a.sequencer is self and _plays(a):
                return True
        return False

    def __repr__(self):
        return "<Sequencer %s %.1f BPM>" % (self.number or "common", self._bpm)


def _plays(a):
    """TWO SHAPES COUNT, and the second is easy to miss. A Seq block
    holding events is a pattern player. A live Ticks handler DECIDES its
    notes a window at a time and holds the bar just as hard, though its Seq
    is empty: `oneshot` deliberately records nothing (a replayed past
    one-shot fires immediately). Without it a generative app playing alone
    was given a fresh bar at every downbeat(), and a drum machine started
    over it was off its grid for good."""
    return not a.muted and (a.kind == "ticks" or (a.kind == "seq"
                                                  and bool(a._events)))


common = Sequencer()


def tempo(new=None, nudge=0.0):
    """The common sequencer's tempo, in BPM: read it, or set it.

    Every app on it shares this one, which is the point: a drum machine
    and a bass line loaded together are in sync because they are on the
    same transport. So a music app should ADOPT this on activate rather
    than re-assert its own, or switching windows would drag the tempo
    around. An app that wants a tempo to itself has a sequencer to itself:
    Group(name, bpm=)."""
    return common.tempo(new, nudge)


# ------------------------------------------------------------------- buses
# AMY renders 16 FX BUSES here (the drivers ask for them; amy's own
# default is 4), each with its own mixdown volume and its own reverb,
# chorus, echo and EQ. Bus 0 is the machine's shared default — the REPL,
# the default synths, a plugged-in MIDI keyboard — and 1..15 are handed
# out ONE PER TAG, so every app gets its own volume knob and its own
# effects without touching anybody else's. That flips the old rule:
# "one reverb belongs to the whole machine" was true when there was one
# reverb, and there are sixteen now.
_MASTER = [1.0]         # settings' knob; every bus volume rides under it
_buses = {}             # tag name -> bus number (1..buses-1)
_busvols = {}           # tag name -> that group's own volume
_bus_fx = {}            # bus number -> True once its FX were touched
_bus_warned = [False]
_FADE_STEPS = 8         # volume steps in a Group.fade()


def master():
    """The machine master volume — what a bare send(volume=x) sets."""
    return _MASTER[0]


def bus_of(name):
    """The bus a tag holds, or None if it never asked for one."""
    return _buses.get(name)


def bus_volume(name, v=None):
    """A tag's own level in the mix, under the master: read it with no
    argument, set it with one. Group.volume() is this by another name;
    something reaches a bus whose tag has no Group behind it (a
    bare Synth(tag=...)) through here."""
    if v is None:
        return _busvols.get(name, 1.0)
    _busvols[name] = float(v)
    # the bus it HOLDS, never one allocated for the ask: a mixer slider
    # dragged after its app quit must not hand a dead name a fresh bus
    b = _buses.get(name)
    if b is not None:
        _volume(b, name)


def _factor(app):
    """What an app's buses are multiplied by, on top of their own volume."""
    return _MASTER[0] * _applevel.get(app, 1.0)


def _volume(b, tag=None):
    """Tell AMY a bus's volume. Bus 0 is the prompt's and has no tag."""
    f = _factor(_bus_owner.get(tag))
    c_bus.base(b, f)
    _send(bus=b, volume=f * (1.0 if tag is None else _busvols.get(tag, 1.0)))


def app_volume(name, v=None):
    """A whole app's level, over whatever its own buses are at: read it
    with one argument, set it with two. REPL for the prompt's, a playing
    file and a MIDI keyboard included. rack's volume knob. It is after any
    effects a Tap puts the app through, so whoever holds one applies it to
    the bus the app comes out of."""
    app = None if name == REPL else name
    if v is None:
        return _applevel.get(app, 1.0)
    if v == 1.0:
        _applevel.pop(app, None)
    else:
        _applevel[app] = max(float(v), 0.0001)  # 0 has no way back out of it
    if app is None:
        _volume(0)
    for tag, b in _buses.items():
        if _bus_owner.get(tag) == app:
            _volume(b, tag)
    return v


def _waves_in(patch):
    """Every wave code in a patch string: `v0w12a10Z` -> [12]. The
    wire's own grammar, one letter then digits, so no amy import."""
    out = []
    i, n = 0, len(patch)
    while i < n:
        if patch[i] == "w":
            j = i + 1
            while j < n and "0" <= patch[j] <= "9":
                j += 1
            if j > i + 1:
                out.append(int(patch[i + 1:j]))
            i = j
        else:
            i += 1
    return out


def listens(a):
    """Whether one allocation READS THE AUDIO INPUT: an Oscs index that
    has been told wave=AUDIO_IN0/1 (rack's shape), or a Synth whose
    patch string carries that wave code. Read off the registry's own
    record rather than asked of amy, so it answers on web too."""
    ins = (amy.AUDIO_IN0, amy.AUDIO_IN1)
    if a.kind == "oscs":
        for d in a._last.values():
            if d.get("wave") in ins:
                return True
        return False
    if a.kind in ("synth", "adopted"):
        ps = getattr(a, "_config", {}).get("patch_string")
        if ps:
            for w in _waves_in(ps):
                if w in ins:
                    return True
    return False


def mixer():
    """The mixer's rows: one per tag holding a bus, in first-allocation
    order, each a dict -- name, bus, volume (the tag's own level, under
    the master), owner (the bar name the host stamped on it, or None
    for the prompt's), muted (everything under the tag is muted, which
    is what a backgrounded app looks like) and input (something under
    the tag listens to the audio input). Bus 0 is not a row: it is the
    machine's shared bus and the master IS its level."""
    rows = []
    seen = []
    for name in tags():
        b = _buses.get(name)
        if b is None:
            continue
        held = owned(name)
        seen.append(name)
        rows.append({"name": name, "bus": b,
                     "volume": _busvols.get(name, 1.0),
                     "owner": held[0].owner if held else None,
                     "muted": bool(held) and all(a.muted for a in held),
                     "input": any(listens(a) for a in held)})
    # a Group that asked for its bus and has allocated nothing under it
    # yet (bus() or volume() before its first Synth) -- still a bus
    extra = [(b, n) for n, b in _buses.items() if n not in seen]
    extra.sort()
    for b, name in extra:
        rows.append({"name": name, "bus": b,
                     "volume": _busvols.get(name, 1.0), "owner": None,
                     "muted": False, "input": False})
    return rows


def _apply_master():
    """Re-derive every bus's mixdown volume from master * its group's
    own level. Bus 0 has no group, so it gets the master straight."""
    _volume(0)
    for name, b in _buses.items():
        _volume(b, name)


def _bus_for(name):
    """The tag's own bus, allocated on first ask.

    Keyed by NAME rather than by Group object, because restarting an app
    re-imports its module and builds a fresh Group — the name is what
    survives, so a restart reuses its old bus instead of leaking one per
    cycle. Lowest free number first, to keep amy's per-block bus sweep
    short (it runs 0 up to the highest bus ever activated).

    None, with one printed complaint, when all fifteen are taken — the
    caller then plays through shared bus 0, un-knobbed but audible,
    which beats an app that raises on its twelfth neighbour."""
    if name in _buses:
        return _buses[name]
    total = _LIMITS.get("buses", 16)
    used = _buses.values()
    b = None
    for n in range(1, total):
        if n not in used:
            b = n
            break
    if b is None:
        if not _bus_warned[0]:
            _bus_warned[0] = True
            print("synth: no free bus (%d apps hold one); staying on bus 0"
                  % (total - 1))
        return None
    _buses[name] = b
    _bus_owner[name] = _owner[0]
    _busvols.setdefault(name, 1.0)
    # Clear the number's effects UNCONDITIONALLY. Within a session a
    # reused number may carry the last holder's rack (_bus_fx used to
    # gate on that), and after a SOFT RESET amy — in C — still holds the
    # dead session's, which the registry, rebuilt empty, cannot know
    # about. reset() deliberately no longer sweeps buses 1..15 (touching
    # one pins amy's per-block render sweep at that number for the whole
    # session), so allocation is where a bus gets clean. Level 0
    # allocates nothing — amy's config_* only build delay lines when a
    # level goes above 0.
    _bus_fx.pop(b, None)
    c_amy.seq_tempo(b, 0)       # and it may still have the last one's tempo
    _send_batch([dict(bus=b, reverb=[0]), dict(bus=b, chorus=[0]),
                 dict(bus=b, echo=[0]), dict(bus=b, eq=[0, 0, 0]),
                 dict(bus=b, dist_clip=0, dist_fold=0, dist_crush=0)])
    _volume(b, name)
    _retap()
    return b


def _bus_free(name):
    _buses.pop(name, None)
    _bus_owner.pop(name, None)
    _busvols.pop(name, None)
    _retap()


# ------------------------------------------------- another app's sound
_applevel = {}          # app -> its level, where that is not 1
_bus_owner = {}         # tag name -> the app that asked for the bus
_taps = {}              # slot number -> the Tap that has it
REPL = "REPL"


def sources():
    """The apps whose sound a Tap can take, by their names on the bar.
    The REPL is first and always there: it is whatever was played at the
    prompt, a file included, and AMY's shared bus, where a MIDI keyboard
    plays."""
    out = [REPL]
    for n in _bus_owner.values():
        if n is not None and n != _owner[0] and n not in out:
            out.append(n)
    return out


class Tap:
    """An app's sound as an INPUT, to do something to: rack does.

        t = synth.Tap("tb303")          # or synth.REPL
        o = snd.Oscs(2)
        o.send(0, wave=amy.CUSTOM, preset=t.left, vel=1, amp=1, pan=0)
        o.send(1, wave=amy.CUSTOM, preset=t.right, vel=1, amp=1, pan=1)

    While those play, the app is heard only through them, with its own
    effects and at its own level in the mixer. Stop them and it is heard
    as it was. release() ends it, and so does quitting the app that made
    it. An app that is not running yet, or quits and comes back, is taken
    when it plays. Several apps can be tapped at once, each by one Tap."""

    def __init__(self, name):
        self.by = _owner[0]
        self.name = name
        self.mask = 0
        if name == (self.by or REPL):
            raise ValueError("an app cannot take its own sound")
        for t in _taps.values():
            if t.name == name:
                raise ValueError("%s is already going through %s"
                                 % (name, t.by or REPL))
        for n in range(c_bus.SLOTS):
            if n not in _taps:
                break
        else:
            raise ValueError("no more than %d apps can be tapped" % c_bus.SLOTS)
        self.slot = n
        self.left = c_bus.PRESET + 2 * n
        self.right = self.left + 1
        _taps[n] = self
        self._aim()

    def _aim(self):
        """The buses that are that app's, now."""
        m = _mask(self.name)
        if m != self.mask:
            self.mask = m
            c_bus.tap(self.slot, m)

    def beat(self):
        """The app's own beat tracker, c_amy.beat()'s eight: (beats, bpm,
        confidence, last_ms, next_ms, onsets, level, now_ms). It runs while
        it is asked, a few times a second at least, whether or not anything
        is playing the Tap. bpm is 0 until it has heard a few seconds."""
        return c_bus.beat(self.slot)

    def bar(self):
        """Which beat is a bar's first, as far as it can tell: (one,
        confidence, sums). beat()'s next_ms is beat number `beats`, the
        first of a bar when (beats - one) % 4 == 0. sums is what it goes by,
        how hard each beat of four has been hit: beat n's is sums[n % 4].
        A guess: see beat_track.h."""
        return c_bus.bar(self.slot)

    def release(self):
        if _taps.get(self.slot) is self:
            del _taps[self.slot]
            c_bus.tap(self.slot, 0)


def _mask(name):
    """The buses that are an app's, as bits."""
    app = None if name == REPL else name
    m = 1 if app is None else 0
    for n, b in _buses.items():
        if _bus_owner.get(n) == app:
            m |= 1 << b
    return m


def meter(name, *groups, before=False):
    """How loud an app is, and any Groups with it: (left, right), the peak
    since the last call, where 1 is the most AMY can play cleanly. After
    effects and volume, so it is what is heard. None for no app. before=True
    is the app as it is on its own, ahead of any rack or Tap it goes
    through. There is one meter for the machine, so it is for whatever is on
    screen. vumeter.Meter draws it."""
    m = _mask(name) if name is not None else 0
    for g in groups:
        if g is not None and g.bus():
            m |= 1 << g.bus()
    return c_bus.meter(m, before)


def _retap():
    for t in _taps.values():
        t._aim()


# --------------------------------------------------------------- downbeat
_LEAD = 2       # ticks of headroom so a write lands before its first fire


def patch(*msgs):
    """A patch string built from amy KEYWORDS, never typed out.

        pulse = synth.patch(dict(osc=0, wave=amy.PULSE),
                            dict(osc=0, bp0="0,1,60,0"))
        Synth(polyphony=1, patch_string=pulse)

    A patch is a list of amy commands that set up one or more
    oscillators, and on the wire it is those messages concatenated —
    `v0w1Z`. That string is the thing an app should never contain:
    `w1` is a magic number for PULSE, `p3` for a sample, and the day
    amy renumbers a wave every hand-written patch in every app is
    quietly a different sound. `amy.message()` already formats one
    message from keywords; this joins them, which is the only part
    that was missing.

    Built ONCE, at construction or on a sample change — `amy.message()`
    costs ~550 us on the P4X (it slices the keyword map twice per
    argument and every number allocates on a PSRAM heap), which is
    nothing on a button press and would be real per note."""
    return "".join(_wire.message(**m) for m in msgs)


def amy_state(number):
    """Every command AMY holds for one synth, as the wire strings it
    would send to rebuild it -> a list, empty where it cannot be read.

    THE LAST LINE IS THE BUS, which is the one worth having: `y<bus>`
    then that bus's rack, with `k<level>` the chorus, `h` reverb, `M`
    echo, `x` EQ. It is AMY's own answer rather than our record of what
    we sent, which is the difference between checking and assuming —
    and it is what settles an argument about whether something is
    adding an effect nobody asked for.

    It was unreadable on a Tulip until the C binding behind it stopped
    being a stub: `amy.get_synth_commands()` worked under CPython amy
    and answered '' on every device."""
    try:
        return list(_wire._get_synth_commands(int(number), True))
    except Exception:                                 # noqa: BLE001
        return []


def bus_line(number):
    """Just the bus line from amy_state() — `y1V1...k0,...` — or ''."""
    for line in reversed(amy_state(number)):
        if line[:1] == "y":
            return line
    return ""


def fx_level(number, code="k"):
    """The level AMY currently has for one effect on a synth's BUS:
    `k` chorus (the default), `h` reverb, `M` echo. -> float, or None
    when the bus cannot be read.

    Reading the LEVEL rather than the whole line because that is the
    question anybody actually asks — is this effect on? — and because
    a caller comparing wire strings would have to know that `k0` and
    `k0,320,0.5,0.5` mean the same thing."""
    line = bus_line(number)
    if not line:
        return None
    i = line.find(code, 1)
    if i < 0:
        return None
    j = i + 1
    while j < len(line) and (line[j].isdigit() or line[j] == "."):
        j += 1
    try:
        return float(line[i + 1:j])
    except ValueError:
        return None


def soon(offset=0):
    """The earliest tick a write can safely land on, plus `offset`.

    A tick at or behind the playhead is NOT dropped any more — since
    amy #1036 ("past-ticks-play-now", in the pinned amy) a due or
    overdue one-off plays IMMEDIATELY instead of being silently lost,
    which is what un-broke the arpeggiator case that motivated this
    function's first draft. What the margin buys now is that the event
    fires AT THE TICK YOU MEANT rather than "right now, a little late":
    an effect whose second note rides `t + ms_ticks(45)` keeps its
    45 ms only if `t` itself is still in the future when the write
    lands.

    So every app that schedules anything writes `soon()` instead of
    `seq_tick()` by hand. IT IS NOT CALLED `next_seq_tick`, because
    what a caller wants is not "the next tick", it is "the soonest
    tick I am allowed to write" — `ui.soon()`'s sense of the word, one
    module over. The margin is `_LEAD`, the same number downbeat(),
    Ticks and Seq already clamp to, because two answers to one
    question is how they start disagreeing.

    WHY A MARGIN AT ALL: the tick advances as AUDIO renders, on
    another thread, while the caller is still formatting its message —
    58 us of laptop for a four-event effect against an 11.6 ms tick,
    but a PSRAM heap, a GC pass or a slow frame can all straddle a
    boundary, and an event that lands behind the playhead plays early
    (immediately) instead of on its tick. One tick of margin costs
    11.6 ms nobody can hear.

        t = synth.soon()
        s.send(note=83, vel=1, ticks=t)
        s.send(note=88, vel=1, ticks=t + synth.ms_ticks(45))

    Read the clock ONCE and add to it, rather than calling this twice:
    two calls can land either side of a tick and reorder the events.

    **AND A SCHEDULED EVENT CANNOT BE TAKEN BACK, SO THE SYNTH HAS TO
    OUTLIVE ITS OWN TAIL.** Omitting `tag` is what makes an effect cost
    no sequencer slot — the event goes into amy's anonymous pool, which
    is fire-and-forget by construction and has nothing to cancel it by.
    So `release()` on a synth whose last `ticks=` has not fired yet
    leaves that event pointing at a number amy no longer has, and it
    arrives to find nothing there:

        synth 22 not defined (get_flags)          x3
        synth 22 not defined (voice_for_event)
        synth 22 not defined (noteon_delay)

    Five lines per orphaned event, because a note reads all three off
    the instrument. Reported from a World app that allocated a coin
    sound PER BALL: the effect's tail landed 215 ms out and the ball
    was destroyed on a 200 ms timer, so every coin it ever played
    orphaned its own note-off by fifteen milliseconds.

    On a laptop that is noise — the sound already played, and the lost
    note-off would have stopped a synth that is gone anyway. **On the
    device it is an audible dropout**, for `_NO_NOTE_WARN`'s reason one
    section down: those prints leave through a 115200 UART from inside
    the audio path, ~4 ms a line against a block under 3 ms long.

    Two ways out, and the first is nearly always the right one. **A
    sound effect is not a per-object resource** — it is an instrument
    the APP owns and anything can play, which also stops an
    allocate/release cycle per object; a repeated note-on reuses its
    voice, so two callers overlapping choke each other exactly the way
    one instrument should. Where an effect really does belong to one
    object, delay the release past the tail
    (`self.ui.after(400, snd.release)`) rather than shortening the
    sound.
    """
    return common.soon(offset)


def downbeat():
    """The common sequencer's downbeat: the absolute tick every music
    app's step 0 anchors to.

    Write a pattern's events at `downbeat() + step * TICK` with
    `period=loop` and the C sequencer's mod arithmetic does the rest.
    If music is already playing, the standing anchor comes back: the
    pattern that just started SOUNDS from wherever the shared bar
    currently is, and its step 0 lands on everybody's bar line — a drum
    machine started over a running bass line comes in on the beat
    rather than asserting a bar of its own. If nothing is playing, the
    bar starts now (seq_tick() plus a small lead) and this start
    becomes the anchor the next app joins.

    Loops of different lengths agree as far as arithmetic allows: a
    16-step pattern beside a 64-step one shares every bar line; an odd
    7-step loop shares only what a 7-beat meter can. The anchor may be
    long in the past by the time an app adopts it — the mod arithmetic
    does not care, and a playhead computed as
    (seq_tick() - phase) % loop reads correctly either way.

    WHILE RACK LEADS THE SEQUENCER FROM A SONG the bar is the song's, and
    is kept with nothing playing (Sequencer.hold): the first pattern
    started comes in on the song's bar, mid-bar if that is where it is."""
    return common.downbeat()


def sequencer_of(name):
    """The sequencer an app is playing from now, or None: it is stopped, or
    it plays some other way and its tempo has to be listened for. `common`
    if any of it is on that one."""
    found = None
    for a in _owned:
        if a.owner == name and a.kind in ("seq", "ticks") and _plays(a):
            if a.sequencer is common:
                return common
            found = a.sequencer
    return found


def sequenced(name):
    """Is this app playing from the common sequencer now? Its tempo is
    tempo() then."""
    return sequencer_of(name) is common


def downbeat_tick():
    """The tick the shared bar counts from, without starting one."""
    return common.downbeat_tick()


def ms_ticks(ms):
    """Milliseconds as ticks of the common sequencer, at its tempo now.

    MUSICAL TIME ON PURPOSE, and for a fade that is the point: one
    scheduled in ticks stays glued to the pattern it is fading. For a
    SOUND EFFECT it is the thing to know about — a coin whose two
    bleeps are 4 ticks apart is 46 ms apart at 108 BPM and 25 ms apart
    at 200, so an effect that should always sound the same asks in
    milliseconds HERE, at the moment it plays, rather than storing a
    tick count somebody chose at one tempo."""
    return common.ms_ticks(ms)


_ms_ticks = ms_ticks         # the old private name, for anything holding it


def ticks_ms():
    """AMY's millisecond clock — a time base that advances as audio is
    rendered rather than as frames go by.

    NOT a way to schedule a NOTE: amy dropped `time=` in 1.2.111 and the
    sequencer's `ticks=` is the only scheduling primitive it has (see
    Seq). It IS the clock the CV and gate jacks are booked against —
    `gate.at()` and `tulip.cv_at()`, whose table is drained by the same
    render this counts — because there the consumer is tulip2's own C
    and can take an absolute millisecond."""
    return c_amy.ticks_ms()


def seq_tick(bus=0):
    """The C sequencer's current tick (48 PPQ) — where a playhead goes.

    With no argument it is the common one's, which `ticks=` schedules
    on. `snd.sequencer.tick()` is whichever a Group is on."""
    return c_amy.seq_tick(bus)


# ---------------------------------------------------------------- registry
_owned = []             # every live Alloc, in allocation order
_default_tag = [None]
_owner = [None]         # the app whose code is running now — the HOST's
                        # slot, set through owner(); never an app's


def tag(name):
    """The tag new allocations get when they don't name one.

    An app sets it once at the top instead of threading tag= through
    every call:  synth.tag("parallax")"""
    _default_tag[0] = name
    return name


def _tag_of(t):
    if t is not None:
        return t
    # "untagged" rather than None so report() reads, and so a stray
    # allocation made at the REPL can still be swept up by name.
    return _default_tag[0] or "untagged"


# ------------------------------------------------------------- ownership
#
# WHO GETS SWEPT WHEN THE APP QUITS, and it is a second column because
# the first one belongs to the app. The TAG above is the app's own
# label — it chooses it, `report()` prints it, `Group.release()` frees
# by it — and an app that tags nothing lands under "untagged", which no
# Group's release can ever reach. That is exactly how face_ball leaked:
# two bare `synth.DrumHitSynth(n)` beside a Group it released
# faithfully, and every quit left two synths, two voices and the
# untagged bus standing.
#
# The OWNER is the MACHINE's column: the host stamps every allocation
# with whichever app's code was running when it was made — build, a
# frame, a timer, a touch handler, a Ticks callback — and
# `UIScreen.quit` sweeps by it after the closing hook has run. It is
# the crash handler's blame rule applied to allocation: attribute the
# work to the app whose code is running, because that heuristic is the
# only one the host can apply without the app's cooperation, and an
# app's cooperation is exactly what cannot be assumed here.
#
# The key is the screen's BAR name ("face_ball 2"), never the app's
# ("face_ball"), for _unique_group's reason one layer up: a multi app
# runs twice, and sweeping by the shared name would silence the
# instance that did nothing. An allocation made at the PROMPT has no
# owner and is never swept — the REPL never quits, and an experiment
# typed at it is nobody's to take away.
def owner(name, retag=None):
    """HOST ONLY: name the app whose code is about to run.

    Returns the previous owner, so a caller scopes-and-restores around
    exactly the code that belongs to the app. `retag=` rewrites
    everything already stamped with that key onto the new name — how a
    screen adopts what its module allocated at import time, before the
    screen existed to be named."""
    prev = _owner[0]
    _owner[0] = name
    if retag is not None:
        for a in _owned:
            if a.owner == retag:
                a.owner = name
        for g in _groups.values():
            if g.owner == retag:
                g.owner = name
        for k in _bus_owner:
            if _bus_owner[k] == retag:
                _bus_owner[k] = name
        for t in _bus_owner:
            if _bus_owner[t] == name and name in _applevel:
                _volume(_buses[t], t)
        for t in _taps.values():
            if t.by == retag:
                t.by = name
        _retap()
    return prev


def app():
    """The app whose code is running, by its name on the bar, or None at
    the prompt. What an allocation made now would belong to."""
    return _owner[0]


def release_app(name):
    """HOST ONLY: everything one app allocated, however it tagged it.

    `UIScreen.quit` calls this after the closing hook, so a well-written
    app's own `snd.release()` has already emptied it and this finds
    nothing. It exists for the app that did not — and it returns how
    many allocations it found still live, so a test can tell the two
    apart."""
    if not name:
        return 0
    for t in [t for t in _taps.values() if t.by == name]:
        t.release()
    n = 0
    # Groups first: Group.release frees the group's bus with it and
    # takes the name out of the live-name table.
    for g in [g for g in _groups.values() if g.owner == name]:
        n += len(owned(g.name))
        g.release()
    # Then the strays — untagged, or tagged by hand with no Group.
    left = [a for a in _owned if a.owner == name]
    hit = []
    for a in left:
        if a.tag not in hit:
            hit.append(a.tag)
        a.release()
        n += 1
    # A stray's bus goes back only when NOTHING else lives under its
    # tag: "untagged" is shared, and an experiment at the prompt may be
    # holding the same bus.
    for t in hit:
        if not owned(t):
            _bus_free(t)
    return n


def wire(*msgs):
    """Send AMY's own TEXT protocol, already written out.

    `synth.send(**kw)` builds a wire message from keywords, which covers
    everything an app normally wants. This is the other door, for an app
    whose parameters ARE wire strings — amyboard's are, because its knob
    table is the same one the web editor uses and every entry carries its
    own `i%iv2f%v` to fill in. Rebuilding those as keywords would mean
    writing a second copy of AMY's grammar and keeping it in step.

    Batched, so N of them cost one call and not N (worth about 2x on the
    P4X — the note on _send_raw_batch has the measurement)."""
    _send_raw_batch(msgs)


def _send(**kw):
    """Every keyword message this module sends goes through here — one
    funnel, so the tuple coercion in _message() covers all of it."""
    _wire.send(**kw)


# A wire message is self-terminating (amy.message() returns "...Z"), so N
# of them concatenate into one string that the parser walks in one go.
# This used to claim the COST IS PER CALL, not per message, at 18x: 114
# sequencer writes as 55.7 ms unbatched against 2.7 ms batched.
#
# **THAT 18x WAS WRONG BY AN ORDER OF MAGNITUDE.** Re-measured on the
# P4X, three runs inside 0.5%, using Seq's own cached clear strings, the
# whole loop inside ONE timed statement, and an identical loop calling a
# no-op subtracted as the control:
#
#     114 no-op calls (the control)      566 us     5.0 us/call
#     114 individual send_raw()         1911 us
#     1 batched send_raw(), same 114     947 us
#     -> send_raw itself                          11.8 us/call
#     -> batching is worth                         2.0x
#
# So 1.9 ms, not 55.7; 12 us a call, not 489; 2x, not 18x. The old
# number was taken (babb36f) before c_amy.message() existed and before
# Seq cached its strings, with a loop that built every message via the
# PYTHON amy.message() inside the timed section — ~550 us each, which is
# 62.7 ms for 114 on its own, MORE than the 55.7 ms the slow arm was
# supposed to have cost in total. It was timing message building, and the
# two arms were not doing the same work.
#
# And 2.0x is the CEILING, not the typical case. A clear is the shortest
# message there is, so amy's parse is near nothing and the fixed per-call
# cost is the whole difference. With real note events (2854 chars for the
# same 114) parse dominates and the ratio measured **1.0x** — batching
# bought nothing at all. Batching is kept because it cannot hurt and
# still helps the short-message case; it is not load-bearing.
#
# 114 is not a hypothetical: it is parallax's song, and it deletes and
# rewrites the whole block every time you die and restart.
#
# Chunked by characters rather than sent as one unbounded string: 2626
# chars is the longest run actually measured working here, so stay near
# it instead of assuming the parser has no ceiling.
_BATCH_CHARS = 2048

# ...EXCEPT that a scheduling message OWNS THE REST OF THE STRING, so it
# is the last thing in its call. This is not amy losing an ability, it is
# amy 1.2.111 GAINING one, and reading it as a regression is the mistake
# to avoid: the wire is now
#
#     H<tick,period,tag><payload>
#
# where the payload is everything after the schedule command and MAY BE
# SEVERAL Z-TERMINATED MESSAGES. One tag can therefore fire a whole
# chord, or a note plus the filter sweep that shapes it, as one entry.
# Verified against 1.2.112 — stored whole, and all three play:
#
#     send:  H4,0,0i1n60l0.8Zi1n64l0.8Zi1n67l0.8Z
#     stored tag 0 tick 4 period 0 wire "i1n60l0.8Zi1n64l0.8Zi1n67l0.8Z"
#     fires: all three notes (note-offs for all three drew no complaint;
#            the same check on notes that never sounded prints two)
#
# The consequence for US is that N SEPARATE ENTRIES cannot share a call,
# because a second 'H' in the same string is payload TEXT rather than a
# command. Same 1.2.112, the shape this module used to send:
#
#     send:  H0,192,0i1n36l1ZH48,192,1i1n38l1ZH96,192,2i1n40l1Z
#     stored tag 0 wire "i1n36l1ZH48,192,1i1n38l1ZH96,192,2i1n40l1Z"
#            (tags 1 and 2 never written)
#
# and the wipe is the worse half, since it is what deactivate and quit
# run: `H0,0,0ZH0,0,1ZH0,0,2Z` clears tag 0 and LEAVES 1 and 2 playing.
# Nothing raises and nothing prints, which is why this is a rule in code
# rather than a note somebody has to remember.
#
# WHAT IS NOT EXPLOITED YET: `Seq` still puts one message in one slot, so
# a tracker row that hits four channels on one tick spends four tags on
# what could now be one. The slot budget is a real constraint here
# (tracker asks for CHANNELS * ROWS), so a set_many() is worth having —
# it is a design change rather than part of the rename, so it is not in
# this commit.
#
# WHAT IT COSTS is N-1 extra send_raw() calls and nothing else — Seq
# caches its wire strings (see _build), so mute/unmute build nothing and
# c_amy.message() is not on this path at all. At the 11.8 us a call
# measured above, a 114-slot wipe goes from 0.95 ms to 1.91 ms: **one
# millisecond**, inside a 16.5 ms frame. Every OTHER kind of message
# still batches — `amy_play_message` loops as it always did — so this
# costs the sequencer about a millisecond and nothing else anything.
def _schedules(m):
    """Is this a sequencer write? Then it is the last thing in its call —
    everything after its 'H' is that entry's payload."""
    return m[:1] == "H"


# c_amy.message() is amy.message() rewritten in C: ~590 us a message in
# Python against ~90 us here, and the same bytes, because every formatter
# in it calls MicroPython's OWN (mp_format_float is what `'%.6f' %` runs,
# mp_obj_print_helper is what `str()` runs) rather than the C library's.
# It covers all five argument types, ctrl-coefs included.
#
# It still returns None rather than guessing on input it does not
# reproduce -- an unknown keyword, a numeric string where an int was
# meant -- and then the Python runs and raises whatever it was going to
# raise. That is an ERROR path, not a coverage gap: nothing an app
# actually sends should reach it, and if something does, the message is
# still correct and only slower.
#
# INSTALLED OVER amy.message BELOW, so this is not just synth.py's fast
# path: every amy.send() anywhere on the machine goes through it.
_fast_message = getattr(c_amy, "message", None)
_py_message = _wire.message


def _fit_sequencer(kw):
    """The number of the sequencer this message's sound plays on: the one
    its ticks= names, else its synth's Group's, else the common one (0)."""
    t = kw.get("ticks")
    if isinstance(t, str):
        t = t.split(",")
    if isinstance(t, list) and len(t) > 3:
        try:
            return int(t[3])
        except ValueError:
            return 0
    n = kw.get("synth")
    if n is not None:
        for a in _owned:
            if a.live and a.kind in ("synth", "adopted", "oscs") and a.number == n:
                g = _groups.get(a.tag)
                return g.sequencer.number if g is not None else 0
    return 0


def _fit_on_its_sequencer(kw):
    """fit= is a number of ticks, and amy times a tick at the machine's
    tempo: it has no other. For a sound on a sequencer running at a tempo
    of its own that is the wrong length, so the ticks are turned into
    fit_ms here, at that sequencer's tempo, which amy plays without asking
    what a tick is.

    Every fit= carries a fit_ms: 0 where the ticks are right as they are,
    since amy goes on using a fit_ms it was given until it is given up.

    WORKED OUT WHEN THE MESSAGE IS BUILT. A sequencer whose tempo changes
    afterwards does not move a fit already sent, or a note already
    playing; send fit= again. On the machine's tempo amy follows both."""
    f = kw["fit"]
    ms = 0
    seq_tempo = getattr(c_amy, "seq_tempo", None)
    if f is not None and f > 0 and seq_tempo is not None:
        n = _fit_sequencer(kw)
        if n:
            bpm = seq_tempo(n)
            if bpm > 0 and bpm != seq_tempo(0):
                ms = f * 60000.0 / (bpm * 48)
    kw["fit_ms"] = ms


def _message(**kw):
    """Build one wire message, in C where that is exact.

    A TUPLE IS COERCED TO A LIST FIRST, for every list-shaped argument
    (`ticks`, `reverb`, `eq`...): amy's Python encoder str()s a tuple
    whole — parens and all — and the parser then reads garbage, with no
    error at either end. That is amy's bug to fix properly
    (shorepine/amy), but this function is the one funnel every message
    on the machine passes through, so coercing here closes the trap for
    every caller today."""
    for k in kw:
        if isinstance(kw[k], tuple):
            kw[k] = list(kw[k])
    if "fit" in kw and "fit_ms" not in kw:
        _fit_on_its_sequencer(kw)
    if _fast_message is not None:
        m = _fast_message(**kw)
        if m is not None:
            return m
    return _py_message(**kw)


# The install. _py_message was captured FIRST and the fallback goes to it
# by name, not through amy.message -- otherwise the fallback would find
# this function again and recurse until the stack ran out.
_wire.message = _message


def _send_raw_batch(wires):
    """Send an iterable of ALREADY-BUILT wire strings in as few calls as
    possible. The half of _send_batch that does not build anything, split
    out because Seq caches its strings — see Seq._build.

    A scheduling message goes out on its OWN call (see _schedules), and
    the check lives here rather than at the four call sites because
    getting it wrong is silent. Callers that never schedule — wire(),
    _send_batch — pay one string compare a message for that."""
    buf, n = [], 0
    for m in wires:
        if m is None:
            continue
        if _schedules(m):
            if buf:
                _wire.send_raw("".join(buf))
                buf, n = [], 0
            _wire.send_raw(m)
            continue
        if n + len(m) > _BATCH_CHARS and buf:
            _wire.send_raw("".join(buf))
            buf, n = [], 0
        buf.append(m)
        n += len(m)
    if buf:
        _wire.send_raw("".join(buf))


def _send_batch(msgs):
    """Send an iterable of amy kwargs dicts in as few calls as possible."""
    _send_raw_batch(_message(**kw) for kw in msgs)


class _Alloc:
    """Shared bookkeeping: a tag, a mute flag, and a place in _owned."""

    kind = "?"

    def __init__(self, tag=None):
        self.tag = _tag_of(tag)
        self.owner = _owner[0]   # the app whose code made this; see owner()
        self.muted = False
        self.live = True
        _owned.append(self)

    def _check(self):
        if not self.live:
            raise ValueError("%s was released" % self.kind)

    def mute(self):
        if self.live and not self.muted:
            self.muted = True
            self._mute()

    def unmute(self):
        if self.live and self.muted:
            self.muted = False
            self._unmute()

    def release(self):
        """Give the numbers back. Idempotent — quit paths run twice.

        **NOT WHILE A SCHEDULED EVENT IS STILL IN FLIGHT.** A synth's
        release un-defines it in amy (`num_voices=0`), and an event
        written with `ticks=` cannot be retracted — see `soon()` for
        the whole story and for what it prints five times when it
        lands on a number that has gone."""
        if not self.live:
            return
        self._release()
        self.live = False
        if self in _owned:
            _owned.remove(self)

    # subclasses fill these in
    def _mute(self):
        pass

    def _unmute(self):
        pass

    def _release(self):
        pass

    def _resync(self):
        """Put this allocation back into an amy that has just RESET --
        the overload failsafe, which frees every osc, forgets every
        instrument, clears every bus and wipes the sequencer. What is
        remembered here is what goes back; a muted one stays out, its
        unmute() will write it as always."""
        if not self.muted:
            self._unmute()


# ------------------------------------------------------------------ synths
def _synths_in_use():
    """number -> holder, for everything occupying a synth number: the
    allocator must step over an adopted one, and over an Oscs block —
    which is a synth underneath (one voice of `count` oscillators)."""
    used = {}
    for a in _owned:
        if a.kind in ("synth", "adopted", "oscs"):
            used[a.number] = a
    return used


def _free_synth_number(used):
    """The lowest free synth number, or MemoryError with the pool dry.
    One walk shared by Synth and Oscs, because two copies of an
    allocation rule is how they start disagreeing."""
    number = FIRST_SYNTH
    while number in used:
        number += 1
    if number >= _LIMITS["synths"]:
        raise MemoryError("no free AMY synth (%d in use, max %d)"
                          % (len(used), _LIMITS["synths"]))
    return number


class Synth(_Alloc):
    """One AMY instrument: `polyphony` voices, playing `patch`.

        pads = synth.Synth(polyphony=3, patch=0, tag="mygame")
        pads.send(note=60, vel=1.0)
        pads.all_off()
        pads.release()

    Any other keyword (oscs_per_voice, patch_string, synth_flags, bus…)
    is passed to the setup message untouched.

    The patch can come later, which is the shape an instrument
    chooser wants:

        pads = synth.Synth(polyphony=3)
        pads.send(patch=1)             # chosen once the UI knows one

    A DRUM KIT (384+, and 258) is NOT a bare `patch=` here — use
    DrumSynth below. A kit carries its own synth_flags inside its
    patch string, every reconfigure this class sends states
    synth_flags (the no-warn bit), and amy applies an event's flags
    AFTER the patch load — so a plain Synth(patch=384) loads the kit
    and then strips the very flags that make it one, and note=50
    plays as a pitched-down first drum instead of picking a drum.

    In that form the constructor only RESERVES the number and sends
    nothing — `num_voices` rides out with the first send instead. AMY
    given voices but no patch complains ("patch_number 65535 has 0
    num_deltas ... ignored") and leaves the instrument with no
    oscillators, so there is nothing to gain by telling it early.

    mute() is for going OFF SCREEN, not for a mixer: all notes off AND
    per-instrument level 0, so nothing sustains while you are away (the
    thing voices.py had to learn: a note held as you switch apps holds
    for as long as you are gone) and nothing is being rendered for an app
    nobody can see. unmute() puts the level back. To ride the level on a
    synth that is still on screen, use set_level()."""

    kind = "synth"

    def __init__(self, polyphony=1, patch=None, tag=None, number=None,
                 level=1.0, **kw):
        # amy caps an instrument at MAX_VOICES_PER_INSTRUMENT and ASKING
        # for more abort()s the board rather than failing (see amybench).
        if polyphony < 1 or polyphony > 32:
            raise ValueError("polyphony must be 1..32")
        used = _synths_in_use()
        if number is None:
            number = _free_synth_number(used)
        elif number in used:
            raise ValueError("synth %d is held by '%s'"
                             % (number, used[number].tag))
        self.number = number
        self.polyphony = polyphony
        self.patch = patch
        self.level = level
        self.configured = False
        self._config = {}        # the last reconfigure's kwargs, for _resync
        _Alloc.__init__(self, tag)
        # Its tag's own bus, so per-app volume and effects reach it.
        # Allocated here (not at first send) so volume() works on an
        # app that has not played a note yet.
        self.bus = _bus_for(self.tag)
        if patch is not None:
            kw["patch"] = patch
        if kw:
            self.send(**kw)

    def send(self, **kw):
        """amy.send() aimed at this synth. The first one carries
        num_voices and the tag's bus, so an app that names its patch
        later still gets the voices it asked for and lands on its own
        bus.

        A RE-PATCH KEEPS ITS BUS UPSTREAM NOW (shorepine/amy#1088, in
        1.2.139): a patch load inherits the instrument's standing bus
        and re-routes the rebuilt oscs, and the patch's own FX (a Juno
        patch's chorus) land on that bus too — so the standalone bus
        message this send used to chase every reconfigure with is gone.
        The bus is stated ONCE, in the first configured send; amy keeps
        it from there. The FLAGS are not so lucky — see below."""
        self._check()
        if not self.configured:
            self.configured = True
            kw["num_voices"] = self.polyphony
            if self.bus is not None:
                kw.setdefault("bus", self.bus)
            if "patch" in kw:
                self.patch = kw["patch"]
        reconf = ("patch" in kw or "patch_string" in kw
                  or "num_voices" in kw)
        if reconf:
            # kept so a reset can be undone: everything but the parts the
            # first send re-adds on its own (num_voices, bus) and the flag
            # this send ORs in below
            self._config = {k: v for k, v in kw.items()
                            if k not in ("num_voices", "bus", "synth_flags")}
            # Every synth this machine allocates skips amy's note on/off
            # warnings (SYNTH_FLAGS_NO_NOTE_WARNINGS, shorepine/amy#1091):
            # a sequencer joining the shared bar mid-cycle plays offs for
            # ons that never fired BY DESIGN, and on device those prints
            # land in the audio path through a 115200-baud UART — ~4 ms a
            # line against a block budget under 3 ms, an audible dropout
            # each (BENCH.md 2026-08-12). OR'd rather than defaulted, and
            # on every RECONFIGURE rather than only the first send,
            # because a patch load rebuilds the instrument with flags
            # reset to 0 (amy patches.c, unlike the bus it now inherits)
            # — a flag sent once would vanish with the first sample
            # change.
            kw["synth_flags"] = kw.get("synth_flags", 0) | _NO_NOTE_WARN
        _send(synth=self.number, **kw)

    def all_off(self):
        """Let go of every note this synth is holding.

        VELOCITY 0 WITH NO NOTE, and never note=0, vel=0, which is what
        this sent until 2026-12-26. On a synth with several voices amy
        takes that one as "forget the notes": it marks every voice free
        and releases none of them, so a held chord rings for ever and no
        later note-off can find it. Measured, a held Juno chord 2.5 s
        on: 0.153 after note=0, vel=0 and 0.000 after this."""
        self._check()
        _send(synth=self.number, vel=0)

    def set_level(self, level):
        self.level = level
        if not self.muted:
            _send(synth=self.number, synth_level=level)

    def _mute(self):
        _send(synth=self.number, vel=0)     # all notes off
        _send(synth=self.number, synth_level=0)

    def _unmute(self):
        _send(synth=self.number, synth_level=self.level)

    # -- played from the JACKS: amy's cv_trigger, spelled -----------------

    def cv_gate(self, gate_cv=2, pitch_cv=0, scale=12.0, offset=24.0,
                high=2.5, low=1.0, vel=1.0, note=60):
        """Play this synth from a GATE and a PITCH CV, inside amy.

            voice = snd.Synth(polyphony=1, patch=0)
            voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=0)   # 1V/oct on CV in 1

        A gate rising past `high` volts on CV input `gate_cv` fires a
        note-on, pitched `offset + scale * volts` off CV input
        `pitch_cv` (amy's own 1V/oct convention, the mirror of its
        note_output: C1 at 0 V, 12 semitones a volt); the gate falling
        under `low` sends all-notes-off. `pitch_cv=None` plays `note`
        every time instead -- a drum from a trigger. Nothing in Python
        is in the path: this is amy's `cv_trigger` (src/cv_trigger.c),
        polled once per rendered block, so the note lands within a
        block or two of the edge whatever the frame loop is doing.

        THE CV INPUTS ARE THE BOARD'S: 0 and 1 are the ADC's jacks, and
        2 is GATE IN read as 0 or 5 V (drivers/amy_p4.c), so the
        defaults are a converter box's shape -- gate on the gate jack,
        pitch on CV in 1. The thresholds are volts on whichever input
        the gate is, and 2.5 / 1.0 suit a 5 V gate on either.

        AMY'S OWN UNITS ARE NOT SEMITONES, and that cost a bench run:
        the trigger feeds `offset + scale * volts` through
        `midi_note_for_logfreq`, amy's LOG-FREQUENCY unit -- octaves,
        with 0 at 440 Hz (note 69). The 12 and 24 this method takes are
        semitones a volt and the note at 0 V, note_output's own
        spelling; the wire carries `scale / 12` and `(offset - 69) / 12`
        so the two agree. Sent as semitones they made note 357 + 144 V,
        which note_output then truncated to a byte -- a pitch that read
        as random.

        A TRIGGER IS CLEARED PER INPUT, NOT PER SYNTH, on amy's wire:
        `cv_trigger='2'` drops every trigger on input 2, another
        synth's included. So the module keeps what each synth asked
        for and restates the whole input on any change, and `_resync`
        puts it back after an overload reset (amy_reset clears them).
        Wire: `ig<gate>,<high>,<low>[,<pitch>,<scale>,<offset>],<template>`,
        scale and offset in amy's octaves (above), template
        `i<synth>n%vl<vel>` with `%v` amy's note as a float."""
        self._check()
        if int(gate_cv) == 2 or pitch_cv == 2:
            # CV input 2 IS the gate jack, and C only reads it once gate.py
            # has configured the pin and handed C its number -- until then
            # it reads 0 V and no trigger ever fires. Reading it does that.
            try:
                import gate
                if gate.supported():
                    gate.read()
            except ImportError:
                pass
        _cv_triggers[self.number] = (int(gate_cv), pitch_cv, float(scale),
                                     float(offset), float(high), float(low),
                                     float(vel), int(note))
        _restate_cv_triggers(int(gate_cv))

    def cv_gate_off(self):
        """Stop playing this synth from the jacks; other synths on the
        same gate input keep theirs."""
        old = _cv_triggers.pop(self.number, None)
        if old is not None:
            _restate_cv_triggers(old[0])

    def _release(self):
        # Falling silent is not the same as giving the voices back: an app
        # started and quit repeatedly would leak AMY's voice pool.
        if self.number in _cv_triggers:
            self.cv_gate_off()      # a trigger on a freed number plays nothing
        if not self.configured:
            return          # AMY was never told about it; nothing to undo
        _send(synth=self.number, vel=0)
        _send(synth=self.number, num_voices=0)

    def _resync(self):
        # amy has forgotten the instrument entirely, so this is the FIRST
        # send again -- num_voices and the bus ride along -- through
        # send(), so a DrumSynth re-states its kit flags the way it does
        # on any reconfigure. A synth that was never configured has
        # nothing to put back.
        if not self.configured:
            return
        self.configured = False
        self.send(**self._config)
        if self.muted:
            _send(synth=self.number, synth_level=0)
        elif self.level != 1.0:
            _send(synth=self.number, synth_level=self.level)
        if self.number in _cv_triggers:
            _restate_cv_triggers(_cv_triggers[self.number][0])

    def __repr__(self):
        return "<Synth %d x%d '%s'>" % (self.number, self.polyphony, self.tag)


# synth number -> (gate_cv, pitch_cv, scale, offset, high, low, vel, note):
# what each synth asked cv_gate() for. amy clears triggers by INPUT, so a
# change to one synth's is a rewrite of every synth's on that input.
_cv_triggers = {}


# amy's cv_trigger pitch: note = 12 * (offset + scale * volts) + ZERO_MIDI_NOTE
# (src/cv_trigger.c through midi_note_for_logfreq; amy.h's ZERO_MIDI_NOTE).
_ZERO_MIDI_NOTE = 69.0


def _cv_trigger_wires(number, spec):
    gate_cv, pitch_cv, scale, offset, high, low, vel, note = spec
    if pitch_cv is None:
        on = "%d,%g,%g,i%dn%dl%g" % (gate_cv, high, low, number, note, vel)
    else:
        # semitones a volt and the note at 0 V -> amy's octaves and its
        # log-frequency origin, so `note = offset + scale * volts` holds
        lf_scale = scale / 12.0
        lf_offset = (offset - _ZERO_MIDI_NOTE) / 12.0
        on = "%d,%g,%g,%d,%g,%g,i%dn%%vl%g" % (gate_cv, high, low, int(pitch_cv),
                                             lf_scale, lf_offset, number, vel)
    # falling: trigger UNDER low, re-arm OVER high -- amy reads the
    # order of the two thresholds as the polarity
    off = "%d,%g,%g,i%dl0" % (gate_cv, low, high, number)
    return on, off


def _restate_cv_triggers(gate_cv):
    """Clear input `gate_cv`'s triggers on the wire and send back every
    synth's that names it. Each is its own message: the template runs
    to the end of the message, so nothing may follow it."""
    _send(cv_trigger="%d" % gate_cv)
    for number in sorted(_cv_triggers):
        spec = _cv_triggers[number]
        if spec[0] != gate_cv:
            continue
        on, off = _cv_trigger_wires(number, spec)
        _send(cv_trigger=on)
        _send(cv_trigger=off)


def cv_triggers():
    """{synth number: spec} -- who is playing from the jacks. The spec is
    (gate_cv, pitch_cv, scale, offset, high, low, vel, note)."""
    return dict(_cv_triggers)


def cv_trigger_wires(number):
    """(on, off): the two `cv_trigger=` strings a synth's cv_gate() put
    on the wire, for a readout -- or None if it has none."""
    spec = _cv_triggers.get(number)
    return None if spec is None else _cv_trigger_wires(number, spec)


class DrumSynth(Synth):
    """A drum KIT on its own synth: the NOTE picks the drum.

        drums = synth.DrumSynth(kit=0, tag="mygame")   # kit 0: TR-808
        drums.send(note=36, vel=1)                     # ...the kick
        drums.set_kit(1)                               # TR-909, live

    `kit` is an index into amy's baked kit bank — 0, 1, 2… — and a raw
    patch number means the same thing: 384 folds back to kit 0
    (`kit % 384`), so DrumSynth(kit=384) and DrumSynth(kit=0) are one
    call. 258, amy's one kit-shaped patch outside the bank, passes
    through as itself. There is no polyphony parameter because a kit
    brings its own voices — the patch's preamble re-shapes the
    instrument, so a num_voices asked for here would be inert anyway.

    WHY A CLASS, not Synth(patch=384): a kit carries the flags that
    make it one INSIDE its patch string (`if3` — NOTES_VIA_MIDI, so
    the note picks a drum, and IGNORE_NOTE_OFFS, so it rings out),
    and amy applies an event's own synth_flags AFTER the patch load.
    Synth's reconfigure always states synth_flags (the no-warn bit),
    which therefore OVERWRITES the kit's — and note=50 comes out as
    the first drum pitched down instead of the drum at note 50. Every
    reconfigure here states the kit bits too (send() below), so the
    kit survives any patch change, the caller's own flags included."""

    @staticmethod
    def _fold(kit):
        return kit if kit == 258 else FIRST_KIT + (kit % FIRST_KIT)

    def __init__(self, kit=0, tag=None, **kw):
        Synth.__init__(self, kw.pop("polyphony", 1),
                       patch=self._fold(kit), tag=tag, **kw)

    def send(self, **kw):
        if (("patch" in kw or "patch_string" in kw or "num_voices" in kw)
                and "synth_flags" not in kw):
            kw["synth_flags"] = _KIT_FLAGS
        Synth.send(self, **kw)

    def set_kit(self, kit):
        """Change kits live, with the constructor's fold: an index or a
        raw patch number both land in the bank at 384."""
        self.send(patch=self._fold(kit))

    def __repr__(self):
        return "<DrumSynth %d kit %s '%s'>" % (
            self.number, self.patch, self.tag)


# ---- the sample catalogue, behind DrumHitSynth --------------------------
#
# `gamma_sounds` is generated from amy's own manifest and is frozen on
# every target. The NAME is gamma9001's, because that app asked for it
# first; the DATA is amy's whole baked percussion library and nothing
# about it is gamma9001's, which is why this module reads it too rather
# than keeping a second copy. Renaming the file would touch the
# generator, the manifest and ui.py's _DATA_TAILS for no behaviour, so
# it keeps its name and this comment explains it.
_HITS = None          # [(name, preset, root, bank)] — headers resolved
_HIT_BANKS = None


def _hits():
    global _HITS, _HIT_BANKS
    if _HITS is None:
        try:
            from gamma_sounds import SOUNDS
        except ImportError:
            raise RuntimeError("no sample catalogue on this build "
                               "(build/gen/gamma_sounds.py)")
        flat, banks, bank = [], [], None
        for name, preset, root, header in SOUNDS:
            if name is None:                    # a bank header row
                bank = header
                if bank not in banks:
                    banks.append(bank)
            else:
                flat.append((name, preset, root, bank))
        _HITS, _HIT_BANKS = flat, tuple(banks)
    return _HITS


def drum_hit_banks():
    """The names of amy's sample banks, in the catalogue's own order.

    Nine, not ten: the library lists TR-808 twice and the two are
    merged, since "all the 808 sounds" is what somebody picking one
    means by the name."""
    _hits()
    return _HIT_BANKS


def drum_hits(bank=None):
    """Every sample name, or one bank's — the list a chooser draws.

        for name in synth.drum_hits("Roland TR-808"):
            ...

    An app should read this rather than carrying its own copy of the
    table: 155 rows pasted into a source file is 155 rows that stop
    matching the build the first time amy's library changes."""
    return tuple(n for n, _p, _r, b in _hits()
                 if bank is None or b == bank)


def drum_hit_info(which):
    """(name, bank, preset, root) for one sample. `which` is a NAME or a
    PRESET number — see DrumHitSynth for how each is matched."""
    name, preset, root, bank = _find_hit(which)
    return name, bank, preset, root


def _find_hit(which):
    """One row of the catalogue, from a name or a preset number.

    AN INT IS A PRESET, never an index into the list. Both would be
    plausible and they overlap, so one of them has to be wrong silently
    — and a preset is the number that is actually stable: it is amy's
    own, it is what the catalogue stores, and it is what an app that has
    saved a choice will have saved. A list index is an artifact of the
    order these happen to be in. A preset nothing has raises rather than
    landing on a neighbour.

    A STRING is matched case-insensitively: exactly first, then as a
    unique substring, so "clap" finds "TR-808 Clap" and "hihat" — which
    seven of them contain — raises and says so instead of guessing."""
    rows = _hits()
    if isinstance(which, int):
        for r in rows:
            if r[1] == which:
                return r
        raise ValueError("no sample with preset %d — synth.drum_hits() "
                         "lists them" % which)
    want = str(which).lower()
    for r in rows:
        if r[0].lower() == want:
            return r
    hit = [r for r in rows if want in r[0].lower()]
    if len(hit) == 1:
        return hit[0]
    if not hit:
        raise ValueError("no sample called %r — synth.drum_hits() lists "
                         "them" % which)
    raise ValueError("%r matches %d samples (%s%s) — be more specific"
                     % (which, len(hit), ", ".join(r[0] for r in hit[:4]),
                        ", ..." if len(hit) > 4 else ""))


class DrumHitSynth(Synth):
    """ONE drum sound on its own synth, played without a note.

        clap = snd.DrumHitSynth("TR-808 Clap")
        clap.hit()                        # ...and that is the whole API
        clap.hit(vel=0.8, pan=-0.4)
        clap.hit(pitch=-5)                # five semitones down
        clap.set_sample("TR-909 Clap")    # a different sound, live

    THE OTHER HALF OF DrumSynth, and the difference is which question
    you are asking. A KIT is one instrument whose NOTE picks the drum,
    which is right for playing a kit from a keyboard or a MIDI file and
    wrong for a drum machine: there the CHANNEL picks the sound and the
    note, if it means anything, means pitch. Ask a kit for a particular
    sample and you cannot — the note is spoken for — and the kits only
    reach 96 of the library's 155 sounds anyway, with 27 of the 44
    Percussion samples on no note at all.

    So this is one sample as an instrument: gamma9001's eight channels
    are eight of these, and any app with a sound per track wants the
    same shape.

    WHAT IT EXISTS TO STOP is an app writing `patch_string="v0w7p3Z"`.
    That is a wire message — amy's own patch language — and the moment
    it is in an app it is a thing nobody can read, nobody can check,
    and everybody copies. Worse, it is only half the job: a sample has
    a ROOT NOTE, the pitch its recording sits at, and the roots in this
    library run from 35 to 90. Play one at a note that is not its root
    and it is resampled — lower AND longer together, so a hi-hat four
    octaves down is a four-second wash. `hit()` uses the sample's own
    root, so the default is the sound as recorded.

    `which` is a NAME or a PRESET number; `_find_hit` above has the
    matching rules. `polyphony` is 1 because a repeated hit re-uses its
    voice whatever it is (measured: four hits 60 ms apart render
    identically at 1 and at 4) — raise it only if you play SEVERAL
    PITCHES of this sample at once."""

    def __init__(self, which, tag=None, polyphony=1, **kw):
        name, preset, root, bank = _find_hit(which)
        self.name, self.preset, self.root, self.bank = name, preset, root, bank
        Synth.__init__(self, polyphony, tag=tag,
                       patch_string=self._patch(preset), **kw)

    @staticmethod
    def _patch(preset):
        """One PCM oscillator, which is what one drum out of a kit IS.

        Through `patch()` rather than a format string: `amy.PCM`
        rather than the 7 it happens to equal was always the rule, and
        the wire codes around it (`v`, `w`, `p`) are the same kind of
        magic one layer down. Nothing in tulip2 writes an AMY number
        down, and this module least of all."""
        return patch(dict(osc=0, wave=amy.PCM, preset=preset))

    def hit(self, pitch=0, vel=1, **kw):
        """Play it. `pitch` is semitones off the sample's own root, so 0
        is the recording as it was made — see the class docstring for
        why that default is the whole point."""
        self.send(note=self.root + pitch, vel=vel, **kw)

    def note(self, pitch=0):
        """The note number `hit(pitch)` would send, for an app writing
        its own sequencer events:

            seq.set(step, tick=t, period=p, synth=clap.number,
                    note=clap.note(), vel=1)

        A CHANGE OF SAMPLE MOVES THIS, because the new sample has its
        own root — so an app that sequences these has to rewrite its
        events when the sound changes, which is exactly what gamma9001
        does and for exactly this reason."""
        return self.root + pitch

    def set_sample(self, which):
        """Swap the sound, keeping the synth, the bus and the level.

        Events already scheduled for this synth survive it — an event
        names the SYNTH, not the sound — but any that carry a note are
        now aimed at the OLD root; see note()."""
        name, preset, root, bank = _find_hit(which)
        self.name, self.preset, self.root, self.bank = name, preset, root, bank
        self.send(patch_string=self._patch(preset))

    def __repr__(self):
        return "<DrumHitSynth %d '%s' (%s, preset %d, root %d) '%s'>" % (
            self.number, self.name, self.bank, self.preset, self.root,
            self.tag)


class Adopted(Synth):
    """A synth this app did not create and must not free — one of AMY's
    default instruments, or a MIDI channel.

        juno = synth.adopt(1, tag="mygame")    # the boot Juno

    Sends, mutes and reports like a Synth, but release() only lets go:
    no num_voices=0, because the synth belongs to the machine and the
    next app to ask for it expects to find it there. Two apps may
    adopt the same number — sharing is the point — so unlike Synth this
    never refuses.

    Sharing is also the whole of the choice: an app wanting a sound of
    its OWN allocates a Synth (or DrumSynth); adopt one of these when
    you want what everybody else has, or when several parts should
    move together. A `patch=` sent here re-patches every app on that
    number.

    (How the MIDI channels map to instruments — per-channel patches,
    which channel is drums — is UNSETTLED: voices is the half-built
    app meant to own that wiring. Until it does, treat the channel
    layout as amy's boot default and nothing more.)"""

    kind = "adopted"

    def _resync(self):
        pass            # amy's own synth; not ours to re-define

    def __init__(self, number, tag=None):
        self.number = number
        self.polyphony = 0          # not ours to know, and not ours to count
        self.patch = None
        self.level = 1.0
        # already set up by whoever owns it — never send it a num_voices,
        # and never move it onto a private bus: it is SHARED, and routing
        # it would drag every other adopter's sound with it.
        self.bus = None
        self.configured = True
        _Alloc.__init__(self, tag)

    def _mute(self):
        # All notes off, but NOT synth_level=0 the way a Synth does it: a
        # level is a persistent property of a synth we are only borrowing,
        # and leaving it at zero would silence whoever else is on it.
        _send(synth=self.number, vel=0)

    def _unmute(self):
        pass                # nothing was taken away

    def _release(self):
        _send(synth=self.number, vel=0)     # silence, but keep it

    def __repr__(self):
        return "<Adopted %d '%s'>" % (self.number, self.tag)


def adopt(number, tag=None):
    """Share one of AMY's standing synths (0, 1, 2, 10, or a MIDI
    channel) without taking it away from anyone else."""
    return Adopted(number, tag)


# -------------------------------------------------------------------- oscs
class Oscs(_Alloc):
    """`count` oscillators inside ONE private AMY synth.

        o = synth.Oscs(8, tag="gamma9001")
        o.send(3, wave=amy.PCM, preset=19, note=60, vel=0.8)
        o.off(3)
        o.release()

    Indices are 0..count-1 and they are RELATIVE — an app never sees a
    machine-wide oscillator number, because there is nothing safe to do
    with one. Underneath this is an ordinary AMY synth (`num_voices=1,
    oscs_per_voice=count`, no patch — amy reserves the oscs without
    configuring them, patches.c's own documented shape), and a send is
    `amy.send(synth=self.number, osc=i, ...)`: amy resolves the voice's
    base osc itself, so its allocator and this module can never disagree
    about who owns an oscillator. That replaces the old scheme, which
    carved raw numbers off the top of the pool and HOPED amy's voice
    allocator never climbed that high — a bet, not a contract.

    A sequencer event aimed at one of these carries the same address:
    `seq.set(i, synth=o.number, osc=3, note=60, vel=1)` — tb303's
    pattern is written exactly that way.

    What each index has been told is remembered and ACCUMULATED, because
    an osc here is a standing thing that messages nudge — parallax's
    engine is one `wave=NOISE, freq, filter_type, resonance` at startup
    and then `filter_freq, vel` every frame. So mute() can silence the
    whole run and unmute() rebuild it from the merged state. off()
    forgets, so a voice that stopped for a reason stays stopped. (amy
    can also answer the cumulated state itself now that the oscs live
    in a synth — `yield_synth_commands`, what amy_state() reads — but
    the record stays HERE: the web build has no binding for that read,
    and off()'s deliberate forgetting is a fact about intent that a
    state dump cannot carry.)

    oneshot=True for a run that RETRIGGERS instead — a PCM one-shot,
    where each send is a drum being struck. Nothing is remembered and
    unmute() stays quiet, rather than playing one phantom hit of
    whatever was last tapped."""

    kind = "oscs"

    def __init__(self, count, tag=None, oneshot=False):
        if count < 1 or count > _LIMITS["oscs"]:
            raise ValueError("count must be 1..%d" % _LIMITS["oscs"])
        self.number = _free_synth_number(_synths_in_use())
        self.count = count
        self.oneshot = oneshot
        self._last = {}
        _Alloc.__init__(self, tag)
        self.bus = _bus_for(self.tag)
        # One config send makes it real: a voice of `count` blank oscs,
        # on the tag's bus, with the no-warn bit — a note-off for a note
        # that never played is this class's normal traffic (off() on an
        # idle index), and on device those prints are audible dropouts.
        self._define()

    def _define(self):
        kw = dict(num_voices=1, oscs_per_voice=self.count,
                  synth_flags=_NO_NOTE_WARN)
        if self.bus is not None:
            kw["bus"] = self.bus
        _send(synth=self.number, **kw)

    def _resync(self):
        self._define()           # amy forgot the block; make it real again
        if not self.muted:
            self._unmute()       # ...and every osc what it was last told

    def _index(self, i):
        if i < 0 or i >= self.count:
            raise IndexError("osc %d of %d" % (i, self.count))
        return i

    def send(self, i, **kw):
        self._check()
        self._index(i)
        if not self.oneshot:
            held = self._last.get(i)
            self._last[i] = dict(held, **kw) if held else dict(kw)
        if not self.muted:
            _send(synth=self.number, osc=i, **kw)

    def off(self, i):
        """Silence one index and forget it: velocity 0 starts a release,
        WAVE_OFF stops a resonant filter humming on after it."""
        self._check()
        self._last.pop(i, None)
        self._off(self._index(i))

    def all_off(self):
        self._check()
        self._last = {}
        for i in range(self.count):
            self._off(i)

    def _off(self, i):
        _send(synth=self.number, osc=i, vel=0, wave=amy.WAVE_OFF)

    def _mute(self):
        for i in range(self.count):
            self._off(i)

    def _unmute(self):
        for i, kw in self._last.items():
            _send(synth=self.number, osc=i, **kw)

    def _release(self):
        # Silence first, then num_voices=0 — which hands the voice AND
        # every osc in it back to amy in one message, the same way
        # Synth._release does. The old per-osc sweep is what this was
        # before the oscs had a synth to belong to.
        for i in range(self.count):
            self._off(i)
        _send(synth=self.number, num_voices=0)

    def __repr__(self):
        return "<Oscs %d x%d '%s'>" % (self.number, self.count, self.tag)


# --------------------------------------------------------- sequencer slots
def _seq_blocks():
    return [a for a in _owned if a.kind == "seq"]


class Seq(_Alloc):
    """A contiguous block of `count` sequencer slots — AMY calls them
    tags; each one is a repeating event in the C sequencer.

        s = synth.Seq(128, tag="gamma9001")
        s.set(17, tick=36, period=192, synth=drums.number, note=36, vel=1)
        s.set_many(18, [dict(synth=1, note=60, vel=1),      # ONE slot,
                        dict(synth=1, note=64, vel=1)],     # a whole chord
                   tick=0, period=192)
        s.clear(17)
        s.release()

    period=0 (the default) is a one-shot at `tick`.

    Every set() is remembered, so mute() deletes the block from the
    sequencer and unmute() writes it back exactly as it was. AMY's
    sequencer runs in C and does not stop because your app went off
    screen, so deleting really is what deactivate wants — and the
    remembering is what makes coming back symmetric.

    It plays on `sequencer`, the common one unless told: a Group's Seq is
    on the Group's."""

    kind = "seq"

    def __init__(self, count, tag=None, sequencer=None):
        self.sequencer = sequencer or common
        top = _LIMITS["slots"]
        base = 0
        for blk in sorted(_seq_blocks(), key=lambda b: b.base):
            if base < blk.base + blk.count and base + count > blk.base:
                base = blk.base + blk.count
        if base + count > top:
            raise MemoryError("no room for %d sequencer slots (pool is %d)"
                              % (count, top))
        self.base = base
        self.count = count
        self._events = {}
        self._wires = {}          # index -> built wire string; see _build
        # The whole-block wipe, built HERE rather than on first use. It
        # depends only on base and count, and building it lazily would
        # put the one-off cost in the first mute() -- which for a game is
        # the first death frame, i.e. exactly the frame this cache exists
        # to protect. Construction is not in anyone's frame.
        self._clears = [_message(ticks=self._at(0, 0, t))
                        for t in range(base, base + count)]
        _Alloc.__init__(self, tag)

    def _at(self, tick, period, tag):
        """The schedule, with the bus on the end where it is not the
        common one's."""
        n = self.sequencer.number
        return [tick, period, tag, n] if n else [tick, period, tag]

    def slot(self, i):
        """The AMY tag for index i."""
        if i < 0 or i >= self.count:
            raise IndexError("slot %d of %d" % (i, self.count))
        return self.base + i

    def set(self, i, tick=0, period=0, **kw):
        """Write one slot. kw is a normal amy.send() — synth= or osc=,
        note, vel, whatever the event should do when it fires."""
        self.set_many(i, [kw], tick=tick, period=period)

    def set_many(self, i, msgs, tick=0, period=0):
        """Write ONE slot that fires SEVERAL messages — a chord, or a note
        plus the filter move that shapes it, on one tag.

            s.set_many(4, [dict(synth=1, note=60, vel=1),
                           dict(synth=1, note=64, vel=1),
                           dict(synth=1, note=67, vel=1)], tick=0, period=192)

        `msgs` is a list of amy.send() kwargs; they fire in order, at the
        same tick, and clear together because they are one tag.

        This exists because amy's scheduling command owns the rest of its
        string: `H<tick,period,tag><payload>` and the payload may be any
        number of Z-terminated messages (see _schedules). It is the same
        property that stops separate ENTRIES sharing a call, so the thing
        that costs a call per slot is also what buys this.

        Worth reaching for when SLOTS are the constraint rather than
        messages, which for a pattern app is usual: a four-channel
        tracker row is four tags as four set() calls and one as a
        set_many(), against a block whose size is `CHANNELS * ROWS`."""
        self._check()
        if not msgs:
            raise ValueError("set_many needs at least one message")
        self._events[i] = (tick, period, msgs)
        self._wires[i] = self._build(i, tick, period, msgs)
        if not self.muted:
            self._write(i)

    def oneshot(self, i, tick, **kw):
        """Fire kw ONCE at absolute tick `tick`, on slot i, and forget
        it: by the time anyone could mute() this block the shot is
        history, so nothing is remembered and unmute() will not replay
        it — a replayed past one-shot fires immediately, which for a
        volume fade would snap the level around. Overwrites whatever
        repeating event slot i held. Group.fade() is the caller this
        was written for."""
        self._check()
        self._events.pop(i, None)
        self._wires.pop(i, None)
        if not self.muted:
            # the cancel first: see _write. A one-shot that has already
            # FIRED released its slot on its own, so for the usual ring
            # of them this clears nothing; one that has not yet fired
            # would otherwise stay beside the new one and fire too.
            _send_raw_batch((self._clears[i], self._build(i, tick, 0, [kw])))

    def clear(self, i):
        self._check()
        self._events.pop(i, None)
        self._wires.pop(i, None)
        # MUST be a list: amy's wire encoder str()s a tuple whole and the
        # parser then reads garbage. And it must be THREE values -- see
        # _build.
        _send(ticks=self._at(0, 0, self.slot(i)))

    def clear_all(self):
        self._check()
        self._events = {}
        self._wires = {}
        self._wipe()

    def _build(self, i, tick, period, msgs):
        """The wire string for one slot, built ONCE and kept.

        `amy.message()` costs ~550 us on the P4X — it slices the keyword
        map two ways per argument and formats every number, and both
        allocate, which is the expensive thing on a PSRAM heap. mute()
        deletes the whole block and unmute() writes all of it back, so a
        song rebuilt every string it had already built: parallax's 114
        events cost ~75 ms of pure string construction, inside the frame
        you die in.

        A wire string is a pure function of (tick, period, slot, msgs) and
        set() is the ONLY thing that changes any of those, so it can be
        built there and joined later. Measured on the P4X: 550 us a
        message to build, 3.0 us to reuse one — 180x, and it is the same
        bytes either way.

        The SCHEDULE GOES ON THE FIRST MESSAGE ONLY and the rest follow it
        raw: `H<tick,period,tag><msg0>Z<msg1>Z...`. amy takes everything
        after the schedule command as that entry's payload and plays all
        of it when the tag fires, which is what set_many() is.

        ALWAYS three values in that command. amy 1.2.111 made `tag`
        optional, and a 1- or 2-value `ticks=` is not a shorthand: it
        stores the event in an anonymous pool PAST the addressable tag
        range, where nothing can cancel or replace it. Every slot this
        class hands out is one an app expects to be able to rewrite and to
        delete on mute(), so the tag is never left off.
        """
        head = dict(msgs[0])
        head["ticks"] = self._at(tick % period if period else tick, period,
                                 self.slot(i))
        wire = _message(**head)
        for m in msgs[1:]:
            wire += _message(**m)
        return wire

    def _write(self, i):
        # THE CANCEL FIRST, since amy 1.2.166 (shorepine/amy#1156): a tag
        # is no longer a slot that a second send overwrites -- events on
        # a tag ACCUMULATE, each send adding an entry beside the last, and
        # `ticks="0,0,tag"` is the only way to take a tag back. Every
        # slot this class hands out is one an app rewrites in place (a
        # tracker cell retyped, a drum step re-lit, a sample changed), so
        # a bare re-send would leave the old event playing under the new
        # one. Two calls, not one: a scheduling message owns the rest of
        # its string (see _schedules), so the clear cannot share a call
        # with the write. ~12 us each on the P4X.
        _send_raw_batch((self._clears[i], self._wires.get(i)))

    def _wipe(self):
        # Built once: this is `count` messages and it runs inside the
        # frame that an app dies in (see _send_batch). The clears depend
        # only on base and count, which never change for the life of the
        # block, so rebuilding them per mute() was the same waste as
        # rebuilding the events — and once the events were cached it was
        # the LARGER half: measured 36.5 ms against unmute's 4.8.
        #
        # These used to share one call and cannot now — a clear is a
        # scheduling message, so it owns the rest of its string and a
        # batch of them cancels only the first tag. See _schedules. It
        # costs about a millisecond for a whole block; the caching is
        # what was doing the real work anyway.
        _send_raw_batch(self._clears)

    def _mute(self):
        self._wipe()

    def _unmute(self):
        # Nothing is built here: set() did it. This is `count` writes,
        # one call each — see _schedules for why they cannot share one.
        _send_raw_batch(self._wires.values())

    def _release(self):
        self._wipe()

    def __repr__(self):
        return "<Seq %d..%d '%s'>" % (self.base, self.base + self.count - 1,
                                      self.tag)


# ------------------------------------------------------------- tick hooks
#
# A CALLBACK ON THE MACHINE'S MUSICAL CLOCK, for the app whose next note
# cannot be written down in advance — a probability, a generative rule, a
# line being improvised. `Seq` answers "play this pattern"; this answers
# "ask me what to play, in time, for ever".
#
# WHY THERE IS NO C IN IT, though the sequencer is ours now and the
# obvious move is a callback from it. The sequencer (drivers/bus_seq.c)
# counts ticks in `seq_block_start`, amy's block-start hook, which is THE
# RENDER PATH. MicroPython is
# not reentrant, so nothing there may touch the VM: it would have to be a
# ring in C drained from the host tick, midi_q.h's shape. And having done
# that, what the drain knows is "the tick count is now N" — which is
# exactly what `seq_tick()` already returns, for free, from the same
# counter. The hook cannot buy accuracy that the poll has not got, because
# the VM cannot run where the extra accuracy lives. So this is Python, and
# the C submodule, the three drivers and the QSTR rebuild are all
# untouched.
#
# WHAT IT DOES BUY, and it is the whole point: the poll runs in TULIP.PY'S
# HOST TICK, beside midi and wifi and task — so it does not care which app
# is on screen. A backgrounded app's `frame()` stops; its music does not,
# and now neither does the code DECIDING that music. That is the property
# an app cannot build for itself.
#
# THE ONE DISCIPLINE: A HANDLER SCHEDULES, IT DOES NOT SOUND. It is called
# from the frame loop, so a `hit()` inside it lands with frame jitter and
# you have rebuilt a hand-rolled clock with a better counter behind it.
# The handler is therefore handed a WINDOW OF TICKS THAT HAS NOT HAPPENED
# YET and is expected to write events into it — `Seq.oneshot(i, tick)` —
# where being early by a frame or by ten costs precisely nothing.


class Ticks(_Alloc):
    """A handler called on the machine's musical clock, always AHEAD of
    the playhead, to schedule what has not been decided yet.

        def schedule(t0, t1):
            # every tick in [t0, t1) is in the future. Write to it.
            for t in range(t0, t1):
                if t % 12 == 0 and random.random() < 0.5:
                    seq.oneshot(next(ring), t, synth=n, note=36, vel=1)

        ticks = snd.Ticks(schedule, ahead=48)

    `ahead` is how far in front of the playhead the window runs, in
    sequencer ticks (48 PPQ, so 48 is a quarter note). Bigger is safer
    against a stalled frame and further from "live"; the window has to
    outlast the worst frame the machine will have, and 48 ticks is half a
    second at 120 BPM against a 17 ms frame.

    The window is CONTIGUOUS AND COVERED EXACTLY ONCE: a slow frame hands
    over a wider window in ONE call rather than a burst of ticks, so a
    handler that has to schedule a span is given the span. The exception
    is a stall long enough to push the window behind the playhead, and
    there the ticks that went by are simply LOST — they are in the past,
    and nothing can be scheduled into the past. A sequencer that catches
    up stutters.

    It only fires while the machine's transport is running, because
    `seq_tick()` only advances then — so an app needs no separate check
    for the clock being stopped, only for its own stop, which is what
    mute() is. unmute() RE-ANCHORS rather than covering the gap it was
    muted for: a paused app owes nothing.

    An exception drops the handler with one traceback, midi.py's rule
    and for midi.py's reason — it runs in the host tick, so throwing
    sixty times a second would bury the console and take the frame with
    it. The app keeps running; only its scheduler is gone."""

    kind = "ticks"

    def __init__(self, fn, ahead=48, tag=None, sequencer=None):
        self.sequencer = sequencer or common
        # A lookahead shorter than the write lead is not a lookahead: the
        # event would land at or behind the tick it was written for.
        if ahead <= _LEAD:
            raise ValueError("ahead must be more than %d ticks" % _LEAD)
        self.fn = fn
        self.ahead = int(ahead)
        # The first tick this handler has NOT yet been asked about.
        self.next = self.sequencer.soon()
        _Alloc.__init__(self, tag)

    def _poll(self):
        if self.muted:
            return
        now = self.sequencer.tick()
        target = now + self.ahead
        if target <= self.next:
            return
        t0 = self.next
        # NEVER HAND OVER A TICK THE PLAYHEAD HAS REACHED. In the steady
        # state t0 is already a whole `ahead` in front and this does
        # nothing; it bites on the first call and after a stall, which
        # are exactly the two moments the window would otherwise open in
        # the past — and amy fires a past event immediately, so that is a
        # stutter rather than a note.
        #
        # AND THIS IS ALSO THE ENTIRE CATCH-UP POLICY, which is worth
        # saying because the obvious version is a tunable cap on how much
        # gets handed over at once, and that cap is unreachable: `next` is
        # always some earlier `now + ahead`, so a stall of more than
        # `ahead` ticks has already pushed it behind the playhead, where
        # this clamp takes it. A stall therefore LOSES the ticks it slept
        # through, by construction rather than by decision — which is the
        # behaviour you want anyway. A sequencer that catches up stutters.
        if t0 < now + _LEAD:
            t0 = now + _LEAD
        self.next = target
        self.fn(t0, target)

    def _unmute(self):
        self.next = self.sequencer.soon()

    def _release(self):
        self.fn = None

    def __repr__(self):
        return "<Ticks ahead=%d '%s'%s>" % (self.ahead, self.tag,
                                            " muted" if self.muted else "")


# ------------------------------------------------ the overload failsafe
#
# amy's own emergency brake (api.c): a smoothed render load at or above
# 0.98 for 250 ms frees every osc, forgets every instrument, clears every
# bus and wipes the sequencer, then plays a descending doot. It keeps the
# machine responsive -- too much polyphony starves the frame loop before
# anything else -- and until this it did so SILENTLY as far as Python
# was concerned: every Seq still remembered its pattern, every Synth its
# patch, and the apps played on into nothing. `c_amy.overloads()` counts
# the trips (drivers/audio_tap.h chains the hook); the host tick asks
# here once a frame and, on a change, everything the registry holds is
# put back from what it already caches. Order matters: instruments
# first, since every event names one, then the raw osc blocks, then the
# sequences, then the tick handlers, then the bus volumes amy set back
# to 1.0. What cannot come back is a Group's FX rack -- only the fact of
# one is remembered, not its numbers -- and amy's own default synths.
_overloads = [None]


def resync():
    """Rebuild amy from the registry after a reset. Idempotent."""
    order = {"synth": 0, "adopted": 0, "oscs": 1, "seq": 2, "ticks": 3}
    n = 0
    for a in sorted(list(_owned), key=lambda a: order.get(a.kind, 4)):
        if a.live:
            a._resync()
            n += 1
    for q in [common] + [g._seqr for g in _groups.values()
                         if g._seqr is not None]:
        q.tempo(q._bpm)
    _apply_master()
    return n


def overload_poll():
    """Once a frame, from the host tick. Returns a sentence to put on
    the console when the failsafe has tripped since the last look, after
    putting the registry back; None otherwise."""
    if not live() or not hasattr(c_amy, "overloads"):
        return None
    count, load = c_amy.overloads()
    if _overloads[0] is None:
        _overloads[0] = count
        return None
    if count == _overloads[0]:
        return None
    _overloads[0] = count
    n = resync()
    return ("AMY overloaded (render load %.2f, too much polyphony) and "
            "reset itself; %d synths, sequences and oscillators restored. "
            "Effects racks are not." % (load, n))


def tick_poll():
    """Drive every registered handler. Called once a frame from tulip's
    HOST tick — never from an app's frame — which is what makes a
    handler outlive being switched away from."""
    for a in list(_owned):
        if a.kind != "ticks" or not a.live:
            continue
        # The handler is APP code running from the host's tick, so it
        # runs under its own owner — what it allocates is the machine's
        # to sweep when its app quits, same as a frame's allocations.
        prev = _owner[0]
        _owner[0] = a.owner
        try:
            a._poll()
        except Exception as e:
            a.release()
            print("tick handler '%s' raised, dropped:" % a.tag)
            sys.print_exception(e)
        finally:
            _owner[0] = prev


# ------------------------------------------------------------------ groups
class Group:
    """Everything one app owns, under one name.

        snd = synth.Group("parallax")
        bass = snd.Synth(polyphony=2, patch=1)
        oscs = snd.Oscs(9)
        song = snd.Seq(120)

        class Parallax(ui.App):
            def activate(self):     snd.unmute()
            def deactivate(self):   snd.mute()
            def closing(self):      snd.release()

    Those three hooks are the whole reason this exists. An app's audio
    lives in C and does not care that its Python went off screen, and
    getting the teardown/rebuild pair symmetric by hand is the bug that
    has already been written twice here.

    A Group also holds ONE OF THE MACHINE'S 16 BUSES (allocated the
    first time anything audible is made through it), which is what per-
    app mixing hangs off:

        snd.volume(0.6)                  # this app's level in the mix
        snd.fx(reverb=[0.4, 0.85, 0.5, 3000])   # this app's reverb
        snd.fade(400)                    # fade this app out, in C

    Everything else on the machine is untouched — the FX rack an app
    draws is its own now, not a fight over one global reverb.

    And it plays on a sequencer: the common one, or with `bpm=` one of its
    own at that tempo. `sequencer=` is another Group's, for an app with two
    Groups in one song. See Sequencer."""

    def __init__(self, name, bpm=None, sequencer=None):
        self.name = _unique_group(name)
        self.owner = _owner[0]   # the app whose code made this; see owner()
        _groups[self.name] = self
        self._fadeseq = None
        self._bpm = bpm
        self._shares = sequencer
        self._seqr = None        # its own, once it has been asked for

    @property
    def sequencer(self):
        """The one this group plays on. Its own is its bus's, so it is
        made with the bus, and with none to be had it is the common one."""
        if self._bpm is None:
            return self._shares or common
        b = _bus_for(self.name)
        if b is None:
            return common
        if self._seqr is None or self._seqr.number != b:
            self._seqr = Sequencer(b, self._bpm)
        return self._seqr

    def bus(self):
        """This group's own bus number, allocated on first ask (or None
        with the pool dry — the group then plays through shared bus 0)."""
        return _bus_for(self.name)

    def volume(self, v):
        """This group's level in the final mix: its bus volume, scaled
        under the machine master. Sequenced notes, live sends and raw
        oscs all ride it, with no per-synth bookkeeping."""
        _bus_for(self.name)      # allocated on first ask, so this works
        bus_volume(self.name, v)  # on an app that has not played yet

    def fx(self, **kw):
        """Effects for THIS group alone — reverb=[...], chorus=[...],
        echo=[...], eq=[...] aimed at its private bus, amy's own
        argument shapes. What used to need the machine's one reverb is
        per-app now."""
        b = _bus_for(self.name)
        if b is None:
            return
        _bus_fx[b] = True
        _send(bus=b, **kw)

    def fade(self, ms, to=0.0):
        """Ramp this group's volume to `to` over ms, scheduled into the
        C sequencer — no per-frame Python, and it keeps fading while
        the app is backgrounded or the caller has no frame at all (an
        exported beats module is the case this was written for). Eight
        volume steps in musical time; the group's volume() is `to` from
        here on, so the next volume(x) or unfaded start snaps back."""
        b = _bus_for(self.name)
        if b is None:
            return
        if self._fadeseq is None or not self._fadeseq.live:
            self._fadeseq = Seq(_FADE_STEPS, self.name,
                                sequencer=self.sequencer)
        frm = _busvols.get(self.name, 1.0)
        _busvols[self.name] = float(to)
        now = self.sequencer.tick()
        total = self.sequencer.ms_ticks(ms)
        for k in range(_FADE_STEPS):
            f = (k + 1.0) / _FADE_STEPS
            self._fadeseq.oneshot(
                k, now + _LEAD + int(total * f),
                bus=b, volume=_factor(_bus_owner.get(self.name)) * (frm + (float(to) - frm) * f))

    def Synth(self, polyphony=1, patch=None, **kw):
        return Synth(polyphony, patch, tag=self.name, **kw)

    def DrumSynth(self, kit=0, **kw):
        return DrumSynth(kit, tag=self.name, **kw)

    def DrumHitSynth(self, which, **kw):
        return DrumHitSynth(which, tag=self.name, **kw)

    def adopt(self, number):
        return Adopted(number, self.name)

    def Oscs(self, count, oneshot=False):
        return Oscs(count, self.name, oneshot)

    def Seq(self, count):
        return Seq(count, self.name, sequencer=self.sequencer)

    def Ticks(self, fn, ahead=48):
        return Ticks(fn, ahead, self.name, sequencer=self.sequencer)

    def owned(self):
        return owned(self.name)

    def mute(self):
        mute_tag(self.name)

    def unmute(self):
        unmute_tag(self.name)

    def release(self):
        release_tag(self.name)
        self._fadeseq = self._seqr = None
        if _groups.get(self.name) is self:
            del _groups[self.name]

    def __repr__(self):
        return "<Group '%s' %d>" % (self.name, len(self.owned()))


# ----------------------------------------------------------------- by tag
def owned(tag=None):
    """Everything allocated, or everything under one tag."""
    if tag is None:
        return list(_owned)
    return [a for a in _owned if a.tag == tag]


def tags():
    """Every tag holding something, in first-allocation order."""
    out = []
    for a in _owned:
        if a.tag not in out:
            out.append(a.tag)
    return out


def mute_tag(name):
    """Silence everything one app owns — its deactivate hook."""
    for a in owned(name):
        a.mute()


def unmute_tag(name):
    """Put back exactly what mute_tag() took away — its activate hook."""
    for a in owned(name):
        a.unmute()


# ------------------------------------------------------- group names
#
# A GROUP'S NAME IS AN IDENTITY, and a MULTI app hands out the same one
# twice. `release_tag` gives back everything in the registry under a
# name — which is exactly right for one app quitting, and catastrophic
# for the second copy of a multi one: two `friend`s both allocate under
# "friend", so quitting either released the OTHER'S synths and freed the
# bus they were sharing. Reported from the desktop as a friend that was
# playing music crashing with `ValueError: synth was released` the
# moment its twin in the next window was closed — a crash in the app
# that did nothing, caused by the one that went away.
#
# So a name in use gets a number, the way the task bar de-duplicates a
# second `edit` to `edit 2`. It is a LIVE-name check and not a
# once-ever counter, which is what keeps the other rule working: an app
# that quits and restarts finds its name free again and takes its old
# bus back (see _bus_for), rather than leaking one per cycle.
_groups = {}            # live Group name -> the Group holding it


def _unique_group(name):
    if name not in _groups:
        return name
    n = 2
    while "%s %d" % (name, n) in _groups:
        n += 1
    return "%s %d" % (name, n)


def release_tag(name):
    """Hand back every number one app holds — its quit hook. The tag's
    bus goes back too; the next holder of the number gets it with the
    last tenant's FX cleared (see _bus_for)."""
    for a in owned(name):
        a.release()
    _bus_free(name)


def in_use():
    """How much of each pool is spoken for: (used, total) per kind.

    Adopted synths are counted under 'adopted' and not against the
    allocatable range — they were already there. An Oscs block counts
    against 'synths' (it holds one of those numbers) and 'voices' (one),
    as well as reporting its oscillators."""
    synths = len([a for a in _owned if a.kind in ("synth", "oscs")])
    adopted = len([a for a in _owned if a.kind == "adopted"])
    voices = (sum(a.polyphony for a in _owned if a.kind == "synth")
              + len([a for a in _owned if a.kind == "oscs"]))
    oscs = sum(a.count for a in _owned if a.kind == "oscs")
    slots = sum(a.count for a in _owned if a.kind == "seq")
    return {"synths": (synths, _LIMITS["synths"] - FIRST_SYNTH),
            "adopted": (adopted, FIRST_SYNTH),
            "voices": (voices, _LIMITS["voices"]),
            "oscs": (oscs, _LIMITS["oscs"]),
            "slots": (slots, _LIMITS["slots"]),
            "buses": (len(_buses), _LIMITS.get("buses", 16) - 1)}


def report():
    """Print who holds what. `import synth; synth.report()` at the REPL."""
    u = in_use()
    print("  synths %d/%d   voices %d/%d   oscs %d/%d   slots %d/%d"
          "   buses %d/%d"
          % (u["synths"][0], u["synths"][1], u["voices"][0], u["voices"][1],
             u["oscs"][0], u["oscs"][1], u["slots"][0], u["slots"][1],
             u["buses"][0], u["buses"][1]))
    if not _owned:
        print("  nothing allocated")
        return
    for name in tags():
        held = owned(name)
        b = _buses.get(name)
        print("  %-14s %s%s%s"
              % (name, ", ".join(repr(a) for a in held),
                 "  bus %d @%.2f" % (b, _busvols.get(name, 1.0))
                 if b is not None else "",
                 "  (muted)" if held and all(a.muted for a in held) else ""))


def reset():
    """Forget everything and put AMY back the way it boots.

    tulip.py calls this at startup, which matters after a SOFT RESET:
    Ctrl-D drops every Python object, so the registry comes back empty
    while AMY — running in C — still has whatever the last session set
    up. Without this the second boot's first allocation lands on a synth
    that is still configured and still sounding."""
    for a in list(_owned):
        a.live = False
    del _owned[:]
    _default_tag[0] = None
    _owner[0] = None
    _groups.clear()
    _buses.clear()
    _bus_owner.clear()
    _busvols.clear()
    _bus_fx.clear()
    _applevel.clear()
    for n in range(_LIMITS.get("buses", 16)):
        c_bus.base(n, 1.0)
    _taps.clear()
    for n in range(c_bus.SLOTS):
        c_bus.tap(n, 0)         # C may still hold the last session's
    _bus_warned[0] = False
    _MASTER[0] = 1.0
    common._anchor = None
    common.held = False
    common._bpm = c_amy.seq_tempo(0) or 108.0   # C kept it across a Ctrl-D
    for g in {spec[0]: 1 for spec in _cv_triggers.values()}:
        _wire.send(cv_trigger="%d" % g)     # amy still holds last session's
    _cv_triggers.clear()
    _wire.send(reset=amy.RESET_SEQUENCER)
    for n in range(FIRST_SYNTH, _LIMITS["synths"]):
        _wire.send(synth=n, num_voices=0)
    # ONLY BUS 0 is swept here, and the restraint is the point.
    # Addressing a bus in amy permanently raises highest_bus, and the
    # render path pays PER BLOCK for every bus 0..highest_bus — a bzero
    # of each bus's mix buffer on each core, the dual-core merge, a
    # chorus-mod hold_and_modify per bus, and the final mixdown's
    # per-sample walk across all of them (amy.c amy_render /
    # amy_fill_buffer). All of that is PSRAM traffic on the P4. This
    # sweep used to run 0..15, so EVERY boot pinned the session's
    # per-block render overhead at 16 buses before any app had run —
    # measured as the constant idle load behind the pattern-app crackle.
    # A dirty bus left over from a soft-reset session is instead cleaned
    # when it is ALLOCATED (_bus_for clears unconditionally), and a bus
    # nobody is handed costs nothing to leave dirty: nothing routes to
    # it.
    _send_batch([dict(bus=0, volume=1.0), dict(bus=0, reverb=[0]),
                 dict(bus=0, chorus=[0]), dict(bus=0, echo=[0]),
                 dict(bus=0, eq=[0, 0, 0])])
