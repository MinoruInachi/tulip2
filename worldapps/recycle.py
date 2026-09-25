"""recycle — a 90s breakbeat slicer.

Load a break (a drum loop, a .wav in the user directory's breaks/
folder), see its waveform, and the app finds the HITS — each drum
strike — by peak-finding on an amplitude envelope, the way ReCycle did
it in 1994. Tap a hit on the waveform and it plays, each hit loaded
into AMY as its own memory-PCM preset. One finger drags to pan, a
pinch or the wheel zooms, and the zoom runs from the whole break down
to individual samples.

The decisions, each of which earns its keep:

- HITS LOAD LAZILY, on the first tap. A 90-second break is eight
  megabytes and forty thousand wire messages through AMY's base64
  transfer path; loading every hit up front stalls the open for
  seconds, while one hit is a few hundred messages and lands faster
  than the finger lifts. `_loaded` remembers, so the second tap is
  free.
- THE ENVELOPE IS COMPUTED ONCE and serves both jobs: onset detection
  reads it, and the waveform draws from it at coarse zooms (a column
  spanning thousands of samples has no business touching them all).
  Deep zooms read the samples directly, strided — the pixie rule that
  work must shrink as the window does.
- ONE SAMPLE ARRAY, no bytes copy. The file reads straight into an
  array('h') via readinto (an array is a writable buffer), and a hit's
  bytes for AMY come back out through a memoryview slice. Apache at
  ninety seconds is 8 MB held once, not twice.
- MEMORY-PCM PRESETS ARE A NUMBER SPACE NOBODY ALLOCATES, so this app
  claims 7000..7000+MAX_HITS and says so here: clear of the ROM bank
  (0..23), the gamma banks (256+), and anything else in the tree
  today. `closing` unloads every preset it loaded — AMY RAM does not
  come back on its own.
- THE FIRST HIT IS SAMPLE 0 always. A break starts on the one; an
  onset detector that misses the downbeat because the file starts
  mid-transient would slice everything after it correctly and still be
  wrong where it counts.
"""

import os
import struct
from array import array

import amy
import surfer
import synth
import ui

W, H = ui.W, ui.APP_H

BAR_H = 48                  # the top row: breaks, zoom, status
WAVE_Y = BAR_H + 4
WAVE_H = H - WAVE_Y - 26    # the waveform pane
HINT_Y = H - 20

ENV_N = 256                 # samples per envelope window (5.8 ms)
ENV_STRIDE = 4              # samples inspected per window: peaks survive
MIN_GAP_MS = 40             # two hits closer than this are one hit
MAX_HITS = 512              # a breakbeat is ~10 hits/sec, so this is a
                            # LONG-FILE number: 128 was 1.4/sec over the
                            # 90 s Apache and the floor escalated until
                            # only two crests in the whole track passed
PRESET_BASE = 7000          # memorypcm preset numbers: 7000..7511
MIN_VIEW = 1024             # deepest zoom, in samples across the pane
VOL_MAX = 3.0               # the knob's top; the group's bus gain
VOL_DEFAULT = 2.0

C_BG = surfer.rgb(24, 22, 40)
C_BG2 = surfer.rgb(34, 30, 56)      # alternate hit shading
C_WAVE = surfer.rgb(120, 200, 160)
C_WAVE2 = surfer.rgb(96, 168, 210)  # ...in the alternate regions
C_ONSET = surfer.rgb(255, 190, 60)
C_BAR = surfer.rgb(40, 36, 64)
C_TEXT = surfer.rgb(220, 220, 235)
C_DIM = surfer.rgb(140, 140, 160)

snd = synth.Group("recycle")


def _load_wav(path):
    """A 16-bit PCM WAV into an array('h'), mono (left channel kept).

    The RIFF walk is by chunk, because afconvert and friends put LIST
    and fact chunks before data and a reader that assumes offset 44 is
    a reader that works until the first real file. The samples land in
    the array THROUGH readinto — an array is a writable buffer, so the
    file's bytes become int16s with no intermediate copy, which matters
    at eight megabytes a break."""
    f = open(path, "rb")
    try:
        if f.read(12)[:4] != b"RIFF":
            raise ValueError("not a wav")
        rate, chans, bits = 44100, 1, 16
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                raise ValueError("no data chunk")
            cid, sz = hdr[:4], struct.unpack("<I", hdr[4:])[0]
            if cid == b"fmt ":
                fmt = f.read(sz)
                chans = struct.unpack("<H", fmt[2:4])[0]
                rate = struct.unpack("<I", fmt[4:8])[0]
                bits = struct.unpack("<H", fmt[14:16])[0]
            elif cid == b"data":
                if bits != 16:
                    raise ValueError("%d-bit; 16 needed" % bits)
                n = sz // 2
                smp = array("h", bytes(2 * n))   # n zeros, then filled
                got = f.readinto(smp)
                if got is None or got < 2 * n:
                    n = (got or 0) // 2
                if chans == 2:
                    half = n // 2
                    mono = array("h", bytes(2 * half))
                    for i in range(half):
                        mono[i] = smp[2 * i]
                    smp = mono
                return smp, rate
            else:
                f.seek(sz + (sz & 1), 1)
    finally:
        f.close()


