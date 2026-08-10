"""The four primitives an SSH session needs, and where each one comes from.

SSH is the first thing on this machine that needs CRYPTO, and the awkward
fact underneath this module is that **MicroPython exposes almost none of
it**. mbedtls is linked on both targets that can open a socket — the P4
takes it from IDF, the desktop compiles MicroPython's own copy — and it
has X25519, AES-CTR, ChaCha20 and RSA in it. None of that is reachable
from Python. What `cryptolib` publishes is AES in ECB and CBC, and that
is the whole of the symmetric API.

So this file is the gap, and it is deliberately the SMALLEST gap that
gets a modern OpenSSH server to talk to us:

| | where it comes from |
|---|---|
| SHA-256 | `hashlib`, which is mbedtls underneath. Free |
| HMAC-SHA256 | eleven lines over that. MicroPython has no `hmac` |
| AES-CTR | `cryptolib`'s ECB, counted by hand — see below |
| X25519 | pure Python, because nothing anywhere exposes it |

**AES-CTR IS BUILT ON ECB, AND THAT IS NOT A WORKAROUND FOR A MISSING
BUILD FLAG — IT IS THE PORTABLE ANSWER.** `MICROPY_PY_CRYPTOLIB_CTR`
defaults to 0 and the only variant in the tree that turns it on is
`coverage`; neither the esp32 port nor the standard unix variant does.
It could be switched on in our own board config, and then it would need
`MBEDTLS_CIPHER_MODE_CTR` set to match on the device — two build
changes, on two targets, to reach one mode. CTR is *defined* as
"encrypt the counter, xor the result over the data", so ECB plus
arithmetic IS CTR, exactly, and it works today on every build with no
config anywhere. `_ctr_native` is still preferred when a build happens
to have it, so enabling the flag later is a speed-up and never a
correctness change.

The trick that makes the ECB path fast enough to be worth having is that
**the xor is one bignum operation, not a Python loop**. Two 32 KB
bytestrings become two integers, `^` runs in C over the limbs, and the
result goes back to bytes — one call instead of 32,768 iterations. The
counter blocks still have to be laid out in Python, but they go into ONE
`encrypt()` call rather than one per block, so a packet costs two C
calls and a short Python loop instead of thousands of anything.

**X25519 is pure Python and it is the one slow thing here**, ~255 rounds
of a Montgomery ladder in MicroPython bignums. It runs ONCE per
connection, so it is connect latency and never throughput — every byte
after the handshake goes through AES and SHA, which are C. If it ever
matters, the fix is a C usermod over mbedtls's ECDH (or TweetNaCl, which
would also bring ed25519 that mbedtls does not have at all); the shape of
this module is meant to make that a drop-in replacement for one function.

Nothing in here is constant-time, and on a machine whose whole premise is
that you can read every line of it, that is worth saying plainly rather
than implying. The ladder is written the constant-time way (a masked
conditional swap, both branches always evaluated) because that is also
the clearest way to write it, but MicroPython's bignums allocate and
branch on magnitude underneath, so the property does not survive down to
the metal. What this is good for is talking to your own server on your
own network. It is not a hardened implementation and should not be
described as one.
"""

import hashlib

try:
    import cryptolib
except ImportError:                     # CPython, and any build without it
    cryptolib = None

try:
    from os import urandom
except ImportError:                     # pragma: no cover - every target has it
    urandom = None


def sha256(b):
    return hashlib.sha256(b).digest()


# -------------------------------------------------------------- SHA-512
# **MicroPython's hashlib IS md5, sha1 and sha256 — AND NOTHING ELSE.**
# There is not even a `MICROPY_PY_HASHLIB_SHA512` to switch on; the
# option does not exist, so no build change can produce one. CPython has
# it, which is exactly what makes this the repo's favourite kind of bug:
# every line below worked perfectly on a laptop and `ed25519_verify` died
# with `AttributeError` the first time it ran on the real VM.
#
# It is not optional, either. **Ed25519 is DEFINED over SHA-512** — the
# per-signature scalar is `SHA512(R || A || M) mod L` and no other hash
# produces a valid verification — so an ed25519 host key, which is what a
# modern OpenSSH install is most likely to present, cannot be checked
# without this. `rsa-sha2-512` needs it too.
#
# Once per connection, so pure Python is the right price. The constants
# are GENERATED rather than written down, for the AES S-box's reason: K
# is the first 64 bits of the fractional part of the cube root of the
# nth prime, which is a definition a reader can check, where eighty lines
# of hex is eighty chances to have typed one wrong. The integer nth-root
# below makes that exact — no floats anywhere, so it cannot drift.

