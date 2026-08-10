"""The SSH client, headless.

TWO HALVES, because they need different things of the machine running
them. The CRYPTO half needs nothing at all and always runs: published
test vectors for every primitive, which is the only honest way to check
an implementation of a standard — code that "looks right" and produces
the wrong bytes is the normal outcome, and against a real server it
presents as an unhelpful `MAC mismatch` a hundred lines later.

The LIVE half needs an sshd to talk to and SKIPS with a message when
there is none, the way `make test-nes` skips without a ROM and
`make test-web` without a browser. Point it at one with:

    SSH_TEST_HOST=127.0.0.1 SSH_TEST_PORT=2222 \\
    SSH_TEST_USER=me SSH_TEST_KEY=/path/to/id_rsa make test-ssh

A throwaway server is two commands and needs no root:

    ssh-keygen -q -t ed25519 -f /tmp/hk -N ''
    /usr/sbin/sshd -p 2222 -h /tmp/hk -o AuthorizedKeysFile=... -D

**WHAT THE VECTORS ARE FOR is worth stating, because it is the part that
found real bugs.** Every one of these passed under CPython and three
failed the first time they ran on MicroPython — `hashlib` has no
`sha512`, `int` has no `bit_length`, and a `bytearray` cannot have a
slice deleted. All three are the shape this repo keeps getting bitten
by: works on the mac, dead on the board. So this runs under the SAME
MicroPython the machine boots.
"""

import sys
import binascii

sys.path.insert(0, "python")

import sshcrypt                                        # noqa: E402
import sshclient                                       # noqa: E402

FAILS = []


def check(name, got, want=True):
    ok = got == want
    print("%-56s %s" % (name, "ok" if ok else "FAIL"))
    if not ok:
        FAILS.append(name)
        print("    got  %r" % (got,))
        print("    want %r" % (want,))


def h(s):
    return binascii.unhexlify(s)


def x(b):
    return binascii.hexlify(b).decode()


print("-- the primitives, against their published vectors")

