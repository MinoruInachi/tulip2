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
from `docs/tulip5_api.md`, whose calls a test executes.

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
midi_cc load_sample start_sample stop_sample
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
- **384–390**: General MIDI drum KITS (384 TR-808, 385 TR-909, 386
  Linn, 389 gated-reverb 80s kit, 390 latin percussion)

To pick a patch by NAME, read `python/patches.py` (`lib`) — it lists
all 257 melodic names — or search `music` for a sketch that wanted the
same kind of sound.

## Drum kits: `Synth(patch=384+)` for your own, `adopt(10)` to share

A kit is not really an instrument — it is a table of MIDI note
commands, one per drum, which AMY plays by routing the note back
through the synth's own number. That used to cap kits at the 16 MIDI
channels, so an allocated synth (17+) played the wrong thing or nothing
at all, silently, and `adopt(10)` was the only way. **AMY fixed this**:
a kit now sounds on any synth number, and several kits play at once.
Older tulip5 docs and sketches still say otherwise — they are stale.

```python
snd  = synth.Group("myapp")
kit  = snd.Synth(polyphony=1, patch=385)   # a 909 of your own
perc = snd.Synth(polyphony=1, patch=390)   # ...latin percussion beside it
kit.send(note=36, vel=1.0)    # kick; 38 snare, 42 closed hat, 46 open, 49 crash
perc.send(note=63, vel=0.8)

drums = snd.adopt(10)              # ...or the MACHINE's kit, shared
drums.send(note=36, vel=1)
```

ALLOCATE when the kit is the app's own: `patch=` on it disturbs
nobody, and two kits at once is two synths. **`adopt(10)`** when you
want the kit the machine already has (no patch to send, it is set up at
boot) or several of your own parts deliberately on ONE kit — a `patch=`
there changes it for every app on channel 10.

`polyphony` is INERT on a kit: the patch carries its own voices, so
three drums at once sound with `polyphony=1` (measured). Pass 1.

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
          mod_source=oscs.osc(1))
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
- **Thud / splat / impact**: one PCM drum hit off a kit —
  `drums.send(note=36, vel=1)` (kick) or 49 (crash) — or ONE SAMPLE as
  its own instrument, which is what gamma9001 does per channel:
  `snd.Synth(polyphony=1, patch_string="v0w7p10Z")`, where 10 is the PCM
  preset (0–18 are the baked TR-808 bank) and `note=` re-pitches it off
  the sample's own root. Reach for that when you want a specific sample
  rather than whichever drum a kit put on a note.
- **Alarm / siren**: a SINE or SAW osc whose `freq` you move per frame,
  or the LFO idiom above with a slow triangle into `freq`.

## Music runs in AMY's C sequencer, not in `frame()`

A backgrounded app's `frame()` stops; the C sequencer does not. A
pattern that must keep time goes in `Seq` slots — 48 ticks per quarter
note at the machine's tempo:

```python
song = snd.Seq(16)                       # slots are scarce; ask small
song.set(0, tick=0,  period=192, synth=10, note=36, vel=1)   # kick, 1 bar
song.set(1, tick=96, period=192, synth=10, note=38, vel=1)   # snare on 3
song.set_many(2, [dict(note=48, vel=0.8),                    # ONE slot,
                  dict(note=55, vel=0.8)],                   # a chord
              tick=0, period=192, synth=bass.number)
```

`period` is the loop length in ticks (192 = one 4/4 bar), `tick` the
offset inside it. One slot fires several messages via `set_many` — a
chord costs one slot, not three. Stop/start by `song.mute()` /
`song.unmute()`; **never send `sequencer_run=0`**, which stops every
other app's music too. There is ONE tempo: read it with
`synth.tempo()` and adopt it; only a tempo knob sets it.

## The app-model hooks, or the sound outlives the app

- A GAME or instrument: `deactivate` → `snd.mute()`, `activate` →
  `snd.unmute()`, `closing` → `snd.release()`. AMY keeps sounding
  whatever it was last told; a note held as you switch away sustains
  until you come back.
- A MUSIC app (drum machine, song player): no mute in `deactivate` —
  playing while backgrounded is the point. Still `release()` in
  `closing`.
- Effects are MACHINE-WIDE: `synth.send(reverb=0.3)` /
  `chorus` / `echo` colour every app's sound. Prefer none, or restore
  in `closing`.
- Keep polyphony small — 2–6 voices. Voices are a shared machine pool.

## The `music` reference sketches are AMYboard dialect — translate

They are the best sound-design examples in the corpus (basslines, drum
patterns, ambient pads — search them by what you want to HEAR), but
their plumbing is another machine's. The mapping:

| AMYboard sketch | Tulip app |
|---|---|
| `amy.send(synth=1, patch=P, num_voices=V)` | `s = snd.Synth(polyphony=V, patch=P)` |
| `amy.send(synth=1, note=n, vel=v)` | `s.send(note=n, vel=v)` |
| `amy.send(synth=10, ...)` (drums) | `snd.adopt(10).send(...)`, or a `Synth(patch=384+)` of your own |
| `def loop(step):` per 32nd note | `Seq` slots (preferred), or `frame()` + `synth.seq_tick()` |
| `sequencer.tempo(bpm)` | `synth.tempo(bpm)` — only from a tempo control |
| `import amyboard` (CV, encoders, OLED) | no equivalent — drop it |
| `grab_midi_notes=0` | rarely needed; omit |

Everything MUSICAL in a sketch — which patch, which notes, envelope
times, filter and resonance numbers, mod routings — transfers as-is.
