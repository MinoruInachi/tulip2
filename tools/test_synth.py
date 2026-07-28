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
_amy = synth._wire
if _amy is not None:
    _real = _amy.send_raw

    def _spy(m):
        # synth.py batches the sequencer block into one send_raw (18x
        # cheaper -- see _send_batch), so one call can carry many
        # messages. Split them back out: every check below counts
        # MESSAGES, and a batch would otherwise read as a single one that
        # matches every pattern at once.
        for part in m.split("Z"):
            if part:
                sent.append(part + "Z")
        _real(m)
    _amy.send_raw = _spy


# 'H' is amy's wire code for `sequence`, and it is not necessarily first
# in the message -- amy sorts the fields by its own priority, so a
# sequenced note comes out as "v1016w9...H36,192,3Z". Search, don't
# startswith.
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


for kind in ("seq", "oscs"):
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

nums = [a.number for a in synth.owned() if a.kind == "synth"]
check("no synth number handed out twice", len(nums) == len(set(nums)),
      str(nums))
check("allocated synths clear of MIDI channels 1..16",
      all(n >= synth.FIRST_SYNTH for n in nums), str(nums))

lim = synth.limits()
oscs = [o for o in synth.owned() if o.kind == "oscs"]
check("every osc inside the pool",
      all(o.base >= 0 and o.base + o.count <= lim["oscs"] for o in oscs),
      "%s pool=%d" % ([(o.base, o.count) for o in oscs], lim["oscs"]))


# ---- 2. a switch cycle is symmetric -------------------------------------
# parallax tears its audio down on deactivate (AMY's sequencer would
# otherwise keep the song playing while you are in another app) and has
# to put ALL of it back on activate.
song = [a for a in synth.owned("parallax") if a.kind == "seq"][0]
before = len(song._events)
check("parallax's song is in the sequencer", before > 0, str(before))

del sent[:]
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
# free to change its instrument list (the laser stopped being a Synth and
# became a raw osc), and a fixed number here fails for that rather than
# for anything being wrong. An adopted synth is NOT freed — it belongs to
# the machine — so it does not count.
want_freed = len([a for a in synth.owned("parallax")
                  if a.kind == "synth" and not isinstance(a, synth.Adopted)])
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

print()
if fails:
    print("FAIL (%d):" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("OK — two apps, no collisions, symmetric switch")
