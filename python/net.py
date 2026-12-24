"""net — fetch something off the internet without freezing the picture.

    def load():
        r = yield net.get("https://example.com")
        print(r.status, r.text)
    task.run(load())

    net.get("https://example.com", done=lambda r: print(r.status))  # or so

WHY THIS EXISTS, measured rather than assumed. `requests.get()` is frozen
into every build and works the moment wifi says "on" — but it BLOCKS, and
on the P4X a 559-byte HTTPS page costs **384 ms**: DNS 41, TCP connect
20, and ~320 for the TLS handshake and transfer. At 60 fps that is
twenty-three frames of a picture that does not move. Fine at the REPL,
fine in a button handler if you accept the pause, and ruinous in a
`frame()` — which is where an app will eventually put it.

So this is the same request, taken in slices, driven from tulip2's tick.
The socket is non-blocking, `SSLContext.wrap_socket(...,
do_handshake_on_connect=False)` lets the TLS handshake be pumped rather
than waited on, and each `poll()` does whatever will not block and
returns. A Request has `done()` and `value()`, which is task.py's entire
yieldable protocol, so it drops straight into a generator.

**DNS DOES NOT BLOCK EITHER, and it took a thread.** `getaddrinfo` is a
blocking C call with no incremental form in MicroPython, and a lookup
measured 41 ms on the P4X: two or three dropped frames, once per host.
So `lookup()` below runs it on a `_thread` and the request waits in its
"dns" state, polled like every other. It is the one thread in this
module and it touches nothing but its own three-slot list. Where there
is no `_thread`, or one will not start, the call is made in line as it
always was.

WHY IT LOOKS LIKE THIS. tulipcc solved the same problem for WEB, where
there is no choice at all — a browser has no sockets, only `fetch`, and
the VM must never suspend. Its answer was `js.fetch(...).then(...)`, a
callback. So `get(url, done=fn)` returning something yieldable is not
merely the non-blocking shape on device; it is the only shape web can
implement, which makes it the one to write apps against if the same code
is ever to run on both. The web build would swap this module's body for
a `fetch` wrapper and nothing above it would notice.
"""
import sys
import time

# A browser has NO SOCKETS. It has `fetch`, which is a promise, which is
# a callback — so the web branch below is a different implementation of
# the same three methods rather than a shim over this one. That the two
# meet at `done()`/`value()`/`then()` is the whole reason the API was
# shaped this way; see the note at the bottom of the file.
WEB = sys.platform == "webassembly"
# ...and WINDOWS has no socket module either (MicroPython's windows port
# does not build one), so it has a backend of its own: drivers/winhttp.c,
# a thread per request in C, polled like a socket and finished like fetch.
WIN = sys.platform == "win32"

if WEB or WIN:
    socket = None
    ssl = None
else:
    import socket
    try:
        import ssl
    except ImportError:
        ssl = None

# How long a whole request may take before it is called failed. Long
# enough for a slow server on a slow link, short enough that a dead
# address does not sit in "running" for ever.
#
# **IT IS A DEFAULT, NOT A LIMIT**, and it has to be, because "slow
# server" has two very different meanings. Fetching a page is a second
# and this number is generous; asking a model to WRITE something is
# twenty to thirty (measured: 18.1 s deployed, 33.5 s local, for one
# small app), and 15 s aborts every one of them client-side before the
# answer arrives. That is what Tulip Friend's first run hit — the
# request never failed at the server at all.
#
# So a caller that knows its own request is slow says so. Nothing else
# has to change: the caps below are about a dead address, and a caller
# passing a bigger number is a caller who knows the difference.
TIMEOUT_MS = 15000
CHUNK = 4096                 # bytes per read; recv drains a bounded LOOP
                             # of these per poll, so this is not the rate
RECV_BUDGET_US = 8000        # per poll: a download may not hold the frame

_dns = {}                    # (host, port) -> sockaddr, for the session
_looking = {}                # (host, port) -> a lookup in flight
DNS_STACK = 8192             # the resolver thread's: lwip's getaddrinfo
                             # under MicroPython's call into it

try:
    import _thread
except ImportError:          # web, windows: neither resolves here anyway
    _thread = None

