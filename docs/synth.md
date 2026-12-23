# synth.py — what it does and why

`python/synth.py` is tulip2's **audio resource allocator**. It answers one
question: *who owns which AMY number?*

AMY's numbers are global — `amy.send(synth=5, ...)` reconfigures synth 5
for the whole machine — and tulip2 runs several apps at once. Before this
module existed, apps picked their own numbers and collided: gamma9001
wrote sequencer tags 0..127, parallax's song wrote 100+, and running both
wiped out half a drum pattern. synth.py hands the numbers out instead, and
nothing in tulip2 should ever write an AMY number down by hand.

It manages **four kinds of resource** plus a **bus** per app:

| resource | class | what it is |
|---|---|---|
| synths | `Synth` (+ `DrumSynth`, `DrumHitSynth`, `Adopted`) | AMY instruments — notes, patches, polyphony |
| oscillators | `Oscs` | n oscs inside one private AMY synth — noise beds, per-frame-nudged voices |
| sequencer slots | `Seq` | repeating events in AMY's C sequencer ("tags") |
| tick callbacks | `Ticks` | a Python handler on the musical clock, for generative music |
| buses | held by `Group` | one of AMY's 16 FX buses — per-app volume + reverb/chorus/echo/EQ |

And it owns the **timing vocabulary**: `soon()`, `downbeat()`,
`ms_ticks()`, `seq_tick()`, `tempo()`.

## The intended shape of an app

```python
import synth

snd  = synth.Group("myapp")          # one name, one bus, three constructors
bass = snd.Synth(polyphony=2, patch=1)
oscs = snd.Oscs(7)
song = snd.Seq(114)

class Myapp(ui.App):
    def activate(self):    snd.unmute()
    def deactivate(self):  snd.mute()
    def closing(self):     snd.release()
```

Those three hooks are the whole point of the design. An app's audio lives
in C and keeps sounding after its Python goes off screen, and the
teardown/rebuild pair is the bug this repo wrote by hand twice before
(parallax's deactivate deleted its song's tags and activate never rebuilt
them — second visit was sfx over a silent loop). So every allocation class
implements a **symmetric mute/unmute** by *remembering state*:

- `Seq` remembers every event it wrote; `mute()` deletes the block from
  the C sequencer, `unmute()` writes it all back.
- `Oscs` accumulates everything each osc was ever told (a merge of all
  `send()` kwargs), so `unmute()` re-drives the merged state.
- `Synth` mutes with all-notes-off + `synth_level=0` and unmutes by
  restoring the level.