# RFC 7748 s5.2 / s6.1
check("X25519 RFC 7748 vector 1",
      x(sshcrypt.x25519(
          h("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
          h("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"))),
      "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
base = b"\x09" + b"\0" * 31
a = h("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
b = h("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
apub, bpub = sshcrypt.x25519(a, base), sshcrypt.x25519(b, base)
check("X25519 ECDH agrees both ways",
      x(sshcrypt.x25519(a, bpub)) == x(sshcrypt.x25519(b, apub)) ==
      "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")
priv, pub = sshcrypt.x25519_keypair()
check("a generated keypair is self-consistent",
      x(pub), x(sshcrypt.x25519(priv, base)))

# FIPS-197 / NIST SP 800-38A F.5
check("AES-128 block (FIPS-197)",
      x(sshcrypt._PurePyAes(h("000102030405060708090a0b0c0d0e0f"))
        .encrypt_block(h("00112233445566778899aabbccddeeff"))),
      "69c4e0d86a7b0430d8cdb78070b4c55a")
check("AES-256 block (FIPS-197)",
      x(sshcrypt._PurePyAes(
          h("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"))
        .encrypt_block(h("00112233445566778899aabbccddeeff"))),
      "8ea2b7ca516745bfeafc49904b496089")
KEY = h("2b7e151628aed2a6abf7158809cf4f3c")
IV = h("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff")
PT = h("6bc1bee22e409f96e93d7e117393172a"
       "ae2d8a571e03ac9c9eb76fac45af8e51")
CT = "874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff"
check("AES-CTR NIST SP800-38A", x(sshcrypt.AesCtr(KEY, IV).crypt(PT)), CT)
check("AES-CTR decrypts its own output",
      x(sshcrypt.AesCtr(KEY, IV).crypt(h(CT))), x(PT))
# The counter must carry ACROSS calls, or every packet after the first
# is enciphered with a keystream the far end has already moved past.
c = sshcrypt.AesCtr(KEY, IV)
check("AES-CTR counter survives a split write",
      x(c.crypt(PT[:16]) + c.crypt(PT[16:])), CT)

# RFC 4231
check("HMAC-SHA256 RFC 4231 case 2",
      x(sshcrypt.hmac_sha256(b"Jefe", b"what do ya want for nothing?")),
      "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")
check("HMAC-SHA256 with a key longer than the block",
      x(sshcrypt.hmac_sha256(
          b"\xaa" * 131,
          b"Test Using Larger Than Block-Size Key - Hash Key First")),
      "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54")

# FIPS 180-4. MicroPython's hashlib does NOT have this one.
check("SHA-512 of the empty string", x(sshcrypt.sha512(b"")),
      "cf83e1357eefb8bdf1542850d66d8007d620e4050b5715dc83f4a921d36ce9ce"
      "47d0d13c5d85f2b0ff8318d2877eec2f63b931bd47417a81a538327af927da3e")
check("SHA-512 of 'abc'", x(sshcrypt.sha512(b"abc")),
      "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a"
      "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f")
check("SHA-512 across a block boundary", x(sshcrypt.sha512(
    b"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmno"
    b"ijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu")),
    "8e959b75dae313da8cf4f72814fc143f8f7779c6eb9f7fa17299aeadb688901850"
    "1d289e4900f7e4331b99dec4b5433ac7d329eeb6dd26545e96e55b874be909")

# RFC 8032 s7.1 — and the negatives matter more than the positive: a
# verifier that returns True for everything passes every valid vector.
ED_PUB = h("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
ED_SIG = h("92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
           "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")
check("ed25519 RFC 8032 vector", sshcrypt.ed25519_verify(ED_PUB, ED_SIG, h("72")))
check("ed25519 rejects a changed message",
      sshcrypt.ed25519_verify(ED_PUB, ED_SIG, h("73")), False)
bad = bytearray(ED_SIG)
bad[0] ^= 1
check("ed25519 rejects a tampered signature",
      sshcrypt.ed25519_verify(ED_PUB, bytes(bad), h("72")), False)
check("ed25519 rejects a truncated signature",
      sshcrypt.ed25519_verify(ED_PUB, ED_SIG[:63], h("72")), False)

check("bits() agrees with the definition",
      (sshcrypt.bits(255), sshcrypt.bits(256), sshcrypt.bits(1 << 2047)),
      (8, 9, 2048))

print()
print("-- the wire format")
check("mpint of 0 is empty", x(sshclient._mpint(0)), "00000000")
# RFC 4251 s5's own examples for mpint.
check("mpint pads a high top bit", x(sshclient._mpint(0x80)), "000000020080")
check("mpint of 0x9a378f9b2e332a7 (RFC 4251)",
      x(sshclient._mpint(0x9a378f9b2e332a7)), "0000000809a378f9b2e332a7")
check("string is length-prefixed", x(sshclient._string(b"ab")), "0000000261620"[:12])
r = sshclient.Reader(sshclient._string(b"hello") + sshclient._u32(7))
check("Reader round-trips a string", r.string(), b"hello")
check("Reader round-trips a u32", r.u32(), 7)
try:
    sshclient.Reader(b"\x00\x00\x00\x10ab").string()
    check("a truncated field raises", False)
except sshclient.SSHError:
    check("a truncated field raises", True)
check("a remote path is shell-quoted",
      sshclient._quote("it's a file"), "'it'\\''s a file'")

print()
print("-- picking an address, which is where an mDNS name goes wrong")
# THE BUG THIS GUARDS: `create.local` was reported as `connect 47`.
# getaddrinfo answers with UDP entries and IPv6 link-local addresses
# BEFORE the usable IPv4 one, and the old code took [0] blindly and then
# opened a default (IPv4) socket — so an mDNS name could never connect,
# and a UDP entry connects successfully and fails one write later
# against a server that is listening perfectly well.
#
# It is checked through `_order_addrs`, which takes the LIST — a
# MicroPython C module cannot be monkey-patched (`socket.getaddrinfo =
# stub` raises AttributeError, the immutability `sys` has), so testing
# this any other way is not possible rather than merely awkward.
_FAKE = [
    # exactly the shape macOS returns for a .local name, in its order
    (30, 2, 17, None, ("fe80::1482:731b:7428:c7ec", 22, 0, 11)),
    (30, 1, 6, None, ("fe80::1482:731b:7428:c7ec", 22, 0, 11)),
    (2, 2, 17, None, ("127.0.0.1", 22)),
    (2, 1, 6, None, ("127.0.0.1", 22)),
    (2, 1, 6, None, ("192.168.50.61", 22)),
    (2, 2, 17, None, ("192.168.50.61", 22)),
    (2, 1, 6, None, ("127.0.0.1", 22)),          # a duplicate
]
got = sshclient._order_addrs(_FAKE)

check("only TCP candidates survive", [e[1] for e in got], [1] * len(got))
check("IPv4 is tried before IPv6",
      [e[0] for e in got], [2, 2, 30])
check("...starting with the usable one",
      sshclient._addr_text(got[0][-1]), "127.0.0.1")
check("duplicates are dropped", len(got), 3)
check("an IPv6 address prints readably",
      sshclient._addr_text(got[2][-1]), "[fe80::1482:731b:7428:c7ec]")
check("a raw BSD/Linux sockaddr prints readably too",
      sshclient._addr_text(b"\x10\x02\x00\x16\xc0\xa82\xae" + b"\0" * 8),
      "192.168.50.174")
check("an errno becomes a sentence, not a number",
      sshclient._why(OSError(47)), "no IPv6 on this build")
check("...and so does a refused connection",
      sshclient._why(OSError(61)), "nothing is listening there")
check("an unknown errno still says something",
      sshclient._why(OSError(9999)) != "", True)

print()
print("-- known hosts")
import os                                              # noqa: E402
scratch = os.getenv("SSH_TEST_TMP") or "/tmp"
try:
    os.chdir(scratch)
except OSError:
    pass
try:
    os.remove(sshclient.KNOWN_FILE)
except OSError:
    pass
sshclient._check_known("example.invalid", 22, "SHA256:aaa", True)
check("a new host is remembered",
      sshclient._known_load().get("example.invalid"), "SHA256:aaa")
try:
    sshclient._check_known("example.invalid", 22, "SHA256:bbb", True)
    check("a CHANGED host key raises", False)
except sshclient.HostKeyChanged as e:
    check("a CHANGED host key raises", (e.old, e.new),
          ("SHA256:aaa", "SHA256:bbb"))
try:
    sshclient._check_known("nobody.invalid", 22, "SHA256:ccc", False)
    check("accept_new=False refuses an unknown host", False)
except sshclient.SSHError:
    check("accept_new=False refuses an unknown host", True)
check("forget_host clears it", sshclient.forget_host("example.invalid"))
try:
    os.remove(sshclient.KNOWN_FILE)
except OSError:
    pass

print()
HOST = os.getenv("SSH_TEST_HOST")
if not HOST:
    print("-- live session: SKIPPED (set SSH_TEST_HOST to run it)")
else:
    import time
    PORT = int(os.getenv("SSH_TEST_PORT") or 22)
    USER = os.getenv("SSH_TEST_USER") or "root"
    KEYF = os.getenv("SSH_TEST_KEY") or None
    PASS = os.getenv("SSH_TEST_PASS") or None
    print("-- live session against %s@%s:%d" % (USER, HOST, PORT))

    def pump(conn, until, limit=40000):
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < limit:
            conn.poll()
            if until() or conn.state == "failed":
                return
    conn = sshclient.SSH(HOST, PORT, user=USER, key=KEYF, password=PASS)
    t0 = time.ticks_ms()
    pump(conn, lambda: conn.state in ("ready", "failed"))
    check("connected and authenticated", conn.state == "ready",
          True if conn.state == "ready" else "%s (%s)" % (conn.state,
                                                          conn.error))
    if conn.state == "ready":
        print("   %d ms, host key %s" %
              (time.ticks_diff(time.ticks_ms(), t0), conn.fingerprint))
        got = {}
        conn.spawn(sshclient.run(conn, "echo tulip-ssh; exit 5",
                                 lambda e, o, r, s: got.update(o=o, s=s)))
        pump(conn, lambda: "o" in got)
        check("a command's stdout comes back", got.get("o"), b"tulip-ssh\n")
        check("...and its exit status", got.get("s"), 5)

        # A byte-for-byte round trip, with every byte value in it: a
        # transfer that mangles 0x0a or 0x00 looks perfect on a text file.
        blob = bytes(range(256)) * 64
        src, dst = scratch + "/tulip_ssh_test.bin", "/tmp/tulip_ssh_remote.bin"
        f = open(src, "wb")
        f.write(blob)
        f.close()
        put = {}
        conn.spawn(sshclient.put(conn, src, dst,
                                 lambda e, n: put.update(e=e, n=n)))
        pump(conn, lambda: "e" in put, 120000)
        check("scp put reported success", put.get("e"), None)
        check("...and sent every byte", put.get("n"), len(blob))
        back = {}
        conn.spawn(sshclient.get(conn, dst, scratch + "/tulip_ssh_back.bin",
                                 lambda e, n: back.update(e=e)))
        pump(conn, lambda: "e" in back, 120000)
        check("scp get reported success", back.get("e"), None)
        f = open(scratch + "/tulip_ssh_back.bin", "rb")
        same = f.read() == blob
        f.close()
        check("the round trip is byte-identical", same)

        miss = {}
        conn.spawn(sshclient.get(conn, "/nope/nothing", scratch + "/x",
                                 lambda e, n: miss.update(e=e)))
        pump(conn, lambda: "e" in miss)
        check("a missing file is an error, not a hang",
              miss.get("e") is not None)
        check("...and the connection survives it", conn.state, "ready")
        conn.close()

print()
if FAILS:
    print("SSH FAILED:")
    for f in FAILS:
        print("  " + f)
    sys.exit(1)
print("ssh ok")