_M64 = (1 << 64) - 1
_K512 = None
_H512 = None


def bits(n):
    """How many bits are in n.

    **MicroPython's int has no `bit_length`** — CPython's does, which is
    the second time in this file that the two disagree and the second
    time it only showed up when the code ran on the real VM. Counting by
    shifting would be 2048 bignum allocations for an RSA modulus, so this
    goes via `hex()`, which is one conversion and four bits a character.
    """
    if n <= 0:
        return 0
    s = hex(n)[2:]
    b = (len(s) - 1) * 4
    top = int(s[0], 16)
    while top:
        top >>= 1
        b += 1
    return b


def _iroot(n, k):
    """floor(n ** (1/k)), exactly, by Newton on integers."""
    if n < 2:
        return n
    x = 1 << ((bits(n) + k - 1) // k)
    while True:
        y = ((k - 1) * x + n // x ** (k - 1)) // k
        if y >= x:
            return x
        x = y


def _primes(n):
    # NOT a for/else: `p*p > c` breaks meaning PRIME and `c % p == 0`
    # breaks meaning composite, and an `else` clause cannot tell the two
    # apart — written that way it appends nothing after 2 and never
    # terminates. An explicit flag is the only honest form here.
    out, c = [], 2
    while len(out) < n:
        prime = True
        for p in out:
            if p * p > c:
                break
            if c % p == 0:
                prime = False
                break
        if prime:
            out.append(c)
        c += 1
    return out


def _tables():
    global _K512, _H512
    if _K512 is None:
        ps = _primes(80)
        # frac(cbrt(p)) * 2^64, and frac(sqrt(p)) * 2^64 for the state
        _K512 = [_iroot(p << 192, 3) & _M64 for p in ps]
        _H512 = [_iroot(p << 128, 2) & _M64 for p in ps[:8]]
    return _K512, _H512


def _rotr(x, n):
    return ((x >> n) | (x << (64 - n))) & _M64


def sha512(msg):
    k, h = _tables()
    h = list(h)
    n = len(msg)
    msg = msg + b"\x80" + b"\0" * ((111 - n) % 128) + (n * 8).to_bytes(16,
                                                                      "big")
    for base in range(0, len(msg), 128):
        w = [int.from_bytes(msg[base + i * 8:base + i * 8 + 8], "big")
             for i in range(16)]
        for i in range(16, 80):
            a, b = w[i - 15], w[i - 2]
            s0 = _rotr(a, 1) ^ _rotr(a, 8) ^ (a >> 7)
            s1 = _rotr(b, 19) ^ _rotr(b, 61) ^ (b >> 6)
            w.append((w[i - 16] + s0 + w[i - 7] + s1) & _M64)
        a, b, c, d, e, f, g, hh = h
        for i in range(80):
            s1 = _rotr(e, 14) ^ _rotr(e, 18) ^ _rotr(e, 41)
            ch = (e & f) ^ ((~e & _M64) & g)
            t1 = (hh + s1 + ch + k[i] + w[i]) & _M64
            s0 = _rotr(a, 28) ^ _rotr(a, 34) ^ _rotr(a, 39)
            maj = (a & b) ^ (a & c) ^ (b & c)
            t2 = (s0 + maj) & _M64
            hh, g, f, e = g, f, e, (d + t1) & _M64
            d, c, b, a = c, b, a, (t1 + t2) & _M64
        for i, v in enumerate((a, b, c, d, e, f, g, hh)):
            h[i] = (h[i] + v) & _M64
    out = b""
    for v in h:
        out += v.to_bytes(8, "big")
    return out


# ---------------------------------------------------------------- HMAC
# MicroPython has no `hmac` module, and micropython-lib's would be a
# `require()` in the frozen manifests that the desktop — which freezes
# nothing — would not have. Eleven lines is cheaper than that asymmetry.
#
# The pads are computed ONCE and kept, because a MAC runs on every packet
# in both directions and MicroPython's hashlib has no `.copy()` to do the
# usual trick of caching the half-fed state instead.

class HmacSha256:
    SIZE = 32

    def __init__(self, key):
        if len(key) > 64:
            key = sha256(key)
        key = key + b"\0" * (64 - len(key))
        self._i = bytes(b ^ 0x36 for b in key)
        self._o = bytes(b ^ 0x5C for b in key)

    def mac(self, msg):
        return sha256(self._o + sha256(self._i + msg))


def hmac_sha256(key, msg):
    return HmacSha256(key).mac(msg)


# ----------------------------------------------------------------- AES
# Only ENCRYPTION is ever needed, in either direction: CTR decrypts by
# encrypting the same counter stream again, so the inverse cipher (and
# its separate tables) is dead weight this never has to carry.

_SBOX = None
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36,
         0x6C, 0xD8, 0xAB, 0x4D)


def _build_sbox():
    """The AES S-box, generated rather than written down: it is the
    multiplicative inverse in GF(2^8) followed by an affine map, and 256
    bytes of magic constants in a source file are 256 chances to have
    typed one of them wrong."""
    global _SBOX
    if _SBOX is not None:
        return _SBOX
    p = q = 1
    sbox = bytearray(256)
    while True:
        # p *= 3 and q /= 3 in the field, walking every non-zero element
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) ^ ((q << 2) | (q >> 6))
        x ^= ((q << 3) | (q >> 5)) ^ ((q << 4) | (q >> 4))
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    _SBOX = bytes(sbox)
    return _SBOX


