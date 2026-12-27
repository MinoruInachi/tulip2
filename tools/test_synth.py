"""Headless test of the AMY resource allocator: two apps, one machine.

Run by `make test-synth`. It starts gamma9001 AND parallax the way the
launcher does, then checks that the numbers they got do not overlap and
that a switch cycle is symmetric — which is the pair of bugs synth.py
exists to make impossible:

  * with the numbers written in by hand, gamma9001's sequencer tags were
    0..127 and parallax's song started at 100, so half a drum pattern
    was overwritten by a bassline the moment both were running;
  * parallax's deactivate deleted its song's tags and its activate
    rebuilt only the sound effects, so the second visit was lasers over
    a silent loop.

Every wire message is captured through amy.override_send, so the checks
are on what AMY was actually told, not on what the registry believes.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

import synth
import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-42s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


# ---- capture the wire ---------------------------------------------------
# synth.py sends through amy.send(), which honours amy.override_send, so
# this is the real message string every time -- including the ones the
# apps send directly for machine-wide things like tempo.
sent = []
calls = []                          # the RAW send_raw strings, unsplit
_amy = synth._wire
if _amy is not None:
    _real = _amy.send_raw

    def _spy(m):
        # synth.py batches non-scheduling messages into one send_raw (18x
        # cheaper -- see _send_batch), so one call can carry many
        # messages. Split them back out: every check below counts
        # MESSAGES, and a batch would otherwise read as a single one that
        # matches every pattern at once. `calls` keeps the unsplit string
        # for the one check that is ABOUT the batching (below).
        calls.append(m)
        for part in m.split("Z"):
            if part:
                sent.append(part + "Z")
        _real(m)
    _amy.send_raw = _spy


# 'H' is amy's wire code for `ticks`. It IS first in the message as of
# amy 1.2.111 -- the parser only honours it as a scheduling command when
# it leads, so the keyword map sorts it ahead of everything else -- but
# this searches rather than startswith()ing, because what the check is
# about is "did a sequencer write happen", not where amy chose to put the
# command. It read "v1016w9...H36,192,3Z" before the rename and reads
# "H36,192,3v1016w9...Z" now, and both should count.
def seq_writes():
    return [m for m in sent if "H" in m and "H0,0," not in m]


def seq_deletes():
    return [m for m in sent if "H0,0," in m]


# ---- start both apps ----------------------------------------------------
surfer.init(1024, 600)
host = ui.UIScreen("host")          # stand-in for the REPL: app #0
host.present()

import gamma9001                    # noqa: E402  -- starts on import
import parallax                     # noqa: E402

g = [a for a in synth.owned("gamma9001")]
p = [a for a in synth.owned("parallax")]
check("gamma9001 allocated something", len(g) > 0, str(g))
check("parallax allocated something", len(p) > 0, str(p))

synth.report()


# ---- 1. no two apps hold the same number --------------------------------
def spans(kind):
    out = {}
    for a in synth.owned():
        if a.kind == kind:
            out.setdefault(a.tag, []).extend(
                range(a.base, a.base + a.count))
    return out


for kind in ("seq",):
    by_tag = spans(kind)
    names = sorted(by_tag.keys())
    clash = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            both = set(by_tag[names[i]]) & set(by_tag[names[j]])
            if both:
                clash.append("%s/%s: %s" % (names[i], names[j],
                                            sorted(both)[:8]))
    check("no %s overlap between apps" % kind, not clash, "; ".join(clash))

# An Oscs block is a synth underneath now (num_voices=1,
# oscs_per_voice=count), so "no two apps share an oscillator" IS "no two
# holders share a synth number" -- amy places the oscs inside each
# voice, and it cannot collide with itself.
nums = [a.number for a in synth.owned() if a.kind in ("synth", "oscs")]
check("no synth number handed out twice", len(nums) == len(set(nums)),
      str(nums))
check("allocated synths clear of MIDI channels 1..16",
      all(n >= synth.FIRST_SYNTH for n in nums), str(nums))

lim = synth.limits()
oscs = [o for o in synth.owned() if o.kind == "oscs"]
check("every Oscs block on a real synth number, count inside the pool",
      all(synth.FIRST_SYNTH <= o.number < lim["synths"]
          and 1 <= o.count <= lim["oscs"] for o in oscs),
      "%s pool=%d" % ([(o.number, o.count) for o in oscs], lim["oscs"]))

# ---- 1b. each app on a BUS of its own -----------------------------------
gb, pb = synth.bus_of("gamma9001"), synth.bus_of("parallax")
check("each app holds its own bus",
      gb is not None and pb is not None and gb != pb and gb > 0 and pb > 0,
      "gamma=%s parallax=%s" % (gb, pb))
check("the bus pool is the machine's 16", lim.get("buses", 0) == 16,
      str(lim.get("buses")))
check("adopted synths stay off private buses",
      all(a.bus is None for a in synth.owned() if a.kind == "adopted"),
      str([(a.number, a.bus) for a in synth.owned() if a.kind == "adopted"]))
# a bare volume= is the MASTER now (amy's volume went per-bus): it is
# remembered and layered over each group's own level, not passed through
synth.send(volume=0.5)
check("a bare volume= is the master", abs(synth.master() - 0.5) < 1e-6,
      str(synth.master()))
synth.send(volume=1.0)


# ---- 2. a switch cycle is symmetric -------------------------------------
# parallax tears its audio down on deactivate (AMY's sequencer would
# otherwise keep the song playing while you are in another app) and has
# to put ALL of it back on activate.
song = [a for a in synth.owned("parallax") if a.kind == "seq"][0]
before = len(song._events)
check("parallax's song is in the sequencer", before > 0, str(before))

del sent[:]
del calls[:]                        # kept across BOTH halves of the cycle
host.present()                      # parallax deactivates
deleted = seq_deletes()
check("deactivate deletes every song slot", len(deleted) >= before,
      "%d deletes for %d slots" % (len(deleted), before))

del sent[:]
[s for s in ui.apps() if s.name == "parallax"][0].present()
rewritten = seq_writes()
check("activate writes every song slot back", len(rewritten) == before,
      "%d rewrites for %d slots" % (len(rewritten), before))
check("the song is still %d slots" % before, len(song._events) == before,
      str(len(song._events)))

# ...and each of those went out ALONE. A scheduling message owns the rest
# of its string: everything after the 'H' is that entry's PAYLOAD, and the
# payload is allowed to be several Z-terminated messages (that is the
# point of it -- one tag can fire a chord). So two separate ENTRIES
# sharing one send_raw() is one entry holding the other as payload text,
# and the same batched CLEAR cancels its first tag and leaves the rest
# playing. Nothing raises and nothing prints; the only evidence is a
# backgrounded app that never went quiet. This is the check that synth.py
# is still splitting them (see _schedules).
def _msgs(call):
    return [p for p in call.split("Z") if p]

fat = [c for c in calls if c[:1] == "H" and len(_msgs(c)) > 1]
check("a scheduling message is sent alone", not fat,
      "%d batched: %s" % (len(fat), fat[:1]))
buried = [c for c in calls if c[:1] != "H" and "H" in c]
check("...and never buried mid-batch", not buried,
      "%d: %s" % (len(buried), buried[:1]))

# and the engine drone, which is a raw osc: mute silences it, unmute has
# to send back the whole accumulated state (wave AND filter AND vel), not
# just the last per-frame nudge.
eng = [a for a in synth.owned("parallax") if a.kind == "oscs"][0]
eng.send(0, filter_freq=900, vel=0.2)   # what engine() sends every frame
held = eng._last.get(0, {})             # our own private, in our own test
check("engine osc still remembers its wave after a nudge",
      "wave" in held, str(sorted(held.keys())))
check("...and its filter shape, and the new cutoff",
      "filter_type" in held and held.get("filter_freq") == 900,
      str(sorted(held.keys())))


# ---- 3. quit gives the numbers back -------------------------------------
del sent[:]
before_all = len(synth.owned())
# Count what parallax actually holds rather than hardcoding it: an app is
# free to change its instrument list, and a fixed number here fails for
# that rather than for anything being wrong. An Oscs block counts too --
# it is a synth underneath now, and release hands its voice back with
# the same num_voices=0. An adopted synth is NOT freed — it belongs to
# the machine — so it does not count.
want_freed = len([a for a in synth.owned("parallax")
                  if a.kind in ("synth", "oscs")
                  and not isinstance(a, synth.Adopted)])
[s for s in ui.apps() if s.name == "parallax"][0].quit()
check("parallax holds nothing after quit", not synth.owned("parallax"),
      str(synth.owned("parallax")))
check("gamma9001 is untouched by it", len(synth.owned("gamma9001")) > 0)
freed = [m for m in sent if "iv0Z" in m]
check("quit hands the voices back (num_voices=0)",
      len(freed) == want_freed and want_freed > 0,
      "freed %d of %d" % (len(freed), want_freed))

# and the freed numbers really are reusable
again = synth.Synth(polyphony=2, tag="after")
check("a freed synth number is handed out again",
      again.number in nums, "%d of %s" % (again.number, nums))
again.release()


# ---- 4. one slot, several messages --------------------------------------
# amy's schedule command owns the rest of its string, and the payload may
# be several Z-terminated messages -- so a chord is ONE tag, not three.
# That is the property that stops separate entries sharing a call, so the
# two are worth testing together.
del sent[:]
del calls[:]
chord = synth.Seq(4, tag="chordy")
chord.set_many(0, [dict(synth=1, note=60, vel=1),
                   dict(synth=1, note=64, vel=1),
                   dict(synth=1, note=67, vel=1)], tick=0, period=192)
w = chord._wires[0]
check("set_many writes ONE slot", len(chord._events) == 1,
      str(len(chord._events)))
# ...preceded by the tag's own cancel, since amy 1.2.166 accumulates
# events on a tag instead of replacing them (synth.Seq._write): the clear
# on its own call, then the chord as ONE call.
check("...as a cancel and then ONE send_raw call",
      len(calls) == 2 and calls[0] == "H0,0,%dZ" % chord.slot(0)
      and calls[1] == w, str(calls))
check("...carrying three messages", w.count("Z") == 3, repr(w))
check("...with the schedule leading, once",
      w[:1] == "H" and "H" not in w[1:], repr(w))

# a plain set() is the same path with one message, so it must not have
# grown a second H or lost its own
chord.set(1, tick=48, period=192, synth=1, note=72, vel=1)
w1 = chord._wires[1]
check("set() is still one message, one schedule",
      w1[:1] == "H" and "H" not in w1[1:] and w1.count("Z") == 1, repr(w1))

# and the whole chord goes away with its one tag
del calls[:]
chord.clear(0)
check("clearing the tag is one message", len(chord._events) == 1,
      str(len(chord._events)))
check("...and it is a clear of that slot",
      any("H0,0,%d" % chord.base in c for c in calls), str(calls))
chord.release()

# ---- DrumHitSynth: one sample as an instrument --------------------------
# The thing worth checking is what goes ON THE WIRE, because that is
# where this class earns its keep: an app should never write a patch
# string, and must never have to know a sample's root note. The bug it
# exists to prevent shipped in somebody's app on World -- a sample INDEX
# sent where the note goes, which on a kit is a legal note and comes out
# as a different drum four octaves down, low and ringing for seconds.
print()
del sent[:]
del calls[:]

hits = synth.drum_hits()
banks = synth.drum_hit_banks()
check("the catalogue is amy's whole library", len(hits) == 155, str(len(hits)))
check("...grouped into banks", len(banks) == 9, str(len(banks)))
check("...and a bank can be asked for on its own",
      len(synth.drum_hits("Roland TR-808")) == 19,
      str(len(synth.drum_hits("Roland TR-808"))))

g = synth.Group("hits")
clap = g.DrumHitSynth("TR-808 Clap")
check("a sample is found BY NAME", clap.name == "TR-808 Clap", clap.name)
check("...and carries its bank", clap.bank == "Roland TR-808", clap.bank)
check("the patch is one PCM osc at that preset",
      any("w7p3" in s for s in sent), str(sent))
check("...built from amy.PCM, not a literal 7",
      synth.DrumHitSynth._patch(3) == "v0w%dp3Z" % synth.amy.PCM)

# THE ROOT IS THE POINT. Splash Cymbal's is 55, not 60 -- 26 different
# roots are in this library and an app assuming one is wrong for most.
del sent[:]
splash = g.DrumHitSynth("Splash Cymbal")
check("a sample knows its own root", splash.root == 55, str(splash.root))
del sent[:]
splash.hit()
check("hit() plays AT that root", any("n55" in s for s in sent), str(sent))
del sent[:]
splash.hit(pitch=-7)
check("...and pitch is semitones off it", any("n48" in s for s in sent),
      str(sent))
check("note() reports what hit() would send",
      splash.note() == 55 and splash.note(-7) == 48)

# An INT is a preset, never a list index -- both are plausible and they
# overlap, so the one that is wrong has to be wrong loudly.
check("an int is a PRESET", g.DrumHitSynth(329).name == "Splash Cymbal")

del sent[:]
splash.set_sample("TR-808 Cowbell")
check("set_sample repatches", any("w7p8" in s for s in sent), str(sent))
check("...and the root moves with it", splash.root == 60, str(splash.root))

for bad, why in ((9999, "an unknown preset"), ("nonsense", "an unknown name"),
                 ("hihat", "an ambiguous name")):
    try:
        g.DrumHitSynth(bad)
        check("%s raises" % why, False, "no raise")
    except ValueError:
        check("%s raises" % why, True)

# It must not collide with anything else the machine holds.
nums = [s.number for s in (clap, splash)]
check("its numbers come from the allocator",
      all(n >= 17 for n in nums) and len(set(nums)) == 2, str(nums))
g.release()

# ---------------------------------------------------------------------
# TWO COPIES OF A MULTI APP MUST NOT SHARE A TAG.
#
# `Group.release()` hands back everything in the registry under its
# NAME, so two instances of a multi app — two `friend`s, which is a
# thing the machine invites — both allocating under "friend" meant
# quitting either one released the other's synths and freed the bus
# they were sharing. It crashed the app that had done nothing, on its
# next note: `ValueError: synth was released`.
one = synth.Group("multi")
two = synth.Group("multi")
check("a second live group of the same name is numbered",
      one.name == "multi" and two.name == "multi 2",
      "%s / %s" % (one.name, two.name))
s1 = one.Synth(polyphony=1, patch=1)
s2 = two.Synth(polyphony=1, patch=1)
check("...and they hold different buses", one.bus() != two.bus(),
      "%s / %s" % (one.bus(), two.bus()))
two.release()
check("releasing one leaves the other ALIVE", s1.live and not s2.live,
      "%s / %s" % (s1.live, s2.live))
s1.send(note=60, vel=0.5)          # the send that used to raise
check("...and still playable", True)

# ALL NOTES OFF IS VELOCITY 0 WITH NO NOTE. note=0, vel=0 makes amy
# forget the notes of a synth with several voices without releasing
# them, so they ring for ever; every route that silences has to avoid it.
chord = one.Synth(polyphony=3, patch=1)
loan = synth.adopt(1, tag="multi")
real_send, said = synth._send, []
synth._send = lambda **kw: (said.append(kw), real_send(**kw))
for what, call in (("all_off", chord.all_off), ("mute", chord._mute),
                   ("release", chord._release), ("adopted mute", loan._mute),
                   ("adopted release", loan._release)):
    del said[:]
    call()
    offs = [kw for kw in said if kw.get("vel") == 0]
    check("%s says vel=0 and names no note" % what,
          len(offs) == 1 and "note" not in offs[0], str(said))
synth._send = real_send
loan.release()
chord.release()

# ...and the other rule still holds: a name goes FREE when its group
# does, so an app that quits and restarts takes its own bus back rather
# than leaking one per cycle.
bus_before = one.bus()
one.release()
again = synth.Group("multi")
again.Synth(polyphony=1, patch=1)
check("a restart reuses its name and its bus",
      again.name == "multi" and again.bus() == bus_before,
      "%s bus %s (was %s)" % (again.name, again.bus(), bus_before))
again.release()

# ---- quit sweeps what the app forgot ------------------------------------
#
# face_ball's leak: a Group it released faithfully in closing, and two
# bare `synth.DrumHitSynth(n)` beside it that no Group.release could
# ever reach -- "untagged" in report(), two synths and a bus standing
# after every quit. The host stamps every allocation with the app whose
# code made it (synth.owner) and UIScreen.quit sweeps by that stamp, so
# a badly written app cleans up exactly like a good one. The checks
# here are the two halves a name-based sweep gets wrong: the bare
# allocation is taken WITH the app, and the prompt's own experiments
# and the other instance of a multi app are NOT.

stray = synth.Synth(polyphony=1, patch=1)   # the PROMPT's: no owner,
                                            # must survive every sweep
base = synth.in_use()


class Leaker(ui.App):
    def build(self):
        self.snd = synth.Group("leaker")
        self.a = self.snd.Synth(polyphony=1, patch=1)
        self.b = synth.Synth(polyphony=1, patch=1)   # bare: face_ball's bug
    # deliberately NO closing hook


lk = Leaker()
lk.present()
check("leaker allocated a group and a bare synth",
      len(synth.owned("leaker")) == 1 and lk.b.tag != "leaker",
      "%s / bare tag %s" % (synth.owned("leaker"), lk.b.tag))
check("...both stamped with the SCREEN's name",
      lk.a.owner == "leaker" and lk.b.owner == "leaker",
      "%s / %s" % (lk.a.owner, lk.b.owner))
lk.quit()
check("quit sweeps the group AND the bare synth",
      not lk.a.live and not lk.b.live,
      "%s / %s" % (lk.a.live, lk.b.live))
check("...back to exactly the baseline", synth.in_use() == base,
      "%s vs %s" % (synth.in_use(), base))
check("...and the prompt's own synth survives it", stray.live)


class Twice(ui.App):
    def build(self):
        self.hit = synth.Synth(polyphony=1, patch=1)   # bare on purpose


t1 = Twice()
t2 = Twice()
check("two instances get two owners",
      t1.hit.owner == "twice" and t2.hit.owner == "twice 2",
      "%s / %s" % (t1.hit.owner, t2.hit.owner))
t1.quit()
check("quitting one leaves the other's synth ALIVE",
      not t1.hit.live and t2.hit.live,
      "%s / %s" % (t1.hit.live, t2.hit.live))
t2.quit()
check("...and the second quit takes the rest", not t2.hit.live)
stray.release()

# ---- scheduling a SOUND: soon(), ms_ticks(), patch() --------------------
# The three bits of boilerplate every app that schedules an effect was
# writing by hand. What each is FOR is in synth.py; what the test can
# see is that they agree with what the app would have typed.
#
# soon() is the one that costs a note when it is missing: an event
# written AT the current tick never fires (amy plays an OVERDUE tick
# immediately, but the tick you are standing on is spent), so this must
# be strictly ahead of the clock, and its offset must be exact.
_now = synth.seq_tick()
check("soon() is ahead of the clock", synth.soon() > _now,
      "%d vs %d" % (synth.soon(), _now))
check("...by the same lead the rest of the module clamps to",
      synth.soon() - synth.seq_tick() == synth._LEAD,
      synth.soon() - synth.seq_tick())
check("...and an offset is exact, so two events keep their gap",
      synth.soon(9) - synth.soon() == 9, synth.soon(9) - synth.soon())

# ms_ticks is MUSICAL, which is the thing to know about for an effect:
# the same milliseconds are more ticks at a faster tempo.
_was = synth.tempo()
synth.tempo(108)
_slow = synth.ms_ticks(45)
synth.tempo(216)
_fast = synth.ms_ticks(45)
synth.tempo(_was)
check("ms_ticks follows the tempo", _fast > _slow,
      "%d at 108, %d at 216" % (_slow, _fast))
check("...and never rounds a real duration to nothing",
      synth.ms_ticks(1) >= 1, synth.ms_ticks(1))

# patch() exists so an app never contains a wire string. The check that
# matters is that it is the SAME string the hand-written one was --
# a builder that quietly differs is worse than the format string it
# replaced, because the sound changes and nothing errors.
check("patch() builds what the format string built",
      synth.patch(dict(osc=0, wave=synth.amy.PCM, preset=3)) == "v0w7p3Z",
      synth.patch(dict(osc=0, wave=synth.amy.PCM, preset=3)))
check("...and joins several messages, which is what a patch IS",
      synth.patch(dict(osc=0, wave=synth.amy.PULSE),
                  dict(osc=0, bp0="0,1,60,0")) == "v0w1Zv0A0,1,60,0Z",
      synth.patch(dict(osc=0, wave=synth.amy.PULSE),
                  dict(osc=0, bp0="0,1,60,0")))
check("...and no patch at all is an empty string, not an argument",
      synth.patch() == "")

# ...and the whole thing end to end, which is what somebody asked for:
# a coin, as a Synth subclass with its own scheduled gesture.
coin_g = synth.Group("coin")
coin = synth.Synth(polyphony=1, tag=coin_g.name,
                   patch_string=synth.patch(dict(osc=0,
                                                 wave=synth.amy.PULSE)))
del sent[:]
_t = synth.soon()
coin.send(note=83, vel=0.6, ticks=_t)
coin.send(note=88, vel=0.6, ticks=_t + synth.ms_ticks(45))
_sch = [m for m in sent if m.startswith("H")]
check("a two-note effect writes two scheduled events", len(_sch) == 2,
      str(_sch))
check("...both aimed at its own synth",
      all("i%d" % coin.number in m for m in _sch), str(_sch))
check("...at two different ticks, in order",
      _sch[0].split("n")[0] != _sch[1].split("n")[0], str(_sch))
coin_g.release()

# ---- the overload failsafe's resync --------------------------------------
# amy's failsafe frees every osc, forgets every instrument, clears every
# bus and wipes the sequencer; synth.resync() puts the registry back.
# The desktop cannot TRIP the real one (amy_overload_check is only called
# from its ESP32 render loop), so this drives the rebuild directly and
# asks whether the wires each object sent to become real are sent again
# -- captured per object as it was made, so nothing here spells a wire.
def toks(m):
    """an amy wire as its letter-coded tokens, 'Z' dropped"""
    out = []
    for ch in m.rstrip("Z"):
        if ch.isalpha():
            out.append(ch)
        elif out:
            out[-1] += ch
    return out


RACK = ("h0", "k0", "M0", "x0,0,0", "G")      # a fresh bus's effect-rack clears


def config_only(ms):
    return [m for m in ms if not any(t in RACK for t in toks(m))
            and "l0" not in toks(m)]   # no note-offs


rs_g = synth.Group("resync")
del sent[:]
rs_syn = rs_g.Synth(polyphony=3, patch=0)
syn_made = config_only(sent)
del sent[:]
rs_kit = rs_g.DrumSynth(kit=1)
kit_made = config_only(sent)
del sent[:]
rs_osc = rs_g.Oscs(2)
rs_osc.send(0, wave=synth.amy.SINE, freq=440, vel=0.5)
osc_made = config_only(sent)
rs_seq = rs_g.Seq(2)
rs_seq.set(0, tick=0, period=96, synth=rs_syn.number, note=60, vel=1)
seq_wire = rs_seq._wires[0]
del sent[:]
rs_quiet = rs_g.Synth(polyphony=1, patch=1)
quiet_made = config_only(sent)
del sent[:]
rs_quiet.mute()
quiet_level = [m for m in sent if "l0" not in toks(m)]    # its level-0 wire
check("a muted synth's mute sends its level", len(quiet_level) == 1, str(sent))
del sent[:]
del calls[:]
synth.resync()
back = list(sent)
for what, made in (("synth", syn_made), ("drum kit", kit_made),
                   ("osc block and its state", osc_made),
                   ("muted synth", quiet_made + quiet_level)):
    missing = [m for m in made if m not in back]
    check("resync re-sends the %s's wires" % what, made and not missing,
          str(missing or made))
check("...and rewrites the sequence", seq_wire in calls, str(calls[-3:]))
syn_pos = [k for k, m in enumerate(calls)
           if m != seq_wire and "i%d" % rs_syn.number in toks(m)][0]
check("...instruments before the events that name them",
      syn_pos < calls.index(seq_wire),
      "synth at %d, seq at %d" % (syn_pos, calls.index(seq_wire)))
vol = [m for m in back if "y%d" % rs_g.bus() in toks(m)
       and not any(t in RACK for t in toks(m))]
check("...and the bus volume goes back", len(vol) >= 1, str(back[-4:]))
check("overload_poll is quiet when nothing tripped",
      synth.overload_poll() is None)
rs_g.release()

print()
if fails:
    print("FAIL (%d):" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("OK — two apps, no collisions, symmetric switch, DrumHitSynth, "
      "quit sweep")
