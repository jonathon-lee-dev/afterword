# Meeting transcriber: build plan

Build plan for the desktop app described in "Meeting voice recognition app: project plan" (30 Nov 2026). Requirement IDs (F1–F10, N1–N5, V1–V7) refer to that document. This file covers how to build it; the requirements document stays the source of truth for what "done" means.

## 1. Summary

A desktop app for Windows and Mac. The user presses Record at the start of a Teams or board-room meeting and Stop at the end. Everything after Stop is automatic: the app transcribes the recording, separates the speakers, names the ones it already knows, and shows a transcript of who said what. The only manual steps are typing a name for a voice the app has not met before, once per person, and an optional review pass over the passages the app flags as doubtful.

**Priority: accuracy.** The two things that matter most are getting the words right and getting the speaker right. Where accuracy conflicts with processing speed, install size or schedule, accuracy wins. Section 3 is the plan for it.

How the app avoids the two pain points:

- **No confirmation step, no bot.** The app records the laptop's own microphone and its own sound output. Nothing joins the call, so Teams shows no extra participant and the user does not need to be the organiser.
- **Better speaker separation than a single mixed recording.** Microphone and computer sound are kept on separate tracks. In an online meeting, everything on the microphone track is the laptop's owner, so the owner is recognised without any voice matching, and the diarizer only has to separate the remote attendees.

All processing runs on the laptop, after the meeting, without internet.

## 2. Decisions needed before or during the build

| # | Decision | Recommendation |
|---|---|---|
| D1 | **Schedule.** The MVP is due Wed 2 Dec, two working days from the date of the requirements document. The accuracy work in section 3 (review tools, scoring) adds roughly half a day by my estimate. | Demo the Windows build on 2 Dec with measured accuracy numbers; let Mac follow. Agree the cut order in section 13 now. |
| D2 | **Board-room microphone.** One laptop microphone for about five people is the largest single limit on accuracy, and no engine fixes it afterwards. | Put a conference speakerphone or table microphone in the middle of the table and select it in the app. Test with and without it and compare the scores. |
| D3 | **How far "local only" goes.** The most accurate speaker separation and the most accurate speech models are not the ones that run on a laptop without a graphics card (section 3.4). | Build the MVP fully local, measure it, then decide with numbers whether to add a graphics-card PC in the office or a paid on-premises diarization licence. Both change N1 or N2 and need sign-off. |
| D4 | **Labelling during the meeting.** Speakers only exist after processing, and live transcription is out of scope. | During recording, let the user type the attendee names. After processing they become one-click choices when naming each voice. Live labelling would need live diarization and belongs in a later phase. |
| D5 | **Mac support floor.** System-sound capture uses Core Audio taps, which need macOS 14.2 or later. | Support macOS 14.2+ on Apple Silicon. Older or Intel Macs are untested. |
| D6 | **Consent and voiceprint sign-off** (already open in the requirements). Removing the bot removes the technical confirmation step, not the legal one. Recording rules differ between Australian states and territories, and remote attendees may sit in a stricter one. | The F2 reminder was built, then removed on 11 Dec 2026 at the owner's decision: the app no longer asks or warns before recording, and telling attendees is left to the person recording. Get the manager, IT or privacy answer before the app is used on real meetings with external parties. This plan is not legal advice. |
| D7 | **Transcript language** (open in the requirements). | English only for the MVP. |

## 3. Accuracy plan

### 3.1 What to expect

| Situation | Words | Who said it |
|---|---|---|
| Teams call, user on a wired or USB headset | Best case: clean audio on both tracks | The owner's lines are certain, because they are on their own track. Remote speakers are separated from clean digital audio. |
| Teams call, laptop speakers and built-in microphone | Slightly worse; depends on bleed removal working | Same as above after bleed removal |
| Board room, one laptop microphone, about five people | Weakest: distant voices, room echo, people talking over each other | On the closest public benchmark (meetings recorded with a single distant microphone) the best open pipeline misattributes about a fifth of speech time; the vendor's paid model about a sixth. Hardware (D2) and review (3.3) close the gap, not a different engine. |

No engine produces a verbatim, correctly attributed record of a five-person room unaided. The plan is to capture well, use the best local engines, flag what is doubtful, make correction quick, and measure the result.

### 3.2 Levers, largest effect first

1. **Capture quality.**
   - Board room: external table microphone (D2).
   - Teams: recommend a wired or USB headset. Bluetooth headsets drop to phone-call audio quality while their microphone is in use.
   - Record lossless at the device's native sample rate. Never record through a compressed format.
   - Microphone check before recording: a five-second level and noise test, with a warning when the input is too quiet or clipping.
2. **Two tracks.** Already the design. It makes the owner's attribution exact and halves the diarizer's problem.
3. **Tell the diarizer what is known.**
   - Speaker count (F4). Since 14 Dec 2026 it is entered only under Process again, not asked on Stop (section 6).
   - Second pass with voiceprints: after clustering, compare every turn of two seconds or longer with the meeting's speakers and the saved voiceprints. Where the best match disagrees with the turn's label, flag it for review. Do not change it silently.
4. **Flag doubt instead of hiding it.**
   - Low-confidence words, from the speech engine's token probabilities.
   - Crosstalk: turns that overlap another speaker in the diarizer's full (non-exclusive) output.
   - Speaker-doubt turns from lever 3.
5. **Vocabulary.** Attendee names plus a user-maintained list of project names and acronyms. Whisper accepts this as a prompt. Parakeet does not, so there it becomes a corrections list applied after transcription ("always write X as Y"). Since 16 Dec 2026 the app also learns from corrections (`app/learned_words.py`): a word a person changes in a line, or one the AI word check corrects and nobody puts back, is remembered and told to the word check of later meetings, and a spelling corrected the same way in several meetings is added to the list by itself, with a message saying so. The bar for that, and what is never learned (numbers, dates, "not", a word such as "will" that is also just a word), is in that module's description; Settings has the switch. `scripts/score_word_check.py` scores the word check by planting known misspellings in a test meeting.
6. **Engine choice.** Smaller effect than the items above; see 3.4.
7. **Second opinion (after MVP unless time allows).** Since processing time is spendable, run both speech engines and highlight the passages where they disagree.

