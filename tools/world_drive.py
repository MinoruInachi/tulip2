"""Drives python/worldnet.py against a real world_api — MicroPython side.

Run by tools/test_world.py, which starts the service and hands us a port.
This half is MicroPython on purpose: `worldnet` is built on `net.py`, and
net.py's whole point is that it is non-blocking, so the only honest test
of it is one that pumps `net.poll()` from a loop the way tulip.py's tick
does. Running the client under CPython would test a different module.

The tar half needs no server at all and is checked here anyway, because
it is the same code the device runs and because `_member_ok` is the one
function in this repo where being wrong means writing a stranger's file
outside the folder somebody chose.
"""
import os
import sys

import net
import prefs
import worldnet

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8079
worldnet.SERVER = "http://127.0.0.1:%d" % PORT

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-52s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


def wait(r, secs=30):
    """Pump net.poll() the way the host's tick does, until it lands."""
    import time
    end = time.time() + secs
    while not r.done() and time.time() < end:
        net.poll()
        time.sleep(0.01)
    net.poll()
    return r


# prefs writes to the user directory; this test must not touch a real
# settings file, so it keeps its own and puts the original back.
_saved = (prefs.get("world_token", ""), prefs.get("world_name", ""))


def restore():
    prefs.set("world_token", _saved[0])
    prefs.set("world_name", _saved[1])


# ---- the parts that need no server ------------------------------------

check("safe_name strips a traversal",
      worldnet.safe_name("../../etc/passwd") == "etcpasswd",
      worldnet.safe_name("../../etc/passwd"))
check("safe_name survives a name that is all dots",
      worldnet.safe_name("...") == "untitled", worldnet.safe_name("..."))
check("_q encodes UTF-8 as bytes, not codepoints",
      worldnet._q("caf\u00e9") == "caf%C3%A9", worldnet._q("caf\u00e9"))
check("_q leaves the safe set alone",
      worldnet._q("a-b_c.d~e") == "a-b_c.d~e")

# the zip-slip guard, from every angle somebody would try
for bad in ("../x", "/etc/passwd", "a/../../x", "C:/x", "..", "a/../.."):
    check("untar refuses %-14s" % bad, not worldnet._member_ok(bad))
for good in ("a", "a/b", "a/./b", "a/b/../c"):
    check("untar allows  %-14s" % good, worldnet._member_ok(good))

# a real tar round trip on disk
try:
    os.mkdir("wt_src")
    os.mkdir("wt_src/sub")
except OSError:
    pass
with open("wt_src/one.txt", "wb") as f:
    f.write(b"first file")
with open("wt_src/sub/two.bin", "wb") as f:
    f.write(bytes(range(256)))

blob = worldnet.tar_dir("wt_src")
check("a tar is a whole number of 512-byte blocks",
      len(blob) % 512 == 0, str(len(blob)))

# EXPAND INTO A DESTINATION NAMED AFTER THE ARCHIVE, because that is the
# only thing save() ever does — and it is the case this test used to
# miss. It untarred `wt_src` into `wt_out` and asserted
# `wt_out/wt_src/...`, where two different names make a doubled prefix
# look like ordinary nesting. In the real one they are the SAME name, so
# a download of `trippy` landed at `trippy/trippy/main.py`, ui.app_folder
# found no `trippy/main.py`, and run("trippy") silently started nothing.
# save() expands under a destination named after the ITEM, and the item
# is the folder, so dest's last segment is the archive's own root. That
# is the shape to reproduce — hence a parent directory rather than a
# differently-named sibling.
worldnet._mkdirs("wt_dl")
n = worldnet.untar(blob, "wt_dl/wt_src")
check("...and it expands to the same file count", n == 2, str(n))
with open("wt_dl/wt_src/sub/two.bin", "rb") as f:
    back = f.read()
check("...with the bytes intact through tar and back",
      back == bytes(range(256)), "%d bytes" % len(back))
check("...NOT nested under its own name again",
      not worldnet._exists("wt_dl/wt_src/wt_src"),
      "wt_dl/wt_src/wt_src exists")

