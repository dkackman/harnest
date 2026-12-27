// The dashboard's shared script (dashboard/ui.js), loaded before each page's own:
// the helpers both pages use, and the header they share (status dot and sentence,
// the drivers, the clock). A classic script, so its names are the page script's
// globals; it touches the page only when a page calls it, so a test can run a
// page's script under a stub document (tests/fixtures/render-*.js).
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const LS = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
             set(k, v) { try { localStorage.setItem(k, v); } catch {} } };

// 42s, 3m 5s, 2h 14m
function ago(sec) {
  if (sec == null || isNaN(sec)) return "–";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return sec + "s";
  if (sec < 3600) return Math.floor(sec / 60) + "m " + (sec % 60) + "s";
  return Math.floor(sec / 3600) + "h " + Math.floor(sec % 3600 / 60) + "m";
}
const dur = (sec) => sec == null ? "–" : ago(sec);
const pct = (n, d) => d ? Math.round(100 * n / d) : 0;
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour12: false });

// A redraw replaces a panel's tables: keep where each was scrolled to
function keepScroll(el, draw, sel = ".scroll, .prog ul, .evlist") {
  const tops = [...el.querySelectorAll(sel)].map((x) => x.scrollTop);
  draw();
  el.querySelectorAll(sel).forEach((x, n) => { if (tops[n]) x.scrollTop = tops[n]; });
}

// A redraw also replaces the control the keyboard is on: put focus back on its successor
// (the same button or link by what it points at, and by place among equals)
function keepFocus(draw) {
  const key = (x) => [x.tagName, x.id, x.dataset.tag, x.dataset.tab, x.dataset.series, x.getAttribute("href")].join("|");
  const was = document.activeElement;
  if (!was || was === document.body || !was.dataset) return draw();
  const k = key(was), same = () => [...document.querySelectorAll(was.tagName)].filter((x) => key(x) === k);
  const n = same().indexOf(was);
  draw();
  if (was.isConnected) return;
  const now = same(), next = now[n] || now[0];
  if (next) next.focus({ preventScroll: true });
}

const UI = {
  // the header's dot and sentence: cls is "" (idle), ok, warn or bad
  status(cls, text) {
    $("hdot").className = "dot " + (cls || "");
    $("hsummary").textContent = text;
    $("hsummary").title = text;
  },
  stamp(now) { $("stamp").textContent = clock(now); },
  // the drivers running on this Mac, one chip each (details in the tooltip), and any stop flag
  drivers(st) {
    const el = $("drivers"), d = st.drivers || [];
    if (!el) return;
    const dname = (x) => String(x.name || `run-${x.driver}.sh`).replace(/^harness\.drivers\./, "");
    el.innerHTML = (d.length ? d.map((x) =>
      `<span class="chip" title="${esc(`${x.name || `run-${x.driver}.sh`} ${x.args}`.trim())} · pid ${esc(x.pid)}${x.local ? " · mac" : ""}${x.parent ? ` · under ${esc(x.parent)}` : ""} · up ${esc(x.elapsed)}"><span class="dot ok"></span><b>${esc(dname(x))}</b>
       ${x.args ? `<span class="muted">${esc(x.args)}</span>` : ""}</span>`).join("")
      + (st.claude_sessions != null ? `<span class="chip" title="claude -p sessions running on this Mac"><span class="muted">claude -p</span> <b>${st.claude_sessions}</b></span>` : "")
      : '<span class="chip muted">no drivers running</span>')
      + (st.stop_flags || []).map((f) => `<span class="chip warn">⚑ logs/${esc(f)}</span>`).join("");
  },
  // <details> folds that remember being open (a fold's id is unique across the pages)
  folds(ids) {
    for (const id of ids) {
      const el = $(id);
      el.open = LS.get(id, "") === "1";
      el.addEventListener("toggle", () => LS.set(id, el.open ? "1" : ""));
    }
  },
};
