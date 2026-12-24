#!/usr/bin/env node
// ui-check: the tester's one way into dw's web UI (Task 8b, R17).
//
//   node <HARNEST_ROOT>/tools/ui-check/ui-check.mjs /tmp/dw-ui-<case>.json
//
// A fixed headless-Chromium runner. The tester writes no code: it writes a JSON
// spec of steps, and this file is the only thing that drives the browser. It
// finds things by visible text and role (getByRole/getByText/getByLabel/
// getByPlaceholder), never by CSS or XPath, so it stays black-box: it needs no
// selector read from the UI source.
//
// Spec: {"base": optional, "steps": [{"step": "<kind>", ...}, ...]}
//   goto        {path}                          a path on the base origin only, and
//               a text/html page (any other content type fails the step)
//   click       {role, name?} | {text}          [exact?, nth?]
//   fill        {label | placeholder | role+name?, value}  [exact?, nth?]
//   press       {key}
//   mock        {url_glob, set?: {"dotted.path": value, ...}, status?, once?, delay_ms?}
//               route.fetch() the real request, parse its JSON, set each path
//               (a.b, a.0.b and a[0].b; any JSON value), route.fulfill({json}),
//               with status (100-599) in place of the real one when given; at
//               least one of set and status. delay_ms (integer 0-10000) holds the
//               answer that long after the real fetch, to play a slow server (the
//               step does not wait; the step and run caps and SIGTERM still apply)
//   stub        {url_glob, json, status?, method?, delay_ms?}   answer with this JSON (status
//               100-599, default 200) and never send the request. method POST, PUT,
//               PATCH or DELETE: a same-origin request of exactly that method, on any
//               path (a save, star, keep, move or delete), is fulfilled by the runner
//               and never fetched, so the write lock stays the last route; another
//               method on the glob goes on. A glob naming an origin must name the
//               base's (refused otherwise). A real Run click queues a GPU job: stub
//               it. method GET: a GET or HEAD on any same-origin path (a read changes
//               nothing on the server), to play a 404 or 500 page-data load; a write
//               on it goes on. Default: POST when the glob names only POST_ALLOWED or
//               rerun-restart-batch routes, else GET. A stubbed write proves the
//               request the page sends and how it reacts to the answer, never that
//               the server stored it.
//               delay_ms (integer 0-10000) holds the answer that long, as for mock.
//   stream      {url_glob, events, status?, once?, delay_ms?}   answer a matching
//               same-origin GET with a text/event-stream body built from events
//               (1-200 of {data, event?, id?, retry?}: data a string or any JSON
//               value, serialized; event and id one-line strings of at most 200
//               chars; retry an integer 0-60000 ms), then end it; never sent. The
//               body is at most 256 KB. An EventSource reconnects when the body
//               ends: a stub with a status (say 500) on the same glob, registered
//               before a stream with once, answers the reconnect, and the page's
//               EventSource gives up. status 100-599 (default 200); delay_ms as for
//               mock; once answers the first match only
//   viewport    {width, height}   the page's viewport from here on (width 320-3840,
//               height 240-2160); a run starts at 1280x720
//   abort       {url_glob}   fail a matching same-origin GET or HEAD as a network
//               error (anything else on the glob goes on)
//   unmock      {url_glob}   removes the mocks, stubs and aborts on that glob
//   record      {url_glob}   from this step on, note every same-origin request
//               the glob matches, mocked or not (a mock on the same glob is fine)
//   recorded    {url_glob}   -> {count, requests: [{method, url (path+query),
//               body (parsed JSON, else text cut to 4 KB, else null), timestamp
//               (epoch ms)}], dropped}; at most 200 kept per glob
//   wait_text   {text | regex, flags?, timeout_ms?}   timeout_ms <= 30000
//   expect_text {text | regex, flags?}  -> {found, snippet, count}; does not wait.
//               The match runs in the page, so a regex that never ends hangs the
//               page, not this process: the step cap still ends the run.
//   inspect     {text | regex, flags?, exact?, nth?}  -> tag, role, classes,
//               color, background_color, font_weight, aria, attributes (name ->
//               value, at most 40, the rest counted in attributes_dropped; each
//               value cut to 4096 chars, the cut ones named in attributes_cut; an
//               on* handler's value is "<handler>", never its body), text, and the same for the closest ancestor with a class;
//               for the element only, in_viewport (any of its box on screen now; the
//               step never scrolls) and rect {top, left, width, height} in viewport px
//   dup_ids     {}  -> {ids, counts}: the DOM ids used more than once in the page
//               (at most 200 listed), counts id -> occurrences
//   window_flag {name}  -> {name, type, value}: window[name], for a name
//               ^__[A-Za-z0-9_]{1,40}$ only, and only a primitive (boolean, number,
//               string of at most 200 chars, null, undefined); anything else fails
//               the step. A property read, never an expression.
//   screenshot  {name}  -> <os.tmpdir()>/dw-ui-shots-XXXXXX/<name>.png, name
//               [A-Za-z0-9_-]{1,64}; the dir is this run's own (mkdtemp, 0700),
//               the file is created new (O_EXCL, O_NOFOLLOW, 0600)
//   fetch       {path, method?: GET | HEAD | PUT | DELETE (default GET), json?,
//               if_match?}  -> {status, content_type, etag?, body, truncated, bytes,
//               location?, json_error?, timed_out?}: a direct
//               read of one path on the base origin (starts with /, not //, no
//               backslash or control char; resolved, it must land on the base origin
//               and be /api/... or exactly /openapi.json, with no dot segment even
//               encoded: never the UI bundle, which is dw source), for a JSON or
//               OpenAPI answer the page never shows. Sent from this process, not
//               the page: mocks, stubs and aborts do not apply to it, and it neither
//               needs nor changes the page. GET or HEAD, with no body and no headers
//               of the spec's; or one of FETCH_WRITES, the only writes this runner
//               sends itself (dw#1861): PUT /api/workspaces/<ws>/requests/<id> (a
//               request save as the user, by:"user", which MCP cannot send) and PUT
//               or DELETE /api/preferences[/<key>] (the overlay, which has no MCP
//               set tool). Checked at validation on the resolved pathname and its
//               decoded form, so no encoded / reaches another route. PUT needs json,
//               sent as the application/json body; if_match (one line, at most 200
//               chars) goes as If-Match on a PUT or DELETE; GET, HEAD and DELETE take
//               no json. etag is the answer's ETag, when it has one. The page's own
//               writes stay locked as below. The session's token goes as Authorization: Bearer. A 3xx
//               is never followed: its status comes back with location (path and
//               query when on the base origin, else "<off-origin>"). At most 256 KB
//               of the body is read (bytes; truncated when there was more). body is
//               parsed JSON when the content type is application/json or +json and
//               the read was whole, else UTF-8 text (with json_error when JSON did
//               not parse, or "too deeply nested" when it cannot be printed); null
//               for HEAD. The step cap aborts it; a body still coming then (an event
//               stream) returns what was read, truncated and timed_out.
//
// The base origin is DW_URL's scheme, host and port (its /mcp path dropped).
// DW_URL is required (exit 2 when unset or not http(s)); a spec "base" must
// name the same origin. Every request to another origin is aborted (listed in
// "blocked"), as is any WebSocket there; a main-frame navigation off the
// origin (file:, data:) goes back to about:blank. On the origin, only GET and
// HEAD go anywhere; a write goes only to POST_ALLOWED (validate, submit a run,
// cancel one): DELETE, PUT, PATCH and every other POST (delete_model's
// DELETE /api/models, update_diffusers' POST /api/system/diffusers/update,
// cache clears, workflow and prompt saves...) are aborted and listed in
// "blocked" as "METHOD url", so the UI is no side door past the tester's MCP
// denylist; a mock cannot fetch them either. A stub of that method may answer
// one (the runner fulfils it; it is never sent). No downloads, no permissions, no
// service workers, no popups. Each step is capped at 30 s, the whole run at
// 300 s, and the run stops at the first step that fails. SIGTERM (SIGINT,
// SIGHUP) closes the browser and prints the partial result.
//
// Auth: dw's UI sends the bearer token it keeps in localStorage ("dw-api-token",
// JSON; dw ui/src/lib/token.ts). The runner puts it there before any page script
// runs, from the session's MCP config file (the driver's, named by the
// HARNEST_MCP_CONFIG path; the server entry whose url is on the base origin, its
// "Authorization: Bearer <token>" header). Never from the spec. No file or no
// token: the run goes without one (a server with no token). The token is
// replaced by "<token>" everywhere in the output (page text, errors, requests).
//
// Output: one JSON document on stdout, {ok, base, token, steps: [{i, step, ok,
// result | error}], page_errors, console_errors, blocked, shots}; token is
// whether one was injected. Exit 0, unless DW_URL or the spec is invalid or
// its path is not a regular file /tmp/dw-ui-*.json of at most 256 KB owned by
// this user (exit 2, with {ok: false, error}).

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const MAX_SPEC = 256 * 1024;
const MAX_STEPS = 200;
const STEP_MS = 30000;
const DEFAULT_MS = 15000;
const RUN_MS = 300000;
// The only same-origin writes a page may send: validate, submit a run, cancel one,
// rerun one (the MCP tools validate_workflow, run_workflow, cancel_job and rerun_job,
// all the tester's). Not /rerun-restart-batch, /export, /move.
const POST_ALLOWED = [/^\/api\/validate$/, /^\/api\/jobs$/, /^\/api\/jobs\/[^/]+\/(?:cancel|rerun)$/];
const READ_METHODS = new Set(["GET", "HEAD"]);
// The only writes the fetch step sends (dw#1861; never the page's): a request save as the
// user (C-F1384-C-F1387's U-PUT) and the preferences overlay (C-F1418-C-F1422, SE-F085;
// approved on dw#1723, harnest#319), each with its methods. Matched on the resolved
// pathname and again on its decoded form.
const FETCH_WRITES = [
  { re: /^\/api\/workspaces\/[^/]+\/requests\/[^/]+$/, methods: ["PUT"] },
  { re: /^\/api\/preferences(?:\/[^/]*)?$/, methods: ["PUT", "DELETE"] },
];
const FETCH_METHODS = new Set(["GET", "HEAD", "PUT", "DELETE"]);
// null when fetch may send <method> to <pathname>, else why not.
function fetchWriteRefusal(method, pathname) {
  if (READ_METHODS.has(method)) return null;
  let dec;
  try {
    dec = decodeURIComponent(pathname);
  } catch {
    return "must be a path that decodes";
  }
  const ok = FETCH_WRITES.some((w) => w.methods.includes(method) && w.re.test(pathname) && w.re.test(dec));
  return ok ? null : "is not a write fetch sends (PUT /api/workspaces/<ws>/requests/<id>; PUT or DELETE /api/preferences[/<key>])";
}
// What a stub may answer: a read, or a same-origin write of exactly its method. A write
// stub fulfils and never fetches, so the request never reaches the server.
const STUB_METHODS = new Set(["GET", "POST", "PUT", "PATCH", "DELETE"]);
const SPEC_PATH = /^\/tmp\/dw-ui-[A-Za-z0-9_-][A-Za-z0-9._-]*\.json$/;
const BAD_KEYS = new Set(["__proto__", "prototype", "constructor"]);
const MAX_RECORDED = 200;
const MAX_BODY = 4096;
const LOCATOR_KEYS = ["selector", "css", "xpath", "locator", "id", "testid", "data-testid"];
const MAX_ALTERNATIVES = 32;
const MAX_CONFIG = 64 * 1024;
// dw's UI keeps its bearer token here (ui/src/lib/storage.ts prefixes "dw-" and stores JSON).
const TOKEN_KEY = "dw-api-token";
// The globs a stub with no method answers as POST, each {a,b} alternative: any origin
// (** or one literal), then exactly a POST_ALLOWED or rerun-restart-batch path, then
// nothing or a query.
const STUB_GLOB = /^(?:\*\*|https?:\/\/[^/*?{},]+)\/api\/(?:validate|jobs|jobs\/(?:\*|[A-Za-z0-9_-]+)\/(?:cancel|rerun|rerun-restart-batch))(?:\?.*)?$/;
const FLAG_NAME = /^__[A-Za-z0-9_]{1,40}$/;
// stream: at most this many events and body bytes; event and id are one line.
const MAX_EVENTS = 200;
const MAX_STREAM = 262144;
const SSE_LINE = /^[^\r\n]{1,200}$/;
// fetch: the most of a body it reads, and the content types it parses as JSON.
const MAX_FETCH = 262144;
const JSON_TYPE = /^application\/(?:[A-Za-z0-9.!#$&^_-]+\+)?json\s*(?:;|$)/i;
// fetch reads the API and the OpenAPI document only, never the UI bundle (dw source)
// or anything else the origin serves. Checked on the resolved pathname (dot segments,
// %2e%2e, already folded) and again on its decoded form, so neither a .. nor an
// encoded / or \ can step out. null when allowed, else why not.
function fetchRefusal(pathname) {
  let dec;
  try {
    dec = decodeURIComponent(pathname);
  } catch {
    return "must be a path that decodes";
  }
  if (dec.includes("\\") || dec.split("/").some((seg) => seg === "." || seg === "..")) return "must not hold a dot segment or an encoded backslash";
  if (pathname !== "/openapi.json" && !pathname.startsWith("/api/")) return "must be /api/... or /openapi.json (fetch reads nothing else)";
  if (dec !== "/openapi.json" && !dec.startsWith("/api/")) return "must be /api/... or /openapi.json (fetch reads nothing else)";
  return null;
}

// Every form of the token that must never be printed (set once it is read).
const SCRUB = [];
function scrub(text) {
  for (const t of SCRUB) text = text.split(t).join("<token>");
  return text;
}
// After a cut: a trailing run that is the start of a token form (4 chars or more) is
// replaced too, so a cut through a token leaves no prefix of it.
function scrubTail(text) {
  for (const t of SCRUB) {
    for (let k = Math.min(t.length - 1, text.length); k >= 4; k--) {
      if (text.endsWith(t.slice(0, k))) return text.slice(0, text.length - k) + "<token>";
    }
  }
  return text;
}

// One JSON document per run, whatever ends it first (the steps, the run cap, a signal).
let emitted = false;
function emit(doc, code) {
  if (emitted) return;
  // Stringify first: if it throws (a body nested too deep), the run is not yet marked
  // emitted, so the main().catch fallback still prints an error.
  const text = scrub(JSON.stringify(doc)) + "\n";
  emitted = true;
  process.stdout.write(text, () => process.exit(code));
}

function invalid(msg) {
  process.stderr.write(scrub("ui-check: " + msg) + "\n");
  emit({ ok: false, error: msg }, 2);
  throw new Exit();
}

// Replaced by main() once a browser may be up; before that a signal just ends the run.
let onSignal = (sig) => emit({ ok: false, error: "terminated (" + sig + ")" }, 0);
for (const sig of ["SIGTERM", "SIGINT", "SIGHUP"]) process.on(sig, () => onSignal(sig));

class Exit extends Error {}

// --- the spec file -----------------------------------------------------------
function readSpec(argv) {
  if (argv.length !== 1) invalid("usage: ui-check.mjs /tmp/dw-ui-<name>.json (exactly one argument)");
  const p = argv[0];
  if (!SPEC_PATH.test(p)) invalid("the spec must be /tmp/dw-ui-<name>.json (letters, digits, . _ -): got " + p);
  let st;
  try {
    st = fs.lstatSync(p);
  } catch {
    invalid("no spec file at " + p);
  }
  if (st.isSymbolicLink()) invalid("the spec is a symlink: write it as a regular file");
  if (!st.isFile()) invalid("the spec is not a regular file");
  const real = fs.realpathSync(p);
  if (real !== path.join(fs.realpathSync("/tmp"), path.basename(p))) invalid("the spec resolves outside /tmp: " + real);
  let fd;
  try {
    // O_NONBLOCK: a FIFO swapped in after the lstat cannot hang the open.
    fd = fs.openSync(p, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
  } catch (e) {
    invalid("cannot open the spec: " + e.message);
  }
  const fst = fs.fstatSync(fd);
  if (!fst.isFile()) invalid("the spec is not a regular file");
  if (fst.uid !== process.getuid()) invalid("the spec is not this user's file: write it yourself");
  if (fst.size > MAX_SPEC) invalid("the spec is over 256 KB");
  const text = fs.readFileSync(fd, "utf8");
  fs.closeSync(fd);
  try {
    return JSON.parse(text);
  } catch (e) {
    invalid("the spec is not JSON: " + e.message);
  }
}

function originOf(u, what) {
  let url;
  try {
    url = new URL(u);
  } catch {
    invalid(what + " is not a URL: " + u);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") invalid(what + " must be http or https: " + u);
  return url.origin;
}

// Fail closed: the origin comes from DW_URL, never from the spec alone.
function baseOf(spec) {
  const dw = process.env.DW_URL || "";
  if (!dw) invalid("DW_URL is unset: the runner needs the server's endpoint in its environment");
  const fromEnv = originOf(dw, "DW_URL");
  if (spec.base !== undefined) {
    if (typeof spec.base !== "string") invalid("base must be a string");
    const fromSpec = originOf(spec.base, "base");
    if (fromSpec !== fromEnv) invalid("base " + fromSpec + " is not this server's origin " + fromEnv + " (DW_URL)");
  }
  return fromEnv;
}

// --- step validation ---------------------------------------------------------
const SHAPES = {
  goto: { path: "string" },
  click: { role: "role", name: "text", text: "text", exact: "boolean", nth: "index" },
  fill: { label: "text", placeholder: "text", role: "role", name: "text", value: "string", exact: "boolean", nth: "index" },
  press: { key: "key" },
  mock: { url_glob: "glob", set: "set", status: "status", once: "boolean", delay_ms: "delay" },
  stub: { url_glob: "glob", json: "json", status: "status", method: "method", delay_ms: "delay" },
  stream: { url_glob: "glob", events: "events", status: "status", once: "boolean", delay_ms: "delay" },
  viewport: { width: "width", height: "height" },
  abort: { url_glob: "glob" },
  unmock: { url_glob: "glob" },
  record: { url_glob: "glob" },
  recorded: { url_glob: "glob" },
  wait_text: { text: "text", regex: "regex", flags: "flags", timeout_ms: "timeout" },
  expect_text: { text: "text", regex: "regex", flags: "flags" },
  inspect: { text: "text", regex: "regex", flags: "flags", exact: "boolean", nth: "index" },
  screenshot: { name: "name" },
  dup_ids: {},
  window_flag: { name: "flag" },
  fetch: { path: "origin_path", method: "fetch_method", json: "json", if_match: "if_match" },
};

function pathSegments(dotted) {
  const out = [];
  for (const part of dotted.split(".")) {
    const m = /^([^[\]]*)((?:\[\d+\])*)$/.exec(part);
    if (!m) return null;
    if (m[1] !== "") out.push(m[1]);
    for (const ix of m[2].match(/\d+/g) || []) out.push(Number(ix));
    if (m[1] === "" && !m[2]) return null;
  }
  return out.length ? out : null;
}

function checkValue(kind, v, where) {
  const str = (max) => typeof v === "string" && v.length > 0 && v.length <= max;
  switch (kind) {
    case "string":
      if (typeof v !== "string" || v.length > 10000) invalid(where + " must be a string (at most 10000 chars)");
      return;
    case "text":
      if (!str(500)) invalid(where + " must be a non-empty string of at most 500 chars");
      return;
    case "role":
      if (typeof v !== "string" || !/^[a-z]{2,32}$/.test(v)) invalid(where + " must be an ARIA role name (button, link, textbox...)");
      return;
    case "key":
      if (!str(50)) invalid(where + " must be a key name (Enter, Tab, Control+A...)");
      return;
    case "glob":
      if (!str(500)) invalid(where + " must be a URL glob such as **/api/validate**");
      if (!globAlternatives(v)) invalid(where + " has more than " + MAX_ALTERNATIVES + " {a,b} alternatives");
      return;
    case "json":
      return; // any JSON value: the spec is parsed JSON
    case "status":
      if (!Number.isInteger(v) || v < 100 || v > 599) invalid(where + " must be an HTTP status from 100 to 599");
      return;
    case "method":
      if (!STUB_METHODS.has(v)) invalid(where + " must be GET, POST, PUT, PATCH or DELETE");
      return;
    case "fetch_method":
      if (!FETCH_METHODS.has(v)) invalid(where + " must be GET, HEAD, PUT or DELETE (fetch writes only its FETCH_WRITES routes)");
      return;
    case "if_match":
      if (typeof v !== "string" || !/^[^\u0000-\u001f\u007f]{1,200}$/.test(v)) invalid(where + " must be one line of 1 to 200 chars (an ETag)");
      return;
    case "origin_path":
      // A path on the base origin, nothing that could name another: no scheme (it starts
      // with /), no //host, no backslash (a URL parser reads it as /), no control char.
      if (!str(2000)) invalid(where + " must be a path of at most 2000 chars");
      if (!v.startsWith("/") || v.startsWith("//")) invalid(where + " must be a path on the server, starting with one / (no scheme, no //host): " + short(v, 200));
      if (v.includes("\\")) invalid(where + " must not hold a backslash");
      if (/[\u0000-\u001f\u007f]/.test(v)) invalid(where + " must not hold a control character");
      {
        const why = fetchRefusal(new URL(v, "http://h/").pathname);
        if (why) invalid(where + " " + why + ": " + short(v, 200));
      }
      return;
    case "flag":
      if (typeof v !== "string" || !FLAG_NAME.test(v)) invalid(where + " must be a window property named __ then letters, digits, _ (at most 40): a flag name, not an expression");
      return;
    case "boolean":
      if (typeof v !== "boolean") invalid(where + " must be true or false");
      return;
    case "index":
      if (!Number.isInteger(v) || v < 0 || v > 1000) invalid(where + " must be an integer from 0");
      return;
    case "width":
      if (!Number.isInteger(v) || v < 320 || v > 3840) invalid(where + " must be an integer from 320 to 3840 (pixels)");
      return;
    case "height":
      if (!Number.isInteger(v) || v < 240 || v > 2160) invalid(where + " must be an integer from 240 to 2160 (pixels)");
      return;
    case "events": {
      if (!Array.isArray(v) || !v.length || v.length > MAX_EVENTS) invalid(where + " must be an array of 1 to " + MAX_EVENTS + " events");
      v.forEach((e, k) => {
        const at = where + "[" + k + "]";
        if (!e || typeof e !== "object" || Array.isArray(e)) invalid(at + " must be an object {data, event?, id?, retry?}");
        for (const key of Object.keys(e)) if (!["data", "event", "id", "retry"].includes(key)) invalid(at + ": unknown key " + JSON.stringify(key) + " (data, event, id, retry)");
        if (!("data" in e)) invalid(at + " needs data");
        for (const key of ["event", "id"]) {
          if (e[key] !== undefined && (typeof e[key] !== "string" || !SSE_LINE.test(e[key]))) invalid(at + "." + key + " must be one line of 1 to 200 chars");
        }
        if (e.retry !== undefined && (!Number.isInteger(e.retry) || e.retry < 0 || e.retry > 60000)) invalid(at + ".retry must be an integer from 0 to 60000 (milliseconds)");
      });
      if (Buffer.byteLength(sseBody(v)) > MAX_STREAM) invalid(where + " make a body over 256 KB");
      return;
    }
    case "delay":
      if (!Number.isInteger(v) || v < 0 || v > 10000) invalid(where + " must be an integer from 0 to 10000 (milliseconds)");
      return;
    case "timeout":
      if (!Number.isInteger(v) || v < 1 || v > STEP_MS) invalid(where + " must be an integer from 1 to 30000");
      return;
    case "flags":
      if (typeof v !== "string" || !/^[imsu]{0,4}$/.test(v)) invalid(where + " takes the regex flags i, m, s, u only");
      return;
    case "regex":
      if (!str(500)) invalid(where + " must be a non-empty regex of at most 500 chars");
      try {
        new RegExp(v);
      } catch (e) {
        invalid(where + " is not a valid regex: " + e.message);
      }
      return;
    case "name":
      if (typeof v !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(v)) invalid(where + " must be letters, digits, _ - (at most 64)");
      return;
    case "set":
      if (!v || typeof v !== "object" || Array.isArray(v) || !Object.keys(v).length) invalid(where + " must be an object of dotted paths to values");
      for (const k of Object.keys(v)) {
        const segs = pathSegments(k);
        if (!segs) invalid(where + ": " + JSON.stringify(k) + " is not a dotted path (a.b, a.0.b, a[0].b)");
        if (segs.some((s) => BAD_KEYS.has(String(s)))) invalid(where + ": " + JSON.stringify(k) + " names a prototype key");
      }
      return;
  }
}

