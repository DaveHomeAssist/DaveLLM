// DLQ-16: the Cluster run list reads plainly from journal summaries.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../static/console.js", import.meta.url), "utf8");
const start = source.search(/^function runJournalLine\(/m);
assert.ok(start >= 0, "runJournalLine is defined");
const context = {};
vm.createContext(context);
vm.runInContext(`${source.slice(start, source.indexOf("\n}\n", start) + 2)}\nglobalThis.runJournalLine = runJournalLine;`, context);

test("a run line gives status, calls, approvals and a differing reason", () => {
    assert.equal(context.runJournalLine({ status: "completed", tool_calls: 1, approvals: 0, reason_code: "completed" }),
        "completed · 1 tool call");
    assert.equal(context.runJournalLine({ status: "run_expired", tool_calls: 3, approvals: 1, reason_code: "approval_expired" }),
        "run expired · 3 tool calls · 1 approval · approval expired");
});

test("the Cluster view has a run card fed by /monitoring/runs", () => {
    const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
    assert.match(html, /id="clusterRuns"/);
    assert.match(source, /"\/monitoring\/runs"/);
});
