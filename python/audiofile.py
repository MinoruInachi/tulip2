"""Play an MP3, WAV or AIFF file.

    play("song.mp3")                  # at the prompt
    play("loop.wav", loop=True)

    import audiofile                  # in an app
    self.song = audiofile.play("song.mp3", volume=0.8)
    self.song.pause()   self.song.resume()   self.song.stop()
    self.song.seek(30)                # seconds
    self.song.volume(0.5)
    self.song.position, self.song.duration, self.song.playing

The file is read and decoded as it plays, so a long one costs no more
memory than a short one. It goes in through AMY's external input, so it
mixes with every synth on the machine and stops nothing.

**ONE FILE AT A TIME.** AMY has one external input; a second play() takes
over from the first. For short sounds over the top of one another load
them as samples instead (amy.load_sample).

A file an APP starts stops when that app quits, and keeps playing while
it is in the background unless the app pauses it in deactivate(). One
started at the prompt plays to its end.

What plays: MP3 (any rate, VBR included), WAV and AIFF/AIFC in 8, 16, 24
or 32 bits or 32-bit float. Mono plays on both sides; past two channels
only the first two are heard.

drivers/media.c does the decoding and has the reasons for its shape. This
half reads files, on the main loop, and keeps it a couple of seconds
ahead: poll() is called from the host's tick.
"""
import c_media

# What a volume of 1 is, as the oscillator's amp. AMY scales every bus by
# 0.1, so 10 would put a full-scale file at full output -- and most music
# is mastered to full scale, where AMY's soft clipper bends it. 4.5 is the
# loudest that stays under the clipper's knee.
_UNITY = 4.5
MAX_VOLUME = 2.2

_CHUNK = 8192
_cur = None                 # the Track that has the external input


class AudioFileError(ValueError):
    pass


# ---------------------------------------------------------- the headers
class _Info:
    kind = ""
    fmt = rate = chans = 0
    start = 0               # where the sound begins in the file
    size = -1               # ...and how many bytes of it, -1 to the end
    frames = -1             # how long it is, in the file's own frames
    skip = 0                # the encoder's padding at the front (MP3)
    fbytes = 0              # bytes a frame (PCM)
    kbps = 0                # MP3
    toc = None              # MP3: the Xing seek table


def _le(b, i, n):
    return int.from_bytes(b[i:i + n], "little")


def _be(b, i, n):
    return int.from_bytes(b[i:i + n], "big")


def _chunks(f, pos, end, num):
    """(id, where its body is, its size) for each chunk of a RIFF or FORM."""
    while pos + 8 <= end:
        f.seek(pos)
        h = f.read(8)
        if len(h) < 8:
            return
        n = num(h, 4, 4)
        yield bytes(h[:4]), pos + 8, n
        pos += 8 + n + (n & 1)


def _pcm(i, what, bits):
    f = None
    if what == "f":
        f = c_media.F32LE if bits == 32 else None
    elif what == "F":
        f = c_media.F32BE if bits == 32 else None
    else:
        w = (bits + 7) // 8
        big = what == "I"
        if w == 1:
            f = c_media.S8 if big else c_media.U8
        elif w == 2:
            f = c_media.S16BE if big else c_media.S16LE
        elif w == 3:
            f = c_media.S24BE if big else c_media.S24LE
        elif w == 4:
            f = c_media.S32BE if big else c_media.S32LE
    if f is None:
        raise AudioFileError("%d-bit %s is not supported" % (bits, i.kind))
    i.fmt = f
    i.fbytes = (bits + 7) // 8 * i.chans


def _wav(f, end):
    i = _Info()
    i.kind = "WAV"
    for name, at, n in _chunks(f, 12, end, _le):
        if name == b"fmt ":
            f.seek(at)
            h = f.read(min(n, 40))
            if len(h) < 16:
                break
            tag = _le(h, 0, 2)
            i.chans, i.rate, bits = _le(h, 2, 2), _le(h, 4, 4), _le(h, 14, 2)
            if tag == 0xFFFE and len(h) >= 26:      # the real tag is inside
                tag = _le(h, 24, 2)
            if tag not in (1, 3):
                raise AudioFileError("this WAV is compressed (type %d); only "
                                     "plain PCM plays" % tag)
            _pcm(i, "f" if tag == 3 else "i", bits)
        elif name == b"data":
            i.start = at
            # a size of nothing, or past the end, is a recorder that never
            # came back to fill it in: play what is there
            i.size = n if 0 < n <= end - at else end - at
            break
    return i


