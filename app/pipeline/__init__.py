"""Turns a recorded meeting folder into a transcript (plan.md section 7).

Importing this package switches the process to offline mode, before any model
library is loaded: models come from the local models/ folder and nothing may
reach the internet or send usage data (F10, N1).
"""

import os

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
