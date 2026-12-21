"""Every limit and model setting of a live session, in one place (design sections 9 and 10)."""

# ---- release ------------------------------------------------------------------------------------
# A live session costs money. It was switched off until the price check had passed and the user
# had agreed (design 10.2, "Release gate"): both on 21.12.2026. Set it to False if a later
# `python -m src.workspace.probe --ceiling` fails. Sessions with the scripted test model do not
# need it.
LIVE_ENABLED = True

# ---- the model ----------------------------------------------------------------------------------
STREAM = False              # True only after the provider probe and the streaming tests (plan 4.2)
REASONING = None            # the request's "reasoning" field, if the probe shows that it helps
MAX_OUTPUT_TOKENS = 1500
REQUEST_TIMEOUT_S = 45.0
REQUEST_TRIES = 2           # HTTP requests per step for transport problems; one re-ask comes on top
RETRY_PAUSE_S = 1.0
PICTURE_TOKENS = 3000       # the most one 1280 x 800 picture can cost, for the reservation

# ---- money, in US dollars -------------------------------------------------------------------------
DEFAULT_LIMIT_USD = 0.25
MIN_LIMIT_USD, MAX_LIMIT_USD = 0.01, 2.00

# ---- one turn -----------------------------------------------------------------------------------
MAX_STEPS = 25
MAX_RETRIES = 2
TURN_SECONDS = 240.0
PAGE_TIMEOUT_MS = 5000      # no single browser call of a turn waits longer

# ---- the session --------------------------------------------------------------------------------
MAX_TURNS = 60
MAX_QUEUED = 3
MAX_MESSAGE_CHARS = 1000
MAX_BODY_BYTES = 8 * 1024
MAX_AGE_S = 2 * 60 * 60.0
MAX_IDLE_S = 20 * 60.0
HEARTBEAT_LIMIT_S = 60.0
REGISTRATION_TIMEOUT_S = 10.0
END_GRACE_S = 3.0           # "End session": after this long the dashboard kills the worker

# ---- time for the audience, in seconds at "Normal" ------------------------------------------------
GLIDE_S, HOLD_S, CLICK_S = 0.35, 0.35, 0.30
PACE = {"slow": 2.5, "normal": 1.0, "fast": 0.4}
SLICE_MS = 50               # every wait is made of slices this long, with a checkpoint in each