**Exception:** a music app (gamma9001, tb303) has *no* deactivate at
all — two of them loaded together are meant to keep playing in sync while
you're elsewhere. A music app stops by muting its own `Seq`, never by
`sequencer_run=0` (which stops the whole machine's clock — see `send()`).

## Boot / import behavior

The module top does three unusual things at import:

1. **Claims the name `tulip` around `import amy`.** amy's C-API resolver
   does `import tulip` at import time (it means tulipcc's C module);
   what's on our sys.path is `python/tulip.py`, which *boots the whole
   machine* when imported. A `_NotTulipcc` stand-in is placed in
   `sys.modules` for the duration and removed after, so `import amy` from
   a headless test doesn't build a second Tulip.
2. **Requires AMY.** Every target ships `c_amy` and the `amy` package;
   a build where they are missing raises ImportError at import instead
   of silently allocating on a machine that makes no sound. (The old
   no-AMY degradation path is removed; `live()` survives as an
   always-True shim because shipped apps and World downloads gate on
   it.)
3. **Installs a C fast path over `amy.message`.** `c_amy.message()` is
   amy's Python `amy.message()` rewritten in C (~90 µs vs ~590 µs on the
   P4X, same bytes). It's installed over `amy.message` machine-wide, with
   the captured Python original as the fallback for kwargs C doesn't
   reproduce (an unknown keyword falls through and raises in Python as it
   would have).

Pool ceilings come from `c_amy.limits()` once at import; the hardcoded
`_LIMITS` fallback (1024 oscs, 192 voices, 64 synths, 1024 slots, 16
buses, pcm 24, a 64-sample block) matches what the drivers ask for, and the drivers
deliberately size device and desktop identically so an app behaves the
same in both places.

## The four bookkeeping columns

Every allocation carries these, and they answer different questions:

- **tag** — the app's *own label* (usually its name). Chosen by the app,
  printed by `report()`, freed by `Group.release()` / `release_tag()`.
  An untagged allocation lands under `"untagged"`.
- **owner** — the *machine's* column. The host (ui.py/tulip.py) stamps
  every allocation with whichever app's code was running when it was
  made — build, frame, timer, touch handler, Ticks callback — via
  `synth.owner()`. `UIScreen.quit` sweeps by owner (`release_app()`)
  after the closing hook, so **an app that forgot to release still gets
  cleaned up**. The owner key is the task-bar name (`"face_ball 2"`),
  never the shared app name, so quitting one copy of a multi app can't
  silence the other. Allocations made at the REPL prompt have no owner
  and are never swept.
- **muted** — the suspend flag (see the lifecycle above).
- **live** — set False by `release()`; any further use raises
  `ValueError("<kind> was released")`. `release()` is idempotent because
  quit paths run twice.

**Group names are identities.** A second live `Group("friend")` becomes
`"friend 2"` (a live-name check, not a counter — a restarted app finds
its name free and takes its old bus back). This exists because two
friends once shared the tag "friend" and closing either released the
*other's* synths.

## Buses — per-app mixing

AMY renders 16 FX buses here (drivers raise amy's default of 4). Bus 0
is the machine's shared default (REPL, default synths, plugged-in MIDI
keyboard, adopted synths); buses 1..15 are handed out **one per tag** on
first ask (`_bus_for`), lowest free number first (amy's per-block sweep
runs 0 up to the highest bus ever touched, so low numbers keep it short).

- Every `Synth` and `Oscs` is routed onto its tag's bus at allocation.
- `Group.volume(v)` sets that bus's mixdown level = `master × v`.
- `Group.fx(reverb=[...], chorus=[...], echo=[...], eq=[...])` is that
  app's private rack. Idle buses cost only mix buffers — amy allocates an
  effect's delay lines only when its level goes above 0.
- A bare `synth.send(volume=x)` is the **master**: remembered and applied
  as `master × each group's own volume` to every bus, so settings' knob
  turns the whole machine down without flattening per-app levels.
- Pool dry (15 apps holding one): one printed complaint, the caller plays
  through shared bus 0 — un-knobbed but audible.
- A bus is **cleaned when allocated**, unconditionally (`reverb=[0]`,
  `chorus=[0]`, `echo=[0]`, `eq=[0,0,0]`): a reused number may carry the
  last holder's rack, and after a soft reset amy (in C) still holds the
  dead session's. `reset()` deliberately sweeps *only bus 0* — touching a
  bus permanently raises amy's `highest_bus` and the render path pays per
  block for every bus below it (this was measured as the constant idle
  load behind pattern-app crackle).
- **Adopted synths never go on a private bus** — they're shared, and
  routing one would drag every other adopter's sound with it.
- A patch load carrying its own FX (Juno chorus) lands on the group's
  bus — which is why an app wanting some sounds dry uses **two Groups**
  (two buses), not an ordering trick.

## Timing

All times are AMY sequencer ticks, **48 PPQ** at the machine tempo
(default 108 BPM).

- **`seq_tick()`** — the C sequencer's current tick; where a playhead
  goes. Advances only while the transport runs.
- **`ticks_ms()`** — AMY's millisecond clock (advances as audio renders,
  not as frames go by). *Not* a scheduling primitive — amy dropped
  `time=` in 1.2.111; `ticks=` is all there is.
- **`soon(offset=0)`** = `seq_tick() + 2 + offset` — the earliest tick a
  write can safely land on. Since amy #1036 a due-or-overdue one-off
  **plays immediately** instead of being dropped, so the margin now buys
  "fires at the tick you meant" rather than "fires at all". Read the
  clock once and add to it — two `soon()` calls can land either side of
  a tick and reorder events.