# a foreign archive whose root is NOT the destination keeps its root:
# stripping is about our own doubled prefix, not about flattening
n2 = worldnet.untar(blob, "wt_other")
check("a root that is not the destination is kept",
      worldnet._exists("wt_other/wt_src/sub/two.bin"), str(n2))

# AN UPLOAD NAMED DIFFERENTLY FROM ITS FOLDER, the strip's blind spot:
# untar compares the archive's root against the DESTINATION, and save()
# names the destination after the ITEM — so a tar rooted at the folder's
# own basename only lines up while the two names agree. `_payload` roots
# the archive at the shown name for exactly this; rooted at the basename,
# `towers` uploaded as "WIP tower defense" came back as
# `WIP tower defense/towers/main.py`, the dead-app nesting again.
data2, kind2, shown2, _icon2 = worldnet._payload("wt_src",
                                                 name="WIP tower defense")
check("a renamed upload is still a folder", kind2 == "folder", kind2)
dest2 = "wt_dl2/" + worldnet.safe_name(shown2)
worldnet._mkdirs("wt_dl2")
n3 = worldnet.untar(data2, dest2)
check("a renamed upload expands to the same file count", n3 == 2, str(n3))
check("...flat, with its files at the top",
      worldnet._exists(dest2 + "/one.txt")
      and worldnet._exists(dest2 + "/sub/two.bin"))
check("...NOT nested under the folder's old basename",
      not worldnet._exists(dest2 + "/wt_src"),
      dest2 + "/wt_src exists")

# a hostile archive: a member that climbs out
evil = bytearray()
evil += worldnet._header("ok.txt", 4)
evil += b"good" + bytes(508)
hdr = bytearray(worldnet._header("x.txt", 4))
hdr[0:100] = (b"../../escaped.txt" + bytes(83))
hdr[148:156] = b"        "
hdr[148:156] = worldnet._octal_chksum(hdr)
evil += bytes(hdr) + b"evil" + bytes(508)
evil += bytes(1024)
n = worldnet.untar(bytes(evil), "wt_evil")
check("a climbing member is SKIPPED, the rest still land", n == 1, str(n))
check("...and nothing was written where it aimed",
      not worldnet._exists("escaped.txt")
      and not worldnet._exists("../escaped.txt"))

# ---- against the live service -----------------------------------------

r = wait(worldnet.register("driver", "a-good-password", "d@example.com"))
check("register lands", r.ok, worldnet.why(r) if not r.ok else "")
check("...and the token went into prefs", bool(worldnet.token()))
check("...and the name came back", worldnet.whoami() == "driver",
      worldnet.whoami())

BLOB = bytes(range(256)) * 40
with open("wt_upload.bin", "wb") as f:
    f.write(BLOB)
r = wait(worldnet.upload("wt_upload.bin", "a description with a caf\u00e9"))
check("upload a file", r.ok, worldnet.why(r) if not r.ok else "")
item_id = worldnet._json(r)["id"] if r.ok else 0

r = wait(worldnet.item(item_id))
check("the description survived unicode round trip",
      r.ok and worldnet._json(r)["item"]["descr"] == "a description with a caf\u00e9",
      worldnet._json(r)["item"]["descr"] if r.ok else "")

# A DOWNLOAD IS A TEMP FILE ON DISK, NOT `r.data`, AND EACH SAVE
# CONSUMES ONE.
#
# `fetch` streams to `r.into` (net.py's `into=`, for the P4 that pulled
# 9 MB of chunks and then could not make one allocation to join them),
# so on success `r.data` is None — and this block asserted on `r.data`
# and then formatted `len(r.data)` into its own detail string, which
# made it a TypeError on the passing path rather than a failure on the
# failing one. Everything below it, the whole folder-and-icon half of
# this file, had therefore not run since streaming landed.
#
# The re-fetches are the other half of the same fact: `save` RENAMES the
# temp away, so one download answers exactly one save and reusing it
# renames a file that is not there any more.
def _slurp(path):
    with open(path, "rb") as f:
        return f.read()


