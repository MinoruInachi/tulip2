# tulip2 board benchmark

`import bench` from the on-screen REPL, or over serial — and over serial
note that a SINGLE Ctrl-C only returns you to the on-screen prompt
(tulip.py's host loop owns it); it takes **two within 1.5 s** to reach
the serial REPL. A driver that reopens the port in a loop will also
strap the board into DOWNLOAD mode; `esptool.py -p <port> run` gets it
back.

> ### 2026-12-26: tracker at two frames a second
>
> Elecrow, straight after a reboot, the demo song playing, 2.5 s each:
>
> ```
>                                             fps   render load
>   as it was                                 1.9      0.67
>   each note lets go of the one before       6.8      0.51
>   ...and the view turns pages              55.8      0.43
>   stopped                                  60.3      0.08
> ```
>
> Nine voices that never let go left the MicroPython task a fifth of its
> core, and following the playhead repainted the whole grid every row
> (50 ms of Python, 52 of compose).

> ### 2026-12-26: sharing the screen over USB crackled the analog output
>
> Elecrow, 48 kHz, 64-sample blocks, so 750 blocks a second is no audio
> lost. 8 held DX7 voices (render load 0.54), tracker's screen in front,
> 1024x600 at quality 75, QuickTime taking the camera, 4 s each:
>
> ```
>                                       off   15 fps   60 fps asked (20 sent)
>   as shipped                         750.3   628.7    581.8
>   tinyusb log at errors only         750.2   698.6    670.1
>   ...and the USB task under AMY         -    750.3    750.2
>   the same, load 0.81                749.0   749.7       -
> ```
>
> An idle synth (load 0.08) lost nothing even as shipped. It was
> the SENDING: the same picture at quality 10 lost 2 blocks a second.
> Not memory contention (AXI QoS and a rate limit on DMA2D moved
> nothing) and not the JPEG driver's one long cache flush.

> ### 2026-07-28: the clock cost a third of every frame
>
> parallax measured **mean 24.6 fps / 40.64 ms** on main — down 30% from
> the 35.1 recorded the evening before, and well outside the 33.3 ms a
> 30 fps lock has to fit in, which is what made locked play stop holding.
>
> It was not the compositor. Compose at 1024x600 measured 20737us
> against the previous day's 20678 — 0.3%, i.e. flat — so every PPA path,
> the 9-patch fill and `surf_damage_above` were all doing what they did
> before. The whole 12 ms was Python, on top.
>
> **`taskbar.tick()` cost 9.0 ms A FRAME**, effectively all of it in
> `taskbar._now()` → `time.localtime()` (~2 ms on this board, the rest
> in the allocation behind it). The bar polled the wall clock every
> frame so it could compare the formatted string against the last one.
> The compare is cheap; producing the string is not, and that was the
> assumption. The bar's *drawing* cost nothing throughout — a reserved
> strip has nothing above or below it, exactly as designed.
>
> Measured three ways, 630/630 drive calls every run:
>
> ```
>                       mean fps    ms   median   max   compose 1024x600
>   2026-07-27              35.1   28.5    35.4     -        20678 us
>   main, as flashed        24.6   40.6    24.4  34.2        20737
>   ...clock stubbed out    34.4   29.0    34.4  51.3        20711
>   fixed (poll 1/minute)   34.5   29.0    34.5  50.8        20732
> ```
>
> The middle row is the proof: same firmware, `taskbar._now` monkey-
> patched to a constant at the REPL, nothing else touched. cpu fell
> 37%/54% → 28%/42% with the fix.
>
> The lesson generalises past the clock: **an OS time call is not free
> here.** `time.ticks_ms()` is, `time.time()` is nearly, but
> `localtime()`/`gmtime()` are milliseconds. Nothing on the frame path
> may call one per frame.
>
> Two things this did NOT fix, both still open:
>
> - **Soft reset hard-crashed the P4X** while these were taken, 5/5
>   trials — fixed since, in `ui: the chrome font is set after init, not
>   at import`. Measure with a HARD reset if you are on anything older.
> - **Minimum fps is unchanged** by the clock fix: 7.8 before, 8.5
>   after. That one is parallax's respawn, and it has its own section.
>
> ### ...and the minimum is the death sequence, not GC
>
> The worst two frames of a 600-frame run land at the SAME sample
> indices every time — 112 and 208, and `DEATH_FRAMES` is 96, so 112 is
> `die()` and 112 + 96 = 208 is `restart()`. Nothing else exceeded ~50 ms
> against a 29 ms median, so those two frames WERE the min-fps number:
>
> ```
>   sample idx   run 1     run 2
>     112 die()   81.3 ms   76.9 ms
>     208 restart 167.3    163.0
>     next worst   54.2      52.7
> ```
>
> **Not GC.** `gc.threshold` from the shipped -1 down to 8192 moved
> nothing — min stayed 8.5-8.6 fps and the worst frame 116±1 ms across
> four settings. A collection pause does not repeat to within 1%.
> (`gc.collect()` itself is 1.8 ms on an empty heap and 38 ms at 359 KB
> allocated, in a 24.7 MB PSRAM heap — real, but not this.)
>
> parallax's song is one `Seq` of 114 events; `die()` wipes them and
> `restart()` writes all 114 back inside a single frame. The first
> measurement of that put it at **3.42 ms an event** and blamed AMY's
> sequencer. **That number was wrong, and wrong in an instructive way.**
>
> ### The 3.42 ms was a synth that did not exist
>
> The harness sent `synth=17` with no `Synth` allocated there. Sending to
> a synth that does not exist is a CLIFF in AMY — instrumented on the
> board at 15.0 ms an event against 78 us for an allocated one, 240x —
> and the whole figure was measuring that cliff. parallax allocates its
> synths (`bass`, `stab`, and `drum` via `adopt(10)`), so it was never on
> that path. Its real cost was 642 us an event.
>
> The lesson is about the harness, not AMY: **a synthetic AMY benchmark
> must allocate what it sends to**, or it measures the error path. The
> caveat was noted at the time and still under-called it by 5x; "the
> shape holds either way" was not true.
>
> ### Where the 642 us actually went (c_amy.seqprof, on hardware)
>
> Instrumenting the message path — a cycle-counter bracket per stage,
> kept separate from AMY's own AMY_DEBUG profiler so the render loop
> stays untouched — split it, for 120 events on an allocated synth:
>
> ```
>   wall (MicroPython)          77.0 ms      642 us/event
>     amy_add_message (all C)    9.4 ms       78 us   12%
>       parse                    2.0 ms     16.6 us
>       amy_clear_event          0.18 ms     1.5 us
>       sequencer_add_event      7.1 ms
>         delta_release          0.02 ms
>         amy_event_to_deltas    7.0 ms       59 us
>   amy.message() alone (Python) 75.2 ms     627 us   ~88%
> ```
>
> **AMY's C was 12% of it.** The other ~88% was `amy.message(**kwargs)`
> building the wire string in Python: it slices the keyword map twice per
> argument, calls a handler per argument and accumulates with `+=`, and
> every one of those allocates — which on a PSRAM heap is the expensive
> thing. `amy_clear_event`, the obvious suspect, is 1.5 us.
>
> ### What fixed it
>
> Three things, in the order they were measured. Only the first is AMY's:
>
> - **amy PR 1001** (sequencer events stored as wire strings, parsed at
>   play time) took the C add path from 78 us to 13.6 us an event, and —
>   the real prize — removed the unallocated cliff from the add path
>   entirely, 15,008 us to 19.2 us. It relocates rather than removes the
>   expansion: firing costs 64 us an event allocated, ~4.1 ms
>   unallocated, and that now lands on the sequencer/render side.
> - **`Seq` caches its wire strings** (synth.py). A wire string is a pure
>   function of (tick, period, slot, kw) and `set()` is the only writer,
>   so mute/unmute joins what is already built.
> - **`c_amy.message()`**, installed over `amy.message`, so every send on
>   the machine gets it: 580 us -> 99 us.
>
> ```
>   120 events, allocated synth       before     after
>     mute()                          36.5 ms    2.8 ms
>     unmute()                        68.6 ms    3.1 ms
>     Seq build (120 set())             89 ms     25 ms
>     one amy.message()                580 us     99 us
>
>   parallax                          before     after
>     min fps                            8.5       21.4
>     mean fps                          34.5       36.3
>     worst frame                      117 ms    46.7 ms
> ```
>
> The MEAN moved as well as the minimum (34.5 -> 36.3), which the Seq
> cache alone did not do — that is every other send in the frame loop,
> `engine()` every frame and `pew()` every shot, getting faster too.
>
> Frame 208 is still the worst single frame, but at ~47 ms it is in the
> same band as ordinary heavy frames rather than a 3x outlier. What is
> left in it is the non-sequencer work `restart()` does — `oscs.unmute()`,
> `warb_off()` per saucer, `stab.all_off()` — which has never been
> measured separately.
>
> ### One trap worth keeping
>
> C's `snprintf("%.6f")` and MicroPython's own float formatter DISAGREE
> once a value needs more significant digits than a 24-bit mantissa
> carries — and single precision is what this port builds
> (`MICROPY_FLOAT_IMPL_FLOAT`):
>
> ```
>   999.999      snprintf 999.999023    MicroPython 999.999
>   12345.6789   snprintf 12345.679688  MicroPython 12345.68
>   123.456789   snprintf 123.456795    MicroPython 123.456792
> ```
>
> The last row is the nasty one: same digit count, different rounding.
> The first `c_amy.message()` used snprintf and shipped that bug; a
> 35-case corpus caught it. The fix is not a tolerance but a change of
> function — `mp_format_float()` IS what `'%.6f' %` runs and
> `mp_obj_print_helper(PRINT_STR)` IS what `str()` runs, so calling those
> makes agreement structural. Anything reimplementing an amy wire
> encoder outside Python has to do the same, in whatever language.

> **2026-07-27.** bench drives the host loop itself now. Under the app
> model an app BUILDS AND RETURNS rather than running a loop, so
> `import parallax` stopped producing frames and bench reported "no
> samples"; it now runs `surfer.tick()` then `ui.tick()` per frame, in
> tulip.py's order. Driving only `ui.tick()` composites nothing and
> reports thousands of empty frames a second — it briefly reported 319
> fps that way.
>
> On that footing parallax measures **mean 35.1 fps / median 35.4**
> against the 60.3 recorded below. Compose itself is unchanged (1024x600
> 20678us here vs 20109), so the difference is the FRAME, not the
> compositor: `surf_damage_above` arrived after these numbers were taken
> and every band shift now repairs what is painted above it, which the
> old figure never paid for. Locked play makes its 30 fps budget
> comfortably (33.1 ms/frame, measured on the panel).
Frozen into both boards, so the two run byte-identical code.

Why it is built the way it is:

- **No vsync.** parallax normally locks to 30 fps, which any board fast
  enough reports as "30" — the lock would hide the whole difference.
  `frame_rate(0)` unlocks. On the P4 this is a real measurement: three
  buffers mean present never blocks (`hal_p4.c`, `h_present`) and a
  divisor of 0 skips the vsync wait, so nothing clamps to panel rate.
  The max below (70.9 fps) sitting *above* the 69.7 Hz panel is the
  evidence.
- **No human.** A fixed script drives the controller through parallax's
  `parallax_auto` hook: the ship sweeps the full x range (frame cost
  tracks x) and fires on 2 of every 3 frames. Hand flying is not
  reproducible, and min/max would be noise.
- **The run validates itself.** It counts drive calls against target and
  prints `*** TRUNCATED` if the loop stopped early, so a short run can
  never be mistaken for a comparable one. (`SURF_SHOT` in the
  environment makes parallax stop itself at frame 75 — that is what the
  check is for.)

## 2026-07-31: where a frame's milliseconds actually go

The question was "can this board not do 30 fps, and is MicroPython the
reason". Both halves are answered, and neither answer is the one the
existing numbers suggested.

`framebench.py` measures the REAL host loop — four stamps a frame from
`tulip.profile`, so `surfer.tick()`, the polls and the app's own frame
are separated instead of being one total. That separation is the whole
point, because **`tick` is compose PLUS the vsync wait**, and a wait and
a cost are indistinguishable once they are added together. On the P4X,
300 frames each, driven frame by frame from the serial REPL:

```
                     wall     tick     poll      app     fps    verdict
  blit (control)    19.39    18.73     0.31     0.19    51.6    work-bound
  audioview wave    16.56     7.68     0.52     8.22    60.4    PACED
  audioview scope   27.91    19.53     0.81     7.36    35.8    work-bound
```

`blit` is the control: ONE full-screen opaque sprite, damaged every
frame, nothing drawn. It is the floor for anything that redraws the
whole screen.

Four things fall out, and the last one is the answer:

1. **The 16.5 ms of a "bare tick" is a SLEEP, not a cost.** The host
   paces itself to `ui.HOST_FPS`, so `wait_frame` waits one vsync; and
   `h_wait_frame` re-anchors and returns immediately once that vsync has
   already gone by, so the wait COLLAPSES the moment there is work. It
   does not add to an app's frame. The wave view proves it: 8.2 ms of
   app plus 7.7 ms of tick lands on 16.56 ms — the panel period exactly.
2. **The wave view is at 60 fps, not 30.** CLAUDE.md recorded it as
   "17.4 ms a frame, vsync-bound", which read as *just missing* 60. Its
   own meter is an EWMA over frames that mostly do no band shift at all;
   the loop it lives in runs at 60.4.
3. **MicroPython is not the bottleneck.** In the scope — the slow one —
   19.5 of its 27.9 ms is `tick`, i.e. the compositor moving two full
   panes, while everything Python does including its C calls is 7.4.
   Rewriting the app in C would attack the 7.4 and leave the 19.5.
4. **The ceiling for full-screen redraw is 51.6 fps**, and it is
   bandwidth. So 30 fps full-screen video is comfortable ON THE COMPOSE
   PATH — 19.4 ms of a 33.3 ms budget — with ~14 ms left for producing
   the pixels, which is a hardware JPEG decode and not a software one.
   Writing straight into the presented buffer instead would skip the
   19.4 entirely.

The scope's `tick` (19.53) and the control's (18.73) agreeing to within
4% is the tell: the scope clears and redraws both panes, so it damages
very nearly the whole screen, and it is paying the same bandwidth the
control does. That is where its missing frames are — not in the
rasteriser, which the earlier pass already fixed, and not in Python.

Caveat on method: the frames were driven by `for _ in range(n):
tulip.frame()` at the serial REPL rather than by the host's own `while`
loop, which adds ~0.16 ms to `wall` (visible as the control's
19.39 against 19.23 of measured phases) and nothing to the other three.

### ...and the spectrogram was throwing away 5/6 of its resolution

The follow-up question was "why is the spectrogram lower fidelity on the
device than on the desktop". It was not the device.

`audioview` gives up detail when it cannot keep up, and the budget it
used was **its own frame time against a hand-picked 12 ms**. Two things
were wrong with that, and the numbers above are what exposed both:

- **The app's own frame is blind to the compositor.** The scope's frame
  measures 7.4 ms while the loop it lives in takes 27.9 — the other 19.5
  is compose, which the app never sees. The same constant is far too
  lax for that view and far too strict for the spectrogram, whose 10.3 ms
  frame sits inside a loop still paced at 60 fps.
- **It could not RECOVER.** It cut above 12 ms and climbed only below 4,
  and nothing this app draws on the panel is ever below 4 ms. So one
  expensive frame at startup dropped it into the dead band for good.
  Measured on the board: `detail 0.216`, i.e. **27 of 128 bins**, held
  for the rest of the session.

Forcing full detail showed the machine had been able to afford it all
along — 128 bins, `app` 10.3 ms, loop still **PACED at 60.1 fps**.

The budget is the WALL CLOCK against the panel's own period now. Cut
after 5 consecutive frames more than 15% over it, climb whenever inside
2% of it. After the fix, on the P4X:

```
  spectrogram   detail 1.000  every 1   app 10.3   wall 16.6   60.2 fps
  wave          detail 1.000  every 1   app  7.7   wall 16.5   paced
  scope         detail 0.120  every 2   app  5.1   wall 21.5   degraded
```

The scope still degrades and should: its cost is compose, and detail can
only partly reach that.

**One trap on the way, worth its own line.** The wall sample was taken
at the BOTTOM of the frame, after the `every` skip returns early — so it
measured the period across the frames it had just decided to skip, and
fed back a number proportional to the knob it was turning. Late -> skip
more -> "later" -> skip more: it pinned at `every=8` reporting a 132 ms
frame on a machine that was keeping up perfectly. A control loop must
not measure a quantity its own output multiplies.

## Baseline: ESP32-P4-Function-EV-Board v1.4 (chip rev v1.x)

IDF v5.5.1, 360 MHz, 32MB hex PSRAM @200MHz, EK79007 1024x600 @ 69.7 Hz.
`make esp32-p4` + `import bench`, 30 warmup + 600 measured frames,
630/630 drive calls both runs.

```
                run 1    run 2
  min fps        37.9     38.0      (26.4 / 26.3 ms)
  median         51.3     51.4
  mean           51.5     51.5      (19.42 / 19.40 ms)
  max            70.2     70.9      (14.2 / 14.1 ms)
  cpu (2 cores)  4%/24%   0%/25%
```

Run-to-run spread on the mean is under 0.1 fps, so a P4X difference
above ~1% is real signal rather than noise.

### Compose cost vs damaged area (same runs)

One opaque sprite, damaged and ticked 40x per size.

```
    size       run 1 us   run 2 us   us/kpx
    64x64          796.7      588.5    ~144-195
   128x128        2490.2     2490.9     152
   256x256        8231.0     7829.7    ~119-126
   512x512       14823.3    14830.0      56.6
  1024x600       34588.5    34575.9      56.3
```

Read this with two caveats:

1. **Large areas are solid, small areas are not.** 512x512 and 1024x600
   repeat to within 0.05%; 64x64 varies 26% between runs (few reps, and
   at that size scheduling dominates). Only the bottom two rows are
   worth comparing between boards.
2. **It is not an isolated blit.** The parallax scene is still attached
   when this phase runs, so a tick recomposites whatever intersects the
   damage rect. The test sprite is opaque and on top, so the compositor's
   occlusion early-out should skip the layers underneath — and a run
   started from a genuine reboot (no parallax scene) measured 512x512 at
   14854.7 us, within 0.2% of the numbers above, which supports that.
   That reboot run then crashed on an unrelated REPL paste, so treat it
   as supporting evidence, not proof.

The flattening to ~56 us/kpx at the top two sizes is the bandwidth
floor; the higher per-pixel cost at small sizes is the fixed per-op
overhead (the ~85 us PPA floor) spread over fewer pixels.

## Result: P4X (chip rev v3.2) vs P4 (rev v1.x)

Same frozen bench, two runs each, 630/630 drive calls every time.
P4X board reports **rev v3.2** (not v3.1; our REV_MIN_301 window is
301-399, so it is in range).

```
  metric      P4 v1.x    P4X v3.2    change
    min fps      38.0       37.3      -1.7%
    median       51.3       61.3     +19.4%
    mean         51.5       60.3     +17.1%
    max          70.6       84.6     +19.9%
    panel      69.7 Hz    60.4 Hz    (changed — see below)
```

```
  damaged area    P4 us     P4X us     change
    64x64           693        442     -36.2%   (noisy, ignore)
    128x128        2491       1208     -51.5%
    256x256        8030       3950     -50.8%
    512x512       14827      11342     -23.5%
    1024x600      34582      20109     -41.9%
```

Run-to-run spread is under 0.5% on both boards for everything except
the 64x64 row, so these deltas are real.

**The PPA change is doing real work.** The clock only went up 11%
(360 -> 400 MHz), but compose cost at large areas fell 42-51%, and
full-screen us/kpx went 56.3 -> 32.7. That is far more than the clock
can explain, so the credit belongs to the wider PPA SRM block / 2D-DMA
(8x8 -> 32x32). This is exactly what phase 2 exists to separate, and it
answers the question the fps number alone could not.

Three things worth staring at:

1. **Minimum fps did not improve at all** (-1.7%, i.e. unchanged within
   noise) while median and max went up ~20%. Whatever bounds the worst
   frames is not compose bandwidth and did not change with the silicon.
   For a game the min is what you feel, so this is the number to chase
   next — it is now the whole story of parallax's frame-time spread.
   **Chased, 2026-07-28** — see the top of this file. It was not compose
   and not the silicon: it was two frames a run building wire strings in
   Python, and min went 8.5 -> 21.4 fps once they stopped.
2. **512x512 improved much less than its neighbours** (-23.5%, against
   -51% at 256x256 and -42% at full screen). Non-monotonic, repeatable
   across both runs. Unexplained; possibly how that size tiles into the
   new 32x32 block. Worth a look before trusting any "cost per area"
   model.
3. **The panel refresh changed, 69.7 -> 60.4 Hz.** Not a rev v3.x
   feature — a side effect of the DSI PHY PLL reference clock moving
   from PLL_F20M to XTAL (see the port_p4.c comment). Arguably an
   improvement: 60.4 is nearly the standard 60, so `frame_rate(30)`
   locks to 30.2 instead of the old 34.8.

### The one porting bug this shook out

The first P4X image booted MicroPython and then abort()ed with no
message (the board logs at ERROR level, and the HAL abort prints
nothing). addr2line on the crash PC pinned it to
`_mipi_dsi_ll_set_phy_pllref_clock_source`, inlined into
`esp_lcd_new_dsi_bus`.

Cause: `drivers/port_p4.c` set `.phy_clk_src = MIPI_DSI_PHY_CLK_SRC_DEFAULT`.
On IDF >= 5.5.3 that name is a compatibility #define for
`MIPI_DSI_PHY_PLLREF_CLK_SRC_DEFAULT_LEGACY` (PLL_F20M), which is not a
legal PLL reference on v3.x silicon — so it compiles clean and hits
`default: abort()` in the HAL switch at boot.

Fix: leave `phy_clk_src` at 0. `esp_lcd_new_dsi_bus` then picks
PLL_F20M for v1.x and XTAL for v3.x based on the configured minimum
revision, so one line is correct for both boards.

## What was expected from the P4X (written before the board arrived)

Rev v3.1 changes two things that both push this number up, which is why
the second phase is here at all — mean fps alone cannot separate them:

- **CPU 360 -> 400 MHz** (+11%). The parallax game loop is MicroPython
  and the textgrid cell composer is a per-pixel CPU path, so this lifts
  phase 1 roughly in proportion.
- **PPA SRM block 8x8 -> 32x32, 2D-DMA widened to match.** This should
  show up as *lower us/kpx at the large areas* in phase 2 while the
  small-area rows stay put (the per-op setup floor is unchanged).

So: if phase 1 improves ~10% and phase 2's bottom rows do not move, the
gain is just the clock. If the 512x512 and 1024x600 rows drop
materially, the wider block is doing real work.

Not expected to change: the panel. MIPI DSI is untouched in rev v3.x, so
`frame_rate(0)` should still report ~69.7 Hz.

*(Both halves of that last paragraph turned out wrong in practice — the
DSI block is unchanged, but the PHY's PLL reference clock source is not,
and the panel landed at 60.4 Hz. Kept here as written for the record.)*

## Running it

```
make esp32-p4-flash  PORT=/dev/cu.usbserial-XXXX    # rev v1.x board
make esp32-p4x-flash PORT=/dev/cu.usbserial-XXXX    # rev v3.1 board
```

Then Ctrl-C on the serial console and `import bench`. Takes ~40 s.
`bench.run(frames=200)` for a shorter one; `bench.blits()` for phase 2
alone.

Gotcha that cost an hour: macOS will report the port as unopenable
(`termios.error (22, Invalid argument)`) if another app holds the USB
device. Check with
`ioreg -l -w 0 -r -n "CP2102N USB to UART Bridge Controller" -d 8 | grep IOUserClientCreator`
— a Chrome tab using Web Serial will show up there. Close it or replug.

## Addendum: full AMY_PROTO load (2026-07-22)

Same bench with AMY live (I2S master duplex + render tasks + MIDI task,
1 kHz tick): mean 53.8 fps vs 60.3 idle (min 37.7 — unchanged, max
71.1). The audio stack costs ~11% of mean compose throughput in
PSRAM/CPU contention; the worst frames are still bound elsewhere.

## Addendum: parallax with music (2026-07-22)

Bench with the full soundtrack (Juno groove + drums via AMY, DX7 zaps,
panned saucer warbles):

- Python-scheduled beats: mean 41.3, min 20.9 fps (47.8 ms spikes) —
  the per-beat wire-string churn triggers MicroPython GC pauses.
- AMY C sequencer (song uploaded once as tagged periodic events):
  mean 42.5, min 27.8 fps (36.0 ms). Worst frames improve 48 -> 36 ms
  vs Python scheduling; the rest is music render coinciding with the
  game's heavy frames, not GC. (An earlier 49.3/35.9 reading here was
  bogus — the song was silent: amy's wire encoder str()s a TUPLE
  sequence= arg into "H(0, 192, 100)" garbage. Pass a LIST.)

