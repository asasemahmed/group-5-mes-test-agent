import struct

from src.agent.observer import Observer, format_element


def jpeg_size(data: bytes) -> tuple[int, int]:
    """(width, height) from a JPEG's start-of-frame header."""
    i = 2
    while i < len(data):
        marker, length = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return width, height
        i += 2 + length
    raise ValueError("no frame header")


def by_name(observation, name):
    return next(e for e in observation.elements if e["name"] == name)


def test_issue_form_lists_labelled_controls_with_option_labels(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    obs = Observer(tmp_path / "run").observe(page, step=1, attempt=1)

    work_order = by_name(obs, "Work order")
    assert work_order["role"] == "combobox" and work_order["value"] == "Choose a work order"
    assert "WO-2026-0903 Repair Line 3 Belt Replacement" in work_order["options"]
    part = by_name(obs, "Spare part")
    assert part["role"] == "combobox" and "BELT-010 Conveyor Timing Belt Neoprene" in part["options"]
    assert by_name(obs, "Quantity")["role"] == "spinbutton"
    assert by_name(obs, "Issue part")["role"] == "button"
    assert by_name(obs, "Inventory")["role"] == "link"
    assert [e["ref"] for e in obs.elements] == list(range(1, len(obs.elements) + 1))


def test_hidden_elements_are_left_out(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/issue")
    page.evaluate("document.querySelector('#issue-submit').style.display = 'none'")
    obs = Observer(tmp_path / "run").observe(page, 1, 1)
    assert "Issue part" not in [e["name"] for e in obs.elements]


def test_the_text_sent_to_the_model_has_no_ids_or_test_ids(page, mes, tmp_path):
    for path in ["/inventory", "/issue", "/parts/SEN-015"]:
        page.goto(f"{mes.base_url}{path}")
        text = Observer(tmp_path / "run").observe(page, 1, 1).sent_text()
        for forbidden in ["data-testid", "part-row-", "low-stock-badge", "issue-submit", "work_order_id", "data-agent-ref", "#qty"]:
            assert forbidden not in text, (path, forbidden)


def test_image_mode_attaches_a_1280x800_jpeg_saved_per_step_and_attempt(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/inventory")
    observer = Observer(tmp_path / "run", mode="image")
    first, second = observer.observe(page, 2, 1), observer.observe(page, 2, 2)
    assert first.screenshot_path.endswith("s02_a1.jpg") and second.screenshot_path.endswith("s02_a2.jpg")
    assert first.image_jpeg[:2] == b"\xff\xd8"
    with open(first.screenshot_path, "rb") as f:
        assert jpeg_size(f.read()) == (1280, 800)


def test_text_mode_sends_no_image_but_keeps_the_screenshot(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/inventory")
    obs = Observer(tmp_path / "run", mode="text").observe(page, 1, 1)
    assert obs.image_jpeg is None
    assert (tmp_path / "run" / "screenshots" / "s01_a1.jpg").exists()
    assert "SEN-015" in obs.page_text and "Low stock" in obs.page_text


def test_long_pages_are_cut_off_and_flagged(page, mes, tmp_path):
    page.goto(f"{mes.base_url}/inventory")
    obs = Observer(tmp_path / "run", max_text_chars=60).observe(page, 1, 1)
    assert len(obs.page_text) == 60 and obs.text_truncated


def test_element_format():
    assert format_element({"ref": 7, "role": "spinbutton", "name": "Quantity", "value": ""}) == '[7] spinbutton "Quantity" value=""'
    assert format_element({"ref": 3, "role": "combobox", "name": "Part", "value": "A", "options": ["A", "B"]}) == \
        '[3] combobox "Part" value="A" options: "A" | "B"'