# A lookup is a LIST, [done, addr, error], and not an object: the unix
# port runs threads with no GIL, and a store into a list slot that
# already exists is one pointer write, where a new attribute on an
# instance can grow its table under the reader.
_DONE, _ADDR, _ERR = 0, 1, 2


def _resolve(lk, host, port, how):
    try:
        lk[_ADDR] = how(host, port)[0][-1]
    except Exception as e:           # noqa: BLE001 -- reported, not raised
        lk[_ERR] = repr(e)
    lk[_DONE] = True                 # last: the reader tests this one


def lookup(host, port, how=None):
    """Start resolving, or join the lookup already running for this
    host. Returns at once with a handle for `lookup_poll()`. An address
    already known this session comes back finished. `how` is the
    getaddrinfo to call, for a caller with its own socket module."""
    if how is None:
        how = socket.getaddrinfo
    key = (host, port)
    addr = _dns.get(key)
    if addr is not None:
        return [True, addr, None]
    lk = _looking.get(key)
    if lk is not None:
        return lk
    lk = [False, None, None]
    started = False
    if _thread is not None:
        try:
            old = _thread.stack_size(DNS_STACK)
            try:
                _thread.start_new_thread(_resolve, (lk, host, port, how))
                started = True
            finally:
                _thread.stack_size(old)
        except Exception:            # noqa: BLE001 -- no thread to be had
            started = False
    if not started:
        _resolve(lk, host, port, how)    # in line, the way it always was
    else:
        _looking[key] = lk
    if lk[_DONE] and lk[_ADDR] is not None:
        _dns[key] = lk[_ADDR]
    return lk


def lookup_poll(lk, host, port):
    """None while it is still looking; then (addr, None) or
    (None, error). Remembers a good answer for the session."""
    if not lk[_DONE]:
        return None
    key = (host, port)
    if _looking.get(key) is lk:
        del _looking[key]
    if lk[_ADDR] is not None:
        _dns[key] = lk[_ADDR]
    return lk[_ADDR], lk[_ERR]


