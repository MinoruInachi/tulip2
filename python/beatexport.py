"""beatexport — the shared runtime of an EXPORTED beat.

gamma9001 and pattern both have an `export` button whose product is a
self-contained .py module a game imports: `import beats; beats.start()`
in build(), and the music plays from AMY's C sequencer with no
per-frame call. The two apps write different DATA (drum rows against
piano-roll notes) but the module they write has ONE API, and this file
is where that API lives — as template text the exporters splice, so an
exported file still imports nothing beyond synth and travels through
World whole. Keeping it here rather than in each app is what stops the
two (four, once tracker and tb303 grow the button) from drifting the
way the four file pickers did.

The exported module's surface — the contract to keep:

    start(n=None, tempo=True, fade_in=0)
    pattern(n)           switch patterns; the bar keeps its place
    transpose(steps)     every note up/down, live
    volume(v)            this beat's own level: its AMY bus
    fade_out(ms=200)     fade to silence in the C sequencer, then stop
    stop() / update() / release()

An exported file is assembled as: the app's own header docstring and
data constants, then PRELUDE (the shared globals), then the app's
_setup()/pattern() pair (DRUM_BODY or ROLL_BODY below), then TAIL (the
shared API). The seams are module globals: _setup() must build _snd
(a synth.Group under __name__), _chans (the Synth per channel/voice)
and _seq (muted); pattern(n) must honour _transpose and write events at
`_phase + step * TICK` with period=_loop.

Three design points the TAIL encodes, each earned elsewhere:

- start() anchors on `synth.downbeat()`, not on "now": started beside
  music that is already playing, the beat comes in wherever the shared
  bar currently is and its step 0 lands on everybody's bar line.
- volume and the fades ride the beat's own BUS (synth.Group's), so a
  game ducking its soundtrack touches nothing else on the machine —
  not its own sfx, not the drum machine next door.
- fade_out() schedules the ramp into the C sequencer (no per-frame
  call, keeps fading backgrounded) and parks the quieting on task.py's
  machine timer, guarded by _playing so a start() that beat the timer
  is left alone.
"""

PRELUDE = '''
TICK = 12                    # 48 PPQ: a 16th note is 12 ticks

_loop = 16 * TICK            # the CURRENT pattern's loop, in ticks
_phase = 0                   # absolute tick of step 0 -- set by start()
_snd = None
_seq = None
_chans = None
_playing = False
_transpose = 0               # semitones, applied by pattern()
_volume = 1.0                # this beat's own level: its AMY bus
'''

# ------------------------------------------------- gamma9001's data shape
# CHANNELS = [(name, preset, note, vol, pan, cutoff|None, resonance)],
# PATTERNS = {n: [row of 16 steps per channel; 0 off, 1 hit, 2 accent]},
# LENGTHS = {n: steps}, SHUFFLE, BPM.
DRUM_BODY = '''

def _setup():
    global _snd, _seq, _chans
    if _snd is not None:
        return
    _snd = synth.Group(__name__)
    _chans = [_snd.Synth(polyphony=1, patch_string="v0w7p%dZ" % c[1])
              for c in CHANNELS]
    _seq = _snd.Seq(16)
    _seq.mute()              # armed, silent until start()


def pattern(n):
    """Write pattern n (a PATTERNS key) into the sequencer. Live: the
    bar keeps its place, so switching mid-song lands on the beat."""
    global _current, _loop
    if n not in PATTERNS:
        print("%s: no pattern %s (have %s)"
              % (__name__, n, sorted(PATTERNS)))
        return
    _setup()
    _current = n
    length = LENGTHS.get(n, 16)
    _loop = length * TICK
    _seq.clear_all()
    for step in range(length):
        msgs = []
        for ci, row in enumerate(PATTERNS[n]):
            v = row[step]
            if not v:
                continue
            _nm, _preset, note, vol, pan, cut, res = CHANNELS[ci]
            kw = {"synth": _chans[ci].number, "note": note + _transpose,
                  "vel": vol * (1.5 if v == 2 else 1.0), "pan": pan}
            if cut is not None:
                kw["filter_type"] = synth.amy.FILTER_LPF
                kw["filter_freq"] = cut
                kw["resonance"] = res
            msgs.append(kw)
        if msgs:
            tick = _phase + step * TICK
            if step % 2:
                tick += int(TICK * 0.5 * SHUFFLE)
            _seq.set_many(step, msgs, tick=tick, period=_loop)
'''

