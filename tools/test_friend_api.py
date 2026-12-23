#!/usr/bin/env python3
"""Everything in the Tulip Friend server that does not need the model.

    python3 tools/test_friend_api.py          # needs server/requirements

Which is most of it, and deliberately: the model call is one function,
and the things that decide whether a generated app RUNS are all around
it — what counts as a valid app, what an answer is parsed out of, and
the promise that art has to already exist. Those are testable without
spending a token, so they are tested.

The one thing not covered here is generation itself. `make friend-try`
does that against a running server and a real key.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "server"))

bad = []


def check(what, cond, detail=""):
    print("%-4s %s%s" % ("ok" if cond else "FAIL", what,
                         "" if cond else "  <- " + str(detail)))
    if not cond:
        bad.append(what)


import assets            # noqa: E402
import reference         # noqa: E402
# python/anim.py, which server/assets.py already puts on the path for
# itself — the FORMAT is shared, so the strip the server bakes and the
# strip `art.node` plays are read by one implementation.
import anim              # noqa: E402

try:
    import friend_api    # noqa: E402
except ImportError as exc:
    sys.exit("install the server deps first "
             "(pip install -r server/requirements.txt): %s" % exc)

print("== an app is a UIScreen that returns")
APP = ("import surfer\nimport ui\n\n\ndef main():\n"
       "    scr = ui.UIScreen('a')\n    scr.present()\n\n\nmain()\n")


def _app(body):
    """A minimal app with `body` spliced in, ending in a present().

    EVERY FIXTURE HAS TO START THE APP, and that is not boilerplate: an
    answer that never presents anything is refused before any of the
    checks below are reached, so a fixture without one tests the
    starts-the-app rule over and over instead of the thing it is named
    after. That is what happened when the rule arrived — twelve of
    these went red at once, all with the same message about a file that
    "never starts the app", none of them about loops or imports.
    """
    return body + "scr.present()\n"


for name, code, want, hint in [
    ("a real app passes", APP, True, ""),
    ("empty is refused", "", False, "no code"),
    ("no UIScreen is refused", "import ui\nprint(1)\n", False, "UIScreen"),
    # AN APP THAT NEVER STARTS IS NOT FINISHED -- the rule the fixtures
    # above are shaped around, checked here on purpose so it has a test
    # of its own rather than only failing everything else.
    ("a UIScreen nobody presents is refused",
     "import ui\nscr = ui.UIScreen('a')\n", False, "present"),
    ("a host loop is refused",
     _app("import ui, surfer\nscr = ui.UIScreen('a')\nwhile surfer.tick():\n"
          "    pass\n"), False, "loop"),
    # ...but TALKING about one is not doing one. friend.py quotes this
    # very message in a comment, which is how the grep version was
    # caught.
    ("a comment mentioning it is fine",
     _app("import ui\n# never write `while surfer.tick()` here\n"
          "scr = ui.UIScreen('a')\n"), True, ""),
    ("surfer.init is refused",
     _app("import ui, surfer\nsurfer.init(1, 2)\nscr = ui.UIScreen('a')\n"),
     False, "init"),
    ("a syntax error is refused", "import ui\ndef (:\n", False, "parse"),
    # ...AND IT QUOTES THE LINE. "line 1, invalid syntax" sent somebody
    # to look at line 1 of the file they had been shown -- which was
    # `import math` and parses perfectly, because the prose the model
    # put ABOVE it never became part of any file. The number alone is
    # unanswerable from the outside; the text is the whole diagnosis.
    ("...and the message QUOTES the offending line",
     "Here is the app:\nimport math\nx = (\n", False,
     "'Here is the app:'"),
    ("an unknown module is refused",
     _app("import ui, numpy\nscr = ui.UIScreen('a')\n"), False, "numpy"),
    ("...even second in a list",
     _app("import ui, os, numpy\nscr = ui.UIScreen('a')\n"), False, "numpy"),
    ("...and in a from",
     _app("from numpy import x\nscr = ui.UIScreen('a')\n"), False, "numpy"),
    ("an alias is fine",
     _app("import ui, random as r\nscr = ui.UIScreen('a')\n"), True, ""),
    # THE LIKELIEST WRONG IMPORT THERE IS. Every app this service wrote
    # before the art became files starts with it, so it is all over the
    # model's idea of what a Tulip app looks like -- and the generic
    # "this MicroPython does not have" would teach it nothing.
    ("import assets is refused",
     _app("import ui, assets\nscr = ui.UIScreen('a')\n"), False, "art.node"),
    ("...and the reason names the block, not just the module",
     _app("import assets\nscr = ui.UIScreen('a')\n"), False, "ship.png"),
    ("art and anim are fine",
     _app("import ui, art, anim\nscr = ui.UIScreen('a')\n"), True, ""),
]:
    ok, why = friend_api.validate(code)
    check(name, ok is want and (not hint or hint in why), why)

# ...BUT AN APP THAT ALREADY HAS ONE KEEPS IT. An app generated before
# the change still has its assets.py beside main.py, and a request to
# recolour something must not be refused for an import that works.
_old = _app("import ui, assets\nscr = ui.UIScreen('a')\n")
ok, why = friend_api.validate(_old, {"assets"})
check("an app that ALREADY imports assets is still changeable", ok, why)

print("\n== every app that ships would pass its own validator")
# FOUR APPS ARE ALLOWED TO BE DIFFERENT, and they are named here rather
# than taught to the validator — a GENERATED app doing either of these
# things should still be refused, so the exemption belongs to the canary
# and not to the rule.
#
#   editor  is two lines: `from edit import edit` and `edit()`. The
#           screen is built over in python/edit.py, so there is no
#           `X().present()` for the validator to find — the same reason
#           it is in ui.FROZEN_APPS, where `is_app`'s scan cannot see a
#           UIScreen in it either.
#   friend, settings, world  `import worldnet` on purpose: they ARE the
#           machine's World plumbing. The refusal's advice — use
#           `self.ui.kv_get/kv_set` instead — is written for an app
#           somebody asked friend to make, which is not what these are.
_ALLOWED = {"editor": "present", "friend": "worldnet",
            "settings": "worldnet", "world": "worldnet"}
for app in reference.app_names():
    src = reference.app_source(app)
    ok, why = friend_api.validate(src or "")
    # `import card_assets` and friends are real modules that ship with
    # their app; the validator only knows the library, so those are
    # expected misses and named here rather than silently allowed.
    if not ok and "does not have" in why:
        continue
    if not ok and _ALLOWED.get(app, "\0") in why:
        # NAMED, AND STILL CHECKED: the exemption is for one known
        # reason each, so a NEW way for one of these to fail still goes
        # red rather than being waved through by its name.
        check("  %s is allowed its one exception (%s)" % (app, _ALLOWED[app]),
              True)
        continue
    check("  %s" % app, ok, why)

print("\n== the answer is pulled out of whatever the model wrapped it in")
raw = ("Sure.\n\n```assets\nship.png = 2d/Simple Space/ship_A.png @ 48\n```\n\n"
       "```python\nx = 1\n```\n\nNOTE: a ship.\n")
code, man, note = friend_api.split_answer(raw)
check("code from the python fence", code == "x = 1", code)
check("manifest from the assets fence", "ship_A" in man, man)
check("the note", note == "a ship.", note)
big = "```python\ntiny = 1\n```\ntext\n```python\n%s\n```\n" % ("y = 2\n" * 40)
code, _, _ = friend_api.split_answer(big)
check("the LARGEST python block wins", "y = 2" in code and "tiny" not in code)
code, _, _ = friend_api.split_answer("import ui\nscr = ui.UIScreen('a')\n")
check("bare code with no fence at all", "UIScreen" in code)
code, _, _ = friend_api.split_answer("I think you want a ball that bounces.")
check("prose is not code", code == "", code)
# A model that runs out of tokens mid-file leaves the opening fence and
# no closing one — which read as "no code in the answer" to the person
# who asked for something big.
cut = "Here.\n\n```python\nimport ui\nscr = ui.UIScreen('a')\nscr.pre"
code, _, _ = friend_api.split_answer(cut)
check("an UNCLOSED fence is still code", "UIScreen" in code, code)

# ...AND A CLOSING FENCE IS NOT AN OPENING ONE. The fallback above had an
# OPTIONAL language tag, so it matched the ``` that CLOSES a block just
# as happily — and handed back whatever followed it. An answer that
# closed its code block properly and then said a sentence about it
# therefore compiled the SENTENCE, and failed at line 1 with the note.
tail = ("```python\nimport ui\nscr = ui.UIScreen('a')\nscr.present()\n```\n\n"
        "Circles now bounce off both paddles without changing the score.\n")
code, _, note = friend_api.split_answer(tail)
check("a sentence AFTER a closed block is not the app",
      "UIScreen" in code and "Circles" not in code, repr(code[:60]))
ok, why = friend_api.validate(code)
check("...so the answer validates instead of failing on prose", ok, why)

print("\n== art must already exist")
check("the index is installed", assets.have_index(),
      "run: cut -f1,3 surfer/assets/kenney/lib/index.tsv > "
      "server/kenney_index.tsv")
_SHIP = "2d/Simple Space/ship_A.png"
_SHIP_ID = assets.art_filename(_SHIP)          # e.g. 8C4FS.png
r = assets.search("space ship", 5)
_rows = r["content"].splitlines()[1:]
check("search finds ships", _rows and all("ship" in ln.lower()
                                          for ln in _rows), r["content"][:200])
# EVERY ROW LEADS WITH THE ID, because that is what the model has to
# write back and what the file in the folder will be called. The old
# expectation here was a PATH first and a particular pack ranked top;
# both are ranking trivia, and the id column is the contract.
check("...and every row leads with the id the folder will use",
      all(assets.id_path(ln.split("\t")[0]) for ln in _rows), _rows[:1])
check("a nonsense query says so", "No Kenney art" in
      assets.search("zzzznotathing")["content"])

wants, complaints = assets.parse_manifest(
    "%s @ 48\n" % _SHIP +
    "2d/Not Real/cool_ship.png @ 48\n"
    "bad line\n"
    "2d/Simple Space/ship_B.png @ 9999\n")
names = [n for n, _, _ in wants]
check("a real path is kept", names == [_SHIP_ID], "%s vs %s" % (names,
                                                                [_SHIP_ID]))
check("an INVENTED path is refused",
      any("no such Kenney file" in c for c in complaints), complaints)
check("a malformed line is refused",
      any(c.startswith("bad line") for c in complaints), complaints)
check("an absurd size is refused", any("outside" in c for c in complaints))

# **THE MODEL DOES NOT NAME THE FILE, SO IT CANNOT NAME A PATH.** This
# used to be five checks refusing `../main.py`, `a/b.png`, `/tmp/x.png`
# and friends on the left of the `=`, because whatever the model wrote
# there became a file name on somebody's disk. `art_filename` names the
# sprite after its own id now, and the left-hand side is ignored
# entirely — so the traversal is not refused, it is UNREACHABLE, which
# is the better fix and the reason those five went. What is left to
# check is the property that replaced them: whatever is written there,
# what comes back is an id and passes the name rule at both ends.
for _lhs in ("../main.py = ", "a/b.png = ", "/tmp/x.png = ", "ship.py = ",
             ".hidden.png = ", "SHIP = ", ""):
    w, c = assets.parse_manifest(_lhs + _SHIP + " @ 48\n")
    check("  %-14s is ignored; the sprite names itself"
          % (_lhs.split(" =")[0] or "(no name)"),
          [n for n, _, _ in w] == [_SHIP_ID] and not c, "%s %s" % (w, c))
check("...and that name passes the rule the writers enforce",
      assets._NAME.match(_SHIP_ID) and "/" not in _SHIP_ID, _SHIP_ID)

print("\n== the corpus is readable, and only the corpus")
check("apps are listed", len(reference.app_names()) > 10)
check("the api doc is in it",
      "tulip2_api.md" in reference.list_reference("api")["content"])
check("a real file reads",
      "UIScreen" in reference.read_reference("python/ui.py")["content"])
check("the host is not reference material",
      reference.read_reference("python/tulip.py").get("is_error") is True)
for escape in ("../../etc/passwd", "server/friend_api.py", "/etc/passwd",
               "apps/../../../etc/hosts", "server/../apps/pulse.py"):
    r = reference.read_reference(escape)
    # the last one resolves back INSIDE apps/, so it is allowed and should
    # be: what matters is that resolution decides, not the spelling
    want_err = escape != "server/../apps/pulse.py"
    check("  %s" % escape, bool(r.get("is_error")) is want_err)

print("\n== a path that is only mis-CAPITALISED is the path")
wants, bad = assets.parse_manifest(
    "cloud1.png = 2d/Background elements/cloud1.png @ 64\n")
check("case is fixed silently", wants and wants[0][1] ==
      "2d/Background Elements/cloud1.png", str(wants))
check("...and says nothing about it", not bad, str(bad))

print("\n== art the code needs and cannot have stops the app being written")


def _draws(name):
    return ("import ui, art\n\n\nclass A(ui.App):\n    def build(self):\n"
            "        self.ui.add(art.node(\"%s\"))\nA().present()\n" % name)


# THE CODE HAS TO OPEN THE ID, and this is where a model most naturally
# gets it wrong: it declares a real sprite and then draws the name it
# was thinking of. That used to be the shape of the whole block —
# `bird.png = <path>` and `art.node("bird.png")` — and it was right
# until the server started naming the file after the sprite.
#
# THE SPRITE HAS TO BE A REAL ONE, which the fixture this replaces was
# not: `2d/Enemies/flyingCritter.png` is in no index here, so the bake
# produced nothing and "the code opened a name the bake did not make"
# passed for the wrong reason — there was no bake. _SHIP is checked
# against the index above.
a = friend_api._art(_draws("bird.png"), "%s @ 32\n" % _SHIP)
check("a name the code invented is MISSING, whatever it declared",
      a["missing"] == {"bird.png"}, str(a["missing"]))
check("...and the reason says art is named after the SPRITE",
      any("five-character id" in w for w in a["why_missing"]),
      str(a["why_missing"]))
b = friend_api._art(_app("import ui\nscr = ui.UIScreen('a')\n"),
                    "%s @ 32\n" % _SHIP)
check("...but a name the code never uses is only litter", not b["missing"])
c = friend_api._art(_draws(_SHIP_ID), "%s @ 32\n" % _SHIP)
check("the id the manifest produced is not missing",
      not c["missing"] and _SHIP_ID in c["pngs"], str(c["missing"]))
check("...and what comes back is a PNG, not a python file",
      c["pngs"][_SHIP_ID][:8] == b"\x89PNG\r\n\x1a\n")

# AN UPDATE MAY DRAW A PICTURE NO MANIFEST LINE MENTIONS, because last
# round wrote it into the folder. That is the whole difference from the
# assets.py shape, where a short block DELETED art and this check had to
# treat the omission as fatal.
d = friend_api._art(_draws(_SHIP_ID), "", have=(_SHIP_ID,))
check("a picture the app ALREADY has is not missing", not d["missing"],
      str(d["missing"]))
e = friend_api._art(_draws(_SHIP_ID), "")
check("...but one nothing has ever baked still is",
      e["missing"] == {_SHIP_ID}, str(e["missing"]))

print("\n== an animation bakes as ONE filmstrip, tagged, without being asked")
_leader = next(iter(assets.anim_groups()))
_LEADER_ID = assets.art_filename(_leader)
_w, _c = assets.parse_manifest("%s @ 64" % _leader)
check("an animation leader parses", len(_w) == 1, str(_c))
_pngs, _used = assets.bake(_w)
check("...and bakes to one file, under the SPRITE's id",
      list(_pngs) == [_LEADER_ID], "%s vs %s" % (list(_pngs), _LEADER_ID))
check("...with more than one frame", _used[0]["frames"] > 1, str(_used[0]))
_meta = anim.info(_pngs[_LEADER_ID])
check("...and the PNG SAYS SO ITSELF, which is what makes art.node play it",
      bool(_meta) and _meta["frames"] == _used[0]["frames"], str(_meta))

print("\n== a name the model made up must stop the write, not annotate it")
# THE FAILURE THIS IS FROM, end to end: the guidance still described the
# old assets.py, so the model wrote `BG_TILE = <path> @ 64` and code that
# opened "BG_TILE.png". The refusal became a note under "wrote main.py"
# and the app crashed on its first frame.
#
# WHICH GUARD CATCHES IT HAS MOVED, and the protection is the stronger
# for it. It used to be the NAME check: parse_manifest refused
# `BG_TILE` for not being a file name. The left-hand side is ignored
# now — `art_filename` names the sprite after its own id — so there is
# nothing there to refuse, and what catches it instead is the one that
# matters: the code opens a picture NOTHING BAKED. Same outcome, and it
# no longer depends on the model's name being malformed enough to
# notice. A perfectly well-formed `ship.png` is caught identically.
_BAD = 'import art\nself.ui.add(art.node("BG_TILE.png", 10, 20))\n'
_d = friend_api._art(_BAD, "BG_TILE = 2d/Simple Space/ship_A.png @ 64")
check("the picture the code opens counts as MISSING",
      _d["missing"] == {"BG_TILE.png"}, str(_d["missing"]))
check("...and the reason is the id rule, which is the actual mistake",
      any("five-character id" in w for w in _d["why_missing"]),
      str(_d["why_missing"]))
check("...while the sprite it DID declare was baked under its id",
      assets.art_filename("2d/Simple Space/ship_A.png") in _d["pngs"],
      str(list(_d["pngs"])))

# ...and the same name with nothing declaring it at all, which is the
# other half of the same guard.
_e = friend_api._art(_BAD, "")
check("a capitalised name the code opens is caught with no manifest at all",
      "BG_TILE.png" in _e["missing"], str(_e["missing"]))
# A well-formed name the folder already holds is still NOT a complaint,
# or every update would refuse itself.
_f = friend_api._art('art.node("ship.png", 0, 0)', "", have=("ship.png",))
check("...while a picture the folder already has is fine",
      not _f["missing"], str(_f["missing"]))

print("\n== art the folder ALREADY has is not missing art")
# THE THREE-WASTED-TURNS BUG. The client sends one `assets` entry whose
# VALUE is the picture names, one per line — not a file per picture. The
# server iterated the KEYS, so `have` was always empty, every existing
# picture looked invented, and every update spent its retry being told
# "these do not exist" instead of doing what was asked. The log said
# `art missing for explosion1.png - asking again` three times in a row.
_CODE = 'import art\nself.ui.add(art.node("explosion1.png", 10, 20))\n'
_files = {"main.py": _CODE, "assets": "explosion1.png\nship.png"}
_have = tuple(n.strip() for n in _files.get("assets", "").splitlines()
              if n.strip())
check("the art names come out of the `assets` VALUE, not the keys",
      "explosion1.png" in _have, str(_have))
_g = friend_api._art(_CODE, "", have=_have)
check("...so a picture the folder has is NOT reported missing",
      not _g["missing"], str(_g["missing"]))
# ...and the negative, or the check above would pass on a version that
# simply never reports anything.
_h = friend_api._art(_CODE, "", have=())
check("...while one nothing has still is",
      "explosion1.png" in _h["missing"], str(_h["missing"]))

print("\n== a line that is COMMENTED OUT is not art the app draws")
# THE FAILURE THIS IS FROM, end to end. `face_ball` carried one line of
# somebody's own debugging —
#
#     #slime.set_image(art.image("slime_dead.png"))
#
# — against a folder holding `slime_pink_dead.png` and
# `slime_green_dead.png` and no such file as `slime_dead.png`, because
# there never was one. This scan read the file as TEXT, so a dead line
# counted as a picture the app opens: `ok` went False, NOTHING WAS
# WRITTEN, and two requests about a splash-screen button came back
# refused with a lecture about how art files are named. It came right by
# accident, when the corrective round talked the model into deleting the
# comment.
_DEAD = ('import art\n'
         '#slime.set_image(art.image("slime_dead.png"))\n'
         'self.ui.add(art.node("slime_pink.png", 10, 20))\n')
_i = friend_api._art(_DEAD, "", have=("slime_pink.png",))
check("a picture only a COMMENT names is not missing art",
      not _i["missing"], str(_i["missing"]))
# ...and a docstring is the same trap with a wider mouth: this app's own
# notes-to-self live in a triple-quoted block at the top of the file.
_DOC = ('"""notes: slime_dead.png used to be here"""\n'
        'import art\n'
        'self.ui.add(art.node("slime_pink.png", 10, 20))\n')
_j = friend_api._art(_DOC, "", have=("slime_pink.png",))
check("...nor one a docstring mentions", not _j["missing"],
      str(_j["missing"]))
# THE NEGATIVE, or both checks above would pass on a version that has
# stopped looking at the code at all. Same file, same name, one `#` less.
_k = friend_api._art(_DEAD.replace("#slime", "slime"), "",
                     have=("slime_pink.png",))
check("...while the same line UNCOMMENTED still is",
      "slime_dead.png" in _k["missing"], str(_k["missing"]))

# The strip itself: only comments and docstrings come out, every other
# string stays -- a name in a string is the whole question -- and the
# rows do not move, since `_art` reports names a person then goes and
# looks for.
_STRIP = friend_api._code_only(_DEAD)
check("_code_only keeps the live art string",
      'art.node("slime_pink.png"' in _STRIP, _STRIP)
check("...drops the dead one", "slime_dead" not in _STRIP, _STRIP)
check("...and leaves every line where it was",
      len(_STRIP.splitlines()) == len(_DEAD.splitlines()),
      "%d vs %d" % (len(_STRIP.splitlines()), len(_DEAD.splitlines())))
# A file that will not tokenize will not compile either, so `validate`
# has already refused it with the reason that matters. Saying nothing
# about its art beats sending the model to fix names in a file whose
# real fault is a syntax error.
check("code that does not tokenize strips to nothing",
      friend_api._code_only('art.node("ship.png"\nclass (') == "")

print("\n== what the model SENT is kept, not just what came out")
# The dashboard showed the whole 216-line file for a turn that changed
# two lines, because the whole file was all the store held. `code` is
# the RESULT; this is the answer.
_pairs = [("rows = 18", "rows = 36"), ("cols = 24", "cols = 48")]
_txt = friend_api.edits_text(_pairs)
check("edits_text round-trips through the parser",
      friend_api.parse_edits(_txt) == _pairs, _txt)
check("...and is empty for a whole-file answer",
      friend_api.edits_text([]) == "")

# THE MIGRATION IS THE RISKY HALF: it runs against a Railway volume with
# real rows in it, and `CREATE TABLE IF NOT EXISTS` does nothing to a
# table that already exists — so a column added later arrives only
# through the ALTER in setup().
import sqlite3 as _sq                                  # noqa: E402
import tempfile as _tmp                                # noqa: E402
import importlib as _imp                               # noqa: E402
_d = _tmp.mkdtemp()
_old_db = os.environ.get("FRIEND_DB")
os.environ["FRIEND_DB"] = os.path.join(_d, "f.db")
import store as _store                                 # noqa: E402
_imp.reload(_store)
_c = _sq.connect(_store.DB)
_c.execute("CREATE TABLE gen (id INTEGER PRIMARY KEY AUTOINCREMENT,"
           " ts INTEGER NOT NULL, ip TEXT, app TEXT NOT NULL,"
           " request TEXT NOT NULL, parent INTEGER, kind TEXT NOT NULL,"
           " ok INTEGER NOT NULL, why TEXT, code TEXT, files TEXT,"
           " assets TEXT, note TEXT, model TEXT, secs REAL, tokens TEXT)")
_c.execute("INSERT INTO gen (ts,app,request,kind,ok,code,files,tokens,secs)"
           " VALUES (1,'old','written before the column','change',1,'x=1',"
           "'{}','{}',3.0)")
_c.commit(); _c.close()
_store.setup()
check("a database written before the column still opens",
      _store.get(1)["request"] == "written before the column")
check("...and its rows read as having no edits, not as an error",
      _store.get(1)["edits"] is None)
_store.setup()      # every boot after the first hits "duplicate column"
check("...and a second boot is not an error", _store.get(1) is not None)
_rid = _store.add(app="daleks", request="2x as dense", kind="change",
                  ok=True, code="rows = 36\n", files={"main.py": "rows = 36\n"},
                  tokens={"in": 900, "out": 1027, "cache": 7000}, secs=13.0,
                  edits=_txt)
_got = _store.get(_rid)
check("a change stores the blocks it applied", _got["edits"] == _txt)
check("...and the detail carries what a turn COST",
      _got["secs"] == 13.0 and _got["tokens"]["out"] == 1027, str(_got.get("tokens")))
check("...and so does the list the dashboard renders",
      (_store.recent(5, admin=True)[0].get("tokens") or {}).get("out") == 1027)

# ---- WHO ASKED, and it is a TULIP WORLD account ------------------------
#
# friend has required a world sign-in since the gate went in, but that
# gate is CLIENT-SIDE — it reads a pref on the device — so the service
# had no idea who anybody was and the only handle on a person was an IP
# that `prune` blanks after a month.
check("an old row simply has no account on it", _got.get("who") is None)
_r1 = _store.add(app="ball", request="a ball", kind="new", ok=True,
                 ip="10.0.0.1", who="pokey", code="x=1", files={})
_r2 = _store.add(app="ball", request="bouncier", kind="change", ok=True,
                 ip="10.0.0.2", who="pokey", code="x=2", files={})
check("a row records the account that asked",
      _store.get(_r2, admin=True)["who"] == "pokey")
# ADMIN-ONLY, beside the IP. A name on the board is public; what
# somebody asked friend FOR is not, and the public view is a corpus
# anybody can read.
check("...and the PUBLIC view does not carry it",
      "who" not in _store.get(_r2), str(sorted(_store.get(_r2))))
check("...nor the public list", "who" not in _store.recent(5)[0],
      str(sorted(_store.recent(5)[0])))
check("...while the admin list does",
      _store.recent(5, admin=True)[0].get("who") == "pokey")

# THE LINEAGE FOLLOWS THE PERSON, NOT THE ROUTER: the two rows above are
# the same account on two different networks, which used to be two
# separate chains.
check("an update chains to the same account's last one, across networks",
      _store.latest_for("ball", "10.0.0.9", "pokey") == _r2,
      str(_store.latest_for("ball", "10.0.0.9", "pokey")))
check("...and somebody else on the same wire is their own chain",
      _store.latest_for("ball", "10.0.0.9", "someone-else") is None)
check("...while no account at all falls back to the IP, as it always did",
      _store.latest_for("ball", "10.0.0.2") == _r2)
check("the stats count accounts as well as ips",
      _store.stats()["accounts"] >= 1, str(_store.stats()))

# THE TOKEN RESOLVER FAILS ANONYMOUS, NEVER LOUDLY. World being slow or
# down must not take friend down with it — a row logged without a name
# is exactly what every row before this was.
friend_api.WORLD_URL = "http://127.0.0.1:1"      # nothing is listening
friend_api._world_seen.clear()
check("an unresolvable token is anonymous rather than an error",
      friend_api.world_name("whatever") == "")
check("...and an absent one asks nobody", friend_api.world_name("") == "")
if _old_db is None:
    os.environ.pop("FRIEND_DB", None)
else:
    os.environ["FRIEND_DB"] = _old_db
_imp.reload(_store)

print("\n== the guidance describes the format the server ACCEPTS")
# The system prompt and this block are concatenated into one system
# text, and they disagreed: prompt.py says "THERE IS NO assets module"
# while the art guidance still showed `SHIP = ... ` and `import assets`.
# The model followed the later of the two, which is this one.
check("the art guidance shows a FILE name on the left",
      "ship.png =" in assets.GUIDANCE, "")
check("...and does not teach the assets.py that no longer exists",
      "import assets" not in assets.GUIDANCE
      and "assets.SHIP" not in assets.GUIDANCE)
# Every example name in the block has to be one parse_manifest accepts,
# or the guidance is teaching a refusal.
import re as _re                                      # noqa: E402
# MANIFEST-SHAPED LINES ONLY — a left side, and a right side that is a
# bare art path. Deliberately NOT keyed on the left side looking legal,
# which would skip exactly the `SHIP = ...` this exists to catch; the
# code examples further down (`sp = art.node(...)`) do not end in a
# path, so they fall out on the right side instead.
#
# The PATH may contain spaces ("2d/Simple Space/ship_A.png"), so the
# right side is `.+` and not `\S+` — which is how this first extracted
# nothing at all and passed by finding no examples to object to.
_ex = _re.findall(r"^\s{4}(\S+)\s*=\s*.+\.png\s*(?:@\s*\d+\s*)?$",
                  assets.GUIDANCE, _re.M)
check("every example name in it is one the parser accepts", _ex and
      all(assets._NAME.match(n) for n in _ex), str(_ex))
# ...and it must say to scale on the device rather than ask twice: two
# bakes of one path is two downloads and two images to do what one
# attribute does.
check("...and it says to scale on the device rather than re-bake",
      "scale" in assets.GUIDANCE)

print("\n== a long file is CHANGED, not reprinted")
# WHY THIS EXISTS: output is ~76% of this service's bill, and a one-line
# change to a 379-line app was costing a full rewrite — measured three
# failures in one day at ~15,500 output tokens each, both the first call
# and the corrective retry running into the token ceiling, 110-134
# seconds apiece, and the person told the answer was empty.
_BASE = ("import ui\n"
         "class Trippy(ui.App):\n"
         "    def build(self):\n"
         "        self.speed = 2.0\n"
         "    def frame(self):\n"
         "        return True\n"
         "Trippy().present()\n")
_ANSWER = ("Faster circles.\n\n```edits\n"
           "<<<<<<< SEARCH\n        self.speed = 2.0\n"
           "=======\n        self.speed = 3.0\n>>>>>>> REPLACE\n```\n")
_e = friend_api.parse_edits(_ANSWER)
check("SEARCH/REPLACE blocks parse", len(_e) == 1, str(_e))
_new, _why = friend_api.apply_edits(_BASE, _e)
check("...and apply", "self.speed = 3.0" in _new and not _why, _why or _new)
check("...changing only that line",
      _new.count("\n") == _BASE.count("\n"), _new)

# EXACT AND UNIQUE, both directions. A silently mis-applied edit is a
# corrupt app that still compiles, which is far worse than a failed one.
_miss = friend_api.apply_edits(_BASE, [("self.speed = 9.9", "x")])[1]
check("a SEARCH that matches nothing is refused", "does not match" in _miss,
      _miss)
_dup = friend_api.apply_edits("a = 1\na = 1\n", [("a = 1", "a = 2")])[1]
check("...and one that matches twice is refused, by count",
      "matches 2 places" in _dup, _dup)
check("an empty answer is not an empty edit",
      "no edits" in friend_api.apply_edits(_BASE, [])[1])
# A deletion is an empty REPLACE — it must parse, not be dropped.
_del = friend_api.parse_edits(
    "<<<<<<< SEARCH\n    self.speed = 2.0\n=======\n>>>>>>> REPLACE")
check("a deletion (empty REPLACE) parses", _del == [("    self.speed = 2.0",
                                                     "")], str(_del))

# resolve_answer is the routing: a whole file always wins, edits are
# only consulted when there is no code block.
_c, _m, _n, _w = friend_api.resolve_answer(_ANSWER, _BASE, True)
check("an edits answer resolves to the WHOLE post-edit file",
      "self.speed = 3.0" in _c and not _w, _w or _c[:80])
_whole = "```python\nimport ui\nscr = ui.UIScreen('x')\n```"
_c2 = friend_api.resolve_answer(_whole, _BASE, True)[0]
check("...but a whole file still wins when one is sent",
      "UIScreen" in _c2 and "speed" not in _c2, _c2)
_c3, _, _, _w3 = friend_api.resolve_answer(
    "<<<<<<< SEARCH\nnope\n=======\nx\n>>>>>>> REPLACE", _BASE, True)
check("...and a bad edit yields a complaint, not silent code",
      not _c3 and "does not match" in _w3, _w3)
check("edits are not parsed at all when they were not asked for",
      friend_api.resolve_answer(_ANSWER, _BASE, False)[0] == "")

check("the threshold is a LINE count, not a guess",
      friend_api.EDIT_MIN_LINES > 0 and
      friend_api.MAX_TOKENS >= 16000, "%s / %s"
      % (friend_api.EDIT_MIN_LINES, friend_api.MAX_TOKENS))
# The prompt has to actually describe the format the parser accepts —
# the two drifting apart is the whole failure mode of a hand-written
# protocol. Round-trip the block out of the guidance itself.
import prompt as _prompt                               # noqa: E402
check("the protocol text the model is given parses with our own parser",
      len(friend_api.parse_edits(_prompt.EDIT_PROTOCOL)) == 1,
      str(friend_api.parse_edits(_prompt.EDIT_PROTOCOL)))
check("...and the request asks for it only when told to",
      "SEARCH" in _prompt.frame_request("x", "a", {"main.py": _BASE},
                                        edits=True)
      and "SEARCH" not in _prompt.frame_request("x", "a",
                                                {"main.py": _BASE}))

# NOTHING IS CUT. This loop used to slice every file at 24000 -- a
# number that is reference.MAX_READ_CHARS, the cap on the model READING
# DOCS through a tool, copied onto files that are sent once. main.py cut
# is an app handed back short (MAX_FILE_CHARS' own comment); a companion
# cut is a library with no end, so the model calls an API whose second
# half it never saw. What bounds a request is a REFUSAL naming a number.
_LONG = "import ui\n" + "".join("Z%04d = %d\n" % (i, i) for i in range(4000))
check("a main.py past 24k characters is shown WHOLE, never cut",
      len(_LONG) > 24000
      and _LONG.rstrip()[-12:] in _prompt.frame_request("x", "a",
                                                        {"main.py": _LONG}),
      "%d chars" % len(_LONG))
check("...and so is a COMPANION, which is a library, not a doc read",
      "Z3999" in _prompt.frame_request("x", "a", {"main.py": _BASE,
                                                  "big.py": _LONG}))
check("...with reference.py's own read cap left exactly where it was",
      reference.MAX_READ_CHARS == 24000, str(reference.MAX_READ_CHARS))


def _refused(files):
    """-> the refusal's detail, or "" if the folder is allowed."""
    try:
        friend_api.check_files(files)
    except Exception as exc:                       # HTTPException
        return getattr(exc, "detail", str(exc))
    return ""


