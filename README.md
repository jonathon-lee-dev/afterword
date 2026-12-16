# Afterword

Afterword records a meeting on your laptop and turns it into a transcript of who said what. Nothing joins the call and nothing is uploaded: transcription, speaker separation and voiceprints all run on the laptop after the meeting, without internet. Two things are optional and off until you switch them on: AI summaries and word corrections send the transcript's text to the service you choose, and an organisation can run its own processing server, which makes the transcripts on its own network instead of on the laptop and, if each laptop chooses, keeps a shared library of people, voices and meetings for them all.

![The transcript screen](docs/images/transcript.png)

## What it does

- **Records two kinds of meeting.** *Own device* is a Teams call joined from this laptop. *Board room* is everyone around one table microphone.
- **Keeps your voice on its own track.** In a call, your microphone and the computer's sound are recorded separately. Your own lines are always under your name, and the other speakers are separated from clean audio. Sound from the laptop speakers that leaks into your microphone is removed. If the call's sound moves to another device part way, for example when a headset is plugged in, the recording follows it.
- **Notices Teams meetings.** While the app is running, it starts recording when you join a Teams meeting and stops when you leave. A note in the corner of the screen says it has started and has a Stop button.
- **Runs in the background.** Closing the window leaves the app in the notification area by the clock, still watching for meetings; recording and processing carry on. Its icon shows a red light while recording, and a note says when a transcript is ready. It starts there when you log in to Windows, without opening its window (on unless switched off in Settings).
- **Shows that it is hearing you.** While recording, a clock counts up and a live trace for each track shows that both your microphone and the call are being picked up.
- **Works while you carry on.** After you press Stop, a panel under the list of meetings shows which step the processing is on and which meetings are waiting. You can record or review another meeting in the meantime.
- **Shows where every meeting is.** Each meeting in the list has a badge: *Recording*, *Waiting*, *Not processed yet*, *Processing*, *Processed*, *Processing failed* or *Interrupted* (the app closed part way; the recording is kept). A meeting cut short by a crash, a power cut or closing the app is processed by itself the next time Afterword opens. Each has its own icon as well as its own colour, and hovering over a meeting says what clicking it does.
- **Remembers voices.** Name a voice once and that person is named automatically in later meetings. Each named person has their own coloured dot in the transcript.
- **Has a page for people.** The People page shows everyone the app knows as a profile, with the voiceprints it holds for each; each voiceprint keeps a few seconds of the speech it came from, so it can be played back. Someone can be set up before their first meeting by reading a short passage to the microphone, or from a recording of them. Names can be changed, and voiceprints or people deleted, at any time.
- **Points out what to check.** Lines where the speaker looks wrong, people talked over each other, or the words are uncertain get a coloured stripe and a badge saying what to check, such as *Sounds like Priya?* or *Talked over*, with one click to jump to the next. A line whose speaker is in doubt carries its own two answers: accept the suggested speaker, or keep the one it has. Words the vocabulary has already corrected are not flagged.
- **Lets you fix the transcript.** Play any line, change its speaker, edit or delete it, and add a vocabulary of names and terms it keeps getting wrong.
- **Deletes meetings.** Each meeting in the list has a **⋯** menu with **Delete meeting…**. Its recording, transcript and exports go to the Recycle Bin, and you choose whether the voices learned from it are forgotten too.
- **Copies and exports.** One click copies the whole transcript for pasting into an email or the minutes, or saves it as a Word or text file. Each starts with a heading giving the date, how long the meeting lasted and who spoke.
- **Summarises meetings and corrects misheard words with AI, if you choose.** Optional and off to begin with. Pick the service from a drop-down in Settings: Claude, OpenAI, Grok, or any OpenAI-compatible service (including a local one such as Ollama), with its model and API key. A **Summary** button sends the transcript's text (never the recording) and gets back an overview, decisions and action items; the prompt can be edited, or reset to the one supplied. **Check words** corrects misheard names and words, within rules that stop a sentence or a number being rewritten; each correction stays marked on its line, and **Put back** undoes it. Both can run automatically: a meeting that finishes while the computer is offline waits, and is done as soon as Windows reports the connection is back.
- **Can use your organisation's processing server, if you choose.** Optional and off to begin with. When an organisation runs an Afterword processing server, Settings can send each meeting there when it ends, which leaves the laptop free. The recording is still made and kept on the laptop, and the server deletes its copy once the transcript is back. If the server cannot be reached, the laptop processes the meeting itself, or waits and sends it when the server answers, as chosen. Two more choices, also off to begin with, share people and voices with the other computers that use the server, so a voice named on one is recognised on all, and then meetings too, so each computer can open the others' transcripts and, once fetched, their recordings; deleting then deletes on all of them. Setting up the server: [server/README.md](server/README.md).
- **Keeps recordings for good, or for a time you choose.** Settings (Recording) can keep each meeting's recording on the laptop for a week, 30 or 90 days, 6 months or a year instead. After that the recording is deleted and the transcript, summary and saved voices stay; the meeting can then no longer be played or processed again, unless the processing server still keeps its recording, which is fetched again when the meeting is opened. A meeting being recorded, processed or open is left alone, and a shared one keeps its recording until the server has it.
- **Updates from a zip file.** Settings shows the version and has an **Install update from file…** button: the user chooses the new version's zip, the app checks it is a newer Afterword (and matches its `.sha256` file, if that is beside it), and offers **Restart to update**: the app closes, installs it, and opens again. If the update fails, the previous version is put back. The app never looks for new versions online. After setup, it goes online only for the optional features you switch on (Microsoft 365, summaries, the processing server), and updating keeps every recording, transcript and saved voice.
- **Light and dark looks.** The app starts with whatever your computer is set to, and a button in the bar down the left edge picks the other and remembers it.
- **Fits any window.** In a narrow window the list of meetings and the screen you picked take turns, buttons wrap, and the long panels stack. Settings does the same.

