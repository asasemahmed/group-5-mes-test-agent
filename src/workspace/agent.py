"""The chat agent: prompt, message, answer and memory (design section 6).

It uses the experiment's agent loop, observer and actuator unchanged. Only what a conversation
needs is new: a prompt that knows a user, a message with the conversation in it, the action
"reply", and a planner that remembers: the conversation, and within a turn every step with the
agent's own thought. Without its thoughts it did not know what it had read on the pages it had
left, and went back to them until its steps were used up. The business rules are taken word for
word from the experiment's prompt.
"""

import re

from src.agent.planner import PlanError, Step, parse_step
from src.agent.prompts import SYSTEM_PROMPT
from src.claims import CLAIMS
from src.workspace.setup import starting_state_text

RULES = "\n".join(line for line in SYSTEM_PROMPT.splitlines() if re.match(r"R\d ", line))
MEMORY_ENTRIES, ENTRY_CHARS = 8, 300
NOTE_CHARS = 200
MAX_REPLY_CHARS = 1200
USED_KEY = "the answer was not usable"

CHAT_PROMPT = f"""You are a software tester working live with a user. You test the web application of a factory's spare-parts store by using it the way a person does: you look at the current page and do one action at a time. The user watches you and talks to you in a chat.

Each turn you get the conversation so far, the starting state of the data, the user's current message, what you have already done for it, the visible text of the current page, a numbered list of its interactive elements and, usually, a screenshot.

The application must follow these business rules:
{RULES}

How to work:
- If the message asks you to do or check something in the application, do it step by step. Then check the outcome yourself on a page that shows it. A confirmation message alone is not enough: look at the resulting data.
- If the message is a question you can answer from the conversation or from the current page, answer at once with "reply" and do nothing in the application.
- If the message is unclear, ask one short question with "reply" and set "needs_user" to true.
- A later message may correct an earlier one. Follow the latest message.
- Do each step only once. Never submit a form twice for one request.
- Your thoughts are your only notes of the pages you have left. Say in them what you have just read, for example the stock.
- As soon as you have seen the resulting data, finish with "reply" at once. Do not go back to a page you have already checked.
- The starting state tells you the data before any action. Use it to work out what the correct outcome is.
- To test something the application must refuse, try it the way a user would, and look at the page of the part or work order it is about.

Answer with exactly one JSON object and nothing else:
{{"thought": "<what you have just read and what you do next, at most 20 words, in English>", "action": "<action>", ...}}

Actions:
- {{"action": "click", "element": <number>}}
- {{"action": "type", "element": <number>, "value": "<text to enter>"}}
- {{"action": "select", "element": <number>, "value": "<visible option text>"}}
- {{"action": "press", "value": "<key, for example Enter>"}}
- {{"action": "scroll", "value": "down" or "up"}}
- {{"action": "back"}}
- {{"action": "reply", "text": "<your answer to the user, at most 60 words, in the language of the user's message>", "verdict": "PASS", "FAIL" or null, "needs_user": true or false}}
  Give a verdict only if you tested how the application behaves in this turn: PASS if it followed the rules, FAIL if it broke one. A FAIL also needs "claim", one of:
  {", ".join(CLAIMS)}.
  For wrong_balance add "observed_stock": <the stock you saw, a whole number>.
  For other add "claim_text": "<what is wrong>".

Use only element numbers from the current list."""

_MESSAGE_HEAD = "The user's message now:\n"
_MESSAGE_TAIL = "\n\nWhat you have done for this message:"


def build_chat_message(conversation: list[tuple[str, str]], known: dict, message: str, observation, history: list[str],
                       error: str | None = None, notes: dict[int, str] | None = None, seen_at: int | None = None) -> str:
    """The user message of one step (design 6.2). `known` is a public setup: the hidden bug and the
    expected outcome are not among the arguments, so they cannot get into the text.
    `notes`: the agent's thought per entry of `history`. `seen_at`: the step at which it already
    was on this very page, if it has come back and nothing has changed."""
    recent = [f"{who}: {text[:ENTRY_CHARS]}" for who, text in conversation[-MEMORY_ENTRIES:]]
    parts = ["Conversation so far:", *(recent or ["(this is the first message)"]), "",
             "Starting state of the data:", starting_state_text(known), "", _MESSAGE_HEAD + message + _MESSAGE_TAIL]
    noted = [f'You noted: "{notes[i]}" Then: ' if notes and notes.get(i) else "" for i in range(len(history))]
    parts += [f"{i + 1}. {note}{entry}" for i, (note, entry) in enumerate(zip(noted, history))] or ["Nothing yet."]
    if seen_at:
        parts += ["", f"You are back on a page that looks exactly as it did at step {seen_at}. What you noted then still holds. "
                      'If you know the outcome, finish with "reply" now.']
    if error:
        parts += ["", f"Your last action could not be carried out: {error}. Choose again."]
    parts += ["", f'Current page: "{observation.title}"', "Interactive elements:", observation.elements_text(), "",
              "Page text:", observation.page_text]
    if observation.text_truncated:
        parts.append("(the page text was cut off here)")
    return "\n".join(parts)