# A DOWNLOAD THAT FAILED LEAVES NO TORSO — on the socket path as much
# as on the web one, and it did not: `_fail` cleaned up a torn
# connection, but a 404 is a COMPLETE exchange, so the server's error
# page was written to the caller's path and left there. `save` would
# then rename it into place and hand somebody an "app" that is a page
# of HTML saying Not Found.
_r404 = wait(worldnet.fetch(999999))
check("a download that 404s leaves no half-written file",
      not _r404.ok and not worldnet._exists("./.wdl.part"),
      "ok=%s" % _r404.ok)

r = wait(worldnet.fetch(item_id))
check("download the bytes back", r.ok and _slurp(r.into) == BLOB,
      worldnet.why(r) if not r.ok else "wrong bytes")
ok, msg = worldnet.save(r, "wt_saved.bin")
check("save writes it to disk", ok and worldnet._exists("wt_saved.bin"), msg)
check("...with the bytes it downloaded", _slurp("wt_saved.bin") == BLOB)
ok, msg = worldnet.save(wait(worldnet.fetch(item_id)), "wt_saved.bin")
check("...and REFUSES to clobber without replace=", not ok, msg)
ok, msg = worldnet.save(wait(worldnet.fetch(item_id)), "wt_saved.bin",
                        replace=True)
check("...and replaces when told to", ok, msg)