class Request:
    """One transfer in flight. `done()` and `value()` make it yieldable;
    `then()` makes it a callback. Both faces, one object."""

    def __init__(self, method, url, headers=None, body=None, done=None,
                 timeout_ms=None, into=None):
        self.method = method
        self.url = url
        self.status = None
        self.headers = {}
        self.data = b""
        self.error = None
        self.finished = False
        # `into` STREAMS the body to a file instead of holding it: the
        # answer for a body bigger than the largest allocation a small
        # machine can make — a P4 pulling 9.5 MB of breaks assembled
        # 9 MB of chunks and then died joining them. On success .data
        # is None and the file at .into is the body; on failure the
        # partial file is deleted, because a torso that lists whole is
        # the bug this whole path exists to prevent.
        self.into = into
        self._into_f = None
        self._then = [done] if done else []
        self._sock = None
        self._tls = None
        self._state = "dns"
        self._out = b""
        self._buf = b""         # headers accumulate here, then body PARTS
        self._parts = []        # body chunks; joined once at the end,
        self._got = 0           # because += on a 9 MB bytes is O(n^2)
        self._hdr_done = False
        self._need = None       # Content-Length once the headers land
        self._timeout_ms = timeout_ms or TIMEOUT_MS
        self._deadline = time.ticks_add(time.ticks_ms(),
                                        timeout_ms or TIMEOUT_MS)
        self._req_headers = headers or {}
        self._body = body
        (_start_web if WEB else _start_win if WIN else _start)(self)
        _live.append(self)

    # ---- the task.py protocol ----------------------------------------
    def done(self):
        return self.finished

    def value(self):
        return self

    def then(self, fn):
        if self.finished:
            fn(self)
        else:
            self._then.append(fn)
        return self

    # ---- what a caller actually wants --------------------------------
    @property
    def text(self):
        try:
            return self.data.decode()
        except Exception:
            return ""

    def json(self):
        import json
        return json.loads(self.text)

    @property
    def ok(self):
        # error is checked FIRST: a request that got its 200 headers and
        # then timed out mid-body has a status AND an error, and calling
        # that ok is how a 9.5 MB download became a 3.7 KB file the
        # world app expanded and reported as success.
        return (self.error is None and self.status is not None
                and 200 <= self.status < 300)

    def progress(self):
        """`(bytes received, total or None)` — a progress bar's two
        numbers, live while the body streams, polled from `frame()`
        like everything else about a request.

        Total is the server's Content-Length and None where it never
        said one (chunked, or a close-delimited body) — which a bar
        must draw as activity rather than as a fraction of nothing.
        Received counts BODY bytes only, so got == total at the end is
        a fact and not a coincidence of header sizes. On WEB the body
        arrives as one arrayBuffer — fetch has no streaming here — so
        the answer jumps from nothing to everything at the end; the
        SHAPE is the same and a caller cannot tell the targets apart,
        which is this module's whole contract.
        """
        total = self._need
        if total is None:
            try:
                total = int(self.headers.get("content-length", ""))
            except ValueError:
                total = None
        return (self._got, total)

    def cancel(self):
        if WIN and getattr(self, "_win", None) is not None:
            try:
                import c_winhttp
                c_winhttp.cancel(self._win)
            except Exception:       # noqa: BLE001 -- teardown
                pass
            self._win = None
        self._fail("cancelled")

    def __repr__(self):
        return "<net %s %s %s>" % (self.method, self.url,
                                   self.error or self.status or self._state)

    # ---- internals ---------------------------------------------------
    def _finish(self):
        self.finished = True
        self._close()
        # A BODY ASKED FOR ON DISK IS DELETED UNLESS THE REQUEST WORKED,
        # and "worked" means `ok` rather than "the socket did not
        # break". `_fail` has always cleaned up a torn connection; a 404
        # went the other way — it is a perfectly complete HTTP exchange,
        # so the SERVER'S ERROR PAGE was written to the caller's path
        # and left there. What that looks like downstream is the exact
        # bug `into` exists to prevent: `worldnet.save` renames it into
        # place and somebody has an "app" that is a page of HTML saying
        # Not Found.
        #
        # Here rather than in either transport, because both reach it
        # and only one of them had the cleanup at all.
        if self.into is not None and not self.ok:
            if self._into_f is not None:
                try:
                    self._into_f.close()
                except Exception:   # noqa: BLE001 -- teardown
                    pass
                self._into_f = None
            try:
                import os
                os.remove(self.into)
            except OSError:
                pass
        cbs, self._then = self._then, []
        for fn in cbs:
            try:
                fn(self)
            except Exception as e:
                print("net: callback raised %r" % (e,))
                sys.print_exception(e)

    def _fail(self, why):
        if self.finished:
            return
        self.error = why
        if self._into_f is not None:
            try:
                self._into_f.close()
            except Exception:       # noqa: BLE001 -- teardown
                pass
            self._into_f = None
            try:
                import os
                os.remove(self.into)     # never leave a partial file
            except OSError:
                pass
        self._finish()

    def _close(self):
        for s in (self._tls, self._sock):
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
        self._tls = self._sock = None


_live = []


def busy():
    """Whether any request is still in flight. wifi.py asks this every
    frame, because on the Tab5 a transfer and the battery charger do
    not fit in one USB port at once (see CHARGE_SETTLE_MS there)."""
    return bool(_live)


def _split(url):
    if url.startswith("https://"):
        secure, rest = True, url[8:]
    elif url.startswith("http://"):
        secure, rest = False, url[7:]
    else:
        raise ValueError("net: url must be http:// or https://")
    slash = rest.find("/")
    hostport, path = (rest[:slash], rest[slash:]) if slash >= 0 else (rest, "/")
    if ":" in hostport:
        host, port = hostport.rsplit(":", 1)
        port = int(port)
    else:
        host, port = hostport, (443 if secure else 80)
    return secure, host, port, path


def _start(r):
    try:
        secure, host, port, path = _split(r.url)
    except ValueError as e:
        r._fail(str(e))
        return
    r._secure, r._host = secure, host

    r._port, r._path = port, path
    # DNS runs on a thread (lookup(), above) and the request waits in
    # its "dns" state. A host already resolved this session, or a build
    # with no threads, has its answer here and goes straight on.
    r._lookup = lookup(host, port)
    _dns_step(r)


