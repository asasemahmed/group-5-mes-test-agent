"""No test may depend on the provider that the user has chosen in .env: an empty value in the
environment wins over .env and counts as not set (src/workspace/provider.py)."""

import os

os.environ.update({"OPENCODE_API_KEY": "", "WORKSPACE_PROVIDER": "", "OPENCODE_MODEL": "",
                   "OPENCODE_PRICE_INPUT_PER_MTOK": "", "OPENCODE_PRICE_OUTPUT_PER_MTOK": ""})