function validate(spec) {
  if (!spec || typeof spec !== "object" || Array.isArray(spec)) invalid("the spec must be a JSON object");
  for (const k of Object.keys(spec)) if (k !== "base" && k !== "steps") invalid("unknown spec key " + JSON.stringify(k) + " (base, steps)");
  if (!Array.isArray(spec.steps)) invalid("steps must be an array");
  if (spec.steps.length > MAX_STEPS) invalid("at most " + MAX_STEPS + " steps");
  spec.steps.forEach((s, i) => {
    const where = "step " + i;
    if (!s || typeof s !== "object" || Array.isArray(s)) invalid(where + " must be an object");
    const shape = SHAPES[s.step];
    if (!shape) invalid(where + ": unknown step " + JSON.stringify(s.step) + " (" + Object.keys(SHAPES).join(", ") + ")");
    for (const [k, v] of Object.entries(s)) {
      if (k === "step") continue;
      if (LOCATOR_KEYS.includes(k)) invalid(where + ": no " + k + " locators: find things by visible text or role (role+name, text, label, placeholder)");
      if (!(k in shape)) invalid(where + " (" + s.step + "): unknown key " + JSON.stringify(k) + " (" + Object.keys(shape).join(", ") + ")");
      checkValue(shape[k], v, where + "." + k);
    }
    const has = (k) => s[k] !== undefined;
    const need = (cond, msg) => cond || invalid(where + " (" + s.step + "): " + msg);
    switch (s.step) {
      case "goto":
        need(has("path"), "needs path");
        break;
      case "click":
        need(has("role") !== has("text"), "needs exactly one of role (with name) or text");
        need(!(has("name") && !has("role")), "name goes with role");
        break;
      case "fill":
        need([has("label"), has("placeholder"), has("role")].filter(Boolean).length === 1, "needs exactly one of label, placeholder or role (with name)");
        need(!(has("name") && !has("role")), "name goes with role");
        need(has("value"), "needs value");
        break;
      case "press":
        need(has("key"), "needs key");
        break;
      case "mock":
        need(has("url_glob") && (has("set") || has("status")), "needs url_glob and set or status (or both)");
        break;
      case "stub":
        need(has("url_glob") && has("json"), "needs url_glob and json");
        break;
      case "window_flag":
        need(has("name"), "needs name");
        break;
      case "stream":
        need(has("url_glob") && has("events"), "needs url_glob and events");
        break;
      case "viewport":
        need(has("width") && has("height"), "needs width and height");
        break;
      case "fetch": {
        need(has("path"), "needs path");
        const m = s.method || "GET";
        const why = fetchWriteRefusal(m, new URL(s.path, "http://h/").pathname);
        need(!why, m + " " + short(s.path, 200) + " " + why);
        need(m === "PUT" ? has("json") : !has("json"), m === "PUT" ? "a PUT needs json (its body)" : "json goes with PUT only");
        need(!has("if_match") || m === "PUT" || m === "DELETE", "if_match goes with PUT or DELETE only");
        break;
      }
      case "abort":
      case "unmock":
      case "record":
      case "recorded":
        need(has("url_glob"), "needs url_glob");
        break;
      case "wait_text":
      case "expect_text":
      case "inspect":
        need(has("text") !== has("regex"), "needs exactly one of text or regex");
        need(!(has("flags") && !has("regex")), "flags go with regex");
        break;
      case "screenshot":
        need(has("name"), "needs name");
        break;
    }
  });
}