Rule: sequence music in AMY (`ticks=[tick, period, tag]` — list, not
tuple, and all THREE values); keep Python for event sounds only.

(The kwarg was `sequence=` when this was measured; amy 1.2.111 renamed it
to `ticks=` and made the last two values optional. Dropping `tag` is not a
shorthand — it stores the event where nothing can cancel it. The numbers
above are unaffected: it is the same `H` command on the wire.)

## 2026-08-02: what a `send_raw()` actually costs, and the 18x that wasn't

synth.py had carried this since 2026-07-27: *"the COST IS PER CALL, not
per message: 114 sequencer writes cost 55.7 ms as 114 send_raw() calls
and 2.7 ms as one — 18x, all of it Python/FFI plumbing rather than AMY."*
It was the whole justification for `_send_raw_batch`, and it came up
again because a scheduling message now owns the rest of its string
(amy 1.2.111 — the payload behind one `H` may be several messages, which
is a new ability, not a lost one), so `Seq` sends them one at a time.

**It was wrong by an order of magnitude.** P4X, three runs inside 0.5%,
using `Seq`'s own cached clear strings, the entire loop inside ONE timed
statement, and an identical loop calling a no-op subtracted as control:

| | us | per call |
|---|---|---|
| 114 no-op calls (control) | 566 | 5.0 |
| 114 individual `send_raw()` | **1911** | |
| 1 batched `send_raw()`, same 114 messages | **947** | |
| `send_raw` itself, control subtracted | | **11.8** |
| batching is worth | | **2.0x** |

