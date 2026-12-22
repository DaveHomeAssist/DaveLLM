// DLQ-21: the Cluster scorecard line reads plainly and never shows a missing timing as zero.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/console.js", import.meta.url), "utf8");
const start = source.search(/^function scorecardLine\(/m);
assert.ok(start >= 0, "scorecardLine is defined");
const context = {};
vm.createContext(context);
vm.runInContext(`${source.slice(start, source.indexOf("\n}\n", start) + 2)}\nglobalThis.scorecardLine = scorecardLine;`, context);

test("a model with timings shows count, failure rate, first token and speed", () => {
    assert.equal(context.scorecardLine({ replies: 12, error_rate: 0.083, ttft_ms: 1500, gen_tps: 38.24 }),
        "12 replies · 8% failed · first token 1.5 s · 38.2 tok/s");
});

test("missing timings read n/a, and one reply is singular", () => {
    assert.equal(context.scorecardLine({ replies: 1, error_rate: 1, ttft_ms: null, gen_tps: null }),
        "1 reply · 100% failed · first token n/a · speed n/a");
});

test("the Cluster view has a scorecard card fed by /monitoring/models", () => {
    const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
    assert.match(html, /id="clusterScorecard"/);
    assert.match(source, /"\/monitoring\/models"/);
});