// A glob every {a,b} alternative of which names a POST_ALLOWED or rerun-restart-batch route.
function writeGlob(glob) {
  return globAlternatives(glob).every((a) => STUB_GLOB.test(a));
}

// What a stub answers: its method, else POST on a write-route glob, else GET.
function stubMethod(s) {
  return s.method || (writeGlob(s.url_glob) ? "POST" : "GET");
}

// A write stub's glob may name no origin but the base's: each {a,b} alternative starts
// with ** or with the base origin and a /. (Off the origin the lock aborts it anyway.)
function checkWriteStubs(spec, base) {
  spec.steps.forEach((s, i) => {
    if (s.step !== "stub" || READ_METHODS.has(stubMethod(s))) return;
    for (const a of globAlternatives(s.url_glob)) {
      if (a.startsWith("**/") || a.startsWith(base + "/")) continue;
      invalid("step " + i + " (stub): a " + stubMethod(s) + " stub's url_glob must start with **/ or " + base + "/, not " + short(a, 200));
    }
  });
}

// The text/event-stream body for a stream step: each event's fields, data split on line
// breaks into data: lines, a blank line after each.
function sseBody(events) {
  let body = "";
  for (const e of events) {
    if (e.retry !== undefined) body += "retry: " + e.retry + "\n";
    if (e.id !== undefined) body += "id: " + e.id + "\n";
    if (e.event !== undefined) body += "event: " + e.event + "\n";
    const data = typeof e.data === "string" ? e.data : JSON.stringify(e.data);
    for (const line of data.split(/\r\n|\r|\n/)) body += "data: " + line + "\n";
    body += "\n";
  }
  return body;
}

