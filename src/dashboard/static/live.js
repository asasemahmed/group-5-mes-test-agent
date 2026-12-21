// The stage of one run (live.html): plays the run's pictures as video and turns its events into a log.
(function () {
  "use strict";

  var stage = document.getElementById("stage");
  if (!stage) return;
  var base = String(stage.dataset.path).split("/").map(encodeURIComponent).join("/");

  var APPROACHES = { playwright_baseline: "Playwright baseline", pure_agent: "Pure agent",
    agent_with_verification: "Agent with verification" };
  var CLAIMS = { wrong_balance: "Wrong balance", negative_stock: "Negative stock",
    over_issue_accepted: "Over-issue accepted", movement_log_wrong: "Movement log wrong",
    low_stock_warning_missing: "Low-stock warning missing", low_stock_warning_unexpected: "Unexpected low-stock warning",
    other: "Other problem" };
  // What drove the run, decided by the server from the run's spec.json. Only a real model is called live.
  var KINDS = {
    live: { flag: "Live", ended: "Live run, ended", chip: "" },
    recorded: { flag: "Replay", ended: "Replay, ended", chip: "Replay of recorded answers", band: "Replay of a recorded run. Not a live model." },
    scripted: { flag: "Scripted", ended: "Scripted, ended", chip: "Scripted test answers", band: "Scripted test answers. Not a model." },
    script: { flag: "Script", ended: "Script, ended", chip: "", band: "A Playwright script, slowed down." },
    unknown: { flag: "Run", ended: "Run, ended", chip: "" }
  };
  var JUDGES = { oracle: "the oracle", model: "the model", script: "the script's assertions" };
  var NO_VERDICT = { model_unreachable: "The model's answer could not be read, twice.",
    step_retries_exhausted: "A step failed too often.", timeout: "The time for the test ran out.",
    step_limit: "The agent needed too many steps.", not_carried_out: "The test was not really carried out.",
    startup: "The run could not start.", harness: "The test harness failed.",
    crashed: "The worker stopped unexpectedly.", killed: "The run took too long and was stopped." };

  var ICON = {
    agent: '<svg width="15" height="18" viewBox="0 0 26 30" aria-hidden="true"><path d="M3 2 L3 24 L8.8 18.4 L12.6 27 L16.4 25.3 L12.7 16.9 L20.6 16.9 Z" fill="#1D232A"/></svg>',
    oracle: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" aria-hidden="true"><ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/></svg>',
    script: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 6l-6 6 6 6M16 6l6 6-6 6"/></svg>',
    click: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#1D232A" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M5 3l12 6.5-5.2 1.3L9.5 16z"/><path d="M12 11l5 5"/></svg>',
    type: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#1D232A" stroke-width="1.8" aria-hidden="true"><rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h1M10 10h1M14 10h1M18 10h0M7 14h10"/></svg>',
    select: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#1D232A" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9h10M7 13h10M7 17h6"/></svg>',
    back: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#1D232A" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>'
  };

  var els = {
    messages: document.getElementById("messages"), frame: document.getElementById("frame"),
    waiting: document.getElementById("waiting"), lamp: document.getElementById("lamp"),
    clock: document.getElementById("clock"), scenario: document.getElementById("scenario"),
    instruction: document.getElementById("instruction"), chips: document.getElementById("chips"),
    addr: document.getElementById("addr"), flag: document.getElementById("flag"), kind: document.getElementById("kind"),
    progress: document.getElementById("progress"), stop: document.getElementById("stop")
  };
  var state = { start: null, end: null, finished: false };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function clockText(seconds) {
    seconds = Math.max(0, Math.round(seconds));
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }

  function since(event) {
    return state.start && event && event.at ? '<span class="time">' + clockText(event.at - state.start) + "</span>" : "";
  }

  function avatar(kind) {
    return '<span class="avatar ' + kind + '">' + ICON[kind] + "</span>";
  }

  // ---- what one action says ----------------------------------------------------------------
  function actionText(e) {
    var target = esc(e.target || "the page");
    var value = esc(e.value || "");
    switch (e.action) {
      case "click": return ICON.click + "<span>Click <b>" + target + "</b></span>";
      case "type": return ICON.type + "<span>Type <b>" + value + "</b> into " + target + "</span>";
      case "select": return ICON.select + "<span>Choose <b>" + value + "</b> in " + target + "</span>";
      case "press": return ICON.type + "<span>Press <b>" + (value || "Enter") + "</b></span>";
      case "back": return ICON.back + "<span>Go back to the previous page</span>";
      default: return ICON.click + "<span>" + esc(e.verb || e.action) + " " + value + "</span>";
    }
  }

  function reaction(e, entry) {
    if (!entry) return "";
    if (entry.outcome === "error") {
      return '<p class="reaction warn">That did not work (' + esc(entry.error) + "). The agent tries again.</p>";
    }
    var result = String(entry.result || "");
    var opened = /it is now "(.*)"/.exec(result);
    if (opened) return '<p class="reaction">Opened ' + esc(opened[1].replace(/\s*·\s*Mini MES$/, "")) + "</p>";
    if (/submitted/.test(result)) return '<p class="reaction warn">' + esc(result) + "</p>";
    if (e.action === "click" && /no visible change/.test(result)) return '<p class="reaction">Nothing changed on the page</p>';
    return "";
  }

  // ---- the log as a list of messages, rebuilt from the run on every poll -------------------
  function messages(run) {
    var list = [];
    var events = run.events || [];
    var trace = {};
    (run.trace || []).forEach(function (t) { trace[t.step + "-" + t.attempt] = t; });
    var acted = {};
    events.forEach(function (e) { if (e.type === "action") acted[e.step + "-" + e.attempt] = true; });
    var start = events.filter(function (e) { return e.type === "start"; })[0];
    var judge = null, last = events[events.length - 1];

    if (start) {
      list.push({ key: "task", cls: "task", html:
        '<div class="bubble"><div class="who"><b>Test bench</b>' + since(start) + "</div>" +
        '<p class="instruction-text">' + esc(start.instruction) + "</p>" +
        '<p class="before">Starting state: ' + esc(start.precondition) + "</p></div>" });
      if (start.approach === "playwright_baseline") {
        list.push({ key: "script-note", cls: "note", html: avatar("script") +
          '<div class="bubble"><p>The Playwright script follows fixed steps and selectors written by hand. ' +
          "It is slowed down here so you can follow it.</p></div>" });
      }
    }

    events.forEach(function (e) {
      var key = e.step + "-" + e.attempt;
      if (e.type === "thinking" && trace[key] && trace[key].outcome === "error" && !acted[key]) {
        list.push({ key: "e-" + key, cls: "note", html: avatar("agent") +
          '<div class="bubble"><p>The model\'s answer could not be used (' + esc(trace[key].error) +
          "). Asking again.</p></div>" });
      }
      if (e.type === "action") {
        list.push({ key: "a-" + key, cls: "agent", html: avatar("agent") +
          '<div class="bubble"><div class="who"><span><b>Agent</b><span class="step">Step ' + e.step +
          (e.attempt > 1 ? "." + e.attempt : "") + "</span></span>" + since(e) + "</div>" +
          "<p>" + esc(e.thought) + '</p><div class="act">' + actionText(e) + "</div></div>" +
          reaction(e, trace[key]) });
      }
      if (e.type === "done") {
        var claim = e.claim && e.claim.claim ? " · " + esc(CLAIMS[e.claim.claim] || e.claim.claim) : "";
        list.push({ key: "d-" + e.step, cls: "agent", html: avatar("agent") +
          '<div class="bubble"><div class="who"><span><b>Agent</b><span class="step">Step ' + e.step +
          "</span></span>" + since(e) + "</div><p>" + esc(e.thought) + "</p>" +
          '<span class="says ' + esc(e.verdict) + '">Says ' + esc(e.verdict) + claim + "</span></div>" });
      }
      if (e.type === "judging") judge = e.judge;
    });

    if (!run.finished) {
      if (last && last.type === "thinking") {
        list.push({ key: "typing", cls: "typing", html: avatar("agent") +
          '<div class="bubble"><span class="dots"><i></i><i></i><i></i></span>Looking at the page, deciding step ' +
          last.step + "</div>" });
      } else if (last && last.type === "judging" && judge === "oracle") {
        list.push({ key: "typing", cls: "typing", html: avatar("oracle") +
          '<div class="bubble"><span class="dots"><i></i><i></i><i></i></span>Checking the database, the API and the page</div>' });
      } else if (!last || last.type === "start") {
        list.push({ key: "typing", cls: "typing", html: avatar(start && start.approach === "playwright_baseline" ? "script" : "agent") +
          '<div class="bubble"><span class="dots"><i></i><i></i><i></i></span>Opening the mini MES</div>' });
      }
      return list;
    }

    var oracle = run.oracle_verdict;
    if (oracle) {
      // The scenario's own expectations say it most plainly; the general rules only if none failed.
      var failed = (oracle.checks || []).filter(function (c) { return !c.passed && c.detail; });
      var expected = failed.filter(function (c) { return String(c.id).indexOf("EXP") === 0; });
      var items = "";
      (expected.length ? expected : failed).forEach(function (c) {
        items += "<li>" + esc(c.detail.replace(/,? rules give/, ", should be")) + "</li>";
      });
      if (oracle.verdict === "PASS") items = '<li class="ok">Every business rule holds.</li>';
      if (oracle.verdict === "INCONCLUSIVE") items = "<li>" + esc(oracle.reason) + "</li>";
      list.push({ key: "oracle", cls: "oracle", html: avatar("oracle") +
        '<div class="bubble"><div class="who"><b>Oracle</b><span>' +
        (run.judge === "oracle" ? "gives the verdict" : "for scoring only") + "</span></div>" +
        "<p>I checked the database, the API and the page.</p>" + '<ul class="checks">' + items + "</ul></div>" });
    }

    var verdict = run.verdict || run.status;
    var tone = verdict === "PASS" || verdict === "FAIL" ? verdict : "other";
    var big, by;
    if (verdict === "PASS" || verdict === "FAIL" || verdict === "INCONCLUSIVE") {
      big = "<strong>" + esc(verdict) + "</strong>" +
        (run.claim && run.claim.claim ? '<span class="claim">' + esc(CLAIMS[run.claim.claim] || run.claim.claim) + "</span>" : "");
      by = "Verdict by " + esc(JUDGES[run.judge] || "the judge");
    } else if (verdict === "cancelled") {
      big = "<strong>Stopped</strong>";
      by = "The run was stopped before it had a verdict.";
    } else {
      big = "<strong>No verdict</strong>";
      by = esc(NO_VERDICT[run.error_kind] || "The test was not carried out.");
    }
    var time = run.act_s != null ? Math.round(run.act_s) + " s" : "–";
    var cost = !run.calls ? "none" : run.cost_usd == null ? "unknown" : run.cost_usd === 0 ? "$0" : "$" + run.cost_usd.toFixed(4);
    list.push({ key: "verdict", cls: "end", html:
      '<div class="verdict ' + tone + '"><div class="big">' + big + '</div><p class="by">' + by + "</p>" +
      '<dl class="stats"><div><dt>Steps</dt><dd>' + esc(run.steps || 0) + "</dd></div>" +
      "<div><dt>Time</dt><dd>" + time + "</dd></div><div><dt>Model calls</dt><dd>" + esc(run.calls || 0) +
      "</dd></div><div><dt>Cost</dt><dd>" + cost + "</dd></div></dl></div>" });
    return list;
  }

  // The log follows the run, unless the viewer has just scrolled it themselves.
  var touched = 0;
  ["wheel", "touchmove", "keydown"].forEach(function (name) {
    els.messages.addEventListener(name, function () { touched = Date.now(); }, { passive: true });
  });

  function render(list) {
    var box = els.messages;
    var added = false;
    list.forEach(function (m, i) {
      var child = box.children[i];
      if (child && child.dataset.key === m.key) {
        if (child.dataset.html !== m.html) { child.innerHTML = m.html; child.dataset.html = m.html; }
        return;
      }
      var li = document.createElement("li");
      li.className = "msg " + m.cls + " enter";
      li.dataset.key = m.key;
      li.dataset.html = m.html;
      li.innerHTML = m.html;
      li.addEventListener("animationend", function () { li.classList.remove("enter"); }, { once: true });
      box.insertBefore(li, child || null);
      added = true;
    });
    while (box.children.length > list.length) box.removeChild(box.lastChild);
    if (added && Date.now() - touched > 5000) box.scrollTo({ top: box.scrollHeight });
  }

  function header(run) {
    var events = run.events || [];
    var start = events.filter(function (e) { return e.type === "start"; })[0];
    var kind = KINDS[run.kind] || KINDS.unknown;
    stage.dataset.kind = KINDS[run.kind] ? run.kind : "unknown";
    els.flag.textContent = run.finished ? kind.ended : kind.flag;
    els.flag.classList.toggle("ended", Boolean(run.finished));
    els.flag.hidden = false;
    els.kind.textContent = kind.band || "";
    els.kind.hidden = !kind.band;
    if (start) {
      state.start = start.at;
      els.scenario.textContent = start.scenario;
      els.instruction.textContent = start.instruction;
      var chips = [APPROACHES[start.approach] || start.approach,
        start.defect_state === "defect" ? "Defect on" : "Defect off"];
      if (start.model) chips.push(start.replay ? kind.chip || "Stored answers" : start.model.replace(/^.*\//, ""));
      var html = chips.map(function (c, i) {
        return "<li" + (i === 1 && start.defect_state === "defect" ? ' class="defect"' : "") + ">" + esc(c) + "</li>";
      }).join("");
      if (els.chips.innerHTML !== html) els.chips.innerHTML = html;
    }
    var pages = events.filter(function (e) { return e.type === "thinking" && e.page && e.page.title; });
    if (pages.length) els.addr.textContent = pages[pages.length - 1].page.title;
    var steps = events.filter(function (e) { return e.step; });
    els.progress.textContent = steps.length ? "Step " + steps[steps.length - 1].step : "";
    if (run.finished) {
      var end = events.filter(function (e) { return e.type === "finished"; })[0] || events[events.length - 1];
      state.end = end ? end.at : null;
      var verdict = run.verdict || run.status;
      els.lamp.dataset.state = verdict === "PASS" || verdict === "FAIL" ? verdict : "other";
      if (els.stop) els.stop.hidden = true;
      if (els.frame.hidden) els.waiting.textContent = "This run has no picture.";
    }
  }

  setInterval(function () {
    if (!state.start) return;
    var now = state.end || Date.now() / 1000;
    els.clock.textContent = clockText(now - state.start);
  }, 250);

  // ---- polling ------------------------------------------------------------------------------
  function poll() {
    fetch("/api/live/" + base, { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (run) {
        if (!run) { setTimeout(poll, 2000); return; }
        header(run);
        render(messages(run));
        // The verdict comes a moment before the run's last save (cost, time): keep asking until then.
        state.finished = run.phase === "done" || run.phase === "not started";
        if (!state.finished) setTimeout(poll, 400);
      })
      .catch(function () { setTimeout(poll, 2000); });
  }

  // The next picture is asked for as soon as one arrives: the server answers when a newer one exists.
  var version = "0", shown = null;
  function frames() {
    fetch("/live-frame/" + base + "?after=" + version, { cache: "no-store" })
      .then(function (r) {
        if (r.status === 200) {
          version = r.headers.get("X-Frame-Version") || version;
          return r.blob().then(function (blob) {
            var url = URL.createObjectURL(blob);
            els.frame.onload = function () { if (shown) URL.revokeObjectURL(shown); shown = url; };
            els.frame.src = url;
            els.frame.hidden = false;
            els.waiting.hidden = true;
            frames();
          });
        }
        if (r.status === 204 && state.finished) return null;   // the run is over and nothing new came
        setTimeout(frames, r.status === 204 ? 0 : 2000);
        return null;
      })
      .catch(function () { setTimeout(frames, 2000); });
  }

  poll();
  frames();
})();
