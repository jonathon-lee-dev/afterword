# Third-party models, libraries and fonts

Afterword uses the models, libraries and font below. This file carries the attribution their licences ask for. It must stay in any copy of the app that is passed on.

## Models

| Model | Used for | From | Licence |
|---|---|---|---|
| speaker-diarization-community-1 | Speaker separation and voiceprints | pyannote (pyannoteAI) | CC-BY-4.0 |
| Parakeet TDT 0.6B v2 | Speech to text | NVIDIA | CC-BY-4.0 |
| Silero VAD | Finding speech in audio | Silero Team | MIT |
| Whisper large-v3 (optional comparison engine) | Speech to text | OpenAI, converted by Systran | MIT |

The speaker-separation model is included in the install zip unchanged. The others are downloaded by the setup step.

## Libraries

| Library | Licence |
|---|---|
| PySide6 (Qt for Python) | LGPL-3.0 |
| pyannote.audio | MIT |
| PyTorch | BSD-style (see its own notice) |
| onnx-asr, ONNX Runtime | MIT |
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
| jiwer (scoring script only) | Apache-2.0 |
| whisper-normalizer (scoring script only) | MIT |

Licences are as declared by each package at the versions pinned in `uv.lock`. PySide6 and soxr are used as separate, unmodified libraries, which is what the LGPL asks for.

## Font

| Font | Used for | From | Licence |
|---|---|---|---|
| Inter 4.1 (Regular, Medium, SemiBold, Bold) | All text in the app | The Inter Project Authors | SIL Open Font License 1.1 |

The font files are in `app/assets/fonts`, unchanged, with the licence text beside them in `Inter-LICENSE.txt`.