1.9 ms not 55.7, 12 us a call not 489, 2x not 18x.

Where the old number came from: `babb36f` predates `c_amy.message()` and
predates `Seq` caching its wire strings, and its loop built every message
with the PYTHON `amy.message()` **inside the timed section** — ~550 us
each, so 62.7 ms for 114 on its own, more than the 55.7 ms the slow arm
was supposed to have cost in total. The two arms were not doing the same
work; it was timing message construction, not calls.

**2.0x is the ceiling, not the typical case.** A clear (`H0,0,7Z`) is the
shortest message there is, so amy's parse is near nothing and the fixed
per-call cost is the entire gap. Repeating it with real note events —
2854 chars for the same 114 — measured **1.0x**: batching bought nothing
at all, because parse dominates. For reference, amy's own ingest of 114
sequencer writes is 16.5 us on a laptop (0.14 us a message, timed from C
with no MicroPython in the path), so "not AMY" was always right.

Consequence: unbatching `Seq` costs **~1 ms** per 114-slot wipe on the
P4X, inside a 16.5 ms frame. Batching stays for everything else because
it cannot hurt — but nothing depends on it.

**This file already disagreed with itself and nobody noticed.** The
2026-07-28 entry above records a batched `mute()` of 120 events at
**2.8 ms** after the `c_amy.message()` and Seq-caching fixes. If a single
batched call is 2.8 ms and unbatching really cost 18x, the unbatched form
would be 50 ms — but the same entry attributes the whole 117 ms worst
frame to `restart()` doing far more than sending. The 18x was measured
before those fixes and never re-taken after them; the later numbers were
the refutation sitting in the same document. **When an optimisation's
justification predates two other optimisations on the same path, re-take
it before quoting it.**