def _xtime(a):
    a <<= 1
    return (a ^ 0x1B) & 0xFF if a & 0x100 else a


class _PurePyAes:
    """AES-128/192/256 block encryption, for builds with no `cryptolib`.

    This exists so the module runs under CPython — which is where the
    protocol above it gets tested against a real sshd — and as the floor
    on any build that turns cryptolib off. It is perhaps a hundred times
    slower than the C one and is never chosen when `cryptolib` is there.
    """

    def __init__(self, key):
        s = _build_sbox()
        nk = len(key) // 4
        self.rounds = nk + 6
        w = [list(key[i * 4:i * 4 + 4]) for i in range(nk)]
        for i in range(nk, 4 * (self.rounds + 1)):
            t = list(w[i - 1])
            if i % nk == 0:
                t = t[1:] + t[:1]
                t = [s[b] for b in t]
                t[0] ^= _RCON[i // nk - 1]
            elif nk > 6 and i % nk == 4:
                t = [s[b] for b in t]
            w.append([w[i - nk][j] ^ t[j] for j in range(4)])
        self._w = w

    def _add_key(self, st, rnd):
        w = self._w
        for c in range(4):
            k = w[rnd * 4 + c]
            for r in range(4):
                st[r][c] ^= k[r]

    def encrypt_block(self, block):
        s = _build_sbox()
        st = [[block[r + 4 * c] for c in range(4)] for r in range(4)]
        self._add_key(st, 0)
        for rnd in range(1, self.rounds + 1):
            for r in range(4):
                for c in range(4):
                    st[r][c] = s[st[r][c]]
            for r in range(1, 4):                       # ShiftRows
                st[r] = st[r][r:] + st[r][:r]
            if rnd != self.rounds:                      # MixColumns
                for c in range(4):
                    a = [st[r][c] for r in range(4)]
                    x = a[0] ^ a[1] ^ a[2] ^ a[3]
                    for r in range(4):
                        st[r][c] ^= x ^ _xtime(a[r] ^ a[(r + 1) % 4])
            self._add_key(st, rnd)
        return bytes(st[r][c] for c in range(4) for r in range(4))

    def encrypt(self, data):
        out = bytearray(len(data))
        for i in range(0, len(data), 16):
            out[i:i + 16] = self.encrypt_block(data[i:i + 16])
        return bytes(out)


_MODE_ECB = 1
_MODE_CTR = 6


def _ecb(key):
    """An object with .encrypt(multiple-of-16 bytes)."""
    if cryptolib is not None:
        # cryptolib's aes is single-shot per object for CBC/CTR but ECB
        # is stateless, so one object serves the whole session.
        return cryptolib.aes(key, _MODE_ECB)
    return _PurePyAes(key)


def _xor(a, b):
    """XOR two equal-length bytestrings as ONE bignum operation.

    to_bytes with an explicit length keeps the leading zero bytes that
    int() drops, which is the only subtlety — get that wrong and short
    keystreams silently shift the plaintext left.
    """
    n = len(a)
    if n == 0:
        return b""
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(n, "big")


_MASK128 = (1 << 128) - 1


class AesCtr:
    """AES in counter mode, one object per direction per session.

    SSH's CTR is RFC 4344: the IV is a 128-bit big-endian counter that
    increments by one per BLOCK and never restarts — so this object is
    stateful across packets and the two directions must not share one.
    """

    BLOCK = 16

    def __init__(self, key, iv):
        self._ctr = int.from_bytes(iv, "big")
        self._native = None
        if cryptolib is not None:
            try:
                # A build with CTR compiled in does the whole thing in C.
                self._native = cryptolib.aes(key, _MODE_CTR, iv)
            except (ValueError, TypeError):
                self._native = None
        if self._native is None:
            self._ecb = _ecb(key)

    def crypt(self, data):
        """Encrypt or decrypt — in CTR they are the same operation."""
        if self._native is not None:
            return self._native.encrypt(data)
        n = len(data)
        nblocks = (n + 15) >> 4
        blocks = bytearray(nblocks * 16)
        c = self._ctr
        for i in range(nblocks):
            blocks[i * 16:i * 16 + 16] = c.to_bytes(16, "big")
            c = (c + 1) & _MASK128
        self._ctr = c
        stream = self._ecb.encrypt(bytes(blocks))
        return _xor(stream[:n], data)


# ------------------------------------------------------------- X25519
# RFC 7748. The curve is Montgomery, so a scalar multiplication is a
# ladder over x-coordinates only and needs no point decompression, no
# y, and no table — which is exactly why curve25519 is the KEX to
# implement when you have to implement one by hand.

_P = (1 << 255) - 19
_A24 = 121665


def _cswap(swap, a, b):
    """Swap iff swap is 1, without branching on it."""
    dummy = (-swap) & (a ^ b)
    return a ^ dummy, b ^ dummy


def _clamp(k):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return int.from_bytes(bytes(k), "little")


def x25519(scalar, u_bytes):
    """The one function this module would hand to C if it ever had to.

    Both arguments and the result are 32 bytes, little-endian, which is
    the wire format — SSH carries the public keys as `string`s of exactly
    these bytes, so nothing above ever sees an integer.
    """
    k = _clamp(scalar)
    # RFC 7748: the high bit of the u-coordinate is masked off and
    # non-canonical values are accepted rather than rejected.
    u = int.from_bytes(u_bytes, "little") & ((1 << 255) - 1)

    x1, x2, z2, x3, z3, swap = u, 1, 0, u, 1, 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        x2, x3 = _cswap(swap, x2, x3)
        z2, z3 = _cswap(swap, z2, z3)
        swap = kt

        a = (x2 + z2) % _P
        aa = (a * a) % _P
        b = (x2 - z2) % _P
        bb = (b * b) % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = (d * a) % _P
        cb = (c * b) % _P
        x3 = (da + cb) % _P
        x3 = (x3 * x3) % _P
        z3 = (da - cb) % _P
        z3 = (x1 * z3 * z3) % _P
        x2 = (aa * bb) % _P
        z2 = (e * (aa + _A24 * e)) % _P

    x2, x3 = _cswap(swap, x2, x3)
    z2, z3 = _cswap(swap, z2, z3)
    # Inversion by Fermat: z^(p-2) is z^-1, and pow() is C bignum here.
    return ((x2 * pow(z2, _P - 2, _P)) % _P).to_bytes(32, "little")


_BASE9 = b"\x09" + b"\0" * 31


def x25519_keypair():
    """A fresh ephemeral pair. The private half never leaves the session
    and is thrown away with it, which is what makes the KEX forward
    secret."""
    priv = random_bytes(32)
    return priv, x25519(priv, _BASE9)


# ------------------------------------------------------------- random
def random_bytes(n):
    """os.urandom is the hardware RNG on the P4 and mbedtls's CTR-DRBG on
    the desktop. There is deliberately no fallback to a PRNG seeded off a
    clock: this seeds key exchange, and a machine that cannot produce
    real entropy should refuse to pretend rather than produce a session
    that merely looks encrypted."""
    if urandom is None:
        raise OSError("no os.urandom on this build - cannot do key exchange")
    return urandom(n)


# ---------------------------------------------------------------- RSA
# Host key verification, and it is one modexp: RSA verify with e=65537
# over a 2048-bit modulus is well inside what MicroPython's bignums do
# comfortably, so the server's identity can be checked without any C.

_SHA256_PREFIX = (b"\x30\x31\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04"
                  b"\x02\x01\x05\x00\x04\x20")
_SHA512_PREFIX = (b"\x30\x51\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04"
                  b"\x02\x03\x05\x00\x04\x40")


def rsa_verify(n, e, sig, msg, digest="sha256"):
    """PKCS#1 v1.5 verification of `sig` over `msg`.

    Rebuilding the expected padding and comparing the whole block is the
    safe way round: parsing what came back and trusting the parts of it
    that look right is how the classic signature forgeries work.
    """
    k = (bits(n) + 7) // 8
    if len(sig) != k:
        return False
    if digest == "sha512":
        h = sha512(msg)
        prefix = _SHA512_PREFIX
    else:
        h = sha256(msg)
        prefix = _SHA256_PREFIX
    m = pow(int.from_bytes(sig, "big"), e, n)
    try:
        em = m.to_bytes(k, "big")
    except OverflowError:
        return False
    t = prefix + h
    expect = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return em == expect


# ------------------------------------------------------------ ed25519
# Verification only, and it is here for a reason worth stating: a modern
# OpenSSH install generates an ed25519 host key and many now carry
# NOTHING ELSE. Without this, such a server could be connected to but
# never IDENTIFIED — which is the whole value of a host key — and mbedtls
# cannot help, because it has no EdDSA at all (Mbed-TLS#2452, open since
# 2019). So it is pure Python, like X25519 and for the same reason, and
# like X25519 it runs once per connection.
#
# Signing is deliberately absent. It would let a modern private key
# authenticate us, but it also wants a constant-time secret-dependent
# scalar multiplication, which is exactly the thing the note at the top
# of this file says MicroPython bignums cannot honestly provide. RSA keys
# sign with one modexp and carry no such claim, so that is the key type
# `sshclient` offers for publickey auth.

_L = (1 << 252) + 27742317777372353535851937790883648493
_ED_D = -121665 * pow(121666, _P - 2, _P) % _P
_ED_I = pow(2, (_P - 1) // 4, _P)


def _ed_add(p, q):
    """Extended homogeneous coordinates (X, Y, Z, T): addition with no
    branches and no inversion, which is what keeps a scalar mult to a few
    hundred multiplications instead of a few hundred divisions."""
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _ED_D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _ed_mul(p, s):
    q = (0, 1, 1, 0)                    # the identity
    while s > 0:
        if s & 1:
            q = _ed_add(q, p)
        p = _ed_add(p, p)
        s >>= 1
    return q


def _ed_decode(b):
    """A point is stored as y with x's low bit in the top bit — so x is
    recovered from the curve equation and then picked by that sign."""
    if len(b) != 32:
        return None
    n = int.from_bytes(b, "little")
    sign = (n >> 255) & 1
    y = n & ((1 << 255) - 1)
    if y >= _P:
        return None
    yy = y * y % _P
    u = (yy - 1) % _P
    v = (_ED_D * yy + 1) % _P
    xx = u * pow(v, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = x * _ED_I % _P
    if (x * x - xx) % _P != 0:
        return None                     # not on the curve
    if x & 1 != sign:
        x = _P - x
    return (x, y, 1, x * y % _P)


_ED_BY = 4 * pow(5, _P - 2, _P) % _P
_ED_B = None


def _ed_base():
    global _ED_B
    if _ED_B is None:
        _ED_B = _ed_decode((_ED_BY | 0).to_bytes(32, "little"))
    return _ED_B


def ed25519_verify(pub, sig, msg):
    """RFC 8032 Ed25519. True iff `sig` is a valid signature on `msg`.

    The check is the standard [S]B == R + [h]A. Cofactorless, which is
    what OpenSSH does; the cofactored form would also accept a handful of
    low-order-component signatures nothing here should be lenient about.
    """
    if len(sig) != 64 or len(pub) != 32:
        return False
    a = _ed_decode(pub)
    if a is None:
        return False
    r = _ed_decode(sig[:32])
    if r is None:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= _L:                         # non-canonical S: malleable, reject
        return False
    h = int.from_bytes(sha512(sig[:32] + pub + msg), "little") % _L
    lhs = _ed_mul(_ed_base(), s)
    rhs = _ed_add(r, _ed_mul(a, h))
    # Projective equality: cross-multiply rather than inverting Z.
    return ((lhs[0] * rhs[2] - rhs[0] * lhs[2]) % _P == 0 and
            (lhs[1] * rhs[2] - rhs[1] * lhs[2]) % _P == 0)
