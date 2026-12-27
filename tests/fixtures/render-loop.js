// Renders the dashboard's loop card from a state.json-shaped file: node render-loop.js dashboard/index.html <loop.json> [now]
// Prints the Now card's HTML, then the Board card's and the GPU-servers fold's. The loop object is what /api/state carries as "loop" (serve.loop_state's output).
const fs = require("fs");
const els = {};
const el = (id) => (els[id] ??= { id, innerHTML: "", textContent: "", hidden: false, value: "", className: "", checked: false,
  classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, setAttribute() {}, querySelector: () => null });
global.document = { getElementById: el, title: "", querySelectorAll: () => [], addEventListener() {} };
global.localStorage = { getItem: () => null, setItem() {} };
global.setInterval = () => {};
global.addEventListener = () => {};
global.window = global;
const page = fs.readFileSync(process.argv[2], "utf8");
const script = page.match(/<script>([\s\S]*)<\/script>/)[1].replace(/^\(async \(\) => \{\n {2}await loadFiles[\s\S]*?\n\}\)\(\);$/m, "");
const loop = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const now = +process.argv[4] || loop.heartbeat + 5;
// the page's script runs after the shared one (dashboard/ui.js), as in the browser
const ui = fs.readFileSync(require("path").join(require("path").dirname(process.argv[2]), "ui.js"), "utf8");
const fn = new Function(ui + "\n" + script + "\nreturn renderLoop;");
const renderLoop = fn();
renderLoop({ now, streams: {}, loop });
process.stdout.write(els.loop.innerHTML + els.board.innerHTML + els.servers.innerHTML);
