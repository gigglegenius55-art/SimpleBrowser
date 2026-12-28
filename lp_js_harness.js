'use strict';
/* lp_js_harness.js - a fake browser tab for testing the Location Privacy page script in Node.
 *
 * Speaks one JSON command per line on stdin, answers one JSON line on stdout:
 *   {op:"init", script}   install a fake window/navigator, then run the injected script
 *   {op:"eval", code}     run code in the "page" (global scope), return its value
 *   {op:"dispatch", js}   run JavaScript sent by the browser (what runJavaScript does)
 *   {op:"drain"}          return and clear the console.debug messages the page sent to the browser
 *   {op:"sleep", ms}      wait (lets the page's timers fire)
 *   {op:"real"}           which methods of the REAL geolocation were called
 * The "real" geolocation only records calls: if the fake-location script is doing its job
 * in Simulated / Blocked mode, this list stays empty.
 */
const readline = require('readline');

const realCalls = [];
const messages = [];
const realGeo = {
  getCurrentPosition() { realCalls.push('getCurrentPosition'); },
  watchPosition() { realCalls.push('watchPosition'); return 900; },
  clearWatch() { realCalls.push('clearWatch'); },
};

function define(name, value) {
  Object.defineProperty(globalThis, name, { value, writable: true, configurable: true, enumerable: false });
}

function init(script) {
  class Navigator {}
  Object.defineProperty(Navigator.prototype, 'geolocation', {
    configurable: true, enumerable: true, get() { return realGeo; },
  });
  const win = new EventTarget();
  win.navigator = new Navigator();
  win.setTimeout = (fn, ms) => setTimeout(fn, ms);
  define('window', win);
  define('Navigator', Navigator);
  define('navigator', win.navigator);
  console.debug = (m) => { messages.push(String(m)); };
  (0, eval)(script);
}

process.on('uncaughtException', () => { /* a page callback that throws must not kill the harness */ });

const rl = readline.createInterface({ input: process.stdin });
let chain = Promise.resolve();
rl.on('line', (line) => { chain = chain.then(() => handle(line)); });

async function handle(line) {
  let out;
  try {
    const c = JSON.parse(line);
    switch (c.op) {
      case 'init': init(c.script); out = { ok: true }; break;
      case 'eval': {
        const v = (0, eval)(c.code);
        let safe;
        try { safe = JSON.parse(JSON.stringify(v === undefined ? null : v)); } catch (e) { safe = String(v); }
        out = { value: safe === undefined ? null : safe };   // functions etc. come back as null
        break;
      }
      case 'dispatch': (0, eval)(c.js); out = { ok: true }; break;
      case 'drain': out = { messages: messages.splice(0) }; break;
      case 'sleep': await new Promise((r) => setTimeout(r, c.ms)); out = { ok: true }; break;
      case 'real': out = { calls: realCalls.slice() }; break;
      default: out = { error: 'unknown op ' + c.op };
    }
  } catch (e) {
    out = { error: String((e && e.stack) || e) };
  }
  process.stdout.write(JSON.stringify(out) + '\n');
}
