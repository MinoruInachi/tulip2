# tulip5 board benchmark

`import bench` from the on-screen REPL, or over serial — and over serial
note that a SINGLE Ctrl-C only returns you to the on-screen prompt
(tulip.py's host loop owns it); it takes **two within 1.5 s** to reach
the serial REPL. Prefer a hard reset to a soft one while
[the Ctrl-D crash](#2026-07-28-the-clock-cost-a-third-of-every-frame)
is open.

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
> `die()` and 112 + 96 = 208 is `restart()`. Nothing else exceeds ~50 ms
> against a 29 ms median, so those two frames ARE the min-fps number:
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
> It is the AMY sequencer. parallax's song is one `Seq` of 114 events;
> `die()` wipes them and `restart()` writes all 114 back inside a single
> frame. Measured through synth.py's own `_send_batch`:
>
> ```
>   events   rewrite    per event
>      10    25.1 ms      2.51 ms
>      30    96.6 ms      3.22 ms
>      60   203.3 ms      3.39 ms
>     120   410.4 ms      3.42 ms
>     120 clears 25.6 ms  0.21 ms
> ```
>
> Linear, so there is no algorithmic blowup to find — just an expensive
> constant, and a **16x asymmetry between an add and a clear**. That
> asymmetry is the interesting part: whatever makes an add cost 3.4 ms
> is specific to the add path. (Caveat on the absolutes: this harness
> sent `synth=17` with no Synth allocated there, so AMY did per-message
> setup the real game does not — in parallax it works out nearer
> 1.45 ms/event. The shape and the ratio hold either way.)
>
> Being fixed in AMY rather than worked around here. When it lands,
> re-measure the same way and **watch MIN, not mean** — the mean was
> never affected by this.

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

Rule: sequence music in AMY (sequence=[tick, period, tag] — list, not
tuple); keep Python for event sounds only.
