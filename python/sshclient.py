"""An SSH2 client that never blocks the picture.

    import sshclient
    c = sshclient.SSH("192.168.1.10", user="brian", password="...")
    ...
    c.poll()                      # once a frame, from the app
    if c.state == "ready":
        ch = c.shell(cols=80, rows=24)

This is the transport (RFC 4253), authentication (4252) and channel
(4254) layers, plus SCP, in Python. `sshcrypt` is the four primitives
underneath it; everything else is here.

**THE WHOLE SHAPE IS DECIDED BY ONE RULE THIS MACHINE ALREADY HAS: an
app builds its UI and RETURNS.** tulip2's host owns the frame loop, so a
`while not done: recv()` anywhere in here would freeze the panel, the
task bar and every other running app for the length of a key exchange —
and a key exchange on this hardware is not instant. net.py answers the
same problem with a hand-written state machine (`"dns"`, `"connect"`,
`"handshake"`, ...), which is fine for one request/response and would be
miserable here: SSH is a dozen round trips whose order matters, and
writing that as a switch statement means every local variable becomes a
field on the object.

So the answer is **the editor's**, not net.py's: pye wants to block on a
keystroke and instead YIELDS, four frames deep, with `yield from` all the
way down and the app calling `next()` on the generator once a frame. The
same trick works here and reads like straight-line protocol code:

    ver = yield from self._line()          # waits for the banner
    yield from self._send_kexinit()
    pkt = yield from self._read_packet()   # waits for the reply

Everything that would block is `yield from self._need(n)`, which yields
until the socket has handed over n bytes. `poll()` drains the socket,
steps the generator once, and returns — so a whole handshake happens
across as many frames as it takes and the machine stays at 60 fps
throughout. The editor's hard-won rule comes with it: **everything on
that path must be `yield from`**, or the call quietly returns a generator
object instead of an answer.

WHAT IT SPEAKS, and why each choice is the one that needs least code
while still being accepted by a current OpenSSH:

| | |
|---|---|
| kex | `curve25519-sha256` — a Montgomery ladder over x-coordinates only: no point decompression, no tables, and the modern default |
| host key | `rsa-sha2-256/512` and `ssh-ed25519`, all three VERIFIED |
| cipher | `aes128-ctr` / `aes256-ctr`, built on cryptolib's ECB |
| mac | `hmac-sha2-256` |
| auth | `password`, and `publickey` with an RSA key |

**A CIPHER AND A MAC RATHER THAN AN AEAD**, deliberately.
`chacha20-poly1305@openssh.com` is what OpenSSH picks first when it can,
and it needs a second key schedule for the length field alone plus a
Poly1305 nobody here has; `aes-gcm` needs GHASH. Encrypt-and-MAC with
the two primitives already in hand is a fraction of the code, and the
server is perfectly happy to be told that is all we do.

**PUBLICKEY IS RSA-ONLY, and that asymmetry is honest rather than lazy.**
Verifying ed25519 is fine and is implemented, because a bad answer there
costs a comparison. SIGNING with ed25519 needs a secret-dependent scalar
multiplication that MicroPython's bignums cannot do in constant time, and
a key that leaks itself through timing is worse than a key that is not
offered. RSA signing is one modexp with the same exposure a
password already has. An ed25519 private key is therefore reported by
name — "this build cannot sign with an ed25519 key, use a password or an
RSA key" — rather than failing somewhere inside the handshake.

**THE HOST KEY IS CHECKED, AND ON FIRST SIGHT IT IS REMEMBERED.** The
signature over the exchange hash is what binds the key to this session,
and skipping it — which is what every "it connects!" milestone does — is
exactly the same as having no encryption at all against anyone on the
path. `known.py` in the user's directory is the trust store; a key that
changes raises `HostKeyChanged` and the apps put the fingerprint on
screen rather than reconnecting.

**WEB CANNOT RUN ANY OF THIS AND SAYS SO AT THE CONSTRUCTOR.** A browser
has no sockets, only `fetch` — net.py's whole web branch exists for that
reason — so there is nothing to fall back to and `supported()` is False
there. Better a sentence in the app than a mysterious import error.
"""

import sys

try:
    import socket
    import select
except ImportError:                     # webassembly
    socket = None
    select = None

import time

import sshcrypt

WEB = sys.platform == "webassembly"

# AF_INET is 2 everywhere this runs; asking the socket module keeps it
# honest on a port that disagrees.
_AF_INET = getattr(socket, "AF_INET", 2) if socket else 2
_SOCK_STREAM = getattr(socket, "SOCK_STREAM", 1) if socket else 1

# How long one candidate address gets before we move to the next. An
# unreachable IP does not refuse — it is silent — so without this a
# stale mDNS answer hangs the connect for the OS's own timeout, which
# is minutes.
CONNECT_MS = 8000


def _now():
    return time.ticks_ms() if hasattr(time, "ticks_ms") else int(
        time.time() * 1000)


# **AN ERRNO IS NOT A MESSAGE.** The first version of this reported
# failures as `connect: 47`, which is the whole of what somebody saw
# when an mDNS name resolved to IPv6 — a number, no host, no hint, and
# nothing to search for. These are the ones this code can actually
# produce, said as sentences; anything else still prints its number,
# which is better than pretending to know.
_ERRNO = {
    47: "no IPv6 on this build", 97: "no IPv6 on this build",
    61: "nothing is listening there", 111: "nothing is listening there",
    10061: "nothing is listening there",
    60: "timed out", 110: "timed out",
    64: "host is down", 65: "no route to that host",
    113: "no route to that host", 101: "network is unreachable",
    51: "network is unreachable",
    54: "the server hung up", 104: "the server hung up",
    -2: "cannot resolve that name", -3: "cannot resolve that name",
    8: "cannot resolve that name",
}


def _why(e):
    """A sentence for an exception, falling back to whatever it says."""
    n = None
    if isinstance(e, OSError) and e.args:
        n = e.args[0]
    if n in _ERRNO:
        return _ERRNO[n]
    s = "%s" % (e,)
    # MicroPython's resolver raises OSError("[addrinfo error 8]") — the
    # number is in the TEXT rather than in args[0], so the table above
    # cannot catch it and the raw string reaches the status line.
    if "addrinfo" in s:
        return "cannot resolve that name"
    return s if s else "error %s" % (n,)


def _tried_text(tried):
    """The addresses that failed. Capped, because a machine with two
    interfaces and IPv6 answers with five of them and a status line is
    one row of a textgrid."""
    if len(tried) <= 4:
        return "; ".join(tried)
    return "; ".join(tried[:4]) + " (and %d more)" % (len(tried) - 4)


