/* What the web build's audio actually delivers, under real apps.
 *
 *   node tools/bench_web_audio.mjs [--slow N]     (make bench-web-audio)
 *
 * Crackle is a hole in the output, and nothing in the page reports one:
 * the synth renders happily, later than it should have. So this records
 * the samples on their way to the speakers, in an AudioWorklet of its own
 * hung beside the destination, and looks for the two shapes a late buffer
 * takes: a run of exact zeros in the middle of sound, and -- what Chrome's
 * ScriptProcessorNode does -- an old buffer played a second time. A quiet
 * sine plays under the app so that neither can be the music.
 *
 * --slow N has Chrome run the page's thread N times slower, which is how
 * a phone or an old laptop is stood in for.
 */
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import { readFile, rm } from "node:fs/promises";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const WEB = join(ROOT, "build", "web");
const at = process.argv.indexOf("--slow");
const SLOW = at > 0 ? +process.argv[at + 1] : 1;
// a port and a profile per speed, so two speeds can run side by side
const PORT = 8130 + SLOW, CDP = 9230 + SLOW, SECS = 6;
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const MIME = { ".html": "text/html", ".mjs": "text/javascript", ".wasm": "application/wasm" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (!existsSync(CHROME)) { console.log("no Chrome found — skipping"); process.exit(0); }

const srv = createServer(async (req, res) => {
  const p = req.url.split("?")[0];
  try {
    const body = await readFile(join(WEB, p));
    res.writeHead(200, { "content-type": MIME[extname(p)] || "application/octet-stream" });
    res.end(body);
  } catch { res.writeHead(404).end("no"); }
});
await new Promise((r) => srv.listen(PORT, "127.0.0.1", r));

/* In the page before anything of ours: whatever is connected to the
 * destination is also connected to a recorder. */
const TAP = `(() => {
  const src = \`registerProcessor("bench-tap", class extends AudioWorkletProcessor {
    constructor() { super(); this.b = []; }
    process(inp) {
      const c = inp[0][0];
      this.b.push(c ? c.slice() : new Float32Array(128));
      if (this.b.length === 64) { this.port.postMessage(this.b); this.b = []; }
      return true;
    }
  });\`;
  const B = globalThis.__bench = { rec: [], on: false, frames: [] };
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (dst, ...r) {
    if (dst instanceof AudioDestinationNode && !this.__tapped) {
      this.__tapped = true;
      const ctx = this.context;
      ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([src], { type: "text/javascript" })))
        .then(() => {
          const n = new AudioWorkletNode(ctx, "bench-tap");
          n.port.onmessage = (e) => { if (B.on) B.rec.push(...e.data); };
          connect.call(this, n);
        });
    }
    return connect.call(this, dst, ...r);
  };
  const raf = globalThis.requestAnimationFrame;
  globalThis.requestAnimationFrame = (f) => raf((t) => {
    const a = performance.now(); f(t);
    if (B.on) B.frames.push(performance.now() - a);
  });
})()`;

const profile = "/tmp/tulip2-web-audio-bench-" + SLOW;
await rm(profile, { recursive: true, force: true });
const proc = spawn(CHROME, ["--headless=new", "--remote-debugging-port=" + CDP,
  "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check",
  "--mute-audio", "--autoplay-policy=no-user-gesture-required", "about:blank"],
  { stdio: "ignore" });

const said = [];
let id = 0;
const waiting = new Map();
try {
  let target;
  for (let i = 0; i < 100 && !target; i++) {
    await sleep(100);
    try {
      target = (await (await fetch(`http://127.0.0.1:${CDP}/json/list`)).json())
        .find((t) => t.type === "page");
    } catch { }
  }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r) => { ws.onopen = r; });
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id) { waiting.get(m.id)?.(m); waiting.delete(m.id); }
    else if (m.method === "Runtime.consoleAPICalled")
      said.push(m.params.args.map((a) => a.value ?? a.description ?? "").join(" "));
    else if (m.method === "Runtime.exceptionThrown")
      said.push("EXC " + (m.params.exceptionDetails.exception?.description
                          || m.params.exceptionDetails.text));
  };
  const send = (method, params = {}) => new Promise((r) => {
    waiting.set(++id, r);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const ev = async (expression) => (await send("Runtime.evaluate",
    { expression, awaitPromise: true, returnByValue: true })).result?.result?.value;
  const py = (s) => ev(`Module.ccall("surfer_web_run","null",["string"],[${JSON.stringify(s)}]), 1`);

  await send("Runtime.enable");
  await send("Page.enable");
  await send("Page.addScriptToEvaluateOnNewDocument", { source: TAP });
  await send("Page.navigate", { url: `http://127.0.0.1:${PORT}/index.html?play=0` });
  for (let i = 0; i < 300; i++) {
    await sleep(100);
    if (await ev(`!!window.Module && document.getElementById("status").textContent === ""`)) break;
  }
  await py("import c_amy; c_amy.resume()");
  await sleep(2000);
  if (SLOW > 1) await send("Emulation.setCPUThrottlingRate", { rate: SLOW });

  /* one stretch: record, then look for breaks */
  const measure = async (what) => {
    await ev(`__bench.rec = [], __bench.frames = [], __bench.on = true`);
    await py("import c_amy; _b = c_amy.blocks()");
    await sleep(SECS * 1000);
    await py(`print("BLOCKS", c_amy.blocks() - _b)`);
    const r = await ev(`(() => {
      __bench.on = false;
      const x = new Float32Array(__bench.rec.length * 128);
      __bench.rec.forEach((b, i) => x.set(b, i * 128));
      // HOLES: runs of exact zero with sound on both sides
      let holes = 0, lost = 0, run = 0, seen = false;
      for (const v of x) {
        if (v === 0) run++;
        else { if (seen && run >= 32) { holes++; lost += run; } run = 0; seen = true; }
      }
      // REPEATS: 128 samples identical to ones played a buffer or two ago
      let repeats = 0, loud = 0;
      for (const v of x) loud = Math.max(loud, Math.abs(v));
      for (let i = 16384; i + 128 <= x.length; i += 128)
        for (const d of [128, 256, 512, 1024, 2048, 4096, 8192]) {
          let same = true, any = false;
          for (let k = 0; k < 128 && same; k++) {
            same = x[i + k] === x[i + k - d];
            any = any || x[i + k] !== 0;
          }
          if (same && any) { repeats++; break; }
        }
      const f = __bench.frames.slice().sort((a, b) => a - b);
      return { secs: +(x.length / 48000).toFixed(1), peak: +loud.toFixed(3), holes, lost_ms: +(lost / 48).toFixed(0),
               repeat_ms: +(repeats * 128 / 48).toFixed(0),
               frames: f.length, frame_p50: +f[f.length >> 1].toFixed(1),
               frame_p99: +f[Math.floor(f.length * .99)].toFixed(1), frame_max: +f.at(-1).toFixed(1) };
    })()`);
    const blocks = (said.filter((l) => l.startsWith("BLOCKS")).pop() || "").slice(7);
    let stats = await ev(`globalThis.__tulip_audio ? JSON.stringify(__tulip_audio.stats()) : ""`);
    console.log(what.padEnd(12), JSON.stringify(r), "blocks", blocks, stats);
    return r;
  };

  // a quiet sine under everything: never exactly zero for 32 samples
  await py(`import amy; amy.send(osc=1000, wave=amy.SINE, freq=221.37, vel=0.05)`);
  await sleep(500);
  await measure("prompt");
  await py(`import ui; ui.start("gamma9001")`);
  await sleep(1500);
  // lit pads on every channel, then play: the app's own transport
  await py(`import sys; _g = sys.modules["gamma9001"]; _g.snd_transport(True)`);
  await sleep(500);
  await measure("gamma9001");
  await py(`ui.current().quit()`);
  const tx = join(ROOT, "build", "strings.tx");
  if (existsSync(tx)) {
    await py("import binascii\nopen('strings.tx','wb').write(binascii.a2b_base64('"
             + readFileSync(tx).toString("base64") + "'))\n");
    await py("import tulip; tulip.exclusive('strings.tx')");
    await sleep(1500);
    await measure("strings.tx");
  }
  console.log(said.filter((l) => /Trace|Error|EXC/.test(l)).slice(-12).join("\n"));
  ws.close();
} finally {
  proc.kill();
  srv.close();
}
process.exit(0);
