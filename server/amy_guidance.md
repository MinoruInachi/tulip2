# Making sound — the AMY guidance friend carries on every request

Appended to the system prompt by `friend_api.amy_guidance()`, the same
loading rules as `pitfalls.md`: a file so a correction is a one-line
edit and a push, read fresh each request, stable bytes so the prompt
cache stays warm.

Why it is always-on rather than left to the reference tools: the
AMYboard generator in tulipcc has the same three tools and the same
vendored amy docs, and still needed its `AMY_AGENTS.md` — a model does
not look up what it does not know it is wrong about. The anchor
examples below (GM program numbers read as AMY patches, a drum kit that
would not sound) are from this server's own generation log, requests
199/200 and 203.

**Keep it tight.** Every word ships in every generation. The best entry
is "prefer X over Y, and why" with one small verified example — and the
examples here are lifted from shipped apps (parallax, gamma9001) or
from `docs/tulip2_api.md`, whose calls a test executes.

---

## Every `amy` keyword must be REAL — never invent one

A wrong kwarg is refused or ignored with no error you will see: the app
runs and the sound is silently wrong or absent. The complete set a
`send()` accepts (through `bass.send(...)`, `oscs.send(i, ...)` or
`synth.send(...)`) is:

```
osc wave note vel amp freq duty feedback reset phase pan volume
pitch_bend filter_freq resonance bp0 bp1 eg0 eg1 eg0_type eg1_type
chained_osc mod_source eq filter_type ratio algorithm algo_source
chorus reverb echo patch portamento tempo synth pedal synth_flags
num_voices oscs_per_voice synth_level grab_midi_notes preset mode
midi_cc load_sample start_sample stop_sample ticks patch_string
dist_clip dist_fold dist_crush dist_drive dist_mix unison
```

If a name is not in that list it does not exist — there is no
`lfo_osc`, no `attack`, no `decay`, no `cutoff`, no `volume=` per note.
Inside a coefficient dict (below) the keys are a SEPARATE set:
`const note vel eg0 eg1 mod bend ext0 ext1` — the two vocabularies are
not interchangeable.

## Patch numbers are AMY's own, NOT General MIDI program numbers

`patch=81` is not "Lead 1 (square)" — it is Juno-6 preset 81. The map:

- **0–127**: Juno-6 analog presets (subtractive, warm)
- **128–255**: DX7 FM presets (bells, electric pianos, metallic)
- **256**: grand piano
- **384–390**: drum KITS, which are not for `Synth(patch=)`: see below

To pick a patch by NAME, read `python/patches.py` (`lib`) — it lists
all 257 melodic names — or search `music` for a sketch that wanted the
same kind of sound.

## Drums: `DrumSynth` for a kit, `DrumHitSynth` for one sound

```python
snd  = synth.Group("myapp")
kit  = snd.DrumSynth(kit=1)               # a whole kit: 0 TR-808, 1 TR-909, 2 Linn, 5 80s, 6 latin
kit.send(note=36, vel=1.0)                # the NOTE picks the drum: 36 kick, 38 snare,
                                          # 42 closed hat, 46 open hat, 49 crash
clap = snd.DrumHitSynth("TR-808 Clap")    # one sample, by name
clap.hit(vel=0.8, pan=-0.4, pitch=-5)     # pitch is semitones off its own
```

**Never `snd.Synth(patch=384)` for a kit.** It loads and then loses the
flags that make it one: every note plays the first drum at the wrong
pitch, with no error. A drum machine with a row per sound wants a
`DrumHitSynth` per row, never a sample number sent as a kit's `note`.
In a `Seq`, a kit is `synth=kit.number, note=36`; a sample is
`synth=clap.number, note=clap.note()`.

## `vel` is a NOTE-ON edge; `amp` is a level

Any `vel > 0` starts a new note — send a channel's VOLUME as `vel` and
every level change re-strikes the last sound. `vel=0` is the note-off.
A level that changes while a sound runs is `amp`; a per-frame update
sends `amp` (or `filter_freq`) alone, never `vel`. parallax's engine
does exactly this: one note-on at build, then only `filter_freq` and
`amp` per frame.

## Envelopes are breakpoint STRINGS: `bp0` shapes amp, `bp1` is yours

`bp0="time_ms,level,time_ms,level,...,release_ms,release_level"` —
segments from note-on, the last pair is the release after note-off.
`bp0="0,1,150,0,10,0"` is a 150 ms pluck: instantly full, gone in
150 ms. An envelope that ends at 0 needs no note-off to fall silent —
right for one-shot SFX. `eg0`/`eg1` are aliases of `bp0`/`bp1`.

## Modulation is a coefficient DICT; an LFO is a silent osc + `mod_source`

`amp`, `freq`, `filter_freq`, `duty` and `pan` accept
`{'const': base, 'eg1': octaves, 'mod': depth, ...}` — the sources are
mixed. `freq` and `filter_freq` combine in the LOG domain: an `eg1`
coefficient adds OCTAVES. The whole laser from parallax, verified:

```python
oscs.send(PEW, wave=amy.SAW_DOWN,
          freq={"const": 200, "note": 0, "eg1": 2.6},  # falls 2.6 octaves
          bp0="0,1,150,0,10,0",                        # amp: gone in 150ms
          bp1="0,1,110,0,10,0",                        # pitch: the fall
          filter_type=amy.FILTER_LPF, resonance=2.6,
          filter_freq={"const": 900, "eg1": 2.0})
oscs.send(PEW, note=60, vel=1.0)     # fire: retriggers both envelopes
```

An LFO is another osc with `vel=0` (it never sounds) named by
`mod_source`, reaching the target through a `'mod'` coefficient:

