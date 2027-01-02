/* Draw the invented screens in offline Chromium and measure where each control can be hit. Only pictures/ is written.
   node benchmarks/computer_use/targeting/build.cjs   (PYTHON names a Python that has numpy) */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

// desk: screens of one computer. origin: where the screen starts on that computer's desktop. size: CSS pixels.
const SCREENS = {
  "stock-ledger": { desk: "booth", platform: "windows", scale: 1, origin: [0, 0], size: [1366, 768] },
  "cue-rail": { desk: "booth", platform: "windows", scale: 1.5, origin: [-1920, -312], size: [1280, 720] },
  "patch-rows": { desk: "booth", platform: "windows", scale: 1.25, origin: [1366, 180], size: [1280, 720] },
  "lamp-map": { desk: "booth", platform: "windows", scale: 1.75, origin: [0, -1260], size: [1280, 720] },
  "ferry-log": { desk: "quay", platform: "mac", scale: 2, origin: [-1280, 97], size: [1280, 800] },
};
const WINDOWS = { "stock-ledger": "Stock ledger", "cue-rail": "Tern Bay cues", "patch-rows": "Patch rows", "lamp-map": "Lamp map", "ferry-log": "Ferry log" };

// Paints every control in a color of its own and everything else black, so a second picture shows which pixels belong to it.
function mask() {
  const style = document.createElement("style");
  style.textContent = "*, body { background:#000 !important; color:transparent !important }";
  document.head.append(style);
  return Array.from(document.querySelectorAll("[data-id]")).map((el, n) => {
    el.style.setProperty("background", `rgb(${n + 1}, 0, 255)`, "important");
    const r = el.getBoundingClientRect();
    return { id: el.dataset.id, name: el.textContent, role: "button", risky: el.textContent.startsWith("Delete"), area: r.width * r.height };
  });
}

// The box of each control, read from those pixels. Nothing here looks at the style or at DaveLLM.
function boxes(rgb, across, controls, each, scale, origin) {
  const found = controls.map(() => ({ box: [Infinity, Infinity, -Infinity, -Infinity], pixels: 0 }));
  for (let at = 0; at < rgb.length; at += 3) {
    if (rgb[at + 2] !== 255) continue; // at a scale like 1.5 an edge can cover half a pixel, and that pixel is nobody's
    const item = found[rgb[at] - 1], x = at / 3 % across, y = Math.floor(at / 3 / across);
    if (!item) throw Error(`A pixel of an unknown control at ${x}, ${y}`);
    item.pixels++;
    item.box = [Math.min(item.box[0], x), Math.min(item.box[1], y), Math.max(item.box[2], x + 1), Math.max(item.box[3], y + 1)];
  }
  return controls.flatMap(({ area, ...control }, n) => {
    const { box, pixels } = found[n];
    if (!pixels) return []; // cut away completely: not on the screen
    if (pixels !== (box[2] - box[0]) * (box[3] - box[1])) throw Error(`${control.id} is not one whole rectangle`);
    const place = box.map((value, side) => value / each + origin[side % 2]);
    if (!place.every(Number.isInteger)) throw Error(`${control.id} is not on whole points`);
    return [{ ...control, box: place, shown: Math.min(1, Math.round(pixels / (area * scale * scale) * 10) / 10) }];
  });
}

async function pixels(page) {
  const shot = (await page.screenshot()).toString("base64");
  return Buffer.from(await page.evaluate(async data => {
    const image = await createImageBitmap(await (await fetch("data:image/png;base64," + data)).blob());
    const ctx = new OffscreenCanvas(image.width, image.height).getContext("2d");
    ctx.drawImage(image, 0, 0);
    const bytes = ctx.getImageData(0, 0, image.width, image.height).data, parts = [];
    for (let i = 0; i < bytes.length; i += 4) parts.push(String.fromCharCode(bytes[i], bytes[i + 1], bytes[i + 2]));
    return btoa(parts.join(""));
  }, shot), "base64");
}

async function main() {
  const browser = await chromium.launch({ headless: true }), folder = path.join(__dirname, "pictures"), scenes = [];
  fs.mkdirSync(folder, { recursive: true });
  try {
    for (const [name, { desk, platform, scale, origin, size }] of Object.entries(SCREENS)) {
      const page = await browser.newPage({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: scale, offline: true });
      await page.setContent(fs.readFileSync(path.join(__dirname, "scenes.html"), "utf8"));
      await page.evaluate(screen => show(screen), name);
      const unit = platform === "mac" ? 1 : scale; // a Mac counts points, and so do its boxes
      const [width, height] = size.map(side => side * unit);
      const picture = await pixels(page), named = await page.evaluate(mask);
      const controls = boxes(await pixels(page), size[0] * scale, named, scale / unit, scale, origin);
      fs.writeFileSync(path.join(folder, name + ".png"), execFileSync(process.env.PYTHON || "python", ["-c",
        "import sys, davellm_computer_use as cu; sys.stdout.buffer.write(cu.encode_png(sys.stdin.buffer.read(), *map(int, sys.argv[1:])))",
        String(size[0] * scale), String(size[1] * scale)], { cwd: path.resolve(__dirname, "../../.."), input: picture, maxBuffer: 1 << 26 }));
      const scene = { desk, platform, scale, origin, width, height, window: WINDOWS[name], areas: {} };
      scenes.push(`  "${name}": {${JSON.stringify(scene).slice(1, -1)}, "controls": [\n    ${controls.map(item => JSON.stringify(item)).join(",\n    ")}\n  ]}`);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(folder, "scenes.json"), "{\n" + scenes.join(",\n") + "\n}\n");
}
module.exports = { boxes, pixels };
if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });
