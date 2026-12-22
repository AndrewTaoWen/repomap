// The Flow view: one test's calls as boxes and arrows, with the values that moved along each arrow.
// Shared by the repomap page (ui.html) and the VS Code panel. Each function the test ran is a box; its column is how
// deep in the calls it ran. An arrow goes from caller to callee. Step through the calls in order: the arrow in use
// shows what was passed in and what came back. Import-time module code and nested code (genexprs, lambdas) fold away.
//
// RepomapFlow.create(elements, host) draws into four elements: {bar, box, step, steps}. With a fifth, strip, only the Test
// box stays in the bar: the strip gets the step controls, which test or run is shown, and the Function box. The host
// owns the data:
//   host.state        {tests: [[name, steps, truncated]] | null, test: name | null, run: recorded run | null}
//   host.loadTests()  fills state.tests (and may load a first run), then calls rerender
//   host.loadRun(test) sets state.test and state.run, then calls rerender
//   host.functions()  [[label, {key, tests: [test names]}]] for the Function box
//   host.rerender()   redraws the view (the page redraws its legend too)
//   host.active()     false when the Flow view is hidden, so Play stops
//   host.emptyNote    text shown when no test has a recorded call order
//   host.pickTest(test)  optional: loadRun for a test picked in the Test box
//   host.testShown()  optional, with a strip: what the Test box says, when that isn't the run shown
//   host.open(key, side)  optional: opens that function's code ("test" for the test itself), beside the current editor
//                     if side. Double-clicking a box opens its code; with host.open, boxes and lines get a right-click menu
//   host.source(key)  optional: promises {file, start, code}, a function's code as it is now, or {error}; with it the
//                     menu offers a preview
//   host.run(key, row)  optional: calls that function with other values, starting from its call at that row of the run (a
//                     box: its first call); with it the menu offers "Run with values…"
// Needs d3 on the page and the colour tokens that flow.css uses.
(function () {
  "use strict";

  const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
  // a test cut at the cap on calls kept per test: say so, with the command that keeps them all
  function cutNotice(run, test) {
    if (!run || !run.truncated) return "";
    const kept = (run.rows || []).length, all = run.steps, more = Math.ceil(all / 1000) * 1000;
    const quoted = /^[\w\/.:\-\[\]]+$/.test(test || "") ? test : `'${String(test).replaceAll("'", "'\\''")}'`;
    return `<div class="flcut" role="note"><b>Cut short:</b> this test made ${all.toLocaleString()} calls and the recording kept the first ${kept.toLocaleString()}. To keep them all, run <code>repomap flow run ${esc(quoted)} --steps ${more}</code>, or record with a larger <code>--steps</code>.</div>`;
  }
  const file = k => k.split(":")[0];
  const qual = k => k.slice(k.indexOf(":") + 1);
  const short = k => qual(k).replace(/\.<locals>\./g, "›");
  const pageKey = k => k.endsWith(":<module>") ? k.slice(0, -9) + ":<module level>" : k;
  const unitOf = k => pageKey(k.includes(".<locals>.") ? k.split(".<locals>.")[0] : k);
  const showVal = v => v ? (v.repr === null || v.repr === undefined ? `<${v.type}>` : v.repr) : "";
  const tidy = s => String(s).replace(/<([\w.]+\.)?(\w+) object at 0x[0-9a-f]+>/g, "<$2>");
  const clip = (s, n) => s.length > n ? s.slice(0, n - 1) + "…" : s;
  const reduceMotion = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  const FL_GAP = 250, FL_LABEL = 34;  // the gap between columns fits one arrow label of FL_LABEL characters
  const shortTest = t => clip((t || "").split("::").pop(), 30);
  // runs you start are named 'call::module:expression' ('repomap call') or 'run::command' ('repomap trace'); their
  // first box is what you typed
  const firstBox = t => (t || "").startsWith("call::") ? {label: "your call", sub: clip(qual(t.slice(6)), 30)}
    : (t || "").startsWith("run::") ? {label: "your command", sub: clip(t.slice(5), 30)} : {label: "the test", sub: shortTest(t)};
  const shownName = t => /^(call|run)::/.test(t || "") ? `${firstBox(t).label}, ${clip(t.startsWith("call::") ? qual(t.slice(6)) : t.slice(5), 60)}` : shortTest(t);
  const flowArgs = args => Object.entries(args || {}).filter(([name]) => name !== "self" && name !== ".0")
    .map(([name, v]) => `${name}=${tidy(showVal(v))}`).join(", ");

  // which part of the test a recorded row ran in: 'setup' (fixtures before the body), 'test' or 'cleanup' (teardown);
  // recordings made before phases were noted count every row as 'test'
  function rowPhase(run, k) {
    const callSeq = run && run.call_seq, teardownSeq = run && run.teardown_seq;
    if (callSeq !== null && callSeq !== undefined && k < callSeq) return "setup";
    if (teardownSeq !== null && teardownSeq !== undefined && k >= teardownSeq) return "cleanup";
    return "test";
  }

  function flowSteps(run) {
    // keep the calls worth following; a dropped call's children hang off its nearest kept caller. React recordings
    // add rows of other kinds: a render (kind 'render', with its count and why), an effect, and the test's actions
    // (kind 'step': 'click "Apply"'), which are headings rather than calls: the next kept call carries the action as
    // 'action', and every call after it until the next action as 'during'
    const rows = run.rows, keep = new Map(), skipped = new Set(), steps = [];
    let action = null, during = null;
    rows.forEach((r, k) => {
      if (r.kind === "step") { action = r.info || {}; during = action; skipped.add(k); return; }
      const unit = unitOf(r.function), parent = r.parent_seq === null || r.parent_seq === undefined ? null : r.parent_seq;
      const parentStep = parent === null ? null : keep.get(parent) ?? null;
      const inModule = parent !== null && keep.get(parent) === undefined && rows[parent] && skipped.has(parent) && rows[parent].kind !== "step";
      if (unit.endsWith(":<module level>") || inModule) { skipped.add(k); return; }
      if (parentStep !== null && steps[parentStep].unit === unit && !r.kind) { keep.set(k, parentStep); return; }  // nested code
      keep.set(k, steps.length);
      const step = {unit, r, parent: parentStep, row: k, phase: rowPhase(run, k)};
      if (r.kind) { step.kind = r.kind; step.info = r.info || {}; }
      if (action) { step.action = action; action = null; }
      if (during) step.during = during;
      steps.push(step);
    });
    return steps;
  }

  // a test action as the test reads: 'type "SAVE10" into "Discount code"', 'click "Apply"'
  function actionText(info) {
    const quote = text => JSON.stringify(String(text));
    if (info.text !== undefined && info.target !== undefined) return `${info.action} ${quote(info.text)} into ${quote(info.target)}`;
    if (info.target !== undefined) return `${info.action} ${quote(info.target)}`;
    return info.text !== undefined ? `${info.action} ${quote(info.text)}` : String(info.action || "step");
  }

  // what a React row adds beside its name: 'render 2: props onApply changed', 'skipped: memo, same props', 'effect'
  function kindNote(st) {
    if (!st.kind) return "";
    const info = st.info || {};
    if (st.kind === "render" && info.skipped) return `skipped: ${info.skipped}`;
    if (st.kind === "render") return `render ${info.render || 1}${info.why && info.why.length ? ": " + info.why.join("; ") : ""}`;
    return st.kind;
  }

  function flowLayout(steps, test) {
    const depth = [], nodes = new Map(), edges = new Map();
    nodes.set("test", {key: "test", col: 0, row: 0, ...firstBox(test)});
    steps.forEach((st, k) => {
      depth[k] = st.parent === null ? 1 : depth[st.parent] + 1;
      if (!nodes.has(st.unit)) nodes.set(st.unit, {key: st.unit, col: depth[k], first: k, label: short(st.unit).split(".").slice(-2).join("."), sub: file(st.unit), main: false, setup: true});
      const from = st.parent === null ? "test" : steps[st.parent].unit, id = from + ">" + st.unit;
      // the main path: calls that hand work from one file to another (route -> view -> form, store, page), plus what
      // the test calls first; a call inside the same file is a helper
      // a function counts as setup only when every call to it ran in setup or cleanup
      if (st.phase === "test") nodes.get(st.unit).setup = false;
      if (st.phase === "test" && (from === "test" || file(from) !== file(st.unit))) nodes.get(st.unit).main = true;
      if (from === st.unit) return;
      if (!edges.has(id)) edges.set(id, {id, from, to: st.unit, steps: [], setup: true});
      if (st.phase === "test") edges.get(id).setup = false;
      edges.get(id).steps.push(k);
    });
    const cols = [];
    for (const n of nodes.values()) (cols[n.col] = cols[n.col] || []).push(n);
    const CH = 7.3, GAP = FL_GAP, RH = 64, top = 18;
    let x = 16;
    cols.forEach((col = []) => {
      col.sort((a, b) => (a.first ?? -1) - (b.first ?? -1));
      const w = Math.max(120, ...col.map(n => Math.max(n.label.length, Math.min(n.sub.length, 26) * .82) * CH + 22));
      col.forEach((n, i) => { n.x = x; n.y = top + i * RH; n.w = w; n.h = 38; });
      x += w + GAP;
    });
    for (const n of nodes.values()) if (n.setup) n.main = false;
    for (const e of edges.values()) e.main = !e.setup && nodes.get(e.to).main && (e.from === "test" || (nodes.get(e.from).main && file(e.from) !== file(e.to)));
    const H = top + Math.max(...cols.map(c => (c || []).length)) * RH + 30;
    return {nodes, edges, W: x - GAP + 24, H, steps};
  }

  function edgePath(a, b) {
    if (b.x > a.x) {
      const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, m = (x1 + x2) / 2;
      return `M${x1},${y1} C${m},${y1} ${m},${y2} ${x2 - 2},${y2}`;
    }
    // a call back to a shallower column: loop underneath
    const x1 = a.x + a.w / 2, y1 = a.y + a.h, x2 = b.x + b.w / 2, y2 = b.y + b.h, low = Math.max(y1, y2) + 40;
    return `M${x1},${y1} C${x1},${low} ${x2},${low} ${x2},${y2 + 2}`;
  }

  // a value in full; a list, tuple or set of 2+ items gets one item per line, so its order is easy to compare
  function valueHtml(v) {
    const text = tidy(showVal(v)), items = splitItems(text);
    const cut = v && v.repr && v.repr.endsWith("…") ? ` <span class="note">(cut at ${v.repr.length} characters; record with a larger --repr-len to keep more)</span>` : "";
    if (items) return `<span class="note">${items.length} items</span><ol class="fitems">${items.map(item => `<li class="val">${esc(item)}</li>`).join("")}</ol>${cut}`;
    return `<span class="val">${esc(text)}</span>${cut}`;
  }
  function splitItems(text) {
    const open = text[0], close = {"[": "]", "(": ")", "{": "}"}[open];
    if (!close) return null;
    const items = [];
    let depth = 0, quote = null, start = 1;
    for (let i = 1; i < text.length; i++) {
      const ch = text[i];
      if (quote) { if (ch === "\\") i++; else if (ch === quote) quote = null; continue; }
      if (ch === "'" || ch === '"') quote = ch;
      else if ("([{".includes(ch)) depth++;
      else if (")]}".includes(ch)) { if (depth === 0) { items.push(text.slice(start, i).trim()); start = -1; break; } depth--; }
      else if (ch === "," && depth === 0) { items.push(text.slice(start, i).trim()); start = i + 1; }
    }
    if (start !== -1) items.push(text.slice(start).trim());  // the value was cut before it closed
    const kept = items.filter(Boolean);
    return kept.length >= 2 ? kept : null;
  }
  const depthOf = (steps, k) => { let d = 1; while (steps[k].parent !== null) { k = steps[k].parent; d++; } return d; };
  const callValues = st => {
    const args = Object.entries(st.r.args || {}).filter(([name]) => name !== ".0")
      .map(([name, v]) => `<div class="fv"><span class="fk">${esc(name)}</span>${valueHtml(v)}</div>`).join("");
    return `<div class="fvs"><div class="fh">went in</div>${args || '<div class="fv note">nothing</div>'}<div class="fh">${st.r.raised ? "raised" : "came back"}</div>` +
      (st.r.raised ? `<div class="fv"><span class="val err">${esc(st.r.raised)}</span></div>` : `<div class="fv">${valueHtml(st.r.ret)}</div>`) + `</div>`;
  };

  function legend() {
    return `<span><i style="background:var(--accent-soft);border:1px solid var(--muted)"></i>the test</span><span><i style="background:var(--cur-soft);border:2px solid var(--cur)"></i>this call</span>` +
      `<span><i style="border:1.5px solid var(--muted)"></i><b style="color:var(--fn)">main path</b>: hands work to another file</span><span><i style="border:1px solid var(--line)"></i>helper inside the same file</span><span><i style="background:var(--setup-soft);border:1.5px dashed var(--setup)"></i><b style="color:var(--setup)">setup</b>: fixtures that run before the test (and clean up after)</span><span><i style="border-top:2px solid var(--accent);height:0;border-radius:0"></i>called already</span><span class="mono" style="color:var(--var)">→ passed in</span><span class="mono" style="color:var(--add)">← came back</span><span class="mono" style="color:var(--un)">✕ raised</span>` +
      `<span>Each box is a function, further right means deeper in the calls. Press Play, or click a box or a line in the list</span>`;
  }

  // The list under the Test and Function boxes. The browser's own <datalist> opens in the wrong place inside a VS Code
  // panel, and hides every name but the one already in the box. Clicking a box lists everything; typing narrows it to
  // the names that contain every word typed; arrows and Enter pick, Escape puts the box back as it was.
  const combo = list => `role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="${list}" autocomplete="off" spellcheck="false"`;
  const COMBO = combo("flmenu");
  function createMenu(bars, {items, pick, id = "flmenu"}) {
    const box = document.createElement("div");
    box.id = id; box.className = "flmenu"; box.hidden = true;
    box.setAttribute("role", "listbox");
    document.body.append(box);
    let input = null, before = "", shown = [], active = -1;

    function open(target, words) {
      if (input !== target) { close(); input = target; before = target.value; }
      shown = items(input.id).filter(item => words.every(word => item.value.toLowerCase().includes(word)));
      box.innerHTML = shown.map((item, k) => `<div role="option" id="${box.id}${k}" data-k="${k}"><span>${esc(item.value)}</span><span class="note">${esc(item.note)}</span></div>`).join("") ||
        `<div class="note">nothing matches</div>`;
      box.hidden = false;
      const at = input.getBoundingClientRect(), below = innerHeight - at.bottom - 8, above = at.top - 8, up = below < 120 && above > below;
      box.style.minWidth = at.width + "px";
      box.style.maxHeight = Math.min(320, Math.max(48, up ? above : below)) + "px";
      box.style.left = Math.max(4, Math.min(at.left, innerWidth - box.offsetWidth - 4)) + "px";
      box.style.top = (up ? at.top - box.offsetHeight - 2 : at.bottom + 2) + "px";
      input.setAttribute("aria-expanded", "true");
      mark(words.length ? 0 : shown.findIndex(item => item.value === before));
    }
    function mark(k) {
      active = shown.length ? Math.min(k, shown.length - 1) : -1;
      for (const row of box.children) {
        row.classList.toggle("on", +row.dataset.k === active);
        row.setAttribute("aria-selected", String(+row.dataset.k === active));
      }
      if (active < 0) { input.removeAttribute("aria-activedescendant"); return; }
      input.setAttribute("aria-activedescendant", box.id + active);
      box.children[active].scrollIntoView({block: "nearest"});
    }
    function close() {
      if (!input) return;
      box.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      input = null;
    }
    function choose(k) {
      const {id} = input, value = shown[k].value;
      input.value = value;
      close();
      pick(id, value);
    }
    const isBox = target => target.matches && target.matches('[role="combobox"]');
    const words = text => text.toLowerCase().split(/\s+/).filter(Boolean);
    for (const bar of bars) {
    bar.addEventListener("click", e => { if (isBox(e.target) && input !== e.target) { open(e.target, []); e.target.select(); } });
    bar.addEventListener("input", e => { if (isBox(e.target)) open(e.target, words(e.target.value)); });
    bar.addEventListener("focusout", close);
    bar.addEventListener("keydown", e => {
      if (!isBox(e.target)) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!input) open(e.target, []);
        else mark(Math.max(0, active + (e.key === "ArrowDown" ? 1 : -1)));
      } else if (e.key === "Enter" && input && active >= 0) { e.preventDefault(); choose(active); }
      else if (e.key === "Escape" && input) { e.preventDefault(); input.value = before; close(); }
    });
    }
    // keep the focus in the box while the list is clicked or scrolled
    box.addEventListener("mousedown", e => e.preventDefault());
    box.addEventListener("click", e => { const row = e.target.closest("[data-k]"); if (row && input) choose(+row.dataset.k); });
    addEventListener("resize", close);
    addEventListener("scroll", e => { if (e.target !== box && e.target === document) close(); }, true);
    return {close};
  }

  // Python as HTML: strings, comments, keywords, numbers and the name being defined, in the view's own colours
  const PYTHON = /("""[\s\S]*?(?:"""|$)|\'\'\'[\s\S]*?(?:\'\'\'|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|(#[^\n]*)|\b(def|class)(\s+)(\w+)|\b(and|as|assert|async|await|break|case|continue|del|elif|else|except|False|finally|for|from|global|if|import|in|is|lambda|match|None|nonlocal|not|or|pass|raise|return|True|try|while|with|yield)\b|\b(\d[\w.]*)/g;
  function pythonHtml(code) {
    let out = "", at = 0;
    for (const m of code.matchAll(PYTHON)) {
      out += esc(code.slice(at, m.index));
      const [whole, string, comment, define, space, name, keyword] = m;
      const span = (cls, text) => `<span class="${cls}">${esc(text)}</span>`;
      out += string ? span("cs", string) : comment ? span("cc", comment) : define ? span("ck", define) + space + span("cf", name)
        : span(keyword ? "ck" : "cn", whole);
      at = m.index + whole.length;
    }
    return out + esc(code.slice(at));
  }

  // A function's code in a pop-up over the view, with line numbers. Escape, × or a click elsewhere closes it.
  function createPreview(host) {
    const box = document.createElement("div");
    box.id = "flpreview"; box.className = "flpreview"; box.hidden = true;
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", "Code preview");
    document.body.append(box);
    let asked = 0, from = null;

    async function show(key) {
      const mine = ++asked;
      from = document.activeElement;
      const source = await host.source(key).catch(error => ({error: error.message}));
      if (mine !== asked) return;  // another preview was asked for, or this one was closed
      const head = source.error ? "" : `${source.file}:${source.start}`;
      box.innerHTML = `<div class="flphead"><span class="mono">${esc(head)}</span><button data-act="open">Go to code</button><button data-act="close" aria-label="Close the preview">×</button></div>` +
        (source.error ? `<p class="note err">${esc(source.error)}</p>` : `<div class="flpcode" tabindex="0"><pre class="flpn" aria-hidden="true"></pre><pre class="flpc"></pre></div>`);
      if (!source.error) {
        box.querySelector(".flpn").textContent = source.code.split("\n").map((_, k) => source.start + k).join("\n");
        box.querySelector(".flpc").innerHTML = pythonHtml(source.code);
      }
      box.querySelector('[data-act="open"]').onclick = () => { close(); host.open(key); };
      box.querySelector('[data-act="close"]').onclick = () => close(true);
      box.hidden = false;
      (box.querySelector(".flpcode") || box.querySelector('[data-act="close"]')).focus();
    }
    function close(refocus) {
      asked++;
      if (box.hidden) return;
      box.hidden = true;
      if (refocus && from && from.isConnected) from.focus();
    }
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !box.hidden) { e.preventDefault(); close(true); } });
    document.addEventListener("mousedown", e => { if (!box.contains(e.target)) close(); });
    return {show, close};
  }

  // The right-click menu of a box or a line in the call list. options(key, row) gives [[label, action]]; none, no menu.
  function createCodeMenu(options) {
    const box = document.createElement("div");
    box.id = "flcode"; box.className = "flmenu flcode"; box.hidden = true;
    box.setAttribute("role", "menu");
    document.body.append(box);
    let from = null;

    function close(refocus) {
      if (box.hidden) return;
      box.hidden = true;
      if (refocus && from && from.isConnected) from.focus();
      from = null;
    }
    // returns false when this key has no options, so the caller can leave the event alone
    function open(key, row, x, y, focused) {
      const list = options(key, row);
      if (!list.length) { close(); return false; }
      box.innerHTML = list.map(([label], k) => `<button role="menuitem" data-k="${k}">${esc(label)}</button>`).join("");
      list.forEach(([, action], k) => { box.children[k].onclick = () => { close(true); action(); }; });
      box.hidden = false;
      box.style.left = Math.max(4, Math.min(x, innerWidth - box.offsetWidth - 4)) + "px";
      box.style.top = Math.max(4, Math.min(y, innerHeight - box.offsetHeight - 4)) + "px";
      from = focused;
      box.children[0].focus();
      return true;
    }
    box.addEventListener("keydown", e => {
      const rows = [...box.children], at = rows.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === "Tab") { e.preventDefault(); close(true); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); rows[(at + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length].focus(); }
    });
    document.addEventListener("mousedown", e => { if (!box.contains(e.target)) close(); });
    addEventListener("blur", () => close());
    addEventListener("resize", () => close());
    document.addEventListener("scroll", () => close(), true);
    return {open, close};
  }

  function create(el, host) {
    const FL = {step: 0, timer: null, cache: null, find: "", findNote: "", jumpTo: null, nodeSel: null, edgeSel: null};
    const S = host.state;

    const menu = createMenu(el.strip ? [el.bar, el.strip] : [el.bar], {
      items: id => id === "fltest" ? (S.tests || []).map(([name, k]) => ({value: name, note: `${k} call${k === 1 ? "" : "s"}`}))
        : host.functions().map(([name]) => ({value: name, note: ""})),
      pick: (id, value) => id === "fltest" ? pickTest(value) : find(value),
    });

    const codeMenu = createCodeMenu((key, row) => !host.open || (key === "test" && /^(call|run)::/.test(S.test || "")) ? [] : [
      ["Go to code", () => host.open(key)],
      ["Open code to the side", () => host.open(key, true)],
      ...(host.source ? [["Preview code", () => preview.show(key)]] : []),
      ...(host.run && key !== "test" ? [["Run with values…", () => host.run(key, row)]] : []),
    ]);
    const preview = createPreview(host);
    // the box or call-list line an event happened on
    function codeTarget(e) {
      const box = e.target.closest(".fln"), li = e.target.closest("#flsteps li, .flsteps li");
      if (box) { const {key, first} = d3.select(box).datum(); return {key, row: key === "test" ? null : FL.cache.steps[first].row, focused: box}; }
      if (li && !e.target.closest(".flfull")) { const st = FL.cache.steps[+li.dataset.k]; return {key: st.unit, row: st.row, focused: li.querySelector(".flx")}; }
      return null;
    }
    for (const area of [el.box, el.steps]) {
      area.addEventListener("contextmenu", e => {
        const at = codeTarget(e);
        if (at && codeMenu.open(at.key, at.row, e.clientX, e.clientY, at.focused)) e.preventDefault();
      });
      area.addEventListener("keydown", e => {
        if (e.key !== "ContextMenu" && !(e.key === "F10" && e.shiftKey)) return;
        const at = codeTarget(e);
        if (!at) return;
        const place = at.focused.getBoundingClientRect();
        if (codeMenu.open(at.key, at.row, place.left + 8, place.bottom, at.focused)) e.preventDefault();
      });
    }

    const inTestBox = () => (host.testShown && host.testShown()) || S.test || "";
    function pickTest(name) {
      if ((name === S.test && name === inTestBox()) || !S.tests || !S.tests.some(([test]) => test === name)) return;
      stop(); FL.findNote = ""; FL.find = ""; (host.pickTest || host.loadRun)(name);
      const box = el.bar.querySelector("#fltest");
      if (el.strip && box) box.value = inTestBox();  // a run you started is shown, but isn't a test to start from
    }

    function draw() {
      if (typeof d3 === "undefined") { el.box.innerHTML = `<p class="note" style="padding:10px">The graph library did not load.</p>`; return; }
      const note = el.strip || el.bar;
      if (!S.tests) { host.loadTests(); note.innerHTML = `<span class="note">Loading the recorded tests…</span>`; return; }
      if (!S.tests.length) {
        if (el.strip) el.bar.innerHTML = "";
        note.innerHTML = `<span class="note">${host.emptyNote || "No call order was recorded. Run <code>repomap record</code>, then <code>repomap graph update</code>."}</span>`;
        el.box.innerHTML = ""; el.step.innerHTML = ""; el.steps.innerHTML = ""; return;
      }
      if (!S.run) { note.innerHTML = `<span class="note">Loading ${esc(S.test || "")}…</span>`; return; }
      if (!FL.cache || FL.cache.test !== S.test) {
        const steps = flowSteps(S.run);
        FL.cache = {test: S.test, ...flowLayout(steps, S.test)};
        build();
        if (FL.jumpTo) { const k = steps.findIndex(st => st.unit === FL.jumpTo); if (k >= 0) FL.step = k; FL.jumpTo = null; }
      }
      menu.close();
      const {steps} = FL.cache, n = steps.length, step = Math.min(FL.step, Math.max(n - 1, 0));
      const test = `<label>Test <input id="fltest" ${COMBO} value="${esc(el.strip ? inTestBox() : S.test || "")}" aria-label="Test to follow"></label>`;
      const find = `<label>${el.strip ? "Find in flow" : "Function"} <input id="flfind" ${COMBO} placeholder="find a function" aria-label="Find a function and jump to its first call" value="${esc(FL.find || "")}"></label>`;
      const row = `<span class="row"><button id="flback" aria-label="Previous call">Back</button><button id="flplay" class="primary">${FL.timer ? "Pause" : "Play"}</button><button id="flnext" aria-label="Next call">Next</button></span>`;
      const count = `<span class="note">call ${n ? step + 1 : 0} of ${n}${S.run.truncated ? " recorded" : ""}${FL.findNote ? " · " + esc(FL.findNote) : ""}</span>`;
      const cut = cutNotice(S.run, S.test);
      if (!el.strip) el.bar.innerHTML = [test, find, row, count, cut].join("\n        ");
      else {
        // stepping doesn't touch the Test box
        const box = el.bar.querySelector("#fltest");
        if (!box) el.bar.innerHTML = test; else if (document.activeElement !== box) box.value = inTestBox();
        el.strip.innerHTML = `${row}${count}<span class="note flshown" title="${esc(S.test)}">Showing ${esc(shownName(S.test))}</span>${find}${cut}`;
      }
      style(step);
    }

    function build() {
      const {nodes, edges, W, H, steps} = FL.cache, box = el.box;
      box.innerHTML = "";
      if (!steps.length) { box.innerHTML = `<p class="note" style="padding:10px">This test called nothing in the package.</p>`; el.steps.innerHTML = ""; return; }
      const svg = d3.select(box).append("svg").attr("width", W).attr("height", H).attr("viewBox", `0 0 ${W} ${H}`)
        .attr("role", "img").attr("aria-label", "The test's calls as boxes and arrows, with the values passed along each arrow");
      svg.append("defs").append("marker").attr("id", "flah").attr("viewBox", "0 0 10 10").attr("refX", 9).attr("refY", 5)
        .attr("markerWidth", 10).attr("markerHeight", 10).attr("markerUnits", "userSpaceOnUse").attr("orient", "auto").append("path").attr("d", "M0,0L10,5L0,10z").attr("fill", "var(--muted)");
      const eg = svg.append("g").selectAll("g").data([...edges.values()]).join("g").attr("class", "fle");
      eg.append("path").attr("d", e => edgePath(nodes.get(e.from), nodes.get(e.to))).attr("marker-end", "url(#flah)");
      eg.each(function (e) {
        const p = this.querySelector("path"), mid = p.getPointAtLength(p.getTotalLength() / 2);
        e.mx = mid.x; e.my = mid.y;
      });
      eg.append("text").attr("class", "arg").attr("text-anchor", "middle").attr("x", e => e.mx).attr("y", e => e.my - 6);
      eg.append("text").attr("class", "ret").attr("text-anchor", "middle").attr("x", e => e.mx).attr("y", e => e.my + 13);
      FL.edgeSel = eg;
      const ng = svg.append("g").selectAll("g").data([...nodes.values()]).join("g").attr("class", d => "fln" + (d.key === "test" ? " test" : ""))
        .attr("transform", d => `translate(${d.x},${d.y})`).attr("tabindex", d => d.key === "test" ? null : 0)
        .on("click", (e, d) => { if (d.key !== "test") { stop(); FL.step = d.first; host.rerender(); } })
        .on("keydown", (e, d) => { if (d.key !== "test" && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); stop(); FL.step = d.first; host.rerender(); } })
        .on("dblclick", (e, d) => { if (host.open) host.open(d.key); });
      ng.append("rect").attr("width", d => d.w).attr("height", d => d.h).attr("rx", 0);
      ng.append("text").attr("x", 10).attr("y", 16).text(d => d.label);
      ng.append("text").attr("class", "sub").attr("x", 10).attr("y", 30).text(d => clip(d.sub, Math.floor((d.w - 16) / 6)));
      ng.append("title").text(d => d.key === "test" ? S.test : d.key);
      FL.nodeSel = ng;
      el.steps.innerHTML = steps.map((st, k) => {
        const indent = "&nbsp;&nbsp;".repeat(Math.min(depthOf(steps, k) - 1, 12)), args = flowArgs(st.r.args);
        const out = st.r.raised ? `<span class="x">raised ${esc(clip(st.r.raised, 140))}</span>` : `<span class="r">${esc(clip(tidy(showVal(st.r.ret)), 140))}</span>`;
        const full = `${nodes.get(st.unit).label}(${args}) → ${st.r.raised ? "raised " + st.r.raised : tidy(showVal(st.r.ret))}`;
        const heading = st.action ? `<li class="flaction" role="presentation">${esc(actionText(st.action))}</li>` : "";
        const note = kindNote(st), skippedRender = st.kind === "render" && st.info.skipped;
        const call = skippedRender ? "" : `(<span class="a">${esc(clip(args, 140))}</span>) → ${out}`;
        return `${heading}<li data-k="${k}"${st.phase !== "test" ? ` class="setup" data-phase="${st.phase}"` : ""} title="${esc(note ? `${nodes.get(st.unit).label} ${note}` : full)}"><button class="flx" data-x="${k}" aria-expanded="false" aria-label="Show the whole values of call ${k + 1}">▸</button><span class="i">${k + 1}</span><span class="ln">${indent}<span class="fn">${esc(nodes.get(st.unit).label)}</span>${note ? ` <span class="kind">${esc(clip(note, 140))}</span>` : ""}${call}</span><div class="flfull" hidden></div></li>`;
      }).join("");
    }

    function style(step) {
      if (!FL.cache) return;
      const {steps} = FL.cache;
      if (!steps.length) return;
      const cur = steps[step], seen = new Set(steps.slice(0, step + 1).map(st => st.unit));
      FL.nodeSel.attr("class", d => `fln${d.key === "test" ? " test" : ""}${d.main ? " main" : ""}${d.setup ? " setup" : ""}${d.key === cur.unit ? " cur" + (cur.r.raised ? " raised" : "") : ""}${d.key !== "test" && !seen.has(d.key) ? " future" : ""}`);
      FL.edgeSel.attr("class", e => `fle${e.main ? " main" : ""}${e.setup ? " setup" : ""}${e.steps.includes(step) ? " cur" : e.steps.some(k => k < step) ? " done" : ""}`);
      // the arrow in use carries what went in and what came back; the list below has every call's values
      FL.edgeSel.each(function (e) {
        const r = e.steps.includes(step) ? cur.r : null;
        d3.select(this).select("text.arg").text(r ? "→ " + clip(flowArgs(r.args) || "(nothing)", FL_LABEL) : "");
        d3.select(this).select("text.ret").attr("class", r && r.raised ? "ret err" : "ret")
          .text(!r ? "" : r.raised ? "✕ " + clip(r.raised.split(":")[0], FL_LABEL) : "← " + clip(tidy(showVal(r.ret)), FL_LABEL));
      });
      FL.edgeSel.filter(e => e.steps.includes(step)).raise();
      const node = FL.cache.nodes.get(cur.unit), box = el.box;
      if (node.x + node.w > box.scrollLeft + box.clientWidth - 20 || node.x < box.scrollLeft)
        box.scrollTo({left: Math.max(0, node.x - box.clientWidth / 2 + node.w / 2), behavior: reduceMotion ? "auto" : "smooth"});
      const caller = cur.parent === null ? FL.cache.nodes.get("test").label : FL.cache.nodes.get(steps[cur.parent].unit).label;
      const args = Object.entries(cur.r.args || {}).filter(([name]) => name !== ".0")
        .map(([name, v]) => `<div class="fv"><span class="fk">${esc(name)}</span>${valueHtml(v)}</div>`).join("");
      // React rows: a render's props went in and it rendered what came back; its state and why are listed too
      const isRender = cur.kind === "render", note = kindNote(cur);
      const state = isRender && cur.info.state ? cur.info.state.map((v, i) => `<div class="fv"><span class="fk">state ${i + 1}</span>${valueHtml(v)}</div>`).join("") : "";
      const values = isRender && cur.info.skipped ? "" : `<div class="fvs"><div class="fh">${isRender ? "props" : "went in"}</div>${args || '<div class="fv note">nothing</div>'}
        ${state ? `<div class="fh">state</div>${state}` : ""}
        <div class="fh">${cur.r.raised ? "raised" : isRender ? "rendered" : "came back"}</div>${cur.r.raised ? `<div class="fv"><span class="val err">${esc(cur.r.raised)}</span></div>` : `<div class="fv">${valueHtml(cur.r.ret)}</div>`}</div>`;
      el.step.innerHTML = `${cur.during ? `<div class="note">during <b>${esc(actionText(cur.during))}</b></div>` : ""}<div class="call">${esc(caller)} → <b>${esc(FL.cache.nodes.get(cur.unit).label)}</b>${note ? ` <span class="kind">${esc(note)}</span>` : ""}</div>
        ${values}
        <div class="note mono">${esc(cur.unit)}</div>`;
      for (const li of el.steps.children) li.classList.toggle("on", +li.dataset.k === step);
      const on = el.steps.querySelector("li.on");
      if (on) { const list = el.steps; if (on.offsetTop < list.scrollTop || on.offsetTop > list.scrollTop + list.clientHeight - 24) list.scrollTop = on.offsetTop - list.clientHeight / 2; }
    }

    // jump to a function's first call: in this test if it runs here, otherwise in the shortest recorded test that runs it
    async function find(name) {
      const hit = host.functions().find(([label]) => label === name);
      if (!hit) return;
      const key = hit[1].key;
      FL.find = name; stop();
      const here = FL.cache ? FL.cache.steps.findIndex(st => st.unit === key) : -1;
      if (here >= 0) { FL.step = here; FL.findNote = ""; host.rerender(); return; }
      const counts = new Map((S.tests || []).map(([test, count]) => [test, count]));
      const tests = hit[1].tests.filter(test => counts.get(test) > 0).sort((a, b) => counts.get(a) - counts.get(b));
      if (!tests.length) { FL.findNote = `no recorded test calls ${name}`; host.rerender(); return; }
      FL.findNote = `${name} isn't called in ${shortTest(S.test)}, so this is the shortest test that calls it`;
      FL.jumpTo = key;
      await host.loadRun(tests[0]);
    }

    function stop() { if (FL.timer) { clearInterval(FL.timer); FL.timer = null; } }
    function by(n) { const k = FL.cache ? FL.cache.steps.length : 0; FL.step = Math.max(0, Math.min(k - 1, FL.step + n)); host.rerender(); }
    // a new test was loaded: start again from its first call
    function reset() { FL.step = 0; FL.cache = null; }

    for (const bar of el.strip ? [el.bar, el.strip] : [el.bar]) {
    bar.addEventListener("click", e => {
      const id = e.target.id;
      if (id === "flback") { stop(); by(-1); }
      else if (id === "flnext") { stop(); by(1); }
      else if (id === "flplay") {
        if (FL.timer) { stop(); host.rerender(); return; }
        if (FL.cache && FL.step >= FL.cache.steps.length - 1) FL.step = 0;
        FL.timer = setInterval(() => { if (!FL.cache || FL.step >= FL.cache.steps.length - 1 || !host.active()) { stop(); host.rerender(); } else by(1); }, 900);
        host.rerender();
      }
    });
    bar.addEventListener("change", e => {
      // the bar is redrawn on every step, and dropping a focused box fires 'change' again: act only on a new value
      if (e.target.id === "fltest") pickTest(e.target.value);
      if (e.target.id === "flfind" && e.target.value.trim() !== FL.find) find(e.target.value.trim());
    });
    }
    // the ▸ on a line opens it to show every value of that call in full; ▾ closes it again
    el.steps.addEventListener("click", e => {
      const toggle = e.target.closest(".flx");
      if (toggle) { expand(toggle.closest("li"), toggle.getAttribute("aria-expanded") !== "true"); return; }
      if (e.target.closest(".flfull")) return;
      const li = e.target.closest("li"); if (li && li.dataset.k !== undefined) { stop(); FL.step = +li.dataset.k; host.rerender(); }
    });
    function expand(li, open) {
      const st = FL.cache.steps[+li.dataset.k], box = li.querySelector(".flfull"), toggle = li.querySelector(".flx");
      if (open && !box.innerHTML) box.innerHTML = callValues(st);
      box.hidden = !open; li.classList.toggle("open", open);
      toggle.setAttribute("aria-expanded", String(open)); toggle.textContent = open ? "▾" : "▸";
    }

    return {draw, stop, find, reset, legend,
      // jump to a function's first call in the loaded test, or to the given step
      goTo(target) { stop(); if (typeof target === "number") FL.step = target; else if (FL.cache) { const k = FL.cache.steps.findIndex(st => st.unit === target); if (k >= 0) FL.step = k; } else FL.jumpTo = target; host.rerender(); },
      get step() { return FL.step; },
      // the function of the call shown now, or null before a test is drawn
      get current() { return FL.cache && FL.cache.steps.length ? FL.cache.steps[Math.min(FL.step, FL.cache.steps.length - 1)].unit : null; }};
  }

  window.RepomapFlow = {create, legend, cutNotice, flowSteps, flowLayout, splitItems, valueHtml, actionText, kindNote,
    util: {esc, file, qual, short, pageKey, unitOf, showVal, tidy, clip, reduceMotion, combo, createMenu, shortTest}};
})();
