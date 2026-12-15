# Third-party models, libraries and fonts

Afterword uses the models, libraries and fonts below. This file carries the attribution their licences ask for. It must stay in any copy of the app that is passed on.

## Models

| Model | Used for | From | Licence |
|---|---|---|---|
| Nemotron 3 Diarization | Speaker separation, starting while the meeting is recorded | NVIDIA | OpenMDW-1.1 |
| speaker-diarization-community-1 | Voiceprints; speaker separation when Nemotron is not installed or more than eight people spoke | pyannote (pyannoteAI) | CC-BY-4.0 |
| Parakeet TDT 0.6B v2 | Speech to text | NVIDIA | CC-BY-4.0 |
| Silero VAD | Finding speech in audio | Silero Team | MIT |
| Whisper large-v3 (optional comparison engine) | Speech to text | OpenAI, converted by Systran | MIT |
| Cohere Transcribe 2 (optional, for the processing server) | Speech to text | Cohere and Cohere Labs | Apache-2.0 |

The speaker-separation model is included in the install zip unchanged. The others are downloaded by the setup step.

## Libraries

| Library | Licence |
|---|---|
| PySide6 (Qt for Python) | LGPL-3.0 |
| pyannote.audio | MIT |
| PyTorch | BSD-style (see its own notice) |
| onnx-asr, ONNX Runtime | MIT |
| ONNX | Apache-2.0 |
| faster-whisper, CTranslate2 | MIT |
| sounddevice | MIT |
| PyAudioWPatch (Windows only) | Apache-2.0 (as declared by the package) |
| catap, PyObjC (Mac only) | MIT |
| soundfile | BSD-3-Clause |
| soxr | LGPL-2.1-or-later |
| python-docx | MIT |
| RapidFuzz | MIT |
| NumPy | BSD-3-Clause |
| huggingface_hub | Apache-2.0 |
| Transformers | Apache-2.0 |
| MSAL for Python (Microsoft 365 sign-in) | MIT |
| PyJWT | MIT |
| cryptography | Apache-2.0 or BSD-3-Clause |
| jiwer (scoring script only) | Apache-2.0 |
| whisper-normalizer (scoring script only) | MIT |

Licences are as declared by each package at the versions pinned in `uv.lock`. PySide6 and soxr are used as separate, unmodified libraries, which is what the LGPL asks for.

## Fonts

| Font | Used for | From | Licence |
|---|---|---|---|
| Inter 4.1 (Regular, Medium, SemiBold, Bold) | The text in the app | The Inter Project Authors | SIL Open Font License 1.1 |
| JetBrains Mono 2.304 (Regular, SemiBold) | The recording clock and the times in a transcript | The JetBrains Mono Project Authors | SIL Open Font License 1.1 |

The font files are in `app/assets/fonts`, unchanged, with each licence text beside them in `Inter-LICENSE.txt` and `JetBrainsMono-LICENSE.txt`.