def _dns_step(r):
    """The "dns" state: move on to connecting once the lookup lands."""
    got = lookup_poll(r._lookup, r._host, r._port)
    if got is None:
        return
    r._lookup = None
    addr, err = got
    if addr is None:
        r._fail("dns: %s" % (err,))
        return
    _connect(r, addr)


def _connect(r, addr):
    host, path = r._host, r._path

    # CONTENT-LENGTH IS BYTES, NOT CHARACTERS, and the difference is a
    # truncated request that nobody can debug from either end.
    #
    # `len()` on a str counts characters. Any non-ASCII in the body — one
    # em dash, one accent, one emoji — makes the UTF-8 encoding longer
    # than that, so the header under-declares, the server reads only as
    # many bytes as it was promised, and the last few characters are
    # simply cut off. What the server then sees is JSON with an
    # unterminated string, and what it answers is a 422 about a request
    # that was sent perfectly well.
    #
    # Found by asking Friend to change a copy of parallax.py: 35,581
    # characters, 35,635 bytes, 54 bytes of em dashes in its comments
    # that the server was never told about. Encode ONCE, up front, and
    # measure the thing that actually goes on the wire.
    payload = None
    if r._body is not None:
        payload = (r._body if isinstance(r._body, bytes)
                   else r._body.encode())
    lines = ["%s %s HTTP/1.0" % (r.method, path),
             "Host: %s" % host,
             "Connection: close"]
    for k, v in r._req_headers.items():
        lines.append("%s: %s" % (k, v))
    if payload is not None:
        lines.append("Content-Length: %d" % len(payload))
    r._out = ("\r\n".join(lines) + "\r\n\r\n").encode()
    if payload is not None:
        r._out += payload

    try:
        s = socket.socket()
        s.setblocking(False)
        try:
            s.connect(addr)
        except OSError as e:
            # EINPROGRESS is the expected answer from a non-blocking
            # connect; anything else is real.
            if e.args[0] not in (115, 119, 36, 11, -3):   # EINPROGRESS/EAGAIN
                raise
        r._sock = s
        r._state = "connect"
    except Exception as e:
        r._fail("connect: %r" % (e,))


# ------------------------------------------------------------ the web
#
# `fetch` returns a promise, and the promise's callbacks run on the JS
# event loop — which is the SAME loop that calls tulip.frame() through
# requestAnimationFrame. JS is single-threaded, so a callback can only
# land when the stack is empty, i.e. between frames: there is no window
# in which it can re-enter the VM mid-execution. That is what makes this
# safe without a lock, and it is also why the tulip2 web variant runs
# with NO ASYNCIFY — nothing here ever suspends the interpreter.
#
# The result is that `poll()` has nothing to do on web. A Request still
# reports `done()` the same way, so a task yielding one behaves
# identically; it is just the browser rather than our state machine that
# moves it along.

def _as_bytes(buf):
    """A JS ArrayBuffer -> Python bytes.

    Byte at a time, which is what tulipcc's mipweb does and is not a
    style choice: a JsProxy of a Uint8Array is not a buffer MicroPython
    can slice wholesale. Fine for a JSON reply, and worth knowing before
    you fetch a megabyte through it."""
    import js
    u8 = js.Uint8Array.new(buf)
    n = u8.length
    out = bytearray(n)
    for i in range(n):
        out[i] = u8[i]
    return bytes(out)