### 3.3 Review tools

The transcript view doubles as a correction tool:

- Click any line to hear it.
- Edit a line's text.
- Change one line's speaker, or split a line in two where a second voice starts in it. (Splitting was built on 1 Dec 2026, dropped the next day, and brought back on 15 Dec 2026 at the user's request: each half keeps the speaker and only its own flags and suggested corrections.)
- Merge two speakers that are really one person: **Same person as…** in the naming panel, or give both the same name. The voice with more speech is kept, under the name of the one picked; a voiceprint saved under the wrong person moves to the right one.
- "Next flagged" button to jump through the doubtful passages from 3.2. As built: a line whose speaker is in doubt carries its own "Accept suggestion" and "Speaker is right" buttons, under its words.

Corrections to a speaker's lines feed the voiceprints, so the next meeting starts better.

### 3.4 Engines, judged on accuracy

**Speech to text.** On the Open ASR Leaderboard figures reported for October 2026, Parakeet TDT 0.6B v2 averages about 6.0% word error, Whisper large-v3 about 7.2%, and the most accurate open model (Qwen3-ASR-1.7B) about 5.4%. So the default pick is within about 0.6 points of the best open model and ahead of Whisper. The models above it are served through GPU inference servers or, in Cohere Transcribe's case, return no timestamps, which the speaker matching needs. Different trackers report different averages as the test sets change, so treat these as a ranking, not a promise.

- Default: Parakeet TDT 0.6B v2.
- Comparison: Whisper large-v3, the full model rather than turbo, with the vocabulary prompt.
- If a graphics-card machine is approved (D3): score Qwen3-ASR-1.7B and NVIDIA Nemotron 3.5 Transcribe against the same reference.
- First measurement, on the two synthetic test recordings with the vocabulary list in use: Parakeet scored 3.0% word error on the Teams call and 3.2% in the board room; Whisper large-v3 scored 1.5% and 5.0%. Whisper spelled the names in its prompt correctly but invented words at the end of short board-room turns, and took about 30 times as long. Parakeet stays the default; repeat on real recordings before drawing more from it.

**Speaker separation.** pyannote community-1 is the best open pipeline and has no speaker limit. Its vendor's paid Precision models are more accurate (the vendor states 28% better than community-1) and can run on-premises under a commercial licence. NVIDIA Sortformer is limited to four speakers. Community-1 stays the pick; Precision is the upgrade if measured accuracy in the board room is not good enough (D3).

### 3.5 Measuring it (turns N4 into numbers)

- Make a reference: hand-correct a ten-minute excerpt of each test recording (Teams on headset, board room), words and speakers.
- `scripts/score.py` reports two numbers per recording: word error rate, and the share of words placed under the wrong speaker.
- Run it for each engine, with and without the table microphone, with and without the speaker count.
- Report the numbers at the demo and agree targets there. Every later change to models or settings is judged against the same reference.

## 4. Technology choices

One language (Python 3.12) for the whole app: the best open speech models are Python-first, and both operating systems have Python packages for capturing computer sound.

| Concern | Choice | Why | Fallback |
|---|---|---|---|
| UI | PySide6 (Qt) | Native look on both systems, audio playback built in, same language as the pipeline | none needed |
| Microphone capture | `sounddevice` | Simple, cross-platform, any input device including a table microphone | none needed |
| Computer sound, Windows | `PyAudioWPatch` (WASAPI loopback) | Records what an output device is playing, no driver install | `soundcard` package |
| Computer sound, Mac | `catap` (Core Audio taps, macOS 14.2+) | Records system output with no virtual audio driver; asks only for the audio permission | Small Swift helper modelled on AudioTee, run as a child process |
| Speech to text | Parakeet TDT 0.6B v2 through `onnx-asr`, with Silero VAD for long audio | Section 3.4; returns timestamps and token probabilities; runs on CPU | Whisper large-v3 through `faster-whisper` |
| Speaker separation | `pyannote.audio` 4.x with `speaker-diarization-community-1` | Section 3.4; accepts a known speaker count; loads from a local folder; exclusive and full outputs | `sherpa-onnx` diarization only if the pyannote install proves unworkable, accepting lower confidence in accuracy |
| Audio files and resampling | `soundfile` for FLAC, `soxr` for resampling | Lossless recording; high-quality conversion to the 16 kHz the models expect | none needed |
| Voiceprints | Speaker embeddings from the embedding model inside the diarization pipeline | One model to ship; comparable across meetings | none needed |
| Bleed removal | `rapidfuzz` for fuzzy text matching | Finds microphone lines that repeat a remote speaker | none needed |
| Scoring | `jiwer` for word error rate, own script for speaker attribution | Section 3.5 | none needed |
| Storage | Files per meeting plus one SQLite database | No server, easy to inspect and back up | none needed |
| Export | `python-docx` for Word, plain write for text | F9 | none needed |

Both speech engines sit behind one `Transcriber` interface, so the comparison in 3.5 is a setting, not a rewrite.

Licences to carry in an About box or NOTICE file: community-1 and Parakeet v2 are CC-BY-4.0 (attribution required), Whisper is MIT, PySide6 is LGPL.

## 5. Architecture and tech stack

The diagram shows each part of the app with the library it is built on. Solid arrows are data moving; dotted arrows are models being loaded. GitHub renders it automatically.

