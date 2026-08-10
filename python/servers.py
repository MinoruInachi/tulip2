"""One list of servers, shared by the ssh app and the files app.

    import servers
    servers.all()                     # [{"name": "pi", "host": ...}, ...]
    servers.get("pi")
    servers.save({"name": "pi", "host": "10.0.0.4", "user": "brian"})
    servers.remove("pi")
    c = servers.connect(servers.get("pi"))        # -> sshclient.SSH

**IT IS ITS OWN appdata DRAWER RATHER THAN EITHER APP'S, and that is the
whole reason the module exists.** `appdata` is keyed by app — `scr.app`,
so `data/files.py` and `data/ssh.py` — which is exactly right for a
window position and exactly wrong for this: a server you typed into one
app should be one you can pick from the other, and two copies of the same
list is two lists that disagree the first time you fix a password. So
this one is `data/servers.py`, named for the THING rather than for either
of its readers, and neither app owns it.

`ui.pick`'s argument applies: there were going to be two of these.

**A PASSWORD IS ONLY STORED IF YOU SAY SO, and the file is plain text
either way.** `data/servers.py` is a Python literal in the user's own
directory — `edit("data/servers.py")` opens it, which is the point of the
format everywhere else in this machine and is also the honest warning
here: anything in it is readable by anything that can read the disk, and
on the device that is a flash chip somebody could unsolder. So
`save_password` defaults to FALSE and a profile without one asks at
connect time. Nothing is encrypted, because a key to decrypt it would
have to be stored next to it and that is theatre rather than security.

The KEY FILE is a path, never the key itself, for the same reason one
level further: the profile is a pointer to a file you manage yourself,
so deleting the profile cannot lose you the key and copying the profile
around cannot leak one.
"""

STORE = "servers"

# What a profile is. `dir` is where the files app opens on the remote
# side; "" means the login directory, which is what a person expects
# from ssh and is not the same as "/".
FIELDS = ("name", "host", "port", "user", "password", "key", "dir",
          "save_password")

DEFAULT = {
    "name": "", "host": "", "port": 22, "user": "", "password": "",
    "key": "", "dir": "", "save_password": False,
}


def blank(name=""):
    p = dict(DEFAULT)
    p["name"] = name
    return p


def _load():
    import appdata
    d = appdata.load(STORE, None)
    if not isinstance(d, dict):
        return []
    got = d.get("list")
    return got if isinstance(got, list) else []


def _store(rows):
    import appdata
    return appdata.save(STORE, {"list": rows})


def all():
    """Every profile, in the order they were added — which is the order
    they are offered, so it is the user's own arrangement and not
    something sorted out from under them."""
    out = []
    for row in _load():
        if not isinstance(row, dict) or not row.get("host"):
            continue
        p = dict(DEFAULT)
        p.update(row)
        if not p["name"]:
            p["name"] = p["host"]
        out.append(p)
    return out


def get(name):
    for p in all():
        if p["name"] == name:
            return p
    return None


def save(profile):
    """Add or replace by name. Returns the stored profile.

    The password is dropped on the way in unless `save_password` is set,
    which is the one rule this module enforces rather than documents: a
    caller that forgets cannot accidentally write a secret to disk.
    """
    p = dict(DEFAULT)
    p.update({k: v for k, v in profile.items() if k in FIELDS})
    p["name"] = (p["name"] or p["host"] or "server").strip()
    p["host"] = p["host"].strip()
    try:
        p["port"] = int(p["port"] or 22)
    except (ValueError, TypeError):
        p["port"] = 22
    if not p["save_password"]:
        p["password"] = ""
    rows = [r for r in _load()
            if isinstance(r, dict) and r.get("name") != p["name"]]
    rows.append(p)
    _store(rows)
    return p


def remove(name):
    rows = [r for r in _load()
            if isinstance(r, dict) and r.get("name") != name]
    _store(rows)
    return rows


def label(p):
    """`brian@10.0.0.4` — what a chooser shows, and short enough for a
    textgrid row that also has to carry a name."""
    s = "%s@%s" % (p.get("user") or "?", p.get("host") or "?")
    if p.get("port") and int(p["port"]) != 22:
        s += ":%d" % int(p["port"])
    return s


def connect(profile, password=None):
    """Open a connection for a profile. Returns an `sshclient.SSH` that
    is still handshaking — the caller polls it, like everything else on
    this machine that waits for a network."""
    import sshclient
    p = dict(DEFAULT)
    p.update(profile or {})
    return sshclient.SSH(
        p["host"], p["port"] or 22, user=p["user"],
        password=password if password is not None else (p["password"] or None),
        key=p["key"] or None)


def needs_password(p):
    """True when connecting will need something the profile has not got.

    A key is an alternative to a password, not an addition, so a profile
    with a key file is complete without one.
    """
    return not (p.get("password") or p.get("key"))
