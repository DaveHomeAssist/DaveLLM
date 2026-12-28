"use strict";

// Routers a browser fixture starts itself, because what it checks depends on a router's settings or on a
// data folder with nothing in it. FIXTURE_PYTHON names the Python that has the router's packages.
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const key = "own-router-fixture-key";
const auth = { "X-API-Key": key };
const routers = [];

const freePort = () => new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => resolve(port)); });
});

// A router of the fixture's own. A shell's own router settings must not reach it, so every DAVE_ name
// is left out first.
function startRouter(name, port, settings) {
    const data = fs.mkdtempSync(path.join(os.tmpdir(), "davellm-fixture-"));
    const base = `http://127.0.0.1:${port}`;
    const log = [];
    const env = Object.fromEntries(Object.entries(process.env).filter(([variable]) => !variable.startsWith("DAVE_")));
    Object.assign(env, { DAVE_DATA_DIR: data, DAVE_API_KEY: key, DAVE_NODES: "[]", ...settings });
    const server = spawn(process.env.FIXTURE_PYTHON || "python3",
        ["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", String(port)],
        { cwd: root, env, stdio: ["ignore", "pipe", "pipe"] });
    for (const stream of [server.stdout, server.stderr]) stream.on("data", (chunk) => log.push(String(chunk)));
    const failed = new Promise((_, reject) => {
        server.once("error", reject);
        server.once("exit", (code) => reject(new Error(`The ${name} router ended with code ${code}`)));
    });
    failed.catch(() => {});  // looked at only while the fixture waits for the router
    const listening = async () => {
        for (let waited = 0; waited < 60000; waited += 250) {
            try { if ((await fetch(`${base}/health`)).ok) return; } catch (_error) { /* not listening yet */ }
            await new Promise((resolve) => setTimeout(resolve, 250));
        }
        throw new Error(`The ${name} router did not answer /health within a minute`);
    };
    const stop = async () => {
        if (server.pid && server.exitCode === null && server.signalCode === null) {
            await new Promise((resolve) => { server.once("exit", resolve); server.kill("SIGTERM"); });
        }
        fs.rmSync(data, { recursive: true, force: true });
    };
    const router = { name, base, log, stop, ready: Promise.race([listening(), failed]) };
    router.ready.catch(() => {});  // awaited by the part that uses the router
    routers.push(router);
    return router;
}

async function stopRouters() {
    for (const router of routers) await router.stop();
}

// The end of what each router printed, for a fixture that failed.
function printLogs() {
    for (const router of routers) {
        if (router.log.length) console.error(`Output of the ${router.name} router:\n${router.log.join("").split("\n").slice(-30).join("\n")}`);
    }
}

module.exports = { freePort, startRouter, stopRouters, printLogs, key, auth };