# THE FOLDER HAS A TOTAL, which is the bound that was actually missing:
# eight files each under the per-file cap is still 800k chars, about the
# whole context. "Split the app into more files" is what the per-file
# refusal tells somebody to do, so it cannot be the only check.
_over = _refused({"main.py": "x" * 80000, "big.py": "y" * 80000})
check("a folder over the total is REFUSED, not quietly cut", _over, "allowed")
check("...naming both numbers, which is the part somebody can act on",
      "160000" in _over and "150000" in _over, _over)
check("...while a folder inside it goes through",
      _refused({"main.py": _BASE, "beats.py": "z" * 60000}) == "",
      _refused({"main.py": _BASE, "beats.py": "z" * 60000}))
check("...and one big file is still refused on its own account",
      "split the app" in _refused({"main.py": "x" * 120000}),
      _refused({"main.py": "x" * 120000}))

print("\n== a companion module in the folder is SEEN and CALLABLE")
# "music is in beats.py" with beats.py never sent had the model writing
# its own drum machine from scratch, and `import beats` would have been
# refused as a missing library anyway. Three locks, tested together:
# the module is shown, the model is told what it is, and the validator
# lets main.py import it.
_both = {"main.py": _BASE, "beats.py": '"""a beat"""\nimport synth\n'}
_fr = _prompt.frame_request("use the beats", "drumtown", _both)
check("both files are shown to the model",
      '<file name="main.py">' in _fr and '<file name="beats.py">' in _fr,
      _fr[:200])
