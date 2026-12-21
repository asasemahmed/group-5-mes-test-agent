"""The workspace in a real browser, fed with the mock-up's story: is everything visible, does the
cursor point at the right control, and does every state say what it must say?"""

import pytest

from src.dashboard.workspace import MOCK_STATES

SIZES = [(1280, 720), (1440, 900), (1920, 1080)]

WORDS = {   # design 4.4: what the video area and the band say in each state
    "ready": ["No session yet.", "Run test", "Start live session", "about $0.01"],
    "starting": ["Starting the browser and the mini MES"],
    "your_turn": ["Your turn", "Type a message or run a test."],
    "thinking": ["Waiting for the model", "Step 9"],
    "acting": ['Click "Issue spare part"', "Step 3"],
    "question": ["The agent asked you a question"],
    "oracle": ["The oracle checks", "Reading the database, the API and the page."],
    "verdict": ["Agent says", "PASS", "Oracle says", "FAIL", "Wrong balance", "BELT-010 stock is 6, expected 8", "The agent missed the bug"],
    "stopped": ["Stopped by you after step 4", "The browser stays where it is."],
    "error": ["No answer: the agent needed too many steps", "Run test again (fresh data)"],
    "offline": ["The model could not be reached", "Check the internet connection.", "Play the recorded run (replay)"],
    "limit": ["Stopped at $0.25", "No further request was sent", "Raise the limit to $0.50"],
    "lost": ["The session ended unexpectedly", "The program that ran the session stopped.", "Start live session"],
    "live_off": ["Live sessions are switched off", "until the price check has passed", "The live agent is not released yet."],
    "no_key": ["No API key", "OPENROUTER_API_KEY", "The live agent needs the key.", "Play the recorded run (replay)"],
    "busy": ["A benchmark is running", "A live session can start when it has ended."],
}
LAMP = {"thinking": "Model", "acting": "Browser", "oracle": "Oracle", "your_turn": "You", "question": "You", "verdict": "You"}

# Returns what is wrong with the layout, as a list of sentences.
LAYOUT = """() => {
  const wrong = [], W = innerWidth, H = innerHeight, near = 1.5;
  const shown = (el) => el && el.getClientRects().length > 0;
  const name = (el) => (el.id ? '#' + el.id : el.tagName + '.' + el.className) + ' "' + el.textContent.trim().slice(0, 30) + '"';
  const inside = (el, box, where) => {
    const r = el.getBoundingClientRect();
    if (r.left < box.left - near || r.top < box.top - near || r.right > box.right + near || r.bottom > box.bottom + near)
      wrong.push(name(el) + ' is not inside ' + where);
  };
  const view = { left: 0, top: 0, right: W, bottom: H };
  if (document.documentElement.scrollHeight > H || document.body.scrollHeight > H) wrong.push('the page is taller than the window');
  if (document.documentElement.scrollWidth > W) wrong.push('the page is wider than the window');
  for (const selector of ['.window', '.testline', '.band', '#text', '#send', '.setup', '#cursor'])
    { const el = document.querySelector(selector); if (shown(el)) inside(el, view, 'the window'); }

  // nothing sticks out of its own area, and only texts that can be read in full elsewhere may be cut
  const cut = ['detail', 'reason', 'model', 'case-title'], areas = ['.bar', '.testline', '.band', '.setup', '.composer', '.cover'];
  for (const selector of areas) {
    const area = document.querySelector(selector);
    if (!shown(area)) continue;
    const box = area.getBoundingClientRect();
    for (const el of area.querySelectorAll('*')) {
      // the headline's own line cuts it with an ellipsis; its full text is in the chat and in the title
      if (!shown(el) || el.closest('.who, #headline, .speed input, option, svg')) continue;
      inside(el, box, selector);
      // only an element that hides what does not fit can cut a text (Windows' font is taller than a tight line)
      const style = getComputedStyle(el);
      if (!cut.includes(el.id) && !el.matches('.headline, select, input') && style.display !== 'inline'
          && ((style.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1)
              || (style.overflowY !== 'visible' && el.scrollHeight > el.clientHeight + 2))) wrong.push(name(el) + ' is cut');
    }
  }
  const list = document.querySelector('#messages');
  if (list.scrollWidth > list.clientWidth) wrong.push('the chat is too wide');

  // the tip of the cursor lies on the control it uses
  const ring = document.querySelector('#ring'), cursor = document.querySelector('#cursor');
  if (shown(ring)) {
    const r = ring.getBoundingClientRect(), c = cursor.getBoundingClientRect();
    if (c.left < r.left || c.left > r.right || c.top < r.top || c.top > r.bottom) wrong.push('the cursor is beside its target');
    inside(ring, document.querySelector('.screen').getBoundingClientRect(), 'the video');
  }
  return wrong;
}"""


