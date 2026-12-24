"use strict";

// DLQ-41: a browser fixture watches the content security policy of the pages it opens.
//
//   const policy = await watchPolicy(context);   // before the first page of the context
//   ...
//   await policy.check(page, "console fixture"); // when the fixture has done its work
//
// A violation is taken from the page's own securitypolicyviolation event, so nothing depends
// on the wording of a console message. check() also proves that the policy is in force: every
// page the context loaded carried it, and an inline script put into the page does not run.
//
// DLQ-62: every page also has to come with the other headers the router's static mount sends
// (headers, by default all of STATIC_SECURITY_HEADERS in app.py), and check() asks the browser
// what two of them did: with "Referrer-Policy: no-referrer" no request of the context named
// the page it came from, and the page's own feature policy says for each feature of the
// Permissions-Policy what the header says, which also fails for a name this browser does not
// know. A fixture of a page that another server sends names that server's headers.
const assert = require("node:assert/strict");
const { HEADER, staticHeaders } = require("./static_policy.cjs");

async function watchPolicy(context, { headers = staticHeaders() } = {}) {
    const expected = headers[HEADER];
    assert.ok(expected, "the watch needs the content security policy the pages come with");
    const violations = [];
    const documents = [];
    const referrers = [];
    await context.exposeBinding("__reportPolicyViolation", (_source, violation) => { violations.push(violation); });
    await context.addInitScript(() => {
        document.addEventListener("securitypolicyviolation", (event) => {
            window.__reportPolicyViolation({
                directive: event.effectiveDirective, blocked: event.blockedURI,
                source: event.sourceFile || "", line: event.lineNumber || 0, page: location.pathname,
            });
        });
    });
    context.on("response", (response) => {
        const request = response.request();
        if (!request.isNavigationRequest()) return;
        let framed = false;
        try { framed = Boolean(request.frame().parentFrame()); } catch { /* the first request of a new page */ }
        if (framed || (response.status() >= 300 && response.status() !== 304)) return;
        documents.push({ url: response.url(), headers: response.headers() });
    });
    context.on("request", (request) => {
        if (request.headers().referer) referrers.push(`${request.method()} ${request.url()} from ${request.headers().referer}`);
    });

    async function check(page, label) {
        assert.ok(documents.length > 0, `${label}: the fixture loaded no page`);
        for (const loaded of documents) {
            for (const [name, value] of Object.entries(headers)) {
                const what = name === HEADER ? "the content security policy" : name;
                assert.equal(loaded.headers[name.toLowerCase()] || null, value, `${label}: ${loaded.url} came without ${what}`);
            }
        }
        assert.deepEqual(violations, [], `${label}: content security policy violations`);
        if (headers["Referrer-Policy"] === "no-referrer") {
            assert.deepEqual(referrers, [], `${label}: a request named the page it came from`);
        }
        if (headers["Permissions-Policy"]) {
            // "camera=(), microphone=(self)" as { camera: "()", microphone: "(self)" }
            const stated = Object.fromEntries(headers["Permissions-Policy"].split(", ").map((part) => part.split("=")));
            const inForce = await page.evaluate((names) => {
                const policy = document.featurePolicy;
                if (!policy) return null;
                const known = policy.features();
                return Object.fromEntries(names.map((name) => [name,
                    !known.includes(name) ? "not known to this browser" : policy.allowsFeature(name) ? "(self)" : "()"]));
            }, Object.keys(stated));
            assert.ok(inForce, `${label}: this browser cannot say which features the page may use`);
            assert.deepEqual(inForce, stated, `${label}: the page's own feature policy says otherwise than the header`);
        }
        // The proof that the policy is enforced here: an inline script must be refused.
        await page.evaluate(() => {
            const probe = document.createElement("script");
            probe.textContent = "window.__policyProbeRan = true";
            document.head.appendChild(probe);
            probe.remove();
        });
        // The report is an event the page fires in a task of its own, so let the page take a turn first.
        await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 100)));
        const until = Date.now() + 5000;
        while (violations.length === 0 && Date.now() < until) await new Promise((resolve) => setTimeout(resolve, 25));
        assert.equal(await page.evaluate(() => window.__policyProbeRan === true), false, `${label}: an inline script ran`);
        assert.ok(violations.length > 0, `${label}: the refused inline script was not reported`);
        // A page that also holds a policy of its own in a <meta> element reports the refusal once for each.
        assert.deepEqual([...new Set(violations.map((violation) => `${violation.directive} ${violation.blocked}`))],
            ["script-src-elem inline"], `${label}: the refusal of the inline script reads otherwise`);
        violations.length = 0;
        return { documents: documents.length, violations: 0, inlineScriptRefused: true };
    }

    return { check, violations, documents, referrers, expected, headers };
}

module.exports = { watchPolicy };
