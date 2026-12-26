/* A headless smoke test for the WEB build: load the page in a real
 * browser, boot Tulip, import every app, and fail on a traceback.
 *
 * WHY THIS EXISTS. Every other target's test runs the VM directly, so a
 * broken import is a non-zero exit. The web build cannot be tested that
 * way — micropython.mjs wants a canvas, a WebGL context and a working
 * IndexedDB before `import tulip` gets anywhere — and the failures it
 * actually has are all of the same shape: a module that is not in the
 * manifest, a QSTR the build did not rebuild for, a C function amy's
 * package getattrs and this driver does not have. Each of those was
 * found by hand, in a browser, one page reload at a time. The page
 * prints the traceback to the console and carries on, so nothing about
 * "it loaded" tells you the machine works.
 *
 * NO DEPENDENCIES, deliberately: node ships a WebSocket client (>= 22)
 * and an http server, so this drives Chrome over the DevTools protocol
 * directly rather than pulling puppeteer into a repo that has no
 * package.json. It is about a hundred lines of CDP and no install step.
 *
 * WHAT IT CANNOT SEE: headless Chrome has no MIDI ports and no audio
 * device, so this proves the code PATHS are reachable and reports what
 * the browser said — it cannot prove a note was heard. That check is
 * still a human with the page open.
 *
 *   node tools/test_web.mjs [--keep]     (make test-web)
 */
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { accessSync, readFileSync } from "node:fs";
import { readFile, rm } from "node:fs/promises";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const WEB = join(ROOT, "build", "web");
const PORT = 8123;
const WORLD_PORT = 8232;
const WORLD_DIR = "/tmp/tulip_world_webtest";
// The venv, not the system python: uvicorn and fastapi live there
// (see FRIEND_VENV in the Makefile), and `python3 -m uvicorn` simply
// exits — which looks from the page like "Failed to fetch", i.e. like a
// bug in the build rather than a service that never started.
const PY = process.env.WORLD_TEST_PY
           || join(ROOT, ".venv-friend", "bin", "python");
const CDP_PORT = 9223;

const CHROME = [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
];

const MIME = {
  ".html": "text/html", ".mjs": "text/javascript", ".js": "text/javascript",
  ".wasm": "application/wasm", ".css": "text/css", ".json": "application/json",
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function serve() {
  const srv = createServer(async (req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = await readFile(join(WEB, path === "/" ? "index.html" : path));
      res.writeHead(200, { "content-type": MIME[extname(path)] || "application/octet-stream" });
      res.end(body);
    } catch {
      res.writeHead(404).end("no");
    }
  });
  await new Promise((r) => srv.listen(PORT, "127.0.0.1", r));
  return srv;
}

function findChrome() {
  for (const c of CHROME) {
    try { accessSync(c); return c; } catch { }
  }
  return null;
}

/* One CDP session on the page target. */
class Page {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.waiting = new Map();
    this.console = [];
    this.errors = [];
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id !== undefined) {
        const w = this.waiting.get(m.id);
        if (w) { this.waiting.delete(m.id); w(m); }
        return;
      }
      if (m.method === "Runtime.consoleAPICalled") {
        this.console.push(m.params.args.map((a) =>
          a.value !== undefined ? String(a.value) : (a.description || "")).join(" "));
      } else if (m.method === "Runtime.exceptionThrown") {
        this.errors.push(m.params.exceptionDetails.text + " " +
          (m.params.exceptionDetails.exception?.description || ""));
      }
    };
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res) => this.waiting.set(id, res));
  }
  /* Evaluate JS in the page and return its value, awaiting promises. */
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", {
      expression: expr, awaitPromise: true, returnByValue: true,
    });
    if (r.result?.exceptionDetails)
      throw new Error("page threw: " + r.result.exceptionDetails.text);
    return r.result?.result?.value;
  }
  /* Run MicroPython in the booted VM. Output lands in this.console,
   * because tulip's stdout is the page's console.log. */
  py(src) {
    return this.eval(`Module.ccall("surfer_web_run","null",["string"],[${JSON.stringify(src)}]), 1`);
  }
}

const fails = [];
const check = (ok, what, detail = "") => {
  console.log((ok ? "  ok   " : "  FAIL ") + what + (detail ? "  " + detail : ""));
  if (!ok) fails.push(what + (detail ? ": " + detail : ""));
};