### Two ways this measurement lies, both found the hard way

- **Anything amy `printf`s during a timed region is milliseconds of
  serial charged to the measurement.** A 60-char line at 115200 is
  ~5 ms. Two shapes had to be thrown out before the numbers made sense:
  periodic `vel=0` events make amy print `note off ... does not match
  note on` at the tick rate, and far-future note-ons make it print
  `forgotten pool overflow`. The first attempt read 230 ms for BOTH arms
  and a 1.0x ratio — entirely printf. Assert the board printed nothing.
- **A benchmark typed at the prompt measures the prompt** (the standing
  warning in CLAUDE.md). Put the whole loop inside one statement and
  carry a no-op control of the identical shape, so the loop's own 5 us an
  iteration is subtracted rather than attributed to the thing under test.

## 2026-08-12: AMY crackle on the P4 is PSRAM contention, not render cost

Reported from the bench as "crackle and slow down under just a few notes
of polyphony, render_load 0.6, an S3 handled this fine". Measured on the
TULIP_P4 (rev v0.1, 360 MHz, hex PSRAM at 200 MHz) over serial, with the
auto-saved pattern track (15 notes over a 32-step loop, three Juno
patches + one DX7, FX rack all zeros). The honest crackle meter
throughout is `c_amy.blocks()` against the wall clock — 172.3 blocks/s
is keeping up, anything less is audible — because `render_load` alone
CANNOT see this failure: it reports render time of the blocks that ran,
not the blocks that came late.

