// The Node side of live_tests.py: a test reporter that tells the testing shell how far the page tests are.
import { appendFileSync } from "node:fs";
import { basename } from "node:path";

const STATES = { "test:enqueue": "waiting", "test:dequeue": "running", "test:pass": "passed", "test:fail": "failed" };

export default async function* tell(source) {
  const path = process.env.DAVE_TEST_LIVE;
  for await (const { type, data } of source) {
    // Only whole tests: a nested one belongs to the test around it, and a file is no test.
    if (!path || !STATES[type] || data.nesting || !data.file || data.name === data.file || data.name.endsWith(".mjs")) continue;
    const state = type === "test:pass" && (data.skip !== undefined || data.todo !== undefined) ? "skipped" : STATES[type];
    try {
      appendFileSync(path, `${JSON.stringify({ name: `${basename(data.file)}: ${data.name}`, state })}\n`);
    } catch { /* the list never costs a test */ }
  }
}
