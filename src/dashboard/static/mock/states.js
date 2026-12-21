// Sample data of the mock-up (/mockup): the ready cases of design 7.4 and, for every state of
// design 4.4, the events that lead to it. The story itself is in story.js (generated).
(function () {
  "use strict";
  const story = window.MOCK_STORY;

  // Everything up to the n-th event of a type (counted from 1).
  function upTo(type, n = 1) {
    let seen = 0;
    const end = story.findIndex((e) => e.type === type && ++seen === n);
    return story.slice(0, end + 1);
  }
  const and = (events, ...more) => events.concat(more.map((e) => ({ at: events.at(-1).at, ...e })));
  const ended = (more) => ({ type: "turn_ended", turn: 1, status: "error", steps: 4, submitted: false, ms: { total: 12400 },
    cost_usd: 0.002, spent_usd: 0.002, ...more });
  const chat = (text) => and(upTo("state_applied"), { type: "turn_started", turn: 1, source: "chat", text },
    { type: "mock_picture", src: "/static/mock/f01.jpg", title: "Home · Mini MES" });
  const LONG = "The movement log shows exactly one movement of two belts for the work order of repair line 3, which fits the rule that every accepted issue is logged once, so the next thing to compare is the stock of the belt in the inventory with the ten pieces it had before the issue, and after that its own detail page, and finally the list of issued parts on the page of the job itself.";
  const LONG_REASON = "BELT-010 stock is 6 in the database, in the API and on the inventory page, expected 8 after one accepted issue of 2 pieces from 10, while the movement log has exactly one movement of 2 pieces and the audit log has exactly one accepted request";

  window.MOCK_STATES = {
    story: ["The whole story", () => story],
    ready: ["Ready", () => upTo("page_state")],
    starting: ["Starting", () => upTo("page_state", 2)],
    your_turn: ["Your turn", () => and(upTo("state_applied"), { type: "mock_picture", src: "/static/mock/f01.jpg", title: "Home · Mini MES" })],
    thinking: ["Thinking", () => upTo("call_start", 9)],
    acting: ["Acting", () => upTo("action", 3)],
    question: ["The agent asks you", () => and(chat("Issue the belts."),
      { type: "reply", turn: 1, text: "How many belts shall I issue, and to which work order?", verdict: null, needs_user: true },
      ended({ status: "done", steps: 0 }))],
    oracle: ["Oracle checking", () => upTo("oracle_start")],
    verdict: ["Verdict", () => upTo("turn_ended")],
    stopped: ["Stopped", () => and(upTo("result", 4), ended({ status: "stopped" }))],
    error: ["Error", () => and(upTo("result", 4), ended({ error_kind: "step_limit", steps: 25 }))],
    offline: ["Offline", () => and(upTo("result", 4), ended({ error_kind: "model_unreachable" }))],
    limit: ["Stop amount reached", () => and(upTo("result", 4), ended({ status: "limit", spent_usd: 0.2487 }))],
    lost: ["Session lost", () => and(upTo("result", 4), { type: "page_state", state: "lost", reason: "The program that ran the session stopped." })],
    live_off: ["Live switched off", () => and(upTo("page_state"), { type: "page_state", state: "live_off" })],
    no_key: ["No key", () => and(upTo("page_state"), { type: "page_state", state: "no_key" })],
    busy: ["Benchmark running", () => and(upTo("page_state"), { type: "page_state", state: "busy" })],
    setup: ["Test setup open", () => upTo("turn_ended")],
    long_text: ["Very long texts", () => upTo("turn_ended").map((e) =>
      e.type === "action" ? { ...e, thought: LONG } : e.type === "oracle" ? { ...e, case: { ...e.case, reason: LONG_REASON } } : e)],
  };

  const parts = {
    "BELT-010": { name: "Conveyor Timing Belt Neoprene", stock: 10, reorder_level: 3 },
    "BRG-6205": { name: "Deep Groove Ball Bearing", stock: 2, reorder_level: 5 },
    "FIL-020": { name: "High-Pressure Industrial Filter", stock: 12, reorder_level: 5 },
    "MOT-001": { name: "Electric 3-Phase Motor 1.5kW", stock: 4, reorder_level: 2 },
    "SEN-015": { name: "PT100 Temperature Sensor", stock: 3, reorder_level: 4 },
    "VLV-030": { name: "Pneumatic Solenoid Valve 24V", stock: 1, reorder_level: 3 },
  };
  const issue = (part_id, qty, work_order_id, more) => ({ test: { type: "issue", part_id, qty, work_order_id }, bug: null, ...more });
  const inspect = (part_id, more) => ({ test: { type: "inspect", part_id }, bug: null, ...more });
  const L3 = "WO-2026-0903", DRIVE = "WO-2026-0891";
  const cases = [
    ["C1", "Normal issue", "2 of 10 belts", issue("BELT-010", 2, L3)],
    ["C2", "Double deduction", "2 of 10 belts", issue("BELT-010", 2, L3, { bug: "DEF-03" })],
    ["C3", "Over-issue is rejected", "3 of 2 bearings", issue("BRG-6205", 3, DRIVE)],
    ["C4", "Over-issue is accepted", "3 of 2 bearings", issue("BRG-6205", 3, DRIVE, { bug: "DEF-01" })],
    ["C5", "Low-stock warning", "3 sensors, level 4", inspect("SEN-015")],
    ["C6", "Missing low-stock warning", "3 sensors, level 4", inspect("SEN-015", { bug: "DEF-02" })],
    ["C7", "Closed work order", "1 of 4 motors", issue("MOT-001", 1, DRIVE, { work_orders: { [DRIVE]: "CLOSED" } })],
    ["C8", "Issue the whole stock", "4 of 4 motors", issue("MOT-001", 4, L3)],
    ["C9", "Invalid quantity", "0 of 12 filters", issue("FIL-020", 0, L3)],
    ["C10", "Issue below the reorder level", "2 of 4 belts", issue("BELT-010", 2, L3, { bug: "DEF-02", parts: { "BELT-010": { stock: 4, reorder_level: 3 } } })],
  ].map(([id, title, brief, setup]) => ({ id, title, brief, setup }));

  // The mock-up works without a server answer, so it has this small copy of the rules. The real
  // page asks the server (design 7.3): there the rules exist once, in Python.
  async function expect(draft) {
    const { type, part_id, qty, work_order_id } = draft.test, part = draft.parts[part_id];
    if (type === "inspect") return { accepted: null, stock: part.stock, warning: part.stock < part.reorder_level };
    const accepted = draft.work_orders[work_order_id] === "OPEN" && qty >= 1 && qty <= part.stock;
    const stock = accepted ? part.stock - qty : part.stock;
    return { accepted, stock, warning: stock < part.reorder_level };
  }

  window.MOCK_SOURCES = { cases, parts, workOrders: { [DRIVE]: "Conveyor Drive Overhaul", [L3]: "Repair Line 3 Belt Replacement" }, expect };
})();