check("...and named as a companion, importable by bare name",
      "COMPANION MODULE" in _fr and "import beats" in _fr)
check("...which main.py alone never mentions",
      "COMPANION" not in _prompt.frame_request("x", "a",
                                               {"main.py": _BASE}))
_fr2 = _prompt.frame_request("make an animation", "drumtown",
                             {"beats.py": '"""a beat"""\n'})
check("a folder with modules and NO main.py is a new app built "
      "around them",
      "NEW app" in _fr2 and "around them" in _fr2
      and "Modify" not in _fr2, _fr2[:200])
check("folder_modules reads the .py names and nothing else",
      friend_api.folder_modules({"beats.py": "", "main.py": "",
                                 "assets": "ship.png"})
      == {"beats", "main"})
_uses = ("import ui\nimport beats\n\n\nclass X(ui.App):\n"
         "    def build(self):\n        beats.start()\n\n\nX().present()\n")
ok, why = friend_api.validate(_uses,
                              friend_api.folder_modules(_both))
check("main.py importing the companion validates", ok, why)
ok, why = friend_api.validate(_uses, friend_api.folder_modules(None))
check("...and is still refused when no such file was sent",
      not ok and "beats" in why, why)

print("\n== a picture nothing draws is a LEFTOVER, not a request")
# Generation 671: an app whose smiley PNGs had been swapped for real
# emoji still held the PNGs, and the one USE-THESE block told the model
# "if the request mentions pictures at all it means these ones" — so
# "more variety in the emojis" swapped the files back in. The listing
# splits on the CODE now: what it draws keeps USE THESE, what it does
# not gets a block saying leave them alone.
_drawn = _BASE.replace("self.speed = 2.0",
                       'self.ship = art.node("A6LFU.png", 0, 0)')