@pytest.fixture(scope="module")
def context(browser):
    context = browser.new_context(reduced_motion="reduce")   # no waiting for the cursor to arrive
    yield context
    context.close()


@pytest.fixture
def page(context):
    page = context.new_page()
    page.errors = []
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.on("console", lambda message: page.errors.append(message.text) if message.type == "error" else None)
    yield page
    page.close()
    assert page.errors == []


def look(page, url, state, size=(1440, 900)):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.goto(f"{url}/mockup?state={state}")
    return page


def test_the_mock_up_leads_to_the_real_workspace(page, dashboard_url):
    look(page, dashboard_url, "your_turn")
    page.fill("#text", "Which parts are low?")
    page.click("#send")
    assert "sample story without a model" in page.inner_text("#messages")
    page.get_by_role("link", name="Open the live workspace").click()
    page.wait_for_url(f"{dashboard_url}/")
    assert page.locator("#player").count() == 0


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_every_moment_of_the_story_fits(page, dashboard_url, size):
    look(page, dashboard_url, "story", size)
    moments = int(page.inner_text("#place").split(" of ")[1])
    assert moments > 30
    rings, wrong = 0, {}
    for moment in range(1, moments + 1):
        if found := page.evaluate(LAYOUT):
            wrong[moment] = found
        rings += page.locator("#ring").is_visible()
        if moment < moments:
            page.click("#next")
    assert wrong == {}
    assert rings == 12   # one per action
    page.click("#back")
    assert page.inner_text("#place") == f"{moments - 1} of {moments}"


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_every_state_fits_and_says_what_it_must(page, dashboard_url, size):
    wrong = {}
    for state in MOCK_STATES:
        look(page, dashboard_url, state, size)
        if found := page.evaluate(LAYOUT):
            wrong[state] = found
        text = page.inner_text(".stage") + "\n" + page.inner_text(".band")
        assert [w for w in WORDS.get(state, []) if w not in text] == [], state
        if state in LAMP:
            assert page.locator("#tower .on").all_inner_texts() == [LAMP[state]], state
        assert page.locator(".app button.go:visible:enabled").count() <= 1, state
    assert wrong == {}


def test_a_wide_system_font_still_fits_the_smallest_window(browser, dashboard_url):
    """The page uses the system's font, and the one of many Linux systems is much wider than the Mac's."""
    context = browser.new_context(reduced_motion="reduce", viewport={"width": 1180, "height": 680})
    context.add_init_script("""addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style');
      style.textContent = '* { font-family: Verdana, "DejaVu Sans", sans-serif !important }';
      document.head.append(style);
    })""")
    page = context.new_page()
    for state in MOCK_STATES:
        page.goto(f"{dashboard_url}/mockup?state={state}")
        assert page.evaluate(LAYOUT) == [], state
    context.close()