# --------------------------------------------------- pattern's data shape
# VOICES = [patch, ...] (Juno 0..127, DX7 128..255), STEPS, VEL,
# PATTERNS = {n: [[voice, pitch, start_step, length_steps], ...]},
# LENGTHS = {n: steps} (STEPS where unlisted — a pattern loops at its
# OWN length, the app's non-destructive rule surviving the export),
# CONTROLS = {n: [[voice, param, step, value 0..127], ...]} — per-tick
# lanes (0 velocity, 1 cutoff, 2 resonance, 3 pan, 4 amp/synth_level)
# on amyboard's curve law; an unlisted tick sends nothing — and BPM.
ROLL_BODY = '''

# a lane's 0..127 to the AMY value it stands for — amyboard's curve():
# (log, lo, hi, offset) per param
_PARAM_MAP = ((False, 0.0, 1.0, 0.0), (True, 20.0, 8000.0, 0.0),
              (True, 0.5, 16.0, 0.0), (False, 0.0, 1.0, 0.0),
              (True, 0.0, 9.9, 0.1))


def _ctrl(prm, val):
    lg, lo, hi, off = _PARAM_MAP[prm]
    v = val / 127.0
    if not lg:
        return lo + (hi - lo) * v
    a = lo + off
    b = hi + off
    return a * ((b / a) ** v) - off


def _setup():
    global _snd, _seq, _chans
    if _snd is not None:
        return
    _snd = synth.Group(__name__)
    _chans = [_snd.Synth(polyphony=5, patch=p) for p in VOICES]
    _seq = _snd.Seq(STEPS)
    _seq.mute()              # armed, silent until start()


def pattern(n):
    """Write pattern n (a PATTERNS key) into the sequencer. Live: the
    bar keeps its place, so switching mid-song lands on the beat."""
    global _current, _loop
    if n not in PATTERNS:
        print("%s: no pattern %s (have %s)"
              % (__name__, n, sorted(PATTERNS)))
        return
    _setup()
    _current = n
    length = LENGTHS.get(n, STEPS)
    _loop = length * TICK
    _seq.clear_all()
    ons = {}
    offs = {}
    for v, p, s, ln in PATTERNS[n]:
        if s >= length:
            continue         # the app keeps notes past the length; only
        ons.setdefault(s, []).append((v, p))          # the loop plays
        offs.setdefault((s + ln) % length, []).append((v, p))
    vel_at = {}
    ctl = {}
    for v, prm, st, val in CONTROLS.get(n, ()):
        if st >= length:
            continue
        if prm == 0:
            vel_at[(v, st)] = round(_ctrl(0, val), 3)
            continue
        kw = ctl.setdefault((st, v), {"synth": _chans[v].number})
        if prm == 1:
            kw["filter_type"] = synth.amy.FILTER_LPF
            kw["filter_freq"] = int(_ctrl(1, val))
        elif prm == 2:
            kw["resonance"] = round(_ctrl(2, val), 3)
        elif prm == 3:
            kw["pan"] = round(_ctrl(3, val), 3)
        else:
            kw["synth_level"] = round(_ctrl(4, val), 3)
    for st in range(length):
        msgs = [dict(synth=_chans[v].number, note=p + _transpose, vel=0)
                for v, p in offs.get(st, ())]
        msgs += [ctl[(st, v)] for v in range(len(_chans))
                 if (st, v) in ctl]
        msgs += [dict(synth=_chans[v].number, note=p + _transpose,
                      vel=vel_at.get((v, st), VEL))
                 for v, p in ons.get(st, ())]
        if msgs:
            _seq.set_many(st, msgs, tick=_phase + st * TICK, period=_loop)
'''