_fr3 = _prompt.frame_request("more variety", "invaders",
                             {"main.py": _drawn,
                              "assets": "A6LFU.png\nZ35B6.png"})
_use_blk = _fr3.split("ALREADY HAS THESE PICTURES")[-1] \
               .split("NOTHING IN THE CODE")[0]
check("art the code draws stays under USE THESE",
      "USE THESE" in _fr3 and "A6LFU.png" in _use_blk
      and "Z35B6.png" not in _use_blk, _fr3[-900:])
check("...and art nothing draws is named a leftover",
      "NOTHING IN THE CODE DRAWS THEM" in _fr3
      and "Z35B6.png" in _fr3.split("NOTHING IN THE CODE")[1],
      _fr3[-900:])
check("...which the one-block framing never said",
      "leftovers" in _fr3)
_fr4 = _prompt.frame_request("make the pizza bounce", "pizza",
                             {"assets": "PBHC4.png"})
check("a fresh folder's art is still USE THESE whole — nothing there "
      "can be a leftover",
      "USE THESE" in _fr4 and "NOTHING IN THE CODE" not in _fr4,
      _fr4[-400:])

print("\n== what the server says back is DRAWN ON A TULIP")
# EVERY `detail=` here lands in friend's transcript, which is a
# TEXTGRID in a mono face — and the mono faces carry Latin-1 and no
# more. An em dash is therefore a '?' on the glass, so the message
# "That is too long — one or two sentences" reached somebody as
# "too long ? one or two sentences", which reads like a broken font in
# the middle of a sentence they did not write.
#
# tulip2's own `make lint` already refuses a non-Latin-1 character in a
# string for exactly this reason. The server is not linted by it, and
# its strings are drawn on the same glass, so the rule is enforced
# here instead.
import re                                            # noqa: E402
_msgs = []
for _name in ("friend_api", "world_api", "asset_api"):
    try:
        with open(os.path.join(REPO, "server", _name + ".py")) as _f:
            _src = _f.read()
    except OSError:
        continue
    for _m in re.finditer(r'detail=\(?\s*("(?:[^"\\]|\\.)*")', _src):
        _msgs.append((_name, _m.group(1)))
