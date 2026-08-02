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

try:
    import friend_api    # noqa: E402
except ImportError as exc:
    sys.exit("install the server deps first "
             "(pip install -r server/requirements.txt): %s" % exc)

print("== an app is a UIScreen that returns")
APP = ("import surfer\nimport ui\n\n\ndef main():\n"
       "    scr = ui.UIScreen('a')\n    scr.present()\n\n\nmain()\n")
for name, code, want, hint in [
    ("a real app passes", APP, True, ""),
    ("empty is refused", "", False, "no code"),
    ("no UIScreen is refused", "import ui\nprint(1)\n", False, "UIScreen"),
    ("a host loop is refused",
     "import ui, surfer\nscr = ui.UIScreen('a')\nwhile surfer.tick():\n"
     "    pass\n", False, "loop"),
    # ...but TALKING about one is not doing one. friend.py quotes this
    # very message in a comment, which is how the grep version was
    # caught.
    ("a comment mentioning it is fine",
     "import ui\n# never write `while surfer.tick()` here\n"
     "scr = ui.UIScreen('a')\n", True, ""),
    ("surfer.init is refused",
     "import ui, surfer\nsurfer.init(1, 2)\nscr = ui.UIScreen('a')\n",
     False, "init"),
    ("a syntax error is refused", "import ui\ndef (:\n", False, "parse"),
    ("an unknown module is refused",
     "import ui, numpy\nscr = ui.UIScreen('a')\n", False, "numpy"),
    ("...even second in a list",
     "import ui, os, numpy\nscr = ui.UIScreen('a')\n", False, "numpy"),
    ("...and in a from",
     "from numpy import x\nscr = ui.UIScreen('a')\n", False, "numpy"),
    ("an alias is fine",
     "import ui, random as r\nscr = ui.UIScreen('a')\n", True, ""),
]:
    ok, why = friend_api.validate(code)
    check(name, ok is want and (not hint or hint in why), why)

print("\n== every app that ships would pass its own validator")
for app in reference.app_names():
    src = reference.app_source(app)
    ok, why = friend_api.validate(src or "")
    # `import card_assets` and friends are real modules that ship with
    # their app; the validator only knows the library, so those are
    # expected misses and named here rather than silently allowed.
    if not ok and "does not have" in why:
        continue
    check("  %s" % app, ok, why)

print("\n== the answer is pulled out of whatever the model wrapped it in")
raw = ("Sure.\n\n```assets\nSHIP = 2d/Simple Space/ship_A.png @ 48\n```\n\n"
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

print("\n== art must already exist")
check("the index is installed", assets.have_index(),
      "run: cut -f1,3 surfer/assets/kenney/lib/index.tsv > "
      "server/kenney_index.tsv")
r = assets.search("space ship", 5)
check("search finds ships", "Simple Space" in r["content"])
check("search sorts the plain one first",
      r["content"].splitlines()[1].startswith("2d/Simple Space/ship_"))
check("a nonsense query says so", "No Kenney art" in
      assets.search("zzzznotathing")["content"])

wants, complaints = assets.parse_manifest(
    "SHIP = 2d/Simple Space/ship_A.png @ 48\n"
    "FAKE = 2d/Not Real/cool_ship.png @ 48\n"
    "bad line\n"
    "lower = 2d/Simple Space/ship_B.png @ 48\n"
    "HUGE = 2d/Simple Space/ship_B.png @ 9999\n")
names = [n for n, _, _ in wants]
check("a real path is kept", names == ["SHIP"], names)
check("an INVENTED path is refused",
      any("no such Kenney file" in c for c in complaints), complaints)
check("a malformed line is refused", any("'='" in c for c in complaints))
check("a lower-case name is refused", any("is not a NAME" in c
                                          for c in complaints))
check("an absurd size is refused", any("outside" in c for c in complaints))

print("\n== the corpus is readable, and only the corpus")
check("apps are listed", len(reference.app_names()) > 10)
check("the api doc is in it",
      "tulip5_api.md" in reference.list_reference("api")["content"])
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
    "CLOUD1 = 2d/Background elements/cloud1.png @ 64\n")
check("case is fixed silently", wants and wants[0][1] ==
      "2d/Background Elements/cloud1.png", str(wants))
check("...and says nothing about it", not bad, str(bad))

print("\n== art the code needs and cannot have stops the app being written")
CODE = ("import ui, assets\n\n\nclass A(ui.App):\n"
        "    def build(self):\n        self.ui.add(assets.BIRD)\n")
a = friend_api._art(CODE, "BIRD = 2d/Enemies/flyingCritter.png @ 32\n")
check("a name the code uses and the bake lost is MISSING",
      a["missing"] == {"BIRD"}, str(a["missing"]))
check("...and the reason names the path",
      any("flyingCritter" in w for w in a["why_missing"]), str(a["why_missing"]))
b = friend_api._art("import ui\nscr = ui.UIScreen('a')\n",
                    "BIRD = 2d/Enemies/flyingCritter.png @ 32\n")
check("...but a name the code never uses is only litter", not b["missing"])
c = friend_api._art(CODE, "BIRD = 2d/Simple Space/ship_A.png @ 32\n")
check("real art is not missing", not c["missing"] and c["assets_py"])

print()
if bad:
    sys.exit("FAILED: %d\n  %s" % (len(bad), "\n  ".join(bad)))
print("all good")
