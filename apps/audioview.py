"""audioview — what AMY is actually putting out, drawn four ways.

Scope, waveform, spectrum, spectrogram; left and right, full width. It
is a diagnostic — plug a synth in, look at the signal — and it is also
this repo's answer to "how fast can we draw things that are not baked
bitmaps", which is why it says how long its own frame took.

WHERE THE SAMPLES COME FROM. amy keeps `amy_out_block`, the int16
interleaved block it last filled, and `drivers/audio_tap.h` reads it:

    c_amy.scope(n)      -> (left, right), n ints -32768..32767
    c_amy.levels()      -> (left, right), 0..1, the PEAK since last call
    c_amy.spectrum(n)   -> (left, right), n ints 0..255, dB
    c_amy.blocks()      -> blocks rendered, a real time base

The peak is the one that needs the render hook rather than a poll: amy
renders 344 blocks a second (128 samples each -- the build's
BLOCK_SIZE_BITS) and a frame loop looks 60 times, so a waveform sampled
at frame rate misses five blocks in six and every transient in them. The FFT is in C for the blunter reason — 2048
butterflies is not something MicroPython should be asked to do 60 times
a second.

WHAT DOES THE DRAWING. Two images (one per channel) and two
`surfer.layer` nodes over them. A layer is a WRAP-SCROLLING strip, so
the two timeline views need no blitting of their own: write one column
per frame into the image as a ring, move the offset, and the compositor
does the scroll. The two per-block views leave the offset at zero and
redraw in place.

WHAT IT COSTS, measured on the desktop (the app reports its own number,
so a device can be held against this):

    img.fill(), whole 1024x250 pane      0.004 ms
    img.lines(), 256-point polyline      0.700
    c_amy.scope(256), both channels      0.008
    building those 256 points in Python  0.023

That first pair is the surprise, and it decided the design. The classic
scope trick is to ERASE THE LAST TRACE by drawing it again in the
background colour, on the assumption that a full clear must be
expensive — and here it is exactly backwards: a fill is a memset and
lands in microseconds, while the polyline is a per-pixel rasteriser and
costs 175 times more. So the scope clears its pane and draws once
instead of drawing twice.

The other views never clear at all, for a different reason: they touch
only the column that changed. The two timeline views write ONE column
per frame into a ring and let the layer's offset do the scrolling, so
what they cost does not depend on how much history is on screen.
"""
import time

import surfer

import ui

try:
    import c_amy
except ImportError:                    # a build with no AMY at all
    c_amy = None

W, H = ui.W, ui.APP_H

BG = surfer.rgb(8, 9, 12)
PANE_BG = surfer.rgb(14, 16, 22)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(130, 138, 156)
TRACE_L = surfer.rgb(120, 220, 255)
TRACE_R = surfer.rgb(140, 255, 170)
GRID = surfer.rgb(30, 34, 44)