def test_long_texts_are_cut_only_where_the_full_text_is_elsewhere(page, dashboard_url):
    look(page, dashboard_url, "long_text", (1280, 720))
    reason = page.locator("#reason")
    assert reason.evaluate("el => el.scrollWidth > el.clientWidth")   # one line, cut with "…"
    assert "exactly one accepted request" in reason.get_attribute("title")
    page.locator(".steps summary").last.click()
    assert "the list of issued parts" in page.locator(".steps .thought").last.inner_text()
    for _ in range(12):                                               # back to a moment with a thought in the band
        page.click("#back")
        if page.locator("#ring").is_visible():
            break
    box = page.locator("#detail").evaluate("el => [el.clientHeight, parseFloat(getComputedStyle(el).lineHeight)]")
    assert box[0] <= 2 * box[1] + 1


@pytest.mark.parametrize("agent, oracle, claim_true, sentence", [
    ("PASS", "PASS", None, "Both say this case is right"),
    ("PASS", "FAIL", None, "The agent missed the bug"),
    ("FAIL", "FAIL", True, "The agent found the bug"),
    ("FAIL", "FAIL", False, "The agent reported a problem that is not confirmed"),
    ("FAIL", "PASS", False, "The agent reported a bug, the oracle found none"),
    (None, "FAIL", None, ""), ("PASS", "INCONCLUSIVE", None, "")])
def test_one_sentence_puts_the_two_verdicts_together(page, dashboard_url, agent, oracle, claim_true, sentence):
    look(page, dashboard_url, "oracle", (1280, 720))
    page.evaluate("""([agent, oracle, claim_true]) => {
      const story = window.MOCK_STORY, find = (type) => story.find((e) => e.type === type), W = window.Workspace;
      const check = { ...find('oracle').case, verdict: oracle, claim_true };
      W.apply({ ...find('reply'), verdict: agent });
      W.apply({ ...find('oracle'), agent_verdict: agent, case: check });
      W.apply(find('turn_ended'));
      W.render();
    }""", [agent, oracle, claim_true])
    assert page.inner_text("#compare") == sentence and page.evaluate(LAYOUT) == []
    assert page.inner_text("#agent-plate").split() == (["Agent", "says", agent] if agent else ["Agent", "gave", "no", "verdict"])


def test_a_message_queued_during_a_test_changes_nothing_about_the_test(page, dashboard_url):
    look(page, dashboard_url, "acting")
    page.fill("#text", "And which parts are low?")
    page.keyboard.press("Enter")
    page.evaluate("""() => {
      const story = window.MOCK_STORY, W = window.Workspace;
      const from = story.filter((e) => e.type === 'action')[2].n, to = story.find((e) => e.type === 'turn_ended').n;
      story.filter((e) => e.n > from && e.n <= to).forEach(W.apply);
      W.render();
    }""")
    assert page.inner_text("#compare") == "The agent missed the bug"            # still the end of a test
    assert page.locator(".steps").count() == 1 and page.locator(".steps li").count() == 11
    assert page.locator(".messages > li").last.inner_text() == "And which parts are low?\nQueued"
    page.evaluate("""() => {
      const W = window.Workspace, text = 'And which parts are low?';
      W.apply({ type: 'turn_started', turn: 2, source: 'chat', text, command: text, at: 60 });
      W.apply({ type: 'turn_ended', turn: 2, status: 'done', steps: 0, submitted: false, spent_usd: 0.007 });
      W.render();
    }""")
    assert page.locator(".user").count() == 1 and "Queued" not in page.inner_text(".messages")
    assert not page.locator("#result").is_visible() and "Your turn" in page.inner_text(".band")


@pytest.mark.parametrize("event", ["case", "chat"])
def test_data_that_could_not_be_read_is_never_shown_as_right(page, dashboard_url, event):
    look(page, dashboard_url, "oracle")
    page.evaluate("""(event) => {
      const W = window.Workspace, oracle = window.MOCK_STORY.find((e) => e.type === 'oracle');
      const data = { status: 'unreadable', reason: 'the API did not answer', lines: [] };
      W.apply({ ...oracle, case: event === 'case' ? oracle.case : null, data });
      W.render();
    }""", event)
    card = page.locator(".card").last.inner_text()
    assert "The data could not be read: the API did not answer" in card
    assert "every rule holds" not in card and "No other findings" not in card