def _aiff(f, end):
    i = _Info()
    i.kind = "AIFF"
    for name, at, n in _chunks(f, 12, end, _be):
        if name == b"COMM":
            f.seek(at)
            h = f.read(min(n, 22))
            i.chans, i.frames, bits = _be(h, 0, 2), _be(h, 2, 4), _be(h, 6, 2)
            # an 80-bit float; its top 32 bits are plenty for a rate
            sh = 16383 + 31 - (_be(h, 8, 2) & 0x7FFF)
            i.rate = _be(h, 10, 4) >> sh if 0 <= sh < 32 else 0
            how = bytes(h[18:22])
            if how in (b"", b"NONE", b"twos", b"in24", b"in32"):
                _pcm(i, "I", bits)
            elif how == b"sowt":
                _pcm(i, "i", bits)
                if bits <= 8:
                    i.fmt = c_media.S8              # signed, like all AIFF
            elif how in (b"fl32", b"FL32"):
                _pcm(i, "F", 32)
            else:
                raise AudioFileError("this AIFF is compressed (%s); only plain "
                                     "PCM plays" % str(how)[2:-1])
        elif name == b"SSND":
            f.seek(at)
            i.start = at + 8 + _be(f.read(4), 0, 4)
            i.size = min(at + n, end) - i.start
    return i