def _build_env(smp):
    """Peak amplitude per ENV_N-sample window, strided.

    The stride is legal because a drum hit is not one sample wide: a
    transient that mattered spans dozens, so inspecting every fourth
    sample moves the measured peak by nothing that survives the
    detector's thresholds — and it is the difference between one and
    four million iterations on the longest break."""
    n = len(smp)
    nw = (n + ENV_N - 1) // ENV_N
    env = array("H", bytes(2 * nw))
    i = 0
    for w in range(nw):
        m = 0
        end = i + ENV_N
        if end > n:
            end = n
        for j in range(i, end, ENV_STRIDE):
            v = smp[j]
            if v < 0:
                v = -v
            if v > m:
                m = v
        env[w] = m
        i += ENV_N
    return env


def _find_hits(env, rate):
    """Onset windows out of the envelope: a rise above the floor, out
    of a quiet-enough run, with a refractory gap so one snare is one
    hit. Returns window indices; 0 is always first (the downbeat is a
    hit whether or not it looks like one).

    If a long break yields more than MAX_HITS the floor is raised and
    the pass rerun — fewer, stronger hits, rather than a truncated list
    whose tail is silently untappable. GENTLY (x1.3): a x1.5 ladder
    jumped the 90 s Apache from 281 hits straight to 2, right past every
    useful floor in between. And the rise test is FLOOR-relative, not
    peak-relative: on a long file with one loud crest, peak/16 was a
    jump no hit in a quieter section could ever make."""
    nw = len(env)
    if nw == 0:
        return [0]
    peak = max(env)
    if peak == 0:
        return [0]
    min_gap = max(2, (MIN_GAP_MS * rate) // (1000 * ENV_N))
    floor_k = 0.12
    for _ in range(8):
        floor = int(peak * floor_k)
        jump = max(1, floor >> 2)
        hits = [0]
        last = 0
        prev = env[0]
        for i in range(1, nw):
            e = env[i]
            if (e > floor and e > prev + jump
                    and i - last >= min_gap):
                # the rise crested here; the hit STARTS where the rise
                # left the valley, so walk back down it
                j = i
                while j > last + 1 and env[j - 1] < env[j]:
                    j -= 1
                if j - last >= min_gap:
                    hits.append(j)
                    last = i
            prev = e
        if len(hits) <= MAX_HITS:
            return hits
        floor_k *= 1.3
    return hits[:MAX_HITS]


class Recycle(ui.App):
    def build(self):
        scr = self.ui
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        scr.add(surfer.rect(0, 0, W, BAR_H, C_BAR))

        self.smp = array("h")
        self.rate = 44100
        self.hits = []          # sample offsets, ascending, [0] first
        self.hit_windows = []
        self.view_s = 0         # first sample on screen
        self.view_n = 1         # samples across the pane
        self.dirty = False
        self.status_text = ""
        self.pending = None     # a load deferred to frame()
        self.drag = None        # (start_x, view_s at down, moved)
        self.pinch = None       # (dist, view_n, mid_sample)
        self.name = ""
        self._loaded = set()    # hit indices already in AMY
        self._nloaded = 0       # presets to unload on closing
        self.oscs = snd.Oscs(2, oneshot=True)
        self.rr = 0

        # ---- the top bar: one button per break, zoom, status -------
        # breaks/ under EVERY root — the user directory and a mounted
        # SD card (fs.roots(), internal first, so a name in both
        # drawers means the internal one). The card is where big
        # records belong; the internal flash is small on real hardware.
        x = 8
        import fs
        found = {}
        for r in fs.roots():
            try:
                for f in sorted(os.listdir(r + "breaks")):
                    if f.endswith(".wav") and f not in found:
                        found[f] = r + "breaks/" + f
            except OSError:
                pass
        names = sorted(found)
        self.break_names = names
        self.break_paths = found
        for nm in names[:6]:
            label = nm[:-4][:9]
            bw = 10 * len(label) + 14
            b = surfer.button(x, 10, bw, 28, label)
            b.callback = (lambda _v, n=nm: self._pick(n))
            scr.add(b)
            x += bw + 6
        for lbl, fn in (("-", lambda _v: self._zoom(1 / 1.5, W // 2)),
                        ("+", lambda _v: self._zoom(1.5, W // 2)),
                        ("fit", lambda _v: self._fit())):
            bw = 34 if lbl != "fit" else 44
            b = surfer.button(x, 10, bw, 28, lbl)
            b.callback = fn
            scr.add(b)
            x += bw + 6

        # play/stop share one spot: a button's legend is baked when it
        # is made, so the label change IS two buttons with one hidden —
        # atlas's drawn-button reasoning, done with whole widgets
        self.play_b = surfer.button(x, 10, 52, 28, "play")
        self.play_b.callback = lambda _v: self._toggle_play()
        scr.add(self.play_b)
        self.stop_b = surfer.button(x, 10, 52, 28, "stop")
        self.stop_b.callback = lambda _v: self._toggle_play()
        scr.add(self.stop_b)
        self.stop_b.node.hidden = True
        x += 52 + 6
        self.playing = False
        self.play_i = -1        # last hit triggered
        self.play_t0 = 0        # synth.ticks_ms() at sample 0

        # volume is the GROUP's bus level (synth.py's per-app mixing),
        # so it covers taps and the transport alike. 0..3x with the
        # default at 2: these are somebody's records, mastered quiet
        # next to a synth patch, and 1.0 was reported as pretty low.
        k = surfer.knob(x, (BAR_H - 40) // 2, 40)
        k.value = VOL_DEFAULT / VOL_MAX
        k.callback = self._volume
        k.color = C_WAVE        # the default chrome is dim on this bar
                                # (tb303's tint-with-contrast lesson)
        scr.add(k)
        x += 40 + 6
        snd.volume(VOL_DEFAULT)

        self.status = surfer.label("", x + 6, 16, C_TEXT, ui.FONT_SMALL)
        scr.add(self.status)

        # ---- the waveform pane ------------------------------------
        self.img = surfer.image_new(W, WAVE_H)
        self.spr = surfer.sprite(self.img, 0, WAVE_Y)
        scr.add(self.spr)

        # the playhead is a moved RECT, never part of the image: the
        # image redraw is a per-column Python loop and the playhead
        # moves every frame. A rect cannot be resized (rally's note)
        # but .x_pos is writable, which is all a playhead needs.
        self.ph = surfer.rect(0, WAVE_Y, 2, WAVE_H, C_TEXT)
        self.ph.hidden = True
        scr.add(self.ph)

        # a clipped group over the pane carries the touch handler: a
        # group with set_clip is hittable, and the sprite under it
        # keeps drawing (solitaire's rule — the handler on an ancestor)
        g = surfer.group(0, WAVE_Y)
        g.set_clip(W, WAVE_H)
        g.on_touch = self._touch
        scr.add(g)

        scr.add(surfer.label(
            "tap a hit to play it - drag pans, wheel or pinch zooms",
            8, HINT_Y, C_DIM, ui.FONT_SMALL))

        if not names:
            # the empty state is every fresh machine, so it says where
            # breaks come from rather than only what is missing
            self._say("no breaks yet - download 'breaks' from world")
        else:
            self._say("pick a break")
        self._redraw()

    # ---- loading ----------------------------------------------------
    def _pick(self, name):
        # deferred to frame(): a load takes real time, and doing it
        # inside the button's touch dispatch stalls the tap's own frame
        self.pending = name
        self._say("loading %s..." % name)

    def _do_load(self, name):
        try:
            smp, rate = _load_wav(self.break_paths.get(name,
                                                       "breaks/" + name))
        except (OSError, ValueError) as e:
            self._say("%s: %s" % (name, e))
            return
        self._stop_play()       # the hits it was walking are going away
        self._unload_all()
        self.smp, self.rate = smp, rate
        self.name = name[:-4]
        self._say("slicing...")
        self.env = _build_env(smp)
        self.hit_windows = _find_hits(self.env, rate)
        self.hits = [w * ENV_N for w in self.hit_windows]
        self._loaded = set()
        self._fit()
        secs = len(smp) / rate if rate else 0
        self._say("%s: %.1fs, %d hits" % (self.name, secs, len(self.hits)))

    def _hit_span(self, i):
        a = self.hits[i]
        b = self.hits[i + 1] if i + 1 < len(self.hits) else len(self.smp)
        return a, b

    def _ensure_loaded(self, i):
        if i in self._loaded:
            return
        a, b = self._hit_span(i)
        raw = bytes(memoryview(self.smp)[a:b])
        amy.load_sample_bytes(raw, preset=PRESET_BASE + i,
                              midinote=60, sr=self.rate)
        self._loaded.add(i)
        if len(self._loaded) > self._nloaded:
            self._nloaded = len(self._loaded)

    def _unload_all(self):
        for i in self._loaded:
            amy.unload_sample(PRESET_BASE + i)
        self._loaded = set()

    # ---- playback ---------------------------------------------------
    def _play(self, i):
        self._ensure_loaded(i)
        self.oscs.send(self.rr, wave=amy.PCM, preset=PRESET_BASE + i,
                       note=60, vel=1)
        self.rr = (self.rr + 1) % 2
        a, b = self._hit_span(i)
        self._say("%s: hit %d/%d  (%.0f ms)"
                  % (self.name, i + 1, len(self.hits),
                     1000 * (b - a) / self.rate))

    def _volume(self, frac):
        v = frac * VOL_MAX
        snd.volume(v)
        self._say("volume %d%%" % round(100 * frac))

    # ---- the transport ----------------------------------------------
    def _toggle_play(self):
        if self.playing:
            self._stop_play()
        elif len(self.smp):
            self.playing = True
            self.play_i = -1
            self.play_t0 = synth.ticks_ms()
            self.play_b.node.hidden = True
            self.stop_b.node.hidden = False

    def _stop_play(self):
        self.playing = False
        self.play_b.node.hidden = False
        self.stop_b.node.hidden = True
        self.ph.hidden = True

    def _play_tick(self):
        """Retrigger each hit as the clock reaches it. The clock is
        synth.ticks_ms() — audio time, so the slices land where the
        record put them — and a stalled frame fires the LATEST due hit
        once rather than the backlog (the timers' no-burst rule: a
        machine-gun of missed slices is worse than a dropped one)."""
        pos = (synth.ticks_ms() - self.play_t0) * self.rate // 1000
        if pos >= len(self.smp):
            self._stop_play()
            self._say("%s: done" % self.name)
            return
        nxt = self.play_i
        while nxt + 1 < len(self.hits) and self.hits[nxt + 1] <= pos:
            nxt += 1
        if nxt != self.play_i:
            self.play_i = nxt
            self._play(nxt)
        # one hit of lookahead, so the wire transfer for the NEXT
        # slice happens while this one sounds instead of late
        if self.play_i + 1 < len(self.hits):
            self._ensure_loaded(self.play_i + 1)
        x = (pos - self.view_s) * W // self.view_n if self.view_n else -1
        if 0 <= x < W:
            self.ph.x_pos = x
            self.ph.hidden = False
        else:
            self.ph.hidden = True

    # ---- view -------------------------------------------------------
    def _fit(self):
        self.view_s = 0
        self.view_n = max(len(self.smp), 1)
        self.dirty = True

    def _clamp(self):
        total = max(len(self.smp), 1)
        if self.view_n > total:
            self.view_n = total
        if self.view_n < MIN_VIEW:
            self.view_n = MIN_VIEW
        if self.view_s > total - self.view_n:
            self.view_s = total - self.view_n
        if self.view_s < 0:
            self.view_s = 0

    def _zoom(self, factor, about_x):
        # the sample under about_x stays under it, pixie's invariant
        anchor = self.view_s + (about_x * self.view_n) // W
        self.view_n = int(self.view_n / factor)
        self._clamp()
        self.view_s = anchor - (about_x * self.view_n) // W
        self._clamp()
        self.dirty = True

    # ---- input ------------------------------------------------------
    def _touch(self, phase, x, y):
        if not len(self.smp):
            return
        if phase == surfer.TOUCH_DOWN:
            self.drag = [x, self.view_s, False]
        elif phase == surfer.TOUCH_MOVE and self.drag:
            dx = x - self.drag[0]
            if abs(dx) > 6:
                self.drag[2] = True
            self.view_s = self.drag[1] - (dx * self.view_n) // W
            self._clamp()
            self.dirty = True
        elif phase == surfer.TOUCH_UP:
            if self.drag and not self.drag[2]:
                s = self.view_s + (x * self.view_n) // W
                i = self._hit_at(s)
                if i is not None:
                    self._play(i)
            self.drag = None

    def _hit_at(self, s):
        for i in range(len(self.hits) - 1, -1, -1):
            if self.hits[i] <= s:
                return i
        return None

    def _gestures(self):
        """The pinch, polled — a handler cannot see the second finger.
        Two contacts zoom by the ratio of their x-spans, anchored at
        the midpoint; the drag handler above already owns one finger,
        so the pinch simply overrides while both are down."""
        pts = surfer.touches()
        if len(pts) == 2:
            (x0, y0), (x1, y1) = (pts[0][1], pts[0][2]), (pts[1][1], pts[1][2])
            if not (WAVE_Y <= y0 <= WAVE_Y + WAVE_H
                    and WAVE_Y <= y1 <= WAVE_Y + WAVE_H):
                return
            d = abs(x1 - x0)
            mid = (x0 + x1) // 2
            if d < 8:
                return
            if self.pinch is None:
                self.pinch = (d, self.view_n, mid)
                self.drag = None          # the pan hands over
            else:
                d0, n0, mid0 = self.pinch
                self.view_n = max(1, (n0 * d0) // d)
                anchor = self.view_s + (mid0 * self.view_n) // W
                self._clamp()
                self.view_s = anchor - (mid * self.view_n) // W
                self._clamp()
                self.dirty = True
        else:
            self.pinch = None

    # ---- drawing ----------------------------------------------------
    def _redraw(self):
        img = self.img
        img.fill(C_BG, 0, 0, W, WAVE_H)
        n = len(self.smp)
        if n:
            self._draw_wave()
        img.flush()
        self.spr.damage()
        self.dirty = False

    def _draw_wave(self):
        img = self.img
        smp, env = self.smp, self.env
        s0, vn = self.view_s, self.view_n
        mid = WAVE_H // 2
        half = mid - 2
        spp = vn / W                       # samples per column
        coarse = spp >= ENV_N * 2
        hits = self.hits
        hi = 0
        onset_cols = set()
        for k in range(len(hits)):
            c = int((hits[k] - s0) * W // vn) if vn else -1
            if 0 <= c < W:
                onset_cols.add(c)
        for x in range(W):
            a = s0 + int(x * spp)
            b = s0 + int((x + 1) * spp)
            if b <= a:
                b = a + 1
            # which hit does this column start in — the alternating
            # shading that makes the slices readable at any zoom
            while hi + 1 < len(hits) and hits[hi + 1] <= a:
                hi += 1
            while hi > 0 and hits[hi] > a:
                hi -= 1
            alt = hi & 1
            bg = C_BG2 if alt else C_BG
            if alt:
                img.fill(bg, x, 0, 1, WAVE_H)
            if coarse:
                wa, wb = a // ENV_N, (b + ENV_N - 1) // ENV_N
                if wb > len(env):
                    wb = len(env)
                m = 0
                for wi in range(wa, wb):
                    v = env[wi]
                    if v > m:
                        m = v
                h = (m * half) >> 15
                if h:
                    img.fill(C_WAVE2 if alt else C_WAVE,
                             x, mid - h, 1, 2 * h)
            else:
                stride = int(spp // 24) + 1
                lo = hi2 = 0
                jb = b if b <= len(smp) else len(smp)
                for j in range(a, jb, stride):
                    v = smp[j]
                    if v < lo:
                        lo = v
                    if v > hi2:
                        hi2 = v
                y0 = mid - ((hi2 * half) >> 15)
                y1 = mid - ((lo * half) >> 15)
                img.fill(C_WAVE2 if alt else C_WAVE,
                         x, y0, 1, max(1, y1 - y0))
            if x in onset_cols:
                img.fill(C_ONSET, x, 0, 1, WAVE_H)

    # ---- the app model ---------------------------------------------
    def frame(self):
        if self.pending:
            name, self.pending = self.pending, None
            self._do_load(name)
        self._gestures()
        # wheel(): (x, y, dx, dy) — a notch zooms about the pointer
        for (wx, wy, dx, dy) in surfer.wheel():
            if WAVE_Y <= wy <= WAVE_Y + WAVE_H and dy:
                self._zoom(1.3 if dy < 0 else 1 / 1.3, wx)
        if self.playing:
            self._play_tick()
        if self.dirty:
            self._redraw()
        return True

    def _say(self, s):
        self.status_text = s
        self.status.set_text(s[:44])

    def deactivate(self):
        # an instrument, not a music box: the walk is driven from
        # frame(), which stops here — but the CLOCK would not, and
        # coming back to a break that silently skipped ahead reads as
        # broken. Stop honestly instead.
        self._stop_play()
        snd.mute()

    def activate(self):
        snd.unmute()

    def closing(self):
        self._unload_all()
        snd.release()


# bound, not thrown away: the REPL pokes at a running app directly
# (recycle.app._play(3) at the prompt), and so does make's smoke drive
app = Recycle()
app.present()
