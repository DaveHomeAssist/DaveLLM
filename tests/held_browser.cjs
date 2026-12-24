// DLQ-81: the browsers of the fixtures stay on the test machine. Every request for another host goes
// to a dead end of the fixture's own, which writes down where it was meant to go and refuses it, and
// no outside name resolves. A browser that asked for anything fails the fixture by name when it
// closes. The browser's own sign-in check, which asked for accounts.google.com at each start, is
// pointed at a port on this machine that nothing listens on. A shell's proxy settings do not apply.
//
//   const browser = await launchHeld(chromium, { headless: true });
//   await browser.close();   // fails the run when the browser asked for another machine
const net = require("node:net");
const path = require("node:path");

const NAMES = "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1 , EXCLUDE localhost";

async function launchHeld(chromium, options = {}) {
    const asked = [];
    const deadEnd = net.createServer((socket) => {
        socket.on("error", () => {});
        socket.once("data", (data) => {
            asked.push(data.toString("latin1").split("\r\n")[0]);
            socket.end("HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
        });
    });
    await new Promise((resolve, reject) => { deadEnd.once("error", reject); deadEnd.listen(0, "127.0.0.1", resolve); });
    deadEnd.unref();
    const browser = await chromium.launch({
        executablePath: process.env.CHROME_BIN || undefined,  // empty in CI, which uses Playwright's own Chromium
        ...options,
        args: [
            `--proxy-server=http://127.0.0.1:${deadEnd.address().port}`,
            `--host-resolver-rules=${NAMES}`,
            "--gaia-url=http://127.0.0.1:9",
            ...(options.args || []),
        ],
    });
    const version = browser.version();
    const close = browser.close.bind(browser);
    browser.close = async (...reason) => {
        await close(...reason);
        await new Promise((resolve) => deadEnd.close(resolve));
        if (asked.length) {
            console.error(`${path.basename(process.argv[1])}: a test browser (${version}) asked for another machine: ${[...new Set(asked)].join("; ")}`);
            process.exitCode = 1;
        }
    };
    return browser;
}

module.exports = { launchHeld };