def test_a_small_window_shows_one_sentence(page, dashboard_url):
    look(page, dashboard_url, "story", (1100, 700))
    assert page.inner_text("body").strip() == "Make the window larger to use the workspace."


def test_messages_run_in_the_direction_of_their_language(page, dashboard_url):
    look(page, dashboard_url, "story")
    for _ in range(40):
        if page.locator("#next").is_disabled():
            break
        page.click("#next")
    assert page.locator(".user .text").evaluate_all("els => els.map((el) => getComputedStyle(el).direction)") == ["ltr", "rtl"]
    for text, direction in (("Issue 2 belts", "ltr"), ("اصرف 2 سيور", "rtl")):
        page.fill("#text", text)
        assert page.locator("#text").evaluate("el => getComputedStyle(el).direction") == direction


def test_nothing_moves_when_the_system_asks_for_less_motion(page, dashboard_url):
    look(page, dashboard_url, "acting")
    assert page.evaluate("document.getAnimations().length") == 0
    assert page.locator("#cursor").evaluate("el => getComputedStyle(el).transitionDuration") in ("0s", "0s, 0s")


def test_play_runs_the_story_and_the_next_moment_comes_by_itself(page, dashboard_url):
    look(page, dashboard_url, "story")
    page.check("#speed input[value=fast]", force=True)
    page.click("#play")
    page.locator("#ring").wait_for(state="visible", timeout=8000)
    assert page.inner_text("#play") == "Pause"
    page.click("#play")
    place = page.inner_text("#place")
    page.wait_for_timeout(400)
    assert page.inner_text("#place") == place and page.inner_text("#play") == "Play"
    page.click("#back", timeout=1000)                                 # Back works from where Play stopped
    assert page.inner_text("#place") != place


def test_the_setup_shows_every_case_and_follows_the_numbers(page, dashboard_url):
    look(page, dashboard_url, "setup", (1280, 720))
    cases, expect = page.locator("#cases button"), page.locator("#expect")
    assert cases.count() == 10
    assert expect.inner_text() == "Rules expect: accepted, stock 8, no warning"
    cases.filter(has_text="Closed work order").click()
    assert page.input_value("[name=part_id]") == "MOT-001" and page.input_value("[name=status]") == "CLOSED"
    assert expect.inner_text() == "Rules expect: rejected, stock 4, no warning"
    page.select_option("[name=status]", "OPEN")
    page.fill("[name=qty]", "3")
    page.keyboard.press("Tab")
    assert expect.inner_text() == "Rules expect: accepted, stock 1, low-stock warning"
    assert page.locator("#cases [aria-selected=true]").count() == 0   # no longer one of the ready cases
    page.click("#apply")
    assert "Custom (from Closed work order)" in page.inner_text(".testline") and not page.locator("#setup").is_visible()


def test_a_number_out_of_range_is_never_used(page, dashboard_url):
    look(page, dashboard_url, "setup")
    page.fill("[name=stock]", "5000")
    page.click("#apply")
    assert page.locator("#setup").is_visible() and "5000" not in page.inner_text(".testline")


def test_an_example_only_fills_the_field_and_enter_sends(page, dashboard_url):
    look(page, dashboard_url, "your_turn")
    page.locator(".start-with button").first.click()
    assert page.input_value("#text") == "Which parts are low on stock?" and page.locator(".user").count() == 0
    page.keyboard.press("Enter")
    assert page.locator(".user").inner_text() == "Which parts are low on stock?" and page.input_value("#text") == ""


def test_text_is_never_read_as_html(page, dashboard_url):
    look(page, dashboard_url, "your_turn")
    page.fill("#text", "<img src=x onerror=alert(1)><b>bold</b>")
    page.keyboard.press("Enter")
    assert page.locator(".user .text").inner_text() == "<img src=x onerror=alert(1)><b>bold</b>"
    assert page.locator(".user img, .user b").count() == 0


