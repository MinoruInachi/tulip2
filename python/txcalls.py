"""txcalls.py -- what an exclusive app asks Python for: its files, TULIP
WORLD's shared store, and pages off the web.

A program is C with no way to either. It calls (drivers/tulip_bios.h has
what each promises), drivers/exec.c stops it there and hands the request
to exclusive.py's loop, and a `Calls` answers. The program is standing
still while that happens, so the buffer in a request is its own memory
and may be read or filled in place -- and must not be kept.

FILES are quick enough to do while it waits. The program gets one folder,
named after it and beside it, and a name that would leave that is
refused: a downloaded game has no business in anybody's settings file,
which is also where the wifi password is.

THE NETWORK IS NOT, so nothing here waits for it. Asking returns a
ticket, and the answer is put by until the program asks after it. pump()
moves this program's requests and no others: the apps underneath are
suspended, and their callbacks with them. One still in the air when the
program ends is finished by the machine's own tick, so a score posted on
the way out arrives.
"""
import json
import os

NOT_FOUND = -1
BAD_NAME = -2
FAILED = -3
PENDING = -10
OFFLINE = -11
SIGNED_OUT = -12
REFUSED = -13

TICKETS = 16             # answers kept; past that the oldest unread goes
SCORES = 20              # lines in a high score table
NAME_MAX = 100
URL_MAX = 1000
HTTP_MAX = 1024 * 1024   # bytes in one answer, or one body sent
HTTP_LIVE = 6            # requests in the air at once
HOPS = 4                 # redirects followed

_DIR = 0x4000


def _absolute(path):
    if path.startswith("/") or path[1:2] == ":":      # Windows' drive
        return path
    return os.getcwd().rstrip("/") + "/" + path


