"""Turns a recorded meeting folder into a transcript (plan.md section 7).

Importing this package switches the process to offline mode, before any model
library is loaded: models come from the local models/ folder and nothing may
reach the internet or send usage data (F10, N1).
"""

import os

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
# ONNX Runtime's Linux build (1.32) sends usage events to Microsoft over HTTPS from its own native code,
# which block_network cannot stop: seen from the server image on 15 Dec 2026. The Windows build only
# writes to the local Windows event log, but the setting is harmless there.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
