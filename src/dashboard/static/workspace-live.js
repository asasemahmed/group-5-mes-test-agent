// The live side of the workspace: connects the page (workspace.js) to a real session.
//
//   follow()   asks for the session's events and draws them; the server answers when there are new ones
//   video()    does the same for the pictures of the agent's browser
//   actions    what the buttons and the chat field do: one command to the session each
//
// Reloading the page reads the same events again from the start, so it shows the same chat.
(function () {
  "use strict";
  const W = window.Workspace, $ = (id) => document.getElementById(id);
  const headers = { "X-Dashboard-Token": $("app").dataset.token, "Content-Type": "application/json" };
  const OLD_RUN = "DEMO-01";                 // the recorded run behind "Play the recorded run (replay)"
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(9)), (b) => b.toString(16).padStart(2, "0")).join("");

  let info = null;                           // the last answer of /api/workspace
  let session = null;                        // the session on this page: {id, offset, n, version}
  const sent = new Map();                    // command id -> message text, to give a refused message back
  const log = [];                            // every event that was drawn, for the tests

  // ---- talking to the dashboard ---------------------------------------------------------------

  async function get(url) {
    const answer = await fetch(url, { cache: "no-store" });
    if (answer.status === 404) return null;
    if (!answer.ok) throw new Error(`status ${answer.status}`);
    return answer.json();
  }

  // {ok, data} or {ok: false, error: a sentence for the user}
  async function post(url, data) {
    try {
      const answer = await fetch(url, { method: "POST", headers, body: JSON.stringify(data) });
      const text = await answer.text();
      let body = {};
      try { body = JSON.parse(text); } catch { body = { error: text }; }
      if (answer.ok) return { ok: true, data: body };
      if (answer.status === 403) return { ok: false, error: "The dashboard was started again. Reload this page." };
      return { ok: false, error: body.error || `The dashboard answered with status ${answer.status}.` };
    } catch { return { ok: false, error: "The dashboard does not answer. Is it still running?" }; }
  }

  function note(text) { W.apply({ type: "notice", level: "warn", text }); W.render(); }

  // ---- the page without a session --------------------------------------------------------------

  const asState = (c) => ({ setup: c.setup, expected: c.expected, title: c.title, about: c.about, case_id: c.id });

  async function load() {
    try { info = await get("/api/workspace"); } catch { await pause(1000); return load(); }
    W.useSources({ cases: info.cases, parts: info.parts, workOrders: info.work_orders, expect });
    if (info.session) return follow(info.session.id);
    W.reset();
    Object.assign(W.state, { limit: info.limit_usd, model: info.model, plan: info.plan });
    W.apply({ type: "page_state", state: "ready", ...asState(info.cases.find((c) => c.id === info.default_case)) });
    if (info.lost) W.apply({ type: "page_state", state: "lost", reason: info.lost });
    if (info.blocked) {
      const title = { no_key: "", no_go_key: "No OpenCode key", no_prices: "No prices", bad_settings: "The settings are not valid" }[info.blocked];
      const state = title === undefined ? info.blocked : "no_key";        // one look for everything that is missing in .env
      const blocker = info.job || { title, text: info.blocked_text };
      W.apply({ type: "page_state", state, blocker });
      if (state === "busy") waitForTheOther();
    }
    W.render();
  }

  // Another job is running: look again from time to time, so the page is ready when it has ended.
  async function waitForTheOther() {
    while (!session) {
      await pause(2000);
      const now = await get("/api/workspace").catch(() => null);
      if (now && now.blocked !== "busy") return load();
    }
  }

  async function expect(draft) {
    const answer = await post("/api/workspace/expected", { setup: setupOf(draft), case_id: draft.fromCase ?? null });
    return answer.ok ? answer.data.expected : null;
  }

  function setupOf(from) {
    const { type, part_id, qty, work_order_id } = from.test;
    return { parts: from.parts, work_orders: from.work_orders, bug: from.bug,
      test: type === "issue" ? { type, part_id, qty, work_order_id } : { type, part_id } };
  }

  // ---- following a session -----------------------------------------------------------------------

  async function follow(id) {
    const mine = session = { id, offset: 0, n: 0, version: "0" };
    let restored = true;
    video(mine);
    while (session === mine) {
      let answer;
      try { answer = await get(`/api/session/${id}/events?after=${mine.offset}`); } catch { await pause(1000); continue; }
      if (session !== mine) return;
      if (answer === null) { session = null; return load(); }          // the dashboard has another session now
      if (mine.n === 0 && restored) W.reset();
      for (const event of answer.events) {
        if (event.n !== mine.n + 1) { session = null; return follow(id); }   // a gap: read everything again
        mine.n = event.n;
        W.apply(event);
        if (event.type === "notice" && sent.has(event.command)) giveBack(event.command);
      }
      mine.offset = answer.offset;
      if (answer.ended) {
        session = null;
        if (W.state.mode || W.state.phase === "starting") W.apply({ type: "page_state", state: "lost", reason: answer.reason });
      }
      W.render();
      const shown = Date.now() / 1000;
      for (const event of answer.events) log.push({ n: event.n, type: event.type, at: event.at, shown, restored });
      restored = false;
    }
  }

  async function video(mine) {
    let old = null;
    while (session === mine) {
      try {
        const answer = await fetch(`/live-frame/sessions/${mine.id}?after=${mine.version}`, { cache: "no-store" });
        if (session !== mine) break;
        if (answer.status === 200) {
          mine.version = answer.headers.get("X-Frame-Version") || mine.version;
          const url = URL.createObjectURL(await answer.blob());
          W.picture(url);
          if (old) { const last = old; setTimeout(() => URL.revokeObjectURL(last), 1000); }
          old = url;
        } else if (answer.status !== 204) await pause(1000);
      } catch { await pause(1000); }
    }
  }

  // ---- what the controls do -------------------------------------------------------------------------

  async function command(type, fields) {
    const id = newId();
    if (type === "message") sent.set(id, fields.text);
    const answer = await post(`/session/${session.id}/command`, { id, type, ...fields });
    if (!answer.ok) { note(answer.error); giveBack(id); }
  }

  // A message that was not taken goes back into the field, so nobody has to type it again.
  function giveBack(id) {
    if (sent.has(id) && !$("text").value) $("text").value = sent.get(id);
    sent.delete(id);
  }

  async function begin(run, test) {
    const { pace } = W.state;
    W.apply({ type: "page_state", state: "starting", at: Date.now() / 1000 });
    W.render();
    const answer = await post("/session/start", { ...test, run, pace, limit_usd: info.limit_usd });
    if (answer.ok) return follow(answer.data.session);
    await load();
    note(answer.error);
  }

  const chosen = (draft) => (draft ? { setup: setupOf(draft), case_id: draft.fromCase ?? null }
    : { setup: setupOf(W.state.setup), case_id: W.state.caseId });

  Object.assign(W.actions, {
    run(draft) {
      const test = chosen(draft);
      W.openSetup(false);
      if (session) command("case", test); else begin(true, test);
    },
    start: () => begin(false, chosen()),
    apply(draft) {
      const test = chosen(draft);
      W.openSetup(false);
      if (session) { command("apply", test); return; }
      W.apply({ type: "page_state", state: "ready", setup: test.setup, expected: draft.expected, title: draft.title,
        about: "These numbers are used by the next test.", case_id: test.case_id });
      W.render();
    },
    send(text) { if (session) command("message", { text }); },
    stop() { if (session) command("stop", { turn: W.state.turn.n }); },
    retry() { command("retry", { turn: W.state.turn.n }); },
    raise() { command("limit", { usd: W.nextLimit() }); },
    speed(pace) {
      if (session) command("speed", { pace });
      else { W.apply({ type: "speed", pace }); W.render(); }
    },
    async end() {
      if (!session) return;
      const answer = await post(`/session/${session.id}/end`, {});
      if (!answer.ok) note(answer.error);
    },
    // The recorded run plays on its own page and is labelled as a replay there.
    async replay() {
      if (session) {
        await W.actions.end();
        while (session) await pause(100);
      }
      const form = document.createElement("form");
      Object.assign(form, { method: "post", action: "/jobs/run", hidden: true });
      const fields = { token: headers["X-Dashboard-Token"], scenario: OLD_RUN, approach: "agent_with_verification", defect: "on", fake: "on", demo: "on" };
      for (const [name, value] of Object.entries(fields)) form.append(Object.assign(document.createElement("input"), { name, value }));
      document.body.append(form);
      form.submit();
    },
  });

  window.WorkspaceLive = { log, get session() { return session; } };
  load();
})();