def test_the_dark_theme_is_kept(page, dashboard_url):
    look(page, dashboard_url, "verdict")
    page.click("#theme")
    page.reload()
    assert page.locator("html").get_attribute("data-theme") == "dark" and page.inner_text("#theme") == "Light"
    page.click("#theme")


# ---- for everybody: contrast and keyboard ------------------------------------------------------------------

# Every visible text with less contrast than 4.5 to 1 against what is really behind it (large text: 3 to 1).
CONTRAST = """() => {
  const parse = (text) => { const p = text.match(/[\\d.]+/g).map(Number); return [p[0], p[1], p[2], p[3] ?? 1]; };
  const over = (top, below) => [0, 1, 2].map((i) => top[i] * top[3] + below[i] * (1 - top[3])).concat(1);
  const light = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const weak = new Set(), walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const el = walker.currentNode.parentElement;
    if (!walker.currentNode.textContent.trim() || !el.getClientRects().length || el.closest('.who, option, script, svg, :disabled')) continue;
    const behind = []; let see = 1;
    for (let at = el; at; at = at.parentElement) {
      const style = getComputedStyle(at);
      see *= Number(style.opacity);
      behind.unshift(parse(style.backgroundColor));
    }
    const ground = behind.reduce((below, top) => over(top, below), [255, 255, 255, 1]);
    const style = getComputedStyle(el), ink = parse(style.color);
    const seen = over([ink[0], ink[1], ink[2], ink[3] * see], ground);
    const [a, b] = [light(seen), light(ground)].sort((x, y) => y - x), ratio = (a + 0.05) / (b + 0.05);
    const size = parseFloat(style.fontSize), large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5)) weak.add(`${el.className || el.id || el.tagName} "${el.textContent.trim().slice(0, 24)}" ${ratio.toFixed(2)}`);
  }
  return [...weak];
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_text_has_enough_contrast(page, dashboard_url, theme):
    page.add_init_script(f"localStorage.setItem('workspace-theme', '{theme}')")
    weak = {}
    for state in MOCK_STATES:
        look(page, dashboard_url, state)
        assert page.evaluate("document.documentElement.dataset.theme || 'light'") == theme
        if found := page.evaluate(CONTRAST):
            weak[state] = found
    assert weak == {}
    page.evaluate("document.querySelector('.composer').insertAdjacentHTML('beforeend', '<p style=\"color: #999; background: #aaa\">weak</p>')")
    assert len(page.evaluate(CONTRAST)) == 1


@pytest.mark.parametrize("state", ["ready", "setup", "verdict", "limit"])
def test_every_control_is_reached_with_the_keyboard_and_shows_it(page, dashboard_url, state):
    look(page, dashboard_url, state)
    name = "(el) => el.id || el.getAttribute('aria-label') || el.name || el.textContent.trim().slice(0, 30)"
    # one stop per group of radio buttons and one for a list of options: the arrow keys do the rest
    wanted = page.evaluate(f"""() => [...document.querySelectorAll('.app :is(a[href], button, select, input, textarea, [tabindex="0"])')]
        .filter((el) => el.getClientRects().length && !el.disabled && el.tabIndex >= 0 && (el.type !== 'radio' || el.checked)).map({name})""")
    reached, invisible = [], []
    page.evaluate("document.activeElement.blur()")
    for _ in range(len(wanted) + 12):
        page.keyboard.press("Tab")
        found = page.evaluate(f"""() => {{ const el = document.activeElement; if (el === document.body) return null;
            const marked = [el, el.parentElement, el.closest('.composer')].some((at) => at && (getComputedStyle(at).outlineStyle !== 'none' || getComputedStyle(at).boxShadow !== 'none'));
            return [({name})(el), marked]; }}""")
        if found:
            reached.append(found[0])
            if not found[1]:
                invisible.append(found[0])
    assert [w for w in wanted if w not in reached] == [] and invisible == []
