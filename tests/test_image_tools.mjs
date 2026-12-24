import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const context = { URLSearchParams, Uint8ClampedArray };
vm.createContext(context);
vm.runInContext(readFileSync(new URL("../static/image-tools.js", import.meta.url), "utf8"), context);
const tools = context.DaveImageTools;

test("remix reloads prompt, seed, size and settings from a manifest", () => {
    const fields = tools.remixFields({
        original_prompt: "foggy pier", structured_prompt: "a foggy pier", negative_prompt: "text", seed: 42,
        settings: { width: 832, height: 640, steps: 6, cfg: 1.5, sampler: "euler_ancestral", scheduler: "karras", mode: "img2img", strength: 0.35 },
        style_preset: { id: "cinematic", name: "Cinematic", text: "..." },
        source: { kind: "library", id: "img-20261117T000000Z-0000aaaa" },
    });
    assert.equal(fields.prompt, "foggy pier");
    assert.equal(fields.seed, 42);
    assert.deepEqual([fields.width, fields.height, fields.steps, fields.cfg], [832, 640, 6, 1.5]);
    assert.equal(fields.sampler, "euler_ancestral");
    assert.equal(fields.mode, "img2img");
    assert.equal(fields.strength, 0.35);
    assert.equal(fields.stylePreset, "cinematic");
    assert.equal(fields.sourceImageId, "img-20261117T000000Z-0000aaaa");
    const upload = tools.remixFields({ seed: 1, settings: { mode: "inpaint" }, source: { kind: "upload", sha256: "x" } });
    assert.equal(upload.sourceImageId, null);
    assert.equal(upload.needsNewSource, true);
    assert.equal(upload.needsNewMask, true);
    const empty = tools.remixFields({});
    assert.equal(empty.mode, "txt2img");
    assert.equal(empty.seed, null);
    assert.equal(empty.cfg, 1);
});

test("size options come from aspect presets and keep a custom size", () => {
    const aspects = [{ ratio: "1:1", tier: "standard", width: 768, height: 768 }, { ratio: "16:9", tier: "max", width: 1344, height: 768 }];
    const options = tools.sizeOptions(aspects, "768x768");
    assert.deepEqual(options.map((o) => o.value), ["768x768", "1344x768"]);
    assert.equal(options[1].label, "16:9 · 1344 × 768 · max");
    assert.equal(tools.sizeOptions(aspects, "512x320")[0].label, "Custom · 512 × 320");
});

test("library query encodes gallery filters", () => {
    assert.equal(tools.libraryQuery({ q: " red bike ", since: "2026-11-01", seed: 7, favorite: true, collection: "Q4" }),
        "?q=red+bike&since=2026-11-01&seed=7&favorite=true&collection=Q4&limit=120");
    assert.equal(tools.libraryQuery({ seed: "" }), "?limit=120");
});

test("job status text and progress", () => {
    assert.equal(tools.jobStatusText({ status: "queued", position: 2 }), "Queued · #2 in line");
    assert.equal(tools.jobStatusText({ status: "running", progress: { value: 3, max: 8 } }), "Running · step 3/8");
    assert.equal(tools.jobStatusText({ status: "running", progress: { value: 0, max: 0 } }), "Running");
    assert.equal(tools.jobStatusText({ status: "failed", error: "boom" }), "Failed · boom");
    assert.equal(tools.jobFraction({ status: "running", progress: { value: 2, max: 8 } }), 0.25);
    assert.equal(tools.jobFraction({ status: "done" }), 1);
});

test("collections and negative presets merge without duplicates", () => {
    assert.deepEqual(Array.from(tools.parseCollections(" Posters , Q4,Posters,, ")), ["Posters", "Q4"]);
    assert.equal(tools.appendNegative("text, blurry", "blurry, watermark"), "text, blurry, watermark");
    assert.equal(tools.appendNegative("", "text"), "text");
});

test("mask export turns painted pixels white and the rest black", () => {
    const rgba = new Uint8ClampedArray([255, 0, 0, 120, 0, 0, 0, 0]);
    assert.deepEqual(Array.from(tools.maskFromAlpha(rgba)), [255, 255, 255, 255, 0, 0, 0, 255]);
    assert.equal(tools.hasMaskPixels(rgba), true);
    assert.equal(tools.hasMaskPixels(new Uint8ClampedArray(8)), false);
});