# A FOLDER'S ICON RIDES WITH IT, and nobody is asked for one. The whole
# point is that this is the app's OWN picture, so the test puts one where
# an app keeps it — `<folder>/icon.png` — and never mentions it again.
#
# It has to WAIT ON THE CALLBACK rather than on the request. `upload()`
# hands back the tar's request, and the icon is a second one started from
# its `done`; `wait()` returns the moment the first lands, which is
# before the icon exists. The callback is the thing that now means "all
# of it arrived", which is exactly why the app refreshes from there.
with open("wt_src/icon.png", "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)


def wait_done(start, secs=30):
    import time
    landed = []
    start(lambda r: landed.append(r))
    end = time.time() + secs
    while not landed and time.time() < end:
        net.poll()
        time.sleep(0.01)
    return landed[0] if landed else None


# a folder, end to end through the server
r = wait_done(lambda cb: worldnet.upload("wt_src", "a folder", done=cb))
check("upload a folder as a tar", r is not None and r.ok,
      worldnet.why(r) if r is not None else "never landed")

folder_id = worldnet._json(r)["id"] if r is not None and r.ok else 0

# A SPACED NAME NEVER LEAVES THE MACHINE: worldnet mirrors the server's
# refusal (bad_name) so the folder is not tarred and shipped to be
# bounced by a query-string check — and the answer is SHAPED like a
# landed response, so why() and every caller's r.ok read it unchanged.
r = wait_done(lambda cb: worldnet.upload("wt_src", "spaced",
                                         name="wt src", done=cb))
check("a spaced name is refused on THIS machine, before the wire",
      r is not None and not r.ok and "spaces" in worldnet.why(r),
      worldnet.why(r) if r is not None else "never landed")

r = wait(worldnet.item(folder_id))
check("...and its icon.png went with it, unasked",
      r.ok and worldnet._json(r)["item"]["icon"] is True,
      str(worldnet._json(r).get("item", {}).get("icon")) if r.ok else "")

r = wait(worldnet.icons([folder_id, item_id]))
got = (worldnet._json(r) or {}).get("icons") or {}
check("...and comes back in the batch the board draws from",
      r.ok and str(folder_id) in got, str(sorted(got)))
check("...while a plain FILE has none, and is simply absent",
      str(item_id) not in got, str(sorted(got)))
r = wait(worldnet.item(folder_id))
check("...and the server calls it a folder",
      r.ok and worldnet._json(r)["item"]["kind"] == "folder")
r = wait(worldnet.fetch(folder_id))
ok, msg = worldnet.save(r, "wt_back", kind="folder")
check("...and it expands on the way back", ok, msg)
with open("wt_back/wt_src/one.txt", "rb") as f:
    check("...with a file inside it intact", f.read() == b"first file")

# ---- AN APP GOES UP TAGGED, WITH A PICTURE OF ITSELF -------------------
#
# The PROTOCOL half only. Deciding a folder is an app and photographing
# it means RUNNING it, which needs a screen and a frame loop — this
# process has neither by design (it is worldnet on its own), so the
# findings are handed in as an argument and the picture here is
# synthetic. `tools/world_app_drive.py` is where a real app is really
# run and really shot.
#
# THREE BODIES, ONE AFTER ANOTHER, AND THE CALLER'S `done` LAST. That
# chain is the thing worth asserting: the tar, then icon.png, then the
# shot, each its own request so neither end ever holds two — and the
# callback meaning "all of it arrived", because the app refreshes its
# board from there and a row that appears before its picture is a row
# with no picture until the next refresh.
SHOT = b"\x89PNG\r\n\x1a\n" + b"pretend a screenshot" * 8
r = wait_done(lambda cb: worldnet.upload("wt_src", "an app", name="wt_app",
                                         is_app=True, shot=SHOT, done=cb))
check("upload a folder AS AN APP", r is not None and r.ok,
      worldnet.why(r) if r is not None else "never landed")
app_id = worldnet._json(r)["id"] if r is not None and r.ok else 0

r = wait(worldnet.item(app_id))
it = worldnet._json(r).get("item", {}) if r.ok else {}
check("...and the board says it is an app", it.get("app") is True, str(it))
check("...and that it has a picture", it.get("shot") is True, str(it))
check("...and its icon.png rode along in the same chain",
      it.get("icon") is True, str(it))

r = wait(worldnet.shot(app_id))
check("...and the picture comes back byte for byte",
      r.ok and r.data == SHOT,
      worldnet.why(r) if not r.ok else "%d bytes" % len(r.data or b""))

# THE OLD SPELLING STILL MEANS "NOT AN APP". `upload(path, descr)` is
# what the prompt did before any of this and what an older caller does
# today, so it must not start tagging things by accident.
r = wait_done(lambda cb: worldnet.upload("wt_src", "plain", name="wt_plain",
                                         done=cb))
r = wait(worldnet.item(worldnet._json(r)["id"]))
check("an upload that did not look is not an app",
      worldnet._json(r)["item"]["app"] is False)

# A PICTURE THAT IS NOT A PNG NEVER LEAVES THE MACHINE. Both ends check
# the magic; this one saves a round trip and, more to the point, stops
# a 400 from the shot request being the thing that reports it.
r = wait_done(lambda cb: worldnet.upload("wt_src", "bad shot", name="wt_bad",
                                         is_app=True, shot=b"GIF89a nope",
                                         done=cb))
r = wait(worldnet.item(worldnet._json(r)["id"]))
check("...and a non-PNG picture is dropped at home, upload unharmed",
      r.ok and worldnet._json(r)["item"]["app"] is True
      and worldnet._json(r)["item"]["shot"] is False)

# ---- ABOUT: the public half of an account -----------------------------
r = wait(worldnet.set_about("i make drum machines\nand tiny games"))
check("about saves", r.ok, worldnet.why(r) if not r.ok else "")
r = wait(worldnet.me())
check("...and my own account hands it back",
      r.ok and worldnet._json(r).get("about", "").startswith("i make"),
      str(worldnet._json(r)))
check("...with my e-mail, which is mine to see",
      "email" in (worldnet._json(r) or {}))

r = wait(worldnet.person("driver"))
who = (worldnet._json(r) or {}).get("person") or {}
check("looking somebody up works signed in or out", r.ok, worldnet.why(r))
check("...and carries the blurb, newlines and all",
      who.get("about") == "i make drum machines\nand tiny games", str(who))
check("...AND NO E-MAIL", "email" not in who, str(sorted(who)))
r = wait(worldnet.person("nobody-at-all"))
check("...and an unknown name is not ok rather than empty", not r.ok)
# CLIENT-SIDE CAP, so 3 KB of typing does not become a round trip that
# fails: worldnet slices to MAX_ABOUT, which is the server's own number.
r = wait(worldnet.set_about("y" * (worldnet.MAX_ABOUT + 500)))
check("an over-long about is cut at home, not refused abroad", r.ok,
      worldnet.why(r))
r = wait(worldnet.person("driver"))
check("...to exactly the ceiling",
      len(worldnet._json(r)["person"]["about"]) == worldnet.MAX_ABOUT,
      str(len(worldnet._json(r)["person"]["about"])))
wait(worldnet.set_about("i make drum machines"))

# chat
r = wait(worldnet.say("hello from the driver"))
check("say a thing", r.ok, worldnet.why(r) if not r.ok else "")
r = wait(worldnet.chat())
check("...and it comes back with a name on it",
      r.ok and worldnet._json(r)["messages"][-1]["who"] == "driver"
      and worldnet._json(r)["messages"][-1]["text"] == "hello from the driver")
last = worldnet._json(r)["last"] if r.ok else 0
r = wait(worldnet.chat(since=last))
check("since= gives an empty list in a quiet room",
      r.ok and worldnet._json(r)["messages"] == [])

# ---- the kv drawer -----------------------------------------------------
# The game-facing halves live on ui.App (`self.ui.kv_set`), which only
# adds the app name; the contract worth driving from real MicroPython is
# HERE — the callbacks, the fast-fail paths, and a dict surviving the
# round trip through json and the query string.


def kv_wait(start, secs=30):
    """Like wait_done, but for kv callbacks — which get (value, err) or
    (err,) rather than a request. The whole tuple comes back so a test
    can tell 'landed with None' from 'never landed'."""
    import time
    box = []
    start(lambda *a: box.append(a))
    end = time.time() + secs
    while not box and time.time() < end:
        net.poll()
        time.sleep(0.01)
    return box[0] if box else None


SCORES = {"driver": 9000, "someone": 12}
got = kv_wait(lambda cb: worldnet.kv_set("drivegame", "high_scores",
                                         SCORES, done=cb))
check("kv_set lands with no error", got == (None,), str(got))
got = kv_wait(lambda cb: worldnet.kv_get("drivegame", "high_scores",
                                         done=cb))
check("kv_get hands the dict back", got == (SCORES, None), str(got))
got = kv_wait(lambda cb: worldnet.kv_get("drivegame", "nothing_yet",
                                         done=cb))
check("a key nobody wrote is (None, no error)", got == (None, None),
      str(got))

# OFFLINE ANSWERS AT ONCE — the whole point of the fast-fail. The desktop
# cannot actually be offline (wifi.supported() is False, the host owns
# the network), so the knowable-offline branch is driven by standing in
# for _offline the way test-clock stands in for its socket. No net.poll
# below: the callback must land before this call returns.
_real_offline = worldnet._offline
worldnet._offline = lambda: True
_box = []
worldnet.kv_get("drivegame", "high_scores",
                done=lambda v, e: _box.append((v, e)))
check("offline, kv_get answers not connected IMMEDIATELY",
      _box == [(None, worldnet.NOT_CONNECTED)], str(_box))
_box = []
worldnet.kv_set("drivegame", "high_scores", SCORES,
                done=lambda e: _box.append(e))
check("...and so does kv_set", _box == [worldnet.NOT_CONNECTED],
      str(_box))
worldnet._offline = _real_offline

# a value repr cannot carry fails AT THE CALL, not a round trip later
_box = []
worldnet.kv_set("drivegame", "bad", lambda: None,
                done=lambda e: _box.append(e))
check("an un-JSON-able value fails at the call",
      _box and _box[0] and "JSON" in _box[0], str(_box))

# signing out
worldnet.logout()
check("logout forgets the token here", not worldnet.signed_in())
r = wait(worldnet.say("should not land"))
check("...and the server stops taking my word for it",
      not r.ok and r.status == 401, str(r.status))

# ...which also closes the kv drawer for WRITING, said here rather than
# by the server: no token, no round trip.
_box = []
worldnet.kv_set("drivegame", "high_scores", SCORES,
                done=lambda e: _box.append(e))
check("signed out, kv_set says so without a round trip",
      _box == ["not signed in"], str(_box))
# ...while reading stays open — scores show before anybody signs in
got = kv_wait(lambda cb: worldnet.kv_get("drivegame", "high_scores",
                                         done=cb))
check("...and kv_get still reads", got == (SCORES, None), str(got))

restore()

print()
if fails:
    print("world driver: %d FAILED" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("world driver: all good")
