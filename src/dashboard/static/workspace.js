// The workspace (workspace.html): turns the events of a session into the screen.
//
//   event  ->  on[event.type](state, event)  ->  render(state)
//
// One plain state object, one function per event type (design 5.5), one render function per
// part of the screen. Playing the same events again always gives the same screen, so a reload
// of the page and the "Back" button of the mock-up need no code of their own.
// Text from the user, the model and the application is only ever set as text, never as HTML.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const VIEW = { width: 1280, height: 800 };   // the agent's browser window

  const CLAIMS = { wrong_balance: "Wrong balance", negative_stock: "Negative stock",
    over_issue_accepted: "Over-issue accepted", movement_log_wrong: "Movement log wrong",
    low_stock_warning_missing: "Low-stock warning missing", low_stock_warning_unexpected: "Unexpected low-stock warning",
    other: "Other problem" };
  const BUGS = { "DEF-01": "Over-issue accepted", "DEF-02": "Warning missing", "DEF-03": "Double deduction" };
  const NO_ANSWER = { step_limit: "the agent needed too many steps", timeout: "the time for this turn ran out",
    step_retries_exhausted: "a step failed too often" };
  const MOST = 2;                                              // dollars: the highest stop amount of a session
  const MODEL = "model", BROWSER = "browser", ORACLE = "oracle", YOU = "you";

  // ---- state ------------------------------------------------------------------------------

  function fresh() {
    return { phase: "ready", mode: "", model: "", plan: false, limit: 0.25, spent: 0, reserved: 0, pace: "normal",
      title: "", about: "", setup: null, expected: null, caseId: null,   // the selected test
      stale: false, broken: false,                            // the picture is not the current one; there is no usable page
      page: "Mini MES", picture: "", box: null, tag: "Agent", cursor: null,
      who: YOU, headline: "No session yet.", detail: "", since: null, step: 0,
      turn: null,                                             // the turn that runs or ran last: {n, isTest}
      result: null, ways: [], cover: "ready", chat: [], reply: null };
  }

  let state = fresh();
  let clock = () => Date.now() / 1000;                        // the mock-up has its own clock
  const actions = {};                                         // what the controls do: set by the live page or the mock-up

  const usd = (value) => "$" + Number(value || 0).toFixed(4);
  const money = (value) => "$" + Number(value || 0).toFixed(2);
  // Queued messages always stand at the end of the chat, below what the running turn still adds.
  const spoken = (s) => s.chat.filter((item) => !item.queued);
  // The step list of the running turn, also when a notice came after it.
  function stepsOf(s) {
    const items = spoken(s), start = items.findLastIndex((item) => item.kind === "test" || item.kind === "user");
    return items.slice(start + 1).findLast((item) => item.kind === "steps");
  }
  function say(s, item) {
    if (item.queued) s.chat.push(item); else s.chat.splice(spoken(s).length, 0, item);
  }

  function show(s, phase, who, headline, detail, since) {
    Object.assign(s, { phase, who, headline, detail: detail || "", since: since ?? null, cover: null, ways: [], result: null });
  }

  // Without a usable page only a fresh world helps: "Apply" and "Run test" make one.
  function broken(s) {
    show(s, "error", YOU, "The browser is gone", "Press Apply for a fresh browser and mini MES.");
    s.ways = [["apply", "Apply"]];
  }
  const nextLimit = (s) => Math.min(MOST, s.limit * 2);

  function sentence(e) {
    const target = e.target ? `"${e.target}"` : "";
    switch (e.action) {
      case "click": return `Click ${target}`;
      case "type": return `Type "${e.value}" into ${target}`;
      case "select": return `Choose "${e.value}" in ${target}`;
      case "press": return `Press "${e.value}"`;
      case "scroll": return `Scroll ${e.value}`;
      case "back": return "Go back";
      default: return e.action;
    }
  }

  // ---- events -----------------------------------------------------------------------------

  const on = {
    // the page itself: no session yet, starting, or no way to have one
    page_state(s, e) {
      if (e.setup) Object.assign(s, { setup: e.setup, expected: e.expected, title: e.title, about: e.about || "", caseId: e.case_id ?? null });
      const text = { ready: "No session yet.", starting: "Starting the browser and the mini MES",
        live_off: "The live agent is not released yet.", no_key: "The live agent needs the key.", busy: "No live session can start now.", lost: e.reason || "The program that ran the session stopped." };
      show(s, e.state, YOU, text[e.state], "", e.state === "starting" ? e.at : null);
      if (e.state === "starting") s.who = BROWSER;
      Object.assign(s, { cover: e.state, blocker: e.blocker || null, stale: false, broken: false });
      if (e.state !== "starting") s.mode = "";
    },
    reset_started(s, e) {
      if (e.reason === "start") { on.page_state(s, { state: "starting", at: e.at }); return; }
      show(s, "starting", BROWSER, "Setting up a fresh browser and mini MES", "", e.at);
      Object.assign(s, { stale: true, broken: false, resetBy: e.reason, box: null, cursor: null, step: 0 });
    },
    reset_needed(s, e) {
      Object.assign(s, { stale: true, broken: true, box: null, cursor: null, resetReason: e.reason });
      broken(s);
      say(s, { kind: "note", bad: true, text: `The browser or the mini MES is gone (${e.reason}).` });
    },
    session_started(s, e) {
      Object.assign(s, { mode: e.mode, model: e.model, plan: Boolean(e.plan), limit: e.limit_usd, pace: e.pace, spent: 0, reserved: 0 });
      show(s, "your_turn", YOU, "Your turn", "Type a message or run a test.");
      if (e.mode === "sample") say(s, { kind: "note", text: "Sample story with recorded and scripted answers. No model was called." });
    },
    state_applied(s, e) {
      Object.assign(s, { setup: e.setup, expected: e.expected, title: e.title || s.title, caseId: e.case_id ?? s.caseId, box: null, cursor: null, page: "Home",
        stale: false, broken: false });
      show(s, "your_turn", YOU, "Your turn", "The data is fresh. Type a message or run a test.");
      if (s.resetBy === "apply") say(s, { kind: "note", text: "Fresh browser and data. Earlier issues are gone." });
      s.resetBy = "";
    },
    turn_started(s, e) {
      Object.assign(s, { step: 0, reply: null, turn: { n: e.turn, isTest: e.source === "case" } });
      const queued = s.chat.find((item) => item.queued && item.command === e.command);
      if (queued) queued.queued = false;
      else if (e.source === "case") say(s, { kind: "test", title: e.title, text: e.text });
      else say(s, { kind: "user", text: e.text });
      show(s, "thinking", MODEL, "Waiting for the model", "", e.at);
    },
    queued(s, e) { say(s, { kind: "user", text: e.text, queued: true, command: e.id }); },
    call_start(s, e) {
      const again = e.kind === "first" ? "" : " (second try)";
      s.step = e.step; s.page = e.title;
      show(s, "thinking", MODEL, "Waiting for the model" + again, `It is looking at the page "${e.title.replace(" · Mini MES", "")}".`, e.at);
      s.box = null; s.tag = "Agent";
    },
    call_delta(s, e) { s.detail = e.thought; },
    call_end(s, e) { s.spent = e.spent_usd; s.reserved = e.reserved_usd; },
    budget(s, e) {
      if (s.phase === "limit" && e.limit_usd > s.limit && !s.broken) show(s, "your_turn", YOU, "Your turn", "Type a message or run a test.");
      Object.assign(s, { spent: e.spent_usd, reserved: e.reserved_usd, limit: e.limit_usd });
    },
    answer_invalid(s, e) { s.detail = "The answer could not be used. The model is asked again."; },
    action(s, e) {
      const what = sentence(e);
      show(s, "acting", BROWSER, what, e.thought);
      Object.assign(s, { step: e.step, box: e.box, tag: e.action === "type" ? `Type "${e.value}"` : what.split(" ")[0] });
      if (e.box) {
        const field = e.action === "type" || e.action === "select";   // point at the start of a field, else at the middle
        s.cursor = { x: e.box.x + (field ? Math.min(36, e.box.width / 3) : e.box.width / 2), y: e.box.y + e.box.height / 2 };
      }
      if (!stepsOf(s)) say(s, { kind: "steps", steps: [] });
      stepsOf(s).steps.push({ n: e.step, what, thought: e.thought, problem: "" });
    },
    result(s, e) {
      if (e.outcome === "ok") { s.page = e.title; return; }
      const steps = stepsOf(s);
      if (steps) steps.steps.at(-1).problem = e.text;
      s.detail = e.text;
    },
    reply(s, e) {
      s.reply = e;
      s.box = null; s.tag = "Agent";
      say(s, { kind: "agent", text: e.text, verdict: e.verdict });
      show(s, "thinking", MODEL, "The agent has answered", "");
    },
    oracle_start(s, e) { show(s, "oracle", ORACLE, "The oracle checks", "Reading the database, the API and the page.", e.at); },
    oracle(s, e) {
      s.oracle = e;
      if (e.case) say(s, { kind: "oracle", check: e.case, agent: e.agent_verdict, data: e.data });
      else say(s, { kind: "data", data: e.data });
    },
    turn_ended(s, e) {
      s.spent = e.spent_usd; s.box = null; s.tag = "Agent";
      const isTest = s.turn.isTest;
      const totals = `${e.steps} steps, ${Math.round((e.ms?.total || 0) / 1000)} s, ${usd(e.cost_usd)}`;
      if (s.broken) { broken(s); return; }                    // only a fresh world helps, whatever the turn did
      const again = isTest ? [["run", "Run test again (fresh data)"]] : e.can_retry ?? !e.submitted ? [["retry", "Try again"]] : [];
      const sent = !isTest && e.submitted ? "An issue was already sent in this turn. Ask the agent to check the result." : "";
      if (e.status === "done" && isTest) {
        show(s, "verdict", YOU, "", "");
        s.result = { agent: s.reply?.verdict ?? null, check: s.oracle.case, totals };
      } else if (e.status === "done" && s.reply?.needs_user) {
        show(s, "question", YOU, "The agent asked you a question", "Answer it in the chat.");
      } else if (e.status === "done") {
        show(s, "your_turn", YOU, "Your turn", "Type a message or run a test.");
      } else if (e.status === "stopped") {
        show(s, "stopped", YOU, `Stopped by you after step ${e.steps}`, "The browser stays where it is.");
        say(s, { kind: "note", text: `You stopped the agent after step ${e.steps}.` });
      } else if (e.status === "limit") {
        show(s, "limit", YOU, `Stopped at ${money(s.limit)}`, "No further request was sent to the model.");
        if (s.limit < MOST) s.ways = [["raise", `Raise the limit to ${money(nextLimit(s))}`]];
        say(s, { kind: "note", bad: true, text: `The session reached its stop amount of ${money(s.limit)}.` });
      } else if (e.error_kind === "model_unreachable") {
        show(s, "offline", YOU, "The model could not be reached", sent || "Check the internet connection.");
        s.ways = again.concat([["replay", "Play the recorded run (replay)"]]);
        say(s, { kind: "note", bad: true, text: "No answer: the model could not be reached." });
      } else {
        const why = NO_ANSWER[e.error_kind] || e.detail || "something went wrong";
        show(s, "error", YOU, `No answer: ${why}`, sent || "The browser and the data are still there.");
        s.ways = again;
        say(s, { kind: "note", bad: true, text: `No answer: ${why}.` });
      }
    },
    notice(s, e) { say(s, { kind: "note", bad: e.level !== "info", text: e.text }); },
    speed(s, e) { s.pace = e.pace; },
    session_ended(s, e) {
      const why = { user: "You ended the session.", idle: "The session ended after 20 minutes without a message.",
        age: "The session ended after two hours." }[e.reason];
      if (!why) { on.page_state(s, { state: "lost", reason: "The program that ran the session stopped." }); return; }
      show(s, "ready", YOU, why, "");
      Object.assign(s, { cover: "ready", mode: "", stale: false, broken: false });
    },
    mock_picture(s, e) { s.picture = e.src; s.page = e.title; },   // the mock-up only; the live page plays video
  };

  function apply(event) {
    if (on[event.type]) on[event.type](state, event);
  }

  // ---- drawing ----------------------------------------------------------------------------

  function h(tag, attributes, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes || {})) {
      if (name === "onclick") node.addEventListener("click", value);
      else if (value === true) node.setAttribute(name, "");
      else if (value !== false && value != null) node.setAttribute(name, value);
    }
    node.append(...children.filter((child) => child != null));
    return node;
  }
  const set = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
  const button = (name, text, main) => h("button", { type: "button", class: main ? "go" : null, onclick: () => actions[name]?.() }, text);

  function verdictClass(verdict) { return verdict === "PASS" ? "pass" : verdict === "FAIL" ? "fail" : ""; }

  // The agent gets the credit only when what it reported is true (claim_true), not for any FAIL.
  function compare({ agent, check }) {
    if (agent === "PASS" && check.verdict === "PASS") return "Both say this case is right";
    if (agent === "PASS" && check.verdict === "FAIL") return "The agent missed the bug";
    if (agent === "FAIL" && check.verdict === "PASS") return "The agent reported a bug, the oracle found none";
    if (agent === "FAIL" && check.verdict === "FAIL")
      return check.claim_true ? "The agent found the bug" : "The agent reported a problem that is not confirmed";
    return "";                                                // the two plates say already why there is nothing to compare
  }

  function expectation(expected) {
    if (!expected) return "";
    const warning = expected.warning ? "low-stock warning" : "no warning";
    if (expected.accepted == null) return expected.warning ? "the warning is shown" : "no warning is shown";
    return `${expected.accepted ? "accepted" : "rejected"}, stock ${expected.stock}, ${warning}`;
  }

  function renderTop(s) {
    set("mode", { live: "Live", scripted: "Scripted model, not live" }[s.mode] ?? $("mode").dataset.label);
    set("model", s.model); $("model").title = s.model;
    $("money").replaceChildren(s.plan ? "Plan usage " : "Spent ", h("b", {}, usd(s.spent)), s.reserved ? `, ${usd(s.reserved)} reserved` : "", `, stops at ${money(s.limit)}`);
    $("money").title = s.plan ? "What this session counts towards the limits of your OpenCode Go plan. Nothing is charged on top." : "";
    document.querySelector(`#speed input[value="${s.pace}"]`).checked = true;
    $("app").style.setProperty("--glide", { slow: "700ms", normal: "350ms", fast: "175ms" }[s.pace]);
    $("end").disabled = Boolean(s.cover);
  }

  function renderTest(s) {
    set("case-title", s.title); $("case-title").title = s.title;
    const test = s.setup?.test, part = test && s.setup.parts[test.part_id];
    const facts = !test ? [] : [["Part", test.part_id], ["Stock", part.stock],
      test.type === "issue" ? ["Issue", test.qty] : ["Reorder level", part.reorder_level],
      ["Rules expect", test.type === "issue" ? `stock ${s.expected.stock}` : s.expected.warning ? "a warning" : "no warning"],
      ["Hidden bug", s.setup.bug ? "on" : "off", s.setup.bug ? "bug" : ""]];
    $("facts").replaceChildren(...facts.map(([name, value, kind]) => h("div", { class: kind }, h("dt", {}, name), h("dd", {}, String(value)))));
    const idle = !["starting", "thinking", "acting", "oracle", "live_off", "no_key", "busy"].includes(s.phase);
    $("edit").disabled = $("run").disabled = !idle;
    $("run").classList.toggle("go", !s.cover && !s.ways.length);        // one main button per state
    if (!idle) openSetup(false);
  }

  // The selected test as a sum a person sees at once: 10 in stock - 2 issued = 8 left.
  function sumUp(s) {
    const test = s.setup?.test, part = test && s.setup.parts[test.part_id], expected = s.expected;
    if (!test || !expected) return null;
    const cell = (value, name, word) => h("div", { class: word ? "word" : null }, String(value), h("span", {}, name));
    const sign = (text) => h("i", {}, text);
    if (test.type === "inspect")
      return h("div", { class: "sum-up" }, cell(part.stock, "in stock"), sign(part.stock < part.reorder_level ? "<" : "≥"), cell(part.reorder_level, "reorder level"),
        sign(":"), cell(expected.warning ? "warning" : "no warning", "must be shown", true));
    return h("div", { class: "sum-up" }, cell(part.stock, "in stock"), sign("−"), cell(test.qty, "issued"), sign("="),
      expected.accepted ? cell(expected.stock, "must be left") : cell("rejected", `the stock must stay ${expected.stock}`, true));
  }

  function coverContent(s) {
    const recorded = button("replay", "Play the recorded run (replay)");
    switch (s.cover) {
      case "ready": return [h("h2", {}, s.title), sumUp(s), h("p", {}, s.about),
        h("div", { class: "buttons" }, button("run", "Run test", true), button("start", "Start live session")),
        h("p", { class: "quiet" }, s.plan
          ? "Run test starts a live session and one test. It uses about $0.01 of your OpenCode Go plan. Start live session uses nothing until you send a message."
          : "Run test starts a live session and one test, about $0.01. Start live session is free until you send a message.")];
      case "starting": return [h("h2", {}, "Starting the browser and the mini MES")];
      case "lost": return [h("h2", {}, "The session ended unexpectedly"), h("p", {}, s.headline),
        h("div", { class: "buttons" }, button("run", "Run test", true), button("start", "Start live session"))];
      case "live_off": return [h("h2", {}, "Live sessions are switched off"), h("p", {}, "They are switched off until the price check has passed."),
        h("div", { class: "buttons" }, recorded)];
      case "no_key": return [h("h2", {}, s.blocker?.title || "No API key"), h("p", {}, s.blocker?.text || "Put OPENROUTER_API_KEY into the file .env and start the program again."),
        h("div", { class: "buttons" }, recorded)];
      case "busy": return [h("h2", {}, `A ${(s.blocker?.name || "Benchmark").toLowerCase()} is running`), h("p", {}, "A live session can start when it has ended."),
        h("p", {}, h("a", { href: s.blocker?.page || "/bench" }, "Show it"))];
      default: return [];
    }
  }

  function renderStage(s) {
    set("page-title", s.cover ? "Mini MES" : s.page);
    set("window-flag", s.cover ? "" : s.mode === "live" ? "Live" : s.mode === "sample" ? "Sample" : s.mode ? "Scripted" : "");
    $("cover").hidden = !s.cover;
    if (s.cover) $("cover").replaceChildren(...coverContent(s).filter(Boolean)); else $("cover").replaceChildren();
    $("picture").hidden = !s.picture;
    if (s.picture && $("picture").getAttribute("src") !== s.picture) $("picture").src = s.picture;

    const at = (value, size) => `${(100 * value / size).toFixed(3)}%`;
    const cursor = s.cursor || { x: VIEW.width / 2, y: VIEW.height * 0.45 };
    $("screen").classList.toggle("stale", s.stale);
    $("cursor").hidden = Boolean(s.cover) || s.stale;
    $("cursor").style.left = at(cursor.x, VIEW.width);
    $("cursor").style.top = at(cursor.y, VIEW.height);
    $("cursor").classList.toggle("flip", cursor.x > VIEW.width * 0.8);
    set("tag", s.tag);
    $("ring").hidden = !s.box || Boolean(s.cover);
    if (s.box) {
      const pad = 5;
      Object.assign($("ring").style, { left: at(s.box.x - pad, VIEW.width), top: at(s.box.y - pad, VIEW.height),
        width: at(s.box.width + 2 * pad, VIEW.width), height: at(s.box.height + 2 * pad, VIEW.height) });
    }
  }

  function renderBand(s) {
    for (const lamp of $("tower").children) lamp.classList.toggle("on", lamp.dataset.who === s.who);
    const names = { model: "Model: ", browser: "Browser: ", oracle: "Oracle: ", you: "You: " };
    set("who", names[s.who]);
    set("headline", s.headline); $("headline").parentElement.title = s.headline;   // a long one is cut; the chat has it in full
    set("detail", s.detail);
    set("step", s.step && ["thinking", "acting"].includes(s.phase) ? `Step ${s.step}` : "");
    $("ways").replaceChildren(...s.ways.map(([name, text], i) => button(name, text, i === 0)));
    $("now").hidden = $("count").hidden = Boolean(s.result);
    $("result").hidden = !s.result;
    if (!s.result) return;
    const { agent, check, totals } = s.result;
    set("agent-says", agent ? "Agent says" : "Agent");
    set("agent-verdict", agent || "gave no verdict");
    $("agent-verdict").className = agent ? verdictClass(agent) : "long";
    set("oracle-verdict", check.verdict);
    set("claim", check.claim ? CLAIMS[check.claim.claim] || check.claim.claim : check.verdict === "PASS" ? "Every rule holds" : "");
    set("reason", check.reason);
    $("reason").title = check.reason;
    $("oracle-plate").className = `plate oracle ${verdictClass(check.verdict)}`;
    set("compare", compare(s.result));
    set("totals", totals);
  }

  function dataLines(data) {
    if (data.status !== "ok") return [h("p", {}, `The data could not be read: ${data.reason}`)];
    const since = { start: "there since the data was set", before: "from an earlier turn", new: "new in this turn", changed: "changed in this turn",
      seen: "seen at an earlier check", first_seen: "first seen now; the check before could not be read" };
    return data.lines.map((line) => h("p", {}, line.text, h("span", { class: "foot" }, ` (${since[line.since]})`)));
  }

  const clean = (data) => data.status === "ok" && !data.lines.length;

  const mark = () => h("span", { class: "mark", "aria-hidden": "true" });

  const draw = {
    user: (item) => h("li", { class: "user" }, h("div", { class: "text", dir: "auto" }, item.text), item.queued ? h("span", { class: "queued" }, "Queued") : null),
    test: (item) => h("li", { class: "test" }, h("strong", {}, `Test: ${item.title}`), h("div", { class: "text", dir: "auto" }, item.text)),
    agent: (item) => h("li", { class: "agent-says" }, mark(), h("div", { class: "text", dir: "auto" }, item.text),
      item.verdict ? h("span", { class: `chip ${verdictClass(item.verdict)}` }, `Agent says ${item.verdict}`) : null),
    steps: (item) => h("li", { class: "steps" }, mark(), h("ol", {}, ...item.steps.map((step, i) => {
      const current = item.active && i === item.steps.length - 1;
      return h("li", { class: current ? "current" : null }, h("details", { open: current },
        h("summary", {}, h("span", { class: "no" }, String(step.n)), h("span", { class: "what", title: step.what }, step.what)),
        h("p", { class: "thought", dir: "auto" }, step.thought), step.problem ? h("p", { class: "thought problem" }, step.problem) : null));
    }))),
    oracle: (item) => {
      const c = item.check, wrong = c.expected_stock != null && c.stock !== c.expected_stock;
      return h("li", { class: "card" }, h("h2", {}, "Oracle"),
        h("p", { class: `verdict ${verdictClass(c.verdict)}` }, h("b", {}, c.verdict), c.claim ? CLAIMS[c.claim.claim] || c.claim.claim : ""),
        c.expected_stock == null ? h("p", {}, c.reason) : h("table", {}, h("tbody", {},
          h("tr", {}, h("td", {}, "Stock the rules expect"), h("td", {}, String(c.expected_stock))),
          h("tr", {}, h("td", {}, "Stock in the database"), h("td", { class: wrong ? "off" : null }, String(c.stock))))),
        h("p", { class: "foot" }, c.evidence + "."),
        ...dataLines(item.data), clean(item.data) ? h("p", { class: "foot" }, "No other findings in the data.") : null);
    },
    data: (item) => h("li", { class: "card" }, h("h2", {}, item.data.status !== "ok" ? "Oracle: no result" : clean(item.data) ? "Oracle: every rule holds" : "Oracle: a rule is broken"),
      ...dataLines(item.data), h("p", { class: "foot" }, "No expected result was set for this message.")),
    note: (item) => h("li", { class: `note${item.bad ? " bad" : ""}` }, item.text),
  };

  function suggestions() {
    const examples = ["Which parts are low on stock?", "Issue 3 filters to the conveyor job and check the stock.", "إيه القطع اللي مخزونها قليل؟"];
    return h("li", { class: "start-with", "data-key": "start" }, h("p", { class: "quiet" }, "For example:"),
      ...examples.map((text) => h("button", { type: "button", dir: "auto", onclick: () => { $("text").value = text; $("text").focus(); } }, text)));
  }

  function renderChat(s) {
    const list = $("messages");
    const working = ["thinking", "acting"].includes(s.phase);
    const running = working && stepsOf(s);
    s.chat.forEach((item) => { if (item.kind === "steps") item.active = item === running; });
    const wanted = s.chat.map((item) => [JSON.stringify(item), item]);
    const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    while (list.children.length > wanted.length) list.lastChild.remove();
    let changed = false;
    wanted.forEach(([key, item], i) => {
      const old = list.children[i];
      if (old && old.dataset.key === key) return;
      const node = draw[item.kind](item);
      node.dataset.key = key;
      if (old && !old.classList.contains("start-with")) { node.style.animation = "none"; }   // an update, not a new message
      if (old) old.replaceWith(node); else list.append(node);
      changed = true;
    });
    if (!s.chat.some((item) => item.kind !== "note") && s.phase === "your_turn") { list.append(suggestions()); return; }
    if (changed && atEnd) list.scrollTop = list.scrollHeight;
  }

  function renderComposer(s) {
    const working = ["thinking", "acting"].includes(s.phase);
    const closed = Boolean(s.cover) || s.stale;
    $("text").disabled = $("send").disabled = closed;
    $("text").placeholder = s.cover ? "Start a session first" : s.broken ? "Press Apply first" : "Ask or tell the agent something";
    $("stop").hidden = !working;
    set("send", working ? "Queue" : "Send");
    if (s.phase === "question" && document.activeElement !== $("text")) $("text").focus({ preventScroll: true });
  }

  function renderTimer() {
    const seconds = state.since == null || state.result ? null : Math.max(0, clock() - state.since);
    set("timer", seconds == null ? "" : `${seconds.toFixed(1)} s`);
  }

  function render() {
    $("app").dataset.state = state.phase;
    for (const part of [renderTop, renderTest, renderStage, renderBand, renderChat, renderComposer]) part(state);
    renderTimer();
  }

  // ---- the test setup ---------------------------------------------------------------------

  let sources = { cases: [], parts: {}, workOrders: {}, expect: async () => null };
  let draft = null, revision = 0;

  function openSetup(open) {
    $("setup").hidden = !open;
    $("edit").setAttribute("aria-expanded", String(open));
    set("edit", open ? "Close" : "Edit");
    $("run").hidden = open;                                   // the panel has its own, which uses the numbers in it
  }

  // The draft holds every part and work order, so a value once typed is kept when another part is chosen.
  function draftFrom(setup, title, caseId) {
    const parts = {}, workOrders = {};
    for (const [id, part] of Object.entries(sources.parts)) parts[id] = { stock: part.stock, reorder_level: part.reorder_level, ...setup.parts?.[id] };
    for (const id of Object.keys(sources.workOrders)) workOrders[id] = setup.work_orders?.[id] || "OPEN";
    return { title, caseId, parts, work_orders: workOrders, bug: setup.bug || null, test: { ...setup.test } };
  }

  function fillSetup() {
    const form = $("numbers").elements, test = draft.test;
    $("cases").replaceChildren(...sources.cases.map((c) => h("button", { type: "button", role: "option", "aria-selected": String(c.id === draft.caseId),
      onclick: () => { draft = draftFrom(c.setup, c.title, c.id); draft.fromCase = c.id; fillSetup(); } },
      h("i", { class: c.setup.bug ? "bug" : null, title: c.setup.bug ? "Hidden bug on" : "No bug" }), c.title, h("span", { class: "brief" }, c.brief))),
      h("p", { class: "legend" }, h("i"), "A hidden bug is on. The agent is not told."));
    form.type.value = test.type;
    form.part_id.value = test.part_id;
    form.stock.value = draft.parts[test.part_id].stock;
    form.reorder_level.value = draft.parts[test.part_id].reorder_level;
    form.bug.value = draft.bug || "";
    if (test.type === "issue") {
      form.qty.value = test.qty; form.work_order_id.value = test.work_order_id; form.status.value = draft.work_orders[test.work_order_id];
    }
    for (const label of document.querySelectorAll(".numbers .issue")) label.hidden = label.querySelector("input, select").disabled = test.type !== "issue";
    showExpected();
  }

  async function showExpected() {
    const asked = ++revision;
    const expected = await sources.expect(draft);
    if (asked !== revision) return;                           // a newer change is already on its way
    draft.expected = expected;
    $("expect").replaceChildren(h("span", {}, "Rules expect: "), expectation(expected));
  }

  function readSetup(event) {
    const form = $("numbers").elements, test = draft.test, changed = event.target.name;
    if (changed === "part_id") { test.part_id = form.part_id.value; }
    else if (changed === "type") {
      test.type = form.type.value;
      if (test.type === "issue") { test.qty ??= 1; test.work_order_id ??= Object.keys(sources.workOrders)[0]; }
    } else if (changed === "work_order_id") { test.work_order_id = form.work_order_id.value; }
    else if (changed === "status") { draft.work_orders[test.work_order_id] = form.status.value; }
    else if (changed === "bug") { draft.bug = form.bug.value || null; }
    else {
      if (!event.target.checkValidity()) return;
      const value = Number(event.target.value);
      if (changed === "qty") test.qty = value; else draft.parts[test.part_id][changed] = value;
    }
    if (draft.caseId) { draft.title = `Custom (from ${draft.title})`; draft.caseId = null; }
    fillSetup();
  }

  function useSources(given) {
    sources = given;
    const form = $("numbers").elements;
    form.part_id.replaceChildren(...Object.entries(given.parts).map(([id, part]) => h("option", { value: id }, `${id} ${part.name}`)));
    form.work_order_id.replaceChildren(...Object.entries(given.workOrders).map(([id, name]) => h("option", { value: id }, `${id} ${name}`)));
    form.bug.replaceChildren(h("option", { value: "" }, "None"), ...Object.entries(BUGS).map(([id, name]) => h("option", { value: id }, name)));
  }

  // ---- controls ---------------------------------------------------------------------------

  $("edit").addEventListener("click", () => {
    if (!$("setup").hidden) { openSetup(false); return; }
    const match = sources.cases.find((c) => c.title === state.title);
    draft = draftFrom(state.setup, state.title, match?.id);
    draft.fromCase = match?.id || state.caseId;
    fillSetup();
    openSetup(true);
  });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !$("setup").hidden) { openSetup(false); $("edit").focus(); } });
  $("numbers").addEventListener("change", readSetup);
  $("reset").addEventListener("click", () => {
    const ready = sources.cases.find((c) => c.id === draft.caseId);
    const seed = draftFrom({ test: draft.test, bug: draft.bug }, draft.title, null);
    if (ready && JSON.stringify([seed.parts, seed.work_orders]) === JSON.stringify([draft.parts, draft.work_orders])) return;
    draft = { ...seed, title: ready ? `Custom (from ${ready.title})` : draft.title, fromCase: draft.fromCase };
    fillSetup();
  });
  $("run").addEventListener("click", () => actions.run?.());
  const valid = () => $("numbers").reportValidity();           // a number out of range is shown, never sent
  $("run-setup").addEventListener("click", () => { if (valid()) actions.run?.(draft); });
  $("apply").addEventListener("click", () => { if (valid()) actions.apply?.(draft); });
  $("stop").addEventListener("click", () => actions.stop?.());
  $("end").addEventListener("click", () => actions.end?.());
  $("speed").addEventListener("change", (event) => actions.speed?.(event.target.value));
  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $("text").value.trim();
    if (!text) return;
    $("text").value = "";
    actions.send?.(text);
  });
  $("text").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("composer").requestSubmit(); }
  });

  function useTheme(theme) {
    document.documentElement.dataset.theme = theme;
    set("theme", theme === "dark" ? "Light" : "Dark");
  }
  $("theme").addEventListener("click", () => {
    const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("workspace-theme", theme);
    useTheme(theme);
  });
  useTheme(localStorage.getItem("workspace-theme") || "light");
  setInterval(renderTimer, 100);

  window.Workspace = {
    actions, apply, render, useSources, openSetup, nextLimit: () => nextLimit(state),
    picture(url) { state.picture = url; $("picture").hidden = false; $("picture").src = url; },   // a new picture of the video
    reset() { state = fresh(); },
    useClock(now) { clock = now; },
    get state() { return state; },
  };
})();
