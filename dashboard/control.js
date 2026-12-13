// The controls (dashboard/control.py): start and stop the loop and a regression
// fleet run. Every page has the same "Controls" button in its header; it opens
// one panel (#control) beside it, the same on every page and reachable from
// anywhere on it. The button shows only to a viewer on this machine: unlocked,
// it opens the controls; without the unlock link's cookie it opens a "locked"
// hint. Anyone else sees nothing, and the server refuses them whatever this
// script does. The panel is built once, then only its states and buttons
// update, so a half-filled form survives the polls and a close.
// Every server-sent string goes in through textContent.
(() => {
  const host = document.getElementById("control"), toggle = document.getElementById("control-toggle");
  if (!host || !toggle) return;

  let opts = null, token = "", busy = false, mode = "";
  host.tabIndex = -1;
  const el = (tag, attrs = {}, kids = []) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (k === "text") e.textContent = v; else e.setAttribute(k, v);
    for (const k of kids) e.append(k);
    return e;
  };
  const check = (attrs, text, title) => {
    const box = el("input", { type: "checkbox", ...attrs });
    return el("label", { class: "check", ...(title ? { title } : {}) }, [box, text]);
  };
  const checks = (name, names) => names.map((n) => {
    const l = check({ name, value: n }, n);
    l.firstChild.checked = true;
    return l;
  });
  const picked = (name) => {
    const boxes = [...host.querySelectorAll(`input[name="${name}"]`)];
    const on = boxes.filter((b) => b.checked).map((b) => b.value);
    if (!on.length) return null;
    return on.length === boxes.length ? [] : on; // all of them: the driver's default
  };
  const flag = (id) => host.querySelector("#" + id).checked;
  const row = (k, kids) => [el("span", { class: "k", text: k }), el("div", { class: "v" }, kids)];
  const btn = (cls, id, text, title) => el("button", { type: "button", class: "btn " + cls, id, text, ...(title ? { title } : {}) });

  // ---- open and close: the button, Escape, a click outside ----
  function show(open) {
    host.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) host.focus({ preventScroll: true }); // the panel, not a button: Enter must not start anything
  }
  toggle.addEventListener("click", () => show(host.hidden));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !host.hidden) { show(false); toggle.focus(); }
  });
  document.addEventListener("mousedown", (e) => {
    if (!host.hidden && !host.contains(e.target) && !toggle.contains(e.target)) show(false);
  });

  function head(note) {
    return el("div", { class: "card-h" }, [
      "Controls", el("span", { class: "meta", text: note }),
      el("button", { type: "button", class: "btn ghost end", title: "close (Esc)", "aria-label": "close", text: "✕" }),
    ]);
  }

  function build() {
    const loopFs = el("fieldset", {}, [
      el("legend", {}, ["Loop", el("span", { class: "badge", id: "c-loop-state" })]),
      el("div", { class: "cform" }, [
        ...row("servers", checks("c-loop-srv", opts.loop_servers)),
        ...row("options", [check({ id: "c-drain" }, "drain", "exit once only deferred issues are left (DRAIN=1)")]),
      ]),
      el("div", { class: "cacts" }, [
        btn("go", "c-loop-start", "Start"),
        btn("stop", "c-loop-stop", "Stop", "no new sessions; running ones finish first"),
        btn("stop", "c-loop-kill", "Stop now", "kill -TERM: sessions stop where they are"),
      ]),
    ]);
    const lv = el("select", { id: "c-level", class: "field" }, opts.levels.map((l) => el("option", { value: l, text: l })));
    const regFs = el("fieldset", {}, [
      el("legend", {}, ["Regression fleet", el("span", { class: "badge", id: "c-reg-state" })]),
      el("div", { class: "cform" }, [
        ...row("level", [lv, check({ id: "c-rotate" }, "rotate", "an over-budget level runs the slice that fits, least recently run first")]),
        ...row("servers", checks("c-reg-srv", opts.fleet_servers)),
        ...row("cases", [el("input", { type: "text", class: "field", id: "c-cases", placeholder: "optional: C-F1538 SE-F085 …",
          spellcheck: "false", autocomplete: "off" })]),
      ]),
      el("div", { class: "cacts" }, [
        btn("go", "c-reg-start", "Start", "spends GPU time and tokens"),
        btn("stop", "c-reg-stop", "Stop", "kill -TERM: its sessions stop where they are"),
      ]),
    ]);
    host.replaceChildren(
      head("this Mac, unlocked browsers only · each action is logged to logs/dashboard-control.log"),
      el("div", { class: "cgrid" }, [loopFs, regFs]),
      el("pre", { class: "cmsg", id: "c-msg", "aria-live": "polite" }),
    );
    host.querySelector(".card-h .btn").onclick = () => { show(false); toggle.focus(); };
    host.querySelector("#c-loop-start").onclick = () => {
      const servers = picked("c-loop-srv");
      if (!servers) return say("pick at least one server", true);
      send({ action: "loop.start", servers, drain: flag("c-drain") }, "Start the loop?");
    };
    host.querySelector("#c-loop-stop").onclick = () => send({ action: "loop.stop", now: false },
      "Stop the loop once its running sessions finish?");
    host.querySelector("#c-loop-kill").onclick = () => send({ action: "loop.stop", now: true },
      "Stop the loop NOW? Running sessions are killed where they are.");
    host.querySelector("#c-reg-start").onclick = () => {
      const body = { action: "regression.start", level: lv.value, servers: picked("c-reg-srv"), rotate: flag("c-rotate"),
        cases: host.querySelector("#c-cases").value.trim() };
      if (!body.servers) return say("pick at least one server", true);
      send(body, `Start a ${body.level} regression run${body.cases ? " of " + body.cases.split(/[\s,]+/).length + " case(s)" : ""}? It spends GPU time and tokens.`);
    };
    host.querySelector("#c-reg-stop").onclick = () => send({ action: "regression.stop" },
      "Stop the regression run? Its running sessions are stopped where they are.");
  }

  function paint() {
    const loopOn = opts.loop.length > 0, regOn = opts.regression.length > 0;
    const state = (id, on, pids, off) => {
      const s = host.querySelector("#" + id);
      s.textContent = on ? `running · pid ${pids.join(", ")}` : off;
      s.className = "badge" + (on ? " ok" : "");
    };
    state("c-loop-state", loopOn, opts.loop, "stopped");
    state("c-reg-state", regOn, opts.regression, "not running");
    toggle.title = `loop ${loopOn ? "running" : "stopped"} · regression ${regOn ? "running" : "not running"}`;
    const set = (id, off) => { host.querySelector("#" + id).disabled = busy || off; };
    set("c-loop-start", loopOn); set("c-loop-stop", !loopOn); set("c-loop-kill", !loopOn);
    set("c-reg-start", regOn); set("c-reg-stop", !regOn);
  }

  function say(text, bad) {
    const m = host.querySelector("#c-msg");
    if (!m) return;
    m.textContent = text || "";
    m.className = "cmsg" + (bad ? " bad" : "");
  }

  async function send(body, question) {
    if (busy || !confirm(question)) return;
    busy = true; paint(); say("working…");
    try {
      const r = await fetch("/api/control", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Harnest-Control": token },
        body: JSON.stringify(body),
      });
      const res = await r.json().catch(() => ({ ok: false, message: `HTTP ${r.status}` }));
      say(res.message, !r.ok || !res.ok);
    } catch (e) {
      say("the dashboard did not answer: " + e, true);
    } finally {
      busy = false;
      await poll();
    }
  }

  async function poll() {
    try {
      const r = await fetch("/api/control", { credentials: "same-origin" });
      const o = await r.json();
      if (!o.enabled) {
        opts = null;
        // on this machine without the unlock cookie: the button opens how to unlock; anyone else sees nothing
        toggle.hidden = !o.locked;
        if (!o.locked) { show(false); mode = ""; return; }
        toggle.textContent = "🔒 Controls";
        toggle.title = "locked: " + o.why;
        if (mode !== "locked") {
          host.replaceChildren(head("locked"), el("p", { class: "locked", text: "Locked: " + o.why + ", in this browser." }));
          host.querySelector(".card-h .btn").onclick = () => { show(false); toggle.focus(); };
          mode = "locked";
        }
        return;
      }
      const first = mode !== "open";
      opts = o; token = o.token;
      if (first) { build(); mode = "open"; }
      toggle.hidden = false;
      toggle.textContent = "Controls";
      paint();
    } catch {
      /* the page's own polls report a dashboard that is down */
    }
  }
  poll();
  setInterval(poll, 5000);
})();
