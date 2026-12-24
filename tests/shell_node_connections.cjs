"use strict";

// DLQ-67: loaded into the real desktop shell by tests/browser_navigation.cjs (electron --require), never
// by the shell itself. The shell's own Node code (desktop/main.js asks the router for /health and for the
// state of Computer Use) does not pass through the browser engine, so the engine's network log does not
// hold it. This file writes down every address that Node code connects to, looks up or sends to, one
// JSON line each, into the file SHELL_START_NODE_LOG names. An address that is not on this machine is
// written down and then refused, so the check sees it and nothing reaches it. A connection to a local
// pipe is no host. Without that name in the environment this file does nothing.
const fs = require("node:fs");
const net = require("node:net");
const dns = require("node:dns");
const dgram = require("node:dgram");

const out = process.env.SHELL_START_NODE_LOG;
if (out) {
    const note = (kind, host, port) => {
        fs.appendFileSync(out, `${JSON.stringify({ kind, host: String(host), port: port === undefined ? null : Number(port) })}\n`);
    };
    const onThisMachine = (host) => /^(localhost|\[?::1\]?|127\.\d+\.\d+\.\d+)$/i.test(String(host));
    const refusal = (host) => Object.assign(
        new Error(`The shell start check refuses ${host}: it is not on this machine`), { code: "ENOTFOUND", hostname: String(host) },
    );

    // Every TCP connection of Node (http, https, tls, fetch) starts here. The arguments are
    // (options), (port, host) or (path), or the pair net itself builds from them.
    const connect = net.Socket.prototype.connect;
    net.Socket.prototype.connect = function recordedConnect(...args) {
        const first = Array.isArray(args[0]) ? args[0][0] : args[0];
        let host = null;
        let port;
        if (first !== null && typeof first === "object") {
            if (!first.path) { host = first.host || "localhost"; port = first.port; }
        } else if (typeof first === "number" || /^\d+$/.test(String(first))) {
            host = typeof args[1] === "string" ? args[1] : "localhost";
            port = first;
        }
        if (host === null) return connect.apply(this, args);
        note("connect", host, port);
        if (onThisMachine(host)) return connect.apply(this, args);
        process.nextTick(() => this.destroy(refusal(host)));
        return this;
    };

    // A name or an address that is looked up and never connected to. dns.lookup and dns.lookupService
    // ask the system; the resolver functions (dns.resolve4, dns.reverse and the rest, also on a Resolver
    // of one's own) ask a name server themselves.
    const asks = (name) => /^(lookup|lookupService|resolve\w*|reverse)$/.test(name);
    const promised = new Set([dns.promises, dns.promises.Resolver.prototype]);
    for (const holder of [dns, dns.Resolver.prototype, ...promised]) {
        for (const name of Object.getOwnPropertyNames(holder).filter(asks)) {
            const ask = holder[name];
            holder[name] = function recordedLookup(hostname, ...rest) {
                note("lookup", hostname);
                if (onThisMachine(hostname)) return ask.call(this, hostname, ...rest);
                if (promised.has(holder)) return Promise.reject(refusal(hostname));
                const callback = rest[rest.length - 1];
                if (typeof callback === "function") process.nextTick(callback, refusal(hostname));
                return {};
            };
        }
    }

    // UDP has no connection: the address is in each send, or in connect. The port of a send is the last
    // number in front of the address.
    const send = dgram.Socket.prototype.send;
    dgram.Socket.prototype.send = function recordedSend(...args) {
        const at = args.findIndex((value, index) => index > 0 && typeof value === "string");
        if (at === -1) return send.apply(this, args);
        note("send", args[at], args.slice(1, at).filter((value) => typeof value === "number").pop());
        if (onThisMachine(args[at])) return send.apply(this, args);
        const callback = args[args.length - 1];
        if (typeof callback === "function") process.nextTick(callback, refusal(args[at]));
        return undefined;
    };
    const udpConnect = dgram.Socket.prototype.connect;
    dgram.Socket.prototype.connect = function recordedUdpConnect(port, address, ...rest) {
        const host = typeof address === "string" ? address : "localhost";
        note("send", host, port);
        if (onThisMachine(host)) return udpConnect.call(this, port, address, ...rest);
        throw refusal(host);
    };
}