- **`downbeat()`** — the machine's shared bar anchor. Write pattern
  events at `downbeat() + step * TICK` with `period=loop` and a pattern
  started over one already playing comes in *on the shared bar* instead
  of asserting its own. If nothing is playing (`_seq_playing()` — an
  unmuted `Seq` with events, **or any live unmuted `Ticks`**, because a
  generative app holds the bar without holding events), the anchor
  restarts at `soon()`. Nothing may send `reset=RESET_TIMEBASE` — phase
  arithmetic replaced it (the old thread race is fixed upstream, but the
  bar is *shared* and rewinding it is wrong for everyone else).
- **`ms_ticks(ms)`** — milliseconds → ticks *at the current tempo*.
  Musical time on purpose: right for a fade (stays glued to the pattern),
  a trap for a stored constant (4 ticks is 46 ms at 108 BPM and 25 ms at
  200 — an effect asks in ms at the moment it plays).
- **`tempo(new=None)`** — read or set the one machine tempo. Apps
  **adopt** it on activate rather than re-asserting their own, or
  switching windows drags the tempo around. (There's no C-side getter;
  `_TEMPO` remembers what the machine was last told.)

## The wire layer (what actually goes to AMY)

Everything funnels through `_send` (kwargs) / `_send_raw_batch` (built
strings). Two rules worth knowing before
touching this code:

1. **Batching.** Wire messages are self-terminating (`...Z`), so N of
   them concatenate into one `send_raw` call, chunked at
   `_BATCH_CHARS = 2048`. Measured worth: **2.0x at best** (short
   messages; 1.0x with real note events) — kept because it can't hurt,
   not load-bearing. The old "18x" claim in history was a measurement
   error (it was timing Python message-building).
2. **A scheduling message owns the rest of its string.** Since amy
   1.2.111 the wire is `H<tick,period,tag><payload>` where the payload
   may be *several* Z-terminated messages (that's what `set_many` rides
   on). The consequence: a second `H` in the same string is payload text,
   not a command — so `_schedules()` forces every scheduling message onto
   its **own** `send_raw` call. Get this wrong and a batched wipe clears
   its first tag and *leaves the rest playing*, silently.

`Seq` caches its built wire strings (`_build`, ~550 µs to build vs 3 µs
to reuse on the P4X) and pre-builds its whole-block clear strings at
construction, so mute/unmute/wipe build nothing inside the frame an app
dies in.

---

# Complete API

## Module functions

### Status & introspection

| call | returns | notes |
|---|---|---|
| `live()` | bool | always True now — kept as a compat shim for apps that gate on it |
| `limits()` | dict | running AMY's pools: `oscs, voices, synths, slots, buses, pcm, block, audio_in` (`block` is the real block size in samples, 64 on every build) |
| `mixer()` | list | one row per bus the registry holds: what settings' Synth tab draws |
| `bus_volume(name, v=None)` | float | read or set one tag's bus level, under master |
| `listens(alloc)` | bool | does this allocation read the audio input (an `AUDIO_IN0/1` osc)? |
| `cv_triggers()` | dict | `{synth number: (gate_cv, pitch_cv, scale, offset, high, low, vel, note)}`: who is playing from the jacks |
| `cv_trigger_wires(number)` | tuple/None | the `(on, off)` `cv_trigger=` strings one synth's `cv_gate()` sent |
| `in_use()` | dict | `(used, total)` per kind — synths, adopted, voices, oscs, slots, buses |
| `report()` | prints | who holds what; the REPL's debugging entry point |
| `owned(tag=None)` | list | every live allocation, or one tag's |
| `tags()` | list | every tag holding something, first-allocation order |
| `master()` | float | the machine master volume |
| `bus_of(name)` | int/None | the bus a tag holds, or None if never asked |
| `amy_state(number)` | list of str | every command AMY holds for a synth — AMY's *own* answer, not our record. Empty where unreadable (web) |
| `bus_line(number)` | str | just the `y<bus>...` line from `amy_state()`, or `""` |
| `fx_level(number, code="k")` | float/None | the level AMY has for one effect on a synth's bus: `k` chorus, `h` reverb, `M` echo |

### Long samples

`amy.load_sample()` sends a file through AMY's wire, which suits a short
sound. For a recording, fill AMY's memory straight from the file:

| call | notes |
|---|---|
| `c_amy.pcm_alloc(preset, frames, rate=44100, note=60)` | a silent mono sample; `MemoryError` if it does not fit |
| `c_amy.pcm_write(preset, at, buf, channels=1)` | 16-bit frames from any buffer, left channel kept; returns the frames written |
| `c_amy.pcm_slice(preset, src, at, frames)` | a new preset cut from `src` |
| `c_amy.pcm_peaks(preset, at, span, out)` | fills an `array("h")` with (low, high) pairs, for drawing |

Play one with `wave=amy.PCM, preset=n, note=60`, and free it with
`amy.unload_sample(n)`. Pick preset numbers from 1024 up. AMY plays a
sample at a tenth of its own level, so a lone recording wants `amp=10`.

### Sending

| call | notes |
|---|---|
| `send(**kw)` | an AMY message that belongs to nobody: `tempo`, machine `volume` (= master, applied across buses), `sequencer_run`, `reset`. **Nothing should send `sequencer_run=0`** (stops every app's clock) or `reset=RESET_TIMEBASE` (rewinds everyone's bar — use `downbeat()` phase instead). An app that sets one of these owns putting it back |
| `wire(*msgs)` | send already-written AMY text protocol strings, batched. For apps whose parameters *are* wire strings (amyboard's knob table) |
| `patch(*msgs)` | build a patch string from keyword dicts: `patch(dict(osc=0, wave=amy.PULSE), dict(osc=0, bp0="0,1,60,0"))` → `"v0w1..."`. The reason no app should ever contain `"v0w7p3Z"`. Build once at construction — `amy.message()` is ~550 µs/message on the P4X |

### Timing

| call | notes |
|---|---|
| `seq_tick()` | current sequencer tick (48 PPQ) |
| `ticks_ms()` | AMY's ms clock (advances with rendered audio) |
| `soon(offset=0)` | `seq_tick() + _LEAD(2) + offset` — earliest safe tick for a `ticks=` write |
| `downbeat()` | the shared bar anchor (adopts the standing one if music is playing) |
| `ms_ticks(ms)` | ms → ticks at the *current* tempo; min 1 |
| `tempo(new=None)` | read/set the one machine tempo (BPM) |

### Tags (app label)

| call | notes |
|---|---|
| `tag(name)` | default tag for allocations that don't name one |
| `mute_tag(name)` / `unmute_tag(name)` | silence / restore everything under one tag — the deactivate/activate pair |
| `release_tag(name)` | hand back every number under one tag, plus its bus. The by-hand broom for an app that died dirty |

### Host only (ui.py / tulip.py call these; apps never do)

| call | notes |
|---|---|
| `owner(name, retag=None)` | name the app whose code is about to run; returns previous owner for scope-and-restore. `retag=` re-stamps allocations made under a placeholder (module-level `Group` made at import, before the screen existed) |
| `release_app(name)` | sweep everything one app allocated *by owner*, however it tagged it. Called by `UIScreen.quit` after the closing hook. Returns count found still live. Groups first (frees their buses); a stray's bus goes back only when nothing else lives under its tag ("untagged" is shared with the prompt) |
| `tick_poll()` | drive every `Ticks` handler; called once per frame from tulip's host tick (never from an app's frame — that's the whole point). Each handler runs under its own owner; an exception drops that handler with one traceback |
| `reset()` | forget everything, put AMY back to boot state. Called at startup — matters after Ctrl-D (soft reset drops all Python while AMY, in C, keeps the dead session's setup). Sweeps synths 17.. and bus 0, sends `RESET_SEQUENCER`, and clears every CV trigger |
| `overload_poll()` / `resync()` | after AMY's overload failsafe resets the synth, put every instrument, osc block, `Seq` and bus volume back. Polled from the host tick |

### Constants / attributes

| name | value | notes |
|---|---|---|
| `synth.amy` | the amy module | how apps name constants (`synth.amy.PCM`) without importing amy themselves |
| `FIRST_SYNTH` | 17 | 0/1/2/10 are AMY's defaults; 1..16 are MIDI channels — allocating from 17 keeps a plugged-in keyboard working |
| `FIRST_KIT` | 384 | where amy's baked drum-kit bank starts |

## `Group(name)` — one app's holdings under one name

```python
snd = synth.Group("parallax")
```

Holds one bus, one (de-duplicated) name, and constructors that supply the
tag so the app never threads `tag=` through anything.

| method | notes |
|---|---|
| `.Synth(polyphony=1, patch=None, **kw)` | → `Synth` tagged with the group's name |
| `.DrumSynth(kit=0, **kw)` | → `DrumSynth` |
| `.DrumHitSynth(which, **kw)` | → `DrumHitSynth` |
| `.Oscs(count, oneshot=False)` | → `Oscs` |
| `.Seq(count)` | → `Seq` |
| `.Ticks(fn, ahead=48)` | → `Ticks` |
| `.adopt(number)` | → `Adopted` |
| `.bus()` | this group's bus number (allocated on first ask; None if pool dry) |
| `.volume(v)` | this app's level in the final mix (its bus volume, under master) |
| `.fx(reverb=[...], chorus=[...], echo=[...], eq=[...])` | this app's private effects rack. `echo`: level, delay ms, max delay ms, feedback, filter. `reverb`: level, liveness, damping, crossover Hz. `chorus`: level, max delay in samples, LFO Hz, depth. `eq`: low, mid, high dB |
| `.fade(ms, to=0.0)` | ramp the bus volume over ms, **scheduled into the C sequencer** (8 steps) — keeps fading backgrounded, no per-frame Python. Group's volume is `to` afterward |
| `.owned()` | its allocations |
| `.mute()` / `.unmute()` | = `mute_tag`/`unmute_tag` on its name |
| `.release()` | = `release_tag` + drop the group and free its name |
| `.name`, `.owner` | the (possibly numbered) name; the stamping app |

## `Synth(polyphony=1, patch=None, tag=None, number=None, level=1.0, **kw)`

One AMY instrument: `polyphony` voices playing `patch`. Extra kwargs
(`patch_string`, `oscs_per_voice`, `synth_flags`, ...) pass to the setup
send untouched. Allocates the lowest free number from 17; raises
`MemoryError` when the pool is dry, `ValueError` for polyphony outside
1..32 or an explicitly-requested number already held.

With **no patch**, the constructor only *reserves* the number — nothing
is sent until the first `send()`, which carries `num_voices` and the bus.
`.configured` says whether AMY has ever heard of it (check before
silencing a synth that may never have played, or AMY prints "synth N not
defined").

| method | notes |
|---|---|
| `.send(**kw)` | `amy.send()` aimed at this synth. First send carries `num_voices` + `bus`. Every *reconfigure* (patch / patch_string / num_voices) ORs `SYNTH_FLAGS_NO_NOTE_WARNINGS` into `synth_flags` — a patch load resets flags to 0, and on device those warnings are ~4 ms of UART against a 1.45 ms audio block (an audible dropout each) |
| `.all_off()` | note 0 vel 0 — AMY's all-notes-off for an instrument |
| `.set_level(level)` | ride the level on a synth still on screen (mute/unmute is for going *off* screen) |
| `.mute()` | all notes off + `synth_level=0` |
| `.unmute()` | restore `.level` |
| `.release()` | all notes off + `num_voices=0` (gives the voices back — falling silent alone would leak the voice pool across app restarts). No-op if never configured |
| `.cv_gate(gate_cv=2, pitch_cv=0, scale=12.0, offset=24.0, high=2.5, low=1.0, vel=1.0, note=60)` | hardware: play this synth from a gate and a 1V/oct CV, inside amy (`cv_trigger`). Input 2 is the gate jack, and using it configures the pin. `pitch_cv=None` plays `note` on every trigger |
| `.cv_gate_off()` | stop; other synths on the same input keep theirs |
| `.number`, `.polyphony`, `.patch`, `.level`, `.bus`, `.configured`, `.tag`, `.owner`, `.muted`, `.live` | state |

**Do not** make a drum kit with `Synth(patch=384)` — see `DrumSynth`.

## `DrumSynth(kit=0, tag=None, **kw)` — a KIT: the *note* picks the drum

```python
drums = snd.DrumSynth(kit=0)     # TR-808
drums.send(note=36, vel=1)       # the kick
drums.set_kit(1)                 # TR-909, live
```

`kit` is an index into amy's baked bank (0, 1, 2…); a raw patch number
means the same thing (`384 + kit % 384`; 258, the one kit-shaped patch
outside the bank, passes through). No polyphony parameter — a kit brings
its own voices.

**Why it's a class:** a kit's identity lives in synth_flags inside its
patch string (`if3` — NOTES_VIA_MIDI + IGNORE_NOTE_OFFS), and amy applies
an event's flags *after* the patch load. Plain `Synth` states flags on
every reconfigure (the no-warn bit), which would strip the kit's —
`note=50` then plays as the first drum pitched down instead of the drum
at note 50, which sounds like a broken patch, not a bug. `DrumSynth`
re-states the kit bits on every reconfigure.

| method | notes |
|---|---|
| `.set_kit(kit)` | change kits live (same index/raw-patch fold as the constructor) |
| everything else | inherited from `Synth` |

## `DrumHitSynth(which, tag=None, polyphony=1, **kw)` — ONE sample: the *channel* picks the sound

```python
clap = snd.DrumHitSynth("TR-808 Clap")   # by name, or preset number
clap.hit()                               # at the sample's own pitch
clap.hit(vel=0.8, pan=-0.4, pitch=-5)    # semitones off the root
clap.set_sample("909CLAP")               # swap the sound, live
```

The other half of `DrumSynth`, and the split is one question: **does the
note pick the sound (kit) or the channel (this)?** A drum machine, a pad
grid, a track-per-sound app wants this — a kit can't do it (its note is
spoken for, and the kits reach only 96 of the library's 155 sounds).
Sending a *sample index* as a kit's note is the classic silent mistake:
every sound is the same drum resampled into the basement, low and long.

`which`: a **string** matches case-insensitively (exact first, then
unique substring — `"hihat"` matches seven and raises listing them); an
**int is a preset number** (amy's own, the stable thing an app saves),
never a list index — a preset nothing has raises. Every sample has its
own **root note** (35..90 in this library, not 60); `hit()` uses it so
the default is the recording as made.

`polyphony=1` is right — a repeated hit reuses its voice (measured
identical at 1 and 4). Raise it only to play several *pitches* at once.

| method | notes |
|---|---|
| `.hit(pitch=0, vel=1, **kw)` | play it; `pitch` = semitones off the root |
| `.note(pitch=0)` | the note number `hit(pitch)` would send — for writing your own `Seq` events. **Moves when the sample changes** (new root), so a sequencing app rewrites its events on `set_sample` |
| `.set_sample(which)` | swap the sound, keeping the synth/bus/level. Scheduled events survive (they name the synth), but note-carrying ones now aim at the old root |
| `.name`, `.preset`, `.root`, `.bank` | the resolved catalogue row |

### The sample catalogue (module functions)

Read, never copied — 155 rows pasted into an app stop matching the build
the first time amy's library changes. (Backed by the frozen
`gamma_sounds` module; the name is historical, the data is amy's.)

| call | returns |
|---|---|
| `drum_hits(bank=None)` | every sample name, or one bank's — what a chooser draws |
| `drum_hit_banks()` | the bank names (nine — the two TR-808 listings are merged) |
| `drum_hit_info(which)` | `(name, bank, preset, root)` for one sample |

## `Adopted` / `adopt(number, tag=None)` — share a standing synth

```python
juno = synth.adopt(1)      # the boot Juno
```

A synth this app did not create and must not free — one of AMY's defaults
(0/1/2/10) or a MIDI channel (1..16). Sends, mutes and reports like a
`Synth`, but:

- `release()` only lets go — **no** `num_voices=0` (it's the machine's).
- `mute()` is all-notes-off **without** `synth_level=0` (a level is a
  persistent property of something we're only borrowing).
- Never refuses — two apps adopting the same number is the point.
- `bus` is None by construction — routing a shared synth onto a private
  bus would drag every other adopter's sound with it.
- A `patch=` sent here re-patches every app on that number. Want your own
  sound? Allocate a `Synth`.

(No app adopts one today; which MIDI channel holds what is unsettled
until the voices app owns that wiring.)

## `Oscs(count, tag=None, oneshot=False)` — oscillators inside one private synth

```
o = snd.Oscs(8)
o.send(3, wave=synth.amy.NOISE, freq=200, vel=1)   # index, RELATIVE to the block
o.send(3, filter_freq=f)                           # nudged per frame
o.off(3)
```

`count` oscillators living inside ONE private AMY synth (`num_voices=1,
oscs_per_voice=count`, no patch — amy reserves the oscs without
configuring them). A send is `amy.send(synth=o.number, osc=i, ...)`:
amy resolves the voice's base osc itself, so its allocator and synth.py
can never disagree about who owns an oscillator. **No machine-wide osc
number ever reaches the app** — a sequencer event aimed at one of these
carries the same address (`seq.set(k, synth=o.number, osc=3, ...)`).
The old `.osc(i)`/`.base` (the raw top-down carve of the pool) are gone.

Default mode **accumulates**: each index's merged send history is
remembered so `mute()` can silence the run and `unmute()` rebuild it
(parallax's engine: wave/freq/filter at startup, filter_freq/vel per
frame). `oneshot=True` for a run that *retriggers* (PCM one-shots):
nothing is remembered, unmute stays quiet rather than replaying one
phantom hit. (amy can also answer the cumulated state via
`yield_synth_commands` now that the oscs live in a synth, but the
record stays in Python: web has no binding for that read, and `off()`'s
deliberate forgetting is intent a state dump can't carry.)

| method | notes |
|---|---|
| `.send(i, **kw)` | send to index i; recorded (unless oneshot); dropped while muted |
| `.off(i)` | vel 0 + `WAVE_OFF` (a resonant filter can hum after a bare note-off) and *forget* — a voice stopped for a reason stays stopped |
| `.all_off()` | all of them, forgetting everything |
| `.mute()` / `.unmute()` | silence the run / re-drive the merged state |
| `.release()` | silence, then `num_voices=0` — the voice and every osc in it go back in one message |
| `.number`, `.count`, `.oneshot`, `.bus` | state — `.number` is the synth number, what a Seq event addresses |

## `Seq(count, tag=None)` — sequencer slots

```python
s = snd.Seq(256)
s.set(17, tick=36, period=192, synth=drums.number, note=36, vel=1)
s.set_many(18, [dict(synth=1, note=60, vel=1),     # ONE slot,
                dict(synth=1, note=64, vel=1)],    # a whole chord
           tick=0, period=192)
s.oneshot(19, synth.soon() + 4, synth=n, note=40, vel=1)
s.clear(17)
```

A contiguous block of AMY sequencer tags, allocated bottom-up from 0.
`period=0` (default) is a one-shot at `tick`; otherwise the event repeats
every `period` ticks (tick is stored mod period). Every `set()` is
remembered **and its wire string cached** (built once — 550 µs to build
vs 3 µs to reuse on the P4X), so `mute()` deletes the whole block from
the C sequencer and `unmute()` writes it back exactly, cheaply. The
whole-block clear strings are pre-built at construction (they run inside
the frame a game dies in).

| method | notes |
|---|---|
| `.set(i, tick=0, period=0, **kw)` | write one slot; kw is a normal `amy.send()` (`synth=`/`osc=`, note, vel, ...) |
| `.set_many(i, msgs, tick=0, period=0)` | ONE slot firing SEVERAL messages (a chord; a note plus its filter move) — rides `H<sched><payload>`'s multi-message payload. Reach for it when *slots* are the constraint (a 4-channel tracker row: one tag instead of four) |
| `.oneshot(i, tick, **kw)` | fire once at absolute `tick` and *forget* — not remembered, so unmute won't replay it (a replayed past one-shot fires immediately). Overwrites whatever repeating event slot i held. `Group.fade()`'s and `Ticks`' scheduling primitive |
| `.clear(i)` / `.clear_all()` | delete from the sequencer and forget |
| `.slot(i)` | the AMY tag for index i |
| `.mute()` / `.unmute()` | wipe the block / write everything back |
| `.release()` | wipe and give the block back |
| `.base`, `.count` | state |

Internals worth knowing before editing: `_build` always writes **three**
values in the `ticks=[tick, period, tag]` command — a 1- or 2-value form
isn't shorthand, it stores the event in amy's *anonymous pool* past the
addressable range where nothing can cancel it. (Tuples are coerced to
lists in `_message()` now, so the old str()-a-tuple wire corruption is
closed at the funnel.)

## `Ticks(fn, ahead=48, tag=None)` — a callback on the musical clock

```python
def schedule(t0, t1):
    # every tick in [t0, t1) is in the FUTURE — write into it
    for t in range(t0, t1):
        if t % 12 == 0 and random.random() < 0.5:
            seq.oneshot(next(ring), t, synth=n, note=36, vel=1)

ticks = snd.Ticks(schedule, ahead=48)    # 48 ticks = a quarter note
```

For the app whose next note can't be written down in advance —
probability, generative rules, improvisation. `Seq` answers "play this
pattern"; this answers "ask me what to play, in time, for ever".

The contract, and the one discipline: **a handler SCHEDULES, it does not
sound.** It's called from the host's frame loop (`tick_poll()`, beside
midi/wifi/task — so it keeps running while the app is backgrounded, the
one property an app can't build for itself), and a `hit()` inside it
lands with frame jitter. It's handed a window `[t0, t1)` of ticks that
haven't happened yet and writes `Seq.oneshot` events into it, where being
early costs nothing.

- Windows are **contiguous and covered exactly once** — a slow frame
  hands over one wider window, not a burst of calls.
- A stall longer than `ahead` **loses** the ticks it slept through (the
  future-clamp is the entire catch-up policy — a sequencer that catches
  up stutters).
- `ahead` must exceed the write lead (`> 2`, or the constructor raises).
- Only fires while the transport runs (`seq_tick()` only advances then).
- `mute()` pauses; `unmute()` **re-anchors** rather than covering the
  gap — a paused app owes nothing.
- An exception drops the handler with one traceback (it runs in the host
  tick; throwing 60×/s would bury the console). The app keeps running;
  only its scheduler is gone.
- A live unmuted `Ticks` **counts as "music playing"** for `downbeat()`
  even though it holds no events — a generative app holds the shared bar.

## Where the numbers come from (summary)

| pool | range | why |
|---|---|---|
| synths | 17 up | 0/1/2/10 are AMY's defaults; MIDI channel *n* routes to synth *n*, so 1..16 belong to a plugged-in keyboard |
| oscs | amy's own | no raw numbers: an Oscs block is a synth underneath and amy places its voice's oscs, so the two allocators cannot collide |
| slots | 0 up, contiguous blocks | 1024 (drivers raise amy's 256 default; the per-tick scan is cheap since amy 1.2.115) |
| buses | 1..15, one per tag | 16 total (drivers raise amy's 4); bus 0 is shared; lowest-first keeps amy's per-block sweep short |

---

# Traps (things that fail silently)

Collected here because each one shipped once:

1. **Scheduling at or behind the current tick plays IMMEDIATELY** (it
   used to be silently dropped; amy #1036 fixed that). Still use
   `synth.soon()`, read once, add offsets — an event that lands behind
   the playhead fires early instead of on its tick.
2. **`release()` with a scheduled event still in flight** orphans the
   event — five "synth N not defined" prints per event, which on device
   is an audible UART dropout. A sound effect is an *app*-owned
   instrument, not a per-object resource; where it truly is per-object,
   delay the release past the tail (`self.ui.after(400, snd.release)`).
3. **A kit is not `Synth(patch=384)`** — the flags get clobbered and
   notes play as pitched-down drum 0. Use `DrumSynth`.
4. **A sample index is not a kit note** — use `DrumHitSynth` when the
   channel should pick the sound.
5. **`sequencer_run=0` stops every app on the machine.** A music app
   stops by muting its own `Seq`.
6. **`reset=RESET_TIMEBASE` rewinds everybody's bar.** Use
   `downbeat()` phase arithmetic instead.
7. **Two scheduling messages cannot share a `send_raw` call** — the
   second `H` is payload text. `_send_raw_batch` enforces it; don't
   bypass it.
8. **Group FX before a patch load get undone by the patch** (a Juno
   patch carries its own chorus onto the bus). Split dry and patched
   sounds into two Groups.
9. **`amy_state()` reads apply at render time** — configure, let a block
   render, *then* read, or you'll see the state before your change.
10. **`ms_ticks` is tempo-relative** — convert at play time for effects,
    never store the tick count.
11. **A tuple used to corrupt the wire** (amy's Python encoder str()s
    it whole); `_message()` now coerces tuples to lists machine-wide,
    but lists remain the documented form.
