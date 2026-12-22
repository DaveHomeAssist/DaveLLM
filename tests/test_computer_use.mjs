import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../static/computer-use.js", import.meta.url), "utf8");
const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");

test("Computer Use UI uses DOM text only and exposes stop, pause, and approval", () => {
    assert.doesNotMatch(source, /\.innerHTML|insertAdjacentHTML|outerHTML/);
    for (const id of ["liveStart", "livePause", "liveResume", "liveStop", "liveApprove", "liveReject", "liveReticle", "liveTimeline"]) {
        assert.match(html, new RegExp(`id="${id}"`));
        assert.match(source, new RegExp(id));
    }
    assert.match(html, /Emergency Stop/);
    assert.match(source, /Select a vision-capable model before starting Computer Use/);
    assert.match(source, /computer\/runs/);
    // Stop must not depend on this page remembering a run.
    assert.match(source, /computer\/stop/);
    assert.match(source, /computer\/active/);
});