def _start_web(r):
    try:
        import js
    except ImportError:
        r._fail("no js module in this build")
        return
    # NO _split() here, and that is a real difference rather than a
    # shortcut: fetch resolves a RELATIVE url against the page, and a
    # relative url is the one case that is always same-origin and so
    # never blocked by CORS. Demanding a scheme would have ruled out the
    # only fetch guaranteed to work.
    opts = {"method": r.method}
    if r._req_headers:
        opts["headers"] = r._req_headers
    if r._body is not None:
        opts["body"] = r._body

    def failed(err):
        # EVERY fetch rejection arrives here as the same opaque
        # TypeError: CORS, DNS, connection refused, a server that is
        # restarting, a laptop that is offline. The browser deliberately
        # will not say which — telling a page why a cross-origin request
        # failed is itself an information leak — and the real message is
        # only ever in the devtools console.
        #
        # So this must NOT name one of them. It used to blame the
        # origin, and the first time it fired it was a server mid-deploy;
        # the message sent two people hunting a CORS bug that was not
        # there. List what it can be, shortest-odds first, and point at
        # the one place that knows.
        # Pull the name and message off the JS error rather than
        # letting a JsProxy stringify itself into "<JsProxy>". They are
        # not much — Chrome says "TypeError: Failed to fetch", Safari
        # "TypeError: Load failed" — but they do separate a refusal from
        # an abort, and a person reading a screen with no devtools has
        # nothing else at all.
        detail = ""
        try:
            detail = "%s: %s" % (err.name, err.message)
        except Exception:
            detail = str(err)
        r._fail("could not reach the server (down, restarting, network "
                "off, or the origin refused - the browser will not say "
                "which): %s" % detail)

    def got_body(buf):
        try:
            data = _as_bytes(buf)
        except Exception as e:
            r._fail("body: %r" % (e,))
            return
        # `into` MEANS THE SAME THING HERE AS ON A SOCKET, and it did
        # not: this path set `.data` and finished, so a caller that
        # asked for the body ON DISK got a request that claimed success
        # with no file at the path it named. `worldnet.save` then
        # renamed a temp that was never created — reported from the web
        # build as **"could not write it: 44"**, which is ENOENT
        # (emscripten renumbers errno; 44 is not Linux's ECHRNG) and
        # names neither the file nor the half of net.py that skipped it.
        #
        # There is no streaming to be had — fetch hands over one
        # arrayBuffer — so this is the CONTRACT rather than the saving:
        # `.data` is None and the bytes are at `.into`, which is what
        # every `into` caller is written against. The bytes are dropped
        # as soon as they are written, so the peak is the one copy the
        # browser already made plus the file, and on this target the
        # file is memory too (MEMFS/IDBFS) — `into` buys a caller
        # nothing here except working the same way it does everywhere
        # else, which is the entire point of it.
        # progress() reads _got on every target; here the body arrived
        # whole, so this is the one assignment that makes "got == total
        # at the end" true on web the way streaming makes it true on a
        # socket.
        r._got = len(data)
        if r.into is not None:
            try:
                with open(r.into, "wb") as f:
                    f.write(data)
            except OSError as e:
                r._fail("could not write %s: %s" % (r.into, e))
                return
            data = None
            r.data = None
        else:
            r.data = data
        r._finish()

    def got_head(resp):
        try:
            r.status = int(resp.status)
            # Headers is iterable in JS but awkward through a proxy;
            # take the couple every caller actually asks about.
            for k in ("content-type", "content-length"):
                v = resp.headers.get(k)
                if v is not None:
                    r.headers[k] = str(v)
            r._hdr_done = True
            resp.arrayBuffer().then(got_body, failed)
        except Exception as e:
            r._fail("response: %r" % (e,))

    try:
        import json as _json
        # options must cross as a JS object, not a Python dict
        js.fetch(r.url, js.JSON.parse(_json.dumps(opts))).then(got_head, failed)
        r._state = "fetch"
    except Exception as e:
        r._fail("fetch: %r" % (e,))


def _start_win(r):
    """Windows: hand the whole request to drivers/winhttp.c, which runs it
    on a thread of its own; _pump_win collects it."""
    import c_winhttp
    hdrs = "".join("%s: %s\r\n" % (k, v) for k, v in r._req_headers.items())
    body = r._body
    if isinstance(body, str):
        body = body.encode()          # bytes, so the length is honest
    try:
        r._win = c_winhttp.start(r.method, r.url, hdrs, body,
                                 r._timeout_ms)
        r._state = "winhttp"
    except Exception as e:
        r._fail("could not start the request: %r" % (e,))


def _pump_win(r):
    import c_winhttp
    got, total = c_winhttp.progress(r._win)
    r._got = got
    if total >= 0:
        r._need = total
    res = c_winhttp.poll(r._win)
    if res is None:
        return
    r._win = None
    status, ctype, clen, data, err = res
    if err:
        r._fail(err)
        return
    r.status = status
    if ctype:
        r.headers["content-type"] = ctype
    if clen >= 0:
        r.headers["content-length"] = str(clen)
    r._hdr_done = True
    r._got = len(data)
    # `into` means what it means everywhere: the body is at that path and
    # .data is None (the web branch's note on why this is the contract)
    if r.into is not None:
        try:
            with open(r.into, "wb") as f:
                f.write(data)
        except OSError as e:
            r._fail("could not write %s: %s" % (r.into, e))
            return
        r.data = None
    else:
        r.data = data
    r._finish()