def _order_addrs(ai):
    """Which address to try, and in what order — the whole of the mDNS
    fix, as a function OF THE LIST rather than of the resolver.

    That split is this repo's own rule (`ui.dirs_from_held` takes the
    held keys, pixie's gestures take the contact list): a MicroPython C
    module cannot be monkey-patched — `socket.getaddrinfo = stub` raises
    AttributeError, the same immutability `sys` has — so logic that
    calls the resolver itself simply cannot be tested. Handed the list,
    it can.

    Three rules, each one a way `create.local` failed:
      TCP only — a UDP entry `connect`s successfully and then fails a
      write later, looking like a server that is not listening;
      IPv4 first — a link-local IPv6 address needs a scope id and the
      esp32 build may have no IPv6 at all;
      deduped — getaddrinfo repeats every address per socket type, so a
      two-interface host answers eight times.
    """
    tcp = [a for a in ai if a[1] == _SOCK_STREAM] or ai
    v4 = [a for a in tcp if a[0] == _AF_INET]
    rest = [a for a in tcp if a[0] != _AF_INET]
    out, seen = [], []
    for a in v4 + rest:
        key = "%s%s" % (a[0], bytes(a[-1]) if isinstance(
            a[-1], (bytes, bytearray)) else a[-1])
        if key in seen:
            continue
        seen.append(key)
        out.append(a)
    return out


def _addr_text(addr):
    """`192.168.1.4` or `[fe80::1]` — which address failed, in a form
    somebody can compare with what their router says.

    **A sockaddr is not the same shape on every port.** lwip-based
    MicroPython (the P4) hands back a tuple like `('192.168.1.4', 22)`;
    the unix port hands back the RAW `struct sockaddr` as a bytearray,
    and printing that gives a line of escapes. Both are handled, and the
    raw layout is the one piece of luck here: BSD puts a length byte
    where Linux puts the high half of the family, so the IPv4 address
    lands at offset 4 and the IPv6 one at offset 8 on both.
    """
    if isinstance(addr, (bytes, bytearray)):
        b = bytes(addr)
        if len(b) >= 8 and len(b) < 28:
            return ".".join("%d" % c for c in b[4:8])
        if len(b) >= 24:
            parts = []
            for i in range(8, 24, 2):
                parts.append("%x" % ((b[i] << 8) | b[i + 1]))
            return "[%s]" % ":".join(parts)
        return "an address"
    try:
        host = addr[0]
    except (TypeError, IndexError):
        return "%s" % (addr,)
    return "[%s]" % host if ":" in str(host) else "%s" % host


def supported():
    """False in a browser, where there are no sockets at all."""
    return socket is not None and not WEB


class SSHError(Exception):
    pass


class HostKeyChanged(SSHError):
    """The server presented a different key than the one remembered. Its
    own class because it is the one failure that must never be retried
    automatically — it is what a machine-in-the-middle looks like."""

    def __init__(self, host, old, new):
        # `SSHError.__init__(self, ...)` is a CPython habit that
        # MicroPython does not have — a built-in exception type exposes
        # no `__init__` attribute at all, so that form raises
        # AttributeError from inside the one path that must never fail
        # quietly. super() works on both.
        super().__init__("host key for %s changed" % host)
        self.host, self.old, self.new = host, old, new


# ------------------------------------------------------------- messages
MSG_DISCONNECT = 1
MSG_IGNORE = 2
MSG_UNIMPLEMENTED = 3
MSG_DEBUG = 4
MSG_SERVICE_REQUEST = 5
MSG_SERVICE_ACCEPT = 6
MSG_EXT_INFO = 7
MSG_KEXINIT = 20
MSG_NEWKEYS = 21
MSG_KEX_ECDH_INIT = 30
MSG_KEX_ECDH_REPLY = 31
MSG_USERAUTH_REQUEST = 50
MSG_USERAUTH_FAILURE = 51
MSG_USERAUTH_SUCCESS = 52
MSG_USERAUTH_BANNER = 53
MSG_USERAUTH_PK_OK = 60
MSG_GLOBAL_REQUEST = 80
MSG_REQUEST_SUCCESS = 81
MSG_REQUEST_FAILURE = 82
MSG_CHANNEL_OPEN = 90
MSG_CHANNEL_OPEN_CONFIRMATION = 91
MSG_CHANNEL_OPEN_FAILURE = 92
MSG_CHANNEL_WINDOW_ADJUST = 93
MSG_CHANNEL_DATA = 94
MSG_CHANNEL_EXTENDED_DATA = 95
MSG_CHANNEL_EOF = 96
MSG_CHANNEL_CLOSE = 97
MSG_CHANNEL_REQUEST = 98
MSG_CHANNEL_SUCCESS = 99
MSG_CHANNEL_FAILURE = 100

VERSION = "SSH-2.0-Tulip2_1.0"

# A packet longer than this is a mistake or an attack, never a session:
# refusing it is what stops a bad length field turning into an
# allocation the size of the heap.
MAX_PACKET = 262144
WINDOW = 2097152
CHUNK = 32768


# --------------------------------------------------------- wire format
# RFC 4251 s5. `string` is length-prefixed bytes (NOT NUL-terminated),
# `mpint` is a signed big-endian integer, and getting mpint's sign rule
# wrong is the classic way to produce an exchange hash that is correct
# 255 times out of 256.

def _u32(n):
    return n.to_bytes(4, "big")


def _string(b):
    if isinstance(b, str):
        b = b.encode()
    return _u32(len(b)) + b