TAIL = '''

def start(n=None, tempo=True, fade_in=0):
    """Allocate (first time), set the tempo and play — ON THE MACHINE'S
    DOWNBEAT: beside music already playing this comes in wherever the
    shared bar currently is, and alone it starts the bar now.
    `tempo=False` leaves the machine's tempo alone — there is only one,
    shared by every app on the clock. `fade_in=ms` rises from silence."""
    global _playing, _phase
    _setup()
    if tempo:
        synth.tempo(BPM)
    _phase = synth.downbeat()
    pattern(_current if n is None else n)
    if fade_in:
        _snd.volume(0.0)
        _snd.fade(fade_in, _volume)
    else:
        _snd.volume(_volume)
    _seq.unmute()
    synth.send(sequencer_run=1)
    _playing = True


def _quiet():
    if _seq is not None:
        _seq.mute()
    if _chans is not None:
        for c in _chans:
            c.all_off()


def stop():
    """Silence. The events are remembered; start() puts them back."""
    global _playing
    _playing = False
    _quiet()


def volume(v):
    """This beat's own level (0..1) — its bus in AMY's mix, so the
    game's sfx and everything else on the machine are untouched."""
    global _volume
    _volume = v
    if _snd is not None:
        _snd.volume(v)


def fade_out(ms=200):
    """Fade to silence over ms, scheduled into the C sequencer — no
    per-frame call, and it keeps fading while your app is backgrounded.
    start() brings the level back."""
    global _playing
    if _snd is None or not _playing:
        return
    _playing = False
    _snd.fade(ms, 0.0)
    # The events themselves stop a beat later, on the machine timer --
    # guarded on _playing, so a start() that got there first is left
    # alone. With no timer (standalone, no tulip) the pattern spins
    # silently until stop(); its bus is at zero either way.
    try:
        import task
        task.after(ms + 120, _fade_done)
    except ImportError:
        pass


def _fade_done():
    if not _playing:
        _quiet()


def transpose(steps=0):
    """Shift every note `steps` semitones, live: a playing pattern
    rewrites in place and the bar keeps its step. Notes already
    sounding are cut rather than left holding their old pitch — their
    note-offs moved with the transpose."""
    global _transpose
    _transpose = int(steps)
    if _snd is None:
        return                       # stored; start() applies it
    if _chans is not None:
        for c in _chans:
            c.all_off()
    pattern(_current)


def update():
    """OPTIONAL, for visuals: the current step (0 up to the pattern's
    length), or None while stopped. Sound needs no per-frame call — the
    pattern runs in AMY's C sequencer whatever your frame() is doing.
    (With no AMY there is no clock, and a playing beat reads as step 0.)"""
    if not _playing:
        return None
    t = synth.seq_tick() - _phase
    return 0 if t < 0 else (t % _loop) // TICK


def release():
    """Give the synths and sequencer slots back — your app's quit."""
    global _snd, _seq, _chans, _playing
    _playing = False
    if _snd is not None:
        _snd.release()
    _snd = _seq = _chans = None
'''


def read_song(path):
    """The DATA half of a song module, read back — import's other end.

    The exported .py IS the document format, both ways: this machine
    has an editor, so a song you can `edit()` beats a format needing a
    parser (prefs.py's bargain, at song size). Only the text UP TO THE
    FIRST def is executed — the constants, which is all import wants —
    so the runtime body never runs and a file that is not a song fails
    on its own missing PATTERNS rather than on a surprise.

    Returns (namespace, None) or (None, error_text); never raises."""
    try:
        f = open(path)
        text = f.read()
        f.close()
    except OSError as e:
        return None, "cannot read: %s" % e
    i = text.find("\ndef ")
    if i >= 0:
        text = text[:i]
    ns = {}
    try:
        exec(text, ns)
    except Exception as e:
        return None, "not a song module (%s)" % e
    if not isinstance(ns.get("PATTERNS"), dict):
        return None, "no PATTERNS in it"
    return ns, None


def autosave_path(app):
    """Where an app's quit-time song lives: beside its appdata, as
    data/<app>_song.py — a real song module, so `edit()` opens the
    actual document and copying it out of data/ is already an export."""
    import appdata
    return appdata.dir() + str(app) + "_song.py"


def autosave(app, text):
    """Write the quit-time song. Returns True if it landed; a failure
    is printed rather than raised — quit must finish either way."""
    import appdata
    import fs
    fs.mkdir(appdata.DIR)
    try:
        f = open(autosave_path(app), "w")
        f.write(text)
        f.close()
    except OSError as e:
        print("%s: autosave failed: %s" % (app, e))
        return False
    fs.sync()      # IndexedDB on web: durable before the tab closes
    return True


def name_ok(nm):
    """A name `import` will take: letters, digits, _, not digit-first.
    (MicroPython has no str.isidentifier, hence the walk.)"""
    if not nm or nm[0].isdigit():
        return False
    for c in nm:
        if not (c.isalpha() or c.isdigit() or c == "_"):
            return False
    return True


def api_lines(name, first):
    """The usage half of the exported module's docstring — shared, so
    the two exporters cannot describe the one API differently."""
    return [
        "    import %s" % name,
        "    %s.start()            # tempo, pattern %s, playing"
        % (name, first),
        "    %s.start(fade_in=300) # ...rising from silence over 300 ms"
        % name,
        "    %s.pattern(n)         # switch patterns; the bar keeps its place"
        % name,
        "    %s.transpose(-12)     # every note down an octave, live" % name,
        "    %s.volume(0.5)        # this beat's own level (its AMY bus)"
        % name,
        "    %s.fade_out(400)      # fade to silence, then stop" % name,
        "    %s.stop()             # silence -- start() resumes" % name,
        "    %s.release()          # hand the numbers back: your app's quit"
        % name,
        "",
        "It starts ON THE MACHINE'S DOWNBEAT: started beside music that",
        "is already playing, it comes in on the shared bar.",
        "",
        "update() is OPTIONAL: the pattern runs in AMY's C sequencer, so",
        "sound needs no per-frame call. Call it for visuals -- it returns",
        "the current step, or None while stopped.",
    ]