```mermaid
flowchart TB
    subgraph SRC["Sound sources"]
        MIC["Microphone<br/>laptop, headset or table microphone"]
        OUT["Computer sound<br/>remote attendees in Teams"]
    end

    subgraph APP["Desktop app · Python 3.12 · Windows and Mac"]
        subgraph UI["User interface · PySide6 (Qt)"]
            REC["Record view<br/>device choice, level meters"]
            TV["Transcript and review view<br/>flags, edit text, change speaker"]
            NP["Naming panel<br/>play a clip, type or pick a name"]
        end
        subgraph CAP["Capture"]
            C1["Microphone stream<br/>sounddevice"]
            C2["System sound on Windows<br/>PyAudioWPatch · WASAPI loopback"]
            C3["System sound on Mac<br/>catap · Core Audio taps"]
            WR["Recorder<br/>soundfile · FLAC · shared timeline"]
        end
        subgraph EXP["Export"]
            DOCX["Word file<br/>python-docx"]
            TXT["Text file"]
        end
    end

    subgraph DISK["Stored on the laptop only"]
        MF["Meeting folder<br/>mic.flac · system.flac · meeting.json · transcript.json"]
        DB["app.db · SQLite<br/>people, voiceprints, vocabulary, settings"]
        MOD["models folder<br/>speech and speaker models"]
    end

    subgraph PIPE["Pipeline · separate Python process · no internet"]
        P1["Resample to 16 kHz mono<br/>soxr"]
        P2["Speaker separation<br/>pyannote.audio 4 · community-1"]
        P3["Speech to text with timestamps, one speaker stretch at a time<br/>Parakeet TDT 0.6B v2 · onnx-asr · Silero VAD<br/>comparison: Whisper large-v3 · faster-whisper"]
        P4["Build turns<br/>merge both tracks"]
        P5["Remove microphone bleed<br/>rapidfuzz"]
        P6["Match saved voiceprints<br/>speaker embeddings · cosine similarity"]
        P7["Flag doubtful passages<br/>low confidence, crosstalk, speaker doubt"]
    end

    MIC --> C1
    OUT --> C2
    OUT --> C3
    REC -- "Record and Stop" --> WR
    C1 --> WR
    C2 --> WR
    C3 --> WR
    WR -- "two tracks" --> MF
    MF -- "on Stop, starts automatically" --> P1
    P1 --> P2 --> P3 --> P4 --> P5 --> P6 --> P7
    MOD -.-> P2
    MOD -.-> P3
    DB <--> P6
    P7 -- "transcript.json" --> MF
    MF --> TV
    TV --> NP
    NP -- "save voiceprint" --> DB
    TV --> DOCX
    TV --> TXT
```

Reading it in order:

1. **Capture.** The record view starts the recorder, which writes the microphone and the computer sound to two FLAC files on one shared timeline.
2. **Pipeline.** Pressing Stop starts the pipeline with no further input. It reads the two tracks, loads its models from the local folder, and writes `transcript.json`.
3. **Review.** The transcript view opens with known voices already named. The naming panel handles new voices and saves their voiceprints to the database.
4. **Export.** Word and text files are written from the transcript on screen.

The pipeline runs as a child process (`python -m app.pipeline <meeting folder>`) that prints one JSON progress line per stage. The UI stays responsive, a crash in a model cannot take the UI down, and memory is released when processing ends.

## 6. Recording (F1, F2, F3)

