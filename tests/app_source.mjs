// DLQ-18: app.js is split into classic scripts that share one global scope. Tests that read the
// app's source read all of them, in the order index.html loads them.
import { readFileSync } from "node:fs";

export const APP_SCRIPTS = ["app.js", "runtime-picker.js", "composer.js", "run-ledger.js", "image-dialog.js", "command-palette.js", "notifications.js", "computer-use.js", "context-menu.js"];

export function appSource() {
    return APP_SCRIPTS.map((name) => readFileSync(new URL(`../static/${name}`, import.meta.url), "utf8")).join("\n");
}
