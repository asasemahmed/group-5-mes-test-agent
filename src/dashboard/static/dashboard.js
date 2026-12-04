// Polls once a second while a run or a benchmark is in progress (design 6.9).
(function () {
  "use strict";

  var APPROACHES = { playwright_baseline: "Playwright baseline", pure_agent: "Pure agent",
    agent_with_verification: "Agent with verification" };

  function text(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  // A folder name may hold characters that mean something in a URL.
  function encodePath(path) {
    return String(path).split("/").map(encodeURIComponent).join("/");
  }

  function cell(row, value, code) {
    var td = document.createElement("td");
    if (code) {
      var c = document.createElement("code");
      c.textContent = value || "";
      td.appendChild(c);
    } else {
      td.textContent = value || "";
    }
    row.appendChild(td);
  }

  // render(data) returns true to go on. Polling ends when the page is gone (404); after
  // five minutes, or after an error, it slows down instead of asking every second for ever.
  function poll(url, render) {
    var ticks = 0;
    function again(ms) { setTimeout(tick, ms); }
    function tick() {
      ticks += 1;
      fetch(url, { cache: "no-store" })
        .then(function (r) {
          if (r.status === 404) return null;
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        })
        .then(function (data) { if (data && render(data)) again(ticks > 300 ? 5000 : 1000); })
        .catch(function () { again(5000); });
    }
    tick();
  }

  // ---- run page -------------------------------------------------------------------------
  var run = document.getElementById("run");
  if (run) {
    var shownSteps = -1;
    var sawUnfinished = false;
    poll("/api/runs/" + encodePath(run.dataset.path), function (r) {
      var status = r.status && r.status !== "running" ? r.status : r.phase || "starting";
      if (r.scenario_id) {
        text("run-title", r.scenario_id + " · " + (APPROACHES[r.approach] || r.approach) + " · " + r.defect_state);
      }
      var badge = document.getElementById("status");
      badge.textContent = status;
      badge.className = "status s-" + status;
      text("verdict", r.verdict || "–");
      text("claim", r.claim && r.claim.claim ? r.claim.claim : "–");
      text("judge", r.judge || "–");
      text("attempts", r.attempts);
      if (r.latest_screenshot) {
        var img = document.getElementById("shot");
        var src = "/files/" + encodePath(r.path) + "/screenshots/" + encodeURIComponent(r.latest_screenshot);
        if (img.getAttribute("src") !== src) img.setAttribute("src", src);
        img.hidden = false;
        text("shot-caption", r.latest_screenshot);
      }
      var now = document.getElementById("now");
      var last = r.trace && r.trace.length ? r.trace[r.trace.length - 1] : null;
      if (now) {
        now.hidden = !(last && !r.finished);
        if (last) {
          text("now-step", "Now, step " + (last.step || "") + ":");
          text("now-thought", last.thought || "");
          text("now-action", last.action || "");
        }
      }
      if (r.trace && r.trace.length !== shownSteps) {
        shownSteps = r.trace.length;
        var body = document.getElementById("steps");
        body.textContent = "";
        r.trace.forEach(function (t) {
          var tr = document.createElement("tr");
          cell(tr, (t.step || "") + (t.attempt > 1 ? "." + t.attempt : ""));
          cell(tr, t.thought);
          cell(tr, t.action, true);
          cell(tr, t.result || t.error || t.outcome);
          body.appendChild(tr);
        });
      }
      if (!r.finished || r.job_running) {
        sawUnfinished = true;
        return true;
      }
      if (sawUnfinished) window.location.reload(); // show the final details once
      return false;
    });
  }

  // ---- experiment page --------------------------------------------------------------------
  var exp = document.getElementById("experiment");
  if (exp && (exp.dataset.status === "running" || exp.dataset.status === "starting")) {
    var base = encodePath(exp.dataset.path);
    poll("/api/experiments/" + base, function (e) {
      var badge = document.getElementById("exp-status");
      if (!badge) { // the page was drawn before the manifest existed
        if (e.status !== "starting") { window.location.reload(); return false; }
        return true;
      }
      text("exp-terminal", e.terminal);
      text("exp-planned", e.planned);
      text("exp-pending", e.pending);
      badge.textContent = e.stopping ? "stopping" : e.status;
      badge.className = "status s-" + e.status;
      var meter = document.getElementById("exp-meter");
      if (meter && e.planned) meter.style.width = (100 * e.terminal / e.planned).toFixed(1) + "%";
      var list = document.getElementById("exp-running-list");
      if (list) {
        list.textContent = "";
        (e.running || []).forEach(function (id) {
          var a = document.createElement("a");
          a.href = "/runs/" + base + "/" + encodeURIComponent(id);
          a.textContent = id;
          list.appendChild(a);
        });
        document.getElementById("exp-running").hidden = !(e.running && e.running.length);
      }
      if (e.status !== "running" && e.status !== "starting") {
        window.location.reload(); // the summary is written: show it
        return false;
      }
      return true;
    });
  }

  // ---- questions before anything that costs money ------------------------------------------
  Array.prototype.forEach.call(document.querySelectorAll("form"), function (form) {
    form.addEventListener("submit", function (event) {
      var question = form.dataset.confirm;
      var mode = form.querySelector("input[name=mode]:checked");
      if (mode && mode.value === "live") question = "Start a benchmark with the live model? This costs money.";
      if (mode && mode.value === "scored") question = "Start the scored experiment (90 runs with the live model)? This costs money, and only an uninterrupted run can be published.";
      var fake = form.querySelector("input[name=fake]");
      var approach = form.querySelector("select[name=approach]");
      if (fake && !fake.checked && approach && approach.value !== "playwright_baseline") {
        question = "Start this run with the live model? This costs money.";
      }
      if (question && !window.confirm(question)) event.preventDefault();
    });
  });
})();
