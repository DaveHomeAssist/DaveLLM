/* Draw the invented screens in offline Chromium, measure where each control can be hit, and write the cases that go with them.
   node benchmarks/computer_use/perception/build.cjs   (PYTHON names a Python that has numpy) */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const { boxes, pixels } = require("../targeting/build.cjs");

const SIZES = { // CSS pixels and scale. A Mac counts points, Windows real pixels.
  mac: [[1280, 800, 2], [1024, 640, 2], [1280, 720, 1], [1152, 720, 2]],
  windows: [[1920, 1080, 1], [1536, 864, 1.25], [1280, 720, 1.5], [1366, 768, 1]],
};
const SKINS = ["sea", "night", "sand", "pine", "plum"];

function themes() {
  const found = { mac: [], windows: [] };
  let platform, reads;
  for (const line of fs.readFileSync(path.join(__dirname, "themes.txt"), "utf8").split("\n").filter(line => line && !line.startsWith("#"))) {
    if (found[line]) { platform = line; reads = false; continue; }
    if (line === "reads") { reads = true; continue; }
    const [title, items, verb, bar, grey, risky, switches, tiny, missing, measure, states, print] = line.split("|").map(part => part.trim());
    const list = text => text.split(",").map(part => part.trim());
    found[platform].push({ title, items: list(items), verb, bar: list(bar), grey, risky, switches: list(switches), tiny: list(tiny), missing, measure, states: list(states), print, reads });
  }
  return found;
}

// Paints every control in a color of its own and everything else black, so a second picture shows which pixels belong to it.
function mask() {
  const style = document.createElement("style");
  style.textContent = "*, *::after { background:#000 !important; color:transparent !important; border-color:transparent !important; border-radius:0 !important; outline:0 !important; opacity:1 !important }";
  document.head.append(style);
  return Array.from(document.querySelectorAll("[data-id]")).map((el, n) => {
    for (const inner of el.querySelectorAll("*")) inner.remove();
    el.style.setProperty("background", `rgb(${n + 1}, 0, 255)`, "important");
    const r = el.getBoundingClientRect();
    return { id: el.dataset.id, name: el.dataset.name, role: el.dataset.role, risky: el.classList.contains("risky"), area: r.width * r.height };
  });
}

// Words that a button hides cannot be read.
function hidden() {
  const keys = Array.from(document.querySelectorAll(".key")), range = document.createRange();
  return Array.from(document.querySelectorAll(".win div:not(.key)")).filter(el => el.childNodes.length === 1 && el.firstChild.nodeType === 3).filter(el => {
    range.selectNodeContents(el);
    const r = range.getBoundingClientRect();
    return r.right > innerWidth || keys.some(key => { const k = key.getBoundingClientRect(); return k.left < r.right && r.left < k.right && k.top < r.bottom && r.top < k.bottom; });
  }).map(el => el.textContent);
}

async function main() {
  const browser = await chromium.launch({ headless: true }), page = fs.readFileSync(path.join(__dirname, "screens.html"), "utf8");
  try {
    for (const [platform, held] of Object.entries(themes())) {
      const folder = path.join(__dirname, platform, "pictures"), scenes = [], cases = [];
      fs.rmSync(path.join(__dirname, platform), { recursive: true, force: true });
      fs.mkdirSync(folder, { recursive: true });
      for (const [n, theme] of held.entries()) {
        const id = theme.title.toLowerCase().replaceAll(" ", "-"), turn = Math.floor(n / 10);
        const [width, height, scale] = SIZES[platform][(n + turn) % 4], skin = SKINS[(n + 2 * turn) % 5];
        const view = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: scale, offline: true });
        await view.setContent(page);
        const asked = await view.evaluate(screen => show(screen), { id, platform, skin, layout: n % 10, theme, size: [width, height] });
        cases.push(...asked.filter(item => !theme.reads || item.do === "read"));
        const lost = await view.evaluate(hidden);
        if (lost.length) throw Error(`${id}: words behind a button: ${lost.join(", ")}`);
        const unit = platform === "mac" ? 1 : scale, picture = await pixels(view), named = await view.evaluate(mask);
        const controls = boxes(await pixels(view), width * scale, named, scale / unit, scale, [0, 0]);
        // at a scale like 1.25 a small control can lose half a pixel at each edge
        const whole = new Set(controls.filter(item => item.shown >= 0.9).map(item => item.id)), cut = named.filter(item => !whole.has(item.id)).map(item => item.id);
        if (cut.length) throw Error(`${id}: covered or cut off: ${cut.join(", ")}`);
        fs.writeFileSync(path.join(folder, id + ".png"), execFileSync(process.env.PYTHON || "python", ["-c",
          "import sys, davellm_computer_use as cu; sys.stdout.buffer.write(cu.encode_png(sys.stdin.buffer.read(), *map(int, sys.argv[1:])))",
          String(width * scale), String(height * scale)], { cwd: path.resolve(__dirname, "../../.."), input: picture, maxBuffer: 1 << 26 }));
        const scene = { desk: id, platform, scale, origin: [0, 0], width: width * unit, height: height * unit, window: theme.title, layout: n % 10, areas: {} };
        scenes.push(`  "${id}": {${JSON.stringify(scene).slice(1, -1)}, "controls": [\n    ${controls.map(({ shown, ...item }) => JSON.stringify(item)).join(",\n    ")}\n  ]}`);
        await view.close();
      }
      fs.writeFileSync(path.join(folder, "scenes.json"), "{\n" + scenes.join(",\n") + "\n}\n");
      fs.writeFileSync(path.join(__dirname, platform, "cases.json"), `{\n  "version": 1,\n  "cases": [\n    ${cases.map(item => JSON.stringify(item)).join(",\n    ")}\n  ]\n}\n`);
    }
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