async function main() {
  const chrome = findChrome();
  if (!chrome) {
    console.log("no Chrome found — skipping (this test needs a browser)");
    return 0;
  }
  const srv = await serve();
  const profile = join("/tmp", "tulip2-web-test-profile");
  const proc = spawn(chrome, [
    "--headless=new",
    "--remote-debugging-port=" + CDP_PORT,
    "--user-data-dir=" + profile,
    "--no-first-run", "--no-default-browser-check",
    // surfer draws through WebGL; headless has no GPU, so let it fall
    // back to the software rasteriser rather than failing to get a
    // context. Without this the page loads and draws nothing.
    "--enable-unsafe-swiftshader",
    "--use-gl=angle", "--use-angle=swiftshader",
    "--autoplay-policy=no-user-gesture-required",
    "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });

  let page = null;
  try {
    // wait for the debugging port
    let target = null;
    for (let i = 0; i < 100 && !target; i++) {
      await sleep(100);
      try {
        const list = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
        target = list.find((t) => t.type === "page");
      } catch { }
    }
    if (!target) throw new Error("Chrome never opened its debugging port");

    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    page = new Page(ws);
    await page.send("Runtime.enable");
    await page.send("Log.enable");
    await page.send("Page.enable");

    await page.eval(`location.href = "http://127.0.0.1:${PORT}/index.html"`);

    // Booting is asynchronous: the wasm streams in, IDBFS reads, and only
    // then does `import tulip` run. Poll for the frame loop rather than
    // guessing a delay.
    let booted = false;
    for (let i = 0; i < 300 && !booted; i++) {
      await sleep(100);
      booted = await page.eval(
        `(() => { try { return !!(window.Module && Module.ccall) && ` +
        `document.getElementById("status").textContent === ""; } catch (e) { return false; } })()`
      ).catch(() => false);
    }
    check(booted, "the page boots Tulip");
    // A boot that dies in C throws a JS RuntimeError out of the page's
    // own boot() — captured in page.errors and nowhere else. Printing
    // only the console here once cost a whole diagnosis: the banner
    // prints EARLY (before anything that can fail), so a console that
    // ends with the banner reads as "booted fine, detection raced" when
    // the truth was `amy_start` faulting two lines later.
    if (!booted) throw new Error("never booted: "
      + page.console.slice(-10).join(" | ")
      + (page.errors.length ? "\nJS exceptions:\n" + page.errors.join("\n") : ""));

    // The banner is what proves the boot went all the way through
    // fs.setup() and prefs.load(); it is printed to the console.
    const banner = page.console.join("\n");
    check(/Tulip/i.test(banner), "the boot banner printed",
      banner.split("\n").find((l) => /Tulip/i.test(l)) || "");

    // Nothing may have thrown on the way in. This is the assertion the
    // whole test exists for — every web bug so far printed a traceback
    // here and let the page carry on looking fine.
    // ...and WHICH build it is. A deployed page looks exactly like the
    // one before it, so the stamp is the only way to tell a live update
    // from a cache serving yesterday's wasm -- which is a bug this repo
    // has already had once (the fixed wasm filename, before web_stamp).
    // ONE LINE NOW, banner and stamp together -- the VERSION carries
    // the date, so the build timestamp and sha are gone from it:
    //   Welcome to Tulip 2 🌷 20260818-18 web
    // (a versionless build -- no git, a shallow clone -- falls back to
    // the old `build <stamp>` form, and a DEPLOY must never be one:
    // that is the -0 release bug's shape, so this asserts the version.)
    const stamp = page.console.find((l) => /^Welcome to Tulip 2\b/.test(l))
      || "";
    check(/^Welcome to Tulip 2 .* \d{8}-\d+\+?\b/
      .test(stamp), "the banner says which version this is", stamp);
    check(/\bweb\b/.test(stamp), "...and that it is the web build", stamp);

    // ---- THE MACHINE IS THE SIZE OF THE VIEWPORT ---------------------
    // The page measures the box and publishes __tulip_screen; ui.py asks
    // for it (c_web.screen) while it is being imported, which is before
    // surfer.init and so before there is any way to change the answer.
    // Getting this wrong is invisible in a screenshot — a 1024x600
    // machine scaled into a phone looks like a machine, just a small
    // one — so the check is that the two NUMBERS agree, in both
    // directions: the canvas the browser made, and the screen Python
    // believes it has.
    page.console.length = 0;
    await page.py("import ui\nprint('SCREEN', ui.W, ui.H, ui.SCALE)");
    await sleep(200);
    const screen = page.console.find((l) => l.startsWith("SCREEN ")) || "";
    const want = await page.eval(
      `JSON.stringify([canvas.width, canvas.height])`);
    const [cw, ch] = JSON.parse(want || "[0,0]");
    check(screen.trim() === `SCREEN ${cw} ${ch} 1.0`,
          "the machine is the size of the canvas the page made",
          `${screen.trim()} | canvas ${cw}x${ch}`);
    // ...AND THAT SIZE IS 1024x600, the same screen every other build of
    // this machine has. The page CAN measure the viewport and build the
    // machine that shape — `?fit=1` — but the default is the known one,
    // so a link somebody shares looks the same to whoever opens it. The
    // check above only says the two agree; without this one they would
    // agree at whatever size the headless window happened to be.
    check(cw === 1024 && ch === 600,
          "...and it is 1024x600 by default, whatever the window is",
          `canvas ${cw}x${ch}`);

    const traceback = page.console.filter((l) => /Traceback|Error:/.test(l));
    check(traceback.length === 0, "no traceback during boot", traceback[0] || "");
    check(page.errors.length === 0, "no JS exception during boot", page.errors[0] || "");

    // The three C modules this build adds, each of which has silently
    // gone missing at least once.
    page.console.length = 0;
    await page.py("import c_amy, c_midi, fs\n" +
      "print('MODS', type(c_amy.limits()) is dict, c_midi.ports())\n" +
      "print('LIMITS', c_amy.limits())");
    await sleep(300);
    const mods = page.console.find((l) => l.startsWith("MODS")) || "";
    check(mods.includes("True"), "c_amy.limits() is a dict (synth.reset needs it)", mods);
    check(mods !== "", "c_midi.ports() answers", mods);

    // WHICH ROM SAMPLE BANK amy was baked with, and this is an audible
    // bug nothing else here can see. -DGAMMA9001 picks the TR-808 set
    // (19 samples + 5 wavetables = 24); without it amy bakes its generic
    // pcm_tiny.h (11 + 5 = 16) and gamma9001's own kit -- presets 0..18
    // of the 808 bank -- runs off the end: 11..15 land on the WAVETABLE
    // entries and 16..18 clamp to 0. A drum machine playing wavetable
    // data, reported from the browser as "corrupt drum sounds".
    //
    // The pool sizes below it are the same rule this repo already has
    // for oscs and voices: an app has to get the same answer on a laptop
    // as in a tab, or "it worked on the desktop" means nothing.
    const limits = page.console.find((l) => l.startsWith("LIMITS")) || "";
    check(/'pcm': 24\b/.test(limits), "the TR-808 ROM bank is baked in (-DGAMMA9001)", limits);
    check(/'oscs': 1024\b/.test(limits) && /'voices': 192\b/.test(limits) &&
          /'slots': 1024\b/.test(limits), "pool sizes match the other targets", limits);

    // ...and whether the drum BANKS are really linked in. A missing blob
    // is not silence — pcm.c clamps any preset past the ROM bank to
    // sample 0 — so a bank pad plays a TR-808 bass drum: right length,
    // wrong drum, no error. Preset 256 is 909BD, 18889 frames, which is
    // nothing like preset 0's, so comparing lengths separates "loaded"
    // from "fell through".
    page.console.length = 0;
    await page.py("import c_amy\nprint('PCM', c_amy.pcm_len(0), c_amy.pcm_len(256))");
    await sleep(200);
    const pcm = page.console.find((l) => l.startsWith("PCM")) || "";
    check(/^PCM \d+ 18889$/.test(pcm.trim()), "the gamma drum banks are linked in", pcm);

    // ---- the virtual pad feeds surfer.pad(0) through the page --------
    // The pad's handlers install even where its visibility is gated off
    // (this headless Chrome has no touchscreen), so the test adds the
    // class for real geometry, puts a synthetic finger on the d-pad's
    // east arm and another on the A button, and then asks the PAD
    // ITSELF — not the DOM — what a game would read. A handler on the
    // wrong element, a broken bits() threshold or a feed that never
    // reaches the VM all look identical in a screenshot.
    page.console.length = 0;
    await page.eval(`(() => {
      document.body.classList.add("pad");
      const el = document.getElementById("dpad");
      const r = el.getBoundingClientRect();
      el.dispatchEvent(new PointerEvent("pointerdown", {
        pointerId: 7, bubbles: true,
        clientX: r.left + r.width * 0.9, clientY: r.top + r.height / 2,
      }));
      document.querySelector("#abxy .ba").dispatchEvent(
        new PointerEvent("pointerdown", { pointerId: 8, bubbles: true }));
      return 1;
    })()`);
    await page.py("import surfer\nprint('VPAD', surfer.pad(0).right, surfer.pad(0).a)");
    await sleep(200);
    const vpad = page.console.find((l) => l.startsWith("VPAD ")) || "";
    check(/^VPAD True True$/.test(vpad.trim()),
          "a finger on the virtual pad reaches surfer.pad(0)", vpad);

    // ...and lifting releases it: a pad stuck on is worse than no pad,
    // and the release path is the half a demo never exercises.
    page.console.length = 0;
    await page.eval(`(() => {
      document.getElementById("dpad").dispatchEvent(
        new PointerEvent("pointerup", { pointerId: 7, bubbles: true }));
      document.querySelector("#abxy .ba").dispatchEvent(
        new PointerEvent("pointerup", { pointerId: 8, bubbles: true }));
      return 1;
    })()`);
    await page.py("import surfer\nprint('VPADUP', surfer.pad(0).dpad, surfer.pad(0).buttons)");
    await sleep(200);
    const vpadup = page.console.find((l) => l.startsWith("VPADUP")) || "";
    check(/^VPADUP 0 0$/.test(vpadup.trim()),
          "...and lifting the fingers releases it", vpadup);


    // Every app in the manifest imports. `ui.modules()` is the launcher's
    // own scan, so this is exactly the list a user can tap.
    //
    // QUIT EACH ONE BEFORE THE NEXT. Importing an app RUNS it, and an app
    // ends by present()ing itself, so a bare loop leaves every app it has
    // touched alive at once -- and the machine's ceiling is ui.MAX_APPS
    // (12, the task bar's number). Past the twelfth every remaining app
    // failed with TooManyApps, which reads exactly like nine broken apps
    // and is really the harness holding them all open. What this check is
    // about is "does the module import without a traceback", one at a
    // time; keeping them running is no part of that.
    //
    // sys.modules.pop first, for ui.start()'s reason: a module only
    // EXECUTES on its first import, so without it a re-run of this loop
    // would silently pass by doing nothing at all.
    page.console.length = 0;
    await page.py(
      "import sys, ui\n" +
      "for _n in ui.modules():\n" +
      "    try:\n" +
      "        sys.modules.pop(_n, None)\n" +
      "        __import__(_n)\n" +
      "        print('APP-OK', _n)\n" +
      "    except Exception as _e:\n" +
      "        print('APP-BAD', _n, repr(_e))\n" +
      "    for _s in ui.apps()[1:]:\n" +   // [0] is the REPL: nothing to quit to
      "        try:\n" +
      "            _s.quit()\n" +
      "        except Exception as _e:\n" +
      "            print('APP-BAD', _n, 'quit', repr(_e))\n" +
      "print('APP-LEFT', len(ui.apps()) - 1)\n");
    await sleep(2500);
    const ok = page.console.filter((l) => l.startsWith("APP-OK"));
    const bad = page.console.filter((l) => l.startsWith("APP-BAD"));
    const left = page.console.find((l) => l.startsWith("APP-LEFT")) || "";
    check(ok.length > 0, "the launcher's apps import", ok.length + " of them");
    check(bad.length === 0, "no app failed to import", bad.join(" | "));
    // If this is not 0 the loop above stopped tidying up, and the next
    // thing to fail would be an unrelated app blamed for the ceiling.
    check(left.trim() === "APP-LEFT 0", "...and each was quit again", left);

    // THE NETWORK APPS, named explicitly. atlas and pixie were in neither
    // manifest for a while: they worked on the desktop, where apps/ is a
    // real directory on sys.path and nothing is frozen, and simply did
    // not exist here. A count alone would not have caught that — the
    // count was "fine", it was just smaller than anyone had checked.
    for (const app of ["atlas", "pixie", "friend"]) {
      check(ok.some((l) => l.endsWith(" " + app)), "network app present: " + app);
    }

    // The music apps specifically — they are the ones that need amy, and
    // they are new to this build.
    for (const app of ["gamma9001", "tb303", "pattern", "voices", "midicontrol"]) {
      check(ok.some((l) => l.endsWith(" " + app)), "music app present: " + app);
    }

    // The hardware strip the page draws for MIDI and the mic.
    check(await page.eval(`!!document.getElementById("midi-in")`), "MIDI in menu exists");
    check(await page.eval(`!!document.getElementById("midi-out")`), "MIDI out menu exists");
    check(await page.eval(`!!document.getElementById("audio-in")`), "audio input checkbox exists");
    // Selecting a port must not throw even with no ports at all, which
    // is exactly the case headless is in.
    page.console.length = 0;
    await page.py("import c_midi; c_midi.select(0, -1); c_midi.select(1, -1); print('SEL-OK')");
    await sleep(200);
    check(page.console.some((l) => l.includes("SEL-OK")), "c_midi.select survives no ports",
      page.console.join(" | "));

    // Audio: headless has an AudioContext but no gesture, so the state
    // is allowed to be anything. What must hold is that asking does not
    // take the VM down.
    page.console.length = 0;
    await page.py("import c_amy; print('AUDIO', c_amy.audio_state())");
    await sleep(200);
    check(page.console.some((l) => l.startsWith("AUDIO")), "audio state readable",
      page.console.join(" | "));

    // A SOUND FILE (audiofile.py), through the page's own loop: a second
    // of a tone in a WAV, heard at AMY's output and over when it is over.
    page.console.length = 0;
    await page.py([
      // the host's copy: the import sweep above has made a second one
      "import sys, c_amy, struct, math",
      "audiofile = sys.modules['tulip'].audiofile",
      "_d = b''.join(struct.pack('<h', int(12000 * math.sin(i * 0.0627))) for i in range(44100))",
      "_f = open('t.wav', 'wb')",
      "_f.write(b'RIFF' + struct.pack('<I', 36 + len(_d)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, 44100, 88200, 2, 16) + b'data' + struct.pack('<I', len(_d)) + _d)",
      "_f.close()",
      "_b0 = c_amy.blocks()",
      "_t = audiofile.play('t.wav')",
    ].join("\n"));
    await sleep(600);
    await page.py("print('FILE', c_amy.blocks() - _b0, _t.position, max(c_amy.levels()), audiofile.stats()['gaps'])");
    await sleep(1500);
    await page.py("import os\nprint('OVER', _t.live, audiofile.current())\nos.remove('t.wav')");
    await sleep(200);
    const file = (page.console.find((l) => l.startsWith("FILE")) || "").split(" ");
    if (+file[1] > 0) {
      check(+file[2] > 0.2 && +file[3] > 0.02, "a sound file plays on web",
        page.console.join(" | "));
      check(page.console.some((l) => l.startsWith("OVER False None")),
        "...and ends", page.console.join(" | "));
    } else {
      console.log("  skip a sound file: no audio running " + page.console.join(" | "));
    }

    // DIRECT AUDIO ON WEB. amy never calls the block-done hook in a
    // browser, so the NES fed a ring nothing ever emptied and direct
    // audio was silent here while working on every other target. The
    // trigger is the per-oscillator render hook instead (nes_audio.h);
    // what this asserts is that starting a cart ARMS it -- the sound
    // itself needs a user gesture headless cannot make.
    page.console.length = 0;
    await page.py([
      "import nes, c_nes, c_amy, ui, surfer",
      "app = nes.Nes()",
      "app.present()",
      // Any n >= 0 arms; the raw osc number stopped meaning anything
      // when Oscs moved inside a synth (the web hook recognises the
      // EXT osc by its wave) -- this is the same call _set_audio makes.
      "print('ARMED', c_nes.audio_osc(0))",
      "print('MODE', app.audio_mode)",
      "_b0 = c_amy.blocks()",
      "_t0 = c_nes.audio_taken()",
    ].join("\n"));
    // LET THE PAGE'S OWN LOOP RUN. A synchronous tick loop in Python is
    // one JS task, and this build's audio is a ScriptProcessorNode on the
    // MAIN THREAD -- so ticking by hand blocks the very callback that
    // renders audio, and every measurement of it reads zero. Yielding to
    // rAF is the only way to see the two clocks actually turning.
    await sleep(1500);
    await page.py([
      "print('BLOCKS', c_amy.blocks() - _b0)",
      "print('TAKEN', c_nes.audio_taken() - _t0)",
      "print('RING', c_nes.audio_level())",
    ].join("\n"));
    await sleep(300);
    const armed = page.console.find((l) => l.startsWith("ARMED")) || "";
    check(/ARMED True/.test(armed), "direct audio arms the web render hook",
      armed + " | " + page.console.join(" | "));
    const mode = page.console.find((l) => l.startsWith("MODE")) || "";
    check(/MODE direct/.test(mode), "...and direct is what a cart starts in",
      mode);

    // ...and the ring actually DRAINS, which is the difference between
    // fixed and broken: the producer keeps filling either way, so with
    // nothing consuming it pins at the ring size (8192) within half a
    // second. Only meaningful when amy is really rendering -- headless
    // has no gesture, so an idle AudioContext skips rather than fails,
    // the way test-nes skips its peaks with no output device.
    const blocks = +(page.console.find((l) => l.startsWith("BLOCKS")) || "")
      .replace(/\D+/g, "");
    const taken = +(page.console.find((l) => l.startsWith("TAKEN")) || "")
      .replace(/\D+/g, "");
    if (blocks > 0) {
      // TAKEN, not the ring level: the level sits near the target whether
      // or not anything drains it, because the control loop stops
      // producing when it looks full -- a healthy reading and a dead
      // consumer are the same number. This counter only the consumer
      // moves, so it was frozen at 0 before the fix.
      check(taken > 0,
        "the NES ring is really consumed on web (direct audio plays)",
        "took " + taken + " samples over " + blocks + " amy blocks");
    } else {
      console.log("  SKIP  consumption: amy is not rendering (no gesture)");
    }

    // THE AMY SIMULATION READS AN APU THAT MUST STILL BE RUNNING, and on
    // web nothing drains the ring while it is up: the consumer there is
    // per-oscillator and simulation mode points it at no oscillator at
    // all. So a produce that skipped apu_render for want of ring room
    // stopped the APU about eleven frames in -- envelopes, sweeps and
    // length counters are all clocked inside it -- and the simulation
    // read a FREEZE-FRAME for the rest of the session. Reported as noise
    // that never stops, in a browser only.
    //
    // The probe is apu_rendered(), NOT frames and NOT the ring level and
    // NOT profile()'s microseconds. Video frames run from their own count
    // and would tick over a dead APU; the level pins full here whether or
    // not this is fixed, because that is what "nobody is listening" looks
    // like; and the microseconds are a ~20 us render against a browser
    // clock quantised to a millisecond, so a HEALTHY emulator reads zero
    // most frames (measured: 2 ms over 90 frames, i.e. two straddles).
    // apu_rendered moves once per render or never. It needs no gesture
    // either -- the emulator runs on the page's rAF loop, not amy's.
    page.console.length = 0;
    await page.py([
      "app._set_audio('amy', save=False)",   // save=False: no appdata write
      "print('SIMMODE', app.audio_mode)",
    ].join("\n"));
    // Two windows. The first is the one in which the ring FILLS (~11
    // frames), so measuring across it would pass on the broken build;
    // what has to keep running is the APU after that.
    await sleep(1500);
    await page.py("_a0 = c_nes.apu_rendered()");   // ...the ring is full now
    await sleep(1500);
    await page.py([
      "print('SIMAPU', c_nes.apu_rendered() - _a0)",
      "print('SIMRING', c_nes.audio_level())",
    ].join("\n"));
    await sleep(300);
    const simMode = page.console.find((l) => l.startsWith("SIMMODE")) || "";
    check(/SIMMODE amy/.test(simMode), "the NES switches to the AMY simulation",
      simMode + " | " + page.console.join(" | "));
    const simApu = +(page.console.find((l) => l.startsWith("SIMAPU")) || "")
      .replace(/\D+/g, "");
    const simRing = +(page.console.find((l) => l.startsWith("SIMRING")) || "")
      .replace(/\D+/g, "");
    // The full ring is the precondition, not the fault: it proves this
    // really is the case that used to stop the APU. If it ever reads low,
    // something started draining and the check below has gone soft.
    check(simRing > 6000,
      "...with nothing draining its ring, which is the case that broke",
      "ring " + simRing + " of 8192");
    // ~735 samples a frame at 60 Hz, so a second and a half is tens of
    // thousands. The bar is deliberately well clear of zero rather than
    // near the true figure: what is being asserted is that the clock is
    // TURNING, and pinning it to a rate would make this a flaky speed
    // test on whatever machine happens to run CI.
    check(simApu > 10000,
      "...and the APU keeps being rendered anyway (it is its own clock)",
      "apu_render got " + simApu + " samples over ~1.5 s with the ring full");

    // ...and one frame after all that, to prove the host loop still runs.
    page.console.length = 0;
    // REBOOT IS A PAGE RELOAD HERE, and the binding that makes it one
    // has to exist before anything can rely on it. Not actually CALLED:
    // it navigates, which would end this test's page and everything
    // after it. What is checked is that the driver exports it and that
    // reboot() finds it rather than falling through to "not on this
    // build" — the fall-through is what the whole thing used to do.
    page.console.length = 0;
    // `import machine` is NOT part of this: the web build has no such
    // module, so importing it here throws a traceback into the console
    // that the next check reads as a failure. reboot() guards it with
    // try/ImportError for exactly that reason; a test may not be less
    // careful than the code it is testing.
    await page.py(
      "import c_fs\n"
      + "print('RELOAD', hasattr(c_fs, 'reload'))\n");
    await sleep(300);
    check(page.console.some((l) => l.trim() === "RELOAD True"),
          "c_fs.reload exists, so reboot can restart the page",
          page.console.join(" | ").slice(0, 120));

    // `into=` — THE BODY ON DISK, WHICH THIS TARGET DID NOT DO.
    //
    // net.py's web branch set `.data` and finished, so a request that
    // asked for the body at a PATH reported success with no file there.
    // `worldnet.save` then renamed a temp that was never created, and
    // what a person saw was **"could not write it: 44"** — ENOENT, in
    // emscripten's own errno numbering, naming neither the file nor the
    // half of net.py that had skipped it. Every download from TULIP
    // WORLD on the web build failed this way.
    //
    // Fetched SAME-ORIGIN, off the page that is already being served:
    // it needs no service, it cannot be flaky, and the bytes are known.
    // Only the contract is under test — `.data` is None and the file is
    // the body — because that is the promise every `into` caller is
    // written against.
    page.console.length = 0;
    await page.py(
      "import net, os\n"
      + "r = net.get('index.html', into='wt_into.html')\n"
      + "def landed(x):\n"
      + "    try:\n"
      + "        n = os.stat('wt_into.html')[6]\n"
      + "    except OSError as e:\n"
      + "        print('INTO ERR', e); return\n"
      + "    with open('wt_into.html') as f:\n"
      + "        head = f.read(64)\n"
      + "    print('INTO', x.ok, x.data is None, n > 0, 'html' in head.lower())\n"
      + "r.then(landed)\n");
    for (let i = 0; i < 60; i++) {
      await sleep(100);
      if (page.console.some((l) => l.trim().startsWith("INTO"))) break;
    }
    const into = (page.console.find((l) => l.trim().startsWith("INTO")) || "")
                 .trim();
    check(into === "INTO True True True True",
          "a body asked for on DISK lands on disk, and .data is None",
          into || page.console.join(" | ").slice(0, 160));

    // ...AND A FAILED ONE LEAVES NO TORSO. A partial file that lists
    // whole is the bug `into` exists to prevent, so the failure path
    // has to remove it — on this branch as much as on the socket one.
    page.console.length = 0;
    await page.py(
      "import net, os\n"
      + "r2 = net.get('no-such-file-here.bin', into='wt_bad.bin')\n"
      + "def landed2(x):\n"
      + "    try:\n"
      + "        os.stat('wt_bad.bin'); print('BAD left a file')\n"
      + "    except OSError:\n"
      + "        print('BAD clean', x.ok)\n"
      + "r2.then(landed2)\n");
    for (let i = 0; i < 60; i++) {
      await sleep(100);
      if (page.console.some((l) => l.trim().startsWith("BAD"))) break;
    }
    const bad404 = (page.console.find((l) => l.trim().startsWith("BAD")) || "")
                   .trim();
    check(bad404 === "BAD clean False",
          "...and a request that failed leaves no half-written file",
          bad404 || page.console.join(" | ").slice(0, 160));

    // ---- TULIP WORLD FROM A BROWSER --------------------------------
    //
    // The web build talks to the board with `fetch`, and its token
    // rides in a header — which is a request no other target makes the
    // same way (a preflight, a cross-origin policy, a different
    // net.py branch entirely). A local service on another port is
    // cross-origin from this page, which is exactly the shape the real
    // one has.
    let world = null;
    try {
      // A FRESH STORE EVERY RUN, test-world-api's own discipline: the
      // register below is of a fixed name, so a store surviving from the
      // last run answers it "name taken" and all three checks fail on a
      // build that is fine.
      await rm(WORLD_DIR, { recursive: true, force: true });
      world = spawn(PY, ["-m", "uvicorn", "world_api:app", "--host",
                         "127.0.0.1", "--port", String(WORLD_PORT)],
                    { cwd: join(ROOT, "server"),
                      env: { ...process.env, WORLD_DIR: WORLD_DIR,
                             WORLD_PBKDF2_ROUNDS: "1000" },
                      stdio: "ignore" });
      let up = false;
      for (let i = 0; i < 80; i++) {
        try {
          await fetch(`http://127.0.0.1:${WORLD_PORT}/health`);
          up = true;
          break;
        } catch { await sleep(250); }
      }
      // A SERVICE THAT NEVER CAME UP MUST NOT LOOK LIKE A BROKEN BUILD.
      // Every check below then fails with "Failed to fetch", which is
      // what the browser says for a refused connection AND for a real
      // CORS fault — so without this the harness reports three
      // confident failures about code that is fine.
      if (!up) { try { world.kill(); } catch {} world = null; }
    } catch { world = null; }
    if (world) {
      page.console.length = 0;
      await page.py(
        "import worldnet, net\n"
        + `worldnet.SERVER = 'http://127.0.0.1:${WORLD_PORT}'\n`
        + "worldnet.register('webby', 'a-good-password')\n");
      // The register lands through the page's own rAF loop; nothing
      // here may tick by hand (this build's audio is on the main
      // thread — see the NES section).
      for (let i = 0; i < 60; i++) {
        await sleep(100);
        const who = await page.eval(
          `Module.ccall("surfer_web_run","null",["string"],` +
          `["import worldnet;print('WHO', worldnet.whoami())"]), 1`);
        if (page.console.some((l) => /^WHO webby/.test(l.trim()))) break;
      }
      check(page.console.some((l) => /^WHO webby/.test(l.trim())),
            "the browser can sign in to TULIP WORLD",
            page.console.slice(-3).join(" | ").slice(0, 160));

      // A TOKEN-GATED REQUEST, which is the one this build had never
      // made: `about` is written and read back through the header.
      page.console.length = 0;
      await page.py(
        "import worldnet\n"
        + "worldnet.set_about('made in a browser')\n");
      await sleep(1500);
      page.console.length = 0;
      await page.py(
        "import worldnet\n"
        + "def gm(r):\n"
        + "    print('ME', r.ok, (worldnet._json(r) or {}).get('about'))\n"
        + "worldnet.me(done=gm)\n");
      for (let i = 0; i < 60; i++) {
        await sleep(100);
        if (page.console.some((l) => l.trim().startsWith("ME "))) break;
      }
      const me = (page.console.find((l) => l.trim().startsWith("ME ")) || "")
                 .trim();
      check(me === "ME True made in a browser",
            "...and a token-gated GET works from fetch, header and all",
            me || page.console.join(" | ").slice(0, 160));

      // ...AND SETTINGS FILLS ITS BOX FROM IT. This is the report:
      // "I load the page, go to settings -> world, I am logged in and
      // the about box is empty."
      page.console.length = 0;
      await page.py(
        "import ui\nui.start('settings')\n");
      for (let i = 0; i < 80; i++) {
        await sleep(100);
        await page.py(
          "import ui\ns = ui.current().owner\n"
          + "print('ABOUT', repr(getattr(s, 'w_about', None) and "
          + "s.w_about.text))\n");
        const l = page.console.filter((x) => x.trim().startsWith("ABOUT "));
        if (l.length && /made in a browser/.test(l[l.length - 1])) break;
      }
      const about = (page.console.filter((l) => l.trim().startsWith("ABOUT "))
                     .pop() || "").trim();
      check(/made in a browser/.test(about),
            "settings' World tab fills the about box on a page load",
            about || page.console.join(" | ").slice(0, 200));
      world.kill();
    } else {
      console.log("  --   no world service (skipping the board checks)");
    }

    // DRAG AND DROP. Dispatched as a REAL drop event on the document
    // with a real File in a real DataTransfer, because everything this
    // can get wrong is in the wiring rather than in the write: a
    // handler that never preventDefaults (the browser navigates away to
    // the file and the machine is gone), a DataTransfer read after the
    // first await (inert, so nothing arrives), a hook the driver did not
    // install. The bytes landing in a file is the easy half.
    //
    // A synthesised item answers null to webkitGetAsEntry, so this
    // exercises the flat-file fallback specifically — the entries walk
    // that a dropped FOLDER needs cannot be driven from here at all.
    check(await page.eval(`typeof globalThis.__tulip_drop === "function"`),
      "the driver installed the page's drop hook");
    page.console.length = 0;
    await page.eval(`(() => {
      const dt = new DataTransfer();
      dt.items.add(new File(["DROPPED\\n"], "dropped_test.txt",
                            { type: "text/plain" }));
      document.dispatchEvent(new DragEvent("drop",
        { dataTransfer: dt, bubbles: true, cancelable: true }));
      return true;
    })()`);
    await sleep(800);
    await page.py(
      "import fs, os\n"
      + "try:\n"
      + "    print('DROP', open('dropped_test.txt').read().strip(),\n"
      + "          os.getcwd(), fs.exists(fs.DROP_DIR))\n"
      + "    os.remove('dropped_test.txt')\n"
      + "except Exception as _e:\n"
      + "    print('DROP-BAD', repr(_e))\n");
    await sleep(300);
    const drop = page.console.find((l) => l.startsWith("DROP")) || "";
    check(/^DROP DROPPED /.test(drop), "a dropped file lands in the filesystem", drop);
    // ...emptied again, or the next drop of the same name reports a file
    // that was never taken in.
    check(/False$/.test(drop.trim()), "...and the staging directory is drained", drop);
    // The page is still the page: a drop that reached the browser's own
    // default would have navigated away and everything after this would
    // fail in a way that reads as unrelated.
    check(await page.eval(`document.getElementById("drop") !== null`),
      "...and the browser did not navigate away to it");

    // AN EXCLUSIVE APP'S FILES. Here a program is stepped a frame at a
    // time by the page's own loop, not run to its end in one call, so
    // this is a different path from the one make test-tx takes. Offline,
    // because there is no TULIP WORLD to ask from this page.
    page.console.length = 0;
    const tx = readFileSync(join(ROOT, "tools/tx/calls.tx")).toString("base64");
    await page.py(
      "import os, binascii, worldnet, tulip\n"
      + "worldnet._offline = lambda: True\n"
      + "import prefs\n"
      + "prefs.set('world_token', 't'); prefs.set('world_name', 'webby')\n"
      + "open('calls.tx', 'wb').write(binascii.a2b_base64('" + tx + "'))\n"
      + "try:\n    os.mkdir('calls')\nexcept OSError:\n    pass\n"
      + "open('calls/mode', 'w').write('x'); open('calls/url', 'w').write(''); open('calls/jacks', 'w').write('0')\n"
      // the browser profile is kept between runs, and so are its files
      + "for n in ('save.dat', 'deep/er/x'):\n    try:\n        os.remove('calls/' + n)\n    except OSError:\n        pass\n"
      + "tulip.exclusive('calls.tx')\n");
    for (let i = 0; i < 60; i++) {
      await sleep(250);
      if (page.console.some((l) => /offline: so does the web/.test(l))) break;
    }
    const oks = page.console.filter((l) => /^ok /.test(l)).length;
    const nos = page.console.filter((l) => /^FAIL /.test(l));
    check(oks === 25 && nos.length === 0,
      "an exclusive app reads and writes its files", nos[0] || oks + " of 25");

    await page.py("import tulip; tulip.frame()");
    await sleep(200);
    const late = page.console.filter((l) => /Traceback|Error:/.test(l));
    check(late.length === 0, "a frame still runs after all that", late[0] || "");
  } finally {
    if (!process.argv.includes("--keep")) {
      proc.kill();
      srv.close();
    }
  }

  console.log(fails.length ? `\nFAILED (${fails.length})` : "\nweb smoke test passed");
  return fails.length ? 1 : 0;
}

process.exit(await main());