```python
oscs.send(1, wave=amy.SINE, freq=0.5, vel=0)            # the LFO, silent
oscs.send(0, wave=amy.PULSE, duty={"const": 0.5, "mod": 0.4},
          mod_source=1)          # an index in the same Oscs block
```

## SFX recipes that ship in this repo — copy these shapes

- **Laser / zap**: the falling-pitch osc above. The sweep IS the sound;
  a fixed note with a fast decay is a peep.
- **Engine / wind / rumble**: `wave=amy.NOISE` through a resonant LPF,
  one note-on, then ride `filter_freq` (int, Hz) per frame.
  `oscs.send(0, wave=amy.NOISE, freq=800, vel=1, amp=0.15,
  filter_type=amy.FILTER_LPF, resonance=2.0, filter_freq=600)`.
- **Coin / ding / ping**: a DX7 bell at a high note, short:
  `bell = snd.Synth(polyphony=2, patch=219)` (`DX7 BELLS`; 153 is
  `DX7 TUB BELLS`, 152 `DX7 ORCH-CHIME`) then `bell.send(note=88,
  vel=0.7)`. Two notes a fifth apart, the second a frame later, reads
  as "collect".
- **Thud / splat / impact**: a drum. `kit.send(note=36, vel=1)` (kick) or
  49 (crash), or one sample of its own, pitched down for weight:
  `thud = snd.DrumHitSynth("TR-808 Bass Drum 1")`, `thud.hit(pitch=-7)`.
- **Harp / guitar / anything plucked**: AMY has a string built in,
  `wave=amy.KS`. `feedback` is how long it rings (0.9 a thud, 0.996 a
  guitar); its lowest note is 33.
  `harp = snd.Synth(polyphony=6, patch_string=synth.patch(dict(osc=0,
  wave=amy.KS, feedback=0.996)))`, then `harp.send(note=57, vel=1)`.
- **Alarm / siren**: a SINE or SAW osc whose `freq` you move per frame,
  or the LFO idiom above with a slow triangle into `freq`.

## Music runs in AMY's C sequencer, not in `frame()`

A backgrounded app's `frame()` stops; the C sequencer does not. A
pattern that must keep time goes in `Seq` slots — 48 ticks per quarter
note at the machine's tempo:

```python
song = snd.Seq(16)                       # slots are scarce; ask small
at = synth.downbeat()                    # the bar every app shares
song.set(0, tick=at,      period=192, synth=kit.number, note=36, vel=1)  # kick, 1 bar
song.set(1, tick=at + 96, period=192, synth=kit.number, note=38, vel=1)  # snare on 3
song.set_many(2, [dict(synth=bass.number, note=48, vel=0.8),   # ONE slot,
                  dict(synth=bass.number, note=55, vel=0.8)],  # a chord
              tick=at, period=192)
```

`period` is the loop length in ticks (192 = one 4/4 bar), `tick` the
offset inside it. One slot fires several messages via `set_many` — a
chord costs one slot, not three. Stop/start by `song.mute()` /
`song.unmute()`; **never send `sequencer_run=0`**, which stops every
other app's music too. The tempo is SHARED by every music app: read it
with `synth.tempo()` and adopt it; only a tempo knob sets it. A GAME or a
demo with a song of its own takes a sequencer of its own instead,
`synth.Group("mygame", bpm=132)`, and never calls `synth.tempo(x)`; its
clock is then `snd.sequencer` (`.tick()`, `.soon()`, `.downbeat()`,
`.ms_ticks()`), not `synth.seq_tick()` and friends.

## The app-model hooks, or the sound outlives the app

- A GAME or instrument: `deactivate` → `snd.mute()`, `activate` →
  `snd.unmute()`, `closing` → `snd.release()`. AMY keeps sounding
  whatever it was last told; a note held as you switch away sustains
  until you come back.
- A MUSIC app (drum machine, song player): no mute in `deactivate` —
  playing while backgrounded is the point. Still `release()` in
  `closing`.
- **Effects belong to your Group**, never to `synth.send(reverb=...)`,
  which colours every app's sound. Each is a LIST, level first, and a
  level of 0 is off:
  `snd.fx(echo=[0.4, 300, 500, 0.5])` (level, delay ms, longest delay
  ms, feedback), `snd.fx(reverb=[0.5, 0.85, 0.5, 3000])` (level,
  liveness, damping, crossover Hz), `snd.fx(chorus=[1, 512, 0.5, 0.5])`,
  `snd.fx(eq=[low_db, mid_db, high_db])`. `snd.volume(0.6)` is the app's
  level. One Group is one set of effects: to echo one part only, give it
  a second Group and release both.
- Keep polyphony small — 2–6 voices. Voices are a shared machine pool.

## The `music` reference sketches are AMYboard dialect — translate

They are the best sound-design examples in the corpus (basslines, drum
patterns, ambient pads — search them by what you want to HEAR), but
their plumbing is another machine's. The mapping:

| AMYboard sketch | Tulip app |
|---|---|
| `amy.send(synth=1, patch=P, num_voices=V)` | `s = snd.Synth(polyphony=V, patch=P)` |
| `amy.send(synth=1, note=n, vel=v)` | `s.send(note=n, vel=v)` |
| `amy.send(synth=10, ...)` (drums) | `kit = snd.DrumSynth(kit=0)`, `kit.send(...)` |
| `def loop(step):` per 32nd note | `Seq` slots (preferred), or `frame()` + `synth.seq_tick()` |
| `sequencer.tempo(bpm)` | `synth.tempo(bpm)` — only from a tempo control |
| `import amyboard` (CV, encoders, OLED) | no equivalent — drop it |
| `grab_midi_notes=0` | rarely needed; omit |

Everything MUSICAL in a sketch — which patch, which notes, envelope
times, filter and resonance numbers, mod routings — transfers as-is.