_KBPS = ((32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
         (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))
_HZ = (44100, 48000, 32000)


def _mp3_head(b, p):
    """(rate, channels, kbps, frame bytes, samples, side info) of the Layer
    III header at `p`, or None if there is not one."""
    if p + 4 > len(b) or b[p] != 0xFF or b[p + 1] & 0xE6 != 0xE2:
        return None
    ver = b[p + 1] >> 3 & 3                 # 3 MPEG-1, 2 MPEG-2, 0 MPEG-2.5
    br, hz = b[p + 2] >> 4, b[p + 2] >> 2 & 3
    if ver == 1 or hz == 3 or br in (0, 15):
        return None
    one = ver == 3
    rate = _HZ[hz] >> (0 if one else 1 if ver == 2 else 2)
    kbps = _KBPS[0 if one else 1][br - 1]
    mono = b[p + 3] >> 6 == 3
    n = 1152 if one else 576
    size = n * 125 * kbps // rate + (b[p + 2] >> 1 & 1)
    return (rate, 1 if mono else 2, kbps, size, n,
            (17 if mono else 32) if one else (9 if mono else 17))


def _mp3(f, end):
    i = _Info()
    i.kind = "MP3"
    i.fmt = c_media.MP3
    at = 0
    f.seek(0)
    h = f.read(10)
    while len(h) == 10 and h[:3] == b"ID3":     # tags, cover art and all
        at += 10 + (h[6] << 21 | h[7] << 14 | h[8] << 7 | h[9])
        if h[5] & 0x10:
            at += 10
        f.seek(at)
        h = f.read(10)
    # the first header that is followed by another one like it
    f.seek(at)
    b = f.read(16384)
    p, got = 0, None
    while True:
        p = b.find(b"\xff", p)
        if p < 0:
            break
        got = _mp3_head(b, p)
        if got:
            nxt = _mp3_head(b, p + got[3])
            if (nxt and nxt[:2] == got[:2]) or at + p + got[3] >= end:
                break
            got = None
        p += 1
    if not got:
        return None
    i.rate, i.chans, i.kbps, size, n, side = got
    i.start = at + p
    x = p + 4 + side
    if b[x:x + 4] in (b"Xing", b"Info"):
        # A frame of no sound that says how long the file is, how to seek
        # in it, and (LAME's) how much silence the encoder added.
        flags = _be(b, x + 4, 4)
        q = x + 8
        if flags & 1:
            i.frames = _be(b, q, 4) * n
            q += 4
        if flags & 2:
            q += 4
        if flags & 4:
            i.toc = bytes(b[q:q + 100])
            q += 100
        if flags & 8:
            q += 4
        i.start += size
        if i.frames > 0:
            i.kbps = (end - i.start) * 8 * i.rate // i.frames // 1000
            lame = _be(b, q + 21, 3)
            if b[q:q + 4] in (b"LAME", b"Lavf", b"Lavc") and lame:
                pad, tail = lame >> 12, lame & 0xFFF
                i.skip = pad + 529          # ...and the decoder's own delay
                i.frames -= pad + tail
    i.size = end - i.start
    if i.frames <= 0 and i.kbps:
        i.frames = -(i.size * i.rate // (i.kbps * 125))     # a guess, so < 0
    return i


def _read_info(f):
    f.seek(0, 2)
    end = f.tell()
    f.seek(0)
    h = f.read(12)
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        i = _wav(f, end)
    elif h[:4] == b"FORM" and h[8:12] in (b"AIFF", b"AIFC"):
        i = _aiff(f, end)
    else:
        for tag, what in ((b"OggS", "an Ogg"), (b"fLaC", "a FLAC")):
            if h[:4] == tag:
                raise AudioFileError("this is %s file; mp3, wav and aiff "
                                     "play" % what)
        if h[4:8] == b"ftyp":
            raise AudioFileError("this is an M4A file; mp3, wav and aiff play")
        i = _mp3(f, end)
        if i is None:
            raise AudioFileError("not an mp3, wav or aiff file")
        return i
    if not i.fbytes or not i.start or i.rate <= 0:
        raise AudioFileError("this %s has no sound in it" % i.kind)
    n = i.size // i.fbytes
    i.frames = n if i.frames < 0 else min(n, i.frames)
    return i


# ------------------------------------------------------------ the player
class Track:
    """A file being played. play() makes one."""

    def __init__(self, path, loop=False, volume=1.0, at=0, done=None):
        self.path = path
        self.name = path.split("/")[-1]
        self.loop = loop
        self.done = done
        self.playing = False        # sounding: not paused, not over
        self.live = False           # it has the external input
        self._volume = volume
        self._snd = self._oscs = None
        self._f = open(path, "rb")
        try:
            i = self.info = _read_info(self._f)
            if i.frames == 0:
                raise AudioFileError("this %s has no sound in it" % i.kind)
            self.duration = abs(i.frames) / i.rate
            self._buf = bytearray(_CHUNK)
            self._mv = memoryview(self._buf)
            c_media.open(i.fmt, i.rate, i.chans, 0, 0)
        except Exception:
            self._f.close()
            raise
        self.live = True
        self._place(at)

    def __repr__(self):
        i = self.info
        return "%s  %s  %s %d Hz %s%s" % (
            self.name, _clock(self.duration), i.kind, i.rate,
            "mono" if i.chans == 1 else "stereo",
            ("" if self.playing else "  (paused)") if self.live else "  (over)")

    # ---- where in the file
    def _place(self, at):
        """Point the reader at `at` seconds. -> (skip, limit), for C."""
        i = self.info
        at = max(0.0, min(float(at), self.duration))
        n = int(at * i.rate)
        if i.fmt == c_media.MP3:
            skip, off = i.skip, 0
            left = i.frames if i.frames > 0 else -1
            if n > 0:
                # Near enough: MP3 has no index, only (sometimes) a table
                # of a hundred places.
                k = at / self.duration * 100
                if i.toc:
                    a = min(int(k), 99)
                    lo = i.toc[a]
                    hi = i.toc[a + 1] if a < 99 else 256
                    off = int((lo + (hi - lo) * (k - a)) / 256 * i.size)
                else:
                    off = int(k / 100 * i.size)
                skip = 0
                if left > 0:
                    left = max(0, left - n)
        else:
            skip, off, left = 0, n * i.fbytes, i.frames - n
        self._f.seek(i.start + off)
        self._left = i.size - off
        self._marks = [(0, at)]     # (the output frame it starts at, where)
        self._heard = 0             # output frames, as of the last _poll()
        self._made = 0
        self._ended = False
        c_media.flush(skip, left)

    @property
    def position(self):
        """Seconds into the file, as heard."""
        if not self.live:
            return 0.0
        _q, played, _m, _d, _b, rate = c_media.stats()
        while len(self._marks) > 1 and self._marks[1][0] <= played:
            self._marks.pop(0)
        frame, at = self._marks[0]
        return min(at + (played - frame) / rate, self.duration)

    def seek(self, at):
        """Go to `at` seconds. Exact in a WAV or AIFF, close in an MP3."""
        self._need()
        was = self.playing
        self._place(at)
        self._fill(20000)
        if was:
            c_media.run(True)

    # ---- the transport
    def _need(self):
        if not self.live:
            raise AudioFileError("%s is over; play() it again" % self.name)

    def _amp(self):
        v = max(0.0, min(float(self._volume), MAX_VOLUME))
        return max(v * _UNITY, 0.0001)      # amy reads 0 as "not said"

    def _start(self):
        import synth
        amy = synth.amy
        self._snd = synth.Group("audiofile")
        self._oscs = self._snd.Oscs(2)
        a = self._amp()
        self._oscs.send(0, wave=amy.AUDIO_EXT0, vel=1.0, amp=a, pan=0.0)
        self._oscs.send(1, wave=amy.AUDIO_EXT1, vel=1.0, amp=a, pan=1.0)
        self._fill(60000, 8192)
        self.resume()

    def pause(self):
        if self.live:
            self.playing = False
            c_media.run(False)

    def resume(self):
        self._need()
        self.playing = True
        c_media.run(True)

    def volume(self, v=None):
        """0..2.2; 1 is as loud as a full-scale file plays cleanly."""
        if v is not None:
            self._volume = v
            if self._oscs is not None and self._oscs.live:
                for c in (0, 1):
                    self._oscs.send(c, amp=self._amp())
        return self._volume

    def stop(self):
        global _cur
        if not self.live:
            return
        self.live = self.playing = False
        c_media.close()
        self._f.close()
        if self._snd is not None:
            self._snd.release()
        if _cur is self:
            _cur = None

    # ---- the main loop's half
    def _fill(self, us, enough=None):
        """Decode for about `us`, or until `enough` frames are queued."""
        import time
        t0 = time.ticks_us()
        while True:
            left = us - time.ticks_diff(time.ticks_us(), t0)
            if left <= 0:
                return
            r = c_media.step(min(left, 3000))
            if r == c_media.NEED:
                n = min(_CHUNK, self._left)
                n = self._f.readinto(self._mv[:n]) if n > 0 else 0
                if n:
                    c_media.feed(self._mv, n)
                    self._left -= n
                else:
                    c_media.eof()
            elif r == c_media.FULL:
                return
            elif r == c_media.DONE:
                made = c_media.stats()[2]
                self._made += made
                if not self.loop or not made:
                    if not self._ended:
                        self._ended = True
                        c_media.last()
                    return
                # round again, straight on from the last sample
                i = self.info
                self._f.seek(i.start)
                self._left = i.size
                self._marks.append((self._made, 0.0))
                c_media.again(i.skip, i.frames if i.frames > 0 else -1)
            if enough and c_media.stats()[0] >= enough:
                return

    def _poll(self):
        if not self._oscs.live:     # the app that started it has quit
            self.stop()
            return
        if not self.playing and not self._ended:
            return
        if not self._ended:
            # AS MUCH AS HAS BEEN PLAYED since last time and a bit over,
            # not so much a frame: an app at 13 frames a second plays four
            # times as much between two of them as one at 60. Twice over
            # when it is getting low.
            q, played, _m, _d, _b, rate = c_media.stats()
            n = played - self._heard
            self._heard = played
            n += n if q < rate else n // 4
            self._fill(80000, q + max(n, 1200))
        elif c_media.stats()[0] == 0:
            fn = self.done
            self.stop()
            if fn:
                fn()


def _clock(s):
    s = int(s + 0.5)
    return "%d:%02d" % (s // 60, s % 60)


def _find(name):
    """A bare name from an app is in its own folder first, like its
    pictures; one typed at the prompt is in the working directory."""
    if name.startswith("/"):
        return name
    try:
        import art, synth
        if synth.app() is None:
            try:
                open(name, "rb").close()
                return name
            except OSError:
                pass
        return art.path(name) or name
    except ImportError:
        return name


def play(name, loop=False, volume=1.0, at=0, done=None):
    """Play a file, from `at` seconds in, and return its Track. Whatever
    was playing stops. `done()` is called when it reaches its end."""
    global _cur
    name = _find(name)
    open(name, "rb").close()        # a typo must not stop the music
    stop()
    t = Track(name, loop, volume, at, done)
    _cur = t
    try:
        t._start()
    except Exception:
        t.stop()
        raise
    return t


def current():
    """The Track that is playing or paused, or None."""
    return _cur


def playing():
    return _cur is not None and _cur.playing


def stop():
    if _cur is not None:
        _cur.stop()


def pause():
    if _cur is not None:
        _cur.pause()


def resume():
    if _cur is not None:
        _cur.resume()


def hold(on):
    """HOST ONLY: an exclusive program has the machine, so whatever is
    playing waits where it is, and carries on after."""
    if _cur is not None and _cur.playing:
        c_media.run(not on)


def stats():
    """How it is keeping up: seconds in hand, and how many of AMY's blocks
    found nothing waiting (which is a gap you can hear)."""
    q, _p, _m, dry, bad, rate = c_media.stats()
    return {"ahead": q / rate, "gaps": dry, "bad_bytes": bad}


def poll():
    """HOST ONLY: from tulip.py's tick."""
    if _cur is not None:
        t = _cur
        try:
            t._poll()
        except Exception as e:      # the card came out, say
            t.stop()
            print("%s stopped: %r" % (t.name, e))
