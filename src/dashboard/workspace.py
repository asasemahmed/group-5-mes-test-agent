"""The workspace: the page on which people watch and talk to the live agent.

For now it has the mock-up only (/mockup): the real page fed with a sample story
(src/dashboard/mock_build.py), so that its design can be judged before the live session is built.
"""

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

# The states of design 4.4, in the order in which a session meets them. "story" plays the whole
# sample; the others show one state alone (static/mock/states.js has their events).
MOCK_STATES = ("story", "ready", "starting", "your_turn", "thinking", "acting", "question", "oracle", "verdict",
               "stopped", "error", "offline", "limit", "lost", "live_off", "no_key", "busy", "setup", "long_text")


def add_workspace(app: FastAPI, page) -> None:
    """Register the workspace's routes. `page` renders a template with the dashboard's token."""

    @app.get("/mockup", response_class=HTMLResponse)
    def mockup(request: Request, state: str = "story"):
        if state not in MOCK_STATES:
            return PlainTextResponse("unknown state; choose one of: " + ", ".join(MOCK_STATES), status_code=404)
        return page(request, "workspace.html", mock=True, mode_label="Mock-up with sample data", bench_url="/")