```
                                        blocks/s    render_load
  track headless, 12 s                   172.3      p50 0.42 max 0.59
  track + host loop + pattern app        155-176    max 0.44-0.69
  track + 6 live notes on top            126-160    max 0.83-1.06
  ...then amy's overload failsafe fires: engine silenced and reset
  track headless + img.fill PSRAM loop   124-127    (was 172.3 alone)
```

The last row is the proof, and it needs no UI at all: the track alone is
bit-perfect for as long as you watch, and a plain `img.fill()` loop into
a 512x512 image (~26 MB/s of CPU PSRAM writes) takes 27% of the audio
away. **CPU PSRAM traffic starves the render tasks.** Everything amy
renders from lives in PSRAM on this port (`ram_caps_synth` et al in
drivers/amy_p4.c), the DSI panel is already streaming the framebuffer
out of the same PSRAM at ~74 MB/s continuously, and the render loop's
osc sweep walks 1024 PSRAM-resident pointers per block per core. When
the app on screen repaints (pattern's roll, any compose-heavy frame),
its writes contend with render reads and blocks arrive late at loads
nowhere near 1.0.

The same measurement explains the whole report:

- **"crackle at 0.6"** — underruns from bandwidth contention, invisible
  to render_load by construction (above).
- **"slow down"** — `amybench` ramp: Juno saturates at **28 voices with
  the cores at ~50%/70%** (memory-bound, not CPU-bound; ~0.032 load per
  Juno voice, 0.036 per DX7 voice, 0.118 idle). A few live notes on top
  of the track pushed smoothed load past 0.98 for 250 ms and **amy's
  overload failsafe silenced and reset the synth** (api.c) — which from
  the bench reads as the machine giving up.
- Aggravators, each measured firing: amy's `note off ... does not match
  note on` fprintf lands in the AUDIO path and stderr is a blocking
  115200-baud UART on this board (~4 ms a line against a 5.8 ms block
  budget) — it fires when a transport joins mid-bar (downbeat() adopting
  a standing anchor means the first partial cycle plays offs for ons
  that never fired) and on every edit-while-playing rewrite; IDF's i2c
  error log (3 lines per failed transaction) does the same from the CV
  task, which scans the ADS1015 every audio block; and a pattern
  edit-while-playing rewrite costs 37-238 ms of send-path time
  (10 set_many adds + 54 clears, the 2026-07-28 add-cost numbers again).

What was ruled out: the FX rack (all zeros in the track), the app's
event writing (its wire strings are byte-identical to the beatexport
module's, modulo synth numbers and phase), and the sequencer itself
(headless playback is exact).

Fix directions, in expected value order — none applied yet:
1. Get amy's HOT state out of PSRAM, or shrink the sweep: an active-osc
   list upstream (the 1024-pointer walk per block per core is pure
   PSRAM latency), and/or internal-RAM placement for synth structs of
   ALLOCATED oscs. This moves the saturation ceiling and the contention
   sensitivity together.
2. Silence the audio path's printfs on device: stderr through a
   ring/no-op rather than the UART, or rate-limit amy-side. Cheap, and
   worth ~4 ms a line inside the block budget.
3. Gate the CV task's per-block I2C scan on CV actually being used, and
   stop re-probing a chip that NACKs (the error log storm is itself
   blocking UART traffic).
4. Consider the failsafe: a synth-wide silence-and-reset at 0.98 is the
   right last resort but reads as a crash; per-bus or per-synth
   shedding would degrade instead of dying.

Repro harness: scratchpad p4drive.py (serial, paste-mode with split
markers). The unmatched-note-off spam is NOT one bug in pattern: the
module and app write identical events; the spam is the mid-bar join and
edit rewrites, both by design, which is why the printf itself is the
thing to fix.

### Correction, same day: the 1024-osc sweep is NOT the fixed cost

Challenged from the bench ("are we actually sweeping 1024 oscillators at
3 notes of polyphony?") and measured: yes the render loop iterates every
slot, and no it is not expensive. Idle 0.121; +128 allocated-but-silent
oscs 0.131; +256, 0.143; +512, 0.172 — about 0.0001 of load per
ALLOCATED osc (~0.6 us a block), and the NULL slots cost less still: the
synth[] pointer array is 4 KB contiguous, which PSRAM reads just fine.
At a real session's ~100-150 allocated oscs the sweep is ~0.01 of load.
Fix direction 1 above should read: the per-osc SYNTH STATE placement is
the lever (the structs the audible path reads and writes), not the sweep
— an active-osc list would buy little.

The same measurement found something better: amy's hold_and_modify
carries a leftover `if (osc == 999)` debug print, 280 chars to stderr
per block for any audible osc numbered 999 — and synth.py hands raw
oscs out top-down from 1023, so the second or third raw-osc app lands
on it, plays a note, and the print alone trips the overload reset
(measured: three sine oscs, load 1.9, "AMY: CPU overload ... resetting
synth"). Deletion is shorepine/amy#1093; until it is in the pin, avoid
parking anything audible on osc 999.

## 2026-08-12: the bus regression is the BOOT SWEEP — highest_bus pinned at 15

Chased on the desktop with a wire trace (every `amy.send_raw` logged,
timestamped, through a traced boot — scratchpad boot_trace.py). What a
fresh tulip boot actually sends: `S4096Z` (reset sequencer), 47 ×
`i<n>iv0Z` (synths 17..63 num_voices=0), then ONE batch addressing
EVERY bus 0..15 — `V1y<b> h0y<b> k0y<b> M0y<b> x0,0,0y<b>` — which is
synth.reset() putting "buses back to boot state". Its comment said
"short messages and no RAM", and both true — but any bus-addressed
event permanently raises amy's `highest_bus` (amy.c event_to_deltas;
nothing ever lowers it short of a full restart), and the render path
pays PER BLOCK for every bus 0..highest_bus:

  - a bzero of each bus's mix buffer, per core (2 KB × 16 × 2 on P4)
  - the dual-core merge, 16 × 512 sample adds
  - `ensure_osc_allocd` + `hold_and_modify` on each bus's chorus-mod
    osc, chorus level 0 or not
  - the final mixdown's per-sample walk across all 16 buses
    (256 × 2 × 16 MACs a block)

All of it PSRAM traffic on the P4 (`ram_caps_fbl` is CAP_DEFAULT; 16
buses × 2 cores × 3 KB ≈ 96 KB of block buffers against ~49 KB of free
internal). So every boot since 7244b82 ran the whole session at
16-bus render cost before any app had played a note — the constant
idle load the PSRAM-contention entry above measured at 0.118.

Measured offline on the mac (scratchpad bus_bench.c, amy objects, the
captured pattern wires replayed, median of 10×500 blocks):

```
  idle   highest_bus=1    1.66 us/block
  idle   highest_bus=15   3.02 us/block   (+1.36, 1.8x)
  3 notes highest_bus=1  14.08 us/block
  3 notes highest_bus=15 14.79 us/block
```

Small on a laptop with 100 GB/s of cache-backed DRAM; the identical
walk on the P4 is latency-bound PSRAM, per block, forever. With
`features.chorus=0` the mac delta barely moves (+1.45), so the mac
share is the bzero/merge/mixdown loops; on the P4 the chorus-mod
`hold_and_modify` (random struct access in PSRAM, 16× a block) will
weigh far more.

The fix, in synth.py: reset() sweeps ONLY bus 0, and _bus_for() clears
a bus's FX unconditionally at allocation (was gated on _bus_fx, which
a soft reset empties) — so a dead session's reverb is wiped the moment
its number is re-handed, and a bus nobody holds is never addressed.
Verified by re-trace: boot sends `y0` only, pattern runs the session
at highest_bus=1. test-synth, test-gamma-export, test, lint green.

The P4 confirmation to run: flash with the fix, `import bench`-style
idle `render_load` before vs after — expect the 0.118 idle to drop
and the 3-note pattern to stop grazing the 0.98 overload reset.

Upstream (shorepine/amy) asks that fall out: highest_bus never comes
back down (a session that once touched bus 15 pays for 16 buses for
ever — track the highest bus with CONTENT instead, or let it decay);
the per-bus chorus-mod hold_and_modify runs even at chorus level 0;
and `instrument_number 255 is out of range 0..64 (get_num_voices)`
prints to stderr on every patch_string load (an unset-synth sentinel
reaching instrument_number_ok — stderr is a 4 ms UART line on device).

## 2026-09-15: a moving sprite under a rising Juno chord, at the 128-sample block

`apps/amyload.py` — `run("amyload")`, or the launcher's Dev folder. A
320x320 ARGB sprite bounces round the app area while an n-voice chord
of patch 0 (stacked fourths from C1, vel 0.2, amybench's chord) steps
up four voices at a time; every step is 180 frames measured after the
attack settles, and the app quits itself with the report on the console
and in `amyload_report.txt`. Bench P4X (rev v3.2, 400 MHz, 7" panel at
60.4 Hz), firmware 20260912-1+, `c_amy.limits()["block"] == 128`, AMY's
overload failsafe off for the run. Driven hands-free over the serial
mirror; two runs, identical within noise.

```
 voices  load avg   max  blocks/s   cpu%      fps  p90 ms  worst   tick    app
  still    0.03  0.03    345.2    2/20     60.4    16.8   17.1   15.5    0.3
      0    0.03  0.03    344.7    2/24     60.4    16.8   17.1   15.3    0.5
      4    0.17  0.17    344.0   13/43     60.4    17.0   18.2   14.5    0.8
      8    0.28  0.28    345.1   24/56     60.4    17.0   18.7   14.0    0.9
     12    0.40  0.42    344.8   36/70     59.7    21.9   22.9   14.0    0.8
     16    0.51  0.52    344.7   47/80     52.1    21.7   25.9   14.1    2.8
     20    0.63  0.64    344.3   57/87     36.4    32.4   36.0   19.3    4.5
     24    0.73  0.74    344.6   68/94     23.0    46.8   47.6   22.9    8.6
     28    0.83  0.84    344.6   78/96     13.3    87.1   87.9   46.6    3.9
     32    0.92  1.01    340.4   87/98      5.8   261.0  394.5   78.9   32.1
     36    1.24  1.30    234.0   77/97      7.4   505.9  935.9   39.9   35.9

  load per Juno voice: 0.0279  (idle 0.029)
  load >= 0.5 first at 16 voices; >= 0.9 at 32; >= 1.0 at 36
  blocks/s first under 95% of nominal at 36 voices (234.0 of 344.5)
  fps first under 90% of the panel's at 16 voices (52.1 of 60.4)
```

`load` is `render_load` sampled every frame; `blocks/s` is
`c_amy.blocks()` against the wall (344.5 is keeping up); `cpu` is
`surfer.cpu()` per core; `fps` is the host loop's period from the
app's own frame(); `tick`/`app` are `tulip.profile`'s split
(surfer.tick() with its vsync wait, and ui.tick()).

Three things it says:

- **The audio ceiling is where amybench put it, or a little better.**
  0.028 of load per Juno voice against the 0.032 measured at the
  256-sample block on 2026-08-12, and the render only falls behind
  (blocks/s off nominal, load past 1.0) at 36 voices against 28 then.
  Not the same board (that was the rev v1.x P4 at 360 MHz on an idle
  screen), so the per-voice number is the comparable one and the
  ceiling is not.
- **The FRAME RATE gives out long before the audio does.** 60 fps holds
  to 12 voices, is under 90% of the panel at 16 (load 0.51), and is
  13 fps at 28 voices with the audio still bit-perfect. The tell is the
  `app` column: this app's own Python is 0.5 ms a frame and reads 4-36
  ms from 20 voices up, which is not work — it is the MicroPython task
  being PREEMPTED by amy's render tasks, which run at higher priority
  on both cores (`cpu` 78/96 at 28 voices). `tick` balloons the same
  way for the same reason; the compositor is not the cost.
- **No contention underrun under the sprite.** blocks/s sits on nominal
  to 32 voices with the sprite moving throughout — the 2026-08-12
  starvation came from CPU PSRAM writes (`img.fill` loops, compose-
  heavy repaints), and a sprite blit is the PPA's traffic, not the
  CPU's. A game that draws by damaging sprites is not the case that
  starves the render.

**What is NOT here is the control**: the identical ramp on a
`BLOCK_SIZE_BITS=8` build of the same firmware on the same board, which
is the only thing that can say how much of the fps collapse is the
block halving (twice the per-block fixed cost a second — task wakeups,
the osc sweep, the block-done hooks) and how much is simply 28 Juno
voices on two cores. Flip the four `BLOCK_SIZE_BITS` sites, flash, and
run the same command; the report format is made to be diffed.

## 2026-09-15: USB audio capture crackle -- an overwritable FIFO, and a packet pump below the render

Reported as "very crackly and broken over USB audio", under parallax and
under a finger scrolling the REPL. Measured on the bench P4X by
recording the Tulip's capture stream on the Mac while the board played
a 750 Hz sine (`synth.Oscs(1)`), sizing every discontinuity by
zero-crossing interval, and reading `c_usb.stats()` either side.
Counters in the table are deltas over the window; `gaps>2ms` is packet
loads more than 2 ms after the previous one (the token has passed);
`over` is writes that met a full FIFO; `empty` is loads that found
under a packet's worth (a late render block).

```
                                              dropped   over  empty  gaps>2ms  level_max  gap_max
2 KB FIFO, overwritable, usbd prio 7, core 1
  idle, 750 Hz sine                             0*       -      -       -         -        -      (* the counter lied)
  ...recorded through ffmpeg: 201 glitches / 9 s, each a stretch 512 frames old
  scrolling console (60 Hz print loop)          0*       -      -       -         -        -      905 glitches / 9 s
8 KB FIFO, write only what fits
  idle                                          0        0      0       0       4460     1.7 ms   PortAudio: 0 glitches
  scrolling                                     0        0      0       0       4724     2.2 ms   PortAudio: 0 glitches
+ usbd on core 0
  shaders / pulse on screen                     0        0      0       0      ~4500     1.5 ms   0 glitches
  parallax                                   6316      103      0     204       8192     6.6 ms
  16 DX7 voices (load 0.71)                583890     4933      0    4123       8192     5.6 ms   a third of the capture gone
+ amy render/fill at 23, usbd at 24 (ESP_TASK_PRIO_MAX - 1)
  16 DX7 voices (load 0.88)                     0        0     17       0       4204     1.2 ms
  24 DX7 voices (load 1.29, 138 blocks/s)       0        0   6376       0        172     1.2 ms   amy's own ceiling, failsafe off
  parallax (load 0.40)                          0        0      0       0       4460     1.4 ms
```

Three findings, one lesson about the instrument:

- **tinyusb's audio IN FIFO is configured overwritable**, so a full
  one accepted the write, discarded the oldest lap, moved the read
  index under the USB task mid-packet and reported success. The idle
  glitches through the first recorder were exactly one FIFO-length
  (512 frames) old. The hook writes only what fits now and counts the
  rest; 8 KB buys 23 ms of slip room.
- **The gadget task cannot arm a packet while amy's render holds the
  core.** amy's render (core 0) and fill (core 1) tasks were both at
  the FreeRTOS ceiling; the pump at 7 waited out every long block on
  whichever core it lived on -- moving it changed nothing. With amy at
  23 (an `#ifndef` in amy.h, set from micropython.cmake) and the pump
  at 24, the loads are never late under any load amy can render. The
  pump's ~8% of a core now counts inside `render_load` (0.71 -> 0.88
  for the same chord); the render's own ceiling did not move.