VIEWS = ("Scope", "Wave", "Spectrum", "Spectrogram")
TAB_H = 30
# The top row carries three things now: the tabs, the SOURCE switch and
# the readout. The tabs gave up the width — four of them at 130 is still
# 19 mm a tab on the panel, well past a fingertip — because a radio has
# to be as wide as its labels and the readout has to stay readable.
TAB_W = 520
SRC_X = TAB_W + 24
PANE_Y = (TAB_H + 6, TAB_H + 6 + (H - TAB_H - 12) // 2 + 2)
PANE_H = (H - TAB_H - 12) // 2
MID = PANE_H // 2              # the zero line, in every view that has one

# THE BLOCK IS ASKED FOR, NEVER WRITTEN DOWN: it is a build flag
# (BLOCK_SIZE_BITS, 128 samples on every tulip2 target) and the timeline
# views turn c_amy.blocks() into pixels through it -- a literal 256 here
# scrolled ten seconds of audio across the pane in five.
BLOCK = c_amy.limits().get("block", 256) if c_amy else 256
RATE = c_amy.limits().get("rate", 44100) if c_amy else 44100
POINTS = 256                   # scope points per channel: one per sample of
                               # the tap's 256-sample WINDOW (two blocks now
                               # that a block is 128; audio_tap.h)
BINS = 64                      # spectrum bars
# The spectrogram gets its own, finer, count: it is drawing ROWS of a
# picture rather than bars you read individually, and 64 of them over a
# 250 px pane is a 4 px band per bin — visibly striped. 128 is what a
# 256-point transform actually has (TAP_N/2), so this asks for all of
# them. The detail knob still takes them away when the frame cannot pay.
GRAM_BINS = 128
SECONDS = 10.0                 # what the timeline views hold

# THE FRAME BUDGET, and why this app has one at all.
#
# Drawing into an image is CPU work on the pixels, and on the P4 those
# pixels live in PSRAM. Measured on the panel, against the same calls on
# a laptop:
#
#                            device      desktop
#   fill a 1024x250 pane     8,525 us      4 us
#   fill a 4x250 column        364         0.6
#   lines(), 256 points    112,670       700      (440 us PER SEGMENT)
#
# So the desktop's 2.3 ms scope is a QUARTER OF A SECOND there, and the
# first version of this app made the machine look hung — because it was:
# everything else, the task bar and ^Q included, waits behind a frame.
#
# THEN THE WAVE VIEW WAS TAKEN APART on the panel, because "drawing a few
# rectangles" had no business costing 31 ms. Per call, on the device:
#
#   surfer.tick(), nothing changed   16.49 ms   <- the PANEL's own frame
#   layer.set_offset()                3.46      <- a band shift, per pane
#   c_amy.levels()                    2.17      <- see below
#   img.fill(), a 2x250 column        0.57
#
# The first number reframes all of the others: tick() waits for vsync,
# and the panel is 60.4 Hz, so 16.5 ms is the FLOOR and anything under it
# is free. The wave view went 31.6 -> 17.4 ms a frame (i.e. to the floor)
# by fixing three things, none of them the drawing:
#
#  1. IT WAS DAMAGING THE WHOLE PANE. `set_offset` on a fast layer band-
#     shifts what is already composed and asks for only the newly exposed
#     sliver back; calling damage() as well threw that away and repainted
#     1024x250 twice a frame. -12 ms.
#  2. levels() WAS RE-COPYING A BLOCK THE HOOK ALREADY HAD. The render
#     hook copies every block as it is made; the accessors were copying
#     it again, three times a frame, out of PSRAM. They only do it now
#     where no hook exists (web). -2 ms.
#  3. IT WAS SHIFTING EVERY FRAME FOR 1.7 PIXELS. A band shift costs its
#     AREA, not its distance, so waiting for MIN_ADV pixels does the same
#     work a quarter as often. -5 ms.
#
# Where the four stand on the panel now, at the settled detail:
#
#   scope        49.8 ms/frame   (bottomed out: detail 0.12, every 8)
#   wave         17.4            (vsync-bound)
#   spectrum     26.7            (detail 0.12, every 7)
#   spectrogram  17.3            (vsync-bound, and back to FULL detail)
#
# The scope is the one that is still slow, and it is slow for reasons
# that belong to surfer rather than to this app: a full-pane img.fill()
# is 8.5 ms (a memset the PPA could do) and img.lines() is 440 us PER
# SEGMENT (a rasteriser paying a fixed cost per call). Both are worth
# fixing there; nothing this app does can avoid them while it draws a
# trace one point per sample.
#
# The answer is not a smaller constant, which would be wrong on one of
# the two machines. The app measures itself and gives up detail until it
# fits: points and bins first, and if the floor is still too slow it
# draws on every Nth frame instead — so the picture slows down and the
# MACHINE does not.
# WHAT THE BUDGET IS MEASURED AGAINST, and the first version had it
# wrong in two ways that between them cost the spectrogram most of its
# resolution on the panel. Both were found by measuring the real host
# loop (framebench.py; BENCH.md, 2026-07-31).
#
# 1. IT WATCHED THE APP'S OWN FRAME, WHICH IS BLIND TO THE COMPOSITOR.
#    An app's frame only DAMAGES; the compositor does the work at the
#    top of the next one. The scope damages both panes, so 19.5 ms of
#    its 27.9 ms a frame is compose it cannot see — while the
#    spectrogram at FULL detail is 10.3 ms inside a loop still paced at
#    60 fps with room to spare. One number was much too strict and the
#    other much too lax, from the same constant.
# 2. IT COULD NOT RECOVER. It cut above 12 ms and climbed only below 4,
#    and nothing this app draws on the panel is ever below 4 — so one
#    expensive frame at startup dropped the spectrogram to detail 0.216
#    (27 bins of 128) and it sat in that dead band for the rest of the
#    session. Hysteresis has to be a band you can cross BOTH ways.
#
# So the budget is the WALL CLOCK against the panel's own period, which
# asks the only question that matters — is the machine keeping up — and
# asks it about the whole frame. A paced loop climbs back to full
# detail; a loop that is genuinely late gives detail up, whatever the
# lateness is spent on.
OVER = 1.15            # ...late enough, for long enough, to cost detail
UNDER = 1.02           # ...and comfortably inside the period to earn it
HOLD = 5               # consecutive late frames before cutting: a tab
                       # switch damages the screen and is not an overload
MIN_DETAIL = 0.12

# ...and how far the timeline must have moved before it is worth moving.
#
# `set_offset` on a fast layer is a BAND SHIFT: one DMA that slides the
# whole band already on screen, and its cost is the AREA rather than the
# distance — 3.46 ms a pane on the P4 whether it moves one pixel or
# eight. So this was 4 for a while, which bought back 5 ms a frame and
# cost every column its width: four pixels of history at a time reads as
# BLOCKY, because it is.
#
# It is 1 again now that surfer's rasterizer and the levels() copy have
# given the frame its headroom back. Shifting every frame costs ~7 ms of
# the 16.5 ms the panel allows, and the timeline advances 1.7 px a frame
# instead of jumping 4 — which is the difference between a wave editor
# and a bar chart.
MIN_ADV = 1

# A HOT colormap, black through red and orange to white, as 32 steps.
# Built rather than tabled by hand: the shape is three linear ramps that
# overlap, which is easier to read as arithmetic than as 32 triples.
def _hot(n=32):
    out = []
    for i in range(n):
        t = i / (n - 1.0)
        r = min(1.0, t * 3.0)
        g = min(1.0, max(0.0, t * 3.0 - 1.0))
        b = min(1.0, max(0.0, t * 3.0 - 2.0))
        out.append(surfer.rgb(int(r * 255), int(g * 255), int(b * 255)))
    return out


HOT = _hot()



class Audioview(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, BG))

        self.tabs = surfer.tabs(0, 0, TAB_W, TAB_H + 1, VIEWS, TAB_H, PANE_BG,
                                surfer.rgb(20, 22, 30))
        root.add(self.tabs)
        self.tabs.callback = self.switched
        # THE SOURCE: what amy rendered, or what came in the ADC. A radio
        # rather than two checkboxes, because it is one choice with two
        # answers -- which is the whole distinction the widget exists for.
        self.src = surfer.radio(SRC_X, 4, ("AMY out", "Audio in"), False)
        root.add(self.src)
        self.src.callback = self.source
        self.stat = surfer.label("", SRC_X + self.src.node.w + 20, 9, DIM,
                                 ui.FONT_SMALL)
        root.add(self.stat)

        # ONE image per channel, shared by every view: 1024 x 250 is half a
        # megabyte, and four views' worth would be four megabytes of PSRAM
        # for pictures only one of which is on screen.
        self.imgs, self.layers = [], []
        for ch in range(2):
            img = surfer.image_new(W, PANE_H, 0)      # 0 = opaque 565
            img.fill(PANE_BG)
            lay = surfer.layer(img, 0, PANE_Y[ch], W)
            lay.fast_scroll(True)
            root.add(lay)
            self.imgs.append(img)
            self.layers.append(lay)
        root.add(surfer.label("L", 8, PANE_Y[0] + 4, DIM, ui.FONT_SMALL))
        root.add(surfer.label("R", 8, PANE_Y[1] + 4, DIM, ui.FONT_SMALL))

        self.view, self.cursor, self.acc = 0, 0, 0.0
        self.ms, self.blocks, self.dsum, self.rate = 0.0, 0, 0, 0.0
        self.t0 = time.ticks_ms()
        self.detail, self.every, self.skip = 1.0, 1, 0
        self.erase_redraw, self.last = False, [None, None]
        # the wall clock, and the panel's own period to hold it against --
        # a machine fact, asked for rather than guessed
        self.wall_t0, self.wall, self.late = None, 0.0, 0
        self.period = 1000.0 / max(1.0, surfer.frame_rate(ui.HOST_FPS))
        # AUTO GAIN, and a scope wants one: AMY's output at a comfortable
        # listening level is a few thousand of 32768, which at 1:1 is a
        # flat line with a wobble. This is the decaying peak the last few
        # seconds reached; the trace is scaled to it, so a quiet patch
        # still fills the pane and a loud one still fits inside it.
        self.gain = 0.05

        self.clear()
        self.erase_redraw = self.pick_erase()
        self.clear()
        # surfer nodes cannot be walked from Python, so the app says what
        # it drew. The tuning state is on the app itself now.
        self.ui.view = {"tabs": self.tabs, "images": self.imgs,
                        "layers": self.layers, "source": self.src}

    def source(self, i):
        if c_amy is not None:
            c_amy.tap_source(i)
        self.clear()                       # the old signal is not this one

    def clear(self):
        """Wipe both panes and put the offsets back. Every view owns the
        whole image, so switching has to hand it over clean."""
        for ch in range(2):
            self.imgs[ch].fill(PANE_BG)
            self.imgs[ch].fill(GRID, 0, MID, W, 1)
            self.layers[ch].set_offset(0)
            self.last[ch] = None
        self.cursor = 0
        self.acc = 0.0

    def switched(self, i):
        self.view = i
        self.clear()

    # ------------------------------------------------------------ views
    def scale_to(self, peak):
        """px per unit sample, from the decaying peak. Floored so silence
        does not divide by nothing and turn dither into a skyline."""
        if peak > self.gain:
            self.gain = peak
        else:
            self.gain = self.gain * 0.985 + peak * 0.015
        return (MID - 2) / max(0.05, self.gain)

    def pts_for(self, n, floor):
        v = int(n * self.detail)
        return floor if v < floor else v

    def pick_erase(self):
        """Clear the pane, or redraw the last trace in the background?
        MEASURE IT, because the answer is opposite on the two machines.
        A desktop clear is 0.004 ms against a 0.18 ms polyline, so
        clearing wins by 40x; on the P4 a clear is 8.5 ms of PSRAM
        against a 3 ms trace, so redrawing wins. Hard-coding either one
        would be right on one machine and three times too slow on the
        other."""
        t = time.ticks_us()
        self.imgs[0].fill(PANE_BG)
        clear_us = time.ticks_diff(time.ticks_us(), t)
        # The question is only whether a clear is EXPENSIVE HERE. It is 4
        # us on a laptop and 8,500 on the panel, so the threshold does
        # not need to be delicate — and comparing against a probe shape
        # was worse than useless, because the shape it drew was not the
        # shape the views draw and it chose the clear on the device,
        # where a clear is the one thing to avoid.
        return clear_us > 2000

    def draw_scope(self):
        """The last block, one point per sample — erased by whichever of
        the two ways self.pick_erase() measured as cheaper here."""
        pts_n = self.pts_for(POINTS, 32)
        chans = c_amy.scope(pts_n)
        step = W // pts_n
        peak = 0
        for ch in range(2):
            for v in chans[ch]:
                if v > peak:
                    peak = v
                elif -v > peak:
                    peak = -v
        k = self.scale_to(peak / 32768.0)
        redraw = self.erase_redraw
        for ch in range(2):
            if redraw:
                old = self.last[ch]
                if old:
                    self.imgs[ch].lines(old, PANE_BG, 1)
            else:
                self.imgs[ch].fill(PANE_BG)
            self.imgs[ch].fill(GRID, 0, MID, W, 1)
            pts = []
            samples = chans[ch]
            for i in range(pts_n):
                y = MID - int(samples[i] / 32768.0 * k)
                pts.append((i * step, y))
            self.imgs[ch].lines(pts, TRACE_L if ch == 0 else TRACE_R, 1)
            self.last[ch] = pts
            self.layers[ch].damage()

    def draw_wave(self, adv):
        """A wave-editor scroll: one column of peak per step, written
        into the image as a RING, and the scroll itself is the layer's
        offset.

        AND NOTHING IS DAMAGED HERE, which is the whole performance
        story. `set_offset` on a fast layer BAND-SHIFTS what is already
        on screen (one DMA) and dirties only the newly exposed sliver —
        `adv` pixels wide, not 1024. Calling `damage()` as well, which
        the first version did, threw that away and repainted the entire
        pane every frame: two of those is the whole screen, and a
        full-screen compose is ~20 ms on the P4. It is the difference
        between 31 ms a frame and 3."""
        lv = c_amy.levels()
        cur = self.cursor
        k = self.scale_to(max(lv))
        for ch in range(2):
            h = int(lv[ch] * k)
            if h > MID - 2:
                h = MID - 2
            self.imgs[ch].fill(PANE_BG, cur, 0, adv, PANE_H)
            self.imgs[ch].fill(GRID, cur, MID, adv, 1)
            if h > 0:
                self.imgs[ch].fill(TRACE_L if ch == 0 else TRACE_R,
                                   cur, MID - h, adv, h * 2 + 1)

    def draw_spectrum(self):
        """Bars, in dB — as ONE filled polygon, not one rectangle per
        bar.

        A staircase over the bin tops, closed along the bottom, is the
        same picture in a single call. That matters more than it sounds:
        a Python-to-C call costs ~150 us on the device, so 64 bars drawn
        as 128 fills was 19 ms of CALLING, and the budget answered by
        cutting the bars to eight — which is exactly the blockiness you
        do not want. One poly is one call, and the rasterizer under it
        walks an active edge window now."""
        bins = self.pts_for(BINS, 16)
        chans = c_amy.spectrum(bins)
        bw = W // bins
        redraw = self.erase_redraw
        for ch in range(2):
            vals = chans[ch]
            pts = [(0, PANE_H)]
            for b in range(bins):
                v = vals[b] * (PANE_H - 2) // 255
                x = b * bw
                pts.append((x, PANE_H - v))
                pts.append((x + bw, PANE_H - v))
            pts.append((W, PANE_H))
            # ...and STROKED, not filled. A filled staircase covers the
            # whole pane, and covering the whole pane costs what clearing
            # it does however you spell it — 20 ms on the device, which
            # is what forced the bars down to eight. The outline touches
            # only the pixels the shape actually has, so 64 bars cost
            # less than 8 filled ones did.
            old = self.last[ch]
            if redraw and old:
                self.imgs[ch].lines(old, PANE_BG, 1)
            elif not redraw:
                self.imgs[ch].fill(PANE_BG)
            self.imgs[ch].lines(pts, TRACE_L if ch == 0 else TRACE_R, 1)
            self.last[ch] = pts
            self.layers[ch].damage()

    def draw_spectrogram(self, adv):
        """One column of the same spectrum per step, coloured hot, in the
        same ring the wave view uses — and, like it, damaging nothing:
        the layer's band shift moves what is already composed and asks
        for only the sliver back. Low frequencies at the bottom."""
        bins = self.pts_for(GRAM_BINS, 8)
        chans = c_amy.spectrum(bins)
        cur = self.cursor
        bh = PANE_H // bins + 1
        for ch in range(2):
            vals = chans[ch]
            for b in range(bins):
                self.imgs[ch].fill(HOT[vals[b] >> 3], cur,
                                   PANE_H - (b + 1) * PANE_H // bins,
                                   adv, bh)

    # ------------------------------------------------------------- frame
    def frame(self):
        t0 = time.ticks_us()
        # THE WALL SAMPLE COMES FIRST, before every early return below,
        # and that is not tidiness — it is the difference between a
        # control loop and a runaway. Taken after the `every` skip it
        # measured the period across the frames it had just decided to
        # skip, so the number it fed back was proportional to the knob
        # it was turning: late -> skip more -> "later" -> skip more, and
        # it pinned itself at every=8 with a reported 132 ms frame on a
        # machine that was keeping up perfectly well.
        prev = self.wall_t0
        self.wall_t0 = t0
        if prev is not None:
            w = time.ticks_diff(t0, prev) / 1000.0
            # A GAP IS NOT A SLOW FRAME. A backgrounded app's frame() is
            # never called, so coming back shows seconds; folding that in
            # would cost the detail it took a minute to earn.
            if w < self.period * 4:
                self.wall = self.wall * 0.8 + w * 0.2
        if c_amy is None:
            self.stat.set_text("no AMY in this build")
            return True
        view = self.view
        # ...and on every Nth frame when even the least detail was too
        # slow. The tab strip, the task bar and ^Q all live on the frames
        # this skips, which is the whole point of skipping them.
        if self.every > 1:
            self.skip += 1
            if self.skip % self.every:
                return True
        # HOW FAR THE TIMELINE MOVES is counted in BLOCKS, not frames: a
        # frame loop that drops to 40 fps must not make ten seconds of
        # audio into fifteen seconds of picture. c_amy.blocks() counts
        # the COMPILED block (344 a second at 128 samples), and W pixels
        # for SECONDS of them gives pixels-per-block; the
        # accumulator carries the fraction.
        blocks = c_amy.blocks()
        d = blocks - self.blocks
        self.blocks = blocks
        per_block = W / (SECONDS * float(RATE) / BLOCK)
        self.acc += d * per_block
        adv = int(self.acc)
        if adv > W // 4:                 # came back from another app
            adv = W // 4
            self.acc = 0
        elif adv < MIN_ADV and view in (1, 3):
            # not far enough to be worth a band shift: keep the change
            # in the accumulator, and let the PEAK keep accumulating in
            # C — levels() is only read when a column is actually drawn,
            # so the column covers everything that happened under it.
            return True
        else:
            self.acc -= adv

        if view == 0:
            self.draw_scope()
        elif view == 2:
            self.draw_spectrum()
        elif adv > 0:
            if view == 1:
                self.draw_wave(adv)
            else:
                self.draw_spectrogram(adv)
            self.cursor = (self.cursor + adv) % W
            for ch in range(2):
                # the newest column is at the RIGHT edge, which is which
                # way a wave editor and a spectrogram both run
                self.layers[ch].set_offset(self.cursor)

        ms = time.ticks_diff(time.ticks_us(), t0) / 1000.0
        self.ms = self.ms * 0.9 + ms * 0.1
        # ...against the panel's own period. The sample itself was taken
        # at the top of this function; see there for why.
        period = self.period
        # GIVE UP DETAIL BEFORE FRAMES: a coarser trace is still a trace,
        # while a frame nobody gets is a machine that feels broken.
        if self.wall > period * OVER:
            self.late += 1
            if self.late >= HOLD:
                self.late = 0
                if self.detail > MIN_DETAIL:
                    self.detail = max(MIN_DETAIL, self.detail * 0.7)
                elif self.every < 8:
                    self.every += 1
        else:
            self.late = 0
            if self.wall < period * UNDER:
                if self.every > 1:
                    self.every -= 1
                elif self.detail < 1.0:
                    self.detail = min(1.0, self.detail * 1.05)
        # blocks per second, smoothed: 344 is the number to expect at
        # 44.1 kHz with the 128-sample block (172 at 256), and less means the
        # render is not keeping up — which is worth seeing on a screen
        # that exists to show what the audio is doing.
        # ...summed over the window, not sampled from the last frame:
        # `d` is what THIS frame saw and the window is several frames.
        self.dsum += d
        el = time.ticks_diff(time.ticks_ms(), self.t0)
        if el >= 250:
            self.rate = (self.rate * 0.5
                         + (self.dsum * 1000.0 / el) * 0.5)
            self.dsum = 0
            self.t0 = time.ticks_ms()
        # the tab already says which view this is, and the row has 250px
        self.stat.set_text("%.1f/%.1f ms  %.0f blk/s  x%.0f  d%.2f%s"
                           % (self.ms, self.wall, self.rate,
                         1.0 / max(0.001, self.gain), self.detail,
                         "" if self.every == 1 else "/%d" % self.every))
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Audioview().present()
if __name__ == "__main__":
    ui.run_standalone()