## Status

Version 0.2.48. Runs on Windows 10 and 11. Mac (macOS 14.2 or later, Apple Silicon) and Linux (PulseAudio or PipeWire desktops) versions are written but have not yet been run on either.

On a six-core desktop CPU, the transcript of a one-hour board-room meeting is ready about 20 seconds after you press **Stop**, because the app starts on the transcript while the meeting is still being recorded. With that switched off in Settings, the same meeting takes 8 to 9 minutes after it ends. No laptop has been timed yet, so the estimate the app shows while processing is a cautious one: half the meeting's length. No graphics card is needed.

## Install and use

See **[docs/INSTALL.md](docs/INSTALL.md)**. Setup is a double-click, needs about 7 GB of disk and downloads about 4.5 GB once. After that the app works offline. To install it on many computers with Intune, Group Policy or another IT tool, see **[docs/IT-INSTALL.md](docs/IT-INSTALL.md)**. To update the people who use it, see **[docs/UPDATING-CLIENTS.md](docs/UPDATING-CLIENTS.md)**.

## For developers

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the libraries.

```
uv sync
uv run python scripts/setup_models.py           # add --whisper for the optional Whisper engine, --cohere for the server's
uv run python -m app.main                       # start the app
uv run python scripts/run_tests.py              # run the tests, several files at once (two or three minutes)
```

The app is set in Windows' own typeface, Segoe UI Variable (Segoe UI on Windows 10), as Outlook and Teams are. Where Segoe UI is not installed (Mac, Linux) it uses Inter, which is in `app/assets/fonts` and loaded from there, so nothing needs installing on the computer.

The speaker-separation model ([pyannote/speaker-diarization-community-1](https://huggingface.co/pyannote/speaker-diarization-community-1)) is gated on Hugging Face. Accept its terms on the model page, then sign in with `hf auth login` or set `HF_TOKEN` before running `setup_models.py`. People installing from the packaged zip do not need an account, because the zip includes that model.

The processing pipeline also runs on its own, on a meeting folder holding `mic.flac`, `system.flac` and `meeting.json`. It blocks network access while it runs.

```
uv run python -m app.pipeline <meeting folder> [--speakers N] [--engine parakeet|whisper]
uv run python -m app.pipeline.enroll <sound file>     # the voiceprint of one person talking, as the People page makes it
```

Other scripts:

| Script | What it does |
|---|---|
| `scripts/score.py` | Scores a transcript against a hand-checked reference: word error rate and wrong-speaker share. |
| `scripts/run_tests.py` | Runs the tests several files at once, each in a Python of its own, and reports every file's result and exit code. Name files to run only those; `--whole` cuts no file into parts; `--times 5` runs everything five times over, for a crash that only comes in some runs; what follows `--` goes to pytest. `uv run pytest` still works, one test after another: about twenty minutes. |
| `scripts/bench.py` | Times each stage of the pipeline on a meeting folder. |
| `scripts/known_voices.py` | Tests whether people named in one meeting are named again in later ones: enrols the first meeting's voices, then counts right names, wrong names and known voices left unnamed in the rest. Needs test meetings with a reference. |
| `scripts/summary_check.py` | Checks a meeting's summary against its transcript with the AI service: statements that are not in the transcript, wrong details, and decisions or action items left out. `--plant` adds invented statements to show the check catches them; `--prompt-file` tries another summary prompt. |
| `scripts/correction_effort.py` | Counts the edits people made by hand to the meetings on this computer: words changed, lines moved, voices named or renamed. It prints counts only, never words or names. |
| `scripts/silent_install.cmd` | Installs, updates, repairs (or with `-Uninstall` removes) Afterword for the signed-in person without asking anything, for IT tools: [docs/IT-INSTALL.md](docs/IT-INSTALL.md). Run from an unzipped release; `scripts/silent_install.ps1` does the work. |
| `scripts/package.ps1` | Builds the zip to hand to someone installing Afterword, and `Afterword-<version>-update.zip`, the same without the speaker-separation model (about 2 MB), for updating a copy already installed. With `-Publish -Notes "..."` it also publishes both zips and their `.sha256` files on the repository's Releases page as `v<version>`, to send to the people who use Afterword. Publish only from a commit already merged into `main`. |
| `scripts/make_icon.py`, `scripts/make_shortcut.ps1` | Draw the app icon and make the Windows shortcuts. |
| `scripts/make_exe.py` | Makes `Afterword.exe` in `.venv\Scripts`: Python under Afterword's name and icon, so Task Manager shows "Afterword" and not "Python". Setup runs it. |
| `python -m server` | The processing server: [server/README.md](server/README.md) to run it, [docs/server-design.md](docs/server-design.md) for the design. Its libraries are the `server` dependency group, which `uv sync` installs for development and the laptop install leaves out. |
| `scripts/make_shots.py` | Draws the pictures in `docs/images` from an invented meeting, never your own; `--check` draws every look and window size for checking a change. |

[plan.md](plan.md) is the build plan. It covers the design, the accuracy approach, the data layout and the repository layout.

## Credits

The models, libraries and fonts Afterword builds on, and their licences, are listed in [NOTICE.md](NOTICE.md).