check("there are messages to check at all", len(_msgs) > 5, str(len(_msgs)))
_out = [(n, m) for n, m in _msgs if any(ord(c) > 255 for c in m)]
check("every message the client draws is Latin-1", not _out, str(_out))

print("\n== a REPAIR is not a sentence, and is not capped like one")
# The traceback rides inside `request` (which is what makes an older
# client work), so measuring it against "one or two sentences" rejected
# the one request that most needs to get through. Reported from a Tulip:
# `fix` at the prompt answered "That is too long".
check("a repair is allowed more room than a sentence",
      friend_api.MAX_REPAIR_CHARS > friend_api.MAX_REQUEST_CHARS,
      "%s vs %s" % (friend_api.MAX_REPAIR_CHARS,
                    friend_api.MAX_REQUEST_CHARS))
# ...and it has to clear what the CLIENT will actually send: friend caps
# its traceback at 2000 characters and wraps a sentence round it.
check("...and enough of it for the traceback the client sends",
      friend_api.MAX_REPAIR_CHARS >= 2000 + 200,
      str(friend_api.MAX_REPAIR_CHARS))

def _c(body):
    return _ex.replace("    int ph = p[P_PHASE];", body
                       + "\n    int ph = p[P_PHASE];")


print("\n== C in an app, and the exclusive apps it turns down")
_cg = friend_api.c_guidance()
_ex = max(re.findall(r"```python\n(.*?)```", _cg, re.S), key=len, default="")
check("the C guidance reaches the prompt", "CANNOT:" in _cg and _ex)
check("...and its example is an app this server would send",
      friend_api.validate(_ex)[0], friend_api.validate(_ex)[1])
for _bad, _say in (("while (1) { break; }", "`break`"),
                   ("float x;", "`float`"),
                   ("static int line[N * 2];", "one number"),
                   ("static int n = 3;", "initialises")):
    check("C the Tulip would refuse is sent back: %s" % _bad,
          _say in friend_api.validate(_c("    " + _bad))[1],
          friend_api.validate(_c("    " + _bad)))
check("...but not in a comment, an index or an ordinary app",
      friend_api.validate(_c("    // break, float\n    int q = p[4 * 2];"))[0]
      and friend_api.bad_c('import ui\nX = "int f() { break; }"') == "")
check("a CANNOT answer is a refusal, in the characters a Tulip draws",
      friend_api.declined("CANNOT: I can\u2019t make\nexclusive apps \u2014 sorry")
      == "I can't make exclusive apps - sorry")
check("an answer with code in it is not one",
      friend_api.declined("CANNOT: x\n```python\nimport ui\n```") == ""
      and friend_api.declined("import ui  # CANNOT: x") == ""
      and friend_api.declined("") == "")

print()
if bad:
    sys.exit("FAILED: %d\n  %s" % (len(bad), "\n  ".join(bad)))
print("all good")