- **Modes.** The user picks "Own device" or "Board room" before recording. Both modes record both tracks; the mode only changes how the tracks are processed.
- **Input device.** The user picks the microphone, defaulting to the system default. In the board room this is where the table microphone is selected. The choice is remembered per mode.
- **Microphone check.** Section 3.2, lever 1.
- **No reminder (F2, removed 11 Dec 2026).** The first build opened a dialog on Record reminding the user to tell attendees, and from 9 Dec 2026 let it be switched off in Settings after a warning. Both were removed at the owner's decision (D6). Recording now starts at once on Record, and by itself when a Teams meeting starts, without bringing the window forward. For a Teams meeting a note in the corner of the screen (`app/ui/recording_notice.py`) says recording has started for ten seconds, with Stop.
- **Two tracks (F3).** Each stream's callback only pushes raw frames onto a queue. A writer thread per track downmixes to mono and appends to a FLAC file at the device's native sample rate. No resampling or model work happens in the recording process. As built from December 2026, each writer also hands its sound to a separate, low-priority worker process (`app/pipeline/live.py`) that starts on the speakers and the words, and finds the stretches of speech, while the meeting is still running, so less is left to do after Stop. Once it has heard everyone who has spoken, it also makes the second speaker pass, starting it again if someone new speaks. When the recording stops the worker is kept: the app asks it to finish the meeting, which it does at normal priority with the models it already has in memory, and the usual separate program is started only if the worker has gone. The worker cannot hold up or damage the recording: when it is slow, missing or switched off in Settings, the sound is simply not passed on and the whole job is done after the meeting, with the same transcript.
- **Shared timeline.** Both files start at the same instant. Take one monotonic clock reading at start, and pad each track with silence up to its first buffer. As built, each track is also checked against that clock for the whole recording: when a track falls more than 0.2 seconds behind, the gap is filled with silence. A device whose own clock runs fast is not corrected, because that would mean throwing sound away; in a 40-minute test with a clock 0.01% fast the track ended 0.18 seconds ahead.
- **Windows loopback gaps.** WASAPI loopback delivers no data while nothing is playing. The writer must insert silence for the missing time, otherwise track 2 drifts ahead of track 1 and the transcript order breaks.
- **Which output device (Windows).** Teams can play through a different device from the Windows default, for example a headset. Default to the system default output, let the user change it, and remember the choice. As built, a recording that began on the default output looks every two seconds for a change of default (a headset plugged in or pulled out). It then listens to the new device and the old one together and writes whichever has sound, because Teams does not always move with Windows. A device the user chose is never left.
- **Level meters.** Show a live meter for each track. As built, each meter is a trace of the last few seconds, so a track that is being heard is obvious at a glance. On Mac a denied permission produces silence rather than an error, so also warn if the system track has been all zeros for 30 seconds while the meeting is running.
- **A full hour (F1).** Write to disk continuously, flush every few seconds, and stop the laptop sleeping while recording (`SetThreadExecutionState` on Windows, a `caffeinate` child process on Mac). If the app crashes, the partial files remain and can be processed.
- **Attendee names (D4).** A text box on the recording screen takes names, one per line, saved to `meeting.json`.
- **Speaker count (F4).** On Stop in board-room mode, a small prompt asks how many people spoke. It can be left blank. As built, the prompt also appears in own-device mode, asking how many other people spoke on the call. The first real test call showed why: with no count, one remote person came back as three voices.
  - Measured on the synthetic test meetings (9 Dec 2026), each processed three ways: with the count, with attendee names only, and with neither. Word error never changed. With names only, every result was identical to the count's. With neither, the 2-minute Teams call split one remote voice in two; the 2-minute and 61-minute board-room meetings came out identical (61 minutes: 3.5% word error, 3.2% of words under the wrong speaker, 5 of 5 voices). Synthetic voices split less than real ones.
  - As built after that: a setting, off by default, asks the question only when it helps. It is then skipped when attendee names were typed in (on a call, names other than the owner's), and after a board-room meeting of 15 minutes or more. A call with no other names is always asked, because a count of 1 skips speaker separation, about 0.8 times the recording length.
  - Removed on 14 Dec 2026, with its setting, at the user's request: nothing is asked on Stop. Nemotron, now the default speaker model, is not given the count, and the tests above were all with pyannote. Measured again with Nemotron on the three test meetings, with the count against with neither count nor names: the transcripts were identical, turn for turn, on all three (61 minutes: 3.03% word error, 15 words under the wrong speaker, 5 of 5 voices; benchmarks/README.md, 14 Dec 2026). The count can still be entered under **Process again**, where it matters in two cases: 1 on the counted track skips speaker separation there, and more than 8 sends the meeting to pyannote, as Nemotron tells at most 8 voices apart on a track.

## 7. Processing pipeline (F4, F5, F6, F10)

Processing starts as soon as Stop is pressed. No other input is needed.

| Step | Own device mode | Board room mode |
|---|---|---|
| Track 1 (microphone) | Speech to text only. Every line is labelled as the laptop's owner (F6). | Speaker separation, using the speaker count if given (F4), then speech to text. |
| Track 2 (computer sound) | Speaker separation, then speech to text. | Processed the same way if it contains speech (a room with remote attendees); skipped if silent. |

Details:

1. **Speaker separation (F6).** Run the diarization pipeline on the whole track, before any speech to text. Pass `num_speakers` when the user gave a count; otherwise pass the number of attendee names as an upper bound, when names were entered. Three additions came out of the first real test call, where the Teams ringing sound and two short early lines each became a "speaker":
   - A track known to hold one person (a count of one, or one attendee name besides the owner) is not separated at all. Processing then took 37 seconds instead of 199 for a four-minute call.
   - Segments in which the voice activity detector hears no speech are dropped, so a ring tone or notification sound cannot become a speaker or a line of "Mm."
   - A voice heard for under three seconds in total is flagged, with the closest established voice as the suggestion (see step 6).

   The rest of this step is unchanged. Keep both outputs. The full one (overlapping speech kept) decides where the audio is cut and later finds crosstalk; the exclusive one (one speaker at a time) is saved with the raw output. Ignore segments shorter than a quarter of a second: they are too short to hold a word, and the speech model invents a filler when given one.
2. **Speech to text, one speaker stretch at a time (F5).** Join each speaker's neighbouring segments into a stretch when the pause between them is under about 1.5 seconds and nobody else speaks in it. Transcribe each stretch on its own, so every word in it belongs to that speaker. Token timestamps are merged into words with start time, end time and confidence. Audio the diarizer left out is transcribed as well, cut by voice activity detection, and any words found go to the speaker nearest in time. A track that is not separated (the owner's microphone in own-device mode) is cut by voice activity detection and transcribed whole.

   This order replaces "transcribe the whole track, then give each word to a speaker". When one piece of audio held the end of one person and the start of the next with no pause, the speech model dropped the second person's short turn. On the synthetic test recordings the change took word error from 6.1% to 3.6% (Teams call) and from 9.5% to 3.8% (board room), with the share of words under the wrong speaker roughly unchanged.
3. **Turns.** The words of each stretch form a turn. Join neighbouring turns by the same speaker; start a new turn after a gap of about 1.5 seconds or a change of speaker.
4. **Bleed removal.** When the user is on laptop speakers rather than a headset, the microphone also hears the remote attendees, which would repeat their lines under the owner's name. Line up each computer-sound turn with the microphone words heard during it. Where a run of microphone words repeats the turn's words at the same moment (within about half a second), remove the run. This works on words rather than whole turns, because a microphone turn often holds the owner's question and then the remote answer it triggered. The removed words are kept in the raw output, so a wrong removal can be found.
5. **Merge.** Interleave the turns from both tracks by start time into one transcript.
6. **Voiceprint match.** See section 8. The voiceprints are computed straight after speaker separation, because the second pass of section 3.2 (lever 3) runs there: each diarizer segment of one second or longer is compared with the meeting's speakers, and a segment that sounds clearly more like another speaker is kept as a line of its own and flagged with that speaker as a suggestion. Nothing is moved automatically; the reviewer accepts or rejects each suggestion, or all at once. The plan first said two seconds; one second is used because the lines the diarizer gets wrong are mostly shorter than two. On the synthetic test recordings the flagged lines held 36 of the 55 wrongly placed words, with no false flags; accepting them took the wrong-speaker share from 9.4% to 1.9% (Teams call) and from 8.0% to 4.2% (board room).
7. **Flags.** Mark low-confidence words, crosstalk turns and speaker-doubt turns (section 3.2). A word is low-confidence when the speech engine gave it a probability under 0.6 (a starting value, to be calibrated on real recordings; 0.7 marked a word in most lines); punctuation is left out of that, because the engine is often unsure between a comma and a full stop after a word it heard perfectly. A turn is crosstalk when another speaker on the same track talks over it for a quarter of a second or more.
8. **Vocabulary.** Apply the corrections list; when the Whisper engine is in use, also pass the attendee names and the corrected spellings as its prompt. From the command line the list is a JSON file of `{"wrong": ..., "right": ...}` pairs given with `--vocabulary`; the app will pass the `vocabulary` table.

