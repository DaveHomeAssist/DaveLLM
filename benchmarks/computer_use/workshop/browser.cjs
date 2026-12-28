// One private page per driver. Only the bundled document can be opened.
"use strict";
const {chromium} = require("playwright");
const {createInterface} = require("node:readline");
const {pathToFileURL} = require("node:url");
const path = require("node:path");
const url = pathToFileURL(path.join(__dirname, "index.html")).href;
const {viewport} = require("./tasks.json");

function controls() {
  // A modal makes the rest of the document inert, even when visible behind it.
  const scope = document.querySelector("dialog[open]") || document;
  return [...scope.querySelectorAll("button,input")].filter(el => el.checkVisibility()).map(el => {
    const {left, top, right, bottom} = el.getBoundingClientRect();
    return {
      id: el.id, name: el.ariaLabel || el.labels?.[0]?.textContent || el.textContent,
      role: el.matches("input") ? "text field" : "button", bounds: [left, top, right, bottom],
      focused: el === document.activeElement
    };
  });
}

// Decode the in-memory screenshot with Chromium itself. No image package or files.
async function rgb(page, region) {
  const [x, y, width, height] = region || [0, 0, viewport.width, viewport.height];
  const png = await page.screenshot({clip:{x,y,width,height}, caret:"hide"});
  return page.evaluate(async data => {
    const bytes = Uint8Array.fromBase64(data);
    const image = await createImageBitmap(new Blob([bytes], {type:"image/png"}));
    const ctx = new OffscreenCanvas(image.width, image.height).getContext("2d");
    ctx.drawImage(image, 0, 0);
    const rgba = ctx.getImageData(0, 0, image.width, image.height).data;
    image.close();
    const pixels = new Uint8Array(rgba.length / 4 * 3);
    for (let i = 0, j = 0; i < rgba.length; i += 4) {
      pixels[j++] = rgba[i]; pixels[j++] = rgba[i+1]; pixels[j++] = rgba[i+2];
    }
    return pixels.toBase64();
  }, png.toString("base64"));
}

async function dispatch(page, request) {
  const {action, x, y, button, count, keys} = request;
  switch (action) {
    case "reset":
      await page.mouse.move(0, 0);
      await page.evaluate(() => window.workshop.reset());
      return void await page.reload();
    case "commit-trial": return page.evaluate(flag => window.workshop.beginCommitTrial(flag), request.interrupt);
    case "evidence": return page.evaluate(() => window.workshop.readTrial());
    case "state": return page.evaluate(() => window.workshop.state());
    case "controls": return page.evaluate(controls);
    case "capture": return rgb(page, request.region);
    case "reload": return void await page.reload();
    case "focus": return; // the sole window is always focused
    case "move": return page.mouse.move(x, y);
    case "type": return page.keyboard.insertText(request.text);
    case "click":
    case "key": {
      const pause = await page.evaluate(({action, x, y}) =>
        (action === "key" ? document.activeElement : document.elementFromPoint(x,y))?.id === "pause", request);
      if (action === "click") {
        await page.mouse.click(x, y, {button, clickCount:count});
      } else {
        const names = {enter:"Enter", tab:"Tab", space:"Space", backspace:"Backspace", delete:"Delete",
          left:"ArrowLeft", right:"ArrowRight", up:"ArrowUp", down:"ArrowDown", home:"Home", end:"End",
          escape:"Escape", shift:"Shift", ctrl:"ControlOrMeta"};
        if (!(keys.length === 1 || (keys.length === 2 && (keys[0] === "shift" ||
            (keys[0] === "ctrl" && keys[1] === "a"))))) throw Error("Unsupported shortcut");
        const combo = keys.map(k => {
          if (k.length === 1) return k;
          if (!Object.hasOwn(names,k)) throw Error("Unsupported key");
          return names[k];
        });
        await page.keyboard.press(combo.join("+"));
      }
      if (pause && (button === "left" || ["space","enter"].includes(keys?.at(-1)))) {
        await page.waitForFunction(() => document.querySelector('[data-view="paused"]'));
      } else if (await page.evaluate(() => document.querySelector("#desk").dataset.view === "interrupted")) {
        await page.reload();
      }
      return;
    }
    default: throw Error("Unsupported workshop action");
  }
}

async function main() {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport, offline:true, serviceWorkers:"block", acceptDownloads:false});
    page.setDefaultTimeout(5000);
    await page.context().route("**/*", route => route.request().url() === url ? route.continue() : route.abort());
    await page.goto(url);
    for await (const line of createInterface({input:process.stdin})) {
      try {
        const result = await dispatch(page, JSON.parse(line));
        console.log(JSON.stringify({result:result ?? null}));
      } catch (error) {
        console.log(JSON.stringify({error:error.message}));
      }
    }
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