- **ffmpeg's avfoundation input drops and repeats 512-frame buffers on
  its own.** Every "glitch" in the first three recordings sat on an
  11.61 ms grid; PortAudio recording the same tone at the same instant
  had none. Use sounddevice.

What this does NOT fix: the render itself falling behind (`empty`
rising, blocks/s under 344) is amy's ceiling and the PSRAM contention
of 2026-08-12, and the frame-rate collapse under polyphony in the
amyload table above is the MicroPython task, not the USB task.

## 2026-09-16: amyload at three block sizes -- 256, 128, 64

The same `run("amyload")` on the same bench P4X (rev v3.2, 7" panel at
60.4 Hz, amy 1.2.168, the USB gadget's capture stream held open by the
Mac throughout, the packet pump at ESP_TASK_PRIO_MAX - 1 above amy's
render), one firmware per `BLOCK_SIZE_BITS`, flashed and run in turn.
Full rows in the three tables; the summary lines are amyload's own.

```
block 256 (172.3 blocks/s nominal)
 voices  load avg   max  blocks/s   cpu%      fps  p90 ms  worst   tick    app
      0    0.03  0.03    172.4   10/15     60.4    16.7   16.9   15.4    0.4
      8    0.27  0.28    172.4   32/46     60.4    17.0   18.8   14.3    0.9
     16    0.49  0.50    172.3   52/68     60.5    17.7   22.4   13.9    1.1
     20    0.60  0.61    172.2   62/78     58.7    20.1   22.1   13.1    1.8
     24    0.72  0.73    172.2   71/84     46.0    26.0   32.6   15.4    3.9
     28    0.80  0.81    172.3   78/88     34.5    30.6   38.6   20.5    4.1
     32    0.91  0.92    172.3   87/93     23.0    52.7   63.3   24.5    7.2
     36    1.07  1.08    122.5   76/84     41.6    25.6   32.3   20.8    0.9
  load per Juno voice 0.0273 (idle 0.026); >= 0.9 at 32; saturated at 36
  fps under 90% of the panel's at 24 voices

block 128 (344.5 blocks/s nominal)
      0    0.03  0.03    344.5   11/16     60.4    16.7   16.9   15.4    0.4
      8    0.30  0.30    345.2   34/48     60.4    17.1   18.5   14.3    0.8
     16    0.58  0.60    344.3   60/76     59.6    21.0   26.4   13.5    1.4
     20    0.74  0.75    344.3   73/87     43.5    27.3   32.6   15.2    3.7
     24    0.88  0.91    341.9   84/92     25.9    56.0   68.4   19.2    6.6
     28    1.08  1.11    193.9   64/75     50.3    24.2   31.3   16.0    1.1
  load per Juno voice 0.0353 (idle 0.030); >= 0.9 at 28; saturated at 28
  fps under 90% of the panel's at 20 voices

block 64 (689.1 blocks/s nominal)
      0    0.05  0.05    688.4   12/18     60.4    16.8   17.1   15.4    0.4
      8    0.36  0.37    689.4   39/53     60.4    17.1   19.0   14.3    0.9
     12    0.52  0.56    688.8   53/71     60.4    17.4   20.0   13.7    1.1
     16    0.73  0.77    689.0   73/86     40.9    29.8   36.7   16.3    2.1
     20    0.98  1.04    440.0   63/77     53.4    25.6   32.7   15.3    0.7
  load per Juno voice 0.0420 (idle 0.048); >= 0.9 at 20; saturated at 20
  fps under 90% of the panel's at 16 voices
```

The one table it comes down to:

```
  block   ms/block   load/voice   idle load   load>=0.9   saturated   fps knee   fps at 24 voices
  256       5.8        0.0273       0.026        32          36          24          46.0
  128       2.9        0.0353       0.030        28          28          20          25.9
   64       1.45       0.0420       0.048        20          20          16        (gone)
```

- **Each halving of the block costs about eight voices**, at both
  ends: the render saturates at 36, 28, 20 and the frame rate leaves
  the panel at 24, 20, 16. Per-voice load rises 29% from 256 to 128
  and another 19% to 64 -- the per-block fixed cost (the osc sweep,
  the hooks, the task wakeups, and now the USB pump's preemptions,
  which land once a millisecond whatever the block) is paid twice as
  often each step.
- **Latency is what a smaller block buys**, 5.8 -> 2.9 -> 1.45 ms of
  block plus whatever the I2S DMA holds; nothing in these tables can
  weigh that, so the choice is a taste against a voice count.
- **The 128 numbers are worse than 2026-09-15's** (0.0279 per voice,
  saturation at 36) and the change between the runs is the USB packet
  pump moving ABOVE the render: its ~8% of a core with both streams
  open used to be invisible to `render_load` and now lands inside every
  block's wall time. The render's real cost did not move; what it is
  measured against did, and the capture stream was open both days.
- **64 works.** The FreeRTOS tick (4 ms at 250 Hz) is longer than the
  block there, the relation this file once feared at 100 Hz, and the
  render kept 689 blocks/s to the point amy itself ran out.


## 2026-09-17: CV in and out over the AMYboard's I2C, at block 64

`c_amy.cv_stats()` (new) over five-second windows on the bench P4X with
an AMYboard v1.5 on the shared bus (SDA 32 / SCL 33, 400 kHz), CV out 1
patched to CV in 1, the mini-joystick on the same bus:

| | idle | a 0.5 Hz sine routed to CV out 1 |
|---|---|---|
| CV in scans (both channels) | **250 Hz** | 250 Hz |
| longest gap between scans | 4.4 ms | 4.2 ms |
| ADC's share of the bus (wall time inside its transactions) | **44%** | 45% |
| DAC writes | 0 | **689 Hz**, one per block |
| render task's time inside DAC writes | 0 | **14.3%** of wall time |
| longest DAC write | | **898 us** |

