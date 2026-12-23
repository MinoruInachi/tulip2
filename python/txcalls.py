"""txcalls.py -- what an exclusive app asks Python for: its files, and
TULIP WORLD's shared store.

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
        self.unsynced = False
        self.ops = (self.file_size, self.file_read, self.file_write,
                    self.file_append, self.file_delete, self.file_list,
                    self.high_scores, self.kv_get, self.kv_set,
                    self.poll, self.user)       # exec.c's OP_ order

    def answer(self, op, name, a, buf):
        """The number the program's call returns. Never raises: a call
        that goes wrong is an answer, not the end of the program."""
        try:
            return self.ops[op - 17](name, a, buf)
        except Exception as e:           # noqa: BLE001
            self.note("%s" % e)
            return FAILED

    def note(self, s):
        if len(self.notes) < 8 and s not in self.notes:
            self.notes.append(s)

    def flush(self):
        """On the web a file is not kept until it is synced."""
        if self.unsynced:
            self.unsynced = False
            import fs
            fs.sync()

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

    def user(self, _name, _a, buf):
        import worldnet
        who = worldnet.whoami() if worldnet.signed_in() else ""
        return self._text((who or "").encode(), buf)
