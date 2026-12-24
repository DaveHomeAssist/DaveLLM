"use strict";

// DLQ-41: the content security policy of the static bundle, read from app.py.
// A fixture that serves the bundle itself sends this value, so the page is held to the policy
// the router sends and there is one place to change it.
// DLQ-62: staticHeaders() gives every header of STATIC_SECURITY_HEADERS in app.py the same way,
// the policy among them, so such a fixture sends all of them at once.
const { readFileSync } = require("node:fs");
const path = require("node:path");

const HEADER = "Content-Security-Policy";
// Each header, and the name app.py keeps its value under.
const CONSTANTS = {
    [HEADER]: "STATIC_CONTENT_SECURITY_POLICY",
    "X-Content-Type-Options": "STATIC_CONTENT_TYPE_OPTIONS",
    "Referrer-Policy": "STATIC_REFERRER_POLICY",
    "Permissions-Policy": "STATIC_PERMISSIONS_POLICY",
};

// A value is one quoted piece on the line of its name, or quoted pieces between parentheses,
// one a line and four spaces in.
function constant(name) {
    // A Windows checkout ends its lines with CRLF (DLQ-82: the shell start check runs there).
    const source = readFileSync(path.resolve(__dirname, "..", "app.py"), "utf8").replace(/\r\n/g, "\n");
    const short = new RegExp(`^${name} = "([^"\\n]*)"\\n`, "m").exec(source);
    if (short) return short[1];
    const block = new RegExp(`^${name} = \\(\\n((?: {4}"[^"\\n]*"\\n)+)\\)\\n`, "m").exec(source);
    if (!block) throw new Error(`app.py does not hold ${name} in the form the fixtures read`);
    return [...block[1].matchAll(/"([^"\n]*)"/g)].map((match) => match[1]).join("");
}

function staticPolicy() {
    return constant(CONSTANTS[HEADER]);
}

function staticHeaders() {
    return Object.fromEntries(Object.entries(CONSTANTS).map(([header, name]) => [header, constant(name)]));
}

module.exports = { HEADER, staticPolicy, staticHeaders };