class Calls:
    """One run of one program. `path` is the .tx, or the bare name of a
    program compiled in. `offline` answers every World call as if there
    were no network: appshot's picture runs, which must not write to a
    board nobody has decided to play on."""

    def __init__(self, path, offline=False):
        if path.lower().endswith(".tx"):
            full = _absolute(path)
            self.app = full.split("/")[-1]            # "game.tx": its name
            self.folder = full[:-3]                   # on the board too
        else:
            import fs
            self.app = path
            self.folder = fs.root().rstrip("/") + "/" + path
        self.offline = offline
        self.notes = []          # for the console, once the program is gone
        self.tickets = {}        # id -> PENDING, an error, or bytes
        self.order = []
        self.next = 1
        self.reqs = []
        self.sites = []          # hosts it asked, for the console
        self.unsynced = False
        self.ops = (self.file_size, self.file_read, self.file_write,
                    self.file_append, self.file_delete, self.file_list,
                    self.high_scores, self.kv_get, self.kv_set,
                    self.poll, self.user,
                    self.http_get, self.http_post)    # exec.c's OP_ order

    def answer(self, op, name, a, buf, kind=None):
        """The number the program's call returns. Never raises: a call
        that goes wrong is an answer, not the end of the program."""
        self.kind = kind                 # http_post's content type
        try:
            if op >= 100:                # what a jack needs of Python
                return (self.ble_send, self.gate_setup)[op - 100](a, buf)
            return self.ops[op - 17](name, a, buf)
        except Exception as e:           # noqa: BLE001
            self.note("%s" % e)
            return FAILED

    def note(self, s):
        if len(self.notes) < 8 and s not in self.notes:
            self.notes.append(s)

    def last_words(self):
        """What the console says once the program has gone. The sites are
        said because a .tx is a binary: nobody can read what it does, so
        the machine says who it talked to."""
        if self.sites:
            self.notes.append("%s contacted %s"
                              % (self.app, ", ".join(self.sites)))
        return self.notes

    def flush(self):
        """On the web a file is not kept until it is synced."""
        if self.unsynced:
            self.unsynced = False
            import fs
            fs.sync()

    # ------------------------------------------------------------- jacks
    def ble_send(self, _a, buf):
        import midi
        send = midi._ble_send
        return 1 if send and send(bytes(buf)) else 0

    def gate_setup(self, inp, _buf):
        import gate
        if inp:
            gate._in_pin()
        else:
            gate._route()
        return 1

    # ------------------------------------------------------------- files
    def path(self, name):
        """Where `name` is, or None if it is not one a program may use."""
        try:
            s = name.decode()
        except (AttributeError, UnicodeError):
            return None
        if not s or len(s) > NAME_MAX:
            return None
        for ch in s:
            if ord(ch) < 32 or ch in '\\:*?"<>|':
                return None
        for part in s.split("/"):        # "" is a leading or doubled slash
            if part in ("", ".", "..") or part[-1] in ". ":
                return None
        return self.folder + "/" + s

    def file_size(self, name, _a, _buf):
        p = self.path(name)
        if p is None:
            return BAD_NAME
        try:
            st = os.stat(p)
        except OSError:
            return NOT_FOUND
        return NOT_FOUND if st[0] & _DIR else st[6]

    def file_read(self, name, offset, buf):
        n = self.file_size(name, 0, None)
        if n < 0:
            return n
        if buf is None or offset < 0 or offset >= n:
            return 0
        with open(self.path(name), "rb") as f:
            f.seek(offset)
            return f.readinto(buf) or 0

    def _dirs(self, p):
        """Make every folder `p` needs, this program's own first."""
        at = len(self.folder)
        while at > 0:
            try:
                os.mkdir(p[:at])
            except OSError:
                pass                     # there already, or open() will say
            at = p.find("/", at + 1)

    def _open(self, p, mode):
        try:
            return open(p, mode)
        except OSError:
            self._dirs(p)
            return open(p, mode)

    def file_write(self, name, _a, buf):
        p = self.path(name)
        if p is None:
            return BAD_NAME
        # Beside the old one and then in its place, so that a battery
        # pulled half way through leaves last week's save, not half of
        # this one. "~" is a name the program could have used itself, and
        # a rename over it is what it would expect.
        tmp = p + "~"
        try:
            with self._open(tmp, "wb") as f:
                if buf is not None:
                    f.write(buf)
            try:
                os.remove(p)             # FAT will not rename over a file
            except OSError:
                pass
            os.rename(tmp, p)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.note("could not write %s: %s" % (p, e))
            return FAILED
        self.unsynced = True
        return 0 if buf is None else len(buf)

    def file_append(self, name, _a, buf):
        p = self.path(name)
        if p is None:
            return BAD_NAME
        try:
            with self._open(p, "ab") as f:
                if buf is not None:
                    f.write(buf)
        except OSError as e:
            self.note("could not write %s: %s" % (p, e))
            return FAILED
        self.unsynced = True
        return 0 if buf is None else len(buf)

    def file_delete(self, name, _a, _buf):
        n = self.file_size(name, 0, None)
        if n < 0:
            return n
        try:
            os.remove(self.path(name))
        except OSError:
            return FAILED
        self.unsynced = True
        return 0

    def file_list(self, _name, _a, buf):
        try:
            names = os.listdir(self.folder)
        except OSError:
            names = []
        names = sorted([n for n in names if not n.startswith(".")])
        return self._text("".join([n + "\n" for n in names]).encode(), buf)

    def _text(self, data, buf):
        """Text into the program's buffer with a zero after it, and how
        long all of it is, whether or not it fitted."""
        if buf is not None:
            n = min(len(data), len(buf) - 1)
            buf[:n] = data[:n]
            buf[n] = 0
        return len(data)

    # ------------------------------------------------------- TULIP WORLD
    def pump(self):
        if self.reqs:
            import net
            net.poll(self.reqs)
            for r in list(self.reqs):
                if not r.finished and self._size(r) > HTTP_MAX:
                    r.cancel()           # _web_landed says why
            self.reqs = [r for r in self.reqs if not r.finished]

    def _ticket(self):
        t = self.next
        self.next += 1
        self.tickets[t] = PENDING
        self.order.append(t)
        while len(self.order) > TICKETS:
            self.tickets.pop(self.order.pop(0), None)
        return t

    def _land(self, t, what):
        if t in self.tickets:            # else the program stopped caring
            self.tickets[t] = what

    def _send(self, r):
        if r is not None:                # None: answered without asking
            self.reqs.append(r)

    def _error(self, err):
        import worldnet
        if err == worldnet.NOT_CONNECTED:
            return OFFLINE
        if err == "not signed in":
            return SIGNED_OUT
        self.note("TULIP WORLD: %s" % err)
        return REFUSED

    def _key(self, name):
        """The key as text, or None: the server's own rule, checked here
        so a bad one is an answer now and not a round trip later."""
        try:
            k = name.decode()
        except (AttributeError, UnicodeError):
            return None
        if not 1 <= len(k) <= 64:
            return None
        for ch in k:
            if not ("a" <= ch <= "z" or "A" <= ch <= "Z" or "0" <= ch <= "9"
                    or ch in "_-."):
                return None
        return k

    def kv_get(self, name, _a, _buf):
        key = self._key(name)
        if key is None:
            return BAD_NAME
        import worldnet
        t = self._ticket()
        if self.offline:
            self._land(t, OFFLINE)
            return t

        def got(value, err):
            self._land(t, self._error(err) if err else
                       b"" if value is None else json.dumps(value).encode())
        self._send(worldnet.kv_get(self.app, key, got))
        return t

    def kv_set(self, name, _a, buf):
        key = self._key(name)
        if key is None:
            return BAD_NAME
        import worldnet
        try:
            value = json.loads(bytes(buf or b"").decode())
        except (ValueError, UnicodeError):
            self.note("kv_set %s: that is not JSON" % key)
            return REFUSED
        t = self._ticket()
        if self.offline:
            self._land(t, OFFLINE)
            return t
        self._send(worldnet.kv_set(
            self.app, key, value,
            lambda err: self._land(t, self._error(err) if err else b"")))
        return t

    def high_scores(self, _name, score, _buf):
        """The machine-wide convention: `high_scores`, a dict of player to
        their best. Read, put this one in if it is better, write it back
        -- the last writer wins, as it does for every app that keeps one."""
        import worldnet
        t = self._ticket()
        if self.offline:
            self._land(t, OFFLINE)
            return t
        who = worldnet.whoami() if worldnet.signed_in() else ""

        def got(value, err):
            if err:
                return self._land(t, self._error(err))
            table = value if isinstance(value, dict) else {}
            old = table.get(who)
            better = score > 0 and who and (
                not isinstance(old, (int, float)) or score > old)
            if not better:
                return self._land(t, self._table(table))
            table[who] = score
            self._send(worldnet.kv_set(
                self.app, "high_scores", table,
                lambda err: self._land(t, self._error(err) if err else
                                       self._table(table))))
        self._send(worldnet.kv_get(self.app, "high_scores", got))
        return t

    def _table(self, table):
        rows = [(-int(s), str(n)) for n, s in table.items()
                if isinstance(s, (int, float))]
        rows.sort()
        return "".join(["%d %s\n" % (-s, n.replace("\n", " "))
                        for s, n in rows[:SCORES]]).encode()

    def poll(self, _name, t, buf):
        got = self.tickets.get(t, NOT_FOUND)
        if isinstance(got, int):
            if got != PENDING and t in self.tickets:
                self._forget(t)
            return got
        n = self._text(got, buf)
        if buf is not None and n < len(buf):
            self._forget(t)              # delivered whole
        return n

    def _forget(self, t):
        self.tickets.pop(t, None)
        self.order.remove(t)

    # ----------------------------------------------------------- the web
    def _web(self, method, name, body, kind):
        """A request to anywhere, by ticket. Nothing of the person's goes
        with it: no account, no name, no headers the program did not
        give. The URL is checked because it is written into the request
        line, where a space or a newline would be a header of its own."""
        try:
            url = name.decode()
        except (AttributeError, UnicodeError):
            return BAD_NAME
        if not self._url_ok(url):
            return BAD_NAME
        if body is not None and len(body) > HTTP_MAX:
            self.note("http_post: %d bytes is too many to send" % len(body))
            return REFUSED
        if len(self.reqs) >= HTTP_LIVE:
            self.note("more than %d requests at once" % HTTP_LIVE)
            return REFUSED
        import worldnet
        t = self._ticket()
        if self.offline or worldnet._offline():
            self._land(t, OFFLINE)
            return t
        heads = {"Content-Type": kind} if body is not None else {}
        self._ask_web(t, method, url, body, heads, HOPS)
        return t

    def _size(self, r):
        """How big an answer is, or says it is going to be."""
        got, total = r.progress()
        return max(got, total or 0, len(r.data or b""))

    def _url_ok(self, url):
        rest = url[7:] if url.startswith("http://") else (
            url[8:] if url.startswith("https://") else "")
        if not rest or rest[0] in "/:?#" or len(url) > URL_MAX:
            return False
        for ch in url:
            if not 32 < ord(ch) < 127:
                return False
        return True

    def _ask_web(self, t, method, url, body, heads, hops):
        import net
        host = url.split("/")[2].split("@")[-1]
        if host not in self.sites and len(self.sites) < 20:
            self.sites.append(host)
        self._send(net.Request(
            method, url, headers=heads, body=body,
            done=lambda r: self._web_landed(t, r, method, url, hops)))

    def _web_landed(self, t, r, method, url, hops):
        if self._size(r) > HTTP_MAX:
            self.note("%s: more than %d KB" % (url, HTTP_MAX // 1024))
            return self._land(t, REFUSED)
        if r.error or r.status is None:
            self.note("%s: %s" % (url, r.error or "no answer"))
            return self._land(t, OFFLINE)
        if r.status in (301, 302, 303, 307, 308) and method == "GET" and hops:
            # a browser has followed these already; the sockets have not
            to = r.headers.get("location", "")
            if to.startswith("/") and not to.startswith("//"):
                to = "/".join(url.split("/")[:3]) + to
            if self._url_ok(to):
                return self._ask_web(t, method, to, None, {}, hops - 1)
        if not 200 <= r.status < 300:
            return self._land(t, -1000 - r.status)
        self._land(t, r.data or b"")

    def http_get(self, name, _a, _buf):
        return self._web("GET", name, None, None)

    def http_post(self, name, _a, buf):
        try:
            kind = (self.kind or b"application/octet-stream").decode()
        except UnicodeError:
            return BAD_NAME
        for ch in kind:
            if not 32 <= ord(ch) < 127:
                return BAD_NAME
        # a copy: the program goes on, and may write over its own
        return self._web("POST", name, bytes(buf or b""), kind)

    def user(self, _name, _a, buf):
        import worldnet
        who = worldnet.whoami() if worldnet.signed_in() else ""
        return self._text((who or "").encode(), buf)
