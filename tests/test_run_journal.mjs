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
        "run expired · 3 tool calls · 1 approval request · approval expired");
});

// DLQ-25: a call that was asked for and never ran is not "0 tool calls".
test("a run that asked for more calls than it ran gives both numbers", () => {
    assert.equal(context.runJournalLine({ status: "approval_rejected", tool_calls: 0, tool_calls_requested: 1, approvals: 1, reason_code: "approval_rejected" }),
        "approval rejected · 1 tool call requested, none run · 1 approval request");
    assert.equal(context.runJournalLine({ status: "error_budget", tool_calls: 2, tool_calls_requested: 5, approvals: 0, reason_code: "error_budget" }),
        "error budget · 5 tool calls requested, 2 run");
});

test("approvals are counted as requests, so a rejected run does not read as approved", () => {
    assert.equal(context.runJournalLine({ status: "approval_rejected", tool_calls: 1, tool_calls_requested: 2, approvals: 2, reason_code: "approval_rejected" }),
        "approval rejected · 2 tool calls requested, 1 run · 2 approval requests");
});

test("equal counts stay one number, as does a summary with no requested count", () => {
    assert.equal(context.runJournalLine({ status: "completed", tool_calls: 2, tool_calls_requested: 2, approvals: 0, reason_code: "completed" }),
        "completed · 2 tool calls");
    assert.equal(context.runJournalLine({ status: "completed", tool_calls: 0, tool_calls_requested: 0, approvals: 0, reason_code: "completed" }),
        "completed · 0 tool calls");
    assert.equal(context.runJournalLine({ status: "completed", tool_calls: 3 }), "completed · 3 tool calls");
});

test("the Cluster view has a run card fed by /monitoring/runs", () => {
    const html = readFileSync(new URL("../static/index.html", import.meta.url), "utf8");
    assert.match(html, /id="clusterRuns"/);
    assert.match(source, /"\/monitoring\/runs"/);
});
