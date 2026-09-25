"""Time Bandit 2.1 (Atari ST, MichTron/Microdeal 1985) -> the game's RAM image.

A personal port aid. This file holds no game data: it reads the owner's
own Pasti (.stx) disk image and writes what the ST has in memory at
$20000 the instant the game's code first runs, both encryption layers
removed. Verified byte-for-byte against a Hatari RAM dump taken there.

The disk is 80 tracks x 9 x 512, single sided -- a plain .st in all but
name; the protection is only a CRC-error sector 1 on tracks 2 and 3,
which the ripped image does not need. What the loader (AUTO/BANDIT.PRG,
693 bytes) does and this reproduces:

  layer 1  tracks 8..79 are read raw to $20000 + (t-8)*$1200, and each
           track, once the next has landed, is XORed with it -- so
           plain[t] = raw[t] ^ raw[t+1], and track 79 stays as read.
  layer 2  the game's first code ($25372) walks from $6d406 DOWN to the
           long stored at $2536c in 16-byte blocks: an LCG (x*125, then
           swap the halves) gives a key word, and each word becomes
           rol.w(word ^ key, 1).
  layer 3  the script and text data ($47aaa..$53e30) is decoded the
           first time a script runs ($27a00), keyed by the game's OWN
           CODE ($25070..$2b59a, wrapping to $25084) so a patched binary
           reads garbage: with r cycling 1..7,0,
           byte = ror(byte ^ rol(key, r), r). The image written here has
           it applied, so it is what RAM holds once play has started.

    python3 tools/timebandit/extract.py disk.stx out.bin
"""
import struct
import sys

BASE = 0x20000
TRACK = 9 * 512


def stx_tracks(data):
    """{track: bytes} for side 0 of a Pasti image, sectors 1..9 in order."""
    ntracks = data[10]
    p = 16
    out = {}
    for _ in range(ntracks):
        size, fuzzy, nsec, flags, _tlen, tno, _ttype = struct.unpack_from(
            "<IIHHHBB", data, p)
        rec = data[p:p + size]
        q = 16
        secs = {}
        if flags & 1:                       # sector descriptors follow
            descs = []
            for _ in range(nsec):
                off, _b, _r, _t, _s, num, sz, _crc, _fdc, _res = \
                    struct.unpack_from("<IHHBBBBHBB", rec, q)
                q += 16
                descs.append((off, num, 128 << sz))
            base = q + fuzzy
            for off, num, sz in descs:
                secs[num] = rec[base + off:base + off + sz]
        else:                               # plain 512-byte sectors
            for i in range(nsec):
                secs[i + 1] = rec[q + i * 512:q + (i + 1) * 512]
        if not tno & 0x80 and secs:
            out[tno] = b"".join(secs[n].ljust(512, b"\0")
                                for n in sorted(secs))
        p += size
    return out


def layer1(tracks):
    mem = bytearray()
    for t in range(8, 80):
        nxt = tracks[t + 1] if t < 79 else bytes(TRACK)
        mem += bytes(a ^ b for a, b in zip(tracks[t], nxt))
    return mem


def layer2(mem):
    lim = struct.unpack_from(">I", mem, 0x2536C - BASE)[0]
    a = 0x6D406
    d0 = 0x12B9B09F
    while True:
        d0 = (d0 * 125) & 0xFFFFFFFF
        d0 = ((d0 << 16) | (d0 >> 16)) & 0xFFFFFFFF
        k = d0 & 0xFFFF
        for _ in range(8):
            o = a - BASE
            w = struct.unpack_from(">H", mem, o)[0] ^ k
            struct.pack_into(">H", mem, o, ((w << 1) | (w >> 15)) & 0xFFFF)
            a += 2
        a -= 0x20
        if a < lim:
            return mem


def layer3(mem):
    rol = lambda v, n: ((v << n) | (v >> (8 - n))) & 0xFF
    ror = lambda v, n: ((v >> n) | (v << (8 - n))) & 0xFF
    k = 0x25070
    r = 0
    for a in range(0x47AAA, 0x53E30):
        r = (r + 1) & 7
        mem[a - BASE] = ror(mem[a - BASE] ^ rol(mem[k - BASE], r), r)
        k += 1
        if k >= 0x2B59A:
            k = 0x25084
    return mem


def image(stx_bytes):
    return layer3(layer2(layer1(stx_tracks(stx_bytes))))


if __name__ == "__main__":
    src, dst = sys.argv[1:3]
    mem = image(open(src, "rb").read())
    open(dst, "wb").write(mem)
    print("wrote %d bytes, loaded at $%x, code at $25372" % (len(mem), BASE))
