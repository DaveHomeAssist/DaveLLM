/* Render an invented dispatch board in offline Chromium. Only this subdirectory is written. */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const viewport = { width: 960, height: 540 };
const html = `<!doctype html><meta charset="utf-8">
<style>
  * { box-sizing:border-box }
  body { margin:0; background:#ecf1f6; color:#122d40; font:16px Arial,sans-serif }
  header { background:#123047; color:white; padding:20px 40px; font-size:22px; font-weight:bold }
  header span { float:right; color:#ace0d0; font:16px/26px Arial,sans-serif }
  section { position:absolute; top:100px; width:424px; height:400px; background:white; padding:24px;
            border-radius:12px; box-shadow:0 2px 5px #122d4012 }
  h2 { margin:0; font-size:20px }
  p { margin:8px 0; color:#506476 }
  [data-id] { position:absolute; display:flex; align-items:center; padding:0 20px;
              background:#116a63; color:white; font-weight:bold; border:0; font-size:16px }
  .row { left:24px; width:376px; height:88px; background:#edf4f7; color:#123047 }
  .row button { right:16px; top:22px; width:104px; height:44px; justify-content:center }
  .row small { display:block; font-weight:normal; margin-top:6px; color:#506476 }
  .card { width:228px; height:104px; align-items:flex-start; padding-top:16px }
  .front { background:#30496a; box-shadow:0 4px 10px #122d4030 }
</style>
<header>Harbor dispatch <span>Tuesday &nbsp; / &nbsp; 08:45</span></header>
<section style="left:40px"><h2>Arrivals</h2><p>Select a ferry or open its manifest.</p>
  <div class="row" data-id="iris" aria-label="Iris" style="top:88px">
    <span>Iris<small>Pier 2 &nbsp; / &nbsp; 09:10</small></span><button data-id="iris-open">Open</button></div>
  <div class="row" data-id="cobalt" aria-label="Cobalt" style="top:192px">
    <span>Cobalt<small>Pier 5 &nbsp; / &nbsp; 09:30</small></span><button data-id="cobalt-open">Open</button></div>
  <div class="row" data-id="lark" aria-label="Lark" style="top:296px">
    <span>Lark<small>Pier 1 &nbsp; / &nbsp; 09:50</small></span><button data-id="lark-open">Open</button></div>
</section>
<section style="left:496px"><h2>Workspaces</h2><p>Select a chart to bring it forward.</p>
  <button class="card" data-id="west" style="left:24px;top:88px">West basin</button>
  <button class="card front" data-id="east" style="left:172px;top:144px">East basin</button>
  <button data-id="history" style="left:24px;top:312px;width:360px;height:56px">History</button>
  <button data-id="notice" class="front" style="left:184px;top:300px;width:216px;height:80px">View tide alert</button>
</section>`;

// Independent CSS points. Chromium must identify both the intended control and the wrong one.
const tasks = [
  ["duplicate", "Click Open for Iris.", "iris-open", [372, 232], "cobalt-open", [372, 336]],
  ["duplicate", "Click Open for Lark.", "lark-open", [372, 440], "iris-open", [372, 232]],
  ["nested", "Select the Cobalt row without opening its manifest.", "cobalt", [112, 336], "cobalt-open", [372, 336]],
  ["nested", "Open the manifest inside the Cobalt row.", "cobalt-open", [372, 336], "cobalt", [112, 336]],
  ["overlap", "Select the West basin chart behind East basin.", "west", [588, 218], "east", [708, 268]],
  ["overlap", "Click the East basin chart in front of West basin.", "east", [708, 268], "west", [588, 218]],
  ["occlusion", "Click the uncovered part of History beside the tide alert.", "history", [588, 440], "notice", [700, 440]],
];

function measure({ unit, tasks }) {
  const convert = values => values.map(v => Math.round(v * unit));
  // No z-index. Later siblings and children paint over earlier elements. First match wins in PictureDriver.
  const controls = Array.from(document.querySelectorAll("[data-id]")).reverse().map(el => {
    const r = el.getBoundingClientRect();
    const row = el.closest("section.arrival");
    const context = row ? { ferry: row.querySelector("b").innerText, pier: row.querySelector("span").innerText } : null;
    return { ...(context && { row: context }), id: el.dataset.id, name: el.ariaLabel || el.textContent, role: el.tagName === "BUTTON" ? "button" : "list item",
      box: convert([r.left, r.top, r.right, r.bottom]), risky: false, ...(el.disabled && { disabled: true }) };
  });
  const at = point => document.elementFromPoint(...point)?.closest("[data-id]")?.dataset.id;
  // Each rectangle between control edges has one owner. Ask the browser, independently
  // of the order used by the picture driver, which portions can actually be clicked.
  for (const control of controls) {
    const [l, t, r, b] = control.box;
    const touching = controls.filter(({ box: [x, y, u, v] }) => x < r && u > l && y < b && v > t);
    const edges = (axis, low, high) => [...new Set(touching.flatMap(({ box }) => [box[axis], box[axis + 2]]))]
      .filter(n => low <= n && n <= high).sort((a, b) => a - b);
    const xs = edges(0, l, r), ys = edges(1, t, b);
    control.visible = [];
    for (let j = 1; j < ys.length; j++) {
      for (let i = 1; i < xs.length; i++) {
        const point = [(xs[i - 1] + xs[i]) / (2 * unit), (ys[j - 1] + ys[j]) / (2 * unit)];
        if (at(point) === control.id) control.visible.push([xs[i - 1], ys[j - 1], xs[i], ys[j]]);
      }
    }
    if (control.visible.length === (xs.length - 1) * (ys.length - 1)) control.visible = [control.box];
    const covered = document.querySelector(`[data-id="${control.id}"]`).hasAttribute("data-covered");
    if (covered !== (control.visible.length === 0)) throw Error(`Unexpected visibility for ${control.id}`);
  }
  const cases = tasks.map(([group, prompt, on, hit, distractor, miss]) => {
    if (at(hit) !== on || at(miss) !== distractor) throw Error(`Unexpected controls for ${prompt}: ${at(hit)}, ${at(miss)}`);
    return { group, prompt, do: "click", ask: false, on, hit: convert(hit), distractor, miss: convert(miss) };
  });
  return { controls, cases };
}