def _mpint(n):
    if n == 0:
        return _u32(0)
    b = n.to_bytes((sshcrypt.bits(n) + 8) // 8, "big")
    # to_bytes with that width already leaves the leading zero when the
    # top bit would otherwise read as a sign bit.
    return _string(b)


def _namelist(names):
    return _string(",".join(names))


class Reader:
    """Walks a packet. Every accessor is bounds-checked, because this is
    parsing bytes off a network and a truncated field must raise here
    rather than slice quietly into whatever follows."""

    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def byte(self):
        if self.pos >= len(self.data):
            raise SSHError("packet truncated")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def bool(self):
        return self.byte() != 0

    def u32(self):
        if self.pos + 4 > len(self.data):
            raise SSHError("packet truncated")
        n = int.from_bytes(self.data[self.pos:self.pos + 4], "big")
        self.pos += 4
        return n

    def string(self):
        n = self.u32()
        if self.pos + n > len(self.data):
            raise SSHError("packet truncated")
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def text(self):
        return self.string().decode("utf-8", "replace")

    def name_list(self):
        s = self.string().decode()
        return s.split(",") if s else []

    def mpint(self):
        b = self.string()
        return int.from_bytes(b, "big") if b else 0


def _fingerprint(blob):
    """OpenSSH's SHA256:base64 form, so what the app shows can be
    compared by eye with `ssh-keygen -lf` on the server."""
    import binascii
    d = binascii.b2a_base64(sshcrypt.sha256(blob)).decode().strip()
    return "SHA256:" + d.rstrip("=")


# ------------------------------------------------------------ channels
class Channel:
    """One multiplexed stream. A session channel is what carries both a
    shell and an `scp` invocation, which is why the two apps share almost
    everything below this line."""

    def __init__(self, ssh, local_id):
        self.ssh = ssh
        self.id = local_id
        self.remote_id = None
        self.ready = False
        self.failed = None
        self.eof = False
        self.closed = False
        self.exit_status = None
        self._in = bytearray()
        self._err = bytearray()
        self._win_out = 0               # what the server will accept
        self._win_in = WINDOW           # what we have advertised
        self._reply = None              # None | True | False, for requests

    # -- reading
    def recv(self, n=-1):
        """Whatever has arrived, or b"". Never waits — the caller is a
        frame handler."""
        if n < 0 or n >= len(self._in):
            b = bytes(self._in)
            self._in = bytearray()
        else:
            b = bytes(self._in[:n])
            self._in = self._in[n:]
        if b:
            self._credit(len(b))
        return b

    def recv_err(self):
        b = bytes(self._err)
        self._err = bytearray()
        return b

    def _credit(self, n):
        """Hand the window back as the app consumes, not as bytes land:
        the window is flow control, and topping it up on arrival would
        make it a fiction that lets a fast server outrun a slow app."""
        self._win_in -= n
        if self._win_in < WINDOW // 2:
            add = WINDOW - self._win_in
            self._win_in = WINDOW
            if not self.closed and self.remote_id is not None:
                self.ssh._send(bytes([MSG_CHANNEL_WINDOW_ADJUST]) +
                               _u32(self.remote_id) + _u32(add))

    # -- writing
    def send(self, data):
        """Queue bytes. Returns how many were taken: the server's window
        is a hard limit and the rest must wait for it to open."""
        if self.closed or not self.ready:
            return 0
        sent = 0
        while data and self._win_out > 0:
            n = min(len(data), self._win_out, CHUNK)
            self.ssh._send(bytes([MSG_CHANNEL_DATA]) + _u32(self.remote_id) +
                           _string(data[:n]))
            self._win_out -= n
            data = data[n:]
            sent += n
        return sent

    def send_eof(self):
        if not self.eof and self.ready and not self.closed:
            self.ssh._send(bytes([MSG_CHANNEL_EOF]) + _u32(self.remote_id))

    def close(self):
        if not self.closed and self.remote_id is not None:
            self.ssh._send(bytes([MSG_CHANNEL_CLOSE]) + _u32(self.remote_id))
        self.closed = True

    # -- requests (generators: they wait for the server's answer)
    def _request(self, kind, payload=b"", want_reply=True):
        self._reply = None
        self.ssh._send(bytes([MSG_CHANNEL_REQUEST]) + _u32(self.remote_id) +
                       _string(kind) + bytes([1 if want_reply else 0]) +
                       payload)
        if not want_reply:
            return
        while self._reply is None and not self.closed:
            yield
        if self._reply is False:
            raise SSHError("%s request refused" % kind)

    def exec(self, cmd):
        return self._request("exec", _string(cmd))

    def shell(self):
        return self._request("shell")

    def pty(self, cols=80, rows=24, term="xterm-256color"):
        # The terminal modes string is a single TTY_OP_END. Sending an
        # empty one is legal and means "your defaults", which is what a
        # terminal that has no opinions about erase characters wants.
        payload = (_string(term) + _u32(cols) + _u32(rows) +
                   _u32(0) + _u32(0) + _string(b"\x00"))
        return self._request("pty-req", payload)

    def resize(self, cols, rows):
        if self.ready and not self.closed:
            self.ssh._send(bytes([MSG_CHANNEL_REQUEST]) +
                           _u32(self.remote_id) + _string("window-change") +
                           b"\x00" + _u32(cols) + _u32(rows) +
                           _u32(0) + _u32(0))


# ---------------------------------------------------------------- SSH
class SSH:
    """One connection. Construct it, then call poll() once a frame and
    watch `state`."""

    def __init__(self, host, port=22, user="root", password=None,
                 key=None, key_password=None, known_hosts=True,
                 accept_new=True):
        if not supported():
            raise SSHError("no sockets in a browser - ssh needs a device "
                           "or the desktop")
        self.host = host
        self.port = int(port or 22)
        self.user = user or "root"
        self.password = password
        self.key = key
        self.key_password = key_password
        self.known_hosts = known_hosts
        self.accept_new = accept_new

        self.state = "connect"
        self.error = None
        self.banner = ""                # the server's login banner, if any
        self.host_key = None
        self.fingerprint = None
        self.auth_methods = []

        self._sock = None
        self._cands = []                # addresses still to try
        self._tried = []                # ...and why each earlier one failed
        self._addr = None
        self._deadline = 0
        self._up = False                # has the far end said anything yet
        self._in = bytearray()
        self._out = bytearray()
        self._chans = {}
        self._next_id = 0
        self._jobs = []
        self._seq_in = 0
        self._seq_out = 0
        self._c2s = self._s2c = None    # ciphers; None until NEWKEYS
        self._mac_out = self._mac_in = None
        self._session_id = None
        self._kexinit_c = self._kexinit_s = None
        self._ver_s = ""
        self._gen = self._session()
        self._connect()

    # ------------------------------------------------------ socket
    #
    # **A NAME IS SEVERAL ADDRESSES AND THE FIRST ONE IS OFTEN WRONG.**
    # `getaddrinfo` was being used as though it answered one address:
    # take `[0]`, open a default (IPv4) socket, connect. That works for
    # an IPv4 literal and for most A-record hostnames, and it can NEVER
    # work for an mDNS name — `create.local` answers with a link-local
    # IPv6 address FIRST, so an AF_INET socket connecting to an AF_INET6
    # sockaddr fails instantly with EAFNOSUPPORT (47 on macOS). That is
    # every `.local` name on every Mac, which is the commonest thing
    # somebody would type here.
    #
    # So every candidate is kept, the socket is built with the family
    # the address actually belongs to, and a failure moves on to the
    # next one. Two more things fall out of doing it properly:
    #
    # - **IPv4 IS TRIED FIRST**, which is not a preference so much as an
    #   admission: a link-local IPv6 address needs a scope id to be
    #   usable at all, and the esp32 build may have no IPv6 in lwip.
    #   The route that works everywhere goes first.
    # - **DUPLICATES ARE DROPPED.** getaddrinfo repeats each address
    #   once per socket type, so a host with two interfaces answered
    #   eight times and we would have retried the same dead address
    #   twice before trying a live one.

    _AGAIN = (115, 119, 36, 11, -3, 10035)              # EINPROGRESS/EAGAIN

    def _resolve(self):
        return _order_addrs(self._lookup())

    def _lookup(self):
        # **ASK FOR TCP, AND THEN CHECK THAT IS WHAT CAME BACK.**
        # getaddrinfo answers for every socket type it knows unless told
        # otherwise, so a plain call returns the UDP entries too — and on
        # MicroPython they come back FIRST for the loopback address. A
        # UDP `connect` always succeeds (it only sets a default peer), so
        # the wrong entry does not fail where it is made: it fails one
        # write later, as `nothing is listening there`, against a server
        # that is listening perfectly well. The type hint is not enough
        # on its own because a port is free to ignore it, so the results
        # are filtered as well.
        try:
            ai = socket.getaddrinfo(self.host, self.port, 0, _SOCK_STREAM)
        except (TypeError, OSError):
            ai = socket.getaddrinfo(self.host, self.port)
        if not ai:
            raise OSError("cannot resolve %s" % self.host)
        return ai

    def _connect(self):
        try:
            self._cands = self._resolve()
        except Exception as e:                          # noqa: BLE001
            self._fail("cannot find %s (%s)" % (self.host, _why(e)))
            return
        self._tried = []
        self._start_next()

    def _start_next(self):
        """Open the next candidate. Returns False when they run out."""
        while self._cands:
            af, socktype, proto, _canon, addr = self._cands.pop(0)
            try:
                s = socket.socket(af, socktype, proto)
            except OSError as e:
                # A family this build has no support for at all — skip
                # it rather than counting it as a failed address.
                self._tried.append("%s (%s)" % (_addr_text(addr), _why(e)))
                continue
            try:
                s.setblocking(False)
                try:
                    s.connect(addr)
                except OSError as e:
                    if e.args[0] not in self._AGAIN:
                        raise
                # START THE PROTOCOL OVER for this address. An abandoned
                # candidate may have taken part of the version banner
                # with it — the generator writes it as soon as the socket
                # first looks writable — and handing the next socket the
                # REMAINDER of a banner is a session that fails much
                # later, somewhere far more confusing than here. Nothing
                # is lost by rebuilding: this only ever runs before the
                # far end has said a word.
                self._in = bytearray()
                self._out = bytearray()
                self._gen = self._session()
                self._seq_in = self._seq_out = 0
                self._c2s = self._s2c = None
                self._mac_out = self._mac_in = None
                self._up = False
                self._sock = s
                self._addr = addr
                self._deadline = _now() + CONNECT_MS
                self.state = "connect"
                return True
            except OSError as e:
                try:
                    s.close()
                except Exception:                       # noqa: BLE001
                    pass
                self._tried.append("%s (%s)" % (_addr_text(addr), _why(e)))
        self._fail("cannot reach %s port %d - tried %s" %
                   (self.host, self.port,
                    _tried_text(self._tried) or "nothing"))
        return False

    def _writable(self):
        if select is None:
            return True
        p = select.poll()
        p.register(self._sock, select.POLLOUT)
        return bool(p.poll(0))

    def _pump_socket(self):
        s = self._sock
        if s is None:
            return
        if self.state == "connect":
            if not self._writable():
                # A candidate that never answers must not hold the app
                # for ever: an unreachable IP does not refuse, it says
                # nothing at all, which is exactly what a stale mDNS
                # answer for a machine that has moved looks like.
                if _now() > self._deadline:
                    try:
                        s.close()
                    except Exception:                   # noqa: BLE001
                        pass
                    self._sock = None
                    self._tried.append("%s (no answer)" %
                                       _addr_text(self._addr))
                    self._start_next()
                return
            self.state = "kex"
        try:
            b = s.read(4096) if hasattr(s, "read") else s.recv(4096)
        except OSError as e:
            b = None
            if e.args[0] not in (11, 35, 115, 119, 10035, -1, -2):
                raise
        if b:
            self._in.extend(b)
            # The far end has said something, so this address is the
            # right one — from here a failure is a failure and not a
            # reason to go looking at the next candidate.
            self._up = True
        elif b == b"":
            raise SSHError("connection closed by %s" % self.host)
        if self._out:
            try:
                n = s.write(bytes(self._out)) if hasattr(s, "write") \
                    else s.send(bytes(self._out))
                if n:
                    self._out = self._out[n:]
            except OSError as e:
                if e.args[0] not in (11, 35, 115, 119, 10035, -1, -2):
                    raise

    def poll(self):
        """Advance the connection. Safe to call after failure or close —
        an app's frame() should not have to guard it."""
        if self.state in ("failed", "closed") or self._sock is None:
            return
        try:
            self._pump_socket()
            if self.state != "connect":
                # STEP UNTIL IT WOULD BLOCK, not once — and this is a
                # throughput decision, not a tidy-up. One step per frame
                # means one PACKET per frame, so a 32 KB packet at 60 fps
                # caps a transfer at about 2 MB/s in theory and far less
                # in practice, on a link that is nowhere near the
                # bottleneck. The generator yields WITHOUT consuming when
                # it needs more bytes than have arrived, so "the input
                # buffer stopped shrinking" is exactly the signal that it
                # is waiting on the network again.
                #
                # The count is a ceiling rather than a target: a fast
                # server with a lot to say must not be able to hold the
                # frame loop indefinitely, because the whole promise here
                # is that the picture keeps moving.
                for _ in range(64):
                    before = len(self._in)
                    next(self._gen)
                    if not self._in or len(self._in) >= before:
                        break
                self._step_jobs()
                self._pump_socket()     # flush what this frame produced
        except StopIteration:
            self.close()
        except HostKeyChanged as e:
            self.error = e
            self._fail("host key for %s CHANGED - not connecting" % self.host)
        except OSError as e:
            # **A CANDIDATE THAT DIES BEFORE THE SERVER HAS SAID ANYTHING
            # IS THE WRONG ADDRESS, NOT A DEAD HOST.** A non-blocking
            # connect reports refusal LATER — the socket simply becomes
            # writable and the first write raises — so this is where
            # "connection refused" actually lands, and `create.local`
            # answering with two IPv4 addresses is exactly the case where
            # the second one is the live one.
            if not self._up and self._cands:
                try:
                    if self._sock is not None:
                        self._sock.close()
                except Exception:                       # noqa: BLE001
                    pass
                self._sock = None
                self._tried.append("%s (%s)" % (_addr_text(self._addr),
                                                _why(e)))
                self._start_next()
                return
            if not self._up:
                # The last address, and it never got a word out of the
                # server: name the host and every address tried, because
                # "nothing is listening there" on its own does not say
                # WHERE, and with mDNS the answer is usually that one of
                # the addresses is stale.
                self._tried.append("%s (%s)" % (_addr_text(self._addr),
                                                _why(e)))
                self._fail("cannot reach %s port %d - tried %s" %
                           (self.host, self.port, _tried_text(self._tried)))
                return
            self._fail(_why(e))
        except Exception as e:                          # noqa: BLE001
            self._fail("%s" % (e,))

    def _step_jobs(self):
        for job in list(self._jobs):
            try:
                next(job)
            except StopIteration:
                self._jobs.remove(job)
            except Exception as e:                      # noqa: BLE001
                self._jobs.remove(job)
                self._fail("%s" % (e,))

    def spawn(self, gen):
        """Run a protocol generator (an SCP transfer) alongside the
        session, stepped by the same poll()."""
        self._jobs.append(gen)
        return gen

    def _fail(self, why):
        if self.state != "failed":
            self.state = "failed"
            if self.error is None:
                self.error = why
        self._shut()

    def _shut(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:                           # noqa: BLE001
                pass
            self._sock = None

    def close(self):
        if self.state not in ("failed",):
            self.state = "closed"
        for ch in self._chans.values():
            ch.closed = True
        self._shut()

    # ------------------------------------------------- packet layer
    def _need(self, n):
        """The one place anything waits. Everything above is `yield
        from` this, all the way up to the session."""
        while len(self._in) < n:
            yield
        b = bytes(self._in[:n])
        self._in = self._in[n:]
        return b

    def _line(self):
        """A CRLF line, for the version exchange — the only part of SSH
        that is text."""
        while True:
            i = self._in.find(b"\n")
            if i >= 0:
                line = bytes(self._in[:i])
                self._in = self._in[i + 1:]
                return line.rstrip(b"\r").decode("utf-8", "replace")
            if len(self._in) > 8192:
                raise SSHError("no SSH banner from %s" % self.host)
            yield

    def _send(self, payload):
        """Frame, pad, encrypt and MAC one packet into the out buffer.

        The padding is random because RFC 4253 says so and it costs
        nothing; the length rule is that 4 + 1 + payload + padding must
        be a multiple of the cipher block size (8 before there is a
        cipher), with at least 4 bytes of padding.
        """
        block = 16 if self._c2s else 8
        n = 5 + len(payload)
        pad = block - (n % block)
        if pad < 4:
            pad += block
        pkt = (_u32(1 + len(payload) + pad) + bytes([pad]) + payload +
               sshcrypt.random_bytes(pad))
        if self._c2s is None:
            self._out.extend(pkt)
        else:
            mac = self._mac_out.mac(_u32(self._seq_out) + pkt)
            self._out.extend(self._c2s.crypt(pkt))
            self._out.extend(mac)
        self._seq_out = (self._seq_out + 1) & 0xFFFFFFFF

    def _read_packet(self):
        if self._s2c is None:
            head = yield from self._need(4)
            ln = int.from_bytes(head, "big")
            if ln < 8 or ln > MAX_PACKET:
                raise SSHError("bad packet length %d" % ln)
            body = yield from self._need(ln)
            raw = head + body
        else:
            # The length is inside the ciphertext, so one block has to be
            # decrypted before we know how much more to wait for.
            first = yield from self._need(16)
            dec = self._s2c.crypt(first)
            ln = int.from_bytes(dec[:4], "big")
            if ln < 8 or ln > MAX_PACKET or (ln + 4) % 16:
                raise SSHError("bad packet length %d" % ln)
            rest = yield from self._need(ln + 4 - 16)
            dec += self._s2c.crypt(rest)
            mac = yield from self._need(self._mac_in.SIZE)
            want = self._mac_in.mac(_u32(self._seq_in) + dec)
            if mac != want:
                raise SSHError("MAC mismatch - stream corrupt or tampered")
            raw = dec
        self._seq_in = (self._seq_in + 1) & 0xFFFFFFFF
        pad = raw[4]
        return raw[5:len(raw) - pad]

    # ----------------------------------------------------- the session
    def _session(self):
        # -- version exchange. The server may send any number of
        # informational lines before its banner; only the SSH- one counts.
        self._out.extend((VERSION + "\r\n").encode())
        while True:
            line = yield from self._line()
            if line.startswith("SSH-"):
                self._ver_s = line
                break
        if not self._ver_s.startswith("SSH-2.0"):
            raise SSHError("server speaks %s, not SSH-2.0" % self._ver_s)

        yield from self._kex()
        self.state = "auth"
        yield from self._auth()
        self.state = "ready"

        # -- the dispatch loop: everything after auth is channels.
        while True:
            pkt = yield from self._read_packet()
            self._dispatch(pkt)

    # ------------------------------------------------------------ kex
    def _algs(self):
        # Host key algorithms are offered in the order we most want them,
        # and every one on this list is one `_verify_hostkey` can check.
        return (
            ["curve25519-sha256", "curve25519-sha256@libssh.org"],
            ["rsa-sha2-256", "rsa-sha2-512", "ssh-ed25519"],
            ["aes128-ctr", "aes256-ctr"],
            ["hmac-sha2-256"],
            ["none"],
        )

    def _kex(self):
        kex, hostkey, cipher, mac, comp = self._algs()
        body = (bytes([MSG_KEXINIT]) + sshcrypt.random_bytes(16) +
                _namelist(kex) + _namelist(hostkey) +
                _namelist(cipher) + _namelist(cipher) +
                _namelist(mac) + _namelist(mac) +
                _namelist(comp) + _namelist(comp) +
                _namelist([]) + _namelist([]) +
                b"\x00" + _u32(0))
        self._kexinit_c = body
        self._send(body)

        while True:
            pkt = yield from self._read_packet()
            if pkt and pkt[0] == MSG_KEXINIT:
                break
            self._dispatch(pkt)
        self._kexinit_s = pkt

        r = Reader(pkt, 17)                     # past msg byte + cookie
        s_kex = r.name_list()
        s_hostkey = r.name_list()
        s_c2s = r.name_list()
        s_s2c = r.name_list()
        s_mac_c2s = r.name_list()
        s_mac_s2c = r.name_list()

        def pick(ours, theirs, what):
            for a in ours:
                if a in theirs:
                    return a
            raise SSHError("no %s in common (server offers %s)" %
                           (what, ", ".join(theirs[:6])))

        pick(kex, s_kex, "key exchange")
        hk_alg = pick(hostkey, s_hostkey, "host key algorithm")
        enc_out = pick(cipher, s_c2s, "cipher")
        enc_in = pick(cipher, s_s2c, "cipher")
        mac_out = pick(mac, s_mac_c2s, "MAC")
        mac_in = pick(mac, s_mac_s2c, "MAC")

        # -- ECDH
        priv, pub = sshcrypt.x25519_keypair()
        self._send(bytes([MSG_KEX_ECDH_INIT]) + _string(pub))
        while True:
            pkt = yield from self._read_packet()
            if pkt and pkt[0] == MSG_KEX_ECDH_REPLY:
                break
            self._dispatch(pkt)

        r = Reader(pkt, 1)
        k_s = r.string()                        # host key blob
        q_s = r.string()                        # server ephemeral public
        sig = r.string()
        shared = sshcrypt.x25519(priv, q_s)
        k = int.from_bytes(shared, "big")

        h = sshcrypt.sha256(
            _string(VERSION) + _string(self._ver_s) +
            _string(self._kexinit_c) + _string(self._kexinit_s) +
            _string(k_s) + _string(pub) + _string(q_s) + _mpint(k))

        self.host_key = k_s
        self.fingerprint = _fingerprint(k_s)
        self._verify_hostkey(hk_alg, k_s, sig, h)

        if self._session_id is None:
            self._session_id = h

        self._send(bytes([MSG_NEWKEYS]))
        while True:
            pkt = yield from self._read_packet()
            if pkt and pkt[0] == MSG_NEWKEYS:
                break
            self._dispatch(pkt)

        self._derive(k, h, enc_out, enc_in, mac_out, mac_in)

    def _derive(self, k, h, enc_out, enc_in, mac_out, mac_in):
        """RFC 4253 s7.2. Six keys off one hash, distinguished only by a
        letter — and the letters are per DIRECTION, so getting A and B
        the wrong way round gives a connection that encrypts fine and
        cannot be read by anyone, including the server."""
        km = _mpint(k) + h

        sid = self._session_id or h
        def key(letter, size):
            # K1 = HASH(K||H||X||session_id); then K_{n+1} = HASH(K||H||K1..Kn)
            out = sshcrypt.sha256(km + letter + sid)
            while len(out) < size:
                out += sshcrypt.sha256(km + out)
            return out[:size]

        ksize = 16 if enc_out == "aes128-ctr" else 32
        ksize_in = 16 if enc_in == "aes128-ctr" else 32
        self._c2s = sshcrypt.AesCtr(key(b"C", ksize), key(b"A", 16))
        self._s2c = sshcrypt.AesCtr(key(b"D", ksize_in), key(b"B", 16))
        self._mac_out = sshcrypt.HmacSha256(key(b"E", 32))
        self._mac_in = sshcrypt.HmacSha256(key(b"F", 32))

    def _verify_hostkey(self, alg, blob, sig, h):
        r = Reader(blob)
        kind = r.string().decode()
        sr = Reader(sig)
        sig_alg = sr.string().decode()
        sig_bytes = sr.string()

        ok = False
        if kind == "ssh-rsa":
            e = r.mpint()
            n = r.mpint()
            digest = "sha512" if sig_alg == "rsa-sha2-512" else "sha256"
            ok = sshcrypt.rsa_verify(n, e, sig_bytes, h, digest)
        elif kind == "ssh-ed25519":
            ok = sshcrypt.ed25519_verify(r.string(), sig_bytes, h)
        else:
            raise SSHError("unsupported host key type %s" % kind)
        if not ok:
            raise SSHError("host key signature is INVALID - refusing %s" %
                           self.host)
        if self.known_hosts:
            _check_known(self.host, self.port, self.fingerprint,
                         self.accept_new)

    # ----------------------------------------------------------- auth
    def _auth(self):
        self._send(bytes([MSG_SERVICE_REQUEST]) + _string("ssh-userauth"))
        while True:
            pkt = yield from self._read_packet()
            if pkt and pkt[0] == MSG_SERVICE_ACCEPT:
                break
            self._dispatch(pkt)

        # The `none` probe is not optional politeness: it is how the
        # server is asked which methods it will even consider, and the
        # answer is what lets the app say "this server wants a key"
        # instead of "authentication failed".
        ok = yield from self._try_auth("none", b"")
        if ok:
            return

        if self.key:
            ok = yield from self._auth_publickey()
            if ok:
                return
        if self.password is not None and "password" in self.auth_methods:
            ok = yield from self._try_auth(
                "password", b"\x00" + _string(self.password))
            if ok:
                return
        if self.password is not None and "keyboard-interactive" in \
                self.auth_methods and "password" not in self.auth_methods:
            ok = yield from self._auth_kbdint()
            if ok:
                return
        raise SSHError("authentication failed (server accepts: %s)" %
                       (", ".join(self.auth_methods) or "nothing we offer"))

    def _try_auth(self, method, payload):
        self._send(bytes([MSG_USERAUTH_REQUEST]) + _string(self.user) +
                   _string("ssh-connection") + _string(method) + payload)
        while True:
            pkt = yield from self._read_packet()
            t = pkt[0]
            if t == MSG_USERAUTH_SUCCESS:
                return True
            if t == MSG_USERAUTH_FAILURE:
                r = Reader(pkt, 1)
                self.auth_methods = r.name_list()
                return False
            if t == MSG_USERAUTH_BANNER:
                self.banner = Reader(pkt, 1).string().decode(
                    "utf-8", "replace")
                continue
            self._dispatch(pkt)

    def _auth_kbdint(self):
        """keyboard-interactive, answered as though it were a password.

        Servers with `PasswordAuthentication no` but PAM enabled offer
        only this, and refusing to play would mean telling somebody their
        correct password is wrong. Only the single-prompt case is
        answered — anything else is a real challenge (a token, a 2FA
        code) that this has no way to ask for.
        """
        self._send(bytes([MSG_USERAUTH_REQUEST]) + _string(self.user) +
                   _string("ssh-connection") +
                   _string("keyboard-interactive") + _string("") +
                   _string(""))
        while True:
            pkt = yield from self._read_packet()
            t = pkt[0]
            if t == MSG_USERAUTH_SUCCESS:
                return True
            if t == MSG_USERAUTH_FAILURE:
                self.auth_methods = Reader(pkt, 1).name_list()
                return False
            if t == 60:                 # SSH_MSG_USERAUTH_INFO_REQUEST
                r = Reader(pkt, 1)
                r.string()              # name
                r.string()              # instruction
                r.string()              # language
                n = r.u32()
                answers = _u32(n)
                for _ in range(n):
                    r.string()          # prompt text
                    r.bool()            # echo
                    answers += _string(self.password or "")
                self._send(bytes([61]) + answers)
                continue
            if t == MSG_USERAUTH_BANNER:
                self.banner = Reader(pkt, 1).string().decode(
                    "utf-8", "replace")
                continue
            self._dispatch(pkt)

    def _auth_publickey(self):
        key = self.key
        if isinstance(key, str):
            key = parse_private_key(key, self.key_password)
        if key.get("type") != "ssh-rsa":
            raise SSHError("this build can only sign with an RSA key "
                           "(that one is %s) - use a password" %
                           key.get("type"))
        n, e, d = key["n"], key["e"], key["d"]
        blob = _string("ssh-rsa") + _mpint(e) + _mpint(n)
        alg = "rsa-sha2-256"
        # The signed data is the session id followed by the request
        # itself, which is what stops a captured signature being replayed
        # into a different session.
        req = (_string(self.user) + _string("ssh-connection") +
               _string("publickey") + b"\x01" + _string(alg) + _string(blob))
        sig_data = _string(self._session_id) + bytes(
            [MSG_USERAUTH_REQUEST]) + req
        sig = _string(alg) + _string(_rsa_sign(n, d, sig_data))
        ok = yield from self._try_auth("publickey", b"\x01" + _string(alg) +
                                       _string(blob) + _string(sig))
        return ok

    # ------------------------------------------------------- dispatch
    def _dispatch(self, pkt):
        if not pkt:
            return
        t = pkt[0]
        if t in (MSG_IGNORE, MSG_DEBUG, MSG_EXT_INFO, MSG_UNIMPLEMENTED):
            return
        if t == MSG_DISCONNECT:
            r = Reader(pkt, 1)
            r.u32()
            raise SSHError("server closed: %s" %
                           r.string().decode("utf-8", "replace"))
        if t == MSG_USERAUTH_BANNER:
            self.banner = Reader(pkt, 1).string().decode("utf-8", "replace")
            return
        if t == MSG_GLOBAL_REQUEST:
            r = Reader(pkt, 1)
            r.string()
            if r.bool():
                self._send(bytes([MSG_REQUEST_FAILURE]))
            return
        if t == MSG_KEXINIT:
            # A server asking to rekey mid-session. Honouring it properly
            # means running the whole exchange again from inside the
            # dispatch loop; until that exists, say so plainly rather
            # than let the stream desynchronise a few packets later.
            raise SSHError("server asked to rekey - not supported yet")
        if t < MSG_CHANNEL_OPEN:
            return

        r = Reader(pkt, 1)
        cid = r.u32()
        ch = self._chans.get(cid)
        if ch is None:
            return
        if t == MSG_CHANNEL_OPEN_CONFIRMATION:
            ch.remote_id = r.u32()
            ch._win_out = r.u32()
            r.u32()
            ch.ready = True
        elif t == MSG_CHANNEL_OPEN_FAILURE:
            r.u32()
            ch.failed = r.string().decode("utf-8", "replace")
            ch.closed = True
        elif t == MSG_CHANNEL_WINDOW_ADJUST:
            ch._win_out += r.u32()
        elif t == MSG_CHANNEL_DATA:
            ch._in.extend(r.string())
        elif t == MSG_CHANNEL_EXTENDED_DATA:
            r.u32()                     # data type: 1 is stderr
            ch._err.extend(r.string())
        elif t == MSG_CHANNEL_EOF:
            ch.eof = True
        elif t == MSG_CHANNEL_CLOSE:
            if not ch.closed:
                ch.close()
            ch.closed = True
        elif t == MSG_CHANNEL_REQUEST:
            kind = r.string().decode()
            want = r.bool()
            if kind == "exit-status":
                ch.exit_status = r.u32()
            if want:
                self._send(bytes([MSG_CHANNEL_SUCCESS]) +
                           _u32(ch.remote_id or 0))
        elif t == MSG_CHANNEL_SUCCESS:
            ch._reply = True
        elif t == MSG_CHANNEL_FAILURE:
            ch._reply = False

    # -------------------------------------------------------- channels
    def open_session(self):
        """Returns a Channel at once; it becomes `.ready` a round trip
        later. A generator wanting to use it does `yield from
        ssh.wait(ch)`."""
        cid = self._next_id
        self._next_id += 1
        ch = Channel(self, cid)
        self._chans[cid] = ch
        self._send(bytes([MSG_CHANNEL_OPEN]) + _string("session") +
                   _u32(cid) + _u32(WINDOW) + _u32(CHUNK))
        return ch

    def wait(self, ch):
        while not ch.ready and not ch.closed:
            yield
        if ch.failed:
            raise SSHError("channel refused: %s" % ch.failed)
        if ch.closed and not ch.ready:
            raise SSHError("channel closed before it opened")


def _rsa_sign(n, d, msg):
    """PKCS#1 v1.5 over SHA-256 — the signature `rsa-sha2-256` names."""
    k = (sshcrypt.bits(n) + 7) // 8
    t = sshcrypt._SHA256_PREFIX + sshcrypt.sha256(msg)
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


# ------------------------------------------------------- known hosts
# One file of plain Python in the user's directory, prefs.py's format and
# prefs.py's reason: this machine has an editor, so a trust store you can
# `edit()` and delete a line out of beats one that needs a tool.

KNOWN_FILE = "ssh_known.py"


def _known_load():
    try:
        with open(KNOWN_FILE) as f:
            src = f.read()
    except OSError:
        return {}
    ns = {}
    try:
        exec(src, ns)
    except Exception:                                   # noqa: BLE001
        return {}
    got = ns.get("HOSTS")
    return got if isinstance(got, dict) else {}


def _known_save(hosts):
    try:
        with open(KNOWN_FILE, "w") as f:
            f.write("# Host keys this Tulip has seen. Delete a line to "
                    "forget one.\n")
            f.write("HOSTS = {\n")
            for k in sorted(hosts):
                f.write("    %r: %r,\n" % (k, hosts[k]))
            f.write("}\n")
        import fs
        fs.sync()
    except Exception:                                   # noqa: BLE001
        pass


def _check_known(host, port, fp, accept_new):
    key = host if port == 22 else "%s:%d" % (host, port)
    hosts = _known_load()
    old = hosts.get(key)
    if old is None:
        if not accept_new:
            raise SSHError("unknown host %s (%s)" % (host, fp))
        hosts[key] = fp
        _known_save(hosts)
        return
    if old != fp:
        raise HostKeyChanged(key, old, fp)


def forget_host(host, port=22):
    key = host if port == 22 else "%s:%d" % (host, port)
    hosts = _known_load()
    if key in hosts:
        del hosts[key]
        _known_save(hosts)
        return True
    return False


# --------------------------------------------------------- key files
def _der_ints(b, pos, count):
    """Just enough ASN.1 to walk a PKCS#1 RSA key: every field in one is
    an INTEGER, so nothing here needs a general DER parser."""
    out = []
    for _ in range(count):
        if b[pos] != 0x02:
            raise SSHError("not an ASN.1 INTEGER in the key")
        pos += 1
        n = b[pos]
        pos += 1
        if n & 0x80:
            k = n & 0x7F
            n = int.from_bytes(b[pos:pos + k], "big")
            pos += k
        out.append(int.from_bytes(b[pos:pos + n], "big"))
        pos += n
    return out, pos


def _der_seq(b, pos):
    if b[pos] != 0x30:
        raise SSHError("not an ASN.1 SEQUENCE in the key")
    pos += 1
    n = b[pos]
    pos += 1
    if n & 0x80:
        k = n & 0x7F
        pos += k
    return pos


def parse_private_key(text, password=None):
    """An OpenSSH or PEM private key file, as a dict.

    Only the UNENCRYPTED forms are read. An encrypted OpenSSH key is
    protected with bcrypt-pbkdf, which is Blowfish run thousands of times
    — pure Python would take minutes on the P4 and the answer is to
    decrypt it once on a real computer, so this says exactly that instead
    of pretending.
    """
    import binascii
    if "\n" not in text and len(text) < 512:
        try:
            with open(text) as f:                       # a path, not a key
                text = f.read()
        except OSError as e:
            raise SSHError("cannot read key file: %s" % e)

    if "ENCRYPTED" in text or "bcrypt" in text:
        raise SSHError("that key is passphrase-encrypted; this build "
                       "cannot decrypt one")

    lines = [ln.strip() for ln in text.strip().split("\n")]
    body = "".join(ln for ln in lines if ln and not ln.startswith("-----"))
    try:
        raw = binascii.a2b_base64(body)
    except Exception:                                   # noqa: BLE001
        raise SSHError("key file is not valid base64")

    if text.lstrip().startswith("-----BEGIN RSA PRIVATE KEY"):
        pos = _der_seq(raw, 0)
        (ver,), pos = _der_ints(raw, pos, 1)
        (n, e, d), pos = _der_ints(raw, pos, 3)
        return {"type": "ssh-rsa", "n": n, "e": e, "d": d}

    if raw.startswith(b"openssh-key-v1\x00"):
        r = Reader(raw, 15)
        cipher = r.string().decode()
        r.string()                                      # kdfname
        r.string()                                      # kdfoptions
        if cipher != "none":
            raise SSHError("that key is passphrase-encrypted; this build "
                           "cannot decrypt one")
        nkeys = r.u32()
        for _ in range(nkeys):
            r.string()                                  # public keys
        priv = Reader(r.string())
        priv.u32()
        priv.u32()                                      # two check ints
        kind = priv.string().decode()
        if kind == "ssh-rsa":
            n = priv.mpint()
            e = priv.mpint()
            d = priv.mpint()
            return {"type": "ssh-rsa", "n": n, "e": e, "d": d}
        return {"type": kind}

    if text.lstrip().startswith("-----BEGIN PRIVATE KEY"):
        # PKCS#8: an AlgorithmIdentifier then the PKCS#1 key as an
        # OCTET STRING. Walk to the first nested SEQUENCE.
        i = raw.find(b"\x30\x82", 8)
        if i > 0:
            pos = _der_seq(raw, i)
            (ver,), pos = _der_ints(raw, pos, 1)
            (n, e, d), pos = _der_ints(raw, pos, 3)
            return {"type": "ssh-rsa", "n": n, "e": e, "d": d}

    raise SSHError("unrecognised private key format")


# ---------------------------------------------------------------- SCP
# The classic rcp-over-exec protocol (the one `scp -t` / `scp -f` speak).
# OpenSSH 9 moved its own CLIENT onto SFTP and calls this legacy, but the
# remote `scp` binary still implements it everywhere, and it is a tenth
# of the code SFTP would be: five message types, and every step is
# acknowledged by a single byte.

def _ack(ch):
    """Read one status byte. 0 is fine; 1 and 2 carry a message the
    server wants shown, and passing that through verbatim is the
    difference between "scp failed" and "no such directory"."""
    while True:
        b = ch.recv(1)
        if b:
            break
        if ch.closed or ch.eof:
            raise SSHError("connection closed during transfer")
        yield
    if b[0] == 0:
        return
    msg = bytearray()
    while True:
        c = ch.recv(1)
        if not c:
            if ch.closed or ch.eof:
                break
            yield
            continue
        if c == b"\n":
            break
        msg.extend(c)
    raise SSHError(bytes(msg).decode("utf-8", "replace").strip() or
                   "remote refused the transfer")


def _drain(ch, n):
    """Wait for n bytes off the channel, letting frames happen."""
    buf = bytearray()
    while len(buf) < n:
        b = ch.recv(n - len(buf))
        if b:
            buf.extend(b)
            continue
        if ch.closed or (ch.eof and not b):
            raise SSHError("connection closed during transfer")
        yield
    return bytes(buf)


def _send_all(ch, data):
    """A channel's window is finite, so a big file is handed over as the
    server makes room rather than in one call."""
    while data:
        n = ch.send(data)
        data = data[n:]
        if data:
            if ch.closed:
                raise SSHError("connection closed during transfer")
            yield


def put(ssh, local, remote, on_done=None, on_progress=None, mode=0o644):
    """Copy a local file to the remote host. A generator — `ssh.spawn` it.

    `remote` is the destination PATH, and the file is written under the
    name it already has if that path is a directory, which is scp's own
    behaviour and what the files app wants.
    """
    ch = None
    try:
        try:
            f = open(local, "rb")
        except OSError as e:
            raise SSHError("cannot read %s: %s" % (local, e))
        try:
            f.seek(0, 2)
            size = f.tell()
            f.seek(0)
        except OSError:
            size = len(f.read())
            f.seek(0)

        name = local.rsplit("/", 1)[-1]
        ch = ssh.open_session()
        yield from ssh.wait(ch)
        yield from ch.exec("scp -t %s" % _quote(remote))
        yield from _ack(ch)

        yield from _send_all(ch, ("C%04o %d %s\n" % (mode, size,
                                                     name)).encode())
        yield from _ack(ch)

        sent = 0
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            yield from _send_all(ch, block)
            sent += len(block)
            if on_progress:
                on_progress(sent, size)
        f.close()

        yield from _send_all(ch, b"\x00")
        yield from _ack(ch)
        ch.send_eof()
        ch.close()
        if on_done:
            on_done(None, sent)
    except Exception as e:                              # noqa: BLE001
        if ch is not None:
            ch.close()
        if on_done:
            on_done(e, 0)
        else:
            raise


def get(ssh, remote, local, on_done=None, on_progress=None):
    """Copy a remote file here. The mirror of put(), and the acks run the
    other way: we are the sink, so we send the zero bytes."""
    ch = None
    try:
        ch = ssh.open_session()
        yield from ssh.wait(ch)
        yield from ch.exec("scp -f %s" % _quote(remote))
        yield from _send_all(ch, b"\x00")

        header = bytearray()
        while True:
            b = ch.recv(1)
            if not b:
                if ch.closed or ch.eof:
                    raise SSHError("no such file on the server")
                yield
                continue
            if b == b"\n":
                break
            header.extend(b)
        head = bytes(header).decode("utf-8", "replace")
        if head[:1] in ("\x01", "\x02"):
            raise SSHError(head[1:].strip() or "remote refused")
        if not head.startswith("C"):
            raise SSHError("unexpected reply from scp: %r" % head[:40])
        parts = head.split(" ", 2)
        size = int(parts[1])

        yield from _send_all(ch, b"\x00")
        try:
            f = open(local, "wb")
        except OSError as e:
            raise SSHError("cannot write %s: %s" % (local, e))
        got = 0
        while got < size:
            want = min(CHUNK, size - got)
            block = ch.recv(want)
            if not block:
                if ch.closed:
                    f.close()
                    raise SSHError("connection closed during transfer")
                yield
                continue
            f.write(block)
            got += len(block)
            if on_progress:
                on_progress(got, size)
        f.close()
        yield from _drain(ch, 1)                        # the trailing NUL
        yield from _send_all(ch, b"\x00")
        ch.close()
        try:
            import fs
            fs.sync()
        except Exception:                               # noqa: BLE001
            pass
        if on_done:
            on_done(None, got)
    except Exception as e:                              # noqa: BLE001
        if ch is not None:
            ch.close()
        if on_done:
            on_done(e, 0)
        else:
            raise


def run(ssh, cmd, on_done=None):
    """Run one command and collect its output. This is what the files
    app's remote listing is built on — `ls -la` is a perfectly good
    directory protocol when the alternative is implementing SFTP."""
    ch = None
    try:
        ch = ssh.open_session()
        yield from ssh.wait(ch)
        yield from ch.exec(cmd)
        out = bytearray()
        err = bytearray()
        # **EOF IS NOT THE END, AND THAT COST AN EXIT STATUS.** OpenSSH
        # sends `exit-status` as a channel REQUEST, and it may follow the
        # EOF rather than precede it — so breaking the moment the stream
        # ends collects all the output and then reports `None` for how
        # the command actually went. Whether it happens depends purely on
        # how many packets one poll() drained, which is why it passed
        # under CPython's slower loop and failed on the first real
        # MicroPython run. Wait for CLOSE, or for EOF with the status
        # genuinely in hand.
        while True:
            b = ch.recv()
            if b:
                out.extend(b)
            e = ch.recv_err()
            if e:
                err.extend(e)
            if ch.closed:
                break
            if ch.eof and ch.exit_status is not None and not b and not e:
                break
            yield
        out.extend(ch.recv())
        err.extend(ch.recv_err())
        status = ch.exit_status
        ch.close()
        if on_done:
            on_done(None, bytes(out), bytes(err), status)
    except Exception as e:                              # noqa: BLE001
        if ch is not None:
            ch.close()
        if on_done:
            on_done(e, b"", b"", None)
        else:
            raise


def _quote(path):
    """A remote path goes through the server's SHELL, so anything odd in
    it has to survive that. Single quotes with the escape-and-reopen
    trick for embedded ones is the only form that needs no character
    class to be right."""
    return "'" + path.replace("'", "'\\''") + "'"
