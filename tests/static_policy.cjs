"use strict";

// DLQ-41: the content security policy of the static bundle, read from app.py.
// A fixture that serves the bundle itself sends this value, so the page is held to the policy
// the router sends and there is one place to change it.
const { readFileSync } = require("node:fs");
const path = require("node:path");

const HEADER = "Content-Security-Policy";

function staticPolicy() {
    const source = readFileSync(path.resolve(__dirname, "..", "app.py"), "utf8");
    const block = /^STATIC_CONTENT_SECURITY_POLICY = \(\n((?: {4}"[^"\n]*"\n)+)\)\n/m.exec(source);
    if (!block) throw new Error("app.py does not hold STATIC_CONTENT_SECURITY_POLICY in the form the fixtures read");
    return [...block[1].matchAll(/"([^"\n]*)"/g)].map((match) => match[1]).join("");
}

module.exports = { HEADER, staticPolicy };
