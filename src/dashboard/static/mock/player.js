// The controls of the mock-up: plays the sample events into the same page code the live session
// will use. Next and Back go from one moment to the next, Play runs in the story's own time.
// Keys: right and left arrow, space for Play, H hides the controls.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const W = window.Workspace, SPEED = { slow: 0.5, normal: 1, fast: 2 };
  let events = [], stops = [], place = 0, now = 0, playing = null;

  W.useSources(window.MOCK_SOURCES);
  W.useClock(() => now + (playing ? (performance.now() - playing.from) / 1000 * playing.speed : still()));
  const still = () => (W.state.phase === "thinking" ? 1.2 : W.state.since == null ? 0 : 0.6);   // a timer that stands is no use

  // A moment is the last event of those that happen at the same time; a page that only reacted is not one.
  function moments(list) {
    return list.map((e, i) => i).filter((i) => (i === list.length - 1 || list[i + 1].at > list[i].at) && list[i].type !== "result");
  }

  function showPlace() {
    $("place").textContent = `${place + 1} of ${stops.length}`;
    $("back").disabled = place === 0;
    $("next").disabled = place === stops.length - 1;
  }

  function go(to) {
    place = Math.max(0, Math.min(to, stops.length - 1));
    W.reset();
    events.slice(0, stops[place] + 1).forEach(W.apply);
    now = events[stops[place]].at;
    W.render();
    showPlace();
  }

  function pause() {
    if (playing) { clearTimeout(playing.timer); now += (performance.now() - playing.from) / 1000 * playing.speed; }
    playing = null;
    $("play").textContent = "Play";
  }

  function play() {
    pause();
    if (place === stops.length - 1) go(0);
    playing = { from: performance.now(), speed: SPEED[W.state.pace] || 1 };
    now = events[stops[place]].at;
    $("play").textContent = "Pause";
    let next = stops[place] + 1;
    const step = () => {
      const time = now + (performance.now() - playing.from) / 1000 * playing.speed;
      while (next < events.length && events[next].at <= time) W.apply(events[next++]);
      W.render();
      while (place < stops.length - 1 && stops[place + 1] < next) place += 1;
      showPlace();
      if (next >= events.length) { pause(); go(stops.length - 1); return; }
      playing.timer = setTimeout(step, 60);
    };
    step();
  }

  function open(name) {
    pause();
    events = window.MOCK_STATES[name][1]();
    stops = moments(events);
    go(name === "story" ? 0 : stops.length - 1);
    if (name === "setup") $("edit").click(); else W.openSetup(false);
    $("states").value = name;
    history.replaceState(null, "", `/mockup?state=${name}`);
  }

  const sample = (text) => { W.apply({ type: "notice", level: "info", text }); W.render(); };
  Object.assign(W.actions, {
    run(draft) {
      if (draft && draft.caseId !== "C2") { W.openSetup(false); sample("Mock-up: the sample story exists for the case Double deduction only. The real workspace runs every case."); return; }
      open("story"); play();
    },
    start: () => open("your_turn"),
    apply(draft) {
      W.apply({ type: "state_applied", setup: draft, expected: draft.expected, title: draft.title });
      W.openSetup(false); sample("The data was set again.");
    },
    stop: () => open("stopped"),
    end: () => open("ready"),
    retry: () => open("thinking"),
    raise() { W.apply({ type: "budget", spent_usd: W.state.spent, reserved_usd: 0, limit_usd: W.state.limit * 2 }); W.render(); },
    replay: () => sample("Mock-up: here the recorded run starts, labelled as a replay."),
    speed(pace) { const was = playing; pause(); W.apply({ type: "speed", pace }); W.render(); if (was) play(); },
    send(text) {
      if (["thinking", "acting"].includes(W.state.phase)) W.apply({ type: "queued", id: text, text });
      else {
        W.apply({ type: "turn_started", source: "chat", text, at: now });
        W.apply({ type: "turn_ended", status: "done", steps: 0, submitted: false, spent_usd: W.state.spent });
      }
      sample('This page is the mock-up: a sample story without a model. To talk to the agent, press "Open the live workspace" below.');
    },
  });

  for (const [name, [label]] of Object.entries(window.MOCK_STATES)) $("states").append(new Option(label, name));
  $("states").addEventListener("change", (event) => open(event.target.value));
  $("next").addEventListener("click", () => { pause(); go(place + 1); });
  $("back").addEventListener("click", () => { pause(); go(place - 1); });
  $("play").addEventListener("click", () => (playing ? pause() : play()));
  document.addEventListener("keydown", (event) => {
    if (event.target.closest("input, textarea, select, button") || event.metaKey || event.ctrlKey) return;
    if (event.key === "ArrowRight") { pause(); go(place + 1); }
    else if (event.key === "ArrowLeft") { pause(); go(place - 1); }
    else if (event.key === " ") { event.preventDefault(); if (playing) pause(); else play(); }
    else if (event.key.toLowerCase() === "h") $("player").hidden = !$("player").hidden;
  });

  open(new URLSearchParams(location.search).get("state") || "story");
})();
