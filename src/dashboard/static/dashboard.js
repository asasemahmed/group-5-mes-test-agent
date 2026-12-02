// Polls once a second while a run or a benchmark is in progress (design 6.9).
(function () {
  "use strict";

  var APPROACHES = { playwright_baseline: "Playwright baseline", pure_agent: "Pure agent",
    agent_with_verification: "Agent with verification" };

  function text(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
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

  function poll(url, render) {
    function tick() {
      fetch(url, { cache: "no-store" })
        .then(function (r) { return r.json(); })
        .then(function (data) { if (render(data)) setTimeout(tick, 1000); })
        .catch(function () { setTimeout(tick, 2000); });
    }
    tick();
  }

  var run = document.getElementById("run");
  if (run) {
    var shownSteps = -1;
    var wasRunning = false;
    poll("/api/runs/" + run.dataset.path, function (r) {
      var status = r.status && r.status !== "running" ? r.status : r.phase || "starting";
      if (r.scenario_id) {
        text("run-title", r.scenario_id + " · " + (APPROACHES[r.approach] || r.approach) + " · " + r.defect_state);
      }
      var badge = document.getElementById("status");
      badge.textContent = status;
      badge.className = "status s-" + status;
      text("verdict", r.verdict || "–");
      text("claim", r.claim ? r.claim.claim : "–");
      text("attempts", r.attempts);
      if (r.screenshot_url) {
        var img = document.getElementById("shot");
        var src = r.screenshot_url;
        if (img.getAttribute("src") !== src) img.setAttribute("src", src);
        img.hidden = false;
        text("shot-caption", r.latest_screenshot);
      }
      if (r.trace && r.trace.length !== shownSteps) {
        shownSteps = r.trace.length;
        var body = document.getElementById("steps");
        body.textContent = "";
        r.trace.forEach(function (t) {
          var tr = document.createElement("tr");
          cell(tr, t.step + (t.attempt > 1 ? "." + t.attempt : ""));
          cell(tr, t.thought);
          cell(tr, t.action, true);
          cell(tr, t.result || t.outcome);
          body.appendChild(tr);
        });
      }
      if (r.job_running) wasRunning = true;
      if (r.finished && !r.job_running) {
        if (wasRunning) window.location.reload(); // show the final details once
        return false;
      }
      return true;
    });
  }

  var exp = document.getElementById("experiment");
  if (exp) {
    var first = exp.dataset.status;
    if (first === "running" || first === "starting") {
      poll("/api/experiments/" + exp.dataset.path, function (e) {
        text("exp-terminal", e.terminal);
        text("exp-planned", e.planned);
        text("exp-pending", e.pending);
        var badge = document.getElementById("exp-status");
        if (badge) { badge.textContent = e.status; badge.className = "status s-" + e.status; }
        var meter = document.getElementById("exp-meter");
        if (meter && e.planned) meter.style.width = (100 * e.terminal / e.planned).toFixed(1) + "%";
        if (!badge && e.planned) { window.location.reload(); return false; } // the manifest is written now
        if (e.status !== "running" && e.status !== "starting") {
          window.location.reload();
          return false;
        }
        return true;
      });
    }
  }
})();