def _pump(r):
    """Whatever will not block, then return. Never loops to completion."""
    if time.ticks_diff(time.ticks_ms(), r._deadline) > 0:
        r._fail("timed out (%d bytes in)" % (r._got or len(r._buf)))
        return

    if r._state == "dns":
        _dns_step(r)
        return

    if r._state == "connect":
        # Writable means connected. select is the portable way to ask.
        try:
            import select
            p = select.poll()
            p.register(r._sock, select.POLLOUT)
            if not p.poll(0):
                return
        except Exception:
            pass
        if r._secure:
            if ssl is None:
                r._fail("no ssl in this build")
                return
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                # No cert store on the device, so verification is off —
                # the same posture `requests` has here. Worth knowing:
                # this is encryption, not authentication.
                ctx.verify_mode = ssl.CERT_NONE
                r._tls = ctx.wrap_socket(r._sock, do_handshake_on_connect=False,
                                         server_hostname=r._host)
            except Exception as e:
                r._fail("tls: %r" % (e,))
                return
            r._state = "handshake"
        else:
            r._state = "send"
        return

    if r._state == "handshake":
        # Pumped, not waited on. MicroPython drives the handshake from
        # read/write, and EAGAIN means "not yet, ask again next frame".
        try:
            r._tls.write(b"")
            r._state = "send"
        except OSError as e:
            if e.args[0] in (11, 35, -1, -2, -6, 1, 2):    # EAGAIN / WANT_*
                return
            r._fail("tls: %r" % (e,))
        except Exception as e:
            r._fail("tls: %r" % (e,))
        return

    sock = r._tls if r._secure else r._sock

    if r._state == "send":
        try:
            n = sock.write(r._out)
        except OSError as e:
            if e.args[0] in (11, 35, -1, -2):
                return
            r._fail("send: %r" % (e,))
            return
        if n:
            r._out = r._out[n:]
        if not r._out:
            r._state = "recv"
        return

    if r._state == "recv":
        # Drain what is READY, not one chunk a frame: a single 512-byte
        # read per poll capped every transfer at ~30 KB/s, which made a
        # 9 MB World download a five-minute wait. Bounded, sshclient
        # poll()'s rule — a firehose must not hold the frame loop.
        #
        # **BOUNDED BY TIME, NOT ONLY BY COUNT.** On a fast link data is
        # always ready, so 64 reads is 256 KB per poll, and TLS decrypts
        # on this core at ~380 KB/s: measured on the P4X, a 9.5 MB World
        # download ran 75 frames in 32 s, polls averaging 420 ms and
        # peaking at 2.6 s — the mouse pointer, the task bar and every
        # app froze for the whole download. The SD writes were not it
        # (the same body into RAM and onto the card measured alike). So
        # a poll stops once RECV_BUDGET_US has gone and carries on next
        # frame; the transfer slows to ~240 KB/s and the machine keeps
        # its frame rate. The count stays as a ceiling for a desktop.
        t0 = time.ticks_us()
        for _ in range(64):
            if time.ticks_diff(time.ticks_us(), t0) > RECV_BUDGET_US:
                return
            try:
                chunk = sock.read(CHUNK)
            except OSError as e:
                if e.args[0] in (11, 35, -1, -2):
                    return
                r._fail("recv: %r" % (e,))
                return
            if chunk is None:
                return                 # non-blocking: nothing yet
            if not chunk:
                # b"" is EOF on a plain socket and AMBIGUOUS on TLS,
                # where a record boundary can read as empty. With a
                # Content-Length still unmet, believe the header and
                # keep polling (the idle deadline bounds a real early
                # close); this is what silently truncated a 9.5 MB body
                # to its first 157 bytes, with status 200 and ok=True.
                if r._need is not None and r._got < r._need:
                    return
                _assemble(r)
                r._finish()
                return
            # PROGRESS RESETS THE CLOCK: the timeout is how long a
            # transfer may STALL, not how long it may take — a slow
            # device pulling a big file must not be cut off mid-body
            # for the crime of being a slow device.
            r._deadline = time.ticks_add(time.ticks_ms(), r._timeout_ms)
            if r._hdr_done:
                _body(r, chunk)
            else:
                r._buf += chunk
                if b"\r\n\r\n" in r._buf:
                    _parse(r)
                    if r._hdr_done and r._parts:
                        first, r._parts, r._got = r._parts[0], [], 0
                        _body(r, first)
            # Content-Length met is the END: finish now rather than
            # waiting for a close some proxies never send.
            if (r._hdr_done and r._need is not None
                    and r._got >= r._need):
                _assemble(r)
                r._finish()
                return
        return


