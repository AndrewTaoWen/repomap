// Open the map page in a headless browser, switch to a Graph view, and report what was drawn and any errors.
// Usage: node page_check.js URL VIEW [FUNCTION_KEY]
//   overview       cells and landmarks drawn
//   neighborhood   after clicking FUNCTION_KEY: how many cells are lit as callers and callees, and the links drawn
//   coupling       cell positions under the folder layout and under the coupling layout
//   replay TEST N  replay TEST, press Next N times: the current call's text, the lit cell and the tree
//   flow TEST N    the view a fresh page opens on; then follow TEST in the Flow view, press Next N times: the
//                  boxes and arrows, the current box, the values on its arrow and the list of calls
//   flowlist WORDS  open the Test box's list, narrow it to WORDS, leave with Escape, then open it and pick the first
//                  match with Enter: what was listed and where, and the test shown after each
//   flowmenu TEST  right-click a box and a line of TEST with a host that can open code: the options, where they ask
//                  to go, that Escape and the keyboard work, and the code preview
//   flowstrip TEST  follow TEST with the step controls in a strip of their own, as in the VS Code panel
//   shown          pick the Map view, then each Graph view in turn: which of the page's view areas can be seen
//   flowfind TEST FUNCTION   follow TEST, find FUNCTION by name, then open its line in the list: where it landed,
//                  the note, and the whole values shown in the panel and in the opened line
const {chromium} = require("playwright");
(async () => {
  const [url, view, key] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({viewport: {width: 1300, height: 900}});
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(url);
  if (view === "flowmenu") {
    // the browser page can't open an editor: give its Flow view a host that notes what it is asked to open
    await page.addInitScript(() => {
      let real;
      window.asked = [];
      window.ran = [];
      Object.defineProperty(window, "RepomapFlow", {get: () => real, set: v => {
        const create = v.create;
        v.create = (el, host) => create(el, Object.assign(Object.create(host), {
          run: (key, row) => window.ran.push([key, row]),
          open: (key, side) => window.asked.push([key, Boolean(side)]),
          source: async key => key === "test" ? {error: "Couldn't find its code."}
            : {file: "src/app.py", start: 9, code: 'def f(x):\n    """a <b> doc"""\n    return "#no", 12  # yes'}}));
        real = v;
      }});
    });
    await page.reload();
    await page.waitForSelector("#fltest", {timeout: 20000});
    await page.fill("#fltest", key);
    await page.dispatchEvent("#fltest", "change");
    await page.waitForFunction(k => document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, key);
    const closed = () => page.$eval("#flcode", e => e.hidden);
    const options = () => page.$$eval("#flcode button", els => els.map(e => e.textContent));
    const box = ".fln:not(.test)";
    const report = {errors, box: await page.$eval(box + " title", e => e.textContent)};
    await page.click(box, {button: "right"});
    report.options = await options();
    await page.keyboard.press("Escape");
    report.escaped = await closed();
    await page.click(box, {button: "right"});
    await page.click("#flcode button:nth-child(1)");
    await page.click("#flsteps li", {button: "right"});
    await page.click("#flcode button:nth-child(2)");
    await page.focus(box);
    await page.keyboard.press("Shift+F10");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await page.click(".fln.test", {button: "right"});
    report.testOptions = await options();
    await page.click("#flcode button:nth-child(1)");
    await page.click(box, {button: "right"});
    await page.click("#flcode button:nth-child(4)");
    await page.click("#flsteps li:nth-child(3)", {button: "right"});
    await page.click("#flcode button:nth-child(4)");
    report.ran = await page.evaluate(() => window.ran);
    report.asked = await page.evaluate(() => window.asked);
    report.closed = await closed();
    await page.click(box, {button: "right"});
    await page.click("#flcode button:nth-child(3)");
    await page.waitForSelector("#flpreview .flpc");
    report.preview = await page.evaluate(() => ({head: document.querySelector("#flpreview .mono").textContent,
      numbers: document.querySelector(".flpn").textContent, code: document.querySelector(".flpc").textContent,
      parts: [...document.querySelectorAll(".flpc span")].map(e => [e.className, e.textContent])}));
    await page.keyboard.press("Escape");
    report.previewEscaped = await page.$eval("#flpreview", e => e.hidden);
    await page.click(".fln.test", {button: "right"});
    await page.click("#flcode button:nth-child(3)");
    await page.waitForSelector("#flpreview:not([hidden])");
    report.previewError = await page.$eval("#flpreview .err", e => e.textContent);
    await page.mouse.click(5, 5);
    report.previewAway = await page.$eval("#flpreview", e => e.hidden);
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  if (view === "flowstrip") {
    // the browser page has no strip: give its Flow view one, as the VS Code panel does
    await page.addInitScript(() => {
      let real;
      Object.defineProperty(window, "RepomapFlow", {get: () => real, set: v => {
        const create = v.create;
        v.create = (el, host) => {
          const strip = document.createElement("div");
          strip.id = "flstrip";
          el.bar.after(strip);
          return create({...el, strip}, host);
        };
        real = v;
      }});
    });
    await page.reload();
    await page.waitForSelector("#fltest", {timeout: 20000});
    await page.fill("#fltest", key);
    await page.dispatchEvent("#fltest", "change");
    await page.waitForFunction(k => document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, key);
    const note = () => page.$eval("#flstrip .note", e => e.textContent);
    const report = {errors, bar: await page.$$eval("#flbar input, #flbar button", els => els.map(e => e.id)),
      strip: await page.$$eval("#flstrip input, #flstrip button", els => els.map(e => e.id)),
      shown: await page.$eval(".flshown", e => e.textContent), first: await note()};
    await page.evaluate(() => { window.testBox = document.querySelector("#fltest"); });
    await page.click("#flnext");
    await page.click("#flnext");
    await page.click("#flback");
    report.moved = await note();
    report.sameBox = await page.evaluate(() => window.testBox === document.querySelector("#fltest"));
    await page.click("#flplay");
    report.playing = await page.$eval("#flplay", e => e.textContent);
    await page.click("#flplay");
    await page.click("#flfind");
    await page.keyboard.type("read_task_form");
    await page.keyboard.press("Enter");
    report.found = await page.$$eval(".fln.cur title", els => els.map(e => e.textContent));
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  if (view === "flowlist") {
    await page.waitForSelector(".fln title", {state: "attached", timeout: 20000});
    const rows = () => page.$$eval("#flmenu [data-k] span:first-child", els => els.map(e => e.textContent));
    const value = () => page.$eval("#fltest", e => e.value);
    const closed = () => page.$eval("#flmenu", e => e.hidden);
    const report = {errors, before: await value()};
    await page.click("#fltest");
    report.all = await rows();
    report.under = await page.evaluate(() => {
      const list = document.querySelector("#flmenu").getBoundingClientRect(), box = document.querySelector("#fltest").getBoundingClientRect();
      return [Math.round(list.left - box.left), Math.round(list.top - box.bottom)];
    });
    await page.keyboard.type(key);
    report.matching = await rows();
    await page.keyboard.press("Escape");
    report.escaped = [await value(), await closed()];
    await page.click("#fltest");
    await page.keyboard.type(key);
    await page.keyboard.press("Enter");
    await page.waitForFunction(k => document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, report.matching[0]);
    report.picked = [await value(), await closed()];
    await page.click("#fltest");
    await page.click(`#flmenu [data-k="${report.all.indexOf(report.before)}"]`);
    await page.waitForFunction(k => document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, report.before);
    report.clicked = [await value(), await closed()];
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  if (view === "flowfind") {
    await page.waitForSelector("#fltest", {timeout: 20000});
    await page.fill("#fltest", key);
    await page.dispatchEvent("#fltest", "change");
    await page.waitForFunction(k => document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, key);
    await page.fill("#flfind", process.argv[5]);
    await page.dispatchEvent("#flfind", "change");
    await page.waitForFunction(() => document.querySelector(".fln.cur"));
    await page.waitForTimeout(300);
    const step = await page.$eval("#flsteps li.on", e => e.dataset.k);
    await page.click(`#flsteps li[data-k="${step}"] .flx`);
    const report = {errors,
      test: await page.$eval("#fltest", e => e.value),
      current: await page.$$eval(".fln.cur title", els => els.map(e => e.textContent)),
      note: await page.$eval("#flbar .note", e => e.innerText),
      panelItems: await page.$$eval("#flstep .fitems", lists => lists.map(list => [...list.children].map(item => item.textContent))),
      opened: await page.$eval(`#flsteps li[data-k="${step}"] .flfull`, e => !e.hidden && e.innerText),
      expanded: await page.$eval(`#flsteps li[data-k="${step}"] .flx`, e => e.getAttribute("aria-expanded"))};
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  if (view === "shown") {
    // an area counts as seen when the browser lays it out at all, whatever its 'hidden' attribute says
    const seen = () => page.$$eval("#pkgs, #graph, #flow, #rg", els => els.filter(e => getComputedStyle(e).display !== "none").map(e => e.id));
    const report = {errors};
    await page.click('[data-view="map"]');
    report.map = await seen();
    await page.click('[data-view="graph"]');
    for (const graphView of ["flow", "overview", "neighborhood", "replay", "change"]) {
      await page.click(`[data-gview="${graphView}"]`);
      report[graphView] = await seen();
    }
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  if (view === "flow") {
    await page.waitForSelector("#gsub:not([hidden])", {timeout: 20000});
    const opened = await page.$eval("#gsub [data-gview].on", e => e.dataset.gview);
    await page.waitForSelector("#fltest", {timeout: 20000});
    await page.fill("#fltest", key);
    await page.dispatchEvent("#fltest", "change");
    await page.waitForFunction(k => document.querySelector("#fltest").value === k && document.querySelectorAll(".fln").length > 1 &&
      document.querySelector(".fln title") && document.querySelector(".fln title").textContent === k, key);
    for (let n = 0; n < +process.argv[5]; n++) await page.click("#flnext");
    await page.click(".fln.cur", {button: "right"});
    const report = {errors, opened, codeMenu: await page.$$eval("#flcode button", els => els.length),
      boxes: await page.$$eval(".fln title", els => els.map(e => e.textContent)),
      arrows: await page.$$eval(".fle", els => els.length),
      main: await page.$$eval(".fln.main title", els => els.map(e => e.textContent)),
      mainArrows: await page.$$eval(".fle.main", els => els.length),
      setup: await page.$$eval(".fln.setup title", els => els.map(e => e.textContent)),
      setupRows: await page.$$eval("#flsteps li.setup", els => els.length),
      curStroke: await page.$eval(".fln.cur rect", el => getComputedStyle(el).stroke),
      curColour: await page.evaluate(() => { const probe = document.createElement("i"); probe.style.color = "var(--cur)"; document.body.append(probe); const c = getComputedStyle(probe).color; probe.remove(); return c; }),
      corners: await page.$$eval(".fln rect", els => [...new Set(els.map(e => e.getAttribute("rx")))]),
      current: await page.$$eval(".fln.cur title", els => els.map(e => e.textContent)),
      onArrow: await page.$$eval(".fle.cur text", els => els.map(e => e.textContent)),
      step: await page.$eval("#flstep", e => e.innerText),
      calls: await page.$$eval("#flsteps li", els => els.length),
      counter: await page.$eval("#flbar .note", e => e.innerText),
      sideHidden: await page.$eval("aside", e => getComputedStyle(e).display === "none")};
    console.log(JSON.stringify(report));
    await browser.close();
    return;
  }
  await page.click('[data-view="graph"]');
  await page.click(`[data-gview="${view === "coupling" ? "overview" : view}"]`);
  if (view === "replay") {
    await page.waitForSelector("#rptest", {timeout: 20000});
    await page.fill("#rptest", key);
    await page.dispatchEvent("#rptest", "change");
    await page.waitForFunction(k => document.querySelector("#rptest").value === k && document.querySelectorAll(".rpb").length > 0, key);
    for (let n = 0; n < +process.argv[5]; n++) await page.click("#rpnext");
  }
  await page.waitForSelector(".rc", {timeout: 20000});
  const report = {errors, cells: await page.$$eval(".rc", els => els.length), landmarks: await page.$$eval(".rl", els => els.length)};
  if (view === "neighborhood") {
    await page.click(`.rc[aria-label="${key}"]`);
    await page.waitForTimeout(200);
    report.callers = await page.$$eval(".rc.in", els => els.map(e => e.getAttribute("aria-label")).sort());
    report.callees = await page.$$eval(".rc.out", els => els.map(e => e.getAttribute("aria-label")).sort());
    report.links = await page.$$eval(".rlk", els => els.length);
  }
  if (view === "replay") {
    report.step = await page.$eval("#rpstep", e => e.innerText);
    report.current = await page.$$eval(".rc.cur", els => els.map(e => e.getAttribute("aria-label")));
    report.bars = await page.$$eval(".rpb", els => els.length);
    report.counter = await page.$eval("#rgbar .note", e => e.innerText);
  }
  if (view === "coupling") {
    const where = () => page.$$eval(".rc", els => els.map(e => [e.getAttribute("aria-label"), e.getAttribute("x"), e.getAttribute("y")]));
    report.folders = await where();
    await page.selectOption("#rglayout", "coupling");
    await page.waitForTimeout(900);
    report.coupling = await where();
  }
  console.log(JSON.stringify(report));
  await browser.close();
})().catch(e => { console.error(e.stack || String(e)); process.exit(1); });