def message_in(request_text: str) -> str:
    """The user's message inside a request text, for the scripted model of the tests."""
    after = request_text.partition(_MESSAGE_HEAD)[2]
    return after.partition(_MESSAGE_TAIL)[0]


def _contains(value, key: str) -> bool:
    if isinstance(value, dict):
        return any(_contains(k, key) or _contains(v, key) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains(v, key) for v in value)
    return key in str(value)


def parse_chat_step(answer: dict, keys: tuple[str, ...] = ()) -> tuple[Step, dict | None]:
    """(step for the loop, reply record or None). Raises PlanError for an answer that cannot be used."""
    if any(_contains(answer, key) for key in keys):
        raise PlanError(USED_KEY)          # so the key can never be typed into the application
    if str(answer.get("action", "")).strip().lower() not in ("reply", "done"):
        return parse_step(answer), None

    text = str(answer.get("text") or answer.get("summary") or "").strip()[:MAX_REPLY_CHARS]
    if not text:
        raise PlanError("reply needs a text")
    verdict = str(answer.get("verdict") or "").strip().upper()
    if verdict in ("", "NULL", "NONE"):
        step = Step(action="done", thought=str(answer.get("thought", "")).strip()[:300], summary=text)
    else:                                  # verdict and claim are checked by the experiment's rules
        checked = {k: answer[k] for k in ("claim", "observed_stock") if k in answer}
        if "claim_text" in answer:
            checked["text"] = answer["claim_text"]
        step = parse_step({"action": "done", "thought": answer.get("thought", ""), "verdict": verdict, "summary": text, **checked})
    return step, {"text": text, "verdict": step.verdict, "claim": step.claim, "needs_user": answer.get("needs_user") is True}


class ChatPlanner:
    """Decides the next action, like the experiment's planner, and remembers the conversation."""

    def __init__(self, model, known: dict, keys: tuple[str, ...] = (), on_request=lambda text: None):
        self.model = model
        self.known = known                 # the public setup of the current world
        self.keys = keys
        self.on_request = on_request       # stores the text of every request
        self.conversation: list[tuple[str, str]] = []
        self.last_request_text = ""
        self.last_reply: dict | None = None
        self._notes: dict[int, str] = {}   # this turn's thoughts and pages, by the number of steps done before
        self._pages: dict[int, tuple] = {}

    def remember(self, who: str, text: str) -> None:
        self.conversation.append((who, text))

    def next_step(self, message: str, observation, history: list[str], error: str | None = None) -> Step:
        """Ask the model for one action. Raises PlanError for an invalid answer, LLMError if none came."""
        done = len(history)
        if done == 0:                      # a new turn
            self._notes, self._pages = {}, {}
        self._pages[done] = (observation.title, observation.page_text, observation.elements_text())
        self.last_request_text = build_chat_message(self.conversation, self.known, message, observation, history, error,
                                                    self._notes, self._seen_at(done))
        self.on_request(self.last_request_text)
        self.model.title = observation.title
        answer, _ = self.model.chat_json(CHAT_PROMPT, self.last_request_text, observation.image_jpeg)
        step, self.last_reply = parse_chat_step(answer, self.keys)
        self._notes[done] = " ".join(step.thought.split())[:NOTE_CHARS]
        return step

    def _seen_at(self, done: int) -> int | None:
        """The step at which the agent was on the same page with the same content, if it was on
        another one since. A page that it has not left (a form being filled in) does not count."""
        left = False
        for earlier in range(done - 1, -1, -1):
            same = self._pages.get(earlier) == self._pages[done]
            if same and left:
                return earlier + 1
            left = left or not same
        return None