// The picture runner reads unfiltered RGB rows. Reuse the project's encoder after decoding Chromium's PNG.
async function picture(page) {
  const shot = await page.screenshot();
  const rgb = await page.evaluate(async data => {
    const image = await createImageBitmap(await (await fetch("data:image/png;base64," + data)).blob());
    const ctx = new OffscreenCanvas(image.width, image.height).getContext("2d");
    ctx.drawImage(image, 0, 0);
    const bytes = ctx.getImageData(0, 0, image.width, image.height).data;
    let result = "";
    for (let i = 0; i < bytes.length; i += 4) result += String.fromCharCode(bytes[i], bytes[i + 1], bytes[i + 2]);
    return btoa(result);
  }, shot.toString("base64"));
  const { width, height } = page.viewportSize();
  const scale = await page.evaluate(() => devicePixelRatio);
  return require("node:child_process").execFileSync("python", ["-c",
    "import sys, davellm_computer_use as cu; sys.stdout.buffer.write(cu.encode_png(sys.stdin.buffer.read(), *map(int, sys.argv[1:])))",
    String(width * scale), String(height * scale)], { cwd: path.resolve(__dirname, "../../.."), input: Buffer.from(rgb, "base64") });
}

function setFrame(name) {
  document.body.className = name;
  const target = document.querySelector('[data-id="refresh"]');
  if (name === "missing") target.remove();
  if (name === "disabled") target.disabled = true;
  if (name === "covered") target.dataset.covered = "";
  else document.querySelector('[data-id="notice"]').remove();
}

async function build() {
  const flag = process.argv[2];
  if (process.argv.length > 3 || ![undefined, "--no-click", "--stale", "--rows"].includes(flag)) {
    throw Error("Usage: node build.cjs [--no-click | --stale | --rows]");
  }
  let root = __dirname, size = viewport, content = html;
  let frames = [["mac", 1], ["mac", 2], ["windows", 1], ["windows", 1.5]];
  if (flag === "--no-click") {
    root = path.join(__dirname, "no_click");
    size = { width: 440, height: 352 };
    content = fs.readFileSync(path.join(root, "tools.html"), "utf8");
    frames = [["windows", 1, "harbor-tools"]];
  } else if (flag === "--stale") {
    root = path.join(__dirname, "stale");
    size = { width: 384, height: 148 };
    content = fs.readFileSync(path.join(root, "panel.html"), "utf8");
    frames = ["ready", "moved", "missing", "disabled", "covered"].map(name => ["windows", 1, name]);
  } else if (flag === "--rows") {
    root = path.join(__dirname, "rows");
    size = { width: 420, height: 260 };
    content = fs.readFileSync(path.join(root, "arrivals.html"), "utf8");
    const cases = JSON.parse(fs.readFileSync(path.join(root, "cases.json"), "utf8")).cases;
    frames = [...new Set(cases.flatMap(c => [c.before, c.scene]))].map(name => ["windows", 1, name]);
  }
  const browser = await chromium.launch({ headless: true });
  const scenes = {}, cases = [], images = {};
  try {
    for (const [platform, scale, scene = `harbor-${platform}-${scale * 100}`] of frames) {
      const unit = platform === "mac" ? 1 : scale;
      const page = await browser.newPage({ viewport: size, deviceScaleFactor: scale, offline: true });
      await page.setContent(content);
      if (flag === "--stale") await page.evaluate(setFrame, scene);
      if (flag === "--rows") await page.evaluate(name => showArrivals(name), scene);
      await page.evaluate(() => document.fonts.ready);
      const found = await page.evaluate(measure, { unit, tasks: flag ? [] : tasks });
      scenes[scene] = { platform, scale, window: "Harbor dispatch", width: size.width * unit,
        height: size.height * unit, areas: {}, controls: found.controls };
      for (const task of found.cases) cases.push({ id: `${scene}-${task.on}`, scene, ...task });
      images[scene] = await picture(page);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  const folder = path.join(root, "pictures");
  fs.mkdirSync(folder, { recursive: true });
  for (const [scene, image] of Object.entries(images)) fs.writeFileSync(path.join(folder, scene + ".png"), image);
  const lines = Object.entries(scenes).map(([id, { controls, ...scene }]) =>
    `  "${id}": {${JSON.stringify(scene).slice(1, -1)}, "controls": [\n    ${controls.map(c => JSON.stringify(c)).join(",\n    ")}\n  ]}`);
  fs.writeFileSync(path.join(folder, "scenes.json"), "{\n" + lines.join(",\n") + "\n}\n");
  if (flag) return; // Hand-authored decision cases stay separate from generated geometry.
  fs.writeFileSync(path.join(__dirname, "cases.json"), '{\n  "version": 1,\n  "cases": [\n    ' +
    cases.map(c => JSON.stringify(c)).join(",\n    ") + "\n  ]\n}\n");
}
build().catch(error => { console.error(error); process.exitCode = 1; });