test("an image added to a chat loads by library id and never inlines image data (DLQ-10)", () => {
    const ref = tools.chatImageRef({ type: "image_ref", image_id: "img-20261220T120000Z-0a1b2c3d" });
    assert.equal(ref.path, "/image/img-20261220T120000Z-0a1b2c3d/file");
    assert.equal(ref.missingText, "Image no longer in the library");
    assert.equal(tools.chatImageRef({ type: "image_ref", image_id: "../etc/passwd" }).path, null);
    assert.equal(tools.chatImageRef({ type: "image_ref" }).path, null);
    assert.equal(tools.chatImageRef({ type: "image", content: "data:image/png;base64,AAAA" }), null);
});

// DLQ-66: what the image dialog says before a press comes from the answer of GET /image/status alone.
const GENERATOR_OFF = "Image generation is off: DAVE_COMFY_URL must be an http address on localhost or a loopback IP.";
const NO_MODEL = "Enhance prompt has no model set. Set DAVE_IMAGE_ENHANCE_MODEL to a text model.";
const notes = (status) => ({ ...tools.offNotes(status) });

test("what is off is said in the router's own words (DLQ-66)", () => {
    assert.deepEqual(notes({ available: false, reason: GENERATOR_OFF, enhance: { model_set: false, reason: NO_MODEL } }),
        { generate: GENERATOR_OFF, enhance: NO_MODEL });
    // Each part stands by itself.
    assert.deepEqual(notes({ available: false, reason: GENERATOR_OFF, enhance: { model_set: true, reason: null } }),
        { generate: GENERATOR_OFF, enhance: "" });
    assert.deepEqual(notes({ available: true, enhance: { model_set: false, reason: NO_MODEL } }),
        { generate: "", enhance: NO_MODEL });
    // Blanks around the words are dropped. The words are not changed.
    assert.deepEqual(notes({ available: false, reason: `  ${GENERATOR_OFF}\n`, enhance: { model_set: false, reason: `\t${NO_MODEL} ` } }),
        { generate: GENERATOR_OFF, enhance: NO_MODEL });
});

test("an answer that does not mark a part as off gives no note for it (DLQ-66)", () => {
    const none = { generate: "", enhance: "" };
    assert.deepEqual(notes({ available: true, enhance: { model_set: true, reason: null } }), none);
    // The mark decides, not the text: a reason beside a part that is on is not shown.
    assert.deepEqual(notes({ available: true, reason: GENERATOR_OFF, enhance: { model_set: true, reason: NO_MODEL } }), none);
    // Not known is not off. A missing mark, or one of another type, gives no note.
    for (const status of [{}, { reason: GENERATOR_OFF }, { available: 0, reason: GENERATOR_OFF },
        { available: "false", reason: GENERATOR_OFF }, { available: null, reason: GENERATOR_OFF },
        { enhance: { reason: NO_MODEL } }, { enhance: { model_set: 0, reason: NO_MODEL } },
        { enhance: { model_set: null, reason: NO_MODEL } }, { enhance: NO_MODEL }, { enhance: [false, NO_MODEL] },
        { enhance: null }]) {
        assert.deepEqual(notes(status), none, JSON.stringify(status));
    }
});

test("the page has no words of its own for a part that is off (DLQ-66)", () => {
    const none = { generate: "", enhance: "" };
    // An older router marks the generator as off without a reason and says nothing about Enhance prompt.
    assert.deepEqual(notes({ available: false }), none);
    assert.deepEqual(notes({ available: false, enhance: { model_set: false } }), none);
    // A reason that is no text, or only blanks, is no reason.
    for (const reason of [null, undefined, 42, true, {}, ["x"], "", "   \n"]) {
        assert.deepEqual(notes({ available: false, reason, enhance: { model_set: false, reason } }), none, JSON.stringify(reason));
    }
    // A read that failed, or an answer that is no object.
    for (const status of [null, undefined, "", GENERATOR_OFF, 503, false, true, [], [{ available: false, reason: GENERATOR_OFF }]]) {
        assert.deepEqual(notes(status), none, JSON.stringify(status));
    }
});