// --- the run ---------------------------------------------------------------
function setPath(doc, dotted, value) {
  const segs = pathSegments(dotted);
  let cur = doc;
  for (let i = 0; i < segs.length - 1; i++) {
    const k = segs[i];
    if (cur[k] === null || typeof cur[k] !== "object") cur[k] = typeof segs[i + 1] === "number" ? [] : {};
    cur = cur[k];
  }
  cur[segs[segs.length - 1]] = value;
}

// Playwright's URL glob: ** any characters, * any but /, {a,b} alternatives (not nested),
// everything else literal (? included, as Playwright reads it). Matched here, never as a
// RegExp (the tester's glob must not backtrack): {a,b} expanded, then each alternative by a
// table over (glob tokens x URL characters), linear in each. mock, stub and record share it.
function globAlternatives(glob) {
  let alts = [""];
  let i = 0;
  while (i < glob.length) {
    const open = glob.indexOf("{", i);
    const close = open < 0 ? -1 : glob.indexOf("}", open);
    if (open < 0 || close < 0) {
      alts = alts.map((a) => a + glob.slice(i));
      break;
    }
    const opts = glob.slice(open + 1, close).split(",");
    const head = glob.slice(i, open);
    alts = alts.flatMap((a) => opts.map((o) => a + head + o));
    if (alts.length > MAX_ALTERNATIVES) return null;
    i = close + 1;
  }
  return alts;
}

function globTokens(alt) {
  const t = [];
  for (let i = 0; i < alt.length; i++) {
    if (alt[i] === "*" && alt[i + 1] === "*") {
      t.push("**");
      i++;
    } else t.push(alt[i] === "*" ? "*" : { c: alt[i] });
  }
  return t;
}

function tokensMatch(toks, s) {
  // row[j]: the tokens so far match s.slice(0, j)
  let row = new Array(s.length + 1).fill(false);
  row[0] = true;
  for (const tok of toks) {
    const next = new Array(s.length + 1).fill(false);
    for (let j = 0; j <= s.length; j++) {
      if (tok === "**" || tok === "*") {
        next[j] = row[j] || (j > 0 && next[j - 1] && (tok === "**" || s[j - 1] !== "/"));
      } else next[j] = j > 0 && row[j - 1] && s[j - 1] === tok.c;
    }
    row = next;
  }
  return row[s.length];
}

function globMatcher(glob) {
  const toks = globAlternatives(glob).map(globTokens);
  return (u) => {
    const href = typeof u === "string" ? u : u.href;
    return toks.some((t) => tokensMatch(t, href));
  };
}

function bodyOf(req) {
  const text = req.postData();
  if (text == null) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text.length > MAX_BODY ? text.slice(0, MAX_BODY) : text;
  }
}

// Scrubbed before the cut, and the cut's tail checked for a token prefix.
function short(s, n = 1000) {
  s = scrub(String(s));
  return s.length > n ? scrubTail(s.slice(0, n)) + "..." : s;
}

function matcher(s) {
  return s.regex !== undefined ? new RegExp(s.regex, s.flags || "") : s.text;
}

function locate(page, s) {
  let loc;
  const exact = s.exact === true;
  if (s.role !== undefined) loc = page.getByRole(s.role, s.name !== undefined ? { name: s.name, exact } : {});
  else if (s.label !== undefined) loc = page.getByLabel(s.label, { exact });
  else if (s.placeholder !== undefined) loc = page.getByPlaceholder(s.placeholder, { exact });
  else loc = page.getByText(matcher(s), typeof matcher(s) === "string" ? { exact } : {});
  return s.nth !== undefined ? loc.nth(s.nth) : loc;
}

// Runs in the page (serialized): no outer names, the limits are literals.
function describe(el) {
  const d = (e) => {
    const cs = getComputedStyle(e);
    const aria = {};
    for (const a of e.attributes) if (a.name.startsWith("aria-")) aria[a.name] = a.value;
    // Every attribute (title, id, href, data-*...), at most 40, values cut to 4096
    // and the cut ones named, so a missing tail is never read as the page's own (#582);
    // an on* handler is reported present, never its code.
    const attributes = {};
    const cut = [];
    let dropped = 0;
    for (const a of e.attributes) {
      if (Object.keys(attributes).length >= 40) {
        dropped++;
        continue;
      }
      const handler = /^on/i.test(a.name);
      if (!handler && a.value.length > 4096) cut.push(a.name);
      const value = handler ? "<handler>" : a.value.slice(0, 4096);
      Object.defineProperty(attributes, a.name, { value, enumerable: true, configurable: true, writable: true });
    }
    return {
      tag: e.tagName.toLowerCase(),
      role: e.getAttribute("role"),
      classes: Array.from(e.classList),
      color: cs.color,
      background_color: cs.backgroundColor,
      font_weight: cs.fontWeight,
      aria,
      attributes,
      attributes_dropped: dropped,
      attributes_cut: cut,
      text: (e.textContent || "").slice(0, 500),
    };
  };
  const r = d(el);
  // Where the element sits in the viewport now (nothing is scrolled to find it):
  // in_viewport is true when any of its box shows, rect is in viewport pixels.
  const b = el.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  r.rect = { top: Math.round(b.top), left: Math.round(b.left), width: Math.round(b.width), height: Math.round(b.height) };
  r.in_viewport = b.width > 0 && b.height > 0 && b.bottom > 0 && b.right > 0 && b.top < vh && b.left < vw;
  const anc = el.parentElement && el.parentElement.closest("[class]");
  r.ancestor = anc ? d(anc) : null;
  return r;
}

async function main() {
  const argv = process.argv.slice(2);
  const spec = readSpec(argv);
  validate(spec);
  const base = baseOf(spec);
  checkWriteStubs(spec, base);
  const token = tokenFor(base);
  const out = { ok: false, base, token: token !== null, steps: [], page_errors: [], console_errors: [], blocked: [], shots: [] };
  let shotDir = null; // this run's own, made at the first screenshot
  let browser;
  let current = null; // the step running now, for a result cut short
  let finishing = false;
  const finish = async (extra) => {
    if (finishing) return;
    finishing = true;
    Object.assign(out, extra || {});
    if (browser) await Promise.race([browser.close().catch(() => {}), new Promise((r) => setTimeout(r, 5000))]);
    emit(out, 0);
  };
  const cut = (error) => {
    if (current) out.steps.push({ i: current.i, step: current.step, ok: false, error });
    current = null;
    return finish({ ok: false, error });
  };
  onSignal = (sig) => cut("terminated (" + sig + ")");
  const runTimer = setTimeout(() => cut("the run exceeded 300 s"), RUN_MS);

  let chromium;
  try {
    ({ chromium } = await import("playwright-core"));
  } catch (e) {
    return finish({ error: "playwright-core is not installed: cd tools/ui-check && npm install --no-audit --no-fund (" + short(e.message, 200) + ")" });
  }
  try {
    // The signals are this file's (onSignal): it closes the browser and prints what it has.
    browser = await chromium.launch({ headless: true, handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false });
  } catch (e) {
    return finish({ error: "cannot start headless Chromium: " + short(e.message, 500) });
  }
  if (finishing) return browser.close().catch(() => {});
  const context = await browser.newContext({ acceptDownloads: false, permissions: [], serviceWorkers: "block" });
  if (token !== null) {
    // Before any page script, on the base origin only: dw's UI reads it at module load.
    await context.addInitScript(
      ({ key, value, origin }) => {
        try {
          if (location.origin === origin) localStorage.setItem(key, value);
        } catch {}
      },
      { key: TOKEN_KEY, value: JSON.stringify(token), origin: base },
    );
  }
  context.setDefaultTimeout(DEFAULT_MS);
  context.setDefaultNavigationTimeout(STEP_MS);
  const offOrigin = (u) => {
    try {
      const url = new URL(u);
      if (url.protocol === "ws:") url.protocol = "http:";
      if (url.protocol === "wss:") url.protocol = "https:";
      return url.origin !== base;
    } catch {
      return true;
    }
  };
  // A request the run must not send: off the origin, or a same-origin write other
  // than POST_ALLOWED (DELETE, PUT, PATCH, a destructive POST).
  const denied = (req) => {
    const u = req.url();
    if (offOrigin(u)) return true;
    const m = req.method().toUpperCase();
    if (READ_METHODS.has(m)) return false;
    if (m !== "POST") return true;
    return !POST_ALLOWED.some((re) => re.test(new URL(u).pathname));
  };
  const block = (route) => {
    const req = route.request();
    out.blocked.push(short(req.method().toUpperCase() + " " + req.url(), 300));
    return route.abort("blockedbyclient");
  };
  // The lock is the first route, so it runs last: a mock registered later falls back to it
  // for a request it must not send.
  await context.route("**/*", (route) => (denied(route.request()) ? block(route) : route.fallback()));
  await context.routeWebSocket(/.*/, (ws) => {
    if (offOrigin(ws.url())) {
      out.blocked.push(short("WEBSOCKET " + ws.url(), 300));
      return ws.close();
    }
    ws.connectToServer();
  });
  const page = await context.newPage();
  context.on("page", (p) => {
    if (p !== page) p.close().catch(() => {});
  });
  page.on("pageerror", (e) => out.page_errors.push(short(e.message || e, 500)));
  page.on("console", (m) => {
    if (m.type() === "error") out.console_errors.push(short(m.text(), 500));
  });
  page.on("download", (d) => d.cancel().catch(() => {}));
  page.on("framenavigated", (frame) => {
    const u = frame.url();
    if (frame !== page.mainFrame() || u === "about:blank" || !offOrigin(u)) return;
    out.blocked.push(short("NAVIGATE " + u, 300));
    page.goto("about:blank").catch(() => {});
  });

  const mocks = new Map(); // url_glob -> [{match, handler, hits}], mocks and stubs
  const addRoute = async (glob, entry, opts) => {
    entry.match = globMatcher(glob);
    await context.route(entry.match, entry.handler, opts || {});
    if (!mocks.has(glob)) mocks.set(glob, []);
    mocks.get(glob).push(entry);
  };
  // The request event sees every request, a mocked one included, whichever route answers it.
  const records = new Map(); // url_glob -> {match, requests, dropped}
  context.on("request", (req) => {
    const u = req.url();
    if (!records.size || offOrigin(u)) return;
    for (const r of records.values()) {
      if (!r.match(u)) continue;
      if (r.requests.length >= MAX_RECORDED) {
        r.dropped++;
        continue;
      }
      const url = new URL(u);
      r.requests.push({ method: req.method(), url: url.pathname + url.search, body: bodyOf(req), timestamp: Date.now() });
    }
  });
  // Holds an answer s.delay_ms; a SIGTERM ends the run (process.exit) whatever is pending.
  const hold = (s) => (s.delay_ms ? new Promise((r) => setTimeout(r, s.delay_ms)) : null);
  const run = async (s) => {
    switch (s.step) {
      case "goto": {
        const url = new URL(s.path, base + "/");
        if (url.origin !== base) throw new Error("refused: " + url.href + " is not on " + base);
        const resp = await page.goto(url.href, { waitUntil: "load", timeout: STEP_MS });
        const type = resp ? resp.headers()["content-type"] || "" : "text/html";
        if (!/^text\/html\s*(;|$)/i.test(type)) {
          await page.goto("about:blank").catch(() => {});
          throw new Error("refused: " + url.pathname + " is " + (type || "no content type") + ", not a text/html page; goto loads UI pages only");
        }
        return { url: page.url(), status: resp ? resp.status() : null };
      }
      case "click":
        await locate(page, s).click();
        return { clicked: true };
      case "fill":
        await locate(page, s).fill(s.value);
        return { filled: true };
      case "press":
        await page.keyboard.press(s.key);
        return { pressed: s.key };
      case "mock": {
        const entry = { hits: 0, errors: [] };
        const status = s.status !== undefined ? { status: s.status } : {};
        entry.handler = async (route) => {
          if (denied(route.request())) return route.fallback();
          entry.hits++;
          let resp;
          try {
            resp = await route.fetch({ maxRedirects: 0 });
          } catch (e) {
            entry.errors.push(short(e.message, 300));
            return route.abort("failed");
          }
          let doc;
          try {
            doc = JSON.parse(await resp.text());
          } catch (e) {
            if (s.set) entry.errors.push("the real answer is not JSON: " + short(e.message, 200));
            await hold(s);
            return route.fulfill({ response: resp, ...status }).catch(() => {});
          }
          for (const [k, v] of Object.entries(s.set || {})) setPath(doc, k, v);
          await hold(s);
          return route.fulfill({ response: resp, json: doc, ...status }).catch(() => {});
        };
        await addRoute(s.url_glob, entry, s.once ? { times: 1 } : {});
        return { url_glob: s.url_glob, set: Object.keys(s.set || {}), status: s.status ?? null, once: s.once === true, delay_ms: s.delay_ms ?? 0 };
      }
      case "stub": {
        // A write method: answers a same-origin request of exactly that method and never
        // sends it (fulfil only: no route.continue or fetch here); another method on the
        // glob, or anything off the origin, goes on to the real route and the lock. GET:
        // answers a same-origin GET or HEAD (a read: nothing changes on the server either
        // way); a write on the glob goes on.
        const method = stubMethod(s);
        const entry = { hits: 0, errors: [] };
        entry.handler = async (route) => {
          const req = route.request();
          const m = req.method().toUpperCase();
          const mine = method === "GET" ? READ_METHODS.has(m) : m === method;
          if (!mine || offOrigin(req.url())) return route.fallback();
          entry.hits++;
          await hold(s);
          return route.fulfill({ status: s.status ?? 200, json: s.json }).catch(() => {});
        };
        await addRoute(s.url_glob, entry);
        return { url_glob: s.url_glob, method, status: s.status ?? 200, delay_ms: s.delay_ms ?? 0 };
      }
      case "stream": {
        // A same-origin GET answered with an event stream that ends; never sent.
        const entry = { hits: 0, errors: [] };
        const body = sseBody(s.events);
        entry.handler = async (route) => {
          const req = route.request();
          if (!READ_METHODS.has(req.method().toUpperCase()) || denied(req)) return route.fallback();
          entry.hits++;
          await hold(s);
          return route
            .fulfill({ status: s.status ?? 200, headers: { "content-type": "text/event-stream", "cache-control": "no-cache" }, body })
            .catch(() => {});
        };
        await addRoute(s.url_glob, entry, s.once ? { times: 1 } : {});
        return { url_glob: s.url_glob, events: s.events.length, bytes: Buffer.byteLength(body), status: s.status ?? 200, once: s.once === true, delay_ms: s.delay_ms ?? 0 };
      }
      case "viewport":
        await page.setViewportSize({ width: s.width, height: s.height });
        return { width: s.width, height: s.height };
      case "abort": {
        // A network failure on a same-origin read; a write on the glob goes on.
        const entry = { hits: 0, errors: [] };
        entry.handler = (route) => {
          const req = route.request();
          if (!READ_METHODS.has(req.method().toUpperCase()) || denied(req)) return route.fallback();
          entry.hits++;
          return route.abort("failed");
        };
        await addRoute(s.url_glob, entry);
        return { url_glob: s.url_glob, aborting: true };
      }
      case "unmock": {
        const entries = mocks.get(s.url_glob) || [];
        for (const e of entries) await context.unroute(e.match, e.handler);
        mocks.delete(s.url_glob);
        return {
          url_glob: s.url_glob,
          removed: entries.length,
          hits: entries.reduce((a, e) => a + e.hits, 0),
          errors: entries.flatMap((e) => e.errors),
        };
      }
      case "record":
        if (!records.has(s.url_glob)) records.set(s.url_glob, { match: globMatcher(s.url_glob), requests: [], dropped: 0 });
        return { url_glob: s.url_glob, recording: true };
      case "recorded": {
        const r = records.get(s.url_glob);
        if (!r) throw new Error("no record step for " + s.url_glob + " ran before this one");
        return { url_glob: s.url_glob, count: r.requests.length, requests: r.requests, dropped: r.dropped };
      }
      case "wait_text":
        await page
          .getByText(matcher(s))
          .first()
          .waitFor({ state: "visible", timeout: s.timeout_ms || DEFAULT_MS });
        return { found: true };
      case "expect_text":
        // In the page, never here: a regex that backtracks forever hangs the page's
        // thread, and this process's timers (the step cap, a signal) still fire.
        return await page.evaluate(
          ({ text, src, flags, max }) => {
            const cut = (t) => (t.length > max ? t.slice(0, max) + "..." : t);
            const re = src === null ? null : new RegExp(src, flags);
            const body = document.body ? document.body.innerText : "";
            let count = 0;
            let snippet = null;
            for (const line of body.split("\n")) {
              if (re ? re.test(line) : line.includes(text)) {
                count++;
                if (snippet === null) snippet = cut(line.trim());
              }
            }
            if (!count && re) {
              const m = re.exec(body);
              if (m) {
                count = 1;
                snippet = cut(m[0]);
              }
            }
            if (!count && !re && body.includes(text)) {
              count = 1;
              snippet = cut(text);
            }
            return { found: count > 0, count, snippet };
          },
          { text: s.text ?? null, src: s.regex ?? null, flags: s.flags || "", max: 300 },
        );
      case "inspect": {
        const loc = locate(page, s);
        const matches = await loc.count();
        const first = s.nth !== undefined ? loc : loc.first();
        await first.waitFor({ state: "attached" });
        const info = await first.evaluate(describe);
        return { matches, ...info };
      }
      case "dup_ids":
        return await page.evaluate(() => {
          const seen = new Map();
          for (const e of document.querySelectorAll("[id]")) seen.set(e.id, (seen.get(e.id) || 0) + 1);
          const ids = [];
          const counts = {};
          for (const [id, n] of seen) {
            if (n < 2 || ids.length >= 200) continue;
            const key = id.slice(0, 200);
            ids.push(key);
            Object.defineProperty(counts, key, { value: n, enumerable: true, configurable: true, writable: true });
          }
          return { ids, counts };
        });
      case "window_flag": {
        // One property read of a name checked up front, never an expression; only a
        // primitive comes back.
        const r = await page.evaluate((name) => {
          const v = window[name];
          const type = v === null ? "null" : typeof v;
          if (type === "string" && v.length > 200) return { error: "a string of " + v.length + " chars (at most 200)" };
          if (!["boolean", "number", "string", "null", "undefined"].includes(type)) return { error: "a " + type + ", not a primitive" };
          return { type, value: type === "undefined" ? null : v };
        }, s.name);
        if (r.error) throw new Error("window_flag " + s.name + " is " + r.error);
        return { name: s.name, type: r.type, value: r.value };
      }
      case "screenshot": {
        // A private dir per run (mkdtemp is 0700 and new), and the file created new
        // in it: nothing another user planted in the temp dir is followed or written.
        const png = await page.screenshot({ fullPage: true, timeout: STEP_MS });
        if (!shotDir) shotDir = fs.mkdtempSync(path.join(os.tmpdir(), "dw-ui-shots-"));
        const file = path.join(shotDir, s.name + ".png");
        const { O_WRONLY, O_CREAT, O_EXCL, O_NOFOLLOW } = fs.constants;
        let fd;
        try {
          fd = fs.openSync(file, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600);
        } catch (e) {
          if (e.code === "EEXIST") throw new Error("a screenshot named " + s.name + " was already taken in this run");
          throw e;
        }
        try {
          fs.writeSync(fd, png);
        } finally {
          fs.closeSync(fd);
        }
        out.shots.push(file);
        return { path: file };
      }
      case "fetch":
        return await fetchPath(s, base, token);
    }
  };

  out.ok = true;
  for (const [i, s] of spec.steps.entries()) {
    if (finishing) return;
    current = { i, step: s.step };
    let timer;
    const cap = new Promise((_, rej) => {
      timer = setTimeout(() => rej(new Error("step took over 30 s")), STEP_MS + 1000);
    });
    try {
      const result = await Promise.race([run(s), cap]);
      out.steps.push({ i, step: s.step, ok: true, result });
    } catch (e) {
      out.steps.push({ i, step: s.step, ok: false, error: short(e.message || e) });
      out.ok = false;
      break;
    } finally {
      clearTimeout(timer);
      current = null;
    }
  }
  clearTimeout(runTimer);
  return finish();
}

// The fetch step: one GET or HEAD, or one FETCH_WRITES write, of a base-origin path from this process (never the page,
// so no mock, stub or abort sees it), redirects not followed, at most MAX_FETCH bytes read.
// The output is scrubbed of the token at emit, as everything is.
async function fetchPath(s, base, token) {
  const url = new URL(s.path, base + "/");
  if (url.origin !== base) throw new Error("refused: " + url.href + " is not on " + base);
  const why = fetchRefusal(url.pathname);
  if (why) throw new Error("refused: fetch " + short(url.pathname, 200) + " " + why);
  const method = s.method || "GET";
  const wwhy = fetchWriteRefusal(method, url.pathname);
  if (wwhy) throw new Error("refused: " + method + " " + short(url.pathname, 200) + " " + wwhy);
  const headers = token !== null ? { Authorization: "Bearer " + token } : {};
  if (s.if_match !== undefined) headers["If-Match"] = s.if_match;
  let body;
  if (method === "PUT") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(s.json);
  }
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), STEP_MS);
  try {
    let resp;
    try {
      resp = await fetch(url.href, {
        method,
        redirect: "manual",
        headers,
        body,
        signal: ctl.signal,
      });
    } catch (e) {
      if (ctl.signal.aborted) throw new Error("fetch " + url.pathname + ": no answer in 30 s");
      throw new Error("fetch " + url.pathname + " failed: " + short((e.cause && e.cause.message) || e.message, 300));
    }
    const type = resp.headers.get("content-type") || "";
    const result = { status: resp.status, content_type: short(type, 200) };
    const etag = resp.headers.get("etag");
    if (etag !== null) result.etag = short(scrub(etag), 200);
    if (resp.status >= 300 && resp.status < 400) {
      const loc = resp.headers.get("location");
      let where = null;
      if (loc !== null) {
        try {
          const to = new URL(loc, url);
          where = to.origin === base ? scrub(to.pathname + to.search) : "<off-origin>";
        } catch {
          where = "<off-origin>";
        }
      }
      result.location = where;
    }
    if (method === "HEAD" || !resp.body) {
      if (resp.body) await resp.body.cancel().catch(() => {});
      return { ...result, body: null, truncated: false, bytes: 0 };
    }
    const reader = resp.body.getReader();
    const chunks = [];
    let bytes = 0;
    let truncated = false;
    let timedOut = false;
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (bytes + value.length > MAX_FETCH) {
          chunks.push(value.subarray(0, MAX_FETCH - bytes));
          bytes = MAX_FETCH;
          truncated = true;
          break;
        }
        chunks.push(value);
        bytes += value.length;
      }
    } catch (e) {
      // A body that never ends (an event stream): what was read comes back, marked.
      if (ctl.signal.aborted && bytes > 0) {
        truncated = true;
        timedOut = true;
      } else if (ctl.signal.aborted) {
        throw new Error("fetch " + url.pathname + ": the body did not end in 30 s, nothing read");
      } else {
        throw new Error("fetch " + url.pathname + ": reading the body failed: " + short(e.message, 300));
      }
    }
    if (truncated) await reader.cancel().catch(() => {});
    // Scrubbed before anything else; a cut at the cap may end inside a token.
    let text = scrub(new TextDecoder("utf-8").decode(Buffer.concat(chunks)));
    if (truncated) text = scrubTail(text);
    Object.assign(result, { truncated, bytes });
    if (timedOut) result.timed_out = true;
    if (!truncated && JSON_TYPE.test(type)) {
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch (e) {
        return { ...result, body: text, json_error: short(e.message, 300) };
      }
      // JSON.parse is iterative but JSON.stringify recurses: a body it cannot print
      // (with room for the document around it) comes back as text.
      try {
        JSON.stringify([[[[[[[[[[parsed]]]]]]]]]]);
      } catch {
        return { ...result, body: text, json_error: "too deeply nested" };
      }
      return { ...result, body: parsed };
    }
    return { ...result, body: text };
  } finally {
    clearTimeout(timer);
  }
}

// The bearer token for base: the session's MCP config (HARNEST_MCP_CONFIG, written by the
// driver), the server entry on the base origin, its "Authorization: Bearer <token>". null
// when there is none; any problem reading it is the same as none.
function tokenFor(base) {
  const file = process.env.HARNEST_MCP_CONFIG || "";
  if (!file) return null;
  let doc;
  try {
    const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK);
    try {
      const st = fs.fstatSync(fd);
      if (!st.isFile() || st.size > MAX_CONFIG) return null;
      doc = JSON.parse(fs.readFileSync(fd, "utf8"));
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return null;
  }
  for (const srv of Object.values((doc && doc.mcpServers) || {})) {
    let origin;
    try {
      origin = new URL(srv.url).origin;
    } catch {
      continue;
    }
    const m = /^Bearer (\S+)$/.exec(String((srv.headers || {}).Authorization || ""));
    if (origin !== base || !m) continue;
    const t = m[1];
    SCRUB.push(t, JSON.stringify(t).slice(1, -1), encodeURIComponent(t));
    return t;
  }
  return null;
}

main().catch((e) => {
  if (e instanceof Exit) return;
  emit({ ok: false, error: "ui-check failed: " + short(e && e.stack ? e.stack : e) }, 0);
});