Offline (F10): all models load from a local `models/` folder. Set `HF_HUB_OFFLINE=1` in the pipeline process so nothing tries to reach the internet. As built, the pipeline process also refuses every connection that would leave the laptop and counts the attempts (`app/pipeline/offline.py`); the count is written to the transcript's `meta` block and should be zero. This guards Python's own sockets and is not a firewall, so the Wi-Fi-off run in section 10 is still the proof. The app never looks for new versions online: a new version is installed from the zip file the user is sent, with **Install update from file…** in Settings (`app/updates.py`).

## 8. Speaker naming and voiceprints (F6, F7, F8)

**The owner is recognised automatically in both modes.**

- Own device: the microphone track is the owner by definition.
- Board room: in the room, the owner is matched like any other known voice. On first run the app asks for the owner's name. As built, there is no separate voice-sample step: the owner's voiceprint is saved automatically from their microphone track after the first online meeting, or by naming themselves once in the first board-room meeting, like anyone else.

**Voiceprints.**

- For each separated speaker, compute an embedding from their cleanest 20 to 30 seconds of single-speaker audio (longest turns, no overlap). If the installed pipeline version exposes per-speaker embeddings on its output, use those instead.
- Compare with every saved voiceprint by cosine similarity. Name the speaker automatically when the best match clears a threshold and beats the second-best person by a margin. Do not assume a threshold. On the synthetic test recordings, measured with the pipeline's own embedding model on the pipeline's own speaker separation, the same person scored 0.89 to 0.97 across two meetings and a different person at most 0.36. The build starts with a threshold of 0.7 and a margin of 0.15; real voices will sit closer together, so calibrate on real recordings. Both numbers are in Settings. A voiceprint needs at least three seconds of the speaker talking alone; with less, the speaker can be named but no voiceprint is kept.
- Voiceprints are saved when the user names a speaker or confirms an automatic name, and for the owner's own microphone track. A voice the app named by itself is not added to that person's voiceprints until confirmed, so one wrong match cannot spread.
- A person keeps several voiceprints (up to about ten), matched on the best one. The same voice sounds different through a laptop microphone, a table microphone and Teams audio, so one averaged print per person matches worse.
- Never merge two separated speakers silently. If two speakers match the same person, name both and flag it.

**The People page, as built.** A page of its own (`ui/people_view.py`, opened from **People** in the sidebar) lists every person with their voiceprints and where each came from. It replaces the "Saved voices" list that was in Settings. From it a name can be changed, one voiceprint or all of a person's deleted, and a person deleted; a deleted person's id is never given to anyone new, because transcripts already made still carry it. A person can also be given a voiceprint before any meeting:

- They read a short passage to the chosen microphone (about twenty seconds; the microphone check's verdict refuses a silent, too-quiet or distorted sample), or the user picks a sound file of them talking alone.
- `python -m app.pipeline.enroll <file>` runs as a child process, like the pipeline, with the network blocked. It keeps only the stretches the voice activity detector hears as speech, needs at least five seconds of them, and makes the voiceprint with the same embedding model the pipeline uses, so the two are comparable. The sample's recording is deleted; only the voiceprint and a clip of it are kept (below).
- The voiceprint is saved with `track_type` `sample` or `file`. If it also matches somebody else the app knows, the page says so, because two people with the same voice are never named automatically.
- **Playing a voiceprint back.** A voiceprint is a list of numbers and cannot be turned back into sound, so each one is saved with up to eight seconds of the speech it came from: 16 kHz mono FLAC, about 100 KB, in the voiceprint's own row (`clip`, database layout 3), so it goes whenever the voiceprint does. A sample or a chosen file gives the eight seconds with the most speech (`enroll --clip`); a voice named in a transcript gives the speaker's naming clip, cut from the meeting's track (`store/voice_clips.py`). A voiceprint saved earlier from a meeting still in the list gets its clip the first time the page shows it, found by matching the voiceprint against the meeting's `embeddings.npz`; earlier samples and files have none, and their play button is greyed out. The page plays the clip from memory, never from a file.
- **The layout** (chosen 14 Dec 2026 from five drawn options, after Microsoft's Delve): a searchable list of names with small badges on the left; then a profile card (large badge, name, email, whether the app recognises them, and a strip of the ten voiceprints a person can keep) with a Manage card under it; and beside them the voiceprints as tiles (each its clip drawn as bars, a play button and a delete button), the card to teach the app their voice, and a row of everyone's faces, which plays a person's newest clip. The name and email are changed with the profile card's Edit button, which turns the card into the form (the user picked this over editing in place, labelled rows, or a separate window), so they are not shown twice. When the page is narrower than its two columns need (800 pixels at the least), the cards stack in one column, with Manage last.
- **The list in the sidebar's column** (chosen 15 Dec 2026 from four drawn options: keep the meetings list beside the page, hide it, fold it to a strip, or share the column). The meetings list used to stay beside the People page, so the window showed three lists at once and the profile, 720 pixels wide in a 1280-pixel window, was too narrow for its two columns. Now, as Outlook's People does, the sidebar's column shows the list of people while the page is in front: the heading with Add person, the search box and the names, at the same place and width as the meetings, with processing still at its foot (`PeopleView.side_panel`, shown by the main window). In a narrow window the column and the page take turns, as for meetings: People shows the list, and clicking a person shows their profile. A **Meetings they were in** card, first beside the profile, lists the eight newest meetings whose transcript names the person, with how long they spoke (read from each `transcript.json`, kept until the file changes); clicking one opens its summary on the Meetings page.
- First check, on the synthetic Teams call: the voiceprint made from the owner's microphone track scored 0.995 against the pipeline's own voiceprint for that speaker, 0.972 against the same speaker in the board-room recording, and at most 0.25 against anyone else. It took 20 seconds on the build PC. Real voices on different microphones will sit closer together; a sample recorded on a laptop microphone is expected to match Teams or table-microphone audio less well than a voiceprint learned from such a meeting, and naming the person once in a transcript adds one of those.

Not built: reading who is in a meeting, or anyone's voice, from Microsoft. Microsoft Graph has no way to read a Teams voice profile; only the person themselves can export their enrolment recording, from Teams (Settings, Recognition), and that file can be used here. Listing the people in a live call needs application permissions (a bot), not the signed-in user. The invited attendees of a calendar event can be read with a delegated calendar permission, which would fill the attendee names, but needs an app registration, a sign-in and the network, so it changes N1 and needs sign-off.

**Naming unknown speakers (F7).** After processing, the transcript opens with a side panel listing each unnamed speaker. For each one the app plays a clip of about eight seconds from their longest turn. The user types a name or picks one of the attendee names entered during the meeting. Every line by that speaker updates immediately, and the voiceprint is saved under that name (F8). Auto-named speakers are marked so a wrong match is easy to spot, and renaming one moves the voiceprint to the right person.

## 9. Transcript view, review and export (F9)

- Transcript view: one row per turn with time, speaker name and text. Flagged words and turns are highlighted.
- Review tools: section 3.3.
- Export writes two files from the same in-memory transcript, so they always match the screen: `.docx` and `.txt`, one line per turn in the form `[hh:mm:ss] Name: words`. Flags are not exported. As built, both start with a heading (`export/txt.py`, `header_lines`): the title "Meeting transcript", then `Date:`, `Length:` and `Speakers:` lines and a blank line. The date comes from `meeting.json` or else the folder's name, the length from the recording or else the last line said, and the speakers are listed in the order they first spoke; a line that is not known is left out. In Word the title is a heading. The export window shows the same text to copy, and saves either file wherever the user chooses.
- Corrections are saved to `transcript.json`; the original engine output is kept beside it so scoring always measures the engines, not the edits.
- Look and fit, as built. The app has a light and a dark look (`ui/theme.py`): it starts with the computer's own setting, and a switch at the top left of the sidebar picks one and remembers it. The text is set in Inter, and the clock and the times in JetBrains Mono; both ship with the app in `app/assets/fonts`. Every button, drop-down and text box is drawn from one stylesheet so they share a height, a corner and a border. A drop-down (`theme.DropDown`) opens its list just clear of the box, below it or above when there is no room, with rounded corners and items like a meeting's menu. Processing progress shows in a panel in the sidebar, with the meetings waiting behind it, so it stays in view while another meeting is recorded or reviewed. The window fits any size: it opens no larger than the screen, and below 720 pixels wide the sidebar and the chosen view take turns, the record view stacks, the toolbars wrap, and the naming panel moves under the transcript.

## 10. Privacy and consent (N1, F2)

- Audio, transcripts and voiceprints are stored only in the app's data folder on the laptop. The app has no account and no analytics. Its only upload is to the organisation's own processing server, when that is chosen in Settings: the meeting's recording, attendee names, vocabulary and voiceprints go there for processing and are deleted once the transcript is back (docs/server-design.md). Two more choices, also in Settings, keep the laptop's people, their emails and voiceprints (with the few seconds of speech each was made from), and then its processed meetings with their recordings, on that server for every computer that uses it (docs/shared-library-design.md). These change N1 for an organisation that uses them, and need its sign-off.
- Switch off telemetry in dependencies. `pyannote.audio` 4 has an optional usage-metrics feature; set `PYANNOTE_METRICS_ENABLED=0` in the pipeline process. Also set `HF_HUB_DISABLE_TELEMETRY=1`.
- N1 test: record and process a meeting with Wi-Fi off, and once with Wi-Fi on while watching the app's network activity (Resource Monitor on Windows, Activity Monitor on Mac).
- Voiceprints identify people. Add a "Delete this person's voiceprints" action in the MVP so a request to be forgotten can be honoured. Sharing voiceprints across the team is a later phase and needs the consent and sign-off the requirements already call out.

## 11. Data layout

```
<app data>/
  app.db                      SQLite: people, voiceprints, meetings index, settings, vocabulary
  meetings/<date>_<time>/
    meeting.json              permanent id, mode, start time, devices, speaker count, attendee names
    mic.flac                  track 1
    system.flac               track 2
    transcript.raw.json       engine output, never edited
    transcript.json           current transcript including corrections
    export/                   .docx and .txt
```

```json
{
  "speakers": [
    {"id": "S1", "track": "mic", "person_id": 1, "name": "Owner", "auto_named": true},
    {"id": "S2", "track": "system", "person_id": null, "name": null,
     "clip": {"start": 312.4, "end": 320.1}}
  ],
  "turns": [
    {"start": 12.31, "end": 18.02, "speaker": "S2", "track": "system", "text": "...",
     "flags": ["crosstalk"], "words": [{"w": "...", "start": 12.31, "end": 12.50, "conf": 0.42}]}
  ]
}
```

Times are seconds from the start of the recording, so the same file drives the transcript view, the exports and, in Phase 2, the video links.

Tables: `people(id, name, is_owner)`, `voiceprints(id, person_id, embedding, track_type, meeting_id, created_at)`, `meetings(id, folder, started_at, mode, status)`, `vocabulary(id, wrong, right)`.

As built, layout 4 adds a permanent id (`uid`) to each person, voiceprint and meeting: a random code made once, such as `p_3f9a…`, that would be the same on any computer the row is copied to. The `id` numbers are each computer's own, so they cannot be compared between computers. Nothing reads the permanent ids yet; they are the first step of sharing meetings and voices through the server (docs/shared-library-design.md).

## 12. Repository layout

```
app/
  main.py     starts the app and sets its icon; unexpected errors go to afterword.log in the data folder
  assets/     afterword.ico, the app icon, drawn by scripts/make_icon.py; fonts/, the Inter typeface and its licence (used where Segoe UI is not installed)
  ui/         main_window.py, record_view.py, processing.py, transcript_view.py (with the naming panel), people_view.py (the People page: people, their voiceprints, voice samples), settings_dialog.py, recording_notice.py (the note when a Teams meeting starts recording), theme.py (light and dark looks), widgets.py (level trace, Record button, wrapping row), badges.py (the one badge painter: a small box with 5 pixel corners, a light wash and thin edge of one colour, and an optional drawn icon; every meeting in the list has one, with an icon: recording, waiting, not processed yet, processing, processed, processing failed, interrupted)
  capture/    recorder.py, mic.py, system_win.py, system_mac.py (written, not yet run on a Mac), mic_check.py, sample.py (a voice sample for the People page), teams.py (notices Teams meetings, Windows)
  pipeline/   __main__.py, run.py, audio.py, transcribe.py, diarize.py, align.py, bleed.py, voiceprints.py, enroll.py (a voiceprint from a recording of one person), flags.py, vocabulary.py, offline.py
  store/      db.py, paths.py, transcript.py (corrections to a meeting's transcript), voice_clips.py (the clip kept with a voiceprint)
  export/     docx.py, txt.py
scripts/      setup_models.py, bench.py, score.py, make_icon.py, make_exe.py, make_shortcut.ps1, install.bat, install.command, package.ps1
models/       downloaded at setup, not in git
tests/
docs/INSTALL.md
```

`capture/system_win.py` and `capture/system_mac.py` implement the same small interface (`start`, `stop`, `level`), so the rest of the app has no operating-system branches.

## 13. Build order and cut lines

Build the riskiest parts first and keep something demonstrable at the end of every day.

| When | Work | Result |
|---|---|---|
| Mon 30 Nov | Pipeline as a command-line tool on two pre-made tracks (OBS is fine for making test files; the app never depends on it). Speech to text with both engines, speaker separation, word assignment, `.txt` output. First board-room test recording, with and without a table microphone. Capture spike on Windows. | A transcript with speaker labels from a file, and a first look at board-room quality. |
| Tue 1 Dec | Recorder with consent dialog, device choice, level meters, silence filling. UI shell: record, progress, transcript view. Naming panel. Voiceprint save and match. Bleed removal. Flags. Basic review tools: play a line, edit text, change a line's speaker. `.docx` export. | Record in the app, press Stop, get a named transcript that can be corrected. |
| Wed 2 Dec (morning) | Hand-correct the two reference excerpts and run `score.py`. Second meeting to prove automatic naming. 60-minute run. Wi-Fi-off run. Install script and `INSTALL.md`. Measure processing time. | Acceptance checks run; accuracy and timing numbers ready for the demo. |

Cut order if time runs out, first to go at the top:

1. Second-opinion pass with both engines (planned after the MVP anyway).
2. Split-a-line and merge-speakers review tools (edit text and change-speaker stay). Both built since.
3. Mac computer-sound capture. The Mac build still handles board-room meetings through the microphone; own-device mode on Mac is reported as a known gap against N2.
4. Automatic naming in later meetings (F8). Naming within a meeting still works.

Not cut: two-track recording on Windows, automatic processing, speaker separation, bleed removal, naming, flags, basic review tools, the scoring script and export.

## 14. Acceptance checks

| ID | How it is tested |
|---|---|
| F1 | Record a 60-minute Teams call without touching the app; both files are 60 minutes long. |
| F2 | Removed 11 Dec 2026 (D6): recording starts without a reminder. |
| F3 | In a Teams call, track 1 contains only the user's voice (headset on) and track 2 only the remote voices. |
| F4 | Process the board-room recording once with the count entered and once blank; both complete. |
| F5 | Every turn in the transcript has a start time; spot-check ten against the audio. |
| F6 | Board-room test: each person's lines sit under one label. Online test: all microphone lines carry the owner's name. |
| F7 | Name each unknown speaker from its clip; all of that speaker's lines update. |
| F8 | A person named in meeting 1 appears already named in meeting 2. |
| F9 | Open the `.docx` and `.txt`; both match the screen line for line. |
| F10 | Turn Wi-Fi off, record, stop; processing completes. |
| N1 | Section 10 network check; Teams participant list shows no extra entry. |
| N2 | Full run on one Windows laptop and one Mac, neither with a dedicated graphics card. |
| N3 | `scripts/bench.py` reports processing minutes for the 60-minute recording on both laptops. |
| N4 | `scripts/score.py` reports word error rate and wrong-speaker share for the Teams and board-room references (section 3.5). The reviewer reads the board-room transcript and confirms it works as meeting notes. |
| N5 | A non-developer installs from `INSTALL.md` alone. |

## 15. Install approach for the MVP (N5)

Signed installers are a later phase. For the MVP, ship a zip containing the source, an install script per system, and the diarization model folder.

- The install script installs `uv`, creates the environment from a locked dependency file, and downloads the speech model. This one-time step needs internet; nothing after it does.
- The community-1 diarization pipeline is gated on Hugging Face (account, accepted terms, token). The developer downloads it once and includes the folder in the zip, so the person installing needs no account. Its CC-BY-4.0 licence permits this with attribution.
- A "Start" script (`.bat` on Windows, `.command` on Mac) launches the app.
- As built for Windows: `scripts\install.bat` does the setup and ends by running `scripts\make_shortcut.ps1`, which puts an Afterword shortcut with the app's icon on the desktop and in the Start menu. The shortcut carries the same app ID the app gives itself, so the running window can be pinned to the taskbar. `Start Afterword.bat` in the top folder also launches the app, and `scripts\package.ps1` builds the zip from the committed source plus the diarization model folder, with `.afterword-files` listing what it holds. `NOTICE.md` carries the licence attributions.
- Updates, Windows only: **Install update from file…** takes the zip the user was sent, checks that it holds a newer version of Afterword (one `Afterword-<version>` folder with `app/__init__.py`, `.afterword-files` and a `pyproject.toml` of that version) and matches the `.sha256` file beside it, if there is one, and copies it into the data folder. **Restart to update** starts `app/update_runner.py` from a copy in the data folder, with the Python `.venv` is built on, and quits. The runner waits for the app to end, swaps the files (keeping the old ones in `.update-old`, and removing those the new `.afterword-files` drops), runs install.bat's steps, and starts the app again, which says how it went. A failed step puts the old files back and runs `uv sync` again. A git checkout never updates itself.
- Mac, written but not yet run on a Mac: `scripts/install.command`, `Start Afterword.command`, and computer-sound capture through `catap` in `app/capture/system_mac.py`. If the capture fails, the app records the microphone alone and says why. The first test on a real Mac is still to do, including the two permission prompts and their screenshots for `INSTALL.md`.
- On Mac, the first recording triggers two permission prompts: microphone and system audio recording. When the app is started from a script, macOS attributes the permission to the program that launched it. `INSTALL.md` needs screenshots of both prompts and of where to re-enable them in System Settings.
- `INSTALL.md` also carries the capture advice from section 3.2: headset for Teams, table microphone for the board room.

## 16. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Board-room accuracy is not good enough on a laptop microphone | The main goal is missed in the main use case | Table microphone (D2); speaker count; flags and review tools; measure on day 1 so the gap is known early; Precision or a graphics-card PC as the upgrade (D3) |
| People talk over each other | Words lost and speakers confused in those passages, with any engine | Crosstalk flag sends the reviewer straight to them |
| Wrong automatic name | A line is attributed to the wrong person in meeting notes | Conservative threshold with a margin; mark auto-named speakers; speaker-doubt flags; one-click correction |
| Mac system-sound capture is silent because of a missing permission | Track 2 empty, no remote speakers | Level meter and all-zeros warning during recording; permission steps in the guide |
| Processing a 60-minute meeting on CPU takes long | Slow turnaround; accepted as the price of accuracy within reason. Measured on the build PC (six-core desktop processor, no usable graphics card): speaker separation takes about 0.8 times the length of each track it runs on, and Parakeet about 0.1 times, so a 60-minute meeting needs about 55 minutes. Measured with `scripts/bench.py` on a 62-minute synthetic board-room recording: 54.9 minutes in total (speaker separation 49.5, speech to text 4.3), peak memory 3.1 GB, no network activity. Whisper large-v3 on the same PC takes 3 to 4 times the recording length. Since 10 December 2026 the voice network runs once per window and both speaker-separation networks run on ONNX Runtime, with the same speaker segments: the 61-minute test meeting takes 14.9 minutes in total (speaker separation 9.4, speech to text 4.4), peak memory 4.7 GB. No laptop has been timed. Every measurement is in `benchmarks/README.md`. | Benchmark on day 1; show progress and let the user keep working; report the time at the demo (N3). A coarser speaker-separation window was tried twice and rejected: twice the step halves the separation time, but on the short Teams call it merges two remote speakers and loses words. A graphics-card PC (D3) would be faster still. |
| Dependency install fails on an office laptop (`pyannote.audio` 4 needs ffmpeg through `torchcodec`; proxies block downloads) | N5 fails | Feed audio to the pipeline from memory instead of from files; lock dependency versions; test the install on a clean machine on day 2, not at the demo |
| Recording used without attendees being told | Legal and trust exposure | Not handled by the app since 11 Dec 2026, when the F2 reminder was removed; left to the person recording. Decision D6 |

## 17. Hooks for later phases

- **Phase 2, video (V1–V7).** The recorder already owns the shared timeline and the per-meeting folder; video becomes a third stream written beside the audio. Transcript times are seconds from recording start, which is what V4 needs. On Mac, screen capture uses ScreenCaptureKit and the screen-recording permission.
- **Shared voice library.** Voiceprints live in one table with a stable person ID, so syncing is an export and import of that table once privacy approval exists.
- **Automatic start.** As built for Windows (`app/capture/teams.py`): while the app is open it checks ten times a second whether the Teams app is in a meeting, starts recording when one starts, and stops the recording when it ends. A change has to hold for 0.3 seconds to count as a start and 0.8 seconds to count as an end (longer, because a wrong "ended" would stop a recording mid-meeting); a check takes under a third of a millisecond. The first version checked every two seconds and reacted 3 to 5 seconds late. A recording started by hand is never stopped automatically. It can be switched off in Settings.
  - Test meetings on 1 Dec 2026 showed that no Teams process starts or exits with a meeting, so the watcher uses two other signs. Windows marks the Teams app as using the microphone from the pre-join screen until the meeting window closes, whether or not the user is muted. The pre-join window's title starts with "Meeting join", so a meeting counts as started once the microphone is in use and no window has that title.
  - Not yet tested: a meeting with other people in it, an incoming call, and Teams in a language other than English (the pre-join title would not be recognised, so the offer would appear about 20 seconds early). Teams in a browser and other meeting apps are not noticed.
- **Installers.** PyInstaller or Briefcase bundles, code signing on both systems, and a proper app bundle on Mac so the permission prompts name the app.
- **Better engines.** Any new speech or diarization model is scored against the same references before it replaces the current one.

## 18. References (not dependencies unless listed in section 4)

- pyannote community-1 pipeline, benchmarks, offline loading and speaker-count options: https://huggingface.co/pyannote/speaker-diarization-community-1
- pyannoteAI model comparison (community-1 and Precision): https://docs.pyannote.ai/models.md
- pyannote.audio 4 telemetry settings: https://pypi.org/project/pyannote-audio/4.0.4/
- NVIDIA Sortformer four-speaker limit: https://huggingface.co/nvidia/diar_sortformer_4spk-v1
- Open ASR Leaderboard figures, October 2026 summary: https://pinggy.io/blog/best_open_source_self_hosted_speech_to_text_models/
- Open ASR Leaderboard figures, November 2026 summary: https://micdrop.dev/blog/top-open-source-speech-to-text-models
- onnx-asr, Parakeet and Whisper on ONNX Runtime with VAD, timestamps and log probabilities: https://pypi.org/project/onnx-asr/
- Apple, capturing system audio with Core Audio taps: https://developer.apple.com/documentation/coreaudio/capturing-system-audio-with-core-audio-taps.md
- catap, Python bindings for Core Audio taps: https://pypi.org/project/catap/0.5.2/
- AudioTee, Swift command-line capture of Mac system audio: https://github.com/makeusabrew/audiotee
- Notes on silent permission failures and Bluetooth call-quality audio on Mac: https://dev.to/nickdelv/2000-buffers-of-nothing-3i8
- PyAudioWPatch, WASAPI loopback recording on Windows: https://github.com/s0d3s/PyAudioWPatch/
- ownscribe, an open-source local meeting transcriber with a similar design, useful to read: https://pypi.org/project/ownscribe/0.4.0/
- OBS Studio, for making two-track test recordings only.