def _body(r, chunk):
    """One arrived body chunk: to the `into` file, or onto the parts
    list. Clamped to Content-Length either way, so a server that talks
    past its own header cannot pad the body."""
    if r._need is not None:
        room = r._need - r._got
        if room <= 0:
            return
        if len(chunk) > room:
            chunk = chunk[:room]
    if r.into is not None:
        if r._into_f is None:
            r._into_f = open(r.into, "wb")
        r._into_f.write(chunk)
    else:
        r._parts.append(chunk)
    r._got += len(chunk)


def _assemble(r):
    """The body, made final. Into a FILE it is a close (.data is None —
    the bytes are on disk, which is the point); in memory the chunk
    list is joined ONCE, because `buf += chunk` re-copies everything
    per append — quadratic, minutes of PSRAM memcpy for 9.5 MB on a
    P4."""
    if not r._hdr_done:
        _parse(r)
        return
    if r.into is not None:
        if r._into_f is not None:
            r._into_f.close()
        elif r._got == 0:
            open(r.into, "wb").close()      # an empty body is a real file
        r._into_f = None
        r.data = None
        return
    r.data = b"".join(r._parts) if r._parts else b""


def _parse(r):
    if r._hdr_done:
        return
    if b"\r\n\r\n" not in r._buf:
        r.data = r._buf
        return
    head, rest = r._buf.split(b"\r\n\r\n", 1)
    lines = head.decode().split("\r\n")
    try:
        r.status = int(lines[0].split(" ")[1])
    except (IndexError, ValueError):
        r.status = None
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            r.headers[k.strip().lower()] = v.strip()
    try:
        r._need = int(r.headers.get("content-length", ""))
    except ValueError:
        r._need = None          # no length: the close ends the body
    r._hdr_done = True
    r._parts = [rest] if rest else []
    r._got = len(rest)
    r._buf = b""
    r.data = rest


# ------------------------------------------------------------------ api
def get(url, headers=None, done=None, timeout_ms=None, into=None):
    """Start a GET. Returns AT ONCE — yield it inside a task, or pass
    `done`, or poll `.done()` yourself.

    `timeout_ms` overrides TIMEOUT_MS for this one request; see the note
    there for when that is not optional. `into` streams the body to a
    file — the only way a body bigger than the heap's largest
    allocation lands at all.
    """
    return Request("GET", url, headers=headers, done=done,
                   timeout_ms=timeout_ms, into=into)


def post(url, body=None, headers=None, done=None, timeout_ms=None):
    return Request("POST", url, headers=headers, body=body, done=done,
                   timeout_ms=timeout_ms)


def poll(only=None):
    """One frame's worth. tulip.py calls this from its tick, beside
    task.poll(); nothing else needs to.

    `only` is a list of requests, and just those move: an exclusive
    app's own (txcalls.py), while every other app is suspended and must
    not have a callback run under it."""
    if not _live:
        return
    for r in list(_live):
        if only is not None and r not in only:
            continue
        # On web there is nothing to pump: the browser owns the transfer
        # and calls us back. poll() still runs, because it is what reaps
        # finished requests — and because a caller should not have to
        # know which target it is on.
        if not r.finished and WIN:
            try:
                _pump_win(r)
            except Exception as e:
                r._fail("%r" % (e,))
        elif not r.finished and not WEB:
            try:
                _pump(r)
            except Exception as e:
                r._fail("%r" % (e,))
        if r.finished and r in _live:
            _live.remove(r)


def pending():
    return len(_live)