**The scan cadence is the FreeRTOS tick**: one scan per block rounds to
zero ticks at 64 samples and clamps to one, so 4 ms, 250 Hz, with
under half a millisecond of jitter. A scan is two channels of config
write, ready-poll and conversion read, and those transactions cost
about 1.75 ms of bus per 4 ms scan -- IDF's I2C driver is ~200 us per
transaction for 3 bytes whose wire time is ~90 us, so the bus is busy
with the ADC 44% of the time before anything else asks for it.

**The DAC write runs on amy's render task and it shows.** 689 writes a
second is one per block; the mean write is 208 us and the longest
898 us -- a 3-byte transfer waiting behind the ADC task's transactions
on the same bus -- inside a 1.45 ms block. That is 14% of the audio
thread's time spent blocked on I2C for one CV channel, with a worst
case of 62% of a block. The scan rate was unaffected.

**Moved off the render task the same day** -- the hook posts the
block's sample to a per-channel mailbox and a DAC task (priority
idle+6, core 0) transmits it, latest value wins -- and the same
window reads:

| | on the render task | on its own task |
|---|---|---|
| samples posted | 3502 (689 Hz) | 3540 (689 Hz) |
| DAC writes | 3502 | **3099 (603 Hz)** |
| samples overtaken before they were written | | 441 (12%) |
| mean write | 208 us | 154 us |
| longest write | 898 us | 1192 us |
| time inside I2C, and whose | 14.3%, the render's | 9.3%, the DAC task's |
| render load, 0.5 Hz sine routed | | 0.067 (0.061 idle) |
| bus busy, ADC + DAC | 59% | 58% |

So the audio thread no longer waits on the bus at all: the hook is a
store and a notify, and the render load with a channel routed is
within a hundredth of idle. What the DAC task cannot do is write every
block -- behind an ADC that holds the bus 44% of the time it lands
603 of 689 samples and the newest wins for the rest, which for a CV
signal is the right loss.

**The ADC's ready poll went the same afternoon.** A channel was a
config write and then reads of the config register until its ready
bit set, four to five transactions; it is a write, a 350 us one-shot
esp_timer that notifies the task, and one read of the conversion
register now (`txns` in cv_stats counts them: 5123 for 1280 scans,
exactly 4 a scan). Same windows:

| | polled | timed wait |
|---|---|---|
| ADC transactions per scan | ~8.7 | **4** |
| ADC's share of the bus | 44% | **19%** |
| bus busy, ADC + DAC, one channel out | 58% | **32%** |
| DAC writes landed, of 689 posted/s | 603 (12% overtaken) | **636 (8%)** |
| DAC step to ADC reading, min / median / p90 / max | 0.96 / 2.0 / 3.0 / 4.9 ms | **0.87 / 2.0 / 3.0 / 3.1 ms** |

The scan cadence is still the 4 ms tick, so the median did not move;
the tail did, because a scan no longer sits behind its own polls, and
the distribution has no 4 ms step in it, which is what a read landing
before the conversion finished (and returning the previous one) would
have put there. The bus is a third busy with one channel out, and the
tick is now the wall on latency: a scan every block would want the
render's notification rather than the tick, and the ADC's 3300 SPS
ceiling is two channels at 1650 each.

**Latency, DAC step to ADC reading**, 40 edges of +/-5 V written from
the prompt and `cv_in` polled every 29 us until it crossed the
midpoint:

| min | median | p90 | max |
|---|---|---|---|
| 0.96 ms | 2.0 ms | 3.0 ms | 4.9 ms |

Which is the 4 ms scan cadence seen from a random phase, plus the
0.3 ms conversion and the DAC's own settling. The ceiling on the ADC
is 3300 conversions a second in total; at 3 transactions a channel and
200 us each, about 800 scans a second is where the bus alone tops out
at 400 kHz, and every one of those is a millisecond less latency.

## 2026-09-22: gate out vs the Tulip's own audio, measured on one clock

Reported from the rack: cvnote's Juno note and the gate it sends are
"close but off a bit" heard together, the Juno arriving on the Mac as
the Tulip's USB capture. Measured, not listened to: a CoreAudio
AGGREGATE of the Studio 1824c (the rack's audio, inputs 1/2) and `Tulip
5 Audio` (`tools/coreaudio_aggregate.m`) records both sample-aligned;
`tools/cv_audio_bench.py` finds each note's onset on both as the cell
where a causal 1 ms running-max envelope crosses 10% and 50% of its
rise. The board ran cvnote at 72 BPM, 1/16 notes, driven from the CDC
port with `task.after` taps armed before `run()`. 83 notes, 210 ms
apart:

| onset threshold | Tulip audio minus rack audio |
|---|---|
| 10% | **+35 ms** median (26..56, sd 6.9) |
| 50% | **+39 ms** median (29..47, sd 3.7) |

Where it goes: the capture FIFO's standing level read **3952 bytes**
high-water off `c_usb.stats()` while it played, 22.4 ms of audio; one
1 ms USB packet; the two Mac devices report identical latency (68 + 68
frames) and cancel inside the aggregate; the Juno's 30 ms attack
against the rack's near-instant one is the 4 ms between the two
thresholds plus a few ms at 10%. ~7 ms is unaccounted for and inside
the per-note spread. So over USB the gate LEADS the Tulip's audio by
the FIFO, essentially; on the analog jack the same lead is the I2S DMA
ring (33 ms before shorepine/amy#1176, 8.7 ms after, unmeasured -- the
analog out is not patched into the 1824c). Both paths are the audio
being buffered AFTER the render that fires the gate, which is where the
fix belongs: delay the control outputs by the output path's depth.

**...and with the analog jack in the same recording (1824c inputs 3/4),
and then a note with NO attack.** cvnote's Juno (patch 0, a 30 ms amp
attack under a 156 ms filter attack), 106 BPM, 139 notes:

| | 10% | 50% |
|---|---|---|
| analog - rack | +21 | +19 |
| USB - rack | +38 | +36 |
| USB - analog | +17 | +18 |

Then a zero-attack SINE (`bp0='0,1,60,0,0,0'`) on a prompt-made synth
with the same note_output, 144 notes:

| | 10% | 50% |
|---|---|---|
| analog - rack | **+7** | **+4** |
| USB - rack | +24 | +21 |
| USB - analog | **+17** (sd 1.2) | +17 |

So the machine's part is small: after amy#1176 the analog jack is 4-7
ms behind the rack's response to the gate (the 8.7 ms DMA ring, less
the rack's own envelope rise), USB is 17 ms behind analog (the capture
FIFO's ~22 ms less the ring), and the other ~14 ms cvnote showed was
patch 0's attack. The tools: `tools/coreaudio_aggregate.m`,
`tools/cv_audio_bench.py`, `tools/usb_monitor.py`,
`tools/coreaudio_latency.m`.

**Capture FIFO 8192 -> 4096 (`CFG_TUD_AUDIO_FUNC_1_EP_IN_SW_BUF_SZ`),
flashed and re-measured with the same zero-attack sine, 145 notes:**
analog - rack +7 / +3 ms (10% / 50%), **USB - analog +6 ms** (sd 1.2)
against +17 before. Over the session, with the stream open:
`cap_over 0, cap_empty 0, cap_dropped 0, cap_gaps_2ms 1` (the stream's
start). The high-water marks read 0 only because each `c_usb.stats()`
call resets them and the readout called it once per key -- read them
with ONE call.
