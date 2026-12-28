/* Reuse the Harbor hit surfaces in an actual overflow container. Save geometry only. */
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const board = require("../pictures/scenes.json")["harbor-windows-100"];

async function measure() {
  const browser = await chromium.launch({ headless: true });
  const displays = [];
  try {
    for (const scale of [1, 1.5, 2]) {
      const page = await browser.newPage({ viewport: { width: 400, height: 220 }, deviceScaleFactor: scale, offline: true });
      await page.setContent(`<!doctype html><style>
        main { position:absolute; left:32px; top:24px; width:320px; height:160px; overflow:scroll; scrollbar-width:none }
        section { position:relative; width:${board.width}px; height:${board.height}px }
        div { position:absolute }
      </style><main><section></section></main>`);
      const display = await page.evaluate(controls => {
        const port = document.querySelector("main");
        const sheet = port.firstChild;
        // Earlier entries in PictureDriver have priority, so paint them last.
        for (const { id, box: [l, t, r, b] } of controls.reverse()) {
          const el = document.createElement("div");
          el.id = id;
          el.style.cssText = `left:${l}px;top:${t}px;width:${r - l}px;height:${b - t}px`;
          sheet.append(el);
        }
        const pixels = values => values.map(v => Math.round(v * devicePixelRatio));
        const bounds = el => {
          const r = el.getBoundingClientRect();
          return pixels([r.left, r.top, r.right, r.bottom]);
        };
        const frames = [];
        for (const [id, x, y] of [["upper", 440, 208], ["lower", 480, 340]]) {
          port.scrollTo(x, y);
          if (port.scrollLeft !== x || port.scrollTop !== y) throw Error("Scroll position was clipped");
          if (id === "lower" && (document.elementFromPoint(231, 124).id !== "history" ||
                                 document.elementFromPoint(232, 124).id !== "notice")) {
            throw Error("The shared edge has moved");
          }
          const boxes = [...sheet.children].reverse().filter(el =>
            ["west", "east", "history", "notice"].includes(el.id)).map(el => [el.id, bounds(el)]);
          frames.push({ id, scroll: [x, y], boxes });
        }
        const r = port.getBoundingClientRect();
        return { scale: devicePixelRatio, screen: pixels([innerWidth, innerHeight]),
          region: pixels([r.left, r.top, r.width, r.height]), frames };
      }, board.controls);
      displays.push(display);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(__dirname, "geometry.json"), "[\n  " + displays.map(d => JSON.stringify(d)).join(",\n  ") + "\n]\n");
}
measure().catch(error => { console.error(error); process.exitCode = 1; });
