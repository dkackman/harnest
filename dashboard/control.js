// The controls card (dashboard/control.py): start and stop the loop and a
// regression fleet run. Shown only to a viewer on this machine whose browser
// opened the unlock link (else a "locked" hint); the server
// refuses everyone else whatever this script does. Built once, then only its
// status and buttons update, so a half-filled form survives the polls.
// Every server-sent string goes in through textContent.
(() => {
  const host = document.getElementById("control");
  if (!host) return;
  // inside a fold (the main page) the fold's summary carries the title and the states
  const fold = host.closest("details"), sum = fold && fold.querySelector(".csum");
  const css = document.createElement("style");
  css.textContent = `
#control .cgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr)); gap: 14px; }
#control fieldset { border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px 10px; margin: 0; min-width: 0; }
#control legend { font-weight: 650; padding: 0 4px; }
#control .crow { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; margin: 6px 0; }
#control .crow > .k { color: var(--muted); min-width: 52px; }
#control label { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; }
#control input[type=text] { flex: 1; min-width: 160px; font: 12px var(--mono); padding: 3px 6px;
  border: 1px solid var(--rule); border-radius: 5px; background: var(--sunk); color: var(--ink); }
#control select { font: inherit; padding: 2px 4px; border: 1px solid var(--rule); border-radius: 5px; background: var(--sunk); color: var(--ink); }
#control button { font: inherit; padding: 3px 12px; border-radius: 6px; border: 1px solid var(--rule); background: var(--panel); color: var(--ink); cursor: pointer; }
#control button.go { border-color: var(--accent); color: var(--accent-ink); }
#control button.stop { border-color: var(--bad); color: var(--bad-ink); }
#control button:disabled { opacity: .45; cursor: default; }
#control .cstate { font-size: 12px; color: var(--muted); font-weight: 400; }
#control .cstate.on { color: var(--ok-ink); }
#control pre.cmsg { white-space: pre-wrap; margin: 10px 0 0; font: 12px var(--mono); padding: 6px 8px; border-radius: 6px; background: var(--sunk); max-height: 160px; overflow: auto; }
#control pre.cmsg.bad { color: var(--bad-ink); }
#control pre.cmsg:empty { display: none; }`;
  document.head.appendChild(css);

  let opts = null, token = "", busy = false;
  const el = (tag, attrs = {}, kids = []) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (k === "text") e.textContent = v; else e.setAttribute(k, v);
    for (const k of kids) e.append(k);
    return e;
  };
  const checks = (name, names) => names.map((n) => {
    const box = el("input", { type: "checkbox", name, value: n });
    box.checked = true;
    return el("label", {}, [box, n]);
  });
  const picked = (name) => {
    const boxes = [...host.querySelectorAll(`input[name="${name}"]`)];
    const on = boxes.filter((b) => b.checked).map((b) => b.value);
    if (!on.length) return null;
    return on.length === boxes.length ? [] : on; // all of them: the driver's default
  };
  const flag = (id) => host.querySelector("#" + id).checked;

  function build() {
    const loopFs = el("fieldset", {}, [
      el("legend", {}, ["Loop ", el("span", { class: "cstate", id: "c-loop-state" })]),
      el("div", { class: "crow" }, [el("span", { class: "k", text: "servers" }), ...checks("c-loop-srv", opts.loop_servers)]),
      el("div", { class: "crow" }, [el("label", { title: "exit once only deferred issues are left (DRAIN=1)" },
        [el("input", { type: "checkbox", id: "c-drain" }), "drain"])]),
      el("div", { class: "crow" }, [
        el("button", { type: "button", class: "go", id: "c-loop-start", text: "Start" }),
        el("button", { type: "button", class: "stop", id: "c-loop-stop", title: "running sessions finish first", text: "Stop" }),
        el("button", { type: "button", class: "stop", id: "c-loop-kill", title: "kill -TERM: sessions stop where they are", text: "Stop now" }),
      ]),
    ]);
    const lv = el("select", { id: "c-level" }, opts.levels.map((l) => el("option", { value: l, text: l })));
    const regFs = el("fieldset", {}, [
      el("legend", {}, ["Regression fleet ", el("span", { class: "cstate", id: "c-reg-state" })]),
      el("div", { class: "crow" }, [el("span", { class: "k", text: "level" }), lv,
        el("label", { title: "an over-budget level runs the slice that fits, least recently run first" },
          [el("input", { type: "checkbox", id: "c-rotate" }), "rotate"])]),
      el("div", { class: "crow" }, [el("span", { class: "k", text: "servers" }), ...checks("c-reg-srv", opts.fleet_servers)]),
      el("div", { class: "crow" }, [el("span", { class: "k", text: "cases" }),
        el("input", { type: "text", id: "c-cases", placeholder: "optional: C-F1538 SE-F085 …", spellcheck: "false", autocomplete: "off" })]),
      el("div", { class: "crow" }, [
        el("button", { type: "button", class: "go", id: "c-reg-start", text: "Start" }),
        el("button", { type: "button", class: "stop", id: "c-reg-stop", text: "Stop" }),
      ]),
    ]);
    const note = "this machine, unlocked browsers only · each action is logged to logs/dashboard-control.log";
    host.replaceChildren(
      fold ? el("p", { class: "cstate", style: "margin:0 0 10px", text: note })
        : el("h2", {}, ["Controls ", el("span", { class: "cstate", text: note })]),
      el("div", { class: "cgrid" }, [loopFs, regFs]),
      el("pre", { class: "cmsg", id: "c-msg", "aria-live": "polite" }),
    );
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
    const ls = host.querySelector("#c-loop-state"), rs = host.querySelector("#c-reg-state");
    ls.textContent = loopOn ? `running · pid ${opts.loop.join(", ")}` : "stopped";
    ls.className = "cstate" + (loopOn ? " on" : "");
    rs.textContent = regOn ? `running · pid ${opts.regression.join(", ")}` : "not running";
    rs.className = "cstate" + (regOn ? " on" : "");
    if (sum) sum.textContent = `loop ${loopOn ? "running" : "stopped"} · regression ${regOn ? "running" : "not running"}`;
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
        // on this machine without the unlock cookie: say how to unlock; anyone else sees nothing
        host.hidden = fold ? false : !o.locked;
        if (fold) fold.hidden = !o.locked;
        if (o.locked) {
          host.replaceChildren(el("p", { class: "cstate", style: "margin:0", text: "locked: " + o.why }));
          if (sum) sum.textContent = "locked";
        }
        return;
      }
      const first = !opts;
      opts = o; token = o.token;
      if (first) build();
      host.hidden = false;
      if (fold) fold.hidden = false;
      paint();
    } catch {
      /* the page's own polls report a dashboard that is down */
    }
  }
  poll();
  setInterval(poll, 5000);
})();
