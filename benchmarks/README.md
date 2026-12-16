# Test results

Every timing and accuracy test of Afterword, oldest first. This page is written by `scripts/benchlog.py` from [results.json](results.json), which holds more detail on each run. Do not edit this page: change the JSON and run `python scripts/benchlog.py render`.

## Adding a test

Every test worth comparing against later goes in here, whatever it measured.

| What you ran | Command |
|---|---|
| The whole pipeline on a meeting folder, timed and scored | `python scripts/bench.py <folder> --record "what this run tries"` |
| A folder the pipeline has already processed | `python scripts/benchlog.py record <folder> "what this run tried"` |
| Anything else (one part timed, a check, another model) | `python scripts/benchlog.py add "what was tested" --result seconds=12.5 --note "..."` |

- `bench.py` rewrites the transcript files in the folder it is given. Run it on a copy of a `test-data` folder to keep the baseline there.
- Add `--solution <key>` to tie a run to a row of the table of solutions below, and `--note "..."` for anything a later reader needs to know, such as other programs running at the time.
- `add` also takes `--kind`, `--recording`, `--method`, and `--results-file <file.json>` for results too large for the command line.
- The raw output of every pipeline run is copied to `test-data/benchmark-runs/<id>/`. That folder is never committed, so it exists only on the computer that made it.
- To correct or extend an entry, edit `results.json` and run `python scripts/benchlog.py render`.

## Reading the numbers

- **Word errors:** words wrong, missing or extra, as a share of the reference words (`scripts/score.py`).
- **Wrong speaker:** the share of transcribed words placed under the wrong person. "After suggestions" is the same figure if a reviewer accepted every speaker the app suggested.
- **Speaker error (DER):** diarization error rate from pyannote.metrics, overlapping speech included, no collar. It counts time, not words: missed speech, false speech and speech given to the wrong person. The reference marks whole turns, pauses included, so missed speech is overstated; compare runs with each other, not with published figures.
- **x length:** processing time divided by the length of the recording. 0.17 means an hour takes about ten minutes.

## Solutions tried, and how to go back to one

| Key | What it is | Status | To run it again |
|---|---|---|---|
| `stand-in` | No speaker model: speaker segments are read from reference.json. Checks transcription and assembly only. | Plumbing check, 30 Nov 2026. | test-data/benchmark-runs/2026-11-30-first-builds/scripts/standin_check.py |
| `community-1-stock` | pyannote speaker-diarization-community-1 exactly as pyannote runs it: PyTorch, a 10-second window every second, the voice network run once for every window and speaker slot. | Shipped in app 0.1.0 to 0.2.9. | Check out commit abeef78 (version 0.2.9). In later code, `Diarizer(models_dir, onnx=False)` gives the same speaker segments, only faster. |
| `community-1-stock-coarser-step` | The stock pipeline with a window every 2 or 5 seconds, set by overwriting pyannote's settings after loading. | Trial, 30 Nov 2026. Not adopted then. | test-data/benchmark-runs/2026-11-30-first-builds/scripts/try_steps.py at commit abeef78 or earlier |
| `community-1-onnx-embedding-swap` | The stock pipeline with only the voice network swapped for pyannote's own ONNX WeSpeaker class, loading the public ONNX copy of the same weights (onnx-community/wespeaker-voxceleb-resnet34-LM). That class crops each speaker's frames before the network. | Trial, 10 Dec 2026. About 5 times faster, but its labels differed from stock by up to 1.2% of speech time. Not adopted: community-1-onnx-step-0.1 is as fast and gives identical segments. | test-data/benchmark-runs/2026-12-10-onnx-swap-trial/scripts/bench_swap.py --engine onnx |
| `community-1-shared-windows` | Same model, same 1-second step, PyTorch. The voice network runs once per window that has speech, and that window's speakers share the result. | Tested 10 Dec 2026: speaker segments identical to stock. | `Diarizer(models_dir, onnx=False)` in app/pipeline/diarize.py |
| `community-1-onnx-step-0.1` | As above, with both networks run by ONNX Runtime instead of PyTorch. | The default from 10 Dec 2026 (branch speed-up-and-test-record). Speaker segments identical to stock on all three recordings; the hour takes 15 minutes instead of 54. | `Diarizer(models_dir)` |
| `community-1-diarize-fast` | Another session's separate build of the same idea, made the same day: voice network once per window (11 windows at a time), both networks on ONNX Runtime, in app/pipeline/diarize_fast.py. | Committed on the local branch faster-speaker-separation (bfa1591), 10 Dec 2026, and never merged. Its author reported identical segments on all three recordings. The branch was deleted on 14 Dec 2026: community-1-onnx-step-0.1, the build in the app, does the same and more (it also skips windows with no speech and checks each converted network against PyTorch), and took as long on the hour (562 s against 558 s). Its one difference, 11 windows at a time through the voice network, gained nothing. | Not possible: the branch and its commit were deleted on 14 Dec 2026. `Diarizer(models_dir)` runs the equivalent build in the app. |
| `community-1-onnx-step-0.2` | As above, with a window every 2 seconds instead of every second. | Tested 10 Dec 2026 and not adopted. A third faster again and no worse on the hour recording, but on the 2-minute Teams call it merged two remote speakers and lost 19 of 329 words; the 30 Nov trial of the same step on the stock pipeline did the same. | `Diarizer(models_dir, step=0.2)`, or set `SEGMENTATION_STEP = 0.2` in app/pipeline/diarize.py |
| `engine-whisper-large-v3` | Speech to text by Whisper large-v3 instead of Parakeet. Speaker separation is unaffected. | Selectable since 30 Nov 2026. Takes 3 to 4 times the recording length on this PC. | `python scripts/bench.py <folder> --engine whisper` |
| `nemotron-3-offline` | NVIDIA Nemotron 3 Diarization given the whole recording at once (30.4 s setting). | Trial, 9-10 Dec 2026. Not in the app; needs its own Python environment. | test-data/benchmark-runs/2026-12-10-nemotron/scripts/run_nemotron.py --mode offline |
| `nemotron-3-streaming` | Nemotron 3 Diarization fed piece by piece as a live meeting would be, at several delays. | Trial, 9-10 Dec 2026. Not in the app. | test-data/benchmark-runs/2026-12-10-nemotron/scripts/run_nemotron.py --mode low_latency (or --custom chunk,lookahead) |
| `nemotron-3-two-pass` | Nemotron run twice: the second pass starts with the speaker memory the first ended with. Our own technique, relying on the model's internals. | Trial, 10 Dec 2026. Not in the app. | test-data/benchmark-runs/2026-12-10-nemotron/scripts/two_pass.py or two_pass_builtin.py |
| `nemotron-two-pass-in-app` | Nemotron 3 Diarization inside the app's pipeline (app/pipeline/nemotron.py): two passes over each track with several speakers, the second starting with the speaker memory the first ended with. Voiceprints (WeSpeaker) and speech to text (Parakeet, one speaker stretch at a time) are unchanged. Everything is done after the meeting. | Built 10 Dec 2026 in the shared folder, not committed. The default when the model is installed; pyannote stays as the fallback. | `python scripts/bench.py <folder copy> --diarizer nemotron --no-live` |
| `nemotron-two-pass-in-app-live` | As nemotron-two-pass-in-app, with a low-priority worker (app/pipeline/live.py) doing the first speaker pass and speech to text while the meeting is being recorded. After Stop the pipeline does the second pass and voiceprints, and transcribes again only the stretches whose edges the second pass moved by more than 0.1 s. | Built 10 Dec 2026 in the shared folder, not committed. On by default; a switch in Settings turns it off. | play_live.py <test meeting> <work folder> --speed 1 (in test-data/benchmark-runs/2026-12-10-nemotron/scripts once copied there), which plays the recording to the worker and then runs the pipeline with and without the live work |
| `nemotron-two-pass-in-app-int8` | As nemotron-two-pass-in-app, with the 8-bit build of Parakeet for speech to text (Settings > Processing > Use the smaller speech model). | Built 10 Dec 2026 on local branch nemotron-and-live (commit d6d1f5c). Off by default until the user decides. | `python scripts/bench.py <folder copy> --engine parakeet-int8 --no-live` on that branch |
| `nemotron-two-pass-in-app-fast-voiceprints` | As nemotron-two-pass-in-app, with voiceprints made without loading pyannote (ONNX backbone plus the last layer saved beside it), and, with live work, the voiceprint check's segment prints made by the live worker during the meeting. | Built 10 Dec 2026 on local branch nemotron-and-live (commit bdb4b59). | `python scripts/bench.py <folder copy> --no-live` on that branch; play_live.py for the live version |
| `nemotron-short-second-pass` | As nemotron-two-pass-in-app-fast-voiceprints, with the second speaker pass stopped early. The first pass has met a speaker once it has heard 2 seconds of them; the second pass reads on until two 27-second pieces in a row, both starting after the first pass had met everyone, match the first pass to within half a second, and the first pass's labels are used from there on (second_pass in app/pipeline/nemotron.py). If they never match it reads to the end, as before. | The default from version 0.2.15. Tested 14 Dec 2026 (its runs are stamped 13 Dec, the date in UTC) and merged the same day (pull request 53). On the hour recording the second pass reads 18 of 61 minutes and the wait after Stop falls from 145 s to 77 s; wrongly labelled words 15 instead of 26. No change on the two 2-minute recordings. | From version 0.2.15: `python scripts/bench.py <folder copy> --no-live`. finish_saved.py in test-data/benchmark-runs/2026-12-14-shorter-second-pass/scripts finishes the hour from the during-meeting work saved beside it, without replaying it. To go back to the full second pass, set MATCHING_PIECES in app/pipeline/nemotron.py higher than any recording has pieces. |
| `live-worker-finishes-the-meeting` | As nemotron-short-second-pass, and the live worker is not closed when the recording stops. It is told, finishes what it can, saves, and waits up to 5 minutes with its models in memory; when the app asks, it runs the pipeline itself at normal priority with those models (`finish` in app/pipeline/live.py, `Loaded` in app/pipeline/run.py), so nothing is loaded twice. The processing panel reads its progress from the worker's log and starts the usual program if the worker has gone or goes part way. | The default from version 0.2.16. Tested 14 Dec 2026 (some runs are stamped 13 Dec, the date in UTC) and merged the same day (pull request 56). Wait after Stop, kept worker against a new program on the same live work: Teams call 8.7 s against 19.2 s; 2-minute board room 11.6 s against 21.1 s; hour board room 70.6 s against 79 s. Transcripts identical, times included. The worker's memory (3.5 to 4.1 GB) is held until it has finished instead of being freed and loaded again. | From version 0.2.16, with PYTHONPATH on the code: `python play_keep.py <test-data folder> <work folder>`, from test-data/benchmark-runs/2026-12-14-keep-worker-after-stop/scripts. It plays the recording at meeting speed (61 minutes for the hour), has the worker finish it, then runs a new program on the same live work. play_panel.py beside it does the same through the app's processing panel. |
| `speech-found-during-the-meeting` | As live-worker-finishes-the-meeting, and the speech detector's reading of each several-speaker track is made during the meeting. The detector (Silero) only looks backwards, so the live worker scores its 32 ms frames as the sound arrives, five seconds at a time, and saves the scores and the model's memory (transcribe.SpeechPass, <track>.speech.npz in the live folder); after Stop the pipeline scores what is left and gets the same stretches of speech as a reading of the whole track. The detector also runs on one processor thread instead of all of them. | The default from version 0.2.17. Tested 14 Dec 2026 and merged the same day (pull request 58). Wait after Stop with the kept worker, against 0.2.16 the same day: hour board room 49.2 s against 70.6 s; 2-minute board room 10.4 s against 11.6 s; Teams call 5.6 s against 8.7 s (about 1 s of that is this change; the rest is a quieter PC). Transcripts identical to a run without it, times included. | From version 0.2.17, with PYTHONPATH on the code: `python play_keep.py <test-data folder> <work folder>`, from test-data/benchmark-runs/2026-12-14-ideas-3-and-4/scripts. It plays the recording at meeting speed (61 minutes for the hour), has the worker finish it, then runs a new program on the same live work. profile_vp.py beside it gives the step-by-step timing of one run. |
| `nemotron-transformer-in-onnx-runtime` | The speaker model's 31 transformer layers run in ONNX Runtime instead of PyTorch, from a file exported from the model; the model's memory of voices and everything else stay as they are. | Tried 14 Dec 2026 and not adopted. Transcripts identical on the three recordings, and no time saved after Stop: on the hour the speaker step took 31.6 s against 28.5 s, and the whole wait 72.1 s against 69.1 s. It would need a 396 MB file made on each computer. An 8-bit copy is 14% quicker per piece and changes the model's output; not taken further. | With PYTHONPATH on main at ffe7813: `python nemo_onnx.py <folder>` exports and times the transformer; `python inproc_onnx.py <saved live folder> <test-data folder> <work folder> --onnx <folder>/tower.onnx` runs a meeting with it. Both in test-data/benchmark-runs/2026-12-14-ideas-3-and-4/scripts. |
| `faster-sound-reading` | A track is decoded by 4 threads, 30-second blocks side by side, and resampled in order, so the samples are the same; digital silence at the start of a track is not resampled until something follows it, and a track silent throughout not at all. The two tracks are read at the same time. | The default from version 0.2.24. Tested 14 Dec 2026 and merged the same day (pull request 75). Hour, worker kept: 48.6 and 45.0 s after Stop against 54.1 and 49.5 s (reading 1.6 s against 4.8 to 6.2 s); 2-minute recordings unchanged. Same samples on every file tried, same transcripts. | From version 0.2.24, with the scripts in test-data/benchmark-runs/2026-12-14-five-more-speed-ideas/scripts: check_read.py and abc.ps1 there. |
| `voiceprints-beside-speech-to-text` | With the live worker's speech model in memory, speech to text starts beside the voiceprints, on the speaker stretches as they are before the voiceprint check marks any segment. The pipeline then takes the engine's words for every exact piece already given to it (pieces.heard engine_said) and gives it only the pieces the check cut differently. | The default from version 0.2.24. Tested 14 Dec 2026 and merged the same day (pull request 78). Same transcripts on every run. On a quieter PC, worker kept: hour 47.4 s after Stop against 51.5 s (medians of three); 2-minute board room 8.2 and 8.8 s against 11.3 and 9.4 s; Teams call 6.8 and 6.9 s against 7.7 and 8.3 s. On a busy PC it saved little: it needs free processor cores. | From version 0.2.24, with the scripts in test-data/benchmark-runs/2026-12-14-five-more-speed-ideas/scripts: abc.ps1 there. |
| `speech-to-text-during-speaker-pass` | As voiceprints-beside-speech-to-text, and also beside the speaker step: tracks holding one person are finished while the speakers of the others are separated, and once the first speaker pass is done its pieces are transcribed while the second pass runs (the end of the meeting keeps the first pass's labels whenever the second pass stops early). | The default from version 0.2.24. Tested 14 Dec 2026 and merged the same day (pull request 78). Same transcripts on every run. On a quieter PC, worker kept: hour 46.1 s against 51.5 s (medians of three; 47.4 s with idea 4 alone); 2-minute board room 8.0 and 8.2 s; Teams call 7.8 and 6.8 s. On a busy PC the second speaker pass slowed by as much as speech to text saved. | From version 0.2.24, with the scripts in test-data/benchmark-runs/2026-12-14-five-more-speed-ideas/scripts: abc.ps1 there. |
| `second-pass-during-meeting` | The live worker makes the second speaker pass during the meeting: as soon as the first pass has met everyone it has heard, from the memory of voices then, starting again whenever someone new is met, and keeping the sound from the start (up to 30 minutes) for it. Once it has caught up, the pieces to transcribe and print follow its labels. The pipeline uses it if nobody new was met after it started (nemotron.SecondPass, <track>.second.npz). | The default from version 0.2.24. Tested 14 Dec 2026 and merged the same day (pull request 74). Wait after Stop, worker kept: hour 19.8 s against 49.2 s (speaker step 0.8 s); 2-minute board room 8.0 s against 10.4 s; Teams call 4.0 s against 5.6 s. Scores unchanged (268/269, 12, 13 word errors; 15, 0, 0 wrong-speaker words). The worker uses about 1 core during an hour's meeting instead of 0.7. | From version 0.2.24, with the scripts in test-data/benchmark-runs/2026-12-14-five-more-speed-ideas/scripts: play_keep.py and snap_exp.py there. |
| `draft-transcript-at-stop` | The live worker saves a draft of the transcript (live/draft.json) every time it saves, and at Stop: the words found so far, under the speakers of the first speaker pass. The page of a meeting being processed shows it under the progress card, updated as it changes. | The default from version 0.2.24. Tested 14 Dec 2026 and merged the same day (pull request 79). Ready 0.02 to 0.6 s after Stop. Holds 99.5 % of the hour's final words (97.4 % under the same speaker), 97.5 % of the Teams call's (99.0 %), 72 % of the 2-minute board room's (99.1 %), where the worker was 35 s behind. Making it takes 0.25 s on the hour. | From version 0.2.24, with the scripts in test-data/benchmark-runs/2026-12-14-five-more-speed-ideas/scripts: draft_check.py there. |
| `prints-and-speech-pieces-at-once` | After Stop, each speaker's voiceprint is made in its own thread on the one voiceprint model (up to 5 at once), and speech-to-text pieces that nothing holds the words of yet go to the speech model 3 at once, ahead of the loop that takes them in order (run._speaker_prints, run._HearingAhead). The models give the same numbers whichever thread runs them, so the transcript is the same. | Tested 15 Dec 2026 overnight; merged into main. Wait after Stop with the kept worker: hour 9.2 -> 8.2 s, 2-minute board room 6.9 -> 5.4 s, Teams call 3.0 -> 2.9 s; transcripts, times, speakers and voiceprints identical. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: abprof.ps1 -Trees "<main>,<branch>" then sumprof.py. |
| `interval-lookups` | spoken_segments, speaker_stretches, clean_intervals and flag_turns look only at the intervals near each segment (align.IntervalIndex: intervals sorted by start, with the latest end so far), instead of at every one. The arithmetic is the same, in the same order, so the output is the same. speaker_stretches also runs in the live worker during the meeting. | Tested 15 Dec 2026; merged into main. The four steps on the hour: 0.81 s -> 0.01 s. Wait after Stop with the kept worker: hour 9.6 -> 8.7 s, Teams call 3.3 -> 3.0 s, 2-minute board room within noise; transcripts identical. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: steps_bench.py, then abprof.ps1 and sumprof.py. |
| `track-copy-from-worker` | The live worker keeps each track as the file holds it (audio.RecordedTrack: the recorder's blocks rounded to the file's 24-bit steps and resampled by the same resampler; digital silence counted, at most 2 hours of sound, about 230 MB an hour). After Stop the pipeline uses it instead of reading the file, when the finished file is 24-bit FLAC holding exactly the frames handed over; otherwise it reads the file as before. | Tested 15 Dec 2026; merged into main. Hour: wait after Stop 10.3 -> 7.3 s (reading 2.2 -> 0.2 s); 2-minute recordings within noise. Transcripts identical, also end to end through the recorder. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: CONVERT24=1 TRY_RECORDED=1 abprof.ps1, sumprof.py; play_rec.py. |
| `sooner-live-notes` | Live notes that keep closer to the meeting (option B): a one-speaker track looks for a cut every 5 or 10 s instead of every 30 s (pieces.CHECK_SECONDS), and the live worker saves its work and the draft every 5 s instead of 15 s (live.SAVE_EVERY_SECONDS). | Adopted 15 Dec 2026 with cuts every 5 s and saves every 5 s. Accuracy: no loss on the three test recordings (hour 4.23 % word errors with 30 s, 4.18 % with 10 s or 5 s). Delay, real-time playback: on the Teams call the notes ran 13 s behind instead of 31 s (median), first words at 24 s instead of 45 s; in the board room 25 s instead of 29 s, as there the speaker step sets the pace; over 30 minutes of the hour-long board room 34 s instead of 39 s, worst 63 s instead of 162 s. Processor use and memory the same, Stop to done the same or shorter (30 minutes: 8.3 s instead of 13.6 s), transcripts equally accurate. Not yet tried on a real (not synthetic) meeting. |  |
| `transcript-open-speed` | The transcript page fits its row heights only when something they depend on has changed since the last fit (column widths, hidden columns, badges inline, the font, any cell), and remembers each time, name and badge cell's size, which depends only on its words, font and padding. Each line's wrapped words also remember their height, by the words, the column's width, the fonts and the badges that follow them. | Tested 15 Dec 2026; merged into main. Opening an hour's transcript (533 lines): first time about 1.22 -> 0.8 s, again about 0.7 -> 0.45-0.6 s. Every row height and column width the same as before. With each line's height remembered as well (second pull request): reopening about 0.59 -> 0.43 s, the first time about 0.93 -> 0.82 s. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: ui_timings.py and layout_dump.py on a copy of the app's data folder. |
| `prints-during-meeting` | The live worker makes each speaker's voiceprint during the meeting, every 30 s of scored sound, from the audio the pipeline would choose for it among the settled segments, cut from its exact copy of the track (track-copy-from-worker). After Stop the pipeline uses one only when it chooses exactly the same samples, from that copy, with the worker's model. | Tested 15 Dec 2026; merged into main. Wait after Stop: 30-minute board room 6.5 -> 5.1 s, Teams call 3.5 -> 2.4 s, 2-minute board room within noise. Transcripts and voiceprints identical; a real 30-minute playback reused 4 of 5 prints. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: play_rec.py, then CONVERT24=1 TRY_RECORDED=1 TRY_MADE_PRINTS=1 abprof.ps1 and sumprof.py. |
| `owner-print-early` | A track holding one person (the owner's microphone in an online meeting) gets its voiceprint from that person's longest turns, after speech to text and bleed removal. It is now made as soon as the track's words are known (finished beside the speaker step), beside the rest, and used after bleed removal when the turns choose exactly the same audio; otherwise it is made again as before. | Tested 15 Dec 2026; merged into main. Teams call: wait after Stop 2.55 -> 2.15 s (medians of 4). Transcripts and voiceprints identical. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: when_quiet.ps1 / abprof.ps1 with CONVERT24, TRY_RECORDED and TRY_MADE_PRINTS, then sumprof.py. |
| `segment-checks-at-once` | The voiceprint check embeds the segments the live worker did not print during the meeting (mostly those near the end) four at once on the one model, instead of one after another; the flags are the same. | Tested 15 Dec 2026; merged into main. 30-minute board room: wait after Stop 6.4 -> 5.7 s (medians of 4). Transcripts and voiceprints identical. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: when_quiet.ps1 / abprof.ps1 with CONVERT24, TRY_RECORDED and TRY_MADE_PRINTS, then sumprof.py. |
| `ai-check-and-summary-at-once` | When a meeting is checked and summarised automatically, the word check and the summary are asked for at once (one of each kind at a time) instead of the summary waiting for the check. The summary is written from the transcript as it is then; names added afterwards make it stale and Summarise again includes them (the user's choice, 15 Dec 2026). | Tested 15 Dec 2026; merged into main. On the 30-minute test meeting with the user's service (OpenAI): check 35-40 s, summary 24-28 s; one after the other 59-67 s, at once 35-44 s. | With the scripts in test-data/benchmark-runs/2026-12-15-overnight-speed/scripts: when_quiet.ps1 / abprof.ps1 with CONVERT24, TRY_RECORDED and TRY_MADE_PRINTS, then sumprof.py. |
| `words-first-live-notes` | Live notes show words first and speakers later (option A): each track also runs a quick transcript on a thread of its own (live.QuickNotes: looks every 2 s, cuts at a 0.4 s pause, at most 8 s), shown as 'Speaker ?' until the speaker pass settles that stretch; the draft is written every second when it changes and the screen looks every 0.5 s. The quick transcript skips ahead when more than 30 s behind and gives way while the track's own work is more than 40 s (several speakers) or 30 s (one speaker) behind. | Trial on branch live-words-first (4961045), 15 Dec 2026, not merged. Quiet PC, real-time playback, against main: words on screen a median 3.2-4.5 s after they are said instead of 14-34 s; over 30 minutes 3.5 s (9 in 10 within 5.3 s) instead of 27 s; speaker numbers as soon as before (30 minutes: 26 s); every turn shown before Stop; transcripts and speakers unchanged; Stop to done the same; the worker uses about 0.5 core more (1.6 instead of 1.1 over 30 minutes). On a busy PC an earlier version starved the speaker pass; the give-way rule was added for that and is not yet tested on a busy PC. |  |
| `streaming-live-notes` | The live notes' newest words come from a streaming (cache-aware) speech model, NVIDIA Nemotron Speech Streaming EN 0.6B, 560 ms chunks, 8-bit, run by sherpa-onnx, instead of the quick draft's Parakeet pieces. Loaded first and fed straight from the pipe, with drafts while the other models load; one stream per track on its own thread with one processor thread; begun again warm every 30 s in a 2 s pause (the last 3 s heard again); streams stop between chunks at the finish. Drafts written 4x a second, looked at 5x a second, new words added to the notes. setup_models.py downloads the model (hash-checked); without it the quick draft is used. The transcript after the meeting is unchanged (Parakeet). | Tested 15-16 Dec 2026 overnight; not merged. Local branches live-latency-overnight (on live-words-first) and live-latency-overnight-rebased (5163c5f, on main 8600215, full suite green). Against main on the same night: turns shown 0.3-0.6 s after they end against 14-60 s, first words 5-8 s against 17-92 s, transcripts and speakers identical, worker +0.6-1.5 cores, peak memory +0.7 GB, wait after Stop within about a second. Kroko (AFTERWORD_STREAMING_MODEL=kroko) costs almost nothing extra but its free models are CC-BY-SA. | Replays: test-data/benchmark-runs/2026-12-16-live-streaming/scripts/run_stream_sims.ps1 (stream_sim.py, sherpa-env), score_stream.py. Real time: run_lag.ps1 (lag_words.py) with the worktree's own venv (sherpa-onnx installed) and models/nemotron-speech-streaming-en-0.6b-560ms-int8. |

## Whole pipeline

### Recording not known

| Date | Run | Speaker separation | Total s | Separation s | Voiceprints s | Speech to text s | Id |
|---|---|---|---|---|---|---|---|
| 2026-12-01 | A slow run the log does not identify | `community-1-stock` | 188.6 | 165.8 | 3.6 | 18.2 | `2026-12-01-unidentified-slow-run` |

### 01-teams-call

Synthetic Teams call, 2.1 minutes (123.2 s), two tracks: Alex on the microphone, three remote voices on the computer sound. 329 reference words.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | Plumbing check, first try |  | `stand-in` |  |  |  |  |  |  |  | 6.1 | 0.0 |  |  | `2026-11-30-01-teams-call-stand-in-first-try` |
| 2026-11-30 | Plumbing check: speaker segments taken from the reference | 0.1.0 | `stand-in` | Parakeet v2 |  |  |  |  |  |  | 4.26 | 0.0 | 0.0 | 0.0 | `2026-11-30-01-teams-call-stand-in` |
| 2026-11-30 | First run with the real speaker model |  | `community-1-stock` |  |  |  |  |  |  |  | 3.6 | 10.2 |  |  | `2026-11-30-01-teams-call-first-real-run` |
| 2026-11-30 | Second run, timed from outside |  | `community-1-stock` |  | 129.1 | 1.048 |  |  |  |  | 3.6 | 10.0 |  |  | `2026-11-30-01-teams-call-second-real-run` |
| 2026-11-30 | Parakeet with a five-entry vocabulary list | 0.1.0 | `community-1-stock` | Parakeet v2 | 117.8 | 0.956 | 100.1 |  | 17.4 |  | 3.04 | 9.97 | 9.97 | 17.31 | `2026-11-30-01-teams-call-parakeet-vocabulary` |
| 2026-11-30 | Whisper large-v3 with the vocabulary list as a prompt | 0.1.0 | `community-1-stock` | Whisper large-v3 | 494.6 | 4.014 | 103.1 |  | 391.3 |  | 1.52 | 9.46 | 9.46 | 17.31 | `2026-11-30-01-teams-call-whisper-vocabulary` |
| 2026-11-30 | Stock pipeline with a window every 2 seconds | 0.1.0 | `community-1-stock-coarser-step` | Parakeet v2 | 95.6 | 0.776 | 69.8 |  | 25.6 |  | 11.25 | 10.86 | 10.86 | 28.65 | `2026-11-30-01-teams-call-stock-step-0.2` |
| 2026-11-30 | Stock pipeline with a window every 5 seconds | 0.1.0 | `community-1-stock-coarser-step` | Parakeet v2 | 36.8 | 0.299 | 19.1 |  | 17.5 |  | 5.78 | 17.09 | 17.09 | 28.24 | `2026-11-30-01-teams-call-stock-step-0.5` |
| 2026-11-30 | First scripts/bench.py run |  | `community-1-stock` |  |  | 0.98 |  |  |  |  | 3.6 | 10.0 |  |  | `2026-11-30-01-teams-call-first-bench` |
| 2026-11-30 | After the voiceprint second pass was added | 0.1.0 | `community-1-stock` | Parakeet v2 | 130.0 | 1.055 | 103.2 | 2.9 | 22.9 |  | 4.26 | 9.4 | 1.88 | 17.31 | `2026-11-30-01-teams-call-voiceprint-second-pass` |
| 2026-11-30 | End to end through the app | 0.1.0 | `community-1-stock` | Parakeet v2 | 142.3 | 1.155 | 118.4 | 3.0 | 20.0 |  | 3.65 | 9.4 | 1.88 | 17.31 | `2026-11-30-01-teams-call-through-the-app` |
| 2026-11-30 | After the voiceprint pass and review flags |  | `community-1-stock` |  | 133.7 | 1.085 | 111.1 | 3.0 | 18.7 |  | 4.3 | 9.4 | 1.9 |  | `2026-11-30-01-teams-call-flags-added` |
| 2026-12-01 | Packaged install, run from its own folder |  | `community-1-stock` |  | 175.1 | 1.421 | 155.9 | 2.5 | 15.9 |  | 4.3 | 9.4 |  |  | `2026-12-01-01-teams-call-packaged-install` |
| 2026-12-01 | scripts/bench.py from the repository |  | `community-1-stock` |  |  | 0.88 |  |  |  | 3.3 |  |  |  |  | `2026-12-01-01-teams-call-bench-repo` |
| 2026-12-01 | scripts/bench.py from the packaged install |  | `community-1-stock` |  |  | 0.86 |  |  |  | 3.3 |  |  |  |  | `2026-12-01-01-teams-call-bench-packaged-install` |
| 2026-12-01 | Baseline kept in test-data | 0.1.0 | `community-1-stock` | Parakeet v2 | 109.4 | 0.888 | 89.7 | 3.3 | 15.5 |  | 4.26 | 9.4 | 1.88 | 17.31 | `2026-12-01-01-teams-call-baseline` |
| 2026-12-09 | Speaker count given | 0.2.6 | `community-1-stock` | Parakeet v2 | 138.5 | 1.124 | 109.6 | 3.6 | 24.3 |  | 4.26 | 9.4 | 1.88 | 17.31 | `2026-12-09-01-teams-call-count` |
| 2026-12-09 | No speaker count, attendee names typed in | 0.2.6 | `community-1-stock` | Parakeet v2 | 112.2 | 0.911 | 92.8 | 3.4 | 15.1 |  | 4.26 | 9.4 | 1.88 | 17.31 | `2026-12-09-01-teams-call-names` |
| 2026-12-09 | No speaker count and no names | 0.2.6 | `community-1-stock` | Parakeet v2 | 107.6 | 0.873 | 87.6 | 3.2 | 15.9 |  | 4.56 | 6.27 | 3.76 | 20.66 | `2026-12-09-01-teams-call-nothing` |
| 2026-12-10 | Baseline at app 0.2.9, just before the speed-up | 0.2.9 | `community-1-stock` | Parakeet v2 | 132.1 | 1.072 | 109.1 | 3.6 | 18.4 |  | 4.26 | 9.4 | 1.88 | 17.31 | `2026-12-10-01-teams-call-baseline-0.2.9` |
| 2026-12-10 | ONNX Runtime, shared windows, 2-second step | 0.2.9 | `community-1-onnx-step-0.2` | Parakeet v2 | 116.6 | 0.946 | 52.5 | 7.1 | 55.6 | 3.99 | 11.25 | 10.86 | 6.58 | 28.65 | `2026-12-10-01-teams-call-onnx-runtime-shared-windows-2-second-step` |
| 2026-12-10 | ONNX Runtime, shared windows, 1-second step | 0.2.9 | `community-1-onnx-step-0.1` | Parakeet v2 | 159.6 | 1.295 | 94.0 | 11.8 | 52.6 | 4.28 | 4.26 | 9.4 | 1.88 | 17.31 | `2026-12-10-01-teams-call-onnx-runtime-shared-windows-1-second-step` |
| 2026-12-10 | Nemotron in the app: started during the meeting, finished after it | 0.2.9 | `nemotron-two-pass-in-app-live` | Parakeet v2 | 28.7 | 0.233 | 12.7 | 11.1 | 4.2 |  | 3.95 | 0.0 | 0.0 | 1.77 | `2026-12-10-01-teams-call-nemotron-in-the-app-started-during-the-meeting-finished-after-it` |
| 2026-12-10 | Nemotron in the app: everything after the meeting (--no-live) | 0.2.9 | `nemotron-two-pass-in-app` | Parakeet v2 | 46.3 | 0.376 | 18.4 | 7.1 | 20.1 |  | 3.95 | 0.0 | 0.0 | 1.77 | `2026-12-10-01-teams-call-nemotron-in-the-app-everything-after-the-meeting-no-live` |
| 2026-12-13 | Nemotron in the app: started during the meeting, finished after it, shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 19.6 | 0.159 | 12.8 | 2.1 | 4.1 |  | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-13-01-teams-call-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass` |
| 2026-12-13 | Nemotron in the app: everything after the meeting (--no-live), shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 33.7 | 0.274 | 13.4 | 2.7 | 16.8 |  | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-13-01-teams-call-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass` |
| 2026-12-13 | Meeting finished by its live worker, kept after Stop | 0.2.15 | `live-worker-finishes-the-meeting` | Parakeet v2 | 8.4 | 0.068 | 4.4 | 2.2 | 1.0 | 3.63 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-13-01-teams-call-meeting-finished-by-its-live-worker-kept-after-stop` |
| 2026-12-13 | The same live work finished by a new program, as 0.2.15 does | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 17.5 | 0.142 | 10.9 | 1.9 | 4.0 |  | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-13-01-teams-call-the-same-live-work-finished-by-a-new-program-as-0.2.15-does` |
| 2026-12-14 | Meeting finished by its live worker, speech found during the meeting | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 5.5 | 0.045 | 3.1 | 1.0 | 0.7 | 3.62 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-speech-found-during-the-meeting` |
| 2026-12-14 | The same live work, speech reading included, finished by a new program | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 14.3 | 0.116 | 8.9 | 1.1 | 3.7 |  | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-the-same-live-work-speech-reading-included-finished-by-a-new-program` |
| 2026-12-14 | Meeting finished by its live worker, draft transcript saved at Stop | 0.2.18 | `draft-transcript-at-stop` | Parakeet v2 | 10.4 | 0.084 | 6.7 | 1.6 | 1.1 | 3.62 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-draft-transcript-saved-at-stop` |
| 2026-12-14 | The same live work, draft included, finished by a new program | 0.2.18 | `draft-transcript-at-stop` | Parakeet v2 | 25.8 | 0.209 | 14.3 | 1.8 | 9.0 |  | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-the-same-live-work-draft-included-finished-by-a-new-program` |
| 2026-12-14 | Meeting finished by its live worker, second speaker pass made during the meeting | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 3.8 | 0.031 | 0.6 | 1.5 | 0.8 | 3.62 | 3.95 | 0.0 | 0.0 | 1.83 | `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting` |
| 2026-12-14 | The same live work, second pass included, finished by a new program | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 13.3 | 0.108 | 7.7 | 1.2 | 3.7 |  | 3.95 | 0.0 | 0.0 | 1.83 | `2026-12-14-01-teams-call-the-same-live-work-second-pass-included-finished-by-a-new-program` |
| 2026-12-15 | Whole pipeline with parakeet as the speech engine, nothing done during the meeting (server engine check) | 0.2.40 | nvidia/Nemotron-3-Diarization | Parakeet v2 | 66.3 | 0.538 | 46.1 | 2.5 | 17.2 | 3.26 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-15-01-teams-call-whole-pipeline-with-parakeet-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check` |
| 2026-12-15 | Whole pipeline with cohere as the speech engine, nothing done during the meeting (server engine check) | 0.2.40 | nvidia/Nemotron-3-Diarization | cohere-transcribe-2.0 | 128.0 | 1.039 | 39.9 | 2.4 | 85.2 | 9.14 | 2.13 | 0.0 | 0.0 | 1.76 | `2026-12-15-01-teams-call-whole-pipeline-with-cohere-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check` |

### 01-teams-call-bleed-12db

01-teams-call with the remote voices leaking into the microphone track 12 dB down, delayed and with room echo.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Speech to text s | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | Remote voices leaking into the microphone, 12 dB down | 0.1.0 | `community-1-stock` | Parakeet v2 | 134.7 | 1.093 | 105.6 | 28.8 | 3.95 | 9.97 | 9.97 | 17.31 | `2026-11-30-01-teams-call-bleed-12db` |

### 01-teams-call-bleed-24db

As above, 24 dB down.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Speech to text s | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | Remote voices leaking into the microphone, 24 dB down | 0.1.0 | `community-1-stock` | Parakeet v2 | 127.7 | 1.036 | 100.2 | 27.3 | 4.26 | 9.88 | 9.88 | 17.31 | `2026-11-30-01-teams-call-bleed-24db` |

### 01-teams-call-count

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, speaker count given | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 34.7 | 0.282 | 13.3 | 2.8 | 18.0 | 3.22 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-count-nemotron-speaker-count-given` |

### 01-teams-call-nothing

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, no speaker count and no names | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 32.2 | 0.261 | 12.4 | 3.0 | 16.2 | 3.22 | 3.95 | 0.0 | 0.0 | 1.76 | `2026-12-14-01-teams-call-nothing-nemotron-no-speaker-count-and-no-names` |

### 02-board-room

Synthetic board-room meeting, 1.9 minutes (112.1 s), five voices on one microphone, computer sound silent. 317 reference words.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | Plumbing check, first try |  | `stand-in` |  |  |  |  |  |  |  | 9.5 | 0.0 |  |  | `2026-11-30-02-board-room-stand-in-first-try` |
| 2026-11-30 | Plumbing check: speaker segments taken from the reference | 0.1.0 | `stand-in` | Parakeet v2 |  |  |  |  |  |  | 5.05 | 0.0 | 0.0 | 0.0 | `2026-11-30-02-board-room-stand-in` |
| 2026-11-30 | First run with the real speaker model |  | `community-1-stock` |  |  |  |  |  |  |  | 4.1 | 8.9 |  |  | `2026-11-30-02-board-room-first-real-run` |
| 2026-11-30 | Second run, timed from outside |  | `community-1-stock` |  | 110.2 | 0.983 |  |  |  |  | 3.8 | 8.0 |  |  | `2026-11-30-02-board-room-second-real-run` |
| 2026-11-30 | Parakeet with a five-entry vocabulary list | 0.1.0 | `community-1-stock` | Parakeet v2 | 104.5 | 0.932 | 91.7 |  | 12.6 |  | 3.15 | 8.06 | 8.06 | 11.99 | `2026-11-30-02-board-room-parakeet-vocabulary` |
| 2026-11-30 | Whisper large-v3 with the vocabulary list as a prompt | 0.1.0 | `community-1-stock` | Whisper large-v3 | 611.2 | 5.45 | 93.6 |  | 517.4 |  | 5.05 | 9.0 | 9.0 | 11.99 | `2026-11-30-02-board-room-whisper-vocabulary` |
| 2026-11-30 | Stock pipeline with a window every 2 seconds | 0.1.0 | `community-1-stock-coarser-step` | Parakeet v2 | 57.8 | 0.515 | 44.7 |  | 13.0 |  | 4.42 | 8.31 | 8.31 | 11.94 | `2026-11-30-02-board-room-stock-step-0.2` |
| 2026-11-30 | Stock pipeline with a window every 5 seconds | 0.1.0 | `community-1-stock-coarser-step` | Parakeet v2 | 30.5 | 0.272 | 17.8 |  | 12.5 |  | 5.36 | 15.71 | 15.71 | 17.82 | `2026-11-30-02-board-room-stock-step-0.5` |
| 2026-11-30 | First scripts/bench.py run |  | `community-1-stock` |  |  | 0.96 |  |  |  |  | 3.8 | 8.0 |  |  | `2026-11-30-02-board-room-first-bench` |
| 2026-11-30 | After the voiceprint second pass was added | 0.1.0 | `community-1-stock` | Parakeet v2 | 100.1 | 0.893 | 83.8 | 3.7 | 12.5 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-11-30-02-board-room-voiceprint-second-pass` |
| 2026-11-30 | End to end through the app | 0.1.0 | `community-1-stock` | Parakeet v2 | 116.7 | 1.041 | 99.2 | 4.1 | 13.2 |  | 2.84 | 8.06 | 4.19 | 11.99 | `2026-11-30-02-board-room-through-the-app` |
| 2026-11-30 | After the voiceprint pass and review flags |  | `community-1-stock` |  | 112.2 | 1.001 | 95.0 | 3.9 | 13.1 |  | 3.5 | 8.0 | 4.2 |  | `2026-11-30-02-board-room-flags-added` |
| 2026-12-01 | Baseline kept in test-data | 0.1.0 | `community-1-stock` | Parakeet v2 | 100.3 | 0.894 | 84.7 | 4.3 | 11.2 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-01-02-board-room-baseline` |
| 2026-12-09 | Speaker count given | 0.2.6 | `community-1-stock` | Parakeet v2 | 96.8 | 0.863 | 81.8 | 4.0 | 10.8 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-09-02-board-room-count` |
| 2026-12-09 | No speaker count, attendee names typed in | 0.2.6 | `community-1-stock` | Parakeet v2 | 95.6 | 0.853 | 80.1 | 4.1 | 11.2 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-09-02-board-room-names` |
| 2026-12-09 | No speaker count and no names | 0.2.6 | `community-1-stock` | Parakeet v2 | 96.3 | 0.859 | 81.1 | 4.0 | 11.0 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-09-02-board-room-nothing` |
| 2026-12-10 | Baseline at app 0.2.9, just before the speed-up | 0.2.9 | `community-1-stock` | Parakeet v2 | 115.0 | 1.026 | 95.5 | 4.9 | 14.4 |  | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-10-02-board-room-baseline-0.2.9` |
| 2026-12-10 | ONNX Runtime, shared windows, 1-second step | 0.2.9 | `community-1-onnx-step-0.1` | Parakeet v2 | 45.3 | 0.404 | 29.1 | 3.3 | 12.7 | 4.06 | 3.47 | 8.04 | 4.18 | 11.99 | `2026-12-10-02-board-room-onnx-step-0.1` |
| 2026-12-10 | ONNX Runtime, shared windows, 2-second step | 0.2.9 | `community-1-onnx-step-0.2` | Parakeet v2 | 122.2 | 1.09 | 67.7 | 9.4 | 44.7 | 3.7 | 4.1 | 8.31 | 4.47 | 11.94 | `2026-12-10-02-board-room-onnx-runtime-shared-windows-2-second-step` |
| 2026-12-10 | Nemotron in the app: started during the meeting, finished after it | 0.2.9 | `nemotron-two-pass-in-app-live` | Parakeet v2 | 24.9 | 0.222 | 11.5 | 7.3 | 6.0 |  | 3.79 | 0.0 | 0.0 | 4.26 | `2026-12-10-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it` |
| 2026-12-10 | Nemotron in the app: everything after the meeting (--no-live) | 0.2.9 | `nemotron-two-pass-in-app` | Parakeet v2 | 33.3 | 0.297 | 14.1 | 7.2 | 11.8 |  | 3.15 | 0.0 | 0.0 | 4.26 | `2026-12-10-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live` |
| 2026-12-10 | Nemotron in the app: started during the meeting, finished after it, all steps, 8-bit speech model | 0.2.9 | `nemotron-two-pass-in-app-int8` | Parakeet v2-int8 | 20.2 | 0.18 | 11.5 | 2.9 | 5.6 |  | 5.36 | 0.0 | 0.0 | 4.26 | `2026-12-10-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-all-steps-8-bit-speech-model` |
| 2026-12-10 | Nemotron in the app: everything after the meeting (--no-live), all steps, 8-bit speech model | 0.2.9 | `nemotron-two-pass-in-app-int8` | Parakeet v2-int8 | 27.9 | 0.249 | 13.6 | 3.6 | 10.4 |  | 5.05 | 0.0 | 0.0 | 4.26 | `2026-12-10-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-all-steps-8-bit-speech-model` |
| 2026-12-11 | Nemotron in the app: started during the meeting, finished after it, app 0.2.14 | 0.2.14 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 20.6 | 0.184 | 11.7 | 2.7 | 6.1 |  | 3.79 | 0.0 | 0.0 | 4.26 | `2026-12-11-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14` |
| 2026-12-11 | Nemotron in the app: everything after the meeting (--no-live), app 0.2.14 | 0.2.14 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 28.7 | 0.256 | 13.1 | 3.5 | 11.9 |  | 3.15 | 0.0 | 0.0 | 4.26 | `2026-12-11-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-app-0.2.14` |
| 2026-12-13 | Nemotron in the app: started during the meeting, finished after it, shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 19.8 | 0.177 | 10.7 | 2.7 | 6.3 |  | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-13-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass` |
| 2026-12-13 | Nemotron in the app: everything after the meeting (--no-live), shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 28.8 | 0.257 | 13.1 | 3.5 | 12.0 |  | 3.15 | 0.0 | 0.0 | 4.27 | `2026-12-13-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass` |
| 2026-12-13 | Meeting finished by its live worker, kept after Stop, first run | 0.2.15 | `live-worker-finishes-the-meeting` | Parakeet v2 | 11.4 | 0.102 | 3.5 | 3.3 | 4.4 | 3.42 | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-13-02-board-room-meeting-finished-by-its-live-worker-kept-after-stop-first-run` |
| 2026-12-13 | The same live work finished by a new program, as 0.2.15 does, first run | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 23.3 | 0.208 | 13.7 | 2.9 | 6.5 |  | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-13-02-board-room-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-first-run` |
| 2026-12-14 | Meeting finished by its live worker, kept after Stop, second run, quiet PC | 0.2.15 | `live-worker-finishes-the-meeting` | Parakeet v2 | 11.1 | 0.099 | 3.4 | 3.3 | 4.3 | 3.42 | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-kept-after-stop-second-run-quiet-pc` |
| 2026-12-14 | The same live work finished by a new program, as 0.2.15 does, second run, quiet PC | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 19.8 | 0.177 | 10.7 | 2.7 | 6.2 |  | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-second-run-quiet-pc` |
| 2026-12-14 | Meeting finished by its live worker, speech found during the meeting | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 10.1 | 0.09 | 3.4 | 2.6 | 3.9 | 3.42 | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-speech-found-during-the-meeting` |
| 2026-12-14 | The same live work, speech reading included, finished by a new program | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 19.1 | 0.17 | 10.6 | 2.1 | 6.3 |  | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-the-same-live-work-speech-reading-included-finished-by-a-new-program` |
| 2026-12-14 | Meeting finished by its live worker, draft transcript saved at Stop | 0.2.18 | `draft-transcript-at-stop` | Parakeet v2 | 11.4 | 0.102 | 3.8 | 2.7 | 4.7 | 3.42 | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-draft-transcript-saved-at-stop` |
| 2026-12-14 | The same live work, draft included, finished by a new program | 0.2.18 | `draft-transcript-at-stop` | Parakeet v2 | 28.0 | 0.25 | 13.4 | 2.4 | 12.0 |  | 3.79 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-the-same-live-work-draft-included-finished-by-a-new-program` |
| 2026-12-14 | Meeting finished by its live worker, second speaker pass made during the meeting | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 7.7 | 0.069 | 1.1 | 2.6 | 3.8 | 3.42 | 3.79 | 0.0 | 0.0 | 4.45 | `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting` |
| 2026-12-14 | The same live work, second pass included, finished by a new program | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 16.8 | 0.15 | 8.0 | 2.1 | 6.5 |  | 3.79 | 0.0 | 0.0 | 4.45 | `2026-12-14-02-board-room-the-same-live-work-second-pass-included-finished-by-a-new-program` |
| 2026-12-15 | Whole pipeline with parakeet as the speech engine, nothing done during the meeting (server engine check) | 0.2.40 | nvidia/Nemotron-3-Diarization | Parakeet v2 | 31.7 | 0.283 | 15.5 | 3.4 | 12.7 | 3.23 | 3.15 | 0.0 | 0.0 | 4.27 | `2026-12-15-02-board-room-whole-pipeline-with-parakeet-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check` |
| 2026-12-15 | Whole pipeline with cohere as the speech engine, nothing done during the meeting (server engine check) | 0.2.40 | nvidia/Nemotron-3-Diarization | cohere-transcribe-2.0 | 180.0 | 1.605 | 25.2 | 4.9 | 149.8 | 9.09 | 2.84 | 0.0 | 0.0 | 4.27 | `2026-12-15-02-board-room-whole-pipeline-with-cohere-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check` |

### 02-board-room-count

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, speaker count given | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 28.7 | 0.256 | 12.5 | 3.5 | 12.5 | 2.96 | 3.15 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-count-nemotron-speaker-count-given` |

### 02-board-room-nothing

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, no speaker count and no names | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 28.9 | 0.258 | 13.0 | 3.4 | 12.4 | 2.96 | 3.15 | 0.0 | 0.0 | 4.27 | `2026-12-14-02-board-room-nothing-nemotron-no-speaker-count-and-no-names` |

### 03-board-room-hour

Synthetic board-room meeting, 61 minutes (3,649 s), the same five voices on one microphone: 569 turns, 44 overlaps, 8,932 reference words as the scorer counts them. Turn gaps average 1.1 s, slower than real talk.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | Baseline kept in test-data: the 'before' for the December speed-up | 0.1.1 | `community-1-stock` | Parakeet v2 | 3239.4 | 0.888 | 2851.5 | 81.4 | 301.6 |  | 3.25 | 3.22 | 1.41 | 13.15 | `2026-12-01-03-board-room-hour-baseline` |
| 2026-12-09 | Speaker count given | 0.2.6 | `community-1-stock` | Parakeet v2 | 3512.6 | 0.963 | 3125.7 | 82.7 | 299.2 |  | 3.5 | 3.23 | 1.42 | 13.15 | `2026-12-09-03-board-room-hour-count` |
| 2026-12-09 | No speaker count, attendee names typed in | 0.2.7 | `community-1-stock` | Parakeet v2 | 3243.4 | 0.889 | 2909.5 | 80.5 | 248.7 |  | 3.5 | 3.23 | 1.42 | 13.15 | `2026-12-09-03-board-room-hour-names` |
| 2026-12-09 | No speaker count and no names | 0.2.8 | `community-1-stock` | Parakeet v2 | 3298.9 | 0.904 | 2908.9 | 81.7 | 303.5 |  | 3.5 | 3.23 | 1.42 | 13.15 | `2026-12-09-03-board-room-hour-nothing` |
| 2026-12-10 | The other build of the same speed-up (branch faster-speaker-separation) |  | `community-1-diarize-fast` |  | 954.0 | 0.261 | 558.0 |  |  |  |  |  |  |  | `2026-12-10-03-board-room-hour-diarize-fast-branch` |
| 2026-12-10 | ONNX Runtime, shared windows, 1-second step | 0.2.9 | `community-1-onnx-step-0.1` | Parakeet v2 | 892.3 | 0.245 | 562.1 | 59.9 | 265.4 | 4.75 | 3.5 | 3.23 | 1.42 | 13.15 | `2026-12-10-03-board-room-hour-onnx-step-0.1` |
| 2026-12-10 | ONNX Runtime, shared windows, 2-second step | 0.2.9 | `community-1-onnx-step-0.2` | Parakeet v2 | 603.9 | 0.165 | 288.5 | 62.8 | 247.8 | 4.68 | 3.48 | 3.06 | 1.73 | 12.72 | `2026-12-10-03-board-room-hour-onnx-step-0.2` |
| 2026-12-10 | Nemotron in the app: started during the meeting, finished after it | 0.2.9 | `nemotron-two-pass-in-app-live` | Parakeet v2 | 218.6 | 0.06 | 130.9 | 70.8 | 12.1 |  | 3.06 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it` |
| 2026-12-10 | Nemotron in the app: everything after the meeting (--no-live) | 0.2.9 | `nemotron-two-pass-in-app` | Parakeet v2 | 553.9 | 0.152 | 201.3 | 67.7 | 279.5 |  | 3.1 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live` |
| 2026-12-10 | Nemotron in the app, 8-bit speech model, everything after the meeting | 0.2.9 | `nemotron-two-pass-in-app-int8` | Parakeet v2-int8 | 509.6 | 0.14 | 203.2 | 61.7 | 239.2 | 2.3 | 3.11 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-8-bit-speech-model-everything-after-the-meeting` |
| 2026-12-10 | Nemotron in the app, voiceprints without pyannote, everything after the meeting | 0.2.9 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 549.9 | 0.151 | 204.9 | 61.9 | 278.1 | 3.8 | 3.1 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-voiceprints-without-pyannote-everything-after-the-meeting` |
| 2026-12-10 | Nemotron in the app: started during the meeting, finished after it, all steps | 0.2.9 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 184.2 | 0.05 | 136.6 | 25.3 | 16.6 |  | 3.06 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-all-steps` |
| 2026-12-10 | Nemotron in the app: everything after the meeting (--no-live), all steps | 0.2.9 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 561.2 | 0.154 | 205.4 | 63.3 | 287.7 |  | 3.1 | 0.3 | 0.07 | 9.66 | `2026-12-10-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-all-steps` |
| 2026-12-11 | Nemotron in the app: started during the meeting, finished after it, app 0.2.14 | 0.2.14 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 182.4 | 0.05 | 130.9 | 27.2 | 19.3 |  | 3.06 | 0.3 | 0.07 | 9.66 | `2026-12-11-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14` |
| 2026-12-11 | Nemotron in the app: everything after the meeting (--no-live), app 0.2.14 | 0.2.14 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 589.1 | 0.161 | 210.8 | 68.4 | 304.5 |  | 3.1 | 0.3 | 0.07 | 9.66 | `2026-12-11-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-app-0.2.14` |
| 2026-12-13 | Nemotron in the app: started during the meeting, finished after it, app 0.2.14, quiet PC, baseline for the shorter second pass | 0.2.14 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 144.9 | 0.04 | 103.3 | 25.3 | 11.3 |  | 3.06 | 0.3 | 0.07 | 9.66 | `2026-12-13-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14-quiet-pc-baseline-for-the-shorter-second-pass` |
| 2026-12-13 | Nemotron in the app: started during the meeting, finished after it, shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 76.9 | 0.021 | 36.3 | 25.0 | 10.4 |  | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-13-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass` |
| 2026-12-13 | Nemotron in the app: everything after the meeting (--no-live), shorter second pass | 0.2.14 | `nemotron-short-second-pass` | Parakeet v2 | 504.1 | 0.138 | 132.5 | 67.3 | 299.4 |  | 3.03 | 0.17 | 0.02 | 9.56 | `2026-12-13-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass` |
| 2026-12-14 | Meeting finished by its live worker, kept after Stop | 0.2.15 | `live-worker-finishes-the-meeting` | Parakeet v2 | 69.9 | 0.019 | 29.9 | 26.6 | 8.5 | 3.99 | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-kept-after-stop` |
| 2026-12-14 | The same live work finished by a new program, as 0.2.15 does | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 91.9 | 0.025 | 55.9 | 22.5 | 8.6 |  | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does` |
| 2026-12-14 | The same live work finished by a new program, as 0.2.15 does, first repeat | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 77.8 | 0.021 | 38.1 | 25.7 | 9.1 |  | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-first-repeat` |
| 2026-12-14 | The same live work finished by a new program, as 0.2.15 does, second repeat | 0.2.15 | `nemotron-short-second-pass` | Parakeet v2 | 77.2 | 0.021 | 37.5 | 25.7 | 9.0 |  | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-second-repeat` |
| 2026-12-14 | Meeting finished by its live worker, speech found during the meeting | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 48.5 | 0.013 | 29.7 | 5.4 | 8.4 | 4.53 | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-speech-found-during-the-meeting` |
| 2026-12-14 | The same live work, speech reading included, finished by a new program | 0.2.16 | `speech-found-during-the-meeting` | Parakeet v2 | 56.9 | 0.016 | 38.0 | 4.2 | 9.6 |  | 3.01 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-the-same-live-work-speech-reading-included-finished-by-a-new-program` |
| 2026-12-14 | Meeting finished by its live worker, second speaker pass made during the meeting | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 18.5 | 0.005 | 0.8 | 4.7 | 5.1 | 4.01 | 3.0 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting` |
| 2026-12-14 | The same live work, second pass included, finished by a new program | 0.2.18 | `second-pass-during-meeting` | Parakeet v2 | 60.6 | 0.017 | 36.7 | 4.2 | 13.8 |  | 3.0 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-the-same-live-work-second-pass-included-finished-by-a-new-program` |

### 03-board-room-hour-count

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, speaker count given | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 492.3 | 0.135 | 156.2 | 62.3 | 268.8 | 3.78 | 3.03 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-count-nemotron-speaker-count-given` |

### 03-board-room-hour-nothing

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-14 | Nemotron, no speaker count and no names | 0.2.17 | `speech-found-during-the-meeting` | Parakeet v2 | 437.9 | 0.12 | 122.1 | 60.0 | 250.6 | 3.78 | 3.03 | 0.17 | 0.02 | 9.56 | `2026-12-14-03-board-room-hour-nothing-nemotron-no-speaker-count-and-no-names` |

### 2026-12-11_112511

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Id |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-11 | Real board-room recording in the app (0.2.11): 4.6 min, one speaker, live worker on | 0.2.11 | `nemotron-two-pass-in-app-fast-voiceprints` | Parakeet v2 | 37.9 | 0.136 | 17.5 | 2.3 | 17.6 | `2026-12-11-2026-12-11-112511-real-board-room-recording-in-the-app-0.2.11-4.6-min-one-speaker-live-worker-on` |

### hour-board-room-v1

The first hour-long test, 61.7 minutes: the 2-minute board-room meeting repeated 33 times. 10,461 reference words. Replaced by 03-board-room-hour on 1 December 2026.

| Date | Run | App | Speaker separation | Speech to text | Total s | x length | Separation s | Voiceprints s | Speech to text s | Peak GB | Word errors % | Wrong speaker % | After suggestions % | Speaker error (DER) % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | First hour-long test | 0.1.0 | `community-1-stock` | Parakeet v2 | 3294.2 | 0.89 | 2969.0 | 59.1 | 260.9 | 3.1 | 4.13 | 8.9 | 3.22 | 12.62 | `2026-12-01-hour-board-room-v1` |

## Speaker separation on its own

| Date | Run | Recording | Solution | Threads | Compute s | x real time | Peak MB | Speakers found | Wrong speaker % | Speaker error (DER) % | of which confusion % | Id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | Stock pipeline, for comparison with Nemotron | 01-teams-call system | `community-1-stock` |  | 89.7 | 1.37 |  | 3 | 15.23 | 17.31 | 13.25 | `2026-12-01-stock-01-teams-call-system-track-only` |
| 2026-12-01 | Stock pipeline, for comparison with Nemotron | 02-board-room mic | `community-1-stock` |  | 84.7 | 1.32 |  | 5 | 8.04 | 11.99 | 6.82 | `2026-12-01-stock-02-board-room-mic-track-only` |
| 2026-12-01 | Stock pipeline, for comparison with Nemotron | 03-board-room-hour mic | `community-1-stock` |  | 2851.5 | 1.28 |  | 5 | 3.22 | 13.15 | 2.92 | `2026-12-01-stock-03-board-room-hour-mic-track-only` |
| 2026-12-09 | Nemotron 3, offline | 02-board-room mic | `nemotron-3-offline` | 6 | 3.28 | 34.21 |  | 5 | 0.0 | 4.29 | 0.0 | `2026-12-09-nemotron-02-offline` |
| 2026-12-09 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 6 | 64.5 | 1.74 |  | 5 | 0.0 | 4.91 | 0.11 | `2026-12-09-nemotron-02-low_latency` |
| 2026-12-09 | Nemotron 3, ultra low latency | 02-board-room mic | `nemotron-3-streaming` | 6 | 184.18 | 0.61 |  | 5 | 0.32 | 5.42 | 0.07 | `2026-12-09-nemotron-02-ultra_low_latency` |
| 2026-12-09 | Nemotron 3, offline | 01-teams-call system | `nemotron-3-offline` | 6 | 3.06 | 40.23 |  | 3 | 0.0 | 1.73 | 0.0 | `2026-12-09-nemotron-01-system-offline` |
| 2026-12-09 | Nemotron 3, low latency | 01-teams-call system | `nemotron-3-streaming` | 6 | 63.56 | 1.94 |  | 3 | 0.0 | 1.67 | 0.0 | `2026-12-09-nemotron-01-system-low_latency` |
| 2026-12-09 | Nemotron 3, offline | 03-board-room-hour mic | `nemotron-3-offline` | 6 | 100.62 | 36.27 |  | 5 | 2.48 | 11.61 | 1.85 | `2026-12-09-nemotron-03-offline` |
| 2026-12-09 | Nemotron 3, delay5s | 02-board-room mic | `nemotron-3-streaming` | 1 | 43.04 | 2.61 | 797 | 5 | 0.0 | 4.21 | 0.0 | `2026-12-09-nemotron-02-delay5s` |
| 2026-12-09 | Nemotron 3, delay10s | 02-board-room mic | `nemotron-3-streaming` | 1 | 29.16 | 3.85 | 794 | 5 | 10.61 | 14.47 | 7.17 | `2026-12-09-nemotron-02-delay10s` |
| 2026-12-09 | Nemotron 3, low latency | 03-board-room-hour mic | `nemotron-3-streaming` | 6 | 2093.12 | 1.74 | 2073 | 5 | 1.85 | 11.39 | 1.16 | `2026-12-09-nemotron-03-low_latency` |
| 2026-12-09 | Nemotron 3, delay5s | 03-board-room-hour mic | `nemotron-3-streaming` | 6 | 363.06 | 10.05 | 2073 | 6 | 1.93 | 11.54 | 1.47 | `2026-12-09-nemotron-03-delay5s` |
| 2026-12-09 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 1 | 176.88 | 0.63 | 800 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-09-nemotron-02-low_latency-t1` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 2 | 103.06 | 1.09 | 809 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t2` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 3 | 89.84 | 1.25 | 801 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t3` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 4 | 72.54 | 1.55 | 816 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t4` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 6 | 81.23 | 1.38 | 842 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t6-loaded` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 4 | 101.31 | 1.11 | 815 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t4-loaded` |
| 2026-12-10 | Nemotron 3, delay5s | 02-board-room mic | `nemotron-3-streaming` | 2 | 26.96 | 4.16 | 806 | 5 | 0.0 | 4.21 | 0.0 | `2026-12-10-nemotron-02-delay5s-t2-loaded` |
| 2026-12-10 | Nemotron 3, low latency | 02-board-room mic | `nemotron-3-streaming` | 6 | 73.55 | 1.52 | 842 | 5 | 0.0 | 4.91 | 0.11 | `2026-12-10-nemotron-02-low_latency-t6-loaded2` |
| 2026-12-10 | Nemotron 3, offline | 03-board-room-hour mic | `nemotron-3-offline` | 6 | 17.37 | 34.55 | 2073 | 4 |  |  |  | `2026-12-10-nemotron-03-offline-first600s` |
| 2026-12-10 | Nemotron 3, offline | 03-board-room-hour mic | `nemotron-3-offline` | 6 | 37.44 | 40.06 | 2073 | 5 |  |  |  | `2026-12-10-nemotron-03-offline-first1500s` |
| 2026-12-10 | Nemotron 3, two-pass, pass 1 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 195.73 | 18.64 |  | 5 | 2.48 | 11.61 | 1.85 | `2026-12-10-nemotron-03-two-pass1` |
| 2026-12-10 | Nemotron 3, two-pass, pass 2 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 126.5 | 28.85 |  | 5 | 0.17 | 9.52 | 0.16 | `2026-12-10-nemotron-03-two-pass2` |
| 2026-12-10 | Nemotron 3, two-pass, pass 1 | 02-board-room mic | `nemotron-3-two-pass` |  | 3.02 | 37.1 |  | 5 | 0.0 | 4.29 | 0.0 | `2026-12-10-nemotron-02-two-pass1` |
| 2026-12-10 | Nemotron 3, two-pass, pass 2 | 02-board-room mic | `nemotron-3-two-pass` |  | 3.11 | 36.05 |  | 5 | 0.0 | 4.25 | 0.0 | `2026-12-10-nemotron-02-two-pass2` |
| 2026-12-10 | Nemotron 3, two-pass, pass 1 | 01-teams-call system | `nemotron-3-two-pass` |  | 3.17 | 38.88 |  | 3 | 0.0 | 1.73 | 0.0 | `2026-12-10-nemotron-01-two-pass1` |
| 2026-12-10 | Nemotron 3, two-pass, pass 2 | 01-teams-call system | `nemotron-3-two-pass` |  | 3.26 | 37.77 |  | 3 | 0.0 | 1.77 | 0.0 | `2026-12-10-nemotron-01-two-pass2` |
| 2026-12-10 | Nemotron 3, offline | 01-teams-call system | `nemotron-3-offline` | 6 | 3.68 | 33.5 | 863 | 3 | 0.0 | 1.73 | 0.0 | `2026-12-10-nemotron-offline-repeat-01` |
| 2026-12-10 | Nemotron 3, offline | 02-board-room mic | `nemotron-3-offline` | 6 | 3.7 | 30.28 | 830 | 5 | 0.0 | 4.29 | 0.0 | `2026-12-10-nemotron-offline-repeat-02` |
| 2026-12-10 | Nemotron 3, offline | 02-board-room mic | `nemotron-3-offline` | 6 | 3.48 | 32.24 | 830 | 5 | 0.0 | 4.29 | 0.0 | `2026-12-10-nemotron-offline-repeat-02b` |
| 2026-12-10 | Nemotron 3, offline | 03-board-room-hour mic | `nemotron-3-offline` | 6 | 135.89 | 26.85 | 3690 | 5 | 2.48 | 11.61 | 1.85 | `2026-12-10-nemotron-offline-repeat-03` |
| 2026-12-10 | Nemotron 3, two-pass (pieces second pass), pass 1 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 108.76 | 33.55 |  | 5 | 2.48 | 11.61 | 1.85 | `2026-12-10-nemotron-03-twop-pass1` |
| 2026-12-10 | Nemotron 3, two-pass (pieces second pass), pass 2 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 180.39 | 20.23 |  | 5 | 0.17 | 9.52 | 0.16 | `2026-12-10-nemotron-03-twop-pass2` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 1 | 02-board-room mic | `nemotron-3-two-pass` |  | 2.78 | 40.33 |  | 5 | 0.0 | 4.29 | 0.0 | `2026-12-10-nemotron-02-twob-pass1` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 2 | 02-board-room mic | `nemotron-3-two-pass` |  | 3.03 | 37.02 |  | 5 | 0.0 | 4.25 | 0.0 | `2026-12-10-nemotron-02-twob-pass2` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 1 | 01-teams-call system | `nemotron-3-two-pass` |  | 2.77 | 44.42 |  | 3 | 0.0 | 1.73 | 0.0 | `2026-12-10-nemotron-01-twob-pass1` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 2 | 01-teams-call system | `nemotron-3-two-pass` |  | 2.96 | 41.65 |  | 3 | 0.0 | 1.77 | 0.0 | `2026-12-10-nemotron-01-twob-pass2` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 1 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 135.3 | 26.97 |  | 5 | 2.48 | 11.61 | 1.85 | `2026-12-10-nemotron-03-twob-pass1` |
| 2026-12-10 | Nemotron 3, two-pass (builtin second pass), pass 2 | 03-board-room-hour mic | `nemotron-3-two-pass` |  | 123.62 | 29.52 |  | 5 | 0.17 | 9.52 | 0.16 | `2026-12-10-nemotron-03-twob-pass2` |

## Other tests

### Stock speaker separation: where the time goes, and whether it grows with length

`2026-11-30-stock-separation-where-the-time-goes` · 2026-11-30 · 02-board-room · `community-1-stock`

pyannote's pipeline called directly on the microphone track, 5 speakers given, 6 PyTorch threads; then on the same track repeated five times. Script: time_diarize.py in the 2026-11-30 archive.

- import seconds: 14.1
- model load seconds: 4.1
- runs:

| audio minutes | seconds | times recording length | segmentation done at seconds | voice vectors done at seconds |
|---|---|---|---|---|
| 1.9 | 82.0 | 0.73 | 2.9 | 81.9 |
| 1.9 | 81.1 | 0.72 | 2.2 | 81.0 |
| 9.3 | 445.4 | 0.79 | 11.7 | 445.1 |

- Note: About 97% of the time is the voice-vector network; clustering takes well under a second.
- Note: Time grows in step with length.

### Recorder soak test

`2026-12-01-recorder-soak-40-minutes` · 2026-12-01

The recorder ran for 40 minutes while the hour-long pipeline test used the processor. Script: soak_recorder.py in the 2026-11-30 archive.

- recorded seconds: 2400.08
- errors: 0

### Nemotron streaming: how many threads it needs to keep up

`2026-12-09-nemotron-streaming-thread-count` · 2026-12-09 · 02-board-room · `nemotron-3-streaming`

Nemotron low_latency mode (0.72 s pieces) on the 2-minute board-room recording with 1 to 4 threads. A piece must be done in under 0.72 s to keep up. The per-run rows are in the speaker-separation table (02-low_latency-t1 to t4).

- runs:

| threads | piece seconds median | piece seconds p95 | worst lag seconds | times real time | peak memory mb |
|---|---|---|---|---|---|
| 1 | 1.1621 | 1.7531 | 74.2 | 0.63 | 800 |
| 2 | 0.6653 | 0.9878 | 5.7 | 1.09 | 809 |
| 3 | 0.5956 | 0.9302 | 3.4 | 1.25 | 801 |
| 4 | 0.486 | 0.6598 | 0.7 | 1.55 | 816 |


### Stock speaker separation: one process with all threads against several with fewer

`2026-12-10-thread-layouts-stock-separation` · 2026-12-10 · 02-board-room · `community-1-stock`

pyannote's pipeline on the 2-minute board-room microphone track (104 windows, 312 window-speaker pairs, 105 of them silent), 5 speakers given. Throughput is recordings finished per second against one process with 6 threads. Scripts: diar_worker.py and diar_driver.py in the 2026-12-10 speed-up archive.

- layouts:

| processes | threads each | seconds each | segmentation s | voice vectors s | wall seconds with loading | throughput |
|---|---|---|---|---|---|---|
| 1 | 6 | 79.1 | 2.7 | 76.3 | 102.8 | 1.0 |
| 2 | 3 | 131.5, 131.4 |  |  | 144.0 | 1.2 |
| 3 | 2 | 212.3, 212.1, 213.6 |  |  | 238.5 | 1.11 |
| 1 | 12 | 77.0 |  |  | 90.4 | 1.03 |

- Note: Another session was running Nemotron on the hour recording at the same time (its results are stamped 01:28 and 01:48 UTC), so every figure here may be slow and the ratios are approximate.

### Parakeet speech to text: batch size and thread count

`2026-12-10-parakeet-batch-and-threads` · 2026-12-10 · 02-board-room

Parakeet TDT 0.6B v2 (fp32, onnx-asr) on 30 speech pieces totalling 95.4 s, found by the voice-activity detector. Every layout produced the same 610 tokens. Script: asr_bench.py in the 2026-12-10 speed-up archive.

- layouts:

| threads | batch | seconds |
|---|---|---|
| default | 1 | 12.0 |
| default | 4 | 9.4 |
| default | 8 | 9.9 |
| 6 | 1 | 10.0 |
| 6 | 4 | 8.5 |
| 6 | 8 | 8.9 |
| 3 | 1 | 12.5 |
| 12 | 1 | 14.3 |

- Note: Run a few minutes after the thread-layout test; the other session's Nemotron run may still have been going.

### Nemotron two-pass: time and effect

`2026-12-10-nemotron-two-pass` · 2026-12-10 · `nemotron-3-two-pass`

two_pass.py: the recording is run twice, the second pass starting with the first pass's speaker memory.

- runs:

| recording | pass 1 seconds | pass 2 seconds | wrong speaker percent pass 1 | wrong speaker percent pass 2 | wrong words pass 2 |
|---|---|---|---|---|---|
| 03-board-room-hour | 195.7 | 126.5 | 2.48 | 0.17 | 15 |
| 02-board-room | 3.0 | 3.1 | 0.0 | 0.0 |  |
| 01-teams-call (system track) | 3.2 | 3.3 | 0.0 | 0.0 |  |

- Note: Another session's tests on this PC overlapped the hour run (the thread-layout test, 01:33 to about 01:41 UTC), so its times may be slow.

### Speaker separation: voice network swapped for pyannote's ONNX class

`2026-12-10-onnx-embedding-swap-trial` · 2026-12-10 · `community-1-onnx-embedding-swap`

Speaker separation only, with the stock pipeline and then with only its voice network replaced by pyannote's ONNX WeSpeaker class. Scripts: bench_torch.py, bench_swap.py and compare.py in the 2026-12-10 ONNX swap archive; each run's segments are kept beside them.

- runs:

| recording | variant | seconds each run | segmentation s | voice vectors s | clustering and rest s | speakers | segments | der percent | file |
|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call (system) | stock, PyTorch, through the test harness | 90.83 | 2.47 | 88.14 | 0.22 | 3 | 23 | 17.31 | swap-torch-01.json |
| 02-board-room (mic) | stock, PyTorch, through the test harness | 76.47 | 2.29 | 74.07 | 0.09 | 5 | 39 | 11.99 | swap-torch-02.json |
| 01-teams-call (system) | stock, PyTorch, called directly | 86.33, 84.52 |  |  |  | 3 | 23 | 17.31 | torch-01.json |
| 02-board-room (mic) | stock, PyTorch, called directly | 95.79, 100.24 |  |  |  | 5 | 39 | 11.99 | torch-02.json |
| 01-teams-call (system) | voice network on ONNX Runtime | 12.23, 12.06, 12.11 | 2.37 | 9.64 | 0.21 | 3 | 24 | 16.41 | swap-onnx-01.json |
| 02-board-room (mic) | voice network on ONNX Runtime | 15.11, 14.75, 14.82 | 2.23 | 12.77 | 0.11 | 5 | 39 | 11.99 | swap-onnx-02.json |
| 03-board-room-hour (mic) | voice network on ONNX Runtime | 549.84 | 67.16 | 470.95 | 11.55 | 5 | 1368 | 13.26 | swap-onnx-03.json |

- voice vector match between runtimes: cosine 0.9999998 or better
- Note: That session measured the swap's labels as differing from stock by 0%, 1.2% and 0.3% of speech time on the three recordings.
- Note: Another job shared the processor for part of the hour run (549.8 s).
- Note: The same session's four Nemotron whole-recording runs are in the speaker-separation table (offline-repeat-01 to -03).

### Nemotron two-pass through the model's own whole-recording path: time under load

`2026-12-10-nemotron-two-pass-builtin-timing` · 2026-12-10 · 03-board-room-hour · `nemotron-3-two-pass`

two_pass_builtin.py --second builtin on the hour recording, run twice while other programs were using the processor.

- runs:

| prepare audio seconds | pass 1 seconds | pass 2 seconds | total seconds | cores busy elsewhere | peak memory mb |
|---|---|---|---|---|---|
| 4.1 | 185.8 | 296.0 | 485.8 | 7 to 9 | 3696 |
| 4.0 | 135.3 | 123.6 | 262.9 | 5 to 7 | 3696 |

- Note: Neither run had the PC to itself, so both overstate the time.

### Voice network (WeSpeaker ResNet34): PyTorch against ONNX Runtime

`2026-12-10-voice-network-pytorch-against-onnx` · 2026-12-10

The network's backbone timed on 16 ten-second pieces, and its output compared between the two runtimes. Scripts: backbone_check.py and backbone_random.py in the 2026-12-10 speed-up archive.

- features ms per piece: 5.4
- pytorch ms per piece: batch 16 297
- onnx runtime ms per piece: batch 1 130; batch 2 136; batch 4 138; batch 8 142; batch 16 145
- largest difference: backbone output 8.29e-06; final voice vector 8.05e-07; on noise of 1, 3, 10 and 27 s 2e-06 to 5e-06; segmentation network 2.7e-05
- silent speaker slot: the vector is exactly the last layer's bias in both, which is what the pipeline now fills in without running the network
- Note: ONNX Runtime is about 2.3 times faster per piece and fastest one piece at a time.

### Speaker separation: each step of the speed-up against stock

`2026-12-10-speed-up-steps-compared` · 2026-12-10 · 02-board-room

Speaker separation only, on the 2-minute board-room microphone track, 5 speakers given, model already loaded. Voice vectors and speaker segments compared with stock. Script: equiv.py in the 2026-12-10 speed-up archive.

- variants:

| variant | solution | seconds | segmentation s | voice vectors s | windows | segments | largest vector difference from stock | segments identical to stock |
|---|---|---|---|---|---|---|---|---|
| stock | community-1-stock | 79.1 | 2.4 | 76.6 | 104 | 39 | 0 |  |
| shared windows, PyTorch, step 0.1 | community-1-shared-windows | 20.8 | 2.2 | 18.5 | 104 | 39 | 1.31e-06 | True |
| shared windows, ONNX Runtime, step 0.1 | community-1-onnx-step-0.1 | 15.7 | 1.5 | 14.1 | 104 | 39 | 1.91e-06 | True |
| shared windows, ONNX Runtime, step 0.2 | community-1-onnx-step-0.2 | 8.1 | 0.8 | 7.2 | 53 | 39 |  |  |

- Note: All four found 5 speakers.

### Automated tests after the speed-up

`2026-12-10-test-suite-after-speed-up` · 2026-12-10

`pytest` on the whole suite, then on tests/test_diarize.py alone.

- whole suite: 212 passed in 250.67 s
- tests/test diarize.py: 5 passed in 29.91 s

### Live worker during the meeting: 01-teams-call

`2026-12-10-live-worker-during-the-meeting-01-teams-call` · 2026-12-10 · 01-teams-call · `nemotron-two-pass-in-app-live`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- worker processor seconds: 
- worker share of one core: 
- worker peak memory gb: 
- worker seconds to stop: 2.31
- sound dropped: False
- worker last report: stage stopped; mic {"transcribed": 119.0, "words": 122}; system {"speakers_scored": 108.8, "transcribed": 103.3, "pieces": 30}
- after stop seconds with live work: load 0.2; diarize 12.7; voiceprints 11.1; transcribe 4.2; total 28.7
- after stop seconds without: load 0.2; diarize 18.4; voiceprints 7.1; transcribe 20.1; total 46.3
- done before stop: speakers {"system": {"passes": 2, "first_pass_done_before": 108.8, "speakers_first_pass": 3, "speakers": 3}}; words {"mic": {"status": "processed", "transcribed_before_seconds": 119.0, "words": 122}, "system": {"status": "processed", "speakers_detected": 3, "transcribed_before_seconds": 103.3, "words": 198}}
- same transcript as without: turns [32, 32]; words [320, 320]; same speakers and text True; same with times False; turns that differ 0; same diarization True
- Note: Processor cores busy with other programs: 2.0 before the recording, 4.2 before the run with live work, 1.5 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run.

### Live worker during the meeting: 02-board-room

`2026-12-10-live-worker-during-the-meeting-02-board-room` · 2026-12-10 · 02-board-room · `nemotron-two-pass-in-app-live`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- worker processor seconds: 
- worker share of one core: 
- worker peak memory gb: 
- worker seconds to stop: 2.32
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0}
- after stop seconds with live work: load 0.2; diarize 11.5; voiceprints 7.3; transcribe 6.0; total 24.9
- after stop seconds without: load 0.2; diarize 14.1; voiceprints 7.2; transcribe 11.8; total 33.3
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 108.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 77.7, "words": 311}, "system": {"status": "silent"}}
- same transcript as without: turns [27, 27]; words [311, 310]; same speakers and text False; same with times False; turns that differ 1; same diarization True
- Note: Processor cores busy with other programs: 6.2 before the recording, 1.4 before the run with live work, 2.3 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run.
- Note: One turn differs from the run without live work: the worker's piece ended 0.01 s before the final one, in the first sound of the next speaker's word, and the speech model heard 'deaths we're getting for' instead of 'desks we're getting?'.

### Live worker during the meeting: 03-board-room-hour

`2026-12-10-live-worker-during-the-meeting-03-board-room-hour` · 2026-12-10 · 03-board-room-hour · `nemotron-two-pass-in-app-live`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- worker processor seconds: 2012.6
- worker share of one core: 0.55
- worker peak memory gb: 3.76
- worker seconds to stop: 1.8
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3740.1, "pieces": 1072}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0}
- after stop seconds with live work: load 4.5; diarize 130.9; voiceprints 70.8; transcribe 12.1; total 218.6
- after stop seconds without: load 5.1; diarize 201.3; voiceprints 67.7; transcribe 279.5; total 553.9
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 3644.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 3683.4, "words": 8785}, "system": {"status": "silent"}}
- same transcript as without: turns [577, 577]; words [8785, 8791]; same speakers and text False; same with times False; turns that differ 32; same diarization True
- Note: Processor cores busy with other programs: 2.4 before the recording, 1.3 before the run with live work, 2.2 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Worker processor time and peak memory come from a 30-second sampler of the worker process (step1-hour-worker-samples.csv), not from play_live.py, which measured the console host; processor time is up to 30 s before the stop.
- Note: 32 of 577 turns differ from the run without live work, from pieces reused with edges up to 0.1 s apart; word errors 273 against 277.

### Whisper tie-break between the full and 8-bit Parakeet builds on real recordings

`2026-12-10-whisper-tie-break-between-the-full-and-8-bit-parakeet-builds-on-real-recordings` · 2026-12-10 · 10 short real recordings (the user's own meetings, 1 to 4 minutes) · `nemotron-two-pass-in-app-int8`

Whisper large-v3 (int8, CPU, no prompt) on the same speaker stretches; for each place the two Parakeet builds' word sequences differ (difflib over normalised words), Whisper's words in the same time span (0.15 s either side, context words trimmed) are compared with each build's. The two builds' words are from the 8-bit trial (afterword-52), stretch by stretch.

- places: 65
- words full: 96
- words int8: 87
- whisper sides with full: 14
- whisper sides with int8: 12
- whisper agrees with neither: 39
- full words in full wins: 10
- int8 words in int8 wins: 4
- Note: Inconclusive: Whisper sides with the full build in 14 places, the 8-bit build in 12, and neither in 39 of 65.
- Note: Whisper is a weak referee here: a third model agreeing with one build is not ground truth. Counts only; the words are from real meetings.
- Note: Whisper took 1514.9 s.

### Live worker during the meeting: 02-board-room, all steps, 8-bit speech model

`2026-12-10-live-worker-during-the-meeting-02-board-room-all-steps-8-bit-speech-model` · 2026-12-10 · 02-board-room · `nemotron-two-pass-in-app-int8`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- worker processor seconds: 63.9
- worker share of one core: 0.569
- worker peak memory gb: 1.67
- worker seconds to stop: 2.02
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 0.2; diarize 11.5; voiceprints 2.9; transcribe 5.6; total 20.2
- after stop seconds without: load 0.2; diarize 13.6; voiceprints 3.6; transcribe 10.4; total 27.9
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 108.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 77.7, "words": 312}, "system": {"status": "silent"}}
- same transcript as without: turns [27, 27]; words [312, 311]; same speakers and text False; same with times False; turns that differ 2; same diarization True
- Note: Processor cores busy with other programs: 1.8 before the recording, 0.2 before the run with live work, 1.2 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: local branch nemotron-and-live at bdb4b59 (steps 1 to 5), run from a worktree; the commit field shows the shared folder's.
- Note: The check after the meeting reused 19 segment voiceprints made by the worker.

### Live worker during the meeting: 03-board-room-hour, all steps

`2026-12-10-live-worker-during-the-meeting-03-board-room-hour-all-steps` · 2026-12-10 · 03-board-room-hour · `nemotron-two-pass-in-app-fast-voiceprints`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- worker processor seconds: 2472.9
- worker share of one core: 0.678
- worker peak memory gb: 3.86
- worker seconds to stop: 2.2
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3740.1, "pieces": 1072, "voiceprints": 967}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 5.5; diarize 136.6; voiceprints 25.3; transcribe 16.6; total 184.2
- after stop seconds without: load 4.5; diarize 205.4; voiceprints 63.3; transcribe 287.7; total 561.2
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 3644.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 3683.4, "words": 8785}, "system": {"status": "silent"}}
- same transcript as without: turns [577, 577]; words [8785, 8791]; same speakers and text False; same with times False; turns that differ 32; same diarization True
- Note: Processor cores busy with other programs: 0.3 before the recording, 2.5 before the run with live work, 1.0 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: local branch nemotron-and-live at bdb4b59 (steps 1-5, full Parakeet model, voiceprints without pyannote, voiceprints made during the meeting). 951 of the check's segments reused from the live worker. Played at meeting speed on a quiet machine.

### 8-bit Parakeet v2 against full precision: speech to text only, one speaker stretch at a time

`2026-12-10-8-bit-parakeet-v2-against-full-precision-speech-to-text-only-one-speaker-stretch-at-a-time` · 2026-12-10 · 01-teams-call, 02-board-room, 03-board-room-hour

test-data/benchmark-runs/2026-12-10-parakeet-int8/scripts/stt_bench.py: run.py's step 4 (_transcribe_by_speaker) on a frozen copy of the app code (pyannote era, before nemotron-and-live), fed the speaker segments stored in each folder's transcript.raw.json so both builds get identical pieces; one process per build, builds alternating; 2-min clips 6 passes, hour 1 pass; scored with scripts/score.py

- builds: full {"size_mb": 2396.5, "load_seconds": [2.76, 3.28, 9.29], "memory_after_load_gb": [2.17, 2.17, 2.17], "peak_memory_gb": [2.87, 3.17, 3.46]}; int8 {"size_mb": 630.6, "load_seconds": [1.62, 1.72, 3.06], "memory_after_load_gb": [0.74, 0.75, 0.75], "peak_memory_gb": [1.56, 1.71, 2.15]}
- recordings: 01-teams-call {"speed_up_median": 1.07, "full": {"median_seconds": 14.71, "passes_seconds": [15.18, 14.85, 16.03, 14.57, 14.4, 14.05], "times_real_time": 8.4, "other_programs_threads_busy": [3.65, 3.51, 3.96, 2.28, 2.2, 1.91], "word_error_rate": 0.0426, "word_error_rate_with_vocabulary": 0.0395, "errors": 14, "missing_words": 3, "wrong_speaker_words": 30}, "int8": {"median_seconds": 13.79, "passes_seconds": [13.6, 13.98, 14.2, 12.96, 12.84, 14.55], "times_real_time": 8.9, "other_programs_threads_busy": [2.92, 3.67, 3.83, 1.68, 1.85, 4.03], "word_error_rate": 0.0395, "word_error_rate_with_vocabulary": 0.0365, "errors": 13, "missing_words": 2, "wrong_speaker_words": 32}, "errors_only_full": 3, "errors_only_int8": 2, "sign_test_p": 1.0, "between_builds": {"words_differing": 10, "share_differing": 0.0313, "word_starts_over_0.1s_apart": 2, "low_confidence_words": {"full": 8, "int8": 8, "both": 3}}}; 02-board-room {"speed_up_median": 1.17, "full": {"median_seconds": 9.32, "passes_seconds": [10.81, 9.01, 9.55, 9.41, 9.22, 9.16], "times_real_time": 12.0, "other_programs_threads_busy": [4.36, 2.11, 3.25, 2.18, 1.95, 1.91], "word_error_rate": 0.0347, "word_error_rate_with_vocabulary": 0.0315, "errors": 11, "missing_words": 1, "wrong_speaker_words": 25}, "int8": {"median_seconds": 7.96, "passes_seconds": [7.77, 8.05, 9.1, 8.0, 7.93, 7.87], "times_real_time": 14.1, "other_programs_threads_busy": [2.09, 2.66, 3.96, 2.48, 2.3, 2.09], "word_error_rate": 0.0442, "word_error_rate_with_vocabulary": 0.041, "errors": 14, "missing_words": 1, "wrong_speaker_words": 25}, "errors_only_full": 1, "errors_only_int8": 3, "sign_test_p": 0.625, "between_builds": {"words_differing": 4, "share_differing": 0.0129, "word_starts_over_0.1s_apart": 2, "low_confidence_words": {"full": 11, "int8": 11, "both": 6}}}; 03-board-room-hour {"speed_up_median": 1.24, "full": {"median_seconds": 328.12, "passes_seconds": [328.12], "times_real_time": 11.1, "other_programs_threads_busy": [4.33], "word_error_rate": 0.035, "word_error_rate_with_vocabulary": 0.0325, "errors": 313, "missing_words": 87, "wrong_speaker_words": 282}, "int8": {"median_seconds": 264.37, "passes_seconds": [264.37], "times_real_time": 13.8, "other_programs_threads_busy": [3.13], "word_error_rate": 0.0316, "word_error_rate_with_vocabulary": 0.0289, "errors": 282, "missing_words": 52, "wrong_speaker_words": 285}, "errors_only_full": 63, "errors_only_int8": 66, "sign_test_p": 0.86, "between_builds": {"words_differing": 173, "share_differing": 0.0198, "word_starts_over_0.1s_apart": 75, "low_confidence_words": {"full": 213, "int8": 219, "both": 89}}}
- Note: Quiet processor (other programs 2-4 of 12 threads busy). An earlier run under load (5-9 threads busy) was off by up to 2x and is not recorded as timing; its words were identical.
- Note: 8-bit is 1.07x, 1.17x and 1.24x as fast; word error equal within noise (hour 3.50% full, 3.16% 8-bit; errors unique to each 63 against 66).
- Note: User decided 11 Dec 2026: 8-bit stays an opt-in Settings checkbox, not the default.

### 8-bit Parakeet v2 against full precision: whole track cut at pauses

`2026-12-10-8-bit-parakeet-v2-against-full-precision-whole-track-cut-at-pauses` · 2026-12-10 · 01-teams-call, 02-board-room, 03-board-room-hour

As the stretch test, with --whole-track: ParakeetTranscriber.transcribe without is_speech on each whole track (the path processing during the meeting uses).

- quiet processor short clips: 01-teams-call {"speed_up_median": 0.99, "full": {"median_seconds": 16.71, "passes_seconds": [17.29, 16.13], "times_real_time": 7.4, "other_programs_threads_busy": [2.9, 2.19], "word_error_rate": 0.0608, "word_error_rate_with_vocabulary": 0.0578, "errors": 20, "missing_words": 8}, "int8": {"median_seconds": 16.81, "passes_seconds": [17.45, 16.17], "times_real_time": 7.3, "other_programs_threads_busy": [2.71, 1.66], "word_error_rate": 0.0699, "word_error_rate_with_vocabulary": 0.0669, "errors": 23, "missing_words": 7}, "errors_only_full": 4, "errors_only_int8": 4, "sign_test_p": 1.0, "between_builds": {"words_differing": 10, "share_differing": 0.0319, "word_starts_over_0.1s_apart": 2, "low_confidence_words": {"full": 10, "int8": 13, "both": 4}}}; 02-board-room {"speed_up_median": 1.05, "full": {"median_seconds": 14.62, "passes_seconds": [14.62, 14.63], "times_real_time": 7.7, "other_programs_threads_busy": [2.24, 2.45], "word_error_rate": 0.0946, "word_error_rate_with_vocabulary": 0.0915, "errors": 30, "missing_words": 19}, "int8": {"median_seconds": 13.87, "passes_seconds": [13.91, 13.83], "times_real_time": 8.1, "other_programs_threads_busy": [1.61, 1.77], "word_error_rate": 0.0726, "word_error_rate_with_vocabulary": 0.0694, "errors": 23, "missing_words": 9}, "errors_only_full": 6, "errors_only_int8": 8, "sign_test_p": 0.791, "between_builds": {"words_differing": 19, "share_differing": 0.0631, "word_starts_over_0.1s_apart": 0, "low_confidence_words": {"full": 13, "int8": 13, "both": 8}}}
- loaded processor including hour: 01-teams-call {"speed_up_median": 2.05, "full": {"median_seconds": 34.75, "passes_seconds": [34.07, 35.42], "times_real_time": 3.5, "other_programs_threads_busy": [8.02, 7.83], "word_error_rate": 0.0608, "word_error_rate_with_vocabulary": 0.0578, "errors": 20, "missing_words": 8}, "int8": {"median_seconds": 16.97, "passes_seconds": [17.17, 16.77], "times_real_time": 7.3, "other_programs_threads_busy": [4.88, 4.61], "word_error_rate": 0.0699, "word_error_rate_with_vocabulary": 0.0669, "errors": 23, "missing_words": 7}, "errors_only_full": 4, "errors_only_int8": 4, "sign_test_p": 1.0, "between_builds": {"words_differing": 10, "share_differing": 0.0319, "word_starts_over_0.1s_apart": 2, "low_confidence_words": {"full": 10, "int8": 13, "both": 4}}}; 02-board-room {"speed_up_median": 3.52, "full": {"median_seconds": 52.22, "passes_seconds": [41.35, 63.08], "times_real_time": 2.1, "other_programs_threads_busy": [8.55, 9.41], "word_error_rate": 0.0946, "word_error_rate_with_vocabulary": 0.0915, "errors": 30, "missing_words": 19}, "int8": {"median_seconds": 14.82, "passes_seconds": [14.82, 14.81], "times_real_time": 7.6, "other_programs_threads_busy": [4.96, 4.95], "word_error_rate": 0.0726, "word_error_rate_with_vocabulary": 0.0694, "errors": 23, "missing_words": 9}, "errors_only_full": 6, "errors_only_int8": 8, "sign_test_p": 0.791, "between_builds": {"words_differing": 19, "share_differing": 0.0631, "word_starts_over_0.1s_apart": 0, "low_confidence_words": {"full": 13, "int8": 13, "both": 8}}}; 03-board-room-hour {"speed_up_median": 1.31, "full": {"median_seconds": 560.42, "passes_seconds": [560.42], "times_real_time": 6.5, "other_programs_threads_busy": [6.22], "word_error_rate": 0.0405, "word_error_rate_with_vocabulary": 0.0378, "errors": 362, "missing_words": 145}, "int8": {"median_seconds": 427.46, "passes_seconds": [427.46], "times_real_time": 8.5, "other_programs_threads_busy": [3.94], "word_error_rate": 0.0406, "word_error_rate_with_vocabulary": 0.038, "errors": 363, "missing_words": 120}, "errors_only_full": 81, "errors_only_int8": 88, "sign_test_p": 0.645, "between_builds": {"words_differing": 157, "share_differing": 0.0183, "word_starts_over_0.1s_apart": 37, "low_confidence_words": {"full": 238, "int8": 257, "both": 90}}}
- Note: Timings: 2-min clips on a quiet processor (no gain: 0.99x and 1.05x); hour only under load (5-9 threads busy), not comparable.
- Note: Whole track is less accurate than stretch by stretch for both builds: hour 4.05% against 3.50% word error (full), mostly missing words (145 against 87).

### 8-bit Parakeet v2 against full precision: agreement on real recordings

`2026-12-10-8-bit-parakeet-v2-against-full-precision-agreement-on-real-recordings` · 2026-12-10 · 10 real recordings in the app's data folder (no reference)

stt_bench.py stretch by stretch on each real meeting folder's stored speaker segments, one pass per build; builds aligned word by word with difflib over score.normalise(). Counts only; the transcripts stay out of the repo.

- totals: words differing 103; words compared 1076; share differing 0.0957
- recordings: 2026-12-01 125151 {"minutes": 0.2, "words": 14, "words_differing": 0, "speed_up": 1.3, "low_confidence_words": {"full": 0, "int8": 0, "both": 0}}; 2026-12-01 130749 {"minutes": 7.5, "words": 322, "words_differing": 25, "speed_up": 1.04, "low_confidence_words": {"full": 49, "int8": 53, "both": 27}}; 2026-12-01 164916 {"minutes": 1.3, "words": 38, "words_differing": 2, "speed_up": 1.01, "low_confidence_words": {"full": 4, "int8": 4, "both": 2}}; 2026-12-02 095215 {"minutes": 1.2, "words": 17, "words_differing": 5, "speed_up": 1.09, "low_confidence_words": {"full": 5, "int8": 8, "both": 2}}; 2026-12-02 123457 {"minutes": 1.2, "words": 22, "words_differing": 0, "speed_up": 1.33, "low_confidence_words": {"full": 3, "int8": 3, "both": 2}}; 2026-12-02 131421 {"minutes": 0.2, "words": 13, "words_differing": 0, "speed_up": 1.35, "low_confidence_words": {"full": 2, "int8": 1, "both": 1}}; 2026-12-02 131542 {"minutes": 1.2, "words": 39, "words_differing": 17, "speed_up": 1.36, "low_confidence_words": {"full": 9, "int8": 7, "both": 1}}; 2026-12-02 132613 {"minutes": 3.0, "words": 146, "words_differing": 11, "speed_up": 1.39, "low_confidence_words": {"full": 15, "int8": 17, "both": 7}}; 2026-12-02 133834 {"minutes": 6.4, "words": 304, "words_differing": 36, "speed_up": 1.12, "low_confidence_words": {"full": 41, "int8": 45, "both": 14}}; 2026-12-09 150915 {"minutes": 1.4, "words": 161, "words_differing": 7, "speed_up": 1.12, "low_confidence_words": {"full": 10, "int8": 14, "both": 4}}
- builds: full {"size_mb": 2396.5, "load_seconds": [2.71], "memory_after_load_gb": [2.17], "peak_memory_gb": [2.76]}; int8 {"size_mb": 630.6, "load_seconds": [1.54], "memory_after_load_gb": [0.74], "peak_memory_gb": [1.17]}
- Note: The builds disagree on 103 of 1,076 words (9.6%), against 2% on the synthetic recordings. No reference, so which is right is unknown; see the Whisper tie-break entry (inconclusive).

### Live worker during the meeting: 02-board-room, app 0.2.14

`2026-12-11-live-worker-during-the-meeting-02-board-room-app-0.2.14` · 2026-12-11 · 02-board-room · `nemotron-two-pass-in-app-fast-voiceprints`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- worker processor seconds: 71.2
- worker share of one core: 0.635
- worker peak memory gb: 3.35
- worker seconds to stop: 2.49
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 0.1; diarize 11.7; voiceprints 2.7; transcribe 6.1; total 20.6
- after stop seconds without: load 0.2; diarize 13.1; voiceprints 3.5; transcribe 11.9; total 28.7
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 108.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 77.7, "words": 311}, "system": {"status": "silent"}}
- same transcript as without: turns [27, 27]; words [311, 310]; same speakers and text False; same with times False; turns that differ 1; same diarization True
- Note: Processor cores busy with other programs: 0.7 before the recording, 0.7 before the run with live work, 1.4 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on). Run as a check of the harness just before the hour-long run.

### Live worker during the meeting: 03-board-room-hour, app 0.2.14

`2026-12-11-live-worker-during-the-meeting-03-board-room-hour-app-0.2.14` · 2026-12-11 · 03-board-room-hour · `nemotron-two-pass-in-app-fast-voiceprints`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- worker processor seconds: 2356.2
- worker share of one core: 0.646
- worker peak memory gb: 3.85
- worker seconds to stop: 1.93
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3740.1, "pieces": 1072, "voiceprints": 967}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 4.6; diarize 130.9; voiceprints 27.2; transcribe 19.3; total 182.4
- after stop seconds without: load 5.0; diarize 210.8; voiceprints 68.4; transcribe 304.5; total 589.1
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 3644.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 3683.4, "words": 8785}, "system": {"status": "silent"}}
- same transcript as without: turns [577, 577]; words [8785, 8791]; same speakers and text False; same with times False; turns that differ 32; same diarization True
- Note: Processor cores busy with other programs: 3.1 before the recording, 0.5 before the run with live work, 4.0 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on).
- Note: Other sessions were using the PC: 4.0 of 12 processor threads were busy with other programs just before the run without live work, so its 589.1 s is likely overstated (561.2 s on 10 Dec on a quieter PC). The run with live work started with 0.5 threads busy elsewhere.

### Live worker during the meeting: 01-teams-call, shorter second pass

`2026-12-13-live-worker-during-the-meeting-01-teams-call-shorter-second-pass` · 2026-12-13 · 01-teams-call · `nemotron-short-second-pass`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- worker processor seconds: 104.8
- worker share of one core: 0.85
- worker peak memory gb: 3.44
- worker seconds to stop: 2.87
- sound dropped: False
- worker last report: stage stopped; mic {"transcribed": 119.0, "words": 122}; system {"speakers_scored": 108.8, "transcribed": 103.3, "pieces": 30, "voiceprints": 14}
- after stop seconds with live work: load 0.2; diarize 12.8; voiceprints 2.1; transcribe 4.1; total 19.6
- after stop seconds without: load 0.2; diarize 13.4; voiceprints 2.7; transcribe 16.8; total 33.7
- done before stop: speakers {"system": {"passes": 2, "first_pass_done_before": 108.8, "second_pass_seconds": 108.8, "speakers_first_pass": 3, "speakers": 3}}; words {"mic": {"status": "processed", "transcribed_before_seconds": 119.0, "words": 122}, "system": {"status": "processed", "speakers_detected": 3, "transcribed_before_seconds": 103.3, "words": 198}}
- same transcript as without: turns [32, 32]; words [320, 320]; same speakers and text True; same with times False; turns that differ 0; same diarization True
- Note: Processor cores busy with other programs: 0.9 before the recording, 1.6 before the run with live work, 0.5 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's.
- Note: The second pass read 108.8 of 123.2 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14.

### Live worker during the meeting: 02-board-room, shorter second pass

`2026-12-13-live-worker-during-the-meeting-02-board-room-shorter-second-pass` · 2026-12-13 · 02-board-room · `nemotron-short-second-pass`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- worker processor seconds: 67.1
- worker share of one core: 0.598
- worker peak memory gb: 3.35
- worker seconds to stop: 2.39
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 0.1; diarize 10.7; voiceprints 2.7; transcribe 6.3; total 19.8
- after stop seconds without: load 0.2; diarize 13.1; voiceprints 3.5; transcribe 12.0; total 28.8
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 108.8, "second_pass_seconds": 108.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 77.7, "words": 311}, "system": {"status": "silent"}}
- same transcript as without: turns [27, 27]; words [311, 310]; same speakers and text False; same with times False; turns that differ 1; same diarization True
- Note: Processor cores busy with other programs: 1.0 before the recording, 0.3 before the run with live work, 0.5 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's.
- Note: The second pass read 108.8 of 112.1 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14.

### Live worker during the meeting: 03-board-room-hour, shorter second pass

`2026-12-13-live-worker-during-the-meeting-03-board-room-hour-shorter-second-pass` · 2026-12-13 · 03-board-room-hour · `nemotron-short-second-pass`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- worker processor seconds: 2356.2
- worker share of one core: 0.646
- worker peak memory gb: 3.85
- worker seconds to stop: 1.93
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3740.1, "pieces": 1072, "voiceprints": 967}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 4.8; diarize 36.3; voiceprints 25.0; transcribe 10.4; total 76.9
- after stop seconds without: load 4.6; diarize 132.5; voiceprints 67.3; transcribe 299.4; total 504.1
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 3644.8, "second_pass_seconds": 1088.0, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 3692.2, "words": 8781}, "system": {"status": "silent"}}
- same transcript as without: turns [571, 571]; words [8781, 8786]; same speakers and text False; same with times False; turns that differ 15; same diarization True
- Note: Processor cores busy with other programs: 3.1 before the recording, 0.7 before the run with live work, 0.7 before the run without.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's.
- Note: The hour was not played again: the live worker's saved work from the 11 Dec 2026 playback (0.2.14, same worker code) was copied beside a fresh copy of the recording and the pipeline run on it (finish_saved.py). The 'during the meeting' figures and the first cores-busy figure are that playback's.
- Note: The second pass read 1088 of 3649 s. With live work: 76.9 s after Stop (77.4 s on a first run minutes earlier) against 144.9 s for 0.2.14 on the same saved work the same quarter-hour; speaker separation 36.3 s against 103.3 s. Wrongly labelled words 15 against 26, word errors 269 against 273.
- Note: Without live work: 504.1 s against 561.2 s (10 Dec, quiet PC) and 589.1 s (11 Dec, busy PC) for the full second pass; speaker separation 132.5 s against 205.4 s and 210.8 s.

### Live worker during the meeting: 03-board-room-hour, app 0.2.14, quiet PC, baseline for the shorter second pass

`2026-12-13-live-worker-during-the-meeting-03-board-room-hour-app-0.2.14-quiet-pc-baseline-for-the-shorter-second-pass` · 2026-12-13 · 03-board-room-hour · `nemotron-two-pass-in-app-fast-voiceprints`

play_live.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, closes it, runs the pipeline on that folder, then runs it with --no-live on a clean copy and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- worker processor seconds: 2356.2
- worker share of one core: 0.646
- worker peak memory gb: 3.85
- worker seconds to stop: 1.93
- sound dropped: False
- worker last report: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3740.1, "pieces": 1072, "voiceprints": 967}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- after stop seconds with live work: load 4.7; diarize 103.3; voiceprints 25.3; transcribe 11.3; total 144.9
- after stop seconds without: 
- done before stop: speakers {"mic": {"passes": 2, "first_pass_done_before": 3644.8, "speakers_first_pass": 5, "speakers": 5}}; words {"mic": {"status": "processed", "speakers_detected": 5, "transcribed_before_seconds": 3683.4, "words": 8785}, "system": {"status": "silent"}}
- same transcript as without: 
- Note: Processor cores busy with other programs: 3.1 before the recording, 0.7 before the run with live work.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Code: main at d8a9e8e (app 0.2.14), unchanged. The hour was not played again: the live worker's saved work from the 11 Dec 2026 playback was reused (finish_saved.py), so the 'during the meeting' figures are that playback's. Run minutes before the shorter-second-pass run on the same saved work, as its baseline. 144.9 s here against 182.4 s on 11 Dec, when other sessions were using the PC.

### Nemotron: where the second speaker pass differs from the first, and how far it needs to read

`2026-12-13-nemotron-where-the-second-speaker-pass-differs-from-the-first-and-how-far-it-needs-to-read` · 2026-12-13 · 01-teams-call, 02-board-room, 03-board-room-hour · `nemotron-short-second-pass`

passes.py runs both passes over the separated track and keeps every score; a second pass stopped at a piece boundary gives exactly the full second pass's scores up to there, so shorter passes are worked out from the saved scores by joining the second pass's scores before the stop to the first pass's after it (analyse.py). DER is against reference.json, no collar.

- recordings:

| recording | seconds | first pass met everyone at s | seconds the passes label differently | of them after the stop | second pass stops at s | pass seconds first, second | DER first pass only | DER full second pass | DER shorter second pass | confusion full, shorter |
|---|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call | 123.2 | 44.0 | 0.1 | 0.0 | 108.8 | 3.3, 3.3 | 1.73 | 1.77 | 1.76 | 0.0, 0.0 |
| 02-board-room | 112.1 | 53.5 | 0.5 | 0.0 | 108.8 | 2.9, 3.3 | 4.49 | 4.26 | 4.27 | 0.0, 0.0 |
| 03-board-room-hour | 3648.9 | 1009.1 | 64.1 | 5.4 | 1088.0 | 99.0, 101.0 | 11.37 | 9.66 | 9.56 | 0.11, 0.06 |

- hour recording, second pass stopped at other points:

| second pass reads s | seconds still labelled differently from the full second pass | DER percent | confusion percent |
|---|---|---|---|
| 0.0 | 64.1 | 11.37 | 1.8 |
| 136.0 | 53.7 | 11.03 | 1.49 |
| 272.0 | 48.3 | 10.88 | 1.33 |
| 544.0 | 23.3 | 10.1 | 0.54 |
| 816.0 | 10.7 | 9.71 | 0.17 |
| 952.0 | 6.4 | 9.59 | 0.06 |
| 1088.0 | 5.4 | 9.56 | 0.06 |
| 1360.0 | 4.8 | 9.56 | 0.06 |
| 2176.0 | 4.1 | 9.55 | 0.06 |
| 3648.9 | 0.0 | 9.66 | 0.11 |

- Note: On the hour the first pass first told the fifth voice apart at 1006.8 s; the second pass now stops at 1088 s. Before 1088 s the two passes label 58.7 s of speech differently, after it 5.4 s.
- Note: The speaker labels of the two passes mean the same people throughout, so the scores can be joined.
- Note: Stopping at 1088 s scores slightly better than reading to the end: the full second pass makes two small mistakes late on (near 2530 s and 2580 s) that the first pass does not.
- Note: On the two 2-minute recordings the passes differ for 0.1 s and 0.5 s in all, and the second pass stops one piece before the end.
- Note: Scripts, saved scores and the output are in test-data/benchmark-runs/2026-12-14-shorter-second-pass.

### Live worker kept after Stop: 01-teams-call

`2026-12-14-live-worker-kept-after-stop-01-teams-call` · 2026-12-14 · 01-teams-call · `live-worker-finishes-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (what the app did before), and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- stop to done seconds kept worker: 8.74
- start to exit seconds new program: 19.2
- seconds saved: 10.5
- stage seconds kept worker: load 0.2; diarize 4.4; voiceprints 2.2; transcribe 1.0; total 8.4
- stage seconds new program: load 0.2; diarize 10.9; voiceprints 1.9; transcribe 4.0; total 17.5
- worker gone seconds after done: 1.29
- worker exit code: 0
- worker share of one core during meeting: 0.83
- worker peak memory gb: 3.63
- sound dropped: False
- cores busy with other programs at stop: 6.4
- worker report at stop: stage stopped; mic {"transcribed": 119.0, "words": 122}; system {"speakers_scored": 108.8, "transcribed": 103.3, "pieces": 30, "voiceprints": 14}
- word errors kept worker: 13
- word errors new program: 13
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [32, 32]; words [320, 320]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: Processor cores busy with other programs: 0.7 before the recording, 1.0 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Live worker kept after Stop: 02-board-room, first run

`2026-12-14-live-worker-kept-after-stop-02-board-room-first-run` · 2026-12-14 · 02-board-room · `live-worker-finishes-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (what the app did before), and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- stop to done seconds kept worker: 11.75
- start to exit seconds new program: 24.7
- seconds saved: 12.9
- stage seconds kept worker: load 0.2; diarize 3.5; voiceprints 3.3; transcribe 4.4; total 11.4
- stage seconds new program: load 0.2; diarize 13.7; voiceprints 2.9; transcribe 6.5; total 23.3
- worker gone seconds after done: 1.03
- worker exit code: 0
- worker share of one core during meeting: 0.621
- worker peak memory gb: 3.42
- sound dropped: False
- cores busy with other programs at stop: 3.9
- worker report at stop: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 12
- word errors new program: 12
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [27, 27]; words [311, 311]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: Processor cores busy with other programs: 2.9 before the recording, 0.6 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: First run of this recording: about 3 processor cores were busy with other programs when the playback began. Repeated on a quiet PC (second run).
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Live worker kept after Stop: 02-board-room, second run, quiet PC

`2026-12-14-live-worker-kept-after-stop-02-board-room-second-run-quiet-pc` · 2026-12-14 · 02-board-room · `live-worker-finishes-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (what the app did before), and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- stop to done seconds kept worker: 11.56
- start to exit seconds new program: 21.1
- seconds saved: 9.5
- stage seconds kept worker: load 0.2; diarize 3.4; voiceprints 3.3; transcribe 4.3; total 11.1
- stage seconds new program: load 0.2; diarize 10.7; voiceprints 2.7; transcribe 6.2; total 19.8
- worker gone seconds after done: 1.58
- worker exit code: 0
- worker share of one core during meeting: 0.513
- worker peak memory gb: 3.42
- sound dropped: False
- cores busy with other programs at stop: 3.8
- worker report at stop: stage stopped; mic {"speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 12
- word errors new program: 12
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [27, 27]; words [311, 311]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: Processor cores busy with other programs: 0.9 before the recording, 0.9 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Live worker kept after Stop: 03-board-room-hour

`2026-12-14-live-worker-kept-after-stop-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `live-worker-finishes-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (what the app did before), and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- stop to done seconds kept worker: 70.61
- start to exit seconds new program: 93.5
- seconds saved: 22.9
- stage seconds kept worker: load 4.7; diarize 29.9; voiceprints 26.6; transcribe 8.5; total 69.9
- stage seconds new program: load 4.6; diarize 55.9; voiceprints 22.5; transcribe 8.6; total 91.9
- worker gone seconds after done: 1.27
- worker exit code: 0
- worker share of one core during meeting: 0.664
- worker peak memory gb: 3.99
- sound dropped: False
- cores busy with other programs at stop: 3.9
- worker report at stop: stage stopped; mic {"speakers_scored": 3644.8, "transcribed": 3745.4, "pieces": 1074, "voiceprints": 967}; system {"speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 269
- word errors new program: 269
- wrong speaker words kept worker: 15
- wrong speaker words new program: 15
- same transcript: turns [571, 571]; words [8781, 8781]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: Processor cores busy with other programs: 0.7 before the recording, 0.5 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: The unit tests (7 minutes) and a 2-minute test of the processing panel ran alongside between minutes 17 and 28 of the playback; nothing else ran in the last half hour or at Stop.
- Note: The new program's run straight after the worker's took 93.5 s, 14 s longer than this PC usually takes for it (55.9 s on the speakers against about 38 s), for no reason found. It was repeated twice from the same saved live work: 79.4 s and 78.9 s. Compare the worker's 70.6 s with those.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Processing panel with a live worker kept after Stop: 02-board-room

`2026-12-14-processing-panel-with-a-live-worker-kept-after-stop-02-board-room` · 2026-12-14 · 02-board-room · `live-worker-finishes-the-meeting`

play_panel.py plays the recording to a live worker at meeting speed, tells it the recording has stopped, and hands it to the app's ProcessingView (no window, a new empty database), which asks it to finish and reads its log every 0.2 s. In the second run the worker is killed 2 s after being asked; the panel then starts `python -m app.pipeline` itself.

- worker finishes: stop to finished seconds 13.47; finished by the live worker; succeeded True; stage seconds {"load": 0.2, "diarize": 3.4, "voiceprints": 3.8, "transcribe": 4.6, "total": 11.9}; word errors 12; wrong speaker words 0; cores busy before 1.9; steps the panel showed ["1.23 s: Reading the recording…", "1.45 s: Reading the recording…", "1.45 s: Reading the recording…", "1.45 s: Working out who spoke when (the longest step)…", "1.45 s: Working out who spoke when (the longest step)…", "4.91 s: Checking the voices…", "4.91 s: Checking the voices…", "8.58 s: Turning speech into text…", "8.58 s: Turning speech into text…", "13.27 s: Putting the transcript together…", "13.27 s: Saving the transcript…", "13.47 s: Done…"]
- worker killed 2 s after being asked: stop to finished seconds 23.63; finished by the usual program; succeeded True; stage seconds {"load": 0.1, "diarize": 10.8, "voiceprints": 2.7, "transcribe": 6.5, "total": 20.2}; word errors 12; wrong speaker words 0; cores busy before 2.2; steps the panel showed ["1.26 s: Reading the recording…", "1.48 s: Reading the recording…", "1.48 s: Reading the recording…", "1.48 s: Working out who spoke when (the longest step)…", "1.48 s: Working out who spoke when (the longest step)…", "2.53 s: Reading the recording…", "2.62 s: Reading the recording…", "2.67 s: Reading the recording…", "2.67 s: Working out who spoke when (the longest step)…", "10.08 s: Working out who spoke when (the longest step)…", "13.49 s: Checking the voices…", "13.74 s: Checking the voices…", "16.19 s: Turning speech into text…", "19.28 s: Turning speech into text…", "22.7 s: Putting the transcript together…", "22.71 s: Saving the transcript…", "22.89 s: Done…"]
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: The first run was made while the hour recording was playing to another worker (about 0.7 of a core).
- Note: The clock starts before the panel is made, which the app has ready; that is about a second of each figure.
- Note: Both transcripts score the same as every other run of this recording that day (12 word errors, no word under the wrong speaker).

### Stand-in for a live worker kept after Stop: models in memory before the clock starts

`2026-12-14-stand-in-for-a-live-worker-kept-after-stop-models-in-memory-before-the-clock-starts` · 2026-12-14 · `live-worker-finishes-the-meeting`

inproc.py loads the four models as the live worker does (3 threads), copies a recording and the live work saved by an earlier playback beside it, then starts the clock and runs the pipeline in the same program with those models (run(..., loaded=...)), PyTorch back on all threads. finish_saved.py gives the comparison: `python -m app.pipeline` as a new program on the same saved work. Done before the real mechanism was written, to see what it could save.

- 01-teams-call: new program {"start_to_exit_seconds": 19.9, "stage_seconds": {"load": 0.2, "diarize": 10.6, "voiceprints": 2.1, "transcribe": 4.8, "total": 18.3}, "cores_busy_before": 0.6, "word_errors": 13, "wrong_speaker_words": 0}; models kept {"clock_seconds": 7.8, "stage_seconds": {"load": 0.2, "diarize": 3.7, "voiceprints": 2.1, "transcribe": 1.0, "total": 7.6}, "models_loaded_again": [], "cores_busy_before": 1.9, "word_errors": 13, "wrong_speaker_words": 0}
- 02-board-room: new program other programs busy {"start_to_exit_seconds": 39.2, "stage_seconds": {"load": 0.2, "diarize": 27.6, "voiceprints": 2.8, "transcribe": 7.2, "total": 37.8}, "cores_busy_before": 0.6, "word_errors": 12, "wrong_speaker_words": 0}; new program {"start_to_exit_seconds": 21.7, "stage_seconds": {"load": 0.2, "diarize": 10.6, "voiceprints": 2.9, "transcribe": 6.8, "total": 20.4}, "cores_busy_before": 0.9, "word_errors": 12, "wrong_speaker_words": 0}; models kept other programs busy {"clock_seconds": 11.6, "stage_seconds": {"load": 0.2, "diarize": 3.5, "voiceprints": 3.5, "transcribe": 4.3, "total": 11.5}, "models_loaded_again": [], "cores_busy_before": 4.0, "word_errors": 12, "wrong_speaker_words": 0}; models kept {"clock_seconds": 11.5, "stage_seconds": {"load": 0.2, "diarize": 3.5, "voiceprints": 3.5, "transcribe": 4.1, "total": 11.4}, "models_loaded_again": [], "cores_busy_before": 2.8, "word_errors": 12, "wrong_speaker_words": 0}
- 03-board-room-hour: new program {"start_to_exit_seconds": 79.5, "stage_seconds": {"load": 4.7, "diarize": 37.9, "voiceprints": 25.2, "transcribe": 9.9, "total": 77.9}, "cores_busy_before": 0.9, "word_errors": 269, "wrong_speaker_words": 15}; models kept {"clock_seconds": 76.0, "stage_seconds": {"load": 5.6, "diarize": 30.9, "voiceprints": 29.0, "transcribe": 9.7, "total": 75.5}, "models_loaded_again": [], "cores_busy_before": 1.9, "word_errors": 269, "wrong_speaker_words": 15}; models kept but speech and voiceprint models loaded again on all threads {"clock_seconds": 78.2, "stage_seconds": {"load": 5.5, "diarize": 33.9, "voiceprints": 27.3, "transcribe": 10.7, "total": 77.8}, "models_loaded_again": ["embedder", "transcriber"], "cores_busy_before": 1.0, "word_errors": 269, "wrong_speaker_words": 15}
- Note: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed.
- Note: Live work for the two short recordings from that morning's playback (new-01, new-02); for the hour, from the 11 Dec playback, kept in test-data/benchmark-runs/2026-12-14-shorter-second-pass/saved-live-work-03-board-room-hour.
- Note: On the hour, loading the speech and voiceprint models again on all threads was no quicker than keeping the worker's 3-thread ones (78.2 s against 76.0 s), so the kept worker uses its own as they are.
- Note: The real mechanism was then built and timed: see the 'Live worker kept after Stop' entries.

### Speech detector on one processor thread against the library's default: 03-board-room-hour microphone

`2026-12-14-speech-detector-on-one-processor-thread-against-the-library-s-default-03-board-room-hour-microphone` · 2026-12-14 · 03-board-room-hour · `speech-found-during-the-meeting`

vad_threads.py: onnx_asr's Silero detector over the whole 61-minute track, the session made with the library's default options and with intra_op_num_threads 1 and 2, two runs each way.

- default threads seconds: [21.26, 21.18]
- default threads processor seconds: [106.0, 105.4]
- one thread seconds: [19.54, 19.51]
- one thread processor seconds: [19.4, 19.5]
- two threads seconds: [22.06]
- two threads processor seconds: [44.0]
- stretches of speech found: 1234
- same stretches: True
- Note: The hour recording was being played to a live worker at the time (about 0.7 of a core).
- Note: The model is run once for every 32 ms of sound, 114,000 times for the hour. With the default, the other threads spend five times the processor time waiting between those calls. One thread is now what the app uses.

### Where the time after Stop goes, step by step: 03-board-room-hour on 0.2.16

`2026-12-14-where-the-time-after-stop-goes-step-by-step-03-board-room-hour-on-0.2.16` · 2026-12-14 · 03-board-room-hour · `live-worker-finishes-the-meeting`

profile_vp.py copies the recording and the live work saved by that morning's playback (0.2.16 code), then runs the pipeline in one program with a stopwatch on the functions each stage calls. A new program, so the models' loading is in the figures; the kept worker does not pay that.

- start to end seconds: 77.0
- stage seconds: load 4.7; diarize 36.7; voiceprints 25.3; transcribe 9.5; total 76.5
- steps: ["29.67 s, 1 call: speaker model, both passes", "21.38 s, 1 call: speech detector over the track (3648.9 s of sound)", "7.04 s, 1 call: load speaker model", "6.25 s, 1 call: speech to text by speaker stretch", "4.71 s, 2 calls: read and resample a track", "2.93 s, 1 call: load speech-to-text model", "2.89 s, 20 calls: voiceprint model (every call) (195.1 s of sound)", "2.24 s, 5 calls: one voiceprint per speaker", "0.7 s, 1 call: check each segment against the speakers", "0.59 s, 1 call: drop segments without speech", "0.28 s, 1 call: flag turns", "0.16 s, 2 calls: write json", "0.15 s, 1 call: join segments into stretches", "0.13 s, 1 call: load voiceprint model", "0.1 s, 1 call: load speech detector", "0.03 s, 1 call: read words found during the meeting", "0.03 s, 1 call: read the first speaker pass", "0.02 s, 1 call: read voiceprints made during the meeting", "0.0 s, 1 call: merge"]
- tracks: mic {"duration": 3648.95, "non_speech_segments_dropped": 0, "speaker_doubt_segments": 3, "checked_before_segments": 956, "transcribed_before_seconds": 3697.6}; system {"duration": 3648.95}
- Note: Code: main at ffe7813 (0.2.16).
- Note: The 'voiceprints' stage is 25.3 s, and 21.4 s of it is the speech detector (Silero) reading the whole hour again to drop speaker segments that hold no speech. The voiceprint model itself runs for 2.9 s: 956 of the segment checks were already made during the meeting.
- Note: Also seen: reading and resampling the two sound files takes 4.7 s, one after the other. Both at once took 3.4 to 3.6 s with the same samples (load_together.py); not changed.

### Speech detector read in pieces against the whole track: same stretches?

`2026-12-14-speech-detector-read-in-pieces-against-the-whole-track-same-stretches` · 2026-12-14 · `speech-found-during-the-meeting`

check_speech.py: for each track, SpeechDetector.speech on the whole track; then a SpeechPass fed blocks of uneven size up to 97% of the track, saved, restored and finished with the whole track, as the live worker and the pipeline do between them. The two lists of stretches are compared for equality.

- 01-teams-call: mic 14 stretches, same; system 22 stretches, same
- 02-board-room: mic 30 stretches, same; system 0 stretches, same
- 03-board-room-hour: mic 1234 stretches, same; system 0 stretches, same
- hour whole track seconds: 20.93
- hour in pieces during seconds: 20.83
- hour seconds to finish the last 3 percent: 0.66
- Note: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed.
- Note: Run before the detector was put on one thread; the unit tests repeat the comparison with it.

### Speech found during the meeting, live worker kept after Stop: 01-teams-call

`2026-12-14-speech-found-during-the-meeting-live-worker-kept-after-stop-01-teams-call` · 2026-12-14 · 01-teams-call · `speech-found-during-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- stop to done seconds kept worker: 5.63
- start to exit seconds new program: 15.6
- seconds saved: 10.0
- stage seconds kept worker: load 0.2; diarize 3.1; voiceprints 1.0; transcribe 0.7; total 5.5
- stage seconds new program: load 0.2; diarize 8.9; voiceprints 1.1; transcribe 3.7; total 14.3
- worker gone seconds after done: 0.97
- worker exit code: 0
- worker share of one core during meeting: 0.651
- worker peak memory gb: 3.62
- sound dropped: False
- cores busy with other programs at stop: 0.4
- worker report at stop: stage waiting; mic {"transcribed": 119.0, "words": 122}; system {"speech_found": 118.4, "speakers_scored": 108.8, "transcribed": 103.3, "pieces": 30, "voiceprints": 14}
- word errors kept worker: 13
- word errors new program: 13
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [32, 32]; words [320, 320]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed.
- Note: Processor cores busy with other programs: 0.7 before the recording, 0.3 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.16 that morning: 8.7 s after Stop with the kept worker (stages: speakers 4.4 s, voiceprints 2.2 s, speech to text 1.0 s). That run was on a busier PC, so only the voiceprint step's 2.2 s to 1.0 s is this change; 0.2.16 run in one program on a quiet PC the same afternoon took 6.6 s (voiceprints 1.8 s).
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Speech found during the meeting, live worker kept after Stop: 02-board-room

`2026-12-14-speech-found-during-the-meeting-live-worker-kept-after-stop-02-board-room` · 2026-12-14 · 02-board-room · `speech-found-during-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- stop to done seconds kept worker: 10.4
- start to exit seconds new program: 20.4
- seconds saved: 10.0
- stage seconds kept worker: load 0.2; diarize 3.4; voiceprints 2.6; transcribe 3.9; total 10.1
- stage seconds new program: load 0.2; diarize 10.6; voiceprints 2.1; transcribe 6.3; total 19.1
- worker gone seconds after done: 1.02
- worker exit code: 0
- worker share of one core during meeting: 0.62
- worker peak memory gb: 3.42
- sound dropped: False
- cores busy with other programs at stop: 3.7
- worker report at stop: stage stopped; mic {"speech_found": 112.0, "speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speech_found": 110.3, "speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 12
- word errors new program: 12
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [27, 27]; words [311, 311]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed.
- Note: Processor cores busy with other programs: 1.5 before the recording, 0.6 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.16 that morning: 11.6 s after Stop with the kept worker.
- Note: A first playback with the detector on the library's default threads and woken for every block of sound finished in 10.2 s too, but the worker used 2.1 cores during the meeting instead of 0.5 to 0.6. This is the run after the detector was put on one thread and given five seconds of sound at a time: 0.62 of a core.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Speaker model's transformer in ONNX Runtime against PyTorch: one piece

`2026-12-14-speaker-model-s-transformer-in-onnx-runtime-against-pytorch-one-piece` · 2026-12-14 · `nemotron-transformer-in-onnx-runtime`

nemo_onnx.py times the parts of Nemotron.score on a 27-second piece, exports the transformer, and times it in PyTorch and ONNX Runtime on random input of the lengths the app meets (median of 5 after a warm-up). nemo_int8.py does the same for an 8-bit copy (onnxruntime quantize_dynamic on the matrix multiplications).

- one score call seconds pytorch: 0.764
- of which transformer seconds: 0.742
- of which features seconds: 0.013
- seconds by frames given: 380 (first piece) {"pytorch_6_threads": 0.385, "onnx_6_threads": 0.34, "pytorch_3_threads": 0.692, "onnx_3_threads": 0.542}; 520 {"pytorch_6_threads": 0.588, "onnx_6_threads": 0.494, "pytorch_3_threads": 0.917, "onnx_3_threads": 0.808}; 684 (every piece once the memory is full) {"pytorch_6_threads": 0.695, "onnx_6_threads": 0.711, "pytorch_3_threads": 1.641, "onnx_3_threads": 1.103}
- largest difference in output: 4e-05
- eight bit file mb: 104
- eight bit seconds by frames given: 380 {"float_6_threads": 0.369, "eight_bit_6_threads": 0.315, "float_3_threads": 0.556, "eight_bit_3_threads": 0.44}; 684 {"float_6_threads": 0.704, "eight_bit_6_threads": 0.606, "float_3_threads": 0.934, "eight_bit_3_threads": 0.875}
- eight bit typical difference in output: 0.15 to 0.18, where values are typically 2.7 to 2.9
- Note: Code: main at ffe7813 (0.2.16), unchanged; the ONNX session is put in place by the test script.
- Note: The hour recording was being played to a live worker at the time (about 0.7 of a core), so these are rough; the whole-pipeline runs were made on a quiet PC.
- Note: 97% of a piece's time is the transformer. After Stop (6 threads) nearly every piece of a long meeting is 684 frames, where ONNX Runtime is no quicker. On the 3 threads the live worker uses it is 12 to 33% quicker, which would lighten the worker during the meeting but not shorten the wait.
- Note: The 8-bit copy is 14% quicker at 684 frames and changes the output by about 5%; its accuracy was not tested.

### Speaker model's transformer in ONNX Runtime against PyTorch: the pipeline after Stop on the three recordings

`2026-12-14-speaker-model-s-transformer-in-onnx-runtime-against-pytorch-the-pipeline-after-stop-on-the-three-recordings` · 2026-12-14 · `nemotron-transformer-in-onnx-runtime`

inproc_onnx.py stands in for a live worker kept after Stop: the four models are loaded before the clock starts, the recording and the live work saved by that morning's playback are copied, and the pipeline runs in the same program. With --onnx the model's 31 transformer layers, projection and upsampler (model.model, given inputs_embeds) run in ONNX Runtime 1.32 on 6 threads from a 396 MB file exported with torch.onnx.export (opset 17); the feature stacking, the classifier and the model's memory of voices stay in PyTorch 2.15.

- 01-teams-call: pytorch {"clock_seconds": 6.6, "stage_seconds": {"load": 0.2, "diarize": 3.2, "voiceprints": 1.8, "transcribe": 0.8, "total": 6.5}, "cores_busy_before": 0.5, "word_errors": 13, "wrong_speaker_words": 0, "speaker_error_percent": {"system": 1.76}}; onnx runtime {"clock_seconds": 6.6, "stage_seconds": {"load": 0.2, "diarize": 3.1, "voiceprints": 1.9, "transcribe": 0.8, "total": 6.4}, "cores_busy_before": 2.4, "onnx_calls": 5, "pytorch_calls": 0, "seconds_inside_onnx": 2.9, "word_errors": 13, "wrong_speaker_words": 0, "speaker_error_percent": {"system": 1.76}}; same transcript {"turns": [32, 32], "words": [320, 320], "same_speakers_and_text": true, "same_with_times": true, "turns_that_differ": 0, "same_diarization": true}
- 02-board-room: pytorch {"clock_seconds": 9.1, "stage_seconds": {"load": 0.2, "diarize": 3.2, "voiceprints": 2.8, "transcribe": 2.9, "total": 9.0}, "cores_busy_before": 0.6, "word_errors": 12, "wrong_speaker_words": 0, "speaker_error_percent": {"mic": 4.27}}; onnx runtime {"clock_seconds": 9.0, "stage_seconds": {"load": 0.2, "diarize": 3.0, "voiceprints": 2.8, "transcribe": 2.8, "total": 8.8}, "cores_busy_before": 1.3, "onnx_calls": 5, "pytorch_calls": 0, "seconds_inside_onnx": 2.9, "word_errors": 12, "wrong_speaker_words": 0, "speaker_error_percent": {"mic": 4.27}}; same transcript {"turns": [27, 27], "words": [311, 311], "same_speakers_and_text": true, "same_with_times": true, "turns_that_differ": 0, "same_diarization": true}
- 03-board-room-hour: pytorch {"clock_seconds": 69.1, "stage_seconds": {"load": 4.6, "diarize": 28.5, "voiceprints": 27.2, "transcribe": 8.2, "total": 68.6}, "cores_busy_before": 0.8, "word_errors": 269, "wrong_speaker_words": 15, "speaker_error_percent": {"mic": 9.56}}; onnx runtime {"clock_seconds": 72.1, "stage_seconds": {"load": 5.0, "diarize": 31.6, "voiceprints": 26.6, "transcribe": 8.2, "total": 71.6}, "cores_busy_before": 0.4, "onnx_calls": 41, "pytorch_calls": 0, "seconds_inside_onnx": 30.2, "word_errors": 269, "wrong_speaker_words": 15, "speaker_error_percent": {"mic": 9.56}}; same transcript {"turns": [571, 571], "words": [8781, 8781], "same_speakers_and_text": true, "same_with_times": true, "turns_that_differ": 0, "same_diarization": true}
- Note: Code: main at ffe7813 (0.2.16), unchanged; the ONNX session is put in place by the test script.
- Note: The six runs were made one after the other with nothing else running; cores_busy_before is the second before each run and can still show the run before it finishing.
- Note: The live work is the copy saved by that morning's playbacks on 0.2.16, so the second speaker pass is 5 pieces on the short recordings and 41 on the hour. Same transcripts, same speaker error, no time saved.

### Speech found during the meeting, live worker kept after Stop: 03-board-room-hour

`2026-12-14-speech-found-during-the-meeting-live-worker-kept-after-stop-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `speech-found-during-the-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- stop to done seconds kept worker: 49.2
- start to exit seconds new program: 58.5
- seconds saved: 9.3
- stage seconds kept worker: load 4.6; diarize 29.7; voiceprints 5.4; transcribe 8.4; total 48.5
- stage seconds new program: load 4.8; diarize 38.0; voiceprints 4.2; transcribe 9.6; total 56.9
- worker gone seconds after done: 1.2
- worker exit code: 0
- worker share of one core during meeting: 0.681
- worker peak memory gb: 4.53
- sound dropped: False
- cores busy with other programs at stop: 4.0
- worker report at stop: stage stopped; mic {"speech_found": 3648.9, "speakers_scored": 3644.8, "transcribed": 3745.4, "pieces": 1074, "voiceprints": 967}; system {"speech_found": 3647.3, "speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 269
- word errors new program: 269
- wrong speaker words kept worker: 15
- wrong speaker words new program: 15
- same transcript: turns [571, 571]; words [8781, 8781]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed.
- Note: Processor cores busy with other programs: 0.7 before the recording, 2.3 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.16 that morning: 70.6 s after Stop with the kept worker (voiceprints stage 26.6 s; here 5.4 s).
- Note: The unit tests (7 minutes), the ONNX export and timings of idea 3, and two short pipeline runs ran alongside during the first 20 minutes of the playback; nothing else ran in the last 40 minutes or at Stop.
- Note: The worker's peak memory was 4.5 GB, against 4.0 GB in that morning's hour run. The cause was not looked for; the two 2-minute recordings peak at 3.5 GB as before.
- Note: The 'new program' comparison here is the same new code started fresh on the saved live work, so it also has the detector's reading from the meeting: 58.5 s against 79 s for 0.2.16's new program that morning.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Where the wait after Stop goes on 0.2.17, worker kept, step by step: 03-board-room-hour

`2026-12-14-where-the-wait-after-stop-goes-on-0.2.17-worker-kept-step-by-step-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `speech-found-during-the-meeting`

profile_kept.py: as inproc_onnx.py (the models loaded on the worker's threads before the clock starts, the live work saved by that morning's 0.2.17 playback), with a stopwatch on the functions each stage calls, and a list of every piece speech to text had to do after Stop with the nearest piece done during the meeting.

- start to end seconds: 47.5
- stage seconds: load 5.4; diarize 30.6; voiceprints 4.3; transcribe 6.5; total 47.1
- cores busy before: 2.7
- steps: ["30.55 s, 1 call: speaker model, both passes", "30.29 s, 41 calls: speaker model, one piece", "29.98 s, 1 call: speaker model, second pass", "6.44 s, 1 call: speech to text by speaker stretch", "6.35 s, 27 calls: speech-to-text model (every call) (79.6 s of sound)", "5.44 s, 2 calls: read and resample a track", "3.41 s, 20 calls: voiceprint model (every call) (195.1 s of sound)", "2.52 s, 5 calls: one voiceprint per speaker", "0.93 s, 1 call: check each segment against the speakers", "0.57 s, 1 call: drop segments without speech", "0.37 s, 1 call: speaker model, first pass: the rest", "0.26 s, 1 call: write Word file", "0.25 s, 1 call: flag turns", "0.14 s, 2 calls: write json", "0.14 s, 1 call: join segments into stretches"]
- transcribed again after stop: count 27; speech pieces 15; gap pieces 12; audio seconds 79.6; seconds 6.35; with no piece from meeting 6
- Note: Code: main at 0fbe405 (0.2.17).
- Note: Other programs kept 2 to 3 cores busy (other sessions' tests).
- Note: The pieces transcribed after Stop are the last ~30 s of the meeting (not yet scored by the first speaker pass at Stop, as it reads 27-second pieces), pieces the second pass labelled differently, and on the 2-minute board room the ~35 s the worker had not reached.

### Faster sound reading against 0.2.17, worker kept: the three recordings

`2026-12-14-faster-sound-reading-against-0.2.17-worker-kept-the-three-recordings` · 2026-12-14 · `faster-sound-reading`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 01-teams-call: base {"median_clock_seconds": 6.5, "runs": [{"round": 1, "clock_seconds": 7.0, "stage_seconds": {"load": 0.2, "diarize": 3.5, "voiceprints": 1.4, "transcribe": 1.0, "total": 6.8}, "cores_busy_before": 1.5, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 5.9, "stage_seconds": {"load": 0.2, "diarize": 3.2, "voiceprints": 1.1, "transcribe": 0.7, "total": 5.7}, "cores_busy_before": 1.6, "word_errors": 13, "wrong_speaker_words": 0}]}; i3 {"median_clock_seconds": 6.5, "runs": [{"round": 1, "clock_seconds": 7.1, "stage_seconds": {"load": 0.1, "diarize": 3.7, "voiceprints": 1.5, "transcribe": 1.0, "total": 6.9}, "cores_busy_before": 2.1, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 6.0, "stage_seconds": {"load": 0.1, "diarize": 3.1, "voiceprints": 1.3, "transcribe": 0.8, "total": 5.8}, "cores_busy_before": 0.6, "word_errors": 13, "wrong_speaker_words": 0}]}
- 02-board-room: base {"median_clock_seconds": 8.9, "runs": [{"round": 1, "clock_seconds": 9.6, "stage_seconds": {"load": 0.2, "diarize": 3.5, "voiceprints": 2.6, "transcribe": 3.1, "total": 9.4}, "cores_busy_before": 1.7, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 8.2, "stage_seconds": {"load": 0.2, "diarize": 3.1, "voiceprints": 2.1, "transcribe": 2.8, "total": 8.1}, "cores_busy_before": 0.8, "word_errors": 12, "wrong_speaker_words": 0}]}; i3 {"median_clock_seconds": 9.4, "runs": [{"round": 1, "clock_seconds": 10.3, "stage_seconds": {"load": 0.1, "diarize": 3.5, "voiceprints": 2.7, "transcribe": 3.8, "total": 10.1}, "cores_busy_before": 1.6, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 8.6, "stage_seconds": {"load": 0.1, "diarize": 3.3, "voiceprints": 2.2, "transcribe": 2.8, "total": 8.4}, "cores_busy_before": 1.3, "word_errors": 12, "wrong_speaker_words": 0}]}
- 03-board-room-hour: base {"median_clock_seconds": 51.8, "runs": [{"round": 1, "clock_seconds": 54.1, "stage_seconds": {"load": 6.2, "diarize": 32.7, "voiceprints": 5.4, "transcribe": 8.8, "total": 53.4}, "cores_busy_before": 4.4, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 49.5, "stage_seconds": {"load": 4.8, "diarize": 31.4, "voiceprints": 4.4, "transcribe": 8.3, "total": 49.1}, "cores_busy_before": 1.3, "word_errors": 269, "wrong_speaker_words": 15}]}; i3 {"median_clock_seconds": 46.8, "runs": [{"round": 1, "clock_seconds": 48.6, "stage_seconds": {"load": 1.6, "diarize": 32.3, "voiceprints": 5.3, "transcribe": 8.7, "total": 48.2}, "cores_busy_before": 1.5, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 45.0, "stage_seconds": {"load": 1.5, "diarize": 32.4, "voiceprints": 4.6, "transcribe": 5.9, "total": 44.5}, "cores_busy_before": 1.6, "word_errors": 269, "wrong_speaker_words": 15}]}
- same transcript: i3 01-teams-call round 1 identical, times included; i3 01-teams-call round 2 identical, times included; i3 02-board-room round 1 identical, times included; i3 02-board-room round 2 identical, times included; i3 03-board-room-hour round 1 identical, times included; i3 03-board-room-hour round 2 identical, times included
- Note: Code: local branch faster-sound-reading (worktree i3), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Two rounds. Other programs kept 1 to 4 cores busy.

### Reading a track in blocks decoded side by side, silence not resampled: same samples?

`2026-12-14-reading-a-track-in-blocks-decoded-side-by-side-silence-not-resampled-same-samples` · 2026-12-14 · `faster-sound-reading`

check_read.py reads each file with main's load_track and the new one and compares the samples, length, duration and peak exactly. Besides the six test tracks (the hour's twice), eight made files: stereo, silence then sound, an exact number of 30-second blocks, very short, silent at 48 and 32 kHz, very quiet, and 16 kHz.

- files:

| file | same | old seconds | new seconds |
|---|---|---|---|
| stereo.flac | True | 0.13 | 0.07 |
| silence-then-sound.flac | True | 0.07 | 0.04 |
| exact-blocks.flac | True | 0.09 | 0.05 |
| short.flac | True | 0.01 | 0.0 |
| silent.flac | True | 0.06 | 0.02 |
| silent-exact.flac | True | 0.03 | 0.01 |
| quiet.flac | True | 0.05 | 0.04 |
| rate-16k.flac | True | 0.02 | 0.01 |
| mic.flac | True | 2.97 | 1.15 |
| system.flac | True | 1.62 | 0.52 |
| mic.flac | True | 0.1 | 0.07 |
| system.flac | True | 0.06 | 0.02 |
| mic.flac | True | 0.09 | 0.05 |
| system.flac | True | 0.08 | 0.05 |
| mic.flac | True | 2.93 | 1.26 |
| system.flac | True | 1.62 | 0.5 |

- Note: Code: local branch faster-sound-reading (worktree i3), not committed.
- Note: Decoding the hour's microphone file is 2.25 s of its 3.0 s; resampling a silent track to silence was 0.77 s (read_parts.py).

### Speech to text beside the voiceprints (i4) and beside the speaker step too (i2), against 0.2.17: 01-teams-call, 02-board-room, 03-board-room-hour, first try, abandoned

`2026-12-14-speech-to-text-beside-the-voiceprints-i4-and-beside-the-speaker-step-too-i2-against-0.2.17-01-teams-call-02-board-room-03-board-room-hour-first-try-abandoned` · 2026-12-14 · `voiceprints-beside-speech-to-text`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 01-teams-call: base {"median_clock_seconds": 11.4, "runs": [{"round": 1, "clock_seconds": 11.4, "stage_seconds": {"load": 0.7, "diarize": 6.1, "voiceprints": 2.2, "transcribe": 1.3, "total": 10.9}, "cores_busy_before": 10.4, "word_errors": 13, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 6.4, "runs": [{"round": 1, "clock_seconds": 6.4, "stage_seconds": {"load": 0.2, "diarize": 3.5, "voiceprints": 1.8, "transcribe": 0.0, "total": 6.2}, "cores_busy_before": 1.9, "word_errors": 13, "wrong_speaker_words": 0}]}
- 02-board-room: base {"median_clock_seconds": 10.0, "runs": [{"round": 1, "clock_seconds": 10.0, "stage_seconds": {"load": 0.2, "diarize": 3.8, "voiceprints": 2.4, "transcribe": 3.5, "total": 9.9}, "cores_busy_before": 1.7, "word_errors": 12, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 10.4, "runs": [{"round": 1, "clock_seconds": 10.4, "stage_seconds": {"load": 0.3, "diarize": 4.4, "voiceprints": 4.4, "transcribe": 1.1, "total": 10.2}, "cores_busy_before": 8.3, "word_errors": 12, "wrong_speaker_words": 0}]}
- 03-board-room-hour: base {"median_clock_seconds": 58.8, "runs": [{"round": 1, "clock_seconds": 58.8, "stage_seconds": {"load": 5.7, "diarize": 37.4, "voiceprints": 5.5, "transcribe": 9.2, "total": 58.2}, "cores_busy_before": 3.4, "word_errors": 269, "wrong_speaker_words": 15}]}; i4 {"median_clock_seconds": 59.8, "runs": [{"round": 1, "clock_seconds": 59.8, "stage_seconds": {"load": 7.9, "diarize": 39.1, "voiceprints": 7.3, "transcribe": 4.6, "total": 59.2}, "cores_busy_before": 7.5, "word_errors": 269, "wrong_speaker_words": 15}]}
- same transcript: i4 01-teams-call round 1 identical, times included; i4 02-board-room round 1 identical, times included; i4 03-board-room-hour round 1 identical, times included
- Note: Code: local branches voiceprints-beside-speech-to-text (i4) and speech-to-text-during-speaker-pass (i2, which holds i4's change too), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Stopped after one round: idea 1's hour playback was making its second pass and other sessions' tests ran, 3 to 10 cores busy.

### Where the wait after Stop goes on 0.2.17, worker kept, step by step: 01-teams-call

`2026-12-14-where-the-wait-after-stop-goes-on-0.2.17-worker-kept-step-by-step-01-teams-call` · 2026-12-14 · 01-teams-call · `speech-found-during-the-meeting`

profile_kept.py: as inproc_onnx.py (the models loaded on the worker's threads before the clock starts, the live work saved by that morning's 0.2.17 playback), with a stopwatch on the functions each stage calls, and a list of every piece speech to text had to do after Stop with the nearest piece done during the meeting.

- start to end seconds: 6.7
- stage seconds: load 0.2; diarize 3.6; voiceprints 1.2; transcribe 0.9; total 6.5
- cores busy before: 2.1
- steps: ["3.59 s, 1 call: speaker model, both passes", "3.58 s, 5 calls: speaker model, one piece", "3.01 s, 1 call: speaker model, second pass", "1.71 s, 6 calls: voiceprint model (every call) (92.0 s of sound)", "1.65 s, 4 calls: one voiceprint per speaker", "0.83 s, 7 calls: speech-to-text model (every call) (28.4 s of sound)", "0.8 s, 1 call: speech to text by speaker stretch", "0.57 s, 1 call: speaker model, first pass: the rest", "0.23 s, 2 calls: read and resample a track", "0.17 s, 1 call: write Word file", "0.07 s, 1 call: check each segment against the speakers"]
- transcribed again after stop: count 6; speech pieces 3; gap pieces 3; audio seconds 24.2; seconds 0.8; with no piece from meeting 1
- Note: Code: main at 0fbe405 (0.2.17).
- Note: Other programs kept 2 to 3 cores busy (other sessions' tests).
- Note: The pieces transcribed after Stop are the last ~30 s of the meeting (not yet scored by the first speaker pass at Stop, as it reads 27-second pieces), pieces the second pass labelled differently, and on the 2-minute board room the ~35 s the worker had not reached.

### Where the wait after Stop goes on 0.2.17, worker kept, step by step: 02-board-room

`2026-12-14-where-the-wait-after-stop-goes-on-0.2.17-worker-kept-step-by-step-02-board-room` · 2026-12-14 · 02-board-room · `speech-found-during-the-meeting`

profile_kept.py: as inproc_onnx.py (the models loaded on the worker's threads before the clock starts, the live work saved by that morning's 0.2.17 playback), with a stopwatch on the functions each stage calls, and a list of every piece speech to text had to do after Stop with the nearest piece done during the meeting.

- start to end seconds: 10.0
- stage seconds: load 0.2; diarize 3.7; voiceprints 2.4; transcribe 3.5; total 9.8
- cores busy before: 2.0
- steps: ["3.65 s, 1 call: speaker model, both passes", "3.65 s, 5 calls: speaker model, one piece", "3.49 s, 1 call: speech to text by speaker stretch", "3.49 s, 14 calls: speech-to-text model (every call) (37.7 s of sound)", "3.25 s, 1 call: speaker model, second pass", "2.38 s, 15 calls: voiceprint model (every call) (122.3 s of sound)", "1.69 s, 5 calls: one voiceprint per speaker", "0.69 s, 1 call: check each segment against the speakers", "0.4 s, 1 call: speaker model, first pass: the rest", "0.18 s, 2 calls: read and resample a track", "0.16 s, 1 call: write Word file"]
- transcribed again after stop: count 14; speech pieces 8; gap pieces 6; audio seconds 37.7; seconds 3.49; with no piece from meeting 6
- Note: Code: main at 0fbe405 (0.2.17).
- Note: Other programs kept 2 to 3 cores busy (other sessions' tests).
- Note: The pieces transcribed after Stop are the last ~30 s of the meeting (not yet scored by the first speaker pass at Stop, as it reads 27-second pieces), pieces the second pass labelled differently, and on the 2-minute board room the ~35 s the worker had not reached.

### Speech to text beside the voiceprints (i4) and beside the speaker step too (i2), against 0.2.17: 01-teams-call, 02-board-room, busy PC

`2026-12-14-speech-to-text-beside-the-voiceprints-i4-and-beside-the-speaker-step-too-i2-against-0.2.17-01-teams-call-02-board-room-busy-pc` · 2026-12-14 · `speech-to-text-during-speaker-pass`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 01-teams-call: base {"median_clock_seconds": 7.0, "runs": [{"round": 1, "clock_seconds": 6.4, "stage_seconds": {"load": 0.2, "diarize": 3.4, "voiceprints": 1.2, "transcribe": 0.9, "total": 6.2}, "cores_busy_before": 6.0, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 7.6, "stage_seconds": {"load": 0.3, "diarize": 3.8, "voiceprints": 1.6, "transcribe": 1.1, "total": 7.5}, "cores_busy_before": 4.7, "word_errors": 13, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 7.2, "runs": [{"round": 1, "clock_seconds": 7.6, "stage_seconds": {"load": 0.3, "diarize": 4.4, "voiceprints": 1.9, "transcribe": 0.0, "total": 7.4}, "cores_busy_before": 4.0, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 6.8, "stage_seconds": {"load": 0.2, "diarize": 4.0, "voiceprints": 1.9, "transcribe": 0.0, "total": 6.7}, "cores_busy_before": 3.6, "word_errors": 13, "wrong_speaker_words": 0}]}; i2 {"median_clock_seconds": 6.8, "runs": [{"round": 1, "clock_seconds": 7.0, "stage_seconds": {"load": 0.2, "diarize": 4.3, "voiceprints": 1.6, "transcribe": 0.0, "total": 6.8}, "cores_busy_before": 1.9, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 6.5, "stage_seconds": {"load": 0.2, "diarize": 4.1, "voiceprints": 1.4, "transcribe": 0.0, "total": 6.4}, "cores_busy_before": 9.5, "word_errors": 13, "wrong_speaker_words": 0}]}
- 02-board-room: base {"median_clock_seconds": 13.2, "runs": [{"round": 1, "clock_seconds": 16.8, "stage_seconds": {"load": 0.3, "diarize": 6.9, "voiceprints": 3.7, "transcribe": 5.5, "total": 16.5}, "cores_busy_before": 11.7, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 9.7, "stage_seconds": {"load": 0.2, "diarize": 3.7, "voiceprints": 2.4, "transcribe": 3.3, "total": 9.5}, "cores_busy_before": 3.0, "word_errors": 12, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 10.2, "runs": [{"round": 1, "clock_seconds": 11.3, "stage_seconds": {"load": 0.2, "diarize": 5.8, "voiceprints": 3.9, "transcribe": 1.1, "total": 11.0}, "cores_busy_before": 9.8, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 9.0, "stage_seconds": {"load": 0.3, "diarize": 4.0, "voiceprints": 3.4, "transcribe": 1.1, "total": 8.9}, "cores_busy_before": 5.9, "word_errors": 12, "wrong_speaker_words": 0}]}; i2 {"median_clock_seconds": 9.5, "runs": [{"round": 1, "clock_seconds": 11.1, "stage_seconds": {"load": 0.2, "diarize": 6.8, "voiceprints": 3.7, "transcribe": 0.0, "total": 10.7}, "cores_busy_before": 5.4, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 7.9, "stage_seconds": {"load": 0.2, "diarize": 4.2, "voiceprints": 3.4, "transcribe": 0.0, "total": 7.8}, "cores_busy_before": 2.8, "word_errors": 12, "wrong_speaker_words": 0}]}
- same transcript: i2 01-teams-call round 1 identical, times included; i2 01-teams-call round 2 identical, times included; i2 02-board-room round 1 identical, times included; i2 02-board-room round 2 identical, times included; i4 01-teams-call round 1 identical, times included; i4 01-teams-call round 2 identical, times included; i4 02-board-room round 1 identical, times included; i4 02-board-room round 2 identical, times included
- Note: Code: local branches voiceprints-beside-speech-to-text (i4) and speech-to-text-during-speaker-pass (i2, which holds i4's change too), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Other sessions' tests and idea 1's hour playback kept 2 to 12 cores busy.

### Speech to text beside the voiceprints (i4) and beside the speaker step too (i2), against 0.2.17: 03-board-room-hour, busy PC

`2026-12-14-speech-to-text-beside-the-voiceprints-i4-and-beside-the-speaker-step-too-i2-against-0.2.17-03-board-room-hour-busy-pc` · 2026-12-14 · `speech-to-text-during-speaker-pass`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 03-board-room-hour: base {"median_clock_seconds": 69.7, "runs": [{"round": 1, "clock_seconds": 69.7, "stage_seconds": {"load": 8.7, "diarize": 43.1, "voiceprints": 5.0, "transcribe": 11.7, "total": 68.9}, "cores_busy_before": 4.8, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 69.4, "stage_seconds": {"load": 7.4, "diarize": 44.2, "voiceprints": 5.8, "transcribe": 10.9, "total": 68.6}, "cores_busy_before": 6.3, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 73.2, "stage_seconds": {"load": 7.8, "diarize": 45.9, "voiceprints": 6.6, "transcribe": 11.9, "total": 72.5}, "cores_busy_before": 6.1, "word_errors": 269, "wrong_speaker_words": 15}]}; i4 {"median_clock_seconds": 69.1, "runs": [{"round": 1, "clock_seconds": 69.1, "stage_seconds": {"load": 7.5, "diarize": 45.4, "voiceprints": 7.6, "transcribe": 7.2, "total": 68.1}, "cores_busy_before": 7.0, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 65.5, "stage_seconds": {"load": 6.3, "diarize": 43.3, "voiceprints": 7.8, "transcribe": 7.0, "total": 64.7}, "cores_busy_before": 3.7, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 93.8, "stage_seconds": {"load": 7.7, "diarize": 68.5, "voiceprints": 9.9, "transcribe": 6.4, "total": 93.0}, "cores_busy_before": 8.2, "word_errors": 269, "wrong_speaker_words": 15}]}; i2 {"median_clock_seconds": 70.0, "runs": [{"round": 1, "clock_seconds": 71.1, "stage_seconds": {"load": 7.0, "diarize": 52.5, "voiceprints": 8.9, "transcribe": 1.5, "total": 70.1}, "cores_busy_before": 3.6, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 70.0, "stage_seconds": {"load": 6.2, "diarize": 51.0, "voiceprints": 9.0, "transcribe": 2.6, "total": 69.1}, "cores_busy_before": 9.8, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 60.7, "stage_seconds": {"load": 7.3, "diarize": 43.5, "voiceprints": 7.6, "transcribe": 1.3, "total": 60.1}, "cores_busy_before": 2.7, "word_errors": 269, "wrong_speaker_words": 15}]}
- same transcript: i2 03-board-room-hour round 1 identical, times included; i2 03-board-room-hour round 2 identical, times included; i2 03-board-room-hour round 3 identical, times included; i4 03-board-room-hour round 1 identical, times included; i4 03-board-room-hour round 2 identical, times included; i4 03-board-room-hour round 3 identical, times included
- Note: Code: local branches voiceprints-beside-speech-to-text (i4) and speech-to-text-during-speaker-pass (i2, which holds i4's change too), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Other sessions' tests and idea 1's hour playback kept 3 to 10 cores busy.

### Speech to text beside the voiceprints (i4) and beside the speaker step too (i2), against 0.2.17: 03-board-room-hour, quieter PC

`2026-12-14-speech-to-text-beside-the-voiceprints-i4-and-beside-the-speaker-step-too-i2-against-0.2.17-03-board-room-hour-quieter-pc` · 2026-12-14 · `speech-to-text-during-speaker-pass`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 03-board-room-hour: base {"median_clock_seconds": 51.5, "runs": [{"round": 1, "clock_seconds": 50.9, "stage_seconds": {"load": 5.7, "diarize": 31.2, "voiceprints": 5.3, "transcribe": 8.0, "total": 50.4}, "cores_busy_before": 1.3, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 52.7, "stage_seconds": {"load": 6.2, "diarize": 31.7, "voiceprints": 5.7, "transcribe": 8.3, "total": 52.2}, "cores_busy_before": 2.2, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 51.5, "stage_seconds": {"load": 5.3, "diarize": 31.3, "voiceprints": 5.6, "transcribe": 8.4, "total": 50.8}, "cores_busy_before": 2.0, "word_errors": 269, "wrong_speaker_words": 15}]}; i4 {"median_clock_seconds": 47.4, "runs": [{"round": 1, "clock_seconds": 46.8, "stage_seconds": {"load": 5.7, "diarize": 30.9, "voiceprints": 6.2, "transcribe": 3.4, "total": 46.4}, "cores_busy_before": 0.7, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 47.9, "stage_seconds": {"load": 5.2, "diarize": 32.2, "voiceprints": 6.0, "transcribe": 3.8, "total": 47.5}, "cores_busy_before": 0.9, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 47.4, "stage_seconds": {"load": 5.9, "diarize": 30.5, "voiceprints": 6.4, "transcribe": 3.5, "total": 46.8}, "cores_busy_before": 1.6, "word_errors": 269, "wrong_speaker_words": 15}]}; i2 {"median_clock_seconds": 46.1, "runs": [{"round": 1, "clock_seconds": 46.1, "stage_seconds": {"load": 4.8, "diarize": 32.6, "voiceprints": 7.0, "transcribe": 1.0, "total": 45.6}, "cores_busy_before": 1.3, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 2, "clock_seconds": 51.7, "stage_seconds": {"load": 7.0, "diarize": 35.9, "voiceprints": 6.9, "transcribe": 1.0, "total": 51.1}, "cores_busy_before": 4.4, "word_errors": 269, "wrong_speaker_words": 15}, {"round": 3, "clock_seconds": 46.1, "stage_seconds": {"load": 5.0, "diarize": 32.9, "voiceprints": 6.6, "transcribe": 0.8, "total": 45.6}, "cores_busy_before": 2.9, "word_errors": 269, "wrong_speaker_words": 15}]}
- same transcript: i2 03-board-room-hour round 1 identical, times included; i2 03-board-room-hour round 2 identical, times included; i2 03-board-room-hour round 3 identical, times included; i4 03-board-room-hour round 1 identical, times included; i4 03-board-room-hour round 2 identical, times included; i4 03-board-room-hour round 3 identical, times included
- Note: Code: local branches voiceprints-beside-speech-to-text (i4) and speech-to-text-during-speaker-pass (i2, which holds i4's change too), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Run after idea 1's playback; other programs' load as shown per run.

### Second speaker pass from the memory part way through the meeting, offline: 02-board-room

`2026-12-14-second-speaker-pass-from-the-memory-part-way-through-the-meeting-offline-02-board-room` · 2026-12-14 · 02-board-room · `second-pass-during-meeting`

snap_exp.py runs the first speaker pass over the whole track once, keeping the memory after every piece. For each wait (`margin`) it finds the memory the live worker would have started the second pass from: once the first pass has met everyone it has heard and the wait has gone by, started again whenever someone new is met. It runs the second pass from it with the app's stopping rule, then the rest of the pipeline, and scores the transcript. `end` is the app as it is: the memory at the end of the meeting.

- by wait after the last new voice:

| margin | early second pass used | snapshot at seconds | met everyone at seconds | restarts | second pass seconds | speakers | word errors | wrong speaker words | speaker error percent |
|---|---|---|---|---|---|---|---|---|---|
|  | False |  | 53.5 | 0 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.27, "missed": 3.79, "false_alarm": 0.49, "confusion": 0.0}, "collar_0.25": {"der": 2.71, "missed": 2.71, "false_alarm": 0.0, "confusion": 0.0}}} |
| 0.0 | True | 54.4 | 53.5 | 1 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.45, "missed": 4.08, "false_alarm": 0.37, "confusion": 0.0}, "collar_0.25": {"der": 2.97, "missed": 2.97, "false_alarm": 0.0, "confusion": 0.0}}} |
| 30.0 | True | 108.8 | 53.5 | 0 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.29, "missed": 3.83, "false_alarm": 0.46, "confusion": 0.0}, "collar_0.25": {"der": 2.73, "missed": 2.73, "false_alarm": 0.0, "confusion": 0.0}}} |
| 60.0 | False |  | 53.5 | 0 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.27, "missed": 3.79, "false_alarm": 0.49, "confusion": 0.0}, "collar_0.25": {"der": 2.71, "missed": 2.71, "false_alarm": 0.0, "confusion": 0.0}}} |
| 120.0 | False |  | 53.5 | 0 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.27, "missed": 3.79, "false_alarm": 0.49, "confusion": 0.0}, "collar_0.25": {"der": 2.71, "missed": 2.71, "false_alarm": 0.0, "confusion": 0.0}}} |
| 300.0 | False |  | 53.5 | 0 | 108.8 | 5 | 12 | 0 | {"mic": {"no_collar": {"der": 4.27, "missed": 3.79, "false_alarm": 0.49, "confusion": 0.0}, "collar_0.25": {"der": 2.71, "missed": 2.71, "false_alarm": 0.0, "confusion": 0.0}}} |

- same transcript as end: wait 0 s same speakers and words; some times differ; wait 120 s identical, times included; wait 30 s same speakers and words; some times differ; wait 300 s identical, times included; wait 60 s identical, times included
- Note: Code: main at 0fbe405 (0.2.17); the speaker step is replaced by the script.
- Note: Chosen: no wait (0). Waits of 120 s and more changed more of the hour's transcript.

### Second speaker pass from the memory part way through the meeting, offline: 03-board-room-hour

`2026-12-14-second-speaker-pass-from-the-memory-part-way-through-the-meeting-offline-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `second-pass-during-meeting`

snap_exp.py runs the first speaker pass over the whole track once, keeping the memory after every piece. For each wait (`margin`) it finds the memory the live worker would have started the second pass from: once the first pass has met everyone it has heard and the wait has gone by, started again whenever someone new is met. It runs the second pass from it with the app's stopping rule, then the rest of the pipeline, and scores the transcript. `end` is the app as it is: the memory at the end of the meeting.

- by wait after the last new voice:

| margin | early second pass used | snapshot at seconds | met everyone at seconds | restarts | second pass seconds | speakers | word errors | wrong speaker words | speaker error percent |
|---|---|---|---|---|---|---|---|---|---|
|  | False |  | 1009.1 | 0 | 1088.0 | 5 | 269 | 15 | {"mic": {"no_collar": {"der": 9.56, "missed": 9.14, "false_alarm": 0.37, "confusion": 0.06}, "collar_0.25": {"der": 9.18, "missed": 9.0, "false_alarm": 0.12, "confusion": 0.06}}} |
| 0.0 | True | 1033.6 | 1009.1 | 4 | 1088.0 | 5 | 268 | 15 | {"mic": {"no_collar": {"der": 9.56, "missed": 9.14, "false_alarm": 0.37, "confusion": 0.06}, "collar_0.25": {"der": 9.18, "missed": 9.01, "false_alarm": 0.11, "confusion": 0.06}}} |
| 30.0 | True | 1060.8 | 1009.1 | 1 | 1088.0 | 5 | 268 | 15 | {"mic": {"no_collar": {"der": 9.58, "missed": 9.16, "false_alarm": 0.36, "confusion": 0.06}, "collar_0.25": {"der": 9.2, "missed": 9.02, "false_alarm": 0.11, "confusion": 0.06}}} |
| 60.0 | True | 1088.0 | 1009.1 | 1 | 1088.0 | 5 | 269 | 15 | {"mic": {"no_collar": {"der": 9.58, "missed": 9.16, "false_alarm": 0.36, "confusion": 0.06}, "collar_0.25": {"der": 9.2, "missed": 9.02, "false_alarm": 0.12, "confusion": 0.06}}} |
| 120.0 | True | 1142.4 | 1009.1 | 1 | 1088.0 | 5 | 269 | 16 | {"mic": {"no_collar": {"der": 9.64, "missed": 9.18, "false_alarm": 0.38, "confusion": 0.07}, "collar_0.25": {"der": 9.25, "missed": 9.04, "false_alarm": 0.13, "confusion": 0.08}}} |
| 300.0 | True | 1332.8 | 1009.1 | 1 | 1088.0 | 5 | 268 | 16 | {"mic": {"no_collar": {"der": 9.58, "missed": 9.14, "false_alarm": 0.38, "confusion": 0.07}, "collar_0.25": {"der": 9.19, "missed": 9.0, "false_alarm": 0.12, "confusion": 0.07}}} |

- same transcript as end: wait 0 s 2 of 571 turns differ; wait 120 s 480 of 571 turns differ; wait 30 s 2 of 571 turns differ; wait 300 s 559 of 571 turns differ; wait 60 s 1 of 571 turns differ
- Note: Code: main at 0fbe405 (0.2.17); the speaker step is replaced by the script.
- Note: Chosen: no wait (0). Waits of 120 s and more changed more of the hour's transcript.

### Speech to text beside the voiceprints (i4) and beside the speaker step too (i2), against 0.2.17: 01-teams-call, 02-board-room, quieter PC

`2026-12-14-speech-to-text-beside-the-voiceprints-i4-and-beside-the-speaker-step-too-i2-against-0.2.17-01-teams-call-02-board-room-quieter-pc` · 2026-12-14 · `speech-to-text-during-speaker-pass`

inproc_onnx.py (without --onnx) stands in for a live worker kept after Stop: the four models are loaded on the worker's 3 threads before the clock starts, the recording and the live work saved by that morning's playback on 0.2.17 (v-01, v-02, v-03) are copied, and the pipeline runs in the same program. abc.ps1 runs the code trees in rotating order each round; then each tree's transcript is compared with unchanged main's of the same round.

- 01-teams-call: base {"median_clock_seconds": 8.0, "runs": [{"round": 1, "clock_seconds": 7.7, "stage_seconds": {"load": 0.3, "diarize": 3.9, "voiceprints": 1.6, "transcribe": 1.0, "total": 7.5}, "cores_busy_before": 2.8, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 8.3, "stage_seconds": {"load": 0.2, "diarize": 3.7, "voiceprints": 1.8, "transcribe": 1.5, "total": 8.1}, "cores_busy_before": 1.2, "word_errors": 13, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 6.8, "runs": [{"round": 1, "clock_seconds": 6.8, "stage_seconds": {"load": 0.2, "diarize": 3.9, "voiceprints": 1.7, "transcribe": 0.0, "total": 6.7}, "cores_busy_before": 1.6, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 6.9, "stage_seconds": {"load": 0.2, "diarize": 4.3, "voiceprints": 1.7, "transcribe": 0.0, "total": 6.8}, "cores_busy_before": 2.5, "word_errors": 13, "wrong_speaker_words": 0}]}; i2 {"median_clock_seconds": 7.3, "runs": [{"round": 1, "clock_seconds": 7.8, "stage_seconds": {"load": 0.3, "diarize": 5.2, "voiceprints": 1.5, "transcribe": 0.0, "total": 7.6}, "cores_busy_before": 1.8, "word_errors": 13, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 6.8, "stage_seconds": {"load": 0.3, "diarize": 4.5, "voiceprints": 1.4, "transcribe": 0.0, "total": 6.6}, "cores_busy_before": 1.7, "word_errors": 13, "wrong_speaker_words": 0}]}
- 02-board-room: base {"median_clock_seconds": 10.4, "runs": [{"round": 1, "clock_seconds": 11.3, "stage_seconds": {"load": 0.2, "diarize": 4.2, "voiceprints": 2.6, "transcribe": 4.1, "total": 11.1}, "cores_busy_before": 3.2, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 9.4, "stage_seconds": {"load": 0.4, "diarize": 3.6, "voiceprints": 2.4, "transcribe": 3.0, "total": 9.3}, "cores_busy_before": 4.5, "word_errors": 12, "wrong_speaker_words": 0}]}; i4 {"median_clock_seconds": 8.5, "runs": [{"round": 1, "clock_seconds": 8.2, "stage_seconds": {"load": 0.2, "diarize": 3.3, "voiceprints": 3.3, "transcribe": 1.3, "total": 8.1}, "cores_busy_before": 2.0, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 8.8, "stage_seconds": {"load": 0.2, "diarize": 3.6, "voiceprints": 3.7, "transcribe": 1.1, "total": 8.6}, "cores_busy_before": 2.1, "word_errors": 12, "wrong_speaker_words": 0}]}; i2 {"median_clock_seconds": 8.1, "runs": [{"round": 1, "clock_seconds": 8.0, "stage_seconds": {"load": 0.2, "diarize": 4.1, "voiceprints": 3.5, "transcribe": 0.0, "total": 7.8}, "cores_busy_before": 2.0, "word_errors": 12, "wrong_speaker_words": 0}, {"round": 2, "clock_seconds": 8.2, "stage_seconds": {"load": 0.2, "diarize": 4.5, "voiceprints": 3.3, "transcribe": 0.0, "total": 8.0}, "cores_busy_before": 2.2, "word_errors": 12, "wrong_speaker_words": 0}]}
- same transcript: i2 01-teams-call round 1 identical, times included; i2 01-teams-call round 2 identical, times included; i2 02-board-room round 1 identical, times included; i2 02-board-room round 2 identical, times included; i4 01-teams-call round 1 identical, times included; i4 01-teams-call round 2 identical, times included; i4 02-board-room round 1 identical, times included; i4 02-board-room round 2 identical, times included
- Note: Code: local branches voiceprints-beside-speech-to-text (i4) and speech-to-text-during-speaker-pass (i2, which holds i4's change too), not committed. Unchanged main: 0fbe405 (0.2.17) for the in-process timings, 17d8cb6 (0.2.18, which changed only the app's windows and comments) for idea 1 and 5.
- Note: Run after idea 1's playback; other programs' load as shown per run.

### Second speaker pass during the meeting, first playback: stopped at 26 minutes

`2026-12-14-second-speaker-pass-during-the-meeting-first-playback-stopped-at-26-minutes` · 2026-12-14 · 03-board-room-hour · `second-pass-during-meeting`

play_keep.py on the first version of the change, watched through the worker's reports.

- second pass caught up at minutes: 2.7
- fifth voice met at minutes: 16.8
- second pass after that: 
- Note: The worker let go of the sound from the start of the meeting once its second pass had caught up (at 2 minutes 43 seconds, when three voices had been met). When the fifth voice was met at 17 minutes the pass could not start again, so all of it would have been left for after Stop. The playback was stopped and the sound is now kept from the start for up to 30 minutes, caught up or not (SECOND_PASS_KEEP_SECONDS).

### Second speaker pass from the memory part way through the meeting, offline: 01-teams-call

`2026-12-14-second-speaker-pass-from-the-memory-part-way-through-the-meeting-offline-01-teams-call` · 2026-12-14 · 01-teams-call · `second-pass-during-meeting`

snap_exp.py runs the first speaker pass over the whole track once, keeping the memory after every piece. For each wait (`margin`) it finds the memory the live worker would have started the second pass from: once the first pass has met everyone it has heard and the wait has gone by, started again whenever someone new is met. It runs the second pass from it with the app's stopping rule, then the rest of the pipeline, and scores the transcript. `end` is the app as it is: the memory at the end of the meeting.

- by wait after the last new voice:

| margin | early second pass used | snapshot at seconds | met everyone at seconds | restarts | second pass seconds | speakers | word errors | wrong speaker words | speaker error percent |
|---|---|---|---|---|---|---|---|---|---|
|  | False |  | 44.0 | 0 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.76, "missed": 1.11, "false_alarm": 0.65, "confusion": 0.0}, "collar_0.25": {"der": 0.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 0.0}}} |
| 0.0 | True | 54.4 | 44.0 | 1 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.83, "missed": 1.23, "false_alarm": 0.61, "confusion": 0.0}, "collar_0.25": {"der": 0.07, "missed": 0.07, "false_alarm": 0.0, "confusion": 0.0}}} |
| 30.0 | True | 81.6 | 44.0 | 0 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.76, "missed": 1.1, "false_alarm": 0.66, "confusion": 0.0}, "collar_0.25": {"der": 0.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 0.0}}} |
| 60.0 | True | 108.8 | 44.0 | 0 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.76, "missed": 1.1, "false_alarm": 0.66, "confusion": 0.0}, "collar_0.25": {"der": 0.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 0.0}}} |
| 120.0 | False |  | 44.0 | 0 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.76, "missed": 1.11, "false_alarm": 0.65, "confusion": 0.0}, "collar_0.25": {"der": 0.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 0.0}}} |
| 300.0 | False |  | 44.0 | 0 | 108.8 | 3 | 13 | 0 | {"system": {"no_collar": {"der": 1.76, "missed": 1.11, "false_alarm": 0.65, "confusion": 0.0}, "collar_0.25": {"der": 0.0, "missed": 0.0, "false_alarm": 0.0, "confusion": 0.0}}} |

- same transcript as end: wait 0 s identical, times included; wait 120 s identical, times included; wait 30 s same speakers and words; some times differ; wait 300 s identical, times included; wait 60 s identical, times included
- Note: Code: main at 0fbe405 (0.2.17); the speaker step is replaced by the script.
- Note: Chosen: no wait (0). Waits of 120 s and more changed more of the hour's transcript.

### Second speaker pass during the meeting, live worker kept after Stop: 03-board-room-hour

`2026-12-14-second-speaker-pass-during-the-meeting-live-worker-kept-after-stop-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `second-pass-during-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 3648.9
- played at speed: 1.0
- stop to done seconds kept worker: 19.81
- start to exit seconds new program: 62.7
- seconds saved: 42.9
- stage seconds kept worker: load 7.5; diarize 0.8; voiceprints 4.7; transcribe 5.1; total 18.5
- stage seconds new program: load 5.6; diarize 36.7; voiceprints 4.2; transcribe 13.8; total 60.6
- worker gone seconds after done: 2.25
- worker exit code: 0
- worker share of one core during meeting: 0.987
- worker peak memory gb: 4.01
- sound dropped: False
- cores busy with other programs at stop: 10.0
- worker report at stop: stage stopped; mic {"speech_found": 3643.0, "speakers_scored": 3644.8, "second_pass": 1088.0, "second_pass_done": true, "transcribed": 3782.5, "pieces": 1082, "voiceprints": 1113}; system {"speech_found": 3646.3, "speakers_scored": 0.0, "second_pass": null, "second_pass_done": false, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 268
- word errors new program: 268
- wrong speaker words kept worker: 15
- wrong speaker words new program: 15
- same transcript: turns [571, 571]; words [8782, 8782]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed.
- Note: Processor cores busy with other programs: 3.0 before the recording, 4.1 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.17 that morning: 49.2 s after Stop (stages: load 4.6, speakers 29.7, voiceprints 5.4, speech to text 8.4).
- Note: The second pass caught up at 2 min 43 s, started again when the fifth voice was met at 17 min and caught up again by 19 min, stopping at 18 min 8 s as the pass after Stop does. After Stop the speaker step took 0.8 s.
- Note: Other sessions' tests ran throughout: about 10 cores busy at Stop, which is why reading the sound took 7.5 s. The worker's processor time, logged each minute: 14:57:39 366.1 s, 15:07:40 928.9 s, 15:17:40 1933 s, 15:27:41 2555.7 s, 15:37:41 3040.2 s, 15:47:41 3440.3 s.
- Note: Memory: the sound kept from the start for the second pass is up to 30 minutes, about 115 MB; the peak was 4.1 GB.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Second speaker pass during the meeting, live worker kept after Stop: 02-board-room

`2026-12-14-second-speaker-pass-during-the-meeting-live-worker-kept-after-stop-02-board-room` · 2026-12-14 · 02-board-room · `second-pass-during-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- stop to done seconds kept worker: 7.96
- start to exit seconds new program: 18.0
- seconds saved: 10.0
- stage seconds kept worker: load 0.2; diarize 1.1; voiceprints 2.6; transcribe 3.8; total 7.7
- stage seconds new program: load 0.2; diarize 8.0; voiceprints 2.1; transcribe 6.5; total 16.8
- worker gone seconds after done: 0.98
- worker exit code: 0
- worker share of one core during meeting: 0.755
- worker peak memory gb: 3.42
- sound dropped: False
- cores busy with other programs at stop: 3.4
- worker report at stop: stage stopped; mic {"speech_found": 107.5, "speakers_scored": 108.8, "second_pass": 81.6, "second_pass_done": false, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speech_found": 111.6, "speakers_scored": 0.0, "second_pass": null, "second_pass_done": false, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 12
- word errors new program: 12
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [27, 27]; words [311, 311]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed.
- Note: Processor cores busy with other programs: 3.5 before the recording, 0.6 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.17 that morning: 10.4 s after Stop. Here the second pass had reached 81.6 s of 108.8 at Stop; it could go no further during the meeting, as the first pass had not scored the end yet.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Second speaker pass during the meeting, live worker kept after Stop: 01-teams-call

`2026-12-14-second-speaker-pass-during-the-meeting-live-worker-kept-after-stop-01-teams-call` · 2026-12-14 · 01-teams-call · `second-pass-during-meeting`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- stop to done seconds kept worker: 4.0
- start to exit seconds new program: 14.7
- seconds saved: 10.7
- stage seconds kept worker: load 0.2; diarize 0.6; voiceprints 1.5; transcribe 0.8; total 3.8
- stage seconds new program: load 0.2; diarize 7.7; voiceprints 1.2; transcribe 3.7; total 13.3
- worker gone seconds after done: 1.0
- worker exit code: 0
- worker share of one core during meeting: 0.907
- worker peak memory gb: 3.62
- sound dropped: False
- cores busy with other programs at stop: 3.1
- worker report at stop: stage waiting; mic {"transcribed": 119.0, "words": 122}; system {"speech_found": 123.2, "speakers_scored": 108.8, "second_pass": 108.8, "second_pass_done": true, "transcribed": 103.3, "pieces": 30, "voiceprints": 22}
- word errors kept worker: 13
- word errors new program: 13
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [32, 32]; words [320, 320]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed.
- Note: Processor cores busy with other programs: 0.7 before the recording, 0.7 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: Baseline, 0.2.17 that morning: 5.6 s after Stop. The second pass had caught up at Stop.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Draft transcript at Stop, live worker kept after Stop: 01-teams-call

`2026-12-14-draft-transcript-at-stop-live-worker-kept-after-stop-01-teams-call` · 2026-12-14 · 01-teams-call · `draft-transcript-at-stop`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 123.2
- played at speed: 1.0
- stop to done seconds kept worker: 10.68
- start to exit seconds new program: 27.9
- seconds saved: 17.2
- stage seconds kept worker: load 0.3; diarize 6.7; voiceprints 1.6; transcribe 1.1; total 10.4
- stage seconds new program: load 0.2; diarize 14.3; voiceprints 1.8; transcribe 9.0; total 25.8
- worker gone seconds after done: 1.14
- worker exit code: 0
- worker share of one core during meeting: 0.79
- worker peak memory gb: 3.62
- sound dropped: False
- cores busy with other programs at stop: 9.5
- worker report at stop: stage waiting; mic {"transcribed": 119.0, "words": 122}; system {"speech_found": 118.7, "speakers_scored": 108.8, "transcribed": 103.3, "pieces": 30, "voiceprints": 14}
- word errors kept worker: 13
- word errors new program: 13
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [32, 32]; words [320, 320]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed.
- Note: Processor cores busy with other programs: 2.6 before the recording, 3.8 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Draft transcript at Stop, live worker kept after Stop: 02-board-room

`2026-12-14-draft-transcript-at-stop-live-worker-kept-after-stop-02-board-room` · 2026-12-14 · 02-board-room · `draft-transcript-at-stop`

play_keep.py feeds the two tracks to app.pipeline.live through the app's LiveFeed at meeting speed, tells the worker the recording has stopped, asks it to finish the meeting and times Stop to its 'done'. It then copies the recording and the live work that worker saved to a clean folder, runs `python -m app.pipeline` on it (the same new code, started fresh), and compares the two transcripts.

- recording seconds: 112.1
- played at speed: 1.0
- stop to done seconds kept worker: 12.25
- start to exit seconds new program: 30.3
- seconds saved: 18.1
- stage seconds kept worker: load 0.2; diarize 3.8; voiceprints 2.7; transcribe 4.7; total 11.4
- stage seconds new program: load 0.2; diarize 13.4; voiceprints 2.4; transcribe 12.0; total 28.0
- worker gone seconds after done: 1.47
- worker exit code: 0
- worker share of one core during meeting: 0.69
- worker peak memory gb: 3.42
- sound dropped: False
- cores busy with other programs at stop: 9.3
- worker report at stop: stage stopped; mic {"speech_found": 107.8, "speakers_scored": 108.8, "transcribed": 78.1, "pieces": 32, "voiceprints": 20}; system {"speech_found": 107.0, "speakers_scored": 0.0, "transcribed": 0.0, "pieces": 0, "voiceprints": 0}
- word errors kept worker: 12
- word errors new program: 12
- wrong speaker words kept worker: 0
- wrong speaker words new program: 0
- same transcript: turns [27, 27]; words [311, 311]; same speakers and text True; same with times True; turns that differ 0; same diarization True
- Note: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed.
- Note: Processor cores busy with other programs: 3.8 before the recording, 7.5 before the new program's run.
- Note: transformers 5.27.0, PyTorch on the processor.
- Note: The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside.
- Note: cores_busy_with_other_programs_at_stop is every program on the PC over the second before Stop, the worker itself included (it is still working through the last of the recording then); the figure before the recording is the one that shows what else was running.

### Draft transcript at Stop against the final one: 01-teams-call

`2026-12-14-draft-transcript-at-stop-against-the-final-one-01-teams-call` · 2026-12-14 · 01-teams-call · `draft-transcript-at-stop`

draft_check.py: a word of the final transcript is in the draft when a draft line on the same track, within half a second, holds the same word; each draft speaker is taken to be the final speaker most of its words belong to. From the playback above.

- meeting: 01-teams-call
- draft written seconds after stop: 0.02
- draft lines: 29
- draft words: 312
- draft reaches seconds: 118.0
- final words: 320
- final words in draft: 312
- final words in draft percent: 97.5
- same speaker percent of those: 99.0
- draft speakers: 4
- final speakers: 4
- making the draft seconds: [0.017, 18, "own-laptop"]
- Note: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed.

### Draft transcript at Stop against the final one: 02-board-room

`2026-12-14-draft-transcript-at-stop-against-the-final-one-02-board-room` · 2026-12-14 · 02-board-room · `draft-transcript-at-stop`

draft_check.py: a word of the final transcript is in the draft when a draft line on the same track, within half a second, holds the same word; each draft speaker is taken to be the final speaker most of its words belong to. From the playback above.

- meeting: 02-board-room
- draft written seconds after stop: 0.61
- draft lines: 19
- draft words: 223
- draft reaches seconds: 76.2
- final words: 311
- final words in draft: 224
- final words in draft percent: 72.0
- same speaker percent of those: 99.1
- draft speakers: 5
- final speakers: 5
- making the draft seconds: [0.013, 19, "board-room"]
- Note: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed.

### Draft transcript at Stop against the final one: 03-board-room-hour

`2026-12-14-draft-transcript-at-stop-against-the-final-one-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `draft-transcript-at-stop`

draft_check.py: a word of the final transcript is in the draft when a draft line on the same track, within half a second, holds the same word; each draft speaker is taken to be the final speaker most of its words belong to. The hour's draft was made from the live work that morning's 0.2.17 playback saved at Stop (the same work the worker has at Stop), with the new code (draft_hour.py), so there is no time after Stop for it.

- meeting: 03-board-room-hour
- draft written seconds after stop: 
- draft lines: 559
- draft words: 8735
- draft reaches seconds: 3620.5
- final words: 8781
- final words in draft: 8733
- final words in draft percent: 99.5
- same speaker percent of those: 97.4
- draft speakers: 5
- final speakers: 5
- making the draft seconds: [0.248, 559, "board-room"]
- Note: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed.

### The four speed changes together, worker kept: 03-board-room-hour

`2026-12-14-the-four-speed-changes-together-worker-kept-03-board-room-hour` · 2026-12-14 · 03-board-room-hour · `speech-to-text-during-speaker-pass`

inproc_onnx.py on the live work saved by the playback of the second pass during the meeting (its second pass caught up during the meeting), two rounds in alternating order. A stand-in for the kept worker: the models loaded on the worker's 3 threads before the clock starts.

- main with pull requests 74, 75 and 79:

| round | clock seconds | stage seconds | cores busy before | word errors | wrong speaker words |
|---|---|---|---|---|---|
| 1 | 15.1 | {"load": 2.0, "diarize": 1.0, "voiceprints": 4.8, "transcribe": 6.4, "total": 14.5} | 4.8 | 268 | 15 |
| 2 | 12.3 | {"load": 1.8, "diarize": 0.7, "voiceprints": 4.6, "transcribe": 4.2, "total": 11.7} | 4.9 | 268 | 15 |

- the same with pull request 78 too:

| round | clock seconds | stage seconds | cores busy before | word errors | wrong speaker words |
|---|---|---|---|---|---|
| 1 | 12.2 | {"load": 2.1, "diarize": 1.2, "voiceprints": 6.9, "transcribe": 1.0, "total": 11.6} | 4.8 | 268 | 15 |
| 2 | 14.9 | {"load": 2.1, "diarize": 1.2, "voiceprints": 9.1, "transcribe": 0.9, "total": 13.6} | 4.6 | 268 | 15 |

- same transcript: identical, times included (round 1)
- Note: Code: main at 3db30be (pull requests 74, 75 and 79 merged) against pull request 78 rebased onto it (8b1f80a).
- Note: About 5 cores were busy with other work before each run.
- Note: Against 0.2.17's 49 to 52 s on the same PC that day. Pull request 78 made no clear difference at this load.

### Cutting one-speaker tracks sooner, for quicker live notes: accuracy

`2026-12-14-cutting-one-speaker-tracks-sooner-for-quicker-live-notes-accuracy` · 2026-12-14 · 01-teams-call, 02-board-room, 03-board-room-hour · `sooner-live-notes`

acc_cuts.py transcribes each recording's whole microphone track with pieces.PauseCutTranscript (Parakeet v2, the speech detector), looking for a cut every 30 s (the app), 10 s or 5 s, and scores the words against the reference turns of that track with scripts/score.py. The cuts depend only on the sound, so this is the transcript the app would make, live or not.

- cut lengths:

| recording | audio seconds | check seconds | pieces | piece seconds median | piece seconds max | word error percent | errors | reference words | substitutions | deletions | insertions | seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call | 123.2 | 30.0 | 5 | 26.2 | 37.1 | 7.87 | 10 | 127 | 8 | 1 | 1 | 10.2 |
| 01-teams-call | 123.2 | 10.0 | 10 | 9.8 | 22.4 | 7.87 | 10 | 127 | 8 | 0 | 2 | 7.6 |
| 01-teams-call | 123.2 | 5.0 | 12 | 7.0 | 14.0 | 7.87 | 10 | 127 | 8 | 1 | 1 | 7.6 |
| 02-board-room | 112.1 | 30.0 | 3 | 27.2 | 58.2 | 9.15 | 29 | 317 | 9 | 19 | 1 | 18.3 |
| 02-board-room | 112.1 | 10.0 | 5 | 13.9 | 58.2 | 9.15 | 29 | 317 | 9 | 19 | 1 | 19.2 |
| 02-board-room | 112.1 | 5.0 | 6 | 13.6 | 58.2 | 9.15 | 29 | 317 | 9 | 19 | 1 | 18.5 |
| 03-board-room-hour | 3648.9 | 30.0 | 122 | 29.6 | 44.6 | 4.23 | 378 | 8932 | 189 | 148 | 41 | 544.3 |
| 03-board-room-hour | 3648.9 | 10.0 | 304 | 11.5 | 27.2 | 4.18 | 373 | 8932 | 183 | 148 | 42 | 499.5 |
| 03-board-room-hour | 3648.9 | 5.0 | 400 | 7.7 | 28.4 | 4.18 | 373 | 8932 | 180 | 153 | 40 | 581.3 |

- Note: The board-room microphone tracks hold several people; only the words are scored. The cut length matters in the app only for tracks known to hold one person, such as the owner's own microphone on a Teams call.
- Note: Seconds are not comparable: the full unit test suite and other sessions' tests (about 5 cores) ran alongside.

### Cutting sooner and saving more often, for quicker live notes: delay

`2026-12-14-cutting-sooner-and-saving-more-often-for-quicker-live-notes-delay` · 2026-12-14 · 01-teams-call, 02-board-room · `sooner-live-notes`

lag_play.py plays each recording into the live worker in real time through the app's LiveFeed, 0.1 s at a time, once with the app's timings (a cut looked for every 30 s, work and draft saved every 15 s) and once with 5 s and 5 s (trial_worker.py). Twice a second it reads live/draft.json as the recording screen does: 'behind' is the recording's length so far less the end of the draft's last words. At the end the worker finishes the meeting and the transcript is scored.

- playbacks:

| recording | timings | cores busy before | first words shown at s | behind median s | behind p90 s | behind max s | new words shown after median s | worker cores | worker peak mb | stop to done s | word errors percent | wrong speaker percent |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call | app (30 s, 15 s) | 1.3 | 44.5 | 31.3 | 39.8 | 44.3 | 30.3 | 1.102 | 3709 | 4.47 | 3.95 | 0.0 |
| 01-teams-call | B (5 s, 5 s) | 1.4 | 23.5 | 13.4 | 20.8 | 26.2 | 14.1 | 1.065 | 3650 | 3.37 | 3.95 | 0.0 |
| 02-board-room | app (30 s, 15 s) | 2.9 | 43.5 | 29.3 | 42.3 | 48.8 | 31.7 | 0.775 | 3506 | 8.38 | 3.79 | 0.0 |
| 02-board-room | B (5 s, 5 s) | 1.3 | 38.5 | 25.2 | 35.1 | 38.8 | 27.1 | 0.758 | 3510 | 8.37 | 3.79 | 0.0 |

- Note: Code: main at 719ecf3 (0.2.27) with the trial timings set from outside; the app itself is unchanged.
- Note: About 1.3 to 2.9 cores were busy with other programs before each playback.

### Speaker prints and speech-to-text pieces several at once after Stop

`2026-12-14-speaker-prints-and-speech-to-text-pieces-several-at-once-after-stop` · 2026-12-14 · 03-board-room-hour, 02-board-room, 01-teams-call · `prints-and-speech-pieces-at-once`

scripts/profile_kept.py (models loaded as the kept live worker has them, on the live work saved by a playback of each recording), main and the change in turns, 3 rounds, quiet PC (under 0.5 core busy before each run); fresh_run.py for a new program without loaded models, 2 rounds. Transcripts compared turn by turn with times, diarization and embeddings.npz.

- 01 main median s: 3.0
- 01 main runs s: [3.0, 3.0, 3.1]
- 01 change median s: 2.9
- 01 change runs s: [2.8, 2.9, 3.0]
- 02 main median s: 6.9
- 02 main runs s: [6.9, 6.9, 7.3]
- 02 change median s: 5.4
- 02 change runs s: [5.2, 5.4, 5.8]
- hour main median s: 9.2
- hour main runs s: [10.5, 9.2, 9.2]
- hour change median s: 8.2
- hour change runs s: [8.4, 8.2, 8.2]
- transcripts identical: True
- fresh 02 main median s: 18.55
- fresh 02 change median s: 17.1
- fresh 01 main median s: 15.45
- fresh 01 change median s: 15.4
- microbench 5 prints s: one by one 3.3; five at once 1.55
- microbench 11 tail pieces s: one by one 3.3; three at once 1.93
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Interval lookups in the segment steps

`2026-12-14-interval-lookups-in-the-segment-steps` · 2026-12-14 · 03-board-room-hour, 02-board-room, 01-teams-call · `interval-lookups`

steps_bench.py: each step on the hour's real segments (1253 segments, 1234 speech intervals, 571 turns), best of 5, outputs compared. scripts/profile_kept.py (kept-worker stand-in on saved live work), main (with pull request 91) and the change in turns, 3 rounds; transcripts compared with times, diarization and embeddings.npz.

- 01 main median s: 3.3
- 01 main runs s: [3.2, 3.4, 3.3]
- 01 change median s: 3.0
- 01 change runs s: [3.1, 3.0, 2.9]
- 02 main median s: 5.7
- 02 main runs s: [6.0, 5.5, 5.7]
- 02 change median s: 5.9
- 02 change runs s: [5.9, 5.4, 6.8]
- hour main median s: 9.6
- hour main runs s: [10.9, 8.4, 9.6]
- hour change median s: 8.7
- hour change runs s: [8.7, 7.7, 9.1]
- transcripts identical: True
- steps on hour s: main {"spoken_segments": 0.567, "speaker_stretches": 0.105, "clean_intervals_all_speakers": 0.034, "flag_turns": 0.102}; change {"spoken_segments": 0.002, "speaker_stretches": 0.003, "clean_intervals_all_speakers": 0.002, "flag_turns": 0.002}; outputs identical True
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.
- Note: 02-board-room: within noise (one 6.8 s run of the change).

### Processing server image (0.2.30) under Docker Desktop on the build PC, 2-minute Teams call, sent with the laptop's client (app.remote.RemoteRun) over HTTPS

`2026-12-14-processing-server-image-0.2.30-under-docker-desktop-on-the-build-pc-2-minute-teams-call-sent-with-the-laptop-s-client-app.remote.remoterun-over-https` · 2026-12-14 · 01-teams-call · `server-image-docker-desktop`

docker run of afterword-server:0.2.30 with all 12 threads; models in a Docker volume except the bind-mount run; seconds from sending to the transcript unpacked on the laptop; compared with python -m app.pipeline on the same copy directly on Windows

- server seconds bind mount models: 199.6
- server seconds volume runs: 142.1, 80.0, 67.6, 113.8
- local seconds runs: 50.6, 45.1
- send and start seconds: 13
- transcript identical to local: True
- image gb: 10.7
- models gb: 6.3
- Note: First volume run read the models from disk; the 113.8 s run had a network watcher polling beside it.
- Note: The first build's ONNX Runtime (Linux 1.32) connected to Microsoft addresses on model load; with ORT_DISABLE_TELEMETRY=1 a whole job made no outbound connection.

### Cutting sooner and saving more often, for quicker live notes: delay over 30 minutes

`2026-12-14-cutting-sooner-and-saving-more-often-for-quicker-live-notes-delay-over-30-minutes` · 2026-12-14 · 03-board-room-hour (first 30 min) · `sooner-live-notes`

As the delay test of 14 Dec, on a longer meeting: lag_play.py plays the first 30 minutes of the hour-long board room (cut in a pause at 1,802 s by make_part.py, its reference cut to match) into the live worker in real time, once with the app's timings (30 s, 15 s) and once with B (5 s, 5 s). It checks whether saving every 5 s costs more as the meeting grows.

- playbacks:

| recording | timings | cores busy before | first words shown at s | behind median s | behind p90 s | behind max s | new words shown after median s | worker cores | worker peak mb | stop to done s | word errors percent | wrong speaker percent |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 03-board-room-30min (first 1,802 s of 03-board-room-hour) | app (30 s, 15 s) | 7.9 | 32.5 | 39.1 | 56.8 | 161.7 | 34.9 | 1.149 | 3969 | 13.61 | 2.55 | 0.34 |
| 03-board-room-30min (first 1,802 s of 03-board-room-hour) | B (5 s, 5 s) | 5.6 | 38.5 | 33.9 | 45.7 | 62.8 | 30.1 | 1.145 | 3950 | 8.26 | 2.55 | 0.34 |

- Note: Code: main at 53d03de (0.2.29, with PR #91) and the trial timings set from outside; the app itself unchanged.
- Note: Other programs kept 7.9 cores busy before the first playback and 5.6 before the second, so the processor was shared in both.

### The live worker's copy of each track instead of reading the files after Stop

`2026-12-14-the-live-worker-s-copy-of-each-track-instead-of-reading-the-files-after-stop` · 2026-12-14 · 03-board-room-hour, 02-board-room, 01-teams-call · `track-copy-from-worker`

scripts/profile_kept.py with the work copies rewritten as 24-bit FLAC (as the app records; the same values) and the copy made from the file's samples in 0.1 s blocks before Stop; main and the change in turns, 4 rounds, daytime load. play_rec.py: 01 and 02 recorded again through the app's TrackWriter at meeting speed with the live worker tapped (floats off the 24-bit steps), finished by the worker, compared with a new program reading the files.

- 01 main median s: 3.65
- 01 main runs s: [3.1, 3.8, 4.0, 3.5]
- 01 change median s: 3.95
- 01 change runs s: [3.1, 4.0, 5.3, 3.9]
- 02 main median s: 6.45
- 02 main runs s: [6.3, 6.6, 8.7, 6.3]
- 02 change median s: 6.25
- 02 change runs s: [6.0, 6.3, 6.4, 6.2]
- hour main median s: 10.3
- hour main runs s: [12.4, 10.5, 10.1, 9.7]
- hour change median s: 7.3
- hour change runs s: [7.1, 7.2, 9.2, 7.4]
- transcripts identical: True
- end to end: 01-teams-call {"copy_used_for": ["mic", "system"], "same_as_fresh_program_reading_files": {"text": true, "times": true, "diarization": true}, "stop_to_done_s": 4.79}; 02-board-room {"copy_used_for": ["mic", "system"], "same_as_fresh_program_reading_files": {"text": true, "times": true, "diarization": true}, "stop_to_done_s": 7.17}
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.
- Note: Short recordings: within noise (their files take 0.1 s to read).

### Opening a long transcript: row heights fitted once, cell sizes remembered

`2026-12-14-opening-a-long-transcript-row-heights-fitted-once-cell-sizes-remembered` · 2026-12-14 · the user's own meetings (a copy of the app's data, no sound) · `transcript-open-speed`

ui_timings.py: open each of the 4 largest transcripts 3 times after the People page, waiting for the paint; main and the change in turns, twice each. layout_dump.py compares every row height and column width at three window widths.

- hour transcript 1222KB 533 lines: main first open s [1.227, 1.219]; change first open s [0.872, 0.763]; main repeat open s [0.72, 0.69, 0.695, 0.744]; change repeat open s [0.609, 0.464, 0.452, 0.452]
- small transcripts 48 82KB: slightly faster or the same (0.05-0.14 s)
- full row passes first open: main 3; change 2
- full row passes repeat open: main 1; change 1
- layout identical: all 2073 row heights, column widths and hidden columns of 4 transcripts at 3 window widths
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Opening a long transcript: each line's wrapped height remembered

`2026-12-15-opening-a-long-transcript-each-line-s-wrapped-height-remembered` · 2026-12-15 · the user's own meetings (a copy of the app's data, no sound) · `transcript-open-speed`

ui_timings.py: open each of the 4 largest transcripts 3 times after the People page, waiting for the paint; main (with pull request 101) and the change in turns, three times each. layout_dump.py compares every row height and column width at three window widths.

- hour transcript 1222KB 533 lines: main first open s [0.865, 1.024, 0.929]; change first open s [0.82, 0.812, 0.859]; main repeat open s [0.559, 0.627, 0.684, 0.613, 0.496, 0.526]; change repeat open s [0.427, 0.398, 0.42, 0.425, 0.466, 0.594]
- main includes: PR 101
- layout identical: all 2073 row heights, column widths and hidden columns of 4 transcripts at 3 window widths
- note: a 30-minute playback was running at the same time; main and the change in turns
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Speaker voiceprints made by the live worker during the meeting

`2026-12-15-speaker-voiceprints-made-by-the-live-worker-during-the-meeting` · 2026-12-15 · 04-board-room-30min (first 30 minutes of 03-board-room-hour), 02-board-room, 01-teams-call · `prints-during-meeting`

play_rec.py: the 30-minute meeting recorded through the app's TrackWriter at meeting speed into the worker, finished by it and compared with a new program reading the files. profile_kept.py stand-in (CONVERT24, TRY_RECORDED, TRY_MADE_PRINTS), main and the change in turns, 3 rounds.

- wait after stop s: 30min board room {"main": [5.5, 6.5, 6.9], "change": [4.1, 7.5, 5.1], "main_median": 6.5, "change_median": 5.1, "prints_reused": "5 of 5"}; teams call {"main": [3.4, 3.5, 3.5], "change": [2.4, 2.6, 2.2], "main_median": 3.5, "change_median": 2.4, "prints_reused": "2 of 3 (system track)"}; 2min board room {"main": [5.6, 8.5, 7.1], "change": [5.8, 9.4, 6.5], "prints_reused": "0 of 5 (within noise)"}
- transcripts identical: True
- playback 30min: prints reused 4 of 5; same as fresh program reading files {"text": true, "times": true, "diarization": true, "voiceprints": true}; stop to done s 4.97
- note: profile_kept stand-in with the worker prints made as the worker makes them, from its view at Stop; full test suites were running at the same time in rounds 2-3
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Tail.append cost

`2026-12-15-tail.append-cost` · 2026-12-15

A script timed the live worker's Tail (live.py) with half an hour (28.8 million samples at 16 kHz) already kept: 200 appends of 800-sample blocks (50 ms, as computer sound arrives), reading samples after each as the worker does, for the old append that joined every kept sample into a new array and the new buffer that doubles when full. Also from empty: 300 s of blocks with each, and 1800 s with the new one.

- old ms per block: 32.96
- new ms per block: 0.0023
- old fill 300s seconds: 17.7
- new fill 300s seconds: 0.026
- new fill 1800s seconds: 0.125
- Note: The old append copied everything kept for every block: 33 ms a block at 30 minutes, growing with the meeting, so filling 5 minutes took 17.7 s. The new one costs the block alone (2 microseconds); half an hour of blocks takes 0.13 s. Same samples either way (test_live.py).

### Owner's voiceprint made as soon as their words are known

`2026-12-15-owner-s-voiceprint-made-as-soon-as-their-words-are-known` · 2026-12-15 · 01-teams-call · `owner-print-early`

profile_kept.py stand-in (CONVERT24, TRY_RECORDED, TRY_MADE_PRINTS), main and the change in turns, 4 rounds, started once the PC was under 50% busy.

- teams call: main [2.1, 2.6, 2.5, 3.3]; change [2.0, 2.1, 2.2, 2.5]; main median 2.55; change median 2.15
- transcripts identical: True
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Segments checked against the speakers several at once

`2026-12-15-segments-checked-against-the-speakers-several-at-once` · 2026-12-15 · 04-board-room-30min · `segment-checks-at-once`

profile_kept.py stand-in (CONVERT24, TRY_RECORDED, TRY_MADE_PRINTS), main and the change in turns, 4 rounds, started once the PC was under 50% busy.

- 30min board room: main [7.0, 6.7, 5.5, 6.1]; change [5.4, 15.6, 6.0, 5.3]; main median 6.4; change median 5.7; note one change run hit a load spike
- transcripts identical: True
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### AI word check and summary: one after the other or at once

`2026-12-15-ai-word-check-and-summary-one-after-the-other-or-at-once` · 2026-12-15 · 04-board-room-30min (synthetic test meeting) · `ai-check-and-summary-at-once`

ai_timing.py with the user's own settings (a copy): app.corrections.check and app.summary.summarise as the app calls them, timed apart, one after the other and on two threads at once; 2 rounds.

- service: openai
- model: gpt-6.1-terra
- meeting: 04-board-room-30min (synthetic), 261 lines, 29468 characters
- rounds:

| check s | suggestions | summary s | one after the other s | both at once s |
|---|---|---|---|---|
| 34.69 | 29 | 24.18 | 58.87 | 35.23 |
| 39.91 | 31 | 27.51 | 67.42 | 44.12 |

- Note: Sent the synthetic test transcript to the AI service the user chose; the time is mostly the service's.

### Speaker prints several at once, alone (tried and folded into a larger change)

`2026-12-15-speaker-prints-several-at-once-alone-tried-and-folded-into-a-larger-change` · 2026-12-15 · 03-board-room-hour

profile_kept.py stand-in, main and the change in turns.

- hour main s: 9.6
- hour change s: 9.5
- five prints microbench s: one by one 3.3; five at once 1.55
- Note: Not kept on its own: the voiceprints finished sooner but speech to text of the meeting's last 30 s, running beside them, then finished later; together with pieces several at once it became pull request 91.
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Faster lookups of words found during the meeting (ClipCache.find)

`2026-12-15-faster-lookups-of-words-found-during-the-meeting-clipcache.find` · 2026-12-15 · 03-board-room-hour

find_bench.py: every stretch and gap of the hour looked up in the 1082 pieces the live worker transcribed.

- lookups: 1093
- pieces: 1082
- hits: 1077
- all lookups s: 0.041
- loading the pieces s: 0.027
- Note: Rejected before building: 0.04 s in all, too little to gain.
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Importing the large non-Qt libraries before PySide6

`2026-12-15-importing-the-large-non-qt-libraries-before-pyside6` · 2026-12-15

import_order.py: `import app.main` in fresh programs, 7 rounds each, as it is and with numpy, soundfile, sounddevice, soxr, rapidfuzz, urllib and others imported first.

- as is median s: 0.74
- others first median s: 0.82
- modules PySide checks on import: 269
- Note: Rejected: no gain. PySide6 reads each later-imported module's source to see whether it uses PySide (2.7 s under cProfile), but without the profiler the whole import takes 0.74 s.
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### The app's processor use while it sits open

`2026-12-15-the-app-s-processor-use-while-it-sits-open` · 2026-12-15

idle_cpu.py and idle_profile.py: the window open on a copy of the user's data for a minute, on the meetings page and on the record page.

- meetings page cpu s per minute: [1.53, 0.47]
- record page cpu s per minute: 0.3
- python part s per 30s: 0.12
- Note: Not worth changing: under 1 % of one core. The Python part is mostly the Teams check, about nine times a second (a setting and two registry reads).
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Fitting a transcript's rows only once the page is shown

`2026-12-15-fitting-a-transcript-s-rows-only-once-the-page-is-shown` · 2026-12-15

row_passes.py: each full row fit when opening the hour's transcript (533 lines), with the fit skipped while the page is hidden.

- full row passes first open: main 2; change 2
- pass widths px: [305, 313]
- Note: Rejected: the page still lays out at two widths after it is shown, so a pass was not saved; reverted. Remembering each line's height (pull request 107) was kept instead.
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Speaker voiceprints made during the meeting: how often the audio chosen early is the audio chosen after Stop

`2026-12-15-speaker-voiceprints-made-during-the-meeting-how-often-the-audio-chosen-early-is-the-audio-chosen-after-stop` · 2026-12-15 · 03-board-room-hour, 02-board-room, 01-teams-call

print_hits.py: each speaker's voiceprint audio chosen from the segments known some seconds before Stop, compared with the choice after it.

- hour same of 5: 60 s before 5; 120 s before 4; 600 s before 3
- 2min board room same of 5 30 s before: 0
- teams call same of 3 30 s before: 1
- Note: Led to pull request 108 (worth it on long meetings); short meetings gain little, as every new turn changes each speaker's best audio.
- Note: Raw output and scripts in test-data/benchmark-runs/2026-12-15-overnight-speed.

### Speech engines on a real recording: Parakeet v2 (app), v2 8-bit, v3, Canary 1B v2, Whisper large-v3

`2026-12-15-speech-engines-on-a-real-recording-parakeet-v2-app-v2-8-bit-v3-canary-1b-v2-whisper-large-v3` · 2026-12-15 · real recording 15 Dec 2026 (130 s, one speaker reading technical text, Jabra microphone, board-room mode)

Each engine given the app's own speaker stretches (0.1 s padding) except Whisper (whole track with its VAD) and a whole-track Parakeet run; scored with the app's normaliser against a best-guess reference, plus 18 hard terms (Kaldi, cepstral, Fbank, 25 ms...)

- reference: best-guess reference written from the engines' agreement and the source text (reference-draft.txt), not yet checked by the speaker
- hard terms: 18
- word errors percent: app as recorded, final (vocabulary list + accepted AI word check) 7.7; parakeet v2, app's pieces, rerun 9.1; parakeet v2 int8, app's pieces 10.9; app as recorded, raw (vocabulary list applied) 11.8; parakeet v3, app's pieces 12.3; whisper large-v3, whole track with VAD 12.7; canary 1b v2, app's pieces 13.6; parakeet v2, whole track, onnx-asr default VAD cuts 19.5; parakeet v2 int8, whole track, onnx-asr default VAD cuts 20.5
- hard terms right: app as recorded, final 14; whisper large-v3 11; parakeet v2 int8, app's pieces 10; parakeet v2, app's pieces 9; app as recorded, raw 9; canary 1b v2 8; parakeet v3 7; parakeet v2, whole track 4; parakeet v2 int8, whole track 3
- run seconds for 130 s of audio: parakeet v2, app's pieces 27.4; parakeet v2 int8, app's pieces 9.2; parakeet v3, app's pieces 32.2; canary 1b v2, app's pieces 147.3; whisper large-v3 (int8, CPU) 621.9
- Note: First accuracy test on real speech. Reference not yet checked by the speaker, so treat word errors as estimates; differences under ~2 points are within run-to-run noise (Parakeet v2 on the same pieces gave 11.8% live and 9.1% rerun).
- Note: No local engine beats Parakeet v2 overall. The app's speaker-stretch pieces halve Parakeet's errors against onnx-asr's default cuts. The AI word check brought terms from 9/18 to 14/18. Cloud services not yet tested (no keys). Outputs in test-data/benchmark-runs/2026-12-15-real-recording-engines/.

### Open speech models online on the same real recording: Cohere Transcribe 03-2026 and IBM Granite Speech (Hugging Face demos)

`2026-12-15-open-speech-models-online-on-the-same-real-recording-cohere-transcribe-03-2026-and-ibm-granite-speech-hugging-face-demos` · 2026-12-15 · real recording 15 Dec 2026 (130 s, one speaker reading technical text, Jabra microphone, board-room mode)

Whole recording (16 kHz mono) sent to the official Hugging Face demos; scored as the local engines, against the word-for-word reference and a clean one without stumbles and repeats

- reference: best-guess references, not yet checked by the speaker: reference-draft.txt (word for word, stumbles count) and reference-clean.txt (stumbles and repeats left out)
- hard terms: 18
- word errors percent word for word: cohere transcribe 03-2026 (HF demo) 10.9; ibm granite speech (HF demo, timestamps stripped) 17.3; app as recorded, final 7.7; parakeet v2, app's pieces 9.1; whisper large-v3 12.7; canary 1b v2 13.6
- word errors percent clean: cohere transcribe 03-2026 (HF demo) 5.7; canary 1b v2 8.5; whisper large-v3 8.5; app as recorded, final 13.7; parakeet v2, app's pieces 14.6; ibm granite speech (HF demo) 14.6; parakeet v3 17.0; app as recorded, raw 17.9
- hard terms right: cohere transcribe 03-2026 (no vocabulary list, no AI check) 14; ibm granite speech 10; app as recorded, final (vocabulary list + AI check) 14; parakeet v2, app's pieces 9
- demo seconds including queue: cohere transcribe 03-2026 9.8; ibm granite speech 141.5
- Note: Cohere Transcribe is best by a wide margin: 5.7% word errors on the clean reference against 14.6% for Parakeet v2, and 14/18 hard terms with no vocabulary list or AI check (Parakeet 9/18). It writes clean text, leaving out stumbles. Apache 2.0, open weights (4.1 GB; a 2.0 release and a 0.9 GB 2.0-nano exist). Its speed on this PC's processor is not yet measured.
- Note: IBM Granite Speech was no better than Parakeet (14.6% clean, 10/18 terms) and took 141 s including the queue. References still unchecked by the speaker.

### AI word check: OpenAI reasoning effort low vs as sent now

`2026-12-15-ai-word-check-openai-reasoning-effort-low-vs-as-sent-now` · 2026-12-15

First 30 min of 03-board-room-hour (248 lines, ~7,600 tokens), sent as the app sends it, to OpenAI gpt-6.1-terra with the app's own key, from this PC on 15 Dec 2026. 3 rounds, order shuffled in each round; medians (ranges). Word error rate against reference.json cut to the same 30 min. Script: scratchpad ai_speed_test.py / score_words.py.

- now seconds: 48.8
- now range: 41.4-50.9
- low seconds: 15.5
- low range: 13.2-18.6
- short reason seconds: 42.3
- short reason range: 40.3-51.7
- wer no check: 3.28%
- wer now: 2.66-2.70%
- wer low: 2.64-2.68%
- wer short reason: 2.68-2.70%
- now output tokens: 1962
- low output tokens: 1216
- Note: Low effort is about 3x faster and fixes as many words (118-120 errors left vs 119-121). Asking for a five-word reason made no difference that could be seen.

### AI summary: OpenAI reasoning effort low vs as sent now, streamed

`2026-12-15-ai-summary-openai-reasoning-effort-low-vs-as-sent-now-streamed` · 2026-12-15

First 30 min of 03-board-room-hour (248 lines, ~7,600 tokens), sent as the app sends it, to OpenAI gpt-6.1-terra with the app's own key, from this PC on 15 Dec 2026. 3 rounds, order shuffled in each round; medians (ranges). Word error rate against reference.json cut to the same 30 min. Script: scratchpad ai_speed_test.py / score_words.py.

- now seconds: 29.4
- now range: 23.0-33.0
- low seconds: 30.6
- low range: 27.9-31.0
- now first text seconds: 8.7
- low first text seconds: 3.9
- now output tokens: 1513
- low output tokens: 1254
- words: ~900 both
- Note: Total time unchanged: the summary's ~1,300 tokens of writing set it (~45 tokens/s). Low effort shows the first words 5 s sooner when streamed. Content compared by eye only (round 1): same headings, similar decisions and actions.

### Live notes: quick phrase text against a rolling re-read, replayed before building either

`2026-12-15-live-notes-quick-phrase-text-against-a-rolling-re-read-replayed-before-building-either` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026

live_sim.py (test-data/benchmark-runs/2026-12-15-real-recording-engines/scripts) plays each meeting in 0.1 s blocks through the app's SpeechPass and charges each engine call its real time on 3 threads (live.default_threads), one worker for both tracks. Quick: each phrase transcribed once after 0.25 s of silence, capped at 10 or 5 s, with or without 4 s of earlier audio. Rolling: the last up to 10 s read again every 1 or 2 s, a word fixed when two reads agree (LocalAgreement-2).

- measure: per word: seconds from the end of the word to when it was first shown (median / p90 / max, worst track); engine work in seconds per second of audio on 3 threads; word errors of the live text
- app final transcript word errors percent: 01-teams-call 4.3; 02-board-room 3.8; real recording 11.8
- quick, Parakeet v2, phrases capped at 10 s: first shown seconds {"01-teams-call": [2.58, 6.88, 11.21], "02-board-room": [2.35, 6.67, 10.65], "real recording": [1.92, 5.14, 8.98]}; engine work {"01-teams-call": 0.129, "02-board-room": 0.113, "real recording": 0.099}; word errors percent {"01-teams-call": 5.5, "02-board-room": 13.2, "real recording": 20.0}
- quick, Parakeet v2, phrases capped at 5 s: first shown seconds {"01-teams-call": [2.21, 4.52, 5.57], "02-board-room": [2.09, 4.18, 5.6], "real recording": [1.66, 3.81, 5.33]}; engine work {"01-teams-call": 0.14, "02-board-room": 0.108, "real recording": 0.098}; word errors percent {"01-teams-call": 6.7, "02-board-room": 5.7, "real recording": 21.4}
- quick, Parakeet v2, 5 s cap, 4 s of earlier audio as context: first shown seconds {"01-teams-call": [2.61, 4.88, 5.88], "02-board-room": [2.36, 4.51, 5.95], "real recording": [1.96, 4.1, 5.71]}; engine work {"01-teams-call": 0.271, "02-board-room": 0.198, "real recording": 0.239}; word errors percent {"01-teams-call": 11.9, "02-board-room": 5.4, "real recording": 20.5}
- quick, Parakeet v2 8-bit, 5 s cap, 4 s context: first shown seconds {"01-teams-call": [2.49, 4.68, 5.63], "02-board-room": [2.37, 4.48, 5.77], "real recording": [1.91, 4.28, 5.8]}; engine work {"01-teams-call": 0.224, "02-board-room": 0.187, "real recording": 0.222}; word errors percent {"01-teams-call": 8.5, "02-board-room": 4.7, "real recording": 20.9}
- rolling, Parakeet v2, re-read every 1 s, up to 10 s: first shown seconds {"01-teams-call": [1.08, 2.21, 5.15], "02-board-room": [1.01, 1.89, 3.02], "real recording": [0.97, 1.74, 10.03]}; fixed seconds {"01-teams-call": [2.28, 4.49, 7.23], "02-board-room": [2.11, 3.38, 4.9], "real recording": [2.15, 3.88, 11.15]}; engine work {"01-teams-call": 0.699, "02-board-room": 0.57, "real recording": 0.624}; word errors percent {"01-teams-call": 4.9, "02-board-room": 6.0, "real recording": 17.3}
- rolling, Parakeet v2, re-read every 2 s: first shown seconds {"01-teams-call": [1.94, 3.03, 4.16], "02-board-room": [1.79, 2.72, 10.55], "real recording": [1.49, 2.49, 9.71]}; fixed seconds {"01-teams-call": [4.04, 6.1, 10.66], "02-board-room": [4.29, 8.43, 10.55], "real recording": [4.02, 7.54, 10.18]}; engine work {"01-teams-call": 0.618, "02-board-room": 0.419, "real recording": 0.358}; word errors percent {"01-teams-call": 9.1, "02-board-room": 5.7, "real recording": 14.1}
- rolling, Parakeet v2 8-bit, re-read every 1 s: first shown seconds {"01-teams-call": [0.91, 1.8, 5.14], "02-board-room": [0.71, 1.45, 4.25], "real recording": [0.78, 1.57, 8.32]}; fixed seconds {"01-teams-call": [1.98, 3.6, 6.19], "02-board-room": [1.89, 4.58, 9.66], "real recording": [1.98, 4.06, 9.47]}; engine work {"01-teams-call": 0.608, "02-board-room": 0.349, "real recording": 0.434}; word errors percent {"01-teams-call": 6.1, "02-board-room": 6.0, "real recording": 17.3}
- Note: Quick with a 5 s cap: a word shows a median 1.7-2.2 s after it is said (worst 5.6 s), for 0.10-0.14 s of engine work per second of audio. Rolling every 1 s: 0.7-1.1 s, but 0.57-0.70 s of work per second (5-6x), which would starve the speaker pass on 3 threads.
- Note: Live text is about twice as error-prone as the final transcript on real speech (17-21% against 11.8%), so it must be replaced when the stretch settles. Earlier audio as context did not help. Shared with the sessions working on branch live-words-first.

### Whole pipeline on the real recording: Parakeet against Cohere Transcribe 2 (server engine)

`2026-12-15-whole-pipeline-on-the-real-recording-parakeet-against-cohere-transcribe-2-server-engine` · 2026-12-15 · real recording 15 Dec 2026 (130 s, one speaker reading technical text, Jabra microphone, board-room mode)

scripts/bench.py --no-live from the cohere-engine branch on fresh copies of the recording, one engine after the other; transcript.raw.json scored against the best-guess references, plus 18 hard terms

- reference: best-guess references, not yet checked by the speaker (reference-draft.txt word for word, reference-clean.txt without stumbles)
- word errors percent word for word: parakeet 14.1; cohere 10.5
- word errors percent clean: parakeet 19.8; cohere 10.4
- hard terms right of 18: parakeet 6; cohere 13
- total x recording length: parakeet 0.38; cohere 0.57
- speech to text minutes: parakeet 0.3; cohere 0.8
- peak memory gb: parakeet 3.3; cohere 9.0
- Note: Cohere: about half Parakeet's word errors and 13/18 hard terms against 6, at 0.57 x the recording length against 0.38 and 9.0 GB peak memory against 3.3. No vocabulary list in either run. References not yet checked by the speaker.

### Words first, speakers later: live notes delay on a quiet PC

`2026-12-15-words-first-speakers-later-live-notes-delay-on-a-quiet-pc` · 2026-12-15 · 01-teams-call, 02-board-room, 03-board-room-5min, 03-board-room-30min · `words-first-live-notes`

lag_words.py plays each meeting into the live worker in real time and reads the draft every 0.5 s, once with main (7a5f3df) and once with the live-words-first branch (4961045); for each turn of the reference it notes when its words first appear on screen and when they first carry a speaker number. run_overnight.ps1 started each run only once the PC had been under 2.5 busy cores for 30 s.

- playbacks:

| recording | code | cores busy before | first words shown at s | words shown after median s | words shown after p90 s | words shown after max s | speaker known after median s | speaker known after p90 s | speaker known after max s | turns never shown before stop | turns | worker cores | worker peak mb | stop to done s | sound dropped | word errors percent | wrong speaker percent |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 03-board-room-5min | main 7a5f3df | 2.8 | 37.0 | 34.4 | 46.4 | 51.8 | 34.4 | 46.4 | 51.8 | 10 | 39 | 0.99 | 3939 | 97.8 | False | 2.25 | 6.93 |
| 03-board-room-5min | live-words-first 4961045 | 0.5 | 40.0 | 3.6 | 12.8 | 29.8 | 27.6 | 34.9 | 39.9 | 0 | 39 | 1.478 | 4322 | 4.64 | False | 2.25 | 6.93 |
| 02-board-room | main 7a5f3df | 1.1 | 36.5 | 25.2 | 34.3 | 34.9 | 25.2 | 34.3 | 34.9 | 8 | 27 | 0.812 | 3775 | 7.06 | False | 3.79 | 0.0 |
| 02-board-room | live-words-first 4961045 | 0.3 | 19.5 | 4.5 | 12.2 | 23.6 | 23.6 | 33.3 | 33.9 | 2 | 27 | 1.269 | 3816 | 6.88 | False | 3.79 | 0.0 |
| 01-teams-call | main 7a5f3df | 0.4 | 15.1 | 13.8 | 29.8 | 36.4 | 13.8 | 29.8 | 36.4 | 3 | 32 | 1.039 | 3680 | 3.15 | False | 3.95 | 0.0 |
| 01-teams-call | live-words-first 4961045 | 0.4 | 11.6 | 3.2 | 6.3 | 8.1 | 12.0 | 29.9 | 31.9 | 2 | 32 | 1.519 | 3707 | 3.03 | False | 3.95 | 0.0 |
| 03-board-room-30min | main 7a5f3df | 0.8 | 36.5 | 27.1 | 36.0 | 45.5 | 27.1 | 36.0 | 45.5 | 5 | 260 | 1.099 | 4780 | 6.91 | False | 2.55 | 0.34 |
| 03-board-room-30min | live-words-first 4961045 | 0.5 | 24.0 | 3.5 | 5.3 | 32.7 | 26.3 | 33.7 | 45.4 | 0 | 260 | 1.632 | 4909 | 6.08 | False | 2.55 | 0.34 |

- Note: Main's 5-minute run started with 2.8 cores busy and 4.1 after, and its Stop to done (98 s) is likely from that load; the branch's run of the same meeting started at 0.5.
- Note: Main 7a5f3df is the branch's base, 119 commits behind current main; main has since changed live.py, pieces.py and record_view.py (storage, safety and robustness fixes), so the branch needs rebasing and these runs repeating on it before a PR.

### Live notes from streaming speech models (replay): Nemotron Speech Streaming 560/160 ms, NeMo Fast Conformer 480 ms, Kroko zipformer, Parakeet unified

`2026-12-15-live-notes-from-streaming-speech-models-replay-nemotron-speech-streaming-560-160-ms-nemo-fast-conformer-480-ms-kroko-zipformer-parakeet-unified` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026 · `streaming-live-notes`

stream_sim.py: both tracks fed 0.1 s at a time to a sherpa-onnx streaming transducer (8-bit, 3 threads), on a simulated clock charging each decode its real time on one shared worker; word delay measured from Parakeet's word ends in the app's final transcript; live text scored as score_sim.py. Same three recordings and measures as live_sim.py's quick and rolling replays.

- measure: as results-live-sim.json of 15 Dec: per word, seconds from its end (Parakeet's timing in the app's final transcript) to when it first appeared, worst track; engine work in seconds per second of audio on 3 threads; word errors of the live text against the reference
- line to beat quick 5s cap: word errors percent {"01-teams-call": 6.7, "02-board-room": 5.7, "real recording": 21.4}; first shown seconds median p90 max {"01-teams-call": [2.21, 4.52, 5.57], "02-board-room": [2.09, 4.18, 5.6], "real recording": [1.66, 3.81, 5.33]}; engine work {"01-teams-call": 0.14, "02-board-room": 0.108, "real recording": 0.098}
- streaming: nemo-streaming-fast-conformer-transducer-en-480ms-int8 {"first_shown_seconds_median_p90_max": {"01-teams-call": [0.7, 0.98, 1.33], "02-board-room": [0.63, 0.9, 1.15], "real recording": [0.71, 0.99, 1.24]}, "engine_work": {"01-teams-call": 0.177, "02-board-room": 0.085, "real recording": 0.092}, "word_errors_percent": {"01-teams-call": 11.2, "02-board-room": 16.7, "real recording": 40.5}}; nemotron-speech-streaming-en-0.6b-160ms-int8 {"first_shown_seconds_median_p90_max": {"01-teams-call": [53.35, 104.5, 109.21], "02-board-room": [0.48, 0.73, 1.18], "real recording": [0.56, 0.81, 1.57]}, "engine_work": {"01-teams-call": 1.905, "02-board-room": 0.95, "real recording": 0.895}, "word_errors_percent": {"01-teams-call": 14.9, "02-board-room": 16.7, "real recording": 27.3}}; nemotron-speech-streaming-en-0.6b-560ms-int8 {"first_shown_seconds_median_p90_max": {"01-teams-call": [0.75, 1.13, 1.5], "02-board-room": [0.59, 0.9, 1.31], "real recording": [0.71, 1.08, 1.57]}, "engine_work": {"01-teams-call": 0.637, "02-board-room": 0.311, "real recording": 0.328}, "word_errors_percent": {"01-teams-call": 13.1, "02-board-room": 14.8, "real recording": 26.8}}; streaming-zipformer-en-kroko-2025-08-06 {"first_shown_seconds_median_p90_max": {"01-teams-call": [1.15, 1.66, 2.11], "02-board-room": [1.11, 1.64, 2.23], "real recording": [1.08, 1.59, 1.94]}, "engine_work": {"01-teams-call": 0.086, "02-board-room": 0.044, "real recording": 0.046}, "word_errors_percent": {"01-teams-call": 9.4, "02-board-room": 6.9, "real recording": 23.2}}; nemo-parakeet-unified-en-0.6b-int8-streaming-560ms {"first_shown_seconds_median_p90_max": {"real recording": [228.0, 428.27, 480.44]}, "engine_work": {"real recording": 4.702}, "word_errors_percent": {"real recording": 15.9}}; nemotron-speech-streaming-en-0.6b-560ms-int8-noreset-restart15-warm4 {"first_shown_seconds_median_p90_max": {"01-teams-call": [1.18, 1.79, 4.69], "02-board-room": [0.68, 1.16, 2.05], "real recording": [0.73, 1.11, 3.99]}, "engine_work": {"01-teams-call": 0.878, "02-board-room": 0.433, "real recording": 0.428}, "word_errors_percent": {"01-teams-call": 7.3, "02-board-room": 4.7, "real recording": 18.6}}; nemotron-speech-streaming-en-0.6b-560ms-int8-noreset-restart30-warm3 {"first_shown_seconds_median_p90_max": {"01-teams-call": [0.75, 1.32, 5.78], "02-board-room": [0.63, 0.98, 1.52], "real recording": [0.65, 1.04, 1.63]}, "engine_work": {"01-teams-call": 0.737, "02-board-room": 0.365, "real recording": 0.359}, "word_errors_percent": {"01-teams-call": 8.2, "02-board-room": 4.1, "real recording": 17.7}}; nemotron-speech-streaming-en-0.6b-560ms-int8-noreset-restart60-warm4 {"first_shown_seconds_median_p90_max": {"01-teams-call": [0.74, 1.14, 5.77], "02-board-room": [0.57, 0.94, 1.94], "real recording": [0.62, 1.04, 3.46]}, "engine_work": {"01-teams-call": 0.715, "02-board-room": 0.349, "real recording": 0.361}, "word_errors_percent": {"01-teams-call": 8.5, "02-board-room": 4.7, "real recording": 19.5}}; nemotron-speech-streaming-en-0.6b-560ms-int8-noreset {"first_shown_seconds_median_p90_max": {"01-teams-call": [0.71, 1.04, 6.48], "02-board-room": [0.57, 0.86, 1.5], "real recording": [0.62, 0.99, 3.45]}, "engine_work": {"01-teams-call": 0.69, "02-board-room": 0.351, "real recording": 0.363}, "word_errors_percent": {"01-teams-call": 7.6, "02-board-room": 4.4, "real recording": 21.4}}
- Note: Nemotron 560 ms with one stream per track, begun again warm every 30 s in a pause (the last 3 s heard again), was chosen: words shown 0.6-0.75 s after they end (max 1.6-5.8 s) against 1.7-2.2 s (max 5.6 s) for the quick 5 s pieces, word errors 17.7/8.2/4.1% against 21.4/6.7/5.7%, for 0.36 s of engine work per second per track against 0.1-0.14. Restarting cold at each pause (sherpa endpoints) lost the first word or two after every pause (13-27% errors). 160 ms: 0.1 s sooner for 3-6x the work. Parakeet unified streaming: 4.7 s of work per second, stopped. Fast Conformer and Kroko: cheap (0.04-0.18) but 7-40% errors with cold restarts; Kroko warm restarts still to try. The restart variants ran while other replays used the processor, so their work and delay figures are a little high.

### Live notes in real time: streaming model (Nemotron 560 ms, 3 threads) against the quick draft, with drafts 4x a second

`2026-12-15-live-notes-in-real-time-streaming-model-nemotron-560-ms-3-threads-against-the-quick-draft-with-drafts-4x-a-second` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min · `streaming-live-notes`

lag_words.py (from 2026-12-15-words-first): each meeting played into the live worker through LiveFeed in real time, draft.json read every 0.2 s (the new _NOTES_EVERY_MS), Stop, then the worker finishes the meeting. Branch live-latency-overnight 948be49 + restart 30 s/warm 3 s, own venv with sherpa-onnx 2.0.4. 'quick-fastdraft' is the same code with AFTERWORD_LIVE_WORDS=quick. words-first-quiet and main-quiet are the other session's runs of 15 Dec (draft every 1 s, read every 0.5 s), for comparison.

- streaming: 02-board-room {"turn_shown_after_s_median_p90_max": [0.2, 1.0, 1.0], "turn_named_after_s_median_p90_max": [42.5, 68.2, 70.0], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 2.483, "worker_peak_memory_mb": 4533, "stop_to_done_s": 8.05, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 2.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.5, 1.4, 2.3], "turn_named_after_s_median_p90_max": [11.0, 29.5, 31.8], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 3.946, "worker_peak_memory_mb": 4466, "stop_to_done_s": 2.78, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.3, 1.1, 5.3], "turn_named_after_s_median_p90_max": [26.7, 33.5, 40.0], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 2.505, "worker_peak_memory_mb": 5089, "stop_to_done_s": 4.4, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 1.0}
- quick-fastdraft: 02-board-room {"turn_shown_after_s_median_p90_max": [4.0, 9.0, 22.6], "turn_named_after_s_median_p90_max": [23.1, 32.3, 32.5], "first_words_shown_at_s": 11.5, "worker_cpu_cores": 1.244, "worker_peak_memory_mb": 3820, "stop_to_done_s": 6.59, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 01-teams-call {"turn_shown_after_s_median_p90_max": [2.7, 5.0, 7.5], "turn_named_after_s_median_p90_max": [10.6, 29.3, 31.6], "first_words_shown_at_s": 11.5, "worker_cpu_cores": 1.526, "worker_peak_memory_mb": 3724, "stop_to_done_s": 2.72, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [3.1, 4.9, 29.1], "turn_named_after_s_median_p90_max": [26.7, 33.1, 39.4], "first_words_shown_at_s": 13.5, "worker_cpu_cores": 1.404, "worker_peak_memory_mb": 4335, "stop_to_done_s": 4.34, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.4}
- main-quiet: 03-board-room-5min {"turn_shown_after_s_median_p90_max": [34.4, 46.4, 51.8], "turn_named_after_s_median_p90_max": [34.4, 46.4, 51.8], "first_words_shown_at_s": 37.0, "worker_cpu_cores": 0.99, "worker_peak_memory_mb": 3939, "stop_to_done_s": 97.8, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 2.8}; 02-board-room {"turn_shown_after_s_median_p90_max": [25.2, 34.3, 34.9], "turn_named_after_s_median_p90_max": [25.2, 34.3, 34.9], "first_words_shown_at_s": 36.5, "worker_cpu_cores": 0.812, "worker_peak_memory_mb": 3775, "stop_to_done_s": 7.06, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.1}; 01-teams-call {"turn_shown_after_s_median_p90_max": [13.8, 29.8, 36.4], "turn_named_after_s_median_p90_max": [13.8, 29.8, 36.4], "first_words_shown_at_s": 15.1, "worker_cpu_cores": 1.039, "worker_peak_memory_mb": 3680, "stop_to_done_s": 3.15, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [27.1, 36.0, 45.5], "turn_named_after_s_median_p90_max": [27.1, 36.0, 45.5], "first_words_shown_at_s": 36.5, "worker_cpu_cores": 1.099, "worker_peak_memory_mb": 4780, "stop_to_done_s": 6.91, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.8}
- words-first-quiet: 03-board-room-5min {"turn_shown_after_s_median_p90_max": [3.6, 12.8, 29.8], "turn_named_after_s_median_p90_max": [27.6, 34.9, 39.9], "first_words_shown_at_s": 40.0, "worker_cpu_cores": 1.478, "worker_peak_memory_mb": 4322, "stop_to_done_s": 4.64, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.5}; 02-board-room {"turn_shown_after_s_median_p90_max": [4.5, 12.2, 23.6], "turn_named_after_s_median_p90_max": [23.6, 33.3, 33.9], "first_words_shown_at_s": 19.5, "worker_cpu_cores": 1.269, "worker_peak_memory_mb": 3816, "stop_to_done_s": 6.88, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [3.2, 6.3, 8.1], "turn_named_after_s_median_p90_max": [12.0, 29.9, 31.9], "first_words_shown_at_s": 11.6, "worker_cpu_cores": 1.519, "worker_peak_memory_mb": 3707, "stop_to_done_s": 3.03, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [3.5, 5.3, 32.7], "turn_named_after_s_median_p90_max": [26.3, 33.7, 45.4], "first_words_shown_at_s": 24.0, "worker_cpu_cores": 1.632, "worker_peak_memory_mb": 4909, "stop_to_done_s": 6.08, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.5}
- Note: PC quiet (0.2-1.0 cores busy before each run; 2.3 before the streaming board-room run). Streaming: turns on screen 0.2-0.5 s after they end (p90 1.0-1.4 s), first words at 5.9 s, against 2.7-4.0 s and 11.5-13.5 s for the quick draft with the faster drafts, and 3.2-4.5 s and 11.6-40 s for words-first. Final transcripts and speakers identical. Cost: worker 2.5-3.9 cores against 1.2-1.5, memory +0.7 GB. Wait after Stop 8.1/2.8/4.4 s against 6.6/2.7/4.3 s. Speaker numbers on the board room came later (42.5 s against 23 s), the same on the other two.

### Live notes streaming model: 1 and 2 threads in real time

`2026-12-15-live-notes-streaming-model-1-and-2-threads-in-real-time` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min · `streaming-live-notes`

As the 3-thread run: lag_words.py, real time, draft read every 0.2 s; AFTERWORD_STREAMING_THREADS=1 and 2. Code 948be49 + restart 30 s/warm 3 s (before the word-joining and restart fixes of e396a91).

- streaming-t1: 02-board-room {"turn_shown_after_s_median_p90_max": [0.4, 2.8, 5.0], "turn_named_after_s_median_p90_max": [23.3, 32.7, 32.7], "first_words_shown_at_s": 6.3, "worker_cpu_cores": 1.514, "worker_peak_memory_mb": 4519, "stop_to_done_s": 6.64, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.0}; 01-teams-call {"turn_shown_after_s_median_p90_max": [5.9, 14.8, 20.2], "turn_named_after_s_median_p90_max": [11.3, 28.9, 32.0], "first_words_shown_at_s": 6.5, "worker_cpu_cores": 2.178, "worker_peak_memory_mb": 4465, "stop_to_done_s": 6.94, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.6}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.4, 2.4, 6.5], "turn_named_after_s_median_p90_max": [26.9, 34.7, 41.2], "first_words_shown_at_s": 6.7, "worker_cpu_cores": 1.674, "worker_peak_memory_mb": 5090, "stop_to_done_s": 4.5, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.2}
- streaming-t2: 02-board-room {"turn_shown_after_s_median_p90_max": [0.2, 1.0, 1.6], "turn_named_after_s_median_p90_max": [23.8, 33.5, 35.5], "first_words_shown_at_s": 6.1, "worker_cpu_cores": 1.946, "worker_peak_memory_mb": 4525, "stop_to_done_s": 6.54, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.6}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.8, 2.3], "turn_named_after_s_median_p90_max": [10.9, 29.5, 31.8], "first_words_shown_at_s": 4.5, "worker_cpu_cores": 3.125, "worker_peak_memory_mb": 4473, "stop_to_done_s": 2.95, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 1.1, 5.1], "turn_named_after_s_median_p90_max": [26.9, 33.3, 39.8], "first_words_shown_at_s": 5.7, "worker_cpu_cores": 2.096, "worker_peak_memory_mb": 5088, "stop_to_done_s": 4.49, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}
- Note: PC quiet (0.2-1.0 cores before each run). 2 threads: turns shown 0.2/0.6/0.5 s after they end (p90 1.0/1.8/1.1 s), worker 1.9/3.1/2.1 cores, wait after Stop 6.5/3.0/4.5 s, speaker numbers 23.8/10.9/26.9 s, all as the quick draft's (1.2-1.5 cores) save the processor. 1 thread: 1.5/2.2/1.7 cores but the call's two tracks fell behind (turns shown 5.9 s, p90 14.8 s). 3 threads (earlier run): 2.5-3.9 cores. Chosen: 2.

### Live notes streaming model, the app's own code replayed: with and without the quiet-track gate

`2026-12-15-live-notes-streaming-model-the-app-s-own-code-replayed-with-and-without-the-quiet-track-gate` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026 · `streaming-live-notes`

stream_sim_app.py: app.pipeline.streaming.StreamingTrack (e396a91) driven 0.1 s at a time on a simulated clock, 2 threads; scored as score_sim.py. Gate: AFTERWORD_STREAMING_GATE=1 (stop reading a track quiet for 2 s, begin again warm from the last 1.5 s).

- app-t2-gate: first shown seconds median p90 max {"01-teams-call": [0.75, 1.21, 3.21], "02-board-room": [0.6, 0.96, 2.05], "real recording": [0.68, 1.03, 4.04]}; engine work {"01-teams-call": 0.626, "02-board-room": 0.428, "real recording": 0.438}; cpu seconds per audio second {"01-teams-call": 1.446, "02-board-room": 1.019, "real recording": 1.027}; word errors percent {"01-teams-call": 8.8, "02-board-room": 4.4, "real recording": 20.0}
- app-t2: first shown seconds median p90 max {"01-teams-call": [0.86, 2.15, 6.35], "02-board-room": [0.6, 0.97, 2.32], "real recording": [0.69, 1.09, 5.75]}; engine work {"01-teams-call": 0.886, "02-board-room": 0.434, "real recording": 0.437}; cpu seconds per audio second {"01-teams-call": 2.018, "02-board-room": 1.03, "real recording": 1.024}; word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}
- Note: Without the gate: 19.1/7.3/4.4% word errors (quick draft: 21.4/6.7/5.7%), words shown 0.6-0.86 s after they end. Gate: 20.0/8.8/4.4%, engine work on the call 0.89 -> 0.63 s per second (-30%), none saved on one-speaker recordings. Left off. Found and fixed on the way: a bare space token joined words (21.8 -> 20.0%), and a restart 1 s after the last word given fell in mid-speech (the model gives words about 1 s late) and lost the words held in the old stream (-> 19.1%).

### Live notes streaming model (2 threads, e396a91) on the 30-minute board room in real time

`2026-12-15-live-notes-streaming-model-2-threads-e396a91-on-the-30-minute-board-room-in-real-time` · 2026-12-15 · 03-board-room-30min · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s, code e396a91 (streaming, 2 threads, warm restarts every 30 s); words-first-quiet and main-quiet are the other session's runs of 15 Dec on the same meeting.

- streaming-t2-v2: 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.4, 1.3, 30.8], "turn_named_after_s_median_p90_max": [25.1, 33.1, 45.2], "first_words_shown_at_s": 5.5, "worker_cpu_cores": 2.242, "worker_peak_memory_mb": 5585, "stop_to_done_s": 6.39, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.7}
- main-quiet: 03-board-room-5min {"turn_shown_after_s_median_p90_max": [34.4, 46.4, 51.8], "turn_named_after_s_median_p90_max": [34.4, 46.4, 51.8], "first_words_shown_at_s": 37.0, "worker_cpu_cores": 0.99, "worker_peak_memory_mb": 3939, "stop_to_done_s": 97.8, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 2.8}; 02-board-room {"turn_shown_after_s_median_p90_max": [25.2, 34.3, 34.9], "turn_named_after_s_median_p90_max": [25.2, 34.3, 34.9], "first_words_shown_at_s": 36.5, "worker_cpu_cores": 0.812, "worker_peak_memory_mb": 3775, "stop_to_done_s": 7.06, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.1}; 01-teams-call {"turn_shown_after_s_median_p90_max": [13.8, 29.8, 36.4], "turn_named_after_s_median_p90_max": [13.8, 29.8, 36.4], "first_words_shown_at_s": 15.1, "worker_cpu_cores": 1.039, "worker_peak_memory_mb": 3680, "stop_to_done_s": 3.15, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [27.1, 36.0, 45.5], "turn_named_after_s_median_p90_max": [27.1, 36.0, 45.5], "first_words_shown_at_s": 36.5, "worker_cpu_cores": 1.099, "worker_peak_memory_mb": 4780, "stop_to_done_s": 6.91, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.8}
- words-first-quiet: 03-board-room-5min {"turn_shown_after_s_median_p90_max": [3.6, 12.8, 29.8], "turn_named_after_s_median_p90_max": [27.6, 34.9, 39.9], "first_words_shown_at_s": 40.0, "worker_cpu_cores": 1.478, "worker_peak_memory_mb": 4322, "stop_to_done_s": 4.64, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.5}; 02-board-room {"turn_shown_after_s_median_p90_max": [4.5, 12.2, 23.6], "turn_named_after_s_median_p90_max": [23.6, 33.3, 33.9], "first_words_shown_at_s": 19.5, "worker_cpu_cores": 1.269, "worker_peak_memory_mb": 3816, "stop_to_done_s": 6.88, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [3.2, 6.3, 8.1], "turn_named_after_s_median_p90_max": [12.0, 29.9, 31.9], "first_words_shown_at_s": 11.6, "worker_cpu_cores": 1.519, "worker_peak_memory_mb": 3707, "stop_to_done_s": 3.03, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [3.5, 5.3, 32.7], "turn_named_after_s_median_p90_max": [26.3, 33.7, 45.4], "first_words_shown_at_s": 24.0, "worker_cpu_cores": 1.632, "worker_peak_memory_mb": 4909, "stop_to_done_s": 6.08, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.5}
- Note: PC quiet (0.7 cores before). Turns shown 0.4 s after they end (p90 1.3 s) against 3.5 s (5.3 s) for words-first and 27.1 s for main; first words at 5.5 s against 24 and 36.5 s. The two slow ones (30.8 and 24 s) were short replies the stream missed ('That's nothing. Keep them.', 'Go on.'), shown when the transcript reached them. Worker 2.24 cores against 1.63 and 1.10; peak memory 5.6 GB against 4.7 GB; wait after Stop 6.4 s against 6.1 and 6.9 s; speaker numbers 25.1 s against 26.3 s; transcript and speakers identical (2.55% / 0.34%).

### Live notes in real time: Kroko streaming zipformer (1 thread) against Nemotron (2 threads), code 380e698

`2026-12-15-live-notes-in-real-time-kroko-streaming-zipformer-1-thread-against-nemotron-2-threads-code-380e698` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min (Nemotron also 30 min, earlier run) · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s; AFTERWORD_STREAMING_MODEL=kroko or nemotron; same code otherwise (warm restarts, word-joining fix).

- streaming-t2-v2: 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.4, 1.3, 30.8], "turn_named_after_s_median_p90_max": [25.1, 33.1, 45.2], "first_words_shown_at_s": 5.5, "worker_cpu_cores": 2.242, "worker_peak_memory_mb": 5585, "stop_to_done_s": 6.39, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.7}; 02-board-room {"turn_shown_after_s_median_p90_max": [0.4, 1.4, 1.9], "turn_named_after_s_median_p90_max": [23.8, 32.9, 34.9], "first_words_shown_at_s": 6.1, "worker_cpu_cores": 1.963, "worker_peak_memory_mb": 4532, "stop_to_done_s": 6.78, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.2}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.8, 1.7, 3.4], "turn_named_after_s_median_p90_max": [10.9, 28.7, 31.8], "first_words_shown_at_s": 5.7, "worker_cpu_cores": 3.156, "worker_peak_memory_mb": 4448, "stop_to_done_s": 3.6, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.3, 1.1, 5.3], "turn_named_after_s_median_p90_max": [26.7, 33.5, 40.0], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 2.111, "worker_peak_memory_mb": 5076, "stop_to_done_s": 4.5, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.2}
- kroko: 02-board-room {"turn_shown_after_s_median_p90_max": [0.2, 0.8, 1.4], "turn_named_after_s_median_p90_max": [22.9, 32.2, 32.3], "first_words_shown_at_s": 3.4, "worker_cpu_cores": 0.886, "worker_peak_memory_mb": 3987, "stop_to_done_s": 6.43, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.1}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.2, 2.3], "turn_named_after_s_median_p90_max": [10.6, 29.1, 31.6], "first_words_shown_at_s": 3.6, "worker_cpu_cores": 1.197, "worker_peak_memory_mb": 3868, "stop_to_done_s": 2.84, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.6}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.0, 5.1], "turn_named_after_s_median_p90_max": [26.5, 34.6, 39.8], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.002, "worker_peak_memory_mb": 4463, "stop_to_done_s": 4.4, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 1.1}
- Note: PC quiet (0.2-0.5 cores before). Kroko: turns shown 0.2/0.6/0.5 s (p90 0.8/1.2/2.0 s), first words 3.4/3.6/5.9 s, worker 0.89/1.20/1.00 cores (less than the quick draft's 1.24-1.53: no Parakeet pieces for the notes), wait after Stop 6.4/2.8/4.4 s. Nemotron 2 threads: 0.4/0.8/0.3 s (p90 1.4/1.7/1.1 s), first words 5.7-6.1 s, 1.96/3.16/2.11 cores, wait 6.8/3.6/4.5 s. Transcripts and speakers identical for all. Replayed live text: Kroko 25.0/8.8/6.0% errors (real/call/board), Nemotron 19.1/7.3/4.4%, quick 21.4/6.7/5.7%. Kroko keeps punctuation; Nemotron's fades over a long stream. Licence: Kroko community models are CC-BY-SA, described for hobby, research and free tiers (commercial models sold separately); Nemotron is under the NVIDIA Open Model License ('ready for commercial/non-commercial use').

### Live notes streaming model: one processor thread per track, each track on its own thread (77c319d), and with that thread put first

`2026-12-15-live-notes-streaming-model-one-processor-thread-per-track-each-track-on-its-own-thread-77c319d-and-with-that-thread-put-first` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min, 03-board-room-30min · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s. streaming-t1p: 77c319d. streaming-t1p-prio: the same with the streams' threads at THREAD_PRIORITY_HIGHEST (tried, not kept).

- streaming-t1p: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 1.8, 3.6], "turn_named_after_s_median_p90_max": [23.1, 32.5, 32.7], "first_words_shown_at_s": 4.7, "worker_cpu_cores": 1.487, "worker_peak_memory_mb": 4549, "stop_to_done_s": 6.65, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.8, 2.2, 3.2], "turn_named_after_s_median_p90_max": [11.1, 29.5, 32.0], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 2.57, "worker_peak_memory_mb": 4489, "stop_to_done_s": 4.6, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.7, 6.7], "turn_named_after_s_median_p90_max": [27.1, 34.9, 41.4], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 1.707, "worker_peak_memory_mb": 5124, "stop_to_done_s": 4.73, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.8, 24.4], "turn_named_after_s_median_p90_max": [25.6, 33.3, 45.2], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.834, "worker_peak_memory_mb": 5583, "stop_to_done_s": 6.27, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.2}
- streaming-t1p-prio: 02-board-room {"turn_shown_after_s_median_p90_max": [0.4, 2.2, 3.8], "turn_named_after_s_median_p90_max": [23.3, 32.5, 32.7], "first_words_shown_at_s": 6.7, "worker_cpu_cores": 1.528, "worker_peak_memory_mb": 4581, "stop_to_done_s": 6.83, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.4}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.8, 2.8], "turn_named_after_s_median_p90_max": [11.1, 29.3, 31.8], "first_words_shown_at_s": 6.3, "worker_cpu_cores": 2.532, "worker_peak_memory_mb": 4497, "stop_to_done_s": 4.36, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.4, 6.5], "turn_named_after_s_median_p90_max": [27.1, 34.9, 41.2], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.674, "worker_peak_memory_mb": 5073, "stop_to_done_s": 4.46, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.2}
- Note: PC quiet. One thread per track: turns shown 0.3/0.8/0.5/0.5 s (p90 1.8/2.2/2.7/1.8 s), worker 1.49/2.57/1.71/1.83 cores against 1.96/3.16/2.11/2.24 with two threads (p90 1.4/1.7/1.1/1.3 s), wait after Stop 6.7/4.6/4.7/6.3 s, speakers and transcripts identical. Replayed, one thread costs 0.52 s of processor time per second against 1.0 for two (the second mostly spinning) and 1.3 for three. Thread priority: no difference (p90 2.2/1.8/2.4 s). Kept: one thread per track, no priority.

### Live notes streaming model: begun again every 10, 15 or 30 s (punctuation)

`2026-12-15-live-notes-streaming-model-begun-again-every-10-15-or-30-s-punctuation` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026 · `streaming-live-notes`

stream_sim_app.py, 1 thread, RESTART_SECONDS 10/15/30 (2 s pause, 3 s warm); word errors as score_sim.py; sentence marks (. ? !) per 100 words of live text (the references have about 12.7).

- app-t1-restart10: word errors percent {"01-teams-call": 8.5, "02-board-room": 4.7, "real recording": 19.1}; sentence marks per 100 words {"01-teams-call": [4.8, 3.2], "02-board-room": [4.9], "real recording": [1.3]}; cpu seconds per audio second {"01-teams-call": 1.314, "02-board-room": 0.543, "real recording": 0.582}
- app-t1-restart15: word errors percent {"01-teams-call": 8.2, "02-board-room": 4.7, "real recording": 19.5}; sentence marks per 100 words {"01-teams-call": [3.2, 2.6], "02-board-room": [4.9], "real recording": [2.7]}; cpu seconds per audio second {"01-teams-call": 1.155, "02-board-room": 0.54, "real recording": 0.556}
- app-t1-restart30: word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}; sentence marks per 100 words {"01-teams-call": [6.5, 6.2], "02-board-room": [1.9], "real recording": [2.2]}; cpu seconds per audio second {"01-teams-call": 1.044, "02-board-room": 0.507, "real recording": 0.511}
- Note: Nemotron's punctuation fades a few seconds into a stream. Restarting more often did not bring it back reliably (board room 1.9 -> 4.9 marks per 100 words, call 6.5 -> 3.2-4.8), cost 5-15% more work and a few more errors (19.1/7.3/4.4% at 30 s; 19.1-19.5/8.2-8.5/4.7% at 10-15 s). Kept 30 s. Kroko's text has 7-14 marks per 100 words.

### Live notes on a busy PC (6 of 12 logical cores kept busy at normal priority): streaming (one thread per track) against the quick draft

`2026-12-15-live-notes-on-a-busy-pc-6-of-12-logical-cores-kept-busy-at-normal-priority-streaming-one-thread-per-track-against-the-quick-draft` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s, with burn.py running 6 spinning processes at normal priority (the worker is below normal) for each playback. Code 77c319d; quick = AFTERWORD_LIVE_WORDS=quick.

- streaming-t1p-load6: 02-board-room {"turn_shown_after_s_median_p90_max": [0.6, 1.6, 3.2], "turn_named_after_s_median_p90_max": [23.9, 32.7, 33.0], "first_words_shown_at_s": 5.1, "worker_cpu_cores": 1.617, "worker_peak_memory_mb": 4465, "stop_to_done_s": 9.12, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 6.2}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.8, 2.2, 4.2], "turn_named_after_s_median_p90_max": [11.6, 29.1, 32.2], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 2.624, "worker_peak_memory_mb": 4463, "stop_to_done_s": 5.38, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 6.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.6, 2.9, 6.5], "turn_named_after_s_median_p90_max": [26.7, 34.9, 41.2], "first_words_shown_at_s": 8.1, "worker_cpu_cores": 1.722, "worker_peak_memory_mb": 5045, "stop_to_done_s": 5.19, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 6.3}
- quick-fastdraft-load6: 02-board-room {"turn_shown_after_s_median_p90_max": [4.3, 14.1, 23.2], "turn_named_after_s_median_p90_max": [23.9, 32.5, 33.0], "first_words_shown_at_s": 21.0, "worker_cpu_cores": 1.402, "worker_peak_memory_mb": 3698, "stop_to_done_s": 8.77, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 6.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [2.8, 8.6, 11.2], "turn_named_after_s_median_p90_max": [11.4, 29.1, 32.0], "first_words_shown_at_s": 15.7, "worker_cpu_cores": 1.673, "worker_peak_memory_mb": 3693, "stop_to_done_s": 4.07, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 7.0}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [3.4, 5.3, 29.3], "turn_named_after_s_median_p90_max": [26.9, 34.8, 40.4], "first_words_shown_at_s": 16.3, "worker_cpu_cores": 1.488, "worker_peak_memory_mb": 4320, "stop_to_done_s": 5.53, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 10.1}
- Note: Streaming: turns shown 0.6/0.8/0.6 s (p90 1.6/2.2/2.9 s), first words 5.1/6.9/8.1 s, worker 1.62/2.62/1.72 cores, wait after Stop 9.1/5.4/5.2 s. Quick draft: 4.3/2.8/3.4 s (p90 14.1/8.6/5.3 s), first words 21/15.7/16.3 s, 1.40/1.67/1.49 cores, wait 8.8/4.1/5.5 s. Speaker numbers the same (23.9/11.5/26.8 s); transcripts and speakers identical. A short model-loading check ran during the first streaming playback.

### Live notes on a very busy PC (10 of 12 logical cores kept busy): streaming against the quick draft

`2026-12-15-live-notes-on-a-very-busy-pc-10-of-12-logical-cores-kept-busy-streaming-against-the-quick-draft` · 2026-12-15 · 02-board-room, 01-teams-call · `streaming-live-notes`

As the 6-core run, with burn.py 10.

- streaming-t1p-load10: 02-board-room {"turn_shown_after_s_median_p90_max": [6.1, 11.0, 13.2], "turn_named_after_s_median_p90_max": [null, null, null], "first_words_shown_at_s": 10.1, "worker_cpu_cores": 1.017, "worker_peak_memory_mb": 4421, "stop_to_done_s": 81.88, "wer_percent": 3.15, "wrong_speaker_percent": 0.0, "cores_busy_before": 11.8}; 01-teams-call {"turn_shown_after_s_median_p90_max": [6.1, 14.8, 21.0], "turn_named_after_s_median_p90_max": [6.4, 18.8, 18.8], "first_words_shown_at_s": 13.3, "worker_cpu_cores": 1.705, "worker_peak_memory_mb": 4468, "stop_to_done_s": 127.24, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 10.3}
- quick-fastdraft-load10: 02-board-room {"turn_shown_after_s_median_p90_max": [23.1, 52.1, 64.0], "turn_named_after_s_median_p90_max": [43.9, 64.0, 64.0], "first_words_shown_at_s": 21.0, "worker_cpu_cores": 1.587, "worker_peak_memory_mb": 3693, "stop_to_done_s": 140.26, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 10.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [73.1, 84.4, 84.4], "turn_named_after_s_median_p90_max": [68.9, 84.4, 84.4], "first_words_shown_at_s": 83.7, "worker_cpu_cores": 1.199, "worker_peak_memory_mb": 3663, "stop_to_done_s": 108.47, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 10.2}
- Note: Both starve (the worker is below normal priority): streaming turns shown 6.1/6.1 s (p90 11.0/14.8 s), first words 10.1/13.3 s, wait after Stop 82/127 s; quick draft 23.1/73.1 s (p90 52/84 s), first words 21/84 s, wait 140/108 s. Speaker numbers on the board room never came before Stop with streaming (43.9 s with the quick draft); on the call 6.4 against 68.9 s. Transcripts within the usual (board room 3.15% with streaming: the pipeline did more of it after Stop). An unrealistic load; streaming degrades less.

### Live notes on the hour-long board room in real time: streaming (one thread per track, 77c319d) against the quick draft

`2026-12-15-live-notes-on-the-hour-long-board-room-in-real-time-streaming-one-thread-per-track-77c319d-against-the-quick-draft` · 2026-12-15 · 03-board-room-hour · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s; same code, AFTERWORD_LIVE_WORDS=streaming or quick, one after the other on a quiet PC (0.8 cores busy before each).

- quick-fastdraft: 02-board-room {"turn_shown_after_s_median_p90_max": [4.0, 9.0, 22.6], "turn_named_after_s_median_p90_max": [23.1, 32.3, 32.5], "first_words_shown_at_s": 11.5, "worker_cpu_cores": 1.244, "worker_peak_memory_mb": 3820, "stop_to_done_s": 6.59, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 01-teams-call {"turn_shown_after_s_median_p90_max": [2.7, 5.0, 7.5], "turn_named_after_s_median_p90_max": [10.6, 29.3, 31.6], "first_words_shown_at_s": 11.5, "worker_cpu_cores": 1.526, "worker_peak_memory_mb": 3724, "stop_to_done_s": 2.72, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [3.1, 4.9, 29.1], "turn_named_after_s_median_p90_max": [26.7, 33.1, 39.4], "first_words_shown_at_s": 13.5, "worker_cpu_cores": 1.404, "worker_peak_memory_mb": 4335, "stop_to_done_s": 4.34, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.4}; 03-board-room-hour {"turn_shown_after_s_median_p90_max": [2.9, 4.5, 33.1], "turn_named_after_s_median_p90_max": [24.6, 33.0, 45.2], "first_words_shown_at_s": 23.8, "worker_cpu_cores": 1.405, "worker_peak_memory_mb": 5015, "stop_to_done_s": 8.24, "wer_percent": 3.0, "wrong_speaker_percent": 0.17, "cores_busy_before": 1.7}
- streaming-t1p: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 1.8, 3.6], "turn_named_after_s_median_p90_max": [23.1, 32.5, 32.7], "first_words_shown_at_s": 4.7, "worker_cpu_cores": 1.487, "worker_peak_memory_mb": 4549, "stop_to_done_s": 6.65, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.8, 2.2, 3.2], "turn_named_after_s_median_p90_max": [11.1, 29.5, 32.0], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 2.57, "worker_peak_memory_mb": 4489, "stop_to_done_s": 4.6, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.7, 6.7], "turn_named_after_s_median_p90_max": [27.1, 34.9, 41.4], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 1.707, "worker_peak_memory_mb": 5124, "stop_to_done_s": 4.73, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.8, 24.4], "turn_named_after_s_median_p90_max": [25.6, 33.3, 45.2], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.834, "worker_peak_memory_mb": 5583, "stop_to_done_s": 6.27, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.2}; 03-board-room-hour {"turn_shown_after_s_median_p90_max": [0.5, 1.6, 33.0], "turn_named_after_s_median_p90_max": [24.9, 33.4, 45.5], "first_words_shown_at_s": 8.9, "worker_cpu_cores": 1.657, "worker_peak_memory_mb": 5153, "stop_to_done_s": 8.49, "wer_percent": 3.0, "wrong_speaker_percent": 0.17, "cores_busy_before": 0.7}
- Note: Streaming: turns shown 0.5 s after they end (p90 1.6 s), first words at 8.9 s, every turn shown before Stop; worker 1.66 cores, peak 5.15 GB, wait after Stop 8.49 s. Quick draft: 2.9 s (p90 4.5 s), first words 23.8 s, one turn never shown; 1.41 cores, 5.02 GB, 8.24 s. Speaker numbers 24.9 against 24.6 s. Transcripts and speakers identical (3.0% words, 0.17% speakers).

### Live notes streaming (one thread per track): the quiet-track gate in real time, and the default repeated

`2026-12-15-live-notes-streaming-one-thread-per-track-the-quiet-track-gate-in-real-time-and-the-default-repeated` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s, code 77c319d; gate with AFTERWORD_STREAMING_GATE=1.

- streaming-t1p: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 1.8, 3.6], "turn_named_after_s_median_p90_max": [23.1, 32.5, 32.7], "first_words_shown_at_s": 4.7, "worker_cpu_cores": 1.487, "worker_peak_memory_mb": 4549, "stop_to_done_s": 6.65, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.8, 2.2, 3.2], "turn_named_after_s_median_p90_max": [11.1, 29.5, 32.0], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 2.57, "worker_peak_memory_mb": 4489, "stop_to_done_s": 4.6, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.7, 6.7], "turn_named_after_s_median_p90_max": [27.1, 34.9, 41.4], "first_words_shown_at_s": 6.9, "worker_cpu_cores": 1.707, "worker_peak_memory_mb": 5124, "stop_to_done_s": 4.73, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.8, 24.4], "turn_named_after_s_median_p90_max": [25.6, 33.3, 45.2], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.834, "worker_peak_memory_mb": 5583, "stop_to_done_s": 6.27, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.2}; 03-board-room-hour {"turn_shown_after_s_median_p90_max": [0.5, 1.6, 33.0], "turn_named_after_s_median_p90_max": [24.9, 33.4, 45.5], "first_words_shown_at_s": 8.9, "worker_cpu_cores": 1.657, "worker_peak_memory_mb": 5153, "stop_to_done_s": 8.49, "wer_percent": 3.0, "wrong_speaker_percent": 0.17, "cores_busy_before": 0.7}
- streaming-t1p-gate: 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 2.7, 25.6], "turn_named_after_s_median_p90_max": [11.0, 40.3, 61.0], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 2.175, "worker_peak_memory_mb": 4485, "stop_to_done_s": 3.06, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.5, 6.7], "turn_named_after_s_median_p90_max": [27.1, 34.9, 41.4], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.702, "worker_peak_memory_mb": 5034, "stop_to_done_s": 5.01, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.4}
- streaming-t1p-repeat: 02-board-room {"turn_shown_after_s_median_p90_max": [0.4, 1.6, 2.6], "turn_named_after_s_median_p90_max": [28.4, 43.7, 45.1], "first_words_shown_at_s": 5.7, "worker_cpu_cores": 1.512, "worker_peak_memory_mb": 4551, "stop_to_done_s": 7.35, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.4}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.5, 1.6, 2.8], "turn_named_after_s_median_p90_max": [11.3, 28.9, 32.0], "first_words_shown_at_s": 5.5, "worker_cpu_cores": 2.577, "worker_peak_memory_mb": 4470, "stop_to_done_s": 4.72, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 1.2, 6.3], "turn_named_after_s_median_p90_max": [26.9, 34.5, 41.0], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.709, "worker_peak_memory_mb": 4892, "stop_to_done_s": 5.02, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.5}
- Note: Repeat of the default: turns shown 0.4/0.5/0.5 s (p90 1.6/1.6/1.2 s; first run 1.8/2.2/2.7 s), 1.51/2.58/1.71 cores, wait after Stop 7.4/4.7/5.0 s: the same within run-to-run noise. Gate: call 2.18 cores against 2.57 (-15%), but one turn shown 25.6 s late; 5-minute board room unchanged. Gate left off.

### Live notes streaming model, replayed: Nemotron 3.5 ASR Streaming (multilingual, 560 ms, 8-bit) against Nemotron Speech Streaming EN

`2026-12-15-live-notes-streaming-model-replayed-nemotron-3.5-asr-streaming-multilingual-560-ms-8-bit-against-nemotron-speech-streaming-en` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026 · `streaming-live-notes`

stream_sim_app.py with the app's StreamingTrack (77c319d), 1 thread; language left at the model's default.

- app-sherpa-onnx-nemo-streaming-fast-conformer-transducer-en-480ms-int8-t1: first shown seconds median p90 max {"01-teams-call": [0.56, 0.9, 1.06], "02-board-room": [0.47, 0.78, 1.16], "real recording": [0.61, 0.87, 1.04]}; engine work {"01-teams-call": 0.235, "02-board-room": 0.113, "real recording": 0.114}; cpu seconds per audio second {"01-teams-call": 0.236, "02-board-room": 0.114, "real recording": 0.115}; word errors percent {"01-teams-call": 10.6, "02-board-room": 10.4, "real recording": 38.6}
- app-sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11-t1: first shown seconds median p90 max {"01-teams-call": [1.69, 2.83, 5.84], "02-board-room": [0.7, 1.01, 1.68], "real recording": [0.74, 1.16, 1.9]}; engine work {"01-teams-call": 0.968, "02-board-room": 0.46, "real recording": 0.478}; cpu seconds per audio second {"01-teams-call": 0.966, "02-board-room": 0.46, "real recording": 0.476}; word errors percent {"01-teams-call": 10.0, "02-board-room": 7.6, "real recording": 23.2}
- app-sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06-t1: first shown seconds median p90 max {"01-teams-call": [1.1, 1.62, 3.1], "02-board-room": [1.11, 1.63, 2.31], "real recording": [1.06, 1.64, 4.05]}; engine work {"01-teams-call": 0.093, "02-board-room": 0.047, "real recording": 0.046}; cpu seconds per audio second {"01-teams-call": 0.094, "02-board-room": 0.048, "real recording": 0.047}; word errors percent {"01-teams-call": 8.8, "02-board-room": 6.0, "real recording": 25.0}
- app-t1: first shown seconds median p90 max {"01-teams-call": [3.62, 7.61, 9.15], "02-board-room": [0.65, 1.02, 2.41], "real recording": [0.72, 1.17, 5.79]}; engine work {"01-teams-call": 1.046, "02-board-room": 0.517, "real recording": 0.519}; cpu seconds per audio second {"01-teams-call": 1.043, "02-board-room": 0.516, "real recording": 0.518}; word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}
- app-t2-gate: first shown seconds median p90 max {"01-teams-call": [0.75, 1.21, 3.21], "02-board-room": [0.6, 0.96, 2.05], "real recording": [0.68, 1.03, 4.04]}; engine work {"01-teams-call": 0.626, "02-board-room": 0.428, "real recording": 0.438}; cpu seconds per audio second {"01-teams-call": 1.446, "02-board-room": 1.019, "real recording": 1.027}; word errors percent {"01-teams-call": 8.8, "02-board-room": 4.4, "real recording": 20.0}
- app-t2: first shown seconds median p90 max {"01-teams-call": [0.86, 2.15, 6.35], "02-board-room": [0.6, 0.97, 2.32], "real recording": [0.69, 1.09, 5.75]}; engine work {"01-teams-call": 0.886, "02-board-room": 0.434, "real recording": 0.437}; cpu seconds per audio second {"01-teams-call": 2.018, "02-board-room": 1.03, "real recording": 1.024}; word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}
- Note: Nemotron 3.5: 23.2/10.0/7.6% word errors against 19.1/7.3/4.4% for the English model, punctuation no better (1.3-6.0 marks per 100 words), work about the same (0.46-0.48 s per second). Kept the English model. (The call's delays in this replay come from the replay working both tracks one after the other; the app works them at once.)

### Live notes: the branch rebased onto main (streaming, one thread per track) against main 0.2.41, same night

`2026-12-15-live-notes-the-branch-rebased-onto-main-streaming-one-thread-per-track-against-main-0.2.41-same-night` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min, 03-board-room-30min · `streaming-live-notes`

lag_words.py, real time. rebased-streaming: live-latency-overnight-rebased 24ef40b (live-words-first and this branch on main 8600215), draft read every 0.2 s. main-0.2.41: 8600215 in its own worktree and venv, draft read every 0.5 s (its _NOTES_EVERY_MS).

- rebased-streaming: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 1.2, 21.7], "turn_named_after_s_median_p90_max": [37.7, 63.4, 65.2], "first_words_shown_at_s": 6.3, "worker_cpu_cores": 1.555, "worker_peak_memory_mb": 4588, "stop_to_done_s": 7.37, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.8, 3.2], "turn_named_after_s_median_p90_max": [11.1, 29.3, 31.8], "first_words_shown_at_s": 4.7, "worker_cpu_cores": 2.533, "worker_peak_memory_mb": 4619, "stop_to_done_s": 4.28, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.2}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.7, 6.3], "turn_named_after_s_median_p90_max": [26.9, 34.5, 41.0], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.649, "worker_peak_memory_mb": 5052, "stop_to_done_s": 4.86, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.6, 2.2, 33.5], "turn_named_after_s_median_p90_max": [25.2, 33.4, 45.2], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.654, "worker_peak_memory_mb": 5255, "stop_to_done_s": 6.45, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.5}
- main-0.2.41: 02-board-room {"turn_shown_after_s_median_p90_max": [59.6, 84.3, 86.5], "turn_named_after_s_median_p90_max": [59.6, 84.3, 86.5], "first_words_shown_at_s": 91.6, "worker_cpu_cores": 0.905, "worker_peak_memory_mb": 3779, "stop_to_done_s": 8.46, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.5}; 01-teams-call {"turn_shown_after_s_median_p90_max": [14.2, 31.1, 32.9], "turn_named_after_s_median_p90_max": [14.2, 31.1, 32.9], "first_words_shown_at_s": 17.1, "worker_cpu_cores": 1.054, "worker_peak_memory_mb": 3783, "stop_to_done_s": 2.92, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.7}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [29.4, 38.4, 41.9], "turn_named_after_s_median_p90_max": [29.4, 38.4, 41.9], "first_words_shown_at_s": 35.0, "worker_cpu_cores": 0.948, "worker_peak_memory_mb": 4302, "stop_to_done_s": 5.32, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 2.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [27.2, 36.5, 48.5], "turn_named_after_s_median_p90_max": [27.2, 36.5, 48.5], "first_words_shown_at_s": 43.0, "worker_cpu_cores": 0.925, "worker_peak_memory_mb": 4634, "stop_to_done_s": 6.09, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 3.1}
- Note: PC quiet (0.2-1.5 cores before). Rebased streaming: turns shown 0.3/0.6/0.5/0.6 s after they end (p90 1.2/1.8/2.7/2.2 s), first words 4.7-6.3 s, worker 1.56/2.53/1.65/1.65 cores, wait after Stop 7.4/4.3/4.9/6.5 s. Main: 59.6/14.2/29.4 s and 30 min below (p90 31-84 s), first words 17-92 s, 0.9-1.1 cores, wait 8.5/2.9/5.3 s and below. Transcripts and speakers identical. Speaker numbers on the 2-minute board room came at 37.7 s on the branch (23-42 s across tonight's streaming runs, 23 s with the quick draft); the same as main elsewhere.

### Live notes streaming model, replayed: Nemotron Speech Streaming EN with 1.12 s chunks against 0.56 s

`2026-12-15-live-notes-streaming-model-replayed-nemotron-speech-streaming-en-with-1.12-s-chunks-against-0.56-s` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026 · `streaming-live-notes`

stream_sim_app.py with the app's StreamingTrack (77c319d), 1 thread, sherpa-onnx export 1120ms-int8-2026-04-25.

- app-sherpa-onnx-nemo-streaming-fast-conformer-transducer-en-480ms-int8-t1: first shown seconds median p90 max {"01-teams-call": [0.56, 0.9, 1.06], "02-board-room": [0.47, 0.78, 1.16], "real recording": [0.61, 0.87, 1.04]}; engine work {"01-teams-call": 0.235, "02-board-room": 0.113, "real recording": 0.114}; cpu seconds per audio second {"01-teams-call": 0.236, "02-board-room": 0.114, "real recording": 0.115}; word errors percent {"01-teams-call": 10.6, "02-board-room": 10.4, "real recording": 38.6}
- app-sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11-t1: first shown seconds median p90 max {"01-teams-call": [1.69, 2.83, 5.84], "02-board-room": [0.7, 1.01, 1.68], "real recording": [0.74, 1.16, 1.9]}; engine work {"01-teams-call": 0.968, "02-board-room": 0.46, "real recording": 0.478}; cpu seconds per audio second {"01-teams-call": 0.966, "02-board-room": 0.46, "real recording": 0.476}; word errors percent {"01-teams-call": 10.0, "02-board-room": 7.6, "real recording": 23.2}
- app-sherpa-onnx-nemotron-speech-streaming-en-0.6b-1120ms-int8-2026-04-25-t1: first shown seconds median p90 max {"01-teams-call": [1.21, 1.73, 6.52], "02-board-room": [1.0, 1.52, 2.85], "real recording": [1.15, 1.76, 4.59]}; engine work {"01-teams-call": 0.728, "02-board-room": 0.352, "real recording": 0.389}; cpu seconds per audio second {"01-teams-call": 0.727, "02-board-room": 0.352, "real recording": 0.388}; word errors percent {"01-teams-call": 9.1, "02-board-room": 6.0, "real recording": 19.5}
- app-sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06-t1: first shown seconds median p90 max {"01-teams-call": [1.1, 1.62, 3.1], "02-board-room": [1.11, 1.63, 2.31], "real recording": [1.06, 1.64, 4.05]}; engine work {"01-teams-call": 0.093, "02-board-room": 0.047, "real recording": 0.046}; cpu seconds per audio second {"01-teams-call": 0.094, "02-board-room": 0.048, "real recording": 0.047}; word errors percent {"01-teams-call": 8.8, "02-board-room": 6.0, "real recording": 25.0}
- app-t1: first shown seconds median p90 max {"01-teams-call": [3.62, 7.61, 9.15], "02-board-room": [0.65, 1.02, 2.41], "real recording": [0.72, 1.17, 5.79]}; engine work {"01-teams-call": 1.046, "02-board-room": 0.517, "real recording": 0.519}; cpu seconds per audio second {"01-teams-call": 1.043, "02-board-room": 0.516, "real recording": 0.518}; word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}
- app-t2-gate: first shown seconds median p90 max {"01-teams-call": [0.75, 1.21, 3.21], "02-board-room": [0.6, 0.96, 2.05], "real recording": [0.68, 1.03, 4.04]}; engine work {"01-teams-call": 0.626, "02-board-room": 0.428, "real recording": 0.438}; cpu seconds per audio second {"01-teams-call": 1.446, "02-board-room": 1.019, "real recording": 1.027}; word errors percent {"01-teams-call": 8.8, "02-board-room": 4.4, "real recording": 20.0}
- app-t2: first shown seconds median p90 max {"01-teams-call": [0.86, 2.15, 6.35], "02-board-room": [0.6, 0.97, 2.32], "real recording": [0.69, 1.09, 5.75]}; engine work {"01-teams-call": 0.886, "02-board-room": 0.434, "real recording": 0.437}; cpu seconds per audio second {"01-teams-call": 2.018, "02-board-room": 1.03, "real recording": 1.024}; word errors percent {"01-teams-call": 7.3, "02-board-room": 4.4, "real recording": 19.1}
- Note: 1.12 s: 0.35-0.39 s of processor time per second per track against 0.52 (-30%), words shown 1.0-1.2 s after they end against 0.65-0.72 s, word errors 19.5/9.1/6.0% against 19.1/7.3/4.4%. Kept 0.56 s; 1.12 s is the lighter choice if the processor matters more.

### Live notes on the real recording of 15 Dec in real time: streaming (Nemotron), quick draft, Kroko

`2026-12-15-live-notes-on-the-real-recording-of-15-dec-in-real-time-streaming-nemotron-quick-draft-kroko` · 2026-12-15 · real recording 15 Dec 2026 (130 s, one speaker, Jabra microphone, board-room mode) · `streaming-live-notes`

lag_words.py on a copy of the recording whose reference.json is the sentences of the app's own final transcript, with its word times (there is no word-for-word reference with times), so the delays are measured as on the test meetings; the transcript scores against it mean nothing. Code: the rebased branch 8304ad4; AFTERWORD_LIVE_WORDS and AFTERWORD_STREAMING_MODEL as labelled.

- real-streaming: real-recording {"turn_shown_after_s_median_p90_max": [0.4, 1.5, 2.6], "turn_named_after_s_median_p90_max": [27.6, 33.6, 42.0], "first_words_shown_at_s": 5.5, "worker_cpu_cores": 1.605, "worker_peak_memory_mb": 4589, "stop_to_done_s": 3.29, "wer_percent": 1.75, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.5}
- real-quick: real-recording {"turn_shown_after_s_median_p90_max": [3.9, 6.5, 7.7], "turn_named_after_s_median_p90_max": [24.6, 32.8, 41.2], "first_words_shown_at_s": 11.7, "worker_cpu_cores": 1.242, "worker_peak_memory_mb": 3872, "stop_to_done_s": 3.12, "wer_percent": 1.75, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.2}
- real-kroko: real-recording {"turn_shown_after_s_median_p90_max": [0.3, 0.8, 2.7], "turn_named_after_s_median_p90_max": [24.6, 32.8, 41.2], "first_words_shown_at_s": 3.8, "worker_cpu_cores": 0.879, "worker_peak_memory_mb": 4024, "stop_to_done_s": 3.37, "wer_percent": 1.75, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}
- Note: Sentences shown after they end: streaming 0.4 s (p90 1.5 s), quick draft 3.9 s (6.5 s), Kroko 0.3 s (0.8 s). First words at 5.5 / 11.7 / 3.8 s. Worker 1.61 / 1.24 / 0.88 cores; wait after Stop 3.3 / 3.1 / 3.4 s.

### Live notes on the hour-long board room: the rebased branch (streaming) against main 0.2.41, same night

`2026-12-15-live-notes-on-the-hour-long-board-room-the-rebased-branch-streaming-against-main-0.2.41-same-night` · 2026-12-15 · 03-board-room-hour · `streaming-live-notes`

lag_words.py, real time; rebased branch 8def6ca (draft read every 0.2 s) then main 8600215 in its own worktree (every 0.5 s), PC quiet (0.3-1.4 cores before).

- rebased-streaming: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 1.2, 21.7], "turn_named_after_s_median_p90_max": [37.7, 63.4, 65.2], "first_words_shown_at_s": 6.3, "worker_cpu_cores": 1.555, "worker_peak_memory_mb": 4588, "stop_to_done_s": 7.37, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.8, 3.2], "turn_named_after_s_median_p90_max": [11.1, 29.3, 31.8], "first_words_shown_at_s": 4.7, "worker_cpu_cores": 2.533, "worker_peak_memory_mb": 4619, "stop_to_done_s": 4.28, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.2}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.7, 6.3], "turn_named_after_s_median_p90_max": [26.9, 34.5, 41.0], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.649, "worker_peak_memory_mb": 5052, "stop_to_done_s": 4.86, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.6, 2.2, 33.5], "turn_named_after_s_median_p90_max": [25.2, 33.4, 45.2], "first_words_shown_at_s": 5.9, "worker_cpu_cores": 1.654, "worker_peak_memory_mb": 5255, "stop_to_done_s": 6.45, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.5}; 03-board-room-hour {"turn_shown_after_s_median_p90_max": [0.5, 1.7, 31.5], "turn_named_after_s_median_p90_max": [24.7, 33.4, 46.0], "first_words_shown_at_s": 8.1, "worker_cpu_cores": 1.557, "worker_peak_memory_mb": 5526, "stop_to_done_s": 9.17, "wer_percent": 3.0, "wrong_speaker_percent": 0.17, "cores_busy_before": 1.5}
- main-0.2.41: 02-board-room {"turn_shown_after_s_median_p90_max": [59.6, 84.3, 86.5], "turn_named_after_s_median_p90_max": [59.6, 84.3, 86.5], "first_words_shown_at_s": 91.6, "worker_cpu_cores": 0.905, "worker_peak_memory_mb": 3779, "stop_to_done_s": 8.46, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.5}; 01-teams-call {"turn_shown_after_s_median_p90_max": [14.2, 31.1, 32.9], "turn_named_after_s_median_p90_max": [14.2, 31.1, 32.9], "first_words_shown_at_s": 17.1, "worker_cpu_cores": 1.054, "worker_peak_memory_mb": 3783, "stop_to_done_s": 2.92, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 0.7}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [29.4, 38.4, 41.9], "turn_named_after_s_median_p90_max": [29.4, 38.4, 41.9], "first_words_shown_at_s": 35.0, "worker_cpu_cores": 0.948, "worker_peak_memory_mb": 4302, "stop_to_done_s": 5.32, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 2.3}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [27.2, 36.5, 48.5], "turn_named_after_s_median_p90_max": [27.2, 36.5, 48.5], "first_words_shown_at_s": 43.0, "worker_cpu_cores": 0.925, "worker_peak_memory_mb": 4634, "stop_to_done_s": 6.09, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 3.1}; 03-board-room-hour {"turn_shown_after_s_median_p90_max": [26.7, 36.6, 48.5], "turn_named_after_s_median_p90_max": [26.7, 36.6, 48.5], "first_words_shown_at_s": 45.0, "worker_cpu_cores": 0.815, "worker_peak_memory_mb": 4784, "stop_to_done_s": 8.13, "wer_percent": 3.0, "wrong_speaker_percent": 0.17, "cores_busy_before": 0.4}
- Note: Branch: turns shown 0.5 s after they end (p90 1.7 s), first words 8.1 s, worker 1.56 cores, peak 5.5 GB, wait after Stop 9.17 s. Main: 26.7 s (p90 36.6 s), first words 45 s, 0.82 cores, 4.8 GB, 8.13 s. Speaker numbers 24.7 against 26.7 s. Transcripts and speakers identical (3.0% / 0.17%).

### Live notes streaming: streams stop between chunks at the finish (wait after Stop)

`2026-12-15-live-notes-streaming-streams-stop-between-chunks-at-the-finish-wait-after-stop` · 2026-12-15 · 02-board-room, 01-teams-call, 03-board-room-5min, 03-board-room-30min · `streaming-live-notes`

lag_words.py, real time, rebased branch with StreamingTrack.stopping (committed after 8def6ca); compare with the rebased-streaming and main-0.2.41 runs of the same night.

- rebased-stopfast: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 0.8, 11.4], "turn_named_after_s_median_p90_max": [29.5, 46.7, 48.7], "first_words_shown_at_s": 6.5, "worker_cpu_cores": 1.494, "worker_peak_memory_mb": 4525, "stop_to_done_s": 7.79, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.7, 2.2, 2.8], "turn_named_after_s_median_p90_max": [11.1, 28.9, 31.8], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 2.591, "worker_peak_memory_mb": 4592, "stop_to_done_s": 2.92, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.4}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.8, 6.5], "turn_named_after_s_median_p90_max": [26.9, 34.7, 41.2], "first_words_shown_at_s": 7.5, "worker_cpu_cores": 1.647, "worker_peak_memory_mb": 5073, "stop_to_done_s": 4.96, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.5, 23.8], "turn_named_after_s_median_p90_max": [25.0, 33.1, 45.0], "first_words_shown_at_s": 7.5, "worker_cpu_cores": 1.645, "worker_peak_memory_mb": 5618, "stop_to_done_s": 6.82, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 1.6}
- Note: Wait after Stop 7.79/2.92/4.96/6.82 s against 7.37/4.28/4.86/6.45 s before the change and 8.46/2.92/5.32/6.09 s for main: the call's extra wait gone, the rest within noise. Live delays unchanged (turns shown 0.3/0.7/0.5/0.5 s, p90 0.8/2.2/2.8/1.5 s).

### Live notes on the 30-minute board room: Kroko streaming model (rebased branch)

`2026-12-15-live-notes-on-the-30-minute-board-room-kroko-streaming-model-rebased-branch` · 2026-12-15 · 03-board-room-30min · `streaming-live-notes`

lag_words.py, real time, rebased branch 5163c5f with AFTERWORD_STREAMING_MODEL=kroko, draft read every 0.2 s.

- rebased-kroko: 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.2, 19.7], "turn_named_after_s_median_p90_max": [24.8, 32.9, 44.8], "first_words_shown_at_s": 5.7, "worker_cpu_cores": 1.002, "worker_peak_memory_mb": 5016, "stop_to_done_s": 6.29, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 0.2}
- Note: Compare: Nemotron on the same code, 30 min: turns shown 0.5 s (p90 1.5 s), 1.65 cores, wait 6.8 s; main 27.2 s, 0.93 cores, 6.1 s. Kroko's community models are CC-BY-SA.

### Cohere and Parakeet in the processing server's Linux image

`2026-12-15-cohere-and-parakeet-in-the-processing-server-s-linux-image` · 2026-12-15 · 01-teams-call, 02-board-room, real recording 15 Dec 2026

docker build -f server/Dockerfile from main d7c3939; each meeting copied fresh and run in its own container with --network none as server/jobs.py runs it (python -m app.pipeline <folder> --models /app/models --engine ...); scripts in test-data/benchmark-runs/2026-12-16-server-image-cohere

- image: afterword-server built from main d7c3939 (PyTorch 2.15.0+cu132, transformers 5.27.0, onnxruntime 1.32.0; 10.7 GB), run with no network, the server's pipeline command
- word errors percent 01-teams-call: parakeet 3.95; cohere 2.13
- word errors percent 02-board-room: parakeet 3.15; cohere 2.84
- word errors percent real recording (best-guess reference): parakeet 14.1; cohere 10.5
- hard terms right of 18, real recording: parakeet 6; cohere 13
- wrong speaker percent: parakeet 0.0; cohere 0.0
- wall seconds 02-board-room (112 s), models on the Linux volume: parakeet 36.6; cohere 119.5
- wall seconds 01-teams-call (123 s), models on the Linux volume: parakeet 43.6; cohere 171.0
- container peak memory GB (cgroup memory.peak, file cache included): parakeet 3.29-3.35; cohere 10.38-11.08
- pipeline seconds with models read from the Windows folder (first round): parakeet 01/02/real [367.9, 88.2, 57.3]; cohere 01/02/real [142.6, 126.4, 87.8]
- network attempts blocked: 0
- Note: Accuracy identical to the Windows runs of 15 Dec. Cohere works in the image with no changes.
- Note: Parakeet was 3-5x slower when the models were read from the Windows folder through Docker Desktop's file sharing; on a Docker volume it took 37-44 s, like Windows. Mount models from a Linux disk on a real server.
- Note: Peak memory as the container counts it includes the file cache of the 4 GB model: plan on about 11-12 GB for each Cohere worker. Docker here had 12 cores and 16.7 GB.

### AI word check: gpt-6-luna, fast tier, and no reasons vs as sent now

`2026-12-15-ai-word-check-gpt-6-luna-fast-tier-and-no-reasons-vs-as-sent-now` · 2026-12-15

First 30 min of 03-board-room-hour (248 lines, ~7,600 tokens), sent with main's own code (98234a1: word check at low effort, summary streamed) to OpenAI with the app's key, from this PC on 16 Dec 2026. 3 rounds, order shuffled in each; medians (ranges). The standard tier was slower than on 15 Dec (same word check: 25 s vs 15.5 s), so compare within this run only. Raw answers, scripts and summary-comparison.md: test-data/benchmark-runs/2026-12-16-ai-speed-model-and-tier.

- terra now seconds: 25.3
- terra now range: 25.3-32.7
- terra no reasons seconds: 18.0
- terra no reasons range: 16.8-18.8
- terra fast seconds: 8.6
- terra fast range: 7.6-11.0
- luna seconds: 20.3
- luna range: 18.7-21.9
- luna fast seconds: 15.6
- luna fast range: 15.5-15.8
- errors no check: 147
- errors left terra now: 119-121
- errors left terra no reasons: 116-118
- errors left terra fast: 118-122
- errors left luna: 127-131
- errors left luna fast: 126-131
- terra output tokens: 1130
- luna output tokens: 2718
- cost per check usd: terra 0.013, terra fast 0.027, luna 0.002, luna fast 0.004
- Note: Errors left are against reference.json (4,475 words). Fast tier: same model, 3x faster, double price, same accuracy. gpt-6-luna thinks about 1,800 tokens even at low effort, so it is not faster than terra on the fast tier, and it fixes fewer words. Without the reason field the check is about 7 s faster and fixes as many words or slightly more.

### AI summary: gpt-6-luna and fast tier vs as sent now, with a checklist score

`2026-12-15-ai-summary-gpt-6-luna-and-fast-tier-vs-as-sent-now-with-a-checklist-score` · 2026-12-15

First 30 min of 03-board-room-hour (248 lines, ~7,600 tokens), sent with main's own code (98234a1: word check at low effort, summary streamed) to OpenAI with the app's key, from this PC on 16 Dec 2026. 3 rounds, order shuffled in each; medians (ranges). The standard tier was slower than on 15 Dec (same word check: 25 s vs 15.5 s), so compare within this run only. Raw answers, scripts and summary-comparison.md: test-data/benchmark-runs/2026-12-16-ai-speed-model-and-tier.

- terra now seconds: 29.1
- terra now range: 19.1-37.9
- terra fast seconds: 10.0
- terra fast range: 9.1-11.7
- luna seconds: 18.8
- luna range: 18.6-23.6
- luna fast seconds: 16.8
- luna fast range: 15.4-16.8
- first text seconds: terra 5.5, terra fast 3.3, luna 13.1, luna fast 10.5
- checklist of 50: terra 46 (44,47,46), terra fast 46 (46,48,46), luna 42 (43,42,41), luna fast 42 (42,39,42)
- decisions of 12: terra 12,12,12; terra fast 12,12,12; luna 12,11,11; luna fast 11,11,11
- actions of 20: terra 20,20,20; terra fast 20,20,20; luna 17,17,18; luna fast 17,16,17
- cost per summary usd: terra 0.015, terra fast 0.031, luna 0.002, luna fast 0.004
- Note: Checklist: 12 decisions, 20 actions, 18 facts from the reference transcript, matched by patterns (score_summaries.py); 4 of the 12 summaries also read in full against the reference. Both terra settings gave every decision and action in every run. gpt-6-luna left out 2-4 actions a run and made small mistakes in who does what (for example James testing the air conditioning; Helen giving the auditors the schedule). No invented figures found in any summary.

### AI word check accuracy: planted misspellings of names and terms, not told and told the earlier corrections

`2026-12-15-ai-word-check-accuracy-planted-misspellings-of-names-and-terms-not-told-and-told-the-earlier-corrections` · 2026-12-15 · 03-board-room-hour

scripts/score_word_check.py on the first 30 minutes of 03-board-room-hour (248 lines) with --told both: 25 names and terms misspelled the way a speech engine mishears them (seed 1, half of each term's appearances; 15 marked as unsure words, 10 as sure), sent as the app sends a word check to OpenAI gpt-6.1-terra with the app's own key, one request each. 'Told' adds the planted pairs as corrections learned in earlier meetings (app/learned_words.py). Other corrections are judged one at a time against reference.json.

- lines: 248
- reference words: 4475
- word errors before planting: 147
- word errors after planting: 176
- service: openai gpt-6.1-terra
- runs:

| run | planted | caught | caught unsure | planted unsure | caught sure | changed to something else | missed | other corrections helpful | other corrections neutral | other corrections harmful | word errors after check | seconds | input tokens | output tokens | word error rate after check | missed examples |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| not told | 25 | 22 | 14 | 15 | 8 | 0 | 3 | 24 | 4 | 0 | 125 | 42.4 | 7718 | 1517 | 2.79% | harbour line (should be Harbourline); Castrol (should be Kestrel); Tong (should be Tom) |
| told | 25 | 24 | 15 | 15 | 9 | 0 | 1 | 24 | 4 | 0 | 121 | 23.1 | 7819 | 1230 | 2.70% | Tong (should be Tom) |

- Note: First accuracy test of the word check. Not told, it caught 22 of 25 planted errors and made no harmful change; 24 of its other 28 corrections fixed real engine errors and 4 changed nothing the score counts. Told the pairs, it caught 24 of 25 for about 100 more input tokens. One request each, so the seconds are single readings (the service varied from 23 to 42 s that hour).
- Note: Synthetic voices and planted errors: real meetings will be harder. The one error missed both times, 'Tong' for Tom, was planted as a word the engine was sure of.

### Summary faithfulness on the three test meetings: the default prompt, each statement checked against the transcript

`2026-12-15-summary-faithfulness-on-the-three-test-meetings-the-default-prompt-each-statement-checked-against-the-transcript` · 2026-12-15 · 01-teams-call, 02-board-room, 03-board-room-hour

scripts/summary_check.py: the summary cut into numbered statements and each one judged against the transcript by a second request to the same service; --plant adds made-up statements to measure the check

- service: openai
- model: gpt-6.1-terra
- own prompt: False
- summaries: 6
- statements: 167
- not in transcript: 0
- wrong detail: 0
- not judged: 0
- decisions and actions: 99
- decisions and actions not in transcript: 0
- decisions and actions wrong detail: 0
- left out: 19
- planted: 24
- planted caught: 24
- tokens: requests 12; input tokens 82721; output tokens 14663
- meetings:

| meeting | run | statements | not in transcript | wrong detail | not judged | decisions and actions | decisions and actions not in transcript | decisions and actions wrong detail | left out | planted | planted caught |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call | 1 | 17 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 4 | 4 |
| 01-teams-call | 2 | 18 | 0 | 0 | 0 | 7 | 0 | 0 | 0 | 4 | 4 |
| 02-board-room | 1 | 15 | 0 | 0 | 0 | 8 | 0 | 0 | 0 | 4 | 4 |
| 02-board-room | 2 | 14 | 0 | 0 | 0 | 7 | 0 | 0 | 0 | 4 | 4 |
| 03-board-room-hour | 1 | 51 | 0 | 0 | 0 | 35 | 0 | 0 | 11 | 4 | 4 |
| 03-board-room-hour | 2 | 52 | 0 | 0 | 0 | 34 | 0 | 0 | 8 | 4 | 4 |

- Note: Synthetic test meetings, speakers unnamed (Speaker 1, 2...). Two summaries written for each meeting. Four made-up statements planted in each summary before the check, to measure the check itself.

### Summary faithfulness on the three test meetings: a prompt that asks for every decision and action item, however small

`2026-12-15-summary-faithfulness-on-the-three-test-meetings-a-prompt-that-asks-for-every-decision-and-action-item-however-small` · 2026-12-15 · 01-teams-call, 02-board-room, 03-board-room-hour

scripts/summary_check.py: the summary cut into numbered statements and each one judged against the transcript by a second request to the same service; --plant adds made-up statements to measure the check

- service: openai
- model: gpt-6.1-terra
- own prompt: True
- summaries: 6
- statements: 301
- not in transcript: 0
- wrong detail: 0
- not judged: 0
- decisions and actions: 224
- decisions and actions not in transcript: 0
- decisions and actions wrong detail: 0
- left out: 2
- planted: 24
- planted caught: 24
- tokens: requests 12; input tokens 85475; output tokens 17326
- meetings:

| meeting | run | statements | not in transcript | wrong detail | not judged | decisions and actions | decisions and actions not in transcript | decisions and actions wrong detail | left out | planted | planted caught |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01-teams-call | 1 | 23 | 0 | 0 | 0 | 12 | 0 | 0 | 0 | 4 | 4 |
| 01-teams-call | 2 | 20 | 0 | 0 | 0 | 10 | 0 | 0 | 0 | 4 | 4 |
| 02-board-room | 1 | 21 | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 4 | 4 |
| 02-board-room | 2 | 20 | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 4 | 4 |
| 03-board-room-hour | 1 | 115 | 0 | 0 | 0 | 94 | 0 | 0 | 0 | 4 | 4 |
| 03-board-room-hour | 2 | 102 | 0 | 0 | 0 | 82 | 0 | 0 | 2 | 4 | 4 |

- Note: Synthetic test meetings only. The prompt is the default with one sentence added under Decisions and one under Action items: go through the transcript from start to finish and leave none out, however small. Compare with the default prompt's entry of the same day.
- Note: The summaries were about 40% longer: 01 and 02 about 370 words (default prompt 250-300); the hour meeting 1,918 and 2,004 words (default 1,364 and 1,315), with 25-30 decisions and 57-63 action items (default 10-11 and 24). Prompt file: scratchpad prompt-every-item.txt. Not adopted: the length is the user's choice.

### Known voices named in later meetings: the three test meetings

`2026-12-15-known-voices-named-in-later-meetings-the-three-test-meetings` · 2026-12-15 · 01-teams-call, 02-board-room, 03-board-room-hour

scripts/known_voices.py: each meeting processed once; for every ordered pair, the first meeting's voices saved under their true names and the later meeting's voices put to voiceprints.match_people

- threshold: 0.7
- margin: 0.15
- meetings: ["01-teams-call", "02-board-room", "03-board-room-hour"]
- attendees given: named right 22; named wrong 0; known left unnamed 0; new left unnamed 6; new given a name 0; too little speech 0; known voices 22; known named right share 1.0; new voices 6; wrong names 0
- no attendees: named right 22; named wrong 0; known left unnamed 0; new left unnamed 6; new given a name 0; too little speech 0; known voices 22; known named right share 1.0; new voices 6; wrong names 0
- pairs:

| first | later | attendees given | no attendees |
|---|---|---|---|
| 01-teams-call | 02-board-room | {"known_people": ["Alex", "Mei", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 2, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 23.9, "met_before": true, "own_score": 0.972, "best_other_score": 0.258, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 19.5, "met_before": true, "own_score": 0.944, "best_other_score": 0.203, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "James", "seconds": 17.3, "met_before": false, "own_score": null, "best_other_score": 0.151, "named": null, "group": "new_left_unnamed"}, {"voice": "S4", "really": "Helen", "seconds": 15.7, "met_before": false, "own_score": null, "best_other_score": 0.381, "named": null, "group": "new_left_unnamed"}, {"voice": "S5", "really": "Tom", "seconds": 13.9, "met_before": true, "own_score": 0.918, "best_other_score": 0.056, "named": "Tom", "group": "named_right"}]} | {"known_people": ["Alex", "Mei", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 2, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 23.9, "met_before": true, "own_score": 0.972, "best_other_score": 0.258, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 19.5, "met_before": true, "own_score": 0.944, "best_other_score": 0.203, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "James", "seconds": 17.3, "met_before": false, "own_score": null, "best_other_score": 0.151, "named": null, "group": "new_left_unnamed"}, {"voice": "S4", "really": "Helen", "seconds": 15.7, "met_before": false, "own_score": null, "best_other_score": 0.381, "named": null, "group": "new_left_unnamed"}, {"voice": "S5", "really": "Tom", "seconds": 13.9, "met_before": true, "own_score": 0.918, "best_other_score": 0.056, "named": "Tom", "group": "named_right"}]} |
| 01-teams-call | 03-board-room-hour | {"known_people": ["Alex", "Mei", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 2, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.942, "best_other_score": 0.264, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "James", "seconds": 30.0, "met_before": false, "own_score": null, "best_other_score": 0.175, "named": null, "group": "new_left_unnamed"}, {"voice": "S3", "really": "Helen", "seconds": 30.0, "met_before": false, "own_score": null, "best_other_score": 0.348, "named": null, "group": "new_left_unnamed"}, {"voice": "S4", "really": "Tom", "seconds": 30.0, "met_before": true, "own_score": 0.911, "best_other_score": 0.06, "named": "Tom", "group": "named_right"}, {"voice": "S5", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.906, "best_other_score": 0.189, "named": "Priya", "group": "named_right"}]} | {"known_people": ["Alex", "Mei", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 2, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.942, "best_other_score": 0.264, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "James", "seconds": 30.0, "met_before": false, "own_score": null, "best_other_score": 0.175, "named": null, "group": "new_left_unnamed"}, {"voice": "S3", "really": "Helen", "seconds": 30.0, "met_before": false, "own_score": null, "best_other_score": 0.348, "named": null, "group": "new_left_unnamed"}, {"voice": "S4", "really": "Tom", "seconds": 30.0, "met_before": true, "own_score": 0.911, "best_other_score": 0.06, "named": "Tom", "group": "named_right"}, {"voice": "S5", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.906, "best_other_score": 0.189, "named": "Priya", "group": "named_right"}]} |
| 02-board-room | 01-teams-call | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 1, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.972, "best_other_score": 0.132, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.944, "best_other_score": 0.381, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "Tom", "seconds": 4.8, "met_before": true, "own_score": 0.918, "best_other_score": 0.146, "named": "Tom", "group": "named_right"}, {"voice": "S4", "really": "Mei", "seconds": 24.0, "met_before": false, "own_score": null, "best_other_score": 0.258, "named": null, "group": "new_left_unnamed"}]} | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 1, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.972, "best_other_score": 0.132, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.944, "best_other_score": 0.381, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "Tom", "seconds": 4.8, "met_before": true, "own_score": 0.918, "best_other_score": 0.146, "named": "Tom", "group": "named_right"}, {"voice": "S4", "really": "Mei", "seconds": 24.0, "met_before": false, "own_score": null, "best_other_score": 0.258, "named": null, "group": "new_left_unnamed"}]} |
| 02-board-room | 03-board-room-hour | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 5, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 0, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.947, "best_other_score": 0.139, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "James", "seconds": 30.0, "met_before": true, "own_score": 0.951, "best_other_score": 0.253, "named": "James", "group": "named_right"}, {"voice": "S3", "really": "Helen", "seconds": 30.0, "met_before": true, "own_score": 0.849, "best_other_score": 0.374, "named": "Helen", "group": "named_right"}, {"voice": "S4", "really": "Tom", "seconds": 30.0, "met_before": true, "own_score": 0.961, "best_other_score": 0.198, "named": "Tom", "group": "named_right"}, {"voice": "S5", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.939, "best_other_score": 0.438, "named": "Priya", "group": "named_right"}]} | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 5, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 0, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.947, "best_other_score": 0.139, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "James", "seconds": 30.0, "met_before": true, "own_score": 0.951, "best_other_score": 0.253, "named": "James", "group": "named_right"}, {"voice": "S3", "really": "Helen", "seconds": 30.0, "met_before": true, "own_score": 0.849, "best_other_score": 0.374, "named": "Helen", "group": "named_right"}, {"voice": "S4", "really": "Tom", "seconds": 30.0, "met_before": true, "own_score": 0.961, "best_other_score": 0.198, "named": "Tom", "group": "named_right"}, {"voice": "S5", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.939, "best_other_score": 0.438, "named": "Priya", "group": "named_right"}]} |
| 03-board-room-hour | 01-teams-call | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 1, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.942, "best_other_score": 0.134, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.906, "best_other_score": 0.348, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "Tom", "seconds": 4.8, "met_before": true, "own_score": 0.911, "best_other_score": 0.134, "named": "Tom", "group": "named_right"}, {"voice": "S4", "really": "Mei", "seconds": 24.0, "met_before": false, "own_score": null, "best_other_score": 0.264, "named": null, "group": "new_left_unnamed"}]} | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 3, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 1, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 30.0, "met_before": true, "own_score": 0.942, "best_other_score": 0.134, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 30.0, "met_before": true, "own_score": 0.906, "best_other_score": 0.348, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "Tom", "seconds": 4.8, "met_before": true, "own_score": 0.911, "best_other_score": 0.134, "named": "Tom", "group": "named_right"}, {"voice": "S4", "really": "Mei", "seconds": 24.0, "met_before": false, "own_score": null, "best_other_score": 0.264, "named": null, "group": "new_left_unnamed"}]} |
| 03-board-room-hour | 02-board-room | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 5, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 0, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 23.9, "met_before": true, "own_score": 0.947, "best_other_score": 0.139, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 19.5, "met_before": true, "own_score": 0.939, "best_other_score": 0.374, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "James", "seconds": 17.3, "met_before": true, "own_score": 0.951, "best_other_score": 0.192, "named": "James", "group": "named_right"}, {"voice": "S4", "really": "Helen", "seconds": 15.7, "met_before": true, "own_score": 0.849, "best_other_score": 0.438, "named": "Helen", "group": "named_right"}, {"voice": "S5", "really": "Tom", "seconds": 13.9, "met_before": true, "own_score": 0.961, "best_other_score": 0.175, "named": "Tom", "group": "named_right"}]} | {"known_people": ["Alex", "Helen", "James", "Priya", "Tom"], "counts": {"named_right": 5, "named_wrong": 0, "known_left_unnamed": 0, "new_left_unnamed": 0, "new_given_a_name": 0, "too_little_speech": 0}, "voices": [{"voice": "S1", "really": "Alex", "seconds": 23.9, "met_before": true, "own_score": 0.947, "best_other_score": 0.139, "named": "Alex", "group": "named_right"}, {"voice": "S2", "really": "Priya", "seconds": 19.5, "met_before": true, "own_score": 0.939, "best_other_score": 0.374, "named": "Priya", "group": "named_right"}, {"voice": "S3", "really": "James", "seconds": 17.3, "met_before": true, "own_score": 0.951, "best_other_score": 0.192, "named": "James", "group": "named_right"}, {"voice": "S4", "really": "Helen", "seconds": 15.7, "met_before": true, "own_score": 0.849, "best_other_score": 0.438, "named": "Helen", "group": "named_right"}, {"voice": "S5", "really": "Tom", "seconds": 13.9, "met_before": true, "own_score": 0.961, "best_other_score": 0.175, "named": "Tom", "group": "named_right"}]} |

- lowest score against own voice: 0.849
- highest score against another voice: 0.438
- Note: Synthetic (text-to-speech) voices only, so this shows the matching works, not how it does on real people's voices. Processed copies from the same day's run were reused.

### Recording killed part way: how much survives

`2026-12-15-recording-killed-part-way-how-much-survives` · 2026-12-15

10 recordings made with the app's own Recorder from two made-up devices sending a tone in real time (20 ms blocks), each killed with TerminateProcess at a random moment 6-40 s in; then audio.unfinished and audio.repair as the app runs them at start, and the sound recovered compared with how long it had been recording. Script: scratchpad kill_test.py.

- recordings killed: 10
- killed after seconds: 6-40, at random
- tracks recovered: 20 of 20
- meeting details kept: 10 of 10
- sound lost seconds median: 0.05
- sound lost seconds worst: 0.08
- Note: A crash or End task, not a power cut: Windows still writes what was handed to it. Sleep and a real full disk not tested. Before this branch such a meeting waited for a click; it is now processed by itself at the next start.

### Recording follows a change of default output device

`2026-12-15-recording-follows-a-change-of-default-output-device` · 2026-12-15

SystemSource on this PC's real devices (Jabra Link 370 as default and three other outputs): the default-device id asked of Windows 100 times, then a change of default simulated so follow_default reopens the sound library and opens the other device beside the old one. No sound was playing. Script: scratchpad follow_real.py.

- asking windows for the default device ms: 11
- follow to another real device seconds: 0.588
- open the same device again seconds: 0.57
- streams open after following: 2
- stop seconds: 0.059
- Note: A real change of default during a Teams call, and the resampling of real sound from the second device, not tested here.

### Hand corrections made to the meetings on this PC

`2026-12-15-hand-corrections-made-to-the-meetings-on-this-pc` · 2026-12-15

scripts/correction_effort.py on this PC's own app data: transcript.raw.json against transcript.json for each meeting; counts only, no words or names read out.

- meetings: 13
- words: 11462
- hand edits: 36
- hand edits per 1000 words: 3.1
- ai corrections kept: 0
- voices: 30
- voices that kept the apps name: 15
- voices whose name was changed: 0
- voices named by hand: 8
- voices left unnamed: 7
- Note: Mostly short test and synthetic meetings, so a first reading, not a measure of real use. Run again on a computer used for real meetings.

### From noticing a Teams meeting to recording sound

`2026-12-15-from-noticing-a-teams-meeting-to-recording-sound` · 2026-12-15

What record_view.start does, step by step, on this PC's real devices (Jabra Link 370), 5 rounds; the microphone opened for 1 s a round and its sound thrown away. Plus 300 Teams probes. Script: scratchpad start_latency.py.

- detection to first microphone sound seconds median: 1.58
- detection to first microphone sound seconds worst: 4.1
- rescan microphones ms: 416
- list output devices ms: 359
- open output device ms: 381
- make two track files ms: 103
- first microphone sound after start ms: 214
- teams detector debounce seconds: 0.3
- teams probe ms each 10 a second: 0.12
- Note: Worst round was the first (cold, PC busy with other sessions' tests). Add the detector's 0.3 s wait. How often real Teams meetings are missed cannot be measured without real meetings.

### Time for the app to open

`2026-12-15-time-for-the-app-to-open` · 2026-12-15

python -m app.main with QT_QPA_PLATFORM=offscreen and a scratch data folder of 5 demo meetings, timed from process start to the first drawn window, 5 runs. Script: scratchpad start_time.py.

- app open seconds warm: 1.7-1.8
- app open seconds first run: 3.5
- qt seconds: 0.18
- app code seconds: 0.6-0.74
- build window seconds: 0.78
- first draw seconds: 0.15
- speech models loaded at start: none (no torch or onnxruntime)
- Note: On a 6-core desktop; a laptop will be slower. Install time and model download not measured (install.bat says 10-30 min for about 4.5 GB).

### Cost of refreshing the live notes while recording

`2026-12-15-cost-of-refreshing-the-live-notes-while-recording` · 2026-12-15

The record view's live-notes refresh run on an hour-long draft (8,889 words), offscreen, 50 times. Script: scratchpad notes_cost.py.

- draft words: 8889
- one refresh ms: 3.3
- share of one core at 4 refreshes a second percent: 1.3
- Note: Not a problem at 4 refreshes a second.

### Does the live-notes worker disturb a call on a small laptop (busy PC, not conclusive)

`2026-12-15-does-the-live-notes-worker-disturb-a-call-on-a-small-laptop-busy-pc-not-conclusive` · 2026-12-15 · 01-teams-call

Everything limited to 4 logical processors. A stand-in call at normal priority: a thread that wants to run every 10 ms (as a sound thread does) and notes how late each run is, with or without 3 programs working flat out (video). The live-notes worker run as the app runs it (LiveFeed, below normal), fed the meeting at meeting speed. Four rounds of 123 s. Script: scratchpad call_load.py.

- logical processors allowed: 4
- other programs cores busy at start: 9.8
- ticks over 20 ms late of 12320 call alone: 24
- ticks over 20 ms late of 12320 call with worker: 197
- ticks over 20 ms late of 12320 busy call alone: 664
- ticks over 20 ms late of 12320 busy call with worker: 949
- late ms p99 call alone / with worker: 6.5 / 25.1
- late ms p99 busy call alone / with worker: 34.8 / 48.4
- burner work per second busy alone / with worker: 4796 / 4834
- worker cores quiet / busy: 0.85 / 0.11
- worker peak memory mb quiet / busy: 3396 / 2529
- notes reached seconds of 123 quiet: 70.0
- notes reached busy: none written
- notes sound dropped: False
- Note: NOT CONCLUSIVE: other sessions' test suites were using about 10 of the 12 logical processors, including the 4 used here, so the rounds are mixed with their load. Read only the direction: more late ticks with the worker (24 -> 197), the busy programs got as much done with it (4796 vs 4834), and a starved worker wrote no notes rather than slowing the call. Run again on a quiet PC.
- Note: Run again on a quiet PC: see the quiet-PC entry of the same day.

### Live notes first words, worker started at Record against one standing by

`2026-12-16-live-notes-first-words-worker-started-at-record-against-one-standing-by` · 2026-12-16 · 02-board-room (mic track, first 45 s, played in real time)

time_first_words.py (scratch): LiveFeed on the real models, board-room mode; cold starts the worker at Record, warm takes over a live_feed.Standby that had reported standing by and waited 2 s more; first-word time is when live/draft.json first held words, minus the first word's start in the recording

- warm shown after record s: [2.91, 2.91, 2.91]
- warm after said s: [1.23, 1.23, 1.23]
- cold after said s: [5.34, 6.73, 8.23]
- standby working set gb: 0.73
- standby ready after s: [3.81, 7.01, 5.83, 6.14]
- first word said at s: 1.68
- standby private gb: 1.05
- cold shown after record s: [7.02, 8.41, 9.91]
- Note: Three runs each, build PC, under load from other sessions. The streaming model needs sherpa-onnx, which the shared dev venv lacked: it was put on PYTHONPATH from a scratch folder; without it both fall back to the quick draft (13-20 s).
- Note: Standby memory measured once, 5 s after it reported standing by: process tree working set and private bytes.

### Summary check, draft-minutes layout on the board-room test meetings

`2026-12-16-summary-check-draft-minutes-layout-on-the-board-room-test-meetings` · 2026-12-16 · 02-board-room, 03-board-room-hour

scripts/summary_check.py (from branch capture-reliability-metrics, not yet merged) --make --plant --runs 2 with summary.FORMAL_PROMPT as the prompt file: each summary cut into numbered statements and judged against the transcript by a second request to the same service

- service: openai
- model: gpt-6.1-terra
- own prompt: True
- summaries: 4
- statements: 330
- not in transcript: 0
- wrong detail: 6
- not judged: 0
- decisions and actions: 64
- decisions and actions not in transcript: 0
- decisions and actions wrong detail: 3
- left out: 13
- planted: 16
- planted caught: 16
- tokens: requests 8; input tokens 79207; output tokens 20409
- meetings:

| meeting | run | statements | not in transcript | wrong detail | not judged | decisions and actions | decisions and actions not in transcript | decisions and actions wrong detail | left out | planted | planted caught |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 02-board-room | 1 | 29 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 4 | 4 |
| 02-board-room | 2 | 26 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 4 | 4 |
| 03-board-room-hour | 1 | 141 | 0 | 3 | 0 | 27 | 0 | 1 | 8 | 4 | 4 |
| 03-board-room-hour | 2 | 134 | 0 | 3 | 0 | 27 | 0 | 2 | 5 | 4 | 4 |

- Note: Compare: default prompt on 01+02+03, 2 runs (the other session's record): 0 of 167 invented, 0 wrong details, 19 left out, all from the hour meeting (8 and 11). Draft minutes on the hour meeting: 8 and 5 left out.
- Note: 4 of the 6 wrong details were judgement calls; 2 said no vote counts were recorded where an informal tally of two each was. The prompt now says to give an informal tally and never to write that no votes were counted unless the transcript shows it (not yet re-measured).

### Does the live-notes worker disturb a call on a small laptop (quiet PC)

`2026-12-16-does-the-live-notes-worker-disturb-a-call-on-a-small-laptop-quiet-pc` · 2026-12-16 · 01-teams-call

As the busy-PC run of the same day, on processors 8-11 with the PC otherwise nearly idle: everything limited to 4 logical processors; a stand-in call at normal priority (a thread that wants to run every 10 ms, and 3 programs working flat out in the busy rounds); the live-notes worker run as the app runs it (LiveFeed, below normal priority), fed the meeting at meeting speed. Four rounds of 123 s. Script: scratchpad call_load.py --first-cpu 8.

- logical processors allowed: 4 (processors 8-11)
- other programs cores busy at start: 1.7
- ticks over 20 ms late of 12320 call alone: 3
- ticks over 20 ms late of 12320 call with worker: 8
- ticks over 20 ms late of 12320 busy call alone: 71
- ticks over 20 ms late of 12320 busy call with worker: 9
- late ms p99 call alone / with worker: 0.79 / 0.71
- late ms p99 busy call alone / with worker: 15.8 / 7.1
- late ms worst call alone / with worker: 28.2 / 41.1
- burner work per second busy alone / with worker: 6613 / 6846
- worker cores quiet / busy: 1.67 / 0.11
- worker peak memory mb quiet / busy: 3538 / 2529
- notes reached seconds of 123 quiet: 108.6
- notes reached busy: none written
- notes sound dropped: False
- Note: The worker does not disturb the call: late ticks 3 vs 8 of 12,320 when quiet, and the busy programs got as much done with it (6613 vs 6846 a second). The differences in the busy rounds are noise. On a busy 2-core laptop the worker got 0.11 of a core and wrote no live notes at all: low priority protects the call, but the notes stop without saying so. On a quiet one it used 1.67 cores and the notes kept up to 108.6 of 123 s (the end is written after Stop).
- Note: Replaces the busy-PC run of the same day, which other sessions' tests had mixed up.

### Summary check, draft-minutes layout after the tally change, hour meeting

`2026-12-16-summary-check-draft-minutes-layout-after-the-tally-change-hour-meeting` · 2026-12-16 · 03-board-room-hour

As the draft-minutes check of the same day: scripts/summary_check.py --make --plant --runs 2 with summary.FORMAL_PROMPT, now asking for any informal tally and never to write that no votes were counted unless the transcript shows it

- service: openai
- model: gpt-6.1-terra
- own prompt: True
- summaries: 2
- statements: 333
- not in transcript: 0
- wrong detail: 4
- not judged: 0
- decisions and actions: 30
- decisions and actions not in transcript: 0
- decisions and actions wrong detail: 1
- left out: 13
- planted: 8
- planted caught: 8
- tokens: requests 4; input tokens 74391; output tokens 16452
- meetings:

| meeting | run | statements | not in transcript | wrong detail | not judged | decisions and actions | decisions and actions not in transcript | decisions and actions wrong detail | left out | planted | planted caught |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 03-board-room-hour | 1 | 156 | 0 | 3 | 0 | 30 | 0 | 1 | 6 | 4 | 4 |
| 03-board-room-hour | 2 | 177 | 0 | 1 | 0 | 0 | 0 | 0 | 7 | 4 | 4 |

- Note: Before the change, the hour meeting: 6 wrong details (2 of them 'no vote counts were recorded' beside a stated two-each tally), 13 left out. After: 4 wrong details, none about votes; the team-day choice is given as decided by Alex's casting vote; 13 left out (6 and 7).
- Note: Run 2's headings did not match the check's 'decisions' and 'action items' names, so its decisions-and-action-items counts are 0; its other counts stand.

### Live notes with punctuation on a fully busy PC (other sessions' load), real time

`2026-12-16-live-notes-with-punctuation-on-a-fully-busy-pc-other-sessions-load-real-time` · 2026-12-16 · 02-board-room · `streaming-live-notes`

lag_words.py, real time, branch live-notes-followup after rebase onto 3013431; other programs kept all 12 logical cores busy before and during the run.

- followup-loaded: 02-board-room {"turn_shown_after_s_median_p90_max": [12.5, 23.7, 23.7], "turn_named_after_s_median_p90_max": [null, null, null], "first_words_shown_at_s": 51.4, "worker_cpu_cores": 0.271, "worker_peak_memory_mb": 4531, "stop_to_done_s": 96.38, "wer_percent": 3.15, "wrong_speaker_percent": 0.0, "cores_busy_before": 12.0}
- Note: A sanity run only: the worker got 0.27 cores, turns shown 12.5 s (p90 23.7 s), first words 51 s, wait after Stop 96 s, the same as the 10-core busy test. The draft carried how far the notes had got (heard 112 s at the end), which is what the busy note reads. A quiet-PC run is still to do.

### Live notes punctuation: a punctuation model for the streaming words, the January Nemotron checkpoint, and safer stream restarts (replays)

`2026-12-16-live-notes-punctuation-a-punctuation-model-for-the-streaming-words-the-january-nemotron-checkpoint-and-safer-stream-restarts-replays` · 2026-12-16 · real recording 15 Dec 2026, 01-teams-call, 02-board-room · `streaming-live-notes`

stream_sim_app.py driving app.pipeline.streaming (branch live-notes-followup), 1 thread; sentence ends scored with punct_score.py against the references' punctuation; the January checkpoint (HF branch nemotron-speech-streaming-jan2026) re-exported at 560 ms with sherpa-onnx's export steps (test-data/model-trials/nemo-export/export_jan.py).

- measure: Replays (stream_sim_app.py, app's StreamingTrack, 1 thread) on the real recording / Teams call / board room. Sentence-end F1: live text's . ? ! after the same words as the reference (punct_score.py); word errors as score_sim.py.
- current model (Nemotron EN, April export, 560 ms), as given: sentence end f1 {"real": 0.67, "call mic": 0.43, "call system": 0.52, "board": 0.52}; word errors percent {"real": 16.4, "call": 7.3, "board": 4.1}
- current model + punctuation model (streaming.Punctuator, sentence ends only): sentence end f1 {"real": 0.56, "call mic": 0.71, "call system": 0.72, "board": 0.7}; word errors percent {"real": 16.4, "call": 7.3, "board": 4.1}; processor work per audio second {"real": 0.026, "call": 0.044, "board": 0.027}
- punctuation model with its commas and capitals too (not kept): capitals right {"real": 0.888, "board": 0.905}; note capitals wrong mid-sentence ('the office Move', 'Will Be')
- January 2026 checkpoint, sherpa-onnx export 1120 ms: sentence end f1 {"real": 0.4, "call mic": 0.56, "call system": 0.81, "board": 0.95}; word errors percent {"real": 15.9, "call": 8.5, "board": 6.9}
- January 2026 checkpoint, own export 560 ms (nemo-export/export jan.py): sentence end f1 {"real": 0.5, "call mic": 0.5, "call system": 0.76, "board": 0.94}; word errors percent {"real": 17.7, "call": 7.9, "board": 6.6}
- restart fault found: A stream was begun again once the last word given was 2 s old; with the January export one restart fell mid-speech and the words the old stream still held were lost ('and we'd like volunteers for the support' gone). Now: after 0.5 s of quiet on the track, new stream's words matched to the old stream's last ones by text. Current model's errors unchanged or better (board 4.4 -> 4.1%, real 19.1 -> 16.4%).
- Note: Kept: the punctuation model's sentence ends (F1 0.43-0.52 -> 0.70-0.72 on the call and board room, 0.67 -> 0.56 on the real recording, which one person reads and was already punctuated), for 2-4% of a core; word errors unchanged. Not kept: its commas and capitals; the January checkpoint (better punctuation on the board room, but 6.6-6.9% word errors there against 4.1%).

### Live notes with full stops, safer restarts and the busy note (PR #161) in real time

`2026-12-16-live-notes-with-full-stops-safer-restarts-and-the-busy-note-pr-161-in-real-time` · 2026-12-16 · 02-board-room, 01-teams-call, 03-board-room-5min · `streaming-live-notes`

lag_words.py, real time, draft read every 0.2 s, branch live-notes-followup (before merging the standby worker); rebased-stopfast is the same night's run of the code without these changes. The 5-minute meeting was played twice: the first run fell while other programs kept 9-12 of the 12 cores busy.

- rebased-stopfast: 02-board-room {"turn_shown_after_s_median_p90_max": [0.3, 0.8, 11.4], "turn_named_after_s_median_p90_max": [29.5, 46.7, 48.7], "first_words_shown_at_s": 6.5, "worker_cpu_cores": 1.494, "worker_peak_memory_mb": 4525, "stop_to_done_s": 7.79, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.3}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.7, 2.2, 2.8], "turn_named_after_s_median_p90_max": [11.1, 28.9, 31.8], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 2.591, "worker_peak_memory_mb": 4592, "stop_to_done_s": 2.92, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.4}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.5, 2.8, 6.5], "turn_named_after_s_median_p90_max": [26.9, 34.7, 41.2], "first_words_shown_at_s": 7.5, "worker_cpu_cores": 1.647, "worker_peak_memory_mb": 5073, "stop_to_done_s": 4.96, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 0.4}; 03-board-room-30min {"turn_shown_after_s_median_p90_max": [0.5, 1.5, 23.8], "turn_named_after_s_median_p90_max": [25.0, 33.1, 45.0], "first_words_shown_at_s": 7.5, "worker_cpu_cores": 1.645, "worker_peak_memory_mb": 5618, "stop_to_done_s": 6.82, "wer_percent": 2.55, "wrong_speaker_percent": 0.34, "cores_busy_before": 1.6}
- followup-quiet: 02-board-room {"turn_shown_after_s_median_p90_max": [0.5, 2.2, 3.8], "turn_named_after_s_median_p90_max": [23.7, 32.7, 32.7], "first_words_shown_at_s": 7.3, "worker_cpu_cores": 1.581, "worker_peak_memory_mb": 4625, "stop_to_done_s": 8.24, "wer_percent": 3.79, "wrong_speaker_percent": 0.0, "cores_busy_before": 1.6}; 01-teams-call {"turn_shown_after_s_median_p90_max": [0.6, 1.3, 12.6], "turn_named_after_s_median_p90_max": [12.2, 33.6, 45.3], "first_words_shown_at_s": 7.1, "worker_cpu_cores": 2.65, "worker_peak_memory_mb": 4662, "stop_to_done_s": 3.47, "wer_percent": 3.95, "wrong_speaker_percent": 0.0, "cores_busy_before": 5.2}; 03-board-room-5min {"turn_shown_after_s_median_p90_max": [5.5, 35.6, 48.1], "turn_named_after_s_median_p90_max": [35.3, 47.2, 49.9], "first_words_shown_at_s": 8.1, "worker_cpu_cores": 1.778, "worker_peak_memory_mb": 5077, "stop_to_done_s": 6.49, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 1.9}
- followup-quiet-2: 03-board-room-5min {"turn_shown_after_s_median_p90_max": [0.6, 2.8, 37.8], "turn_named_after_s_median_p90_max": [28.0, 37.8, 51.4], "first_words_shown_at_s": 10.7, "worker_cpu_cores": 1.685, "worker_peak_memory_mb": 5142, "stop_to_done_s": 4.6, "wer_percent": 2.25, "wrong_speaker_percent": 6.93, "cores_busy_before": 4.2}
- Note: Turns shown 0.5/0.6 s after they end on the board room and call (p90 2.2/1.3 s; before 0.3/0.7 s, p90 0.8/2.2 s), first words 7.1-7.3 s, worker 1.58/2.65 cores, wait after Stop 8.2/3.5 s; transcripts and speakers identical. 5-minute meeting: first run 5.5 s (p90 35.6 s) with speaker numbers late too (35 s), under the other load; repeat 0.6 s (p90 2.8 s, one turn at 37.8 s), speaker numbers 28 s, 1.69 cores, wait 4.6 s: as before the change.

### Summaries by meeting length: decisions and tasks left out, with and without asking for every one

`2026-12-16-summaries-by-meeting-length-decisions-and-tasks-left-out-with-and-without-asking-for-every-one` · 2026-12-16 · 03-board-room-hour and its first 15, 20, 30 and 45 minutes

scripts/summary_check.py --make --plant on the hour test meeting and on copies of its transcript cut to its first 15, 20, 30 and 45 minutes, gpt-6.1-terra, the app's general layout (meeting_kind found it general), 2 summaries each way (4 without at 30 min). 'with' adds summary.EVERY_ITEM to the prompt. The hour 'without' runs are the default-prompt entry of the same day. Each figure lists the runs.

- 15 min: left out without 1, 2; not in transcript without 0, 0; words without 640, 687; wrong detail without 0, 0
- 20 min: left out without 3, 2; not in transcript without 0, 0; words without 711, 694; wrong detail without 1, 0
- 30 min: left out with 1, 4; left out without 2, 1, 2, 4; not in transcript with 0, 0; not in transcript without 0, 0, 0, 0; words with 1198, 1082; words without 890, 953, 852, 849; wrong detail with 2, 2; wrong detail without 0, 1, 0, 0
- 45 min: left out with 1, 2; left out without 3, 3; not in transcript with 0, 0; not in transcript without 0, 0; words with 1393, 1563; words without 1219, 1275; wrong detail with 0, 1; wrong detail without 1, 0
- 61 min: left out with 3, 1; left out without 11, 8; not in transcript with 0, 0; not in transcript without 0, 0; words with 1949, 1964; words without 1364, 1315; wrong detail with 0, 0; wrong detail without 0, 0
- tokens: requests 32; input tokens 337814; output tokens 68460
- Note: Without the request, about 2 decisions or tasks are left out at any length from 15 to 45 minutes, then 8-11 at an hour. Asking for every one does nothing at 30 minutes (1 and 4 left out; 4 wrong details against 1; 30% longer), helps a little at 45 (3 and 3 down to 1 and 2; 20% longer) and a lot at the hour (11 and 8 down to 3 and 1; 45% longer). So the app asks from 45 minutes (LONG_MEETING_MINUTES). Nothing invented in any run; 64 of 64 planted statements caught. One meeting cut to lengths, synthetic voices: real meetings may differ.
- Note: Tokens are the four new files' (32 requests): 337,814 read, 68,460 written.

### Window freezes (scripts/ui_speed.py, longest gap in a 1 ms timer), 15 real meetings, biggest transcript 533 lines/1.2 MB: 0.2.46 vs branch ui-speed (long transcripts fit rows in sight first, rest in 10 ms slices; cheap cached cell sizes)

`2026-12-16-window-freezes-scripts-ui-speed.py-longest-gap-in-a-1-ms-timer-15-real-meetings-biggest-transcript-533-lines-1.2-mb-0.2.46-vs-branch-ui-speed-long-transcripts-fit-rows-in-sight-first-rest-in-10-ms-slices-cheap-cached-cell-sizes` · 2026-12-16

- before resize big open ms: 783
- after resize big open ms: 123
- before open big transcript ms: 613
- after open big transcript ms: 217
- before transcript tab worst ms: 1455
- after transcript tab worst ms: 450
- before look switch big open ms: 2770
- after look switch big open ms: 1021
- before focus on ms: 182
- after focus on ms: 78
- settings open ms: 361
- look switch no transcript ms: 388
- cpu load percent at start: 91

### Window freezes, second round (scripts/ui_speed.py, branch ui-speed-2): Settings builds pages when first shown, Summary cards kept, transcript sizes its own fixed columns, look switch defers a hidden transcript, device scan off the window's thread; plus Record, live notes and pop-ups

`2026-12-16-window-freezes-second-round-scripts-ui-speed.py-branch-ui-speed-2-settings-builds-pages-when-first-shown-summary-cards-kept-transcript-sizes-its-own-fixed-columns-look-switch-defers-a-hidden-transcript-device-scan-off-the-window-s-thread-plus-record-live-notes-and-pop-ups` · 2026-12-16

- settings open ms before: 361
- settings open ms after: 111
- summary tab median ms before: 71
- summary tab median ms after: 37
- new recording page ms before: 100
- new recording page ms after: 24
- resize big open ms after: 45
- focus on ms after: 32
- look switch ms: 416
- look switch big open ms: 578
- press record ms: 38
- press stop ms: 19
- live notes update ms: 15
- live notes update worst ms: 23
- meeting menu ms: 38
- dates popup ms: 26
- process question ms: 36
- clock note ms: 14
- back to recording ms: 120
- cpu load percent at start: 59

### Summary/Transcript tab slide, biggest transcript (533 lines), on screen, 6 round trips: main 9f80b64 vs branch seamless-tab-slide (header people kept, transcript remembers its settled fit, columns hidden before the transcript shows, strip-only pictures, fitting held during slide, InOutCubic both ways); PC 20-35% busy

`2026-12-16-summary-transcript-tab-slide-biggest-transcript-533-lines-on-screen-6-round-trips-main-9f80b64-vs-branch-seamless-tab-slide-header-people-kept-transcript-remembers-its-settled-fit-columns-hidden-before-the-transcript-shows-strip-only-pictures-fitting-held-during-slide-inoutcubic-both-ways-pc-20-35-busy` · 2026-12-16

- main to transcript wait ms: 150
- branch to transcript wait ms: 37
- main to summary wait ms: 117
- branch to summary wait ms: 40
- main first open wait ms: 416
- branch first open wait ms: 266
- main first moving frame px: 80-94_of_265
- branch first moving frame px: 3_of_265
- ui speed transcript tab freeze median ms: 146_to_93
- ui speed summary tab freeze median ms: 53_to_26

## Notes on runs

- `2026-11-30-01-teams-call-stand-in`: Wrong-speaker share is 0 by construction. Scored at the time: 4.3% word errors (14 of 329).
- `2026-11-30-02-board-room-stand-in`: Wrong-speaker share is 0 by construction. Scored at the time: 5.4% word errors (17 of 317), then 5.0% (16) a minute later after a change to the scorer.
- `2026-11-30-01-teams-call-second-real-run`: Total is wall-clock time for the whole process, model loading included. Run again at 22:34 with the same scores.
- `2026-11-30-02-board-room-second-real-run`: Total is wall-clock time for the whole process, model loading included. Run again at 22:34 with the same scores.
- `2026-11-30-01-teams-call-parakeet-vocabulary`: The list is test-data/benchmark-runs/2026-11-30-first-builds/scripts/vocabulary.json.
- `2026-11-30-02-board-room-parakeet-vocabulary`: The list is test-data/benchmark-runs/2026-11-30-first-builds/scripts/vocabulary.json.
- `2026-11-30-02-board-room-whisper-vocabulary`: Engine: see engine-whisper-large-v3 in the solutions.
- `2026-11-30-01-teams-call-whisper-vocabulary`: Engine: see engine-whisper-large-v3 in the solutions. A run earlier the same hour, since overwritten, scored 2.4% word errors (8 of 329) and 9.4% wrong speaker (30 of 320).
- `2026-11-30-01-teams-call-stock-step-0.2`: The step was changed by overwriting pyannote's settings after loading, not by the method used from 10 Dec.
- `2026-11-30-02-board-room-stock-step-0.2`: The step was changed by overwriting pyannote's settings after loading, not by the method used from 10 Dec.
- `2026-11-30-01-teams-call-stock-step-0.5`: The step was changed by overwriting pyannote's settings after loading, not by the method used from 10 Dec.
- `2026-11-30-02-board-room-stock-step-0.5`: The step was changed by overwriting pyannote's settings after loading, not by the method used from 10 Dec.
- `2026-11-30-01-teams-call-first-bench`: bench.py printed minutes to one decimal: separation 1.7, speech to text 0.3, total 2.0 (0.98 x the recording length).
- `2026-11-30-02-board-room-first-bench`: bench.py printed minutes to one decimal: separation 1.6, speech to text 0.2, total 1.8 (0.96 x the recording length).
- `2026-11-30-01-teams-call-voiceprint-second-pass`: Two meetings processed against one database (two_meetings.py).
- `2026-11-30-02-board-room-voiceprint-second-pass`: Two meetings processed against one database (two_meetings.py).
- `2026-11-30-01-teams-call-through-the-app`: Run by app_end_to_end.py with the app's own database.
- `2026-11-30-02-board-room-through-the-app`: Run by app_end_to_end.py with the app's own database.
- `2026-11-30-01-teams-call-flags-added`: 31 transcript lines, 15 with a flag: crosstalk 4, low-confidence 8, speaker-doubt 4.
- `2026-11-30-02-board-room-flags-added`: 25 transcript lines, 11 with a flag: crosstalk 2, low-confidence 9, speaker-doubt 1.
- `2026-12-01-hour-board-room-v1`: Peak memory, and zero network attempts, are from scripts/bench.py at the time. A 40-minute recorder soak test ran on the same PC at the same time.
- `2026-12-01-01-teams-call-packaged-install`: The hour-long test had finished three minutes earlier; the slow separation may reflect a PC still busy.
- `2026-12-01-01-teams-call-bench-repo`: bench.py printed minutes to one decimal: separation 1.5, voiceprints 0.0, speech to text 0.2, total 1.8 (0.88 x the recording length).
- `2026-12-01-01-teams-call-bench-packaged-install`: bench.py printed minutes to one decimal: separation 1.5, voiceprints 0.0, speech to text 0.3, total 1.8 (0.86 x the recording length).
- `2026-12-01-stock-01-teams-call-system-track-only`: One track only, so the Teams call's figures differ from its whole-pipeline row, which also counts the microphone track.
- `2026-12-01-unidentified-slow-run`: Printed just before the two baseline runs kept in test-data; probably 01-teams-call while something else was running. Kept for completeness, not for comparison.
- `2026-12-01-stock-02-board-room-mic-track-only`: One track only, so the Teams call's figures differ from its whole-pipeline row, which also counts the microphone track.
- `2026-12-01-03-board-room-hour-baseline`: 13 vocabulary corrections from the app's database were applied (the made-up name Harbourline). Later runs had none, which alone accounts for their word errors being about 0.3 points higher.
- `2026-12-01-stock-03-board-room-hour-mic-track-only`: One track only, so the Teams call's figures differ from its whole-pipeline row, which also counts the microphone track.
- `2026-12-09-01-teams-call-count`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-01-teams-call-names`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-01-teams-call-nothing`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-02-board-room-count`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-02-board-room-names`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-02-board-room-nothing`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-03-board-room-hour-count`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-03-board-room-hour-names`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-03-board-room-hour-nothing`: Speaker-count experiment (count_experiment.py).
- `2026-12-09-nemotron-03-offline`: Helen and Priya shared a label for about the first 17 minutes.
- `2026-12-09-nemotron-03-delay5s`: Found a sixth speaker (4 s of speech). 125 of the 168 wrong words are Helen's given to Priya, nearly all in the first ten minutes, before the model had heard Helen as a separate voice.
- `2026-12-10-nemotron-02-low_latency-t6-loaded`: Run while caption_load.py kept the processor busy transcribing, as live captions would.
- `2026-12-10-nemotron-02-low_latency-t4-loaded`: Run while caption_load.py kept the processor busy transcribing, as live captions would.
- `2026-12-10-nemotron-02-delay5s-t2-loaded`: Run while caption_load.py kept the processor busy transcribing, as live captions would.
- `2026-12-10-nemotron-02-low_latency-t6-loaded2`: Run while caption_load.py kept the processor busy transcribing, as live captions would.
- `2026-12-10-nemotron-03-offline-first600s`: Only the start of the recording. Its output matched the whole-recording run frame for frame (largest difference 0.0), so the model's answer for a moment does not depend on later audio. Helen and Priya shared a label for about the first 17 minutes.
- `2026-12-10-nemotron-03-offline-first1500s`: Only the start of the recording. Its output matched the whole-recording run frame for frame (largest difference 0.0), so the model's answer for a moment does not depend on later audio. Helen and Priya shared a label for about the first 17 minutes.
- `2026-12-10-nemotron-03-two-pass1`: two_pass.py.
- `2026-12-10-nemotron-03-two-pass2`: two_pass.py. The 15 wrong words are Priya's given to Helen, in three places.
- `2026-12-10-nemotron-02-two-pass1`: two_pass.py.
- `2026-12-10-nemotron-02-two-pass2`: two_pass.py.
- `2026-12-10-nemotron-01-two-pass1`: two_pass.py.
- `2026-12-10-nemotron-01-two-pass2`: two_pass.py.
- `2026-12-10-nemotron-03-twop-pass1`: two_pass_builtin.py, second pass fed piece by piece.
- `2026-12-10-nemotron-03-twop-pass2`: two_pass_builtin.py, second pass fed piece by piece.
- `2026-12-10-nemotron-02-twob-pass1`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-nemotron-02-twob-pass2`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-nemotron-01-twob-pass1`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-nemotron-01-twob-pass2`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-nemotron-03-twob-pass1`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-nemotron-03-twob-pass2`: two_pass_builtin.py, second pass through the model's own whole-recording path.
- `2026-12-10-03-board-room-hour-diarize-fast-branch`: The commit message gives minutes: speaker separation 9.3 (47.5 before), the whole meeting 15.9 (54.0 before), all 1,374 speaker segments identical to stock. The seconds here are those minutes times 60. No word or speaker scores were reported, and no raw output was kept in the archive.
- `2026-12-10-02-board-room-onnx-step-0.1`: Speaker segments identical to the 1 Dec baseline (39 segments).
- `2026-12-10-03-board-room-hour-onnx-step-0.1`: Speaker segments identical to the 1 Dec baseline: 1,374 segments, 0.0% disagreement. Text differs from that baseline in 12 places, all its vocabulary corrections; same 533 turns and speakers.
- `2026-12-10-03-board-room-hour-onnx-step-0.2`: Disagrees with the 1 Dec baseline on 1.49% of speech time; 1,363 segments against 1,374.
- `2026-12-10-01-teams-call-onnx-runtime-shared-windows-2-second-step`: Two remote speakers were merged into one (Tom's words went to Priya's label) and 19 of 329 reference words are missing. This is why the 2-second step was not adopted. Another session was using the processor (54% busy before, 79% after), so the times are slow; the scores are not affected.
- `2026-12-10-02-board-room-onnx-runtime-shared-windows-2-second-step`: Another session was using the processor (54% busy before, 79% after), so the times are slow; the scores are not affected.
- `2026-12-10-01-teams-call-onnx-runtime-shared-windows-1-second-step`: Scores identical to the stock baselines of 1 and 10 Dec. Another session was using the processor (54% busy before, 79% after), so the times are slow; the scores are not affected.
- `2026-12-10-01-teams-call-nemotron-in-the-app-started-during-the-meeting-finished-after-it`: Processor cores busy with other programs: 2.0 before the recording, 4.2 before the run with live work, 1.5 before the run without. transformers 5.27.0, PyTorch on the processor. The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-10-01-teams-call-nemotron-in-the-app-everything-after-the-meeting-no-live`: Processor cores busy with other programs: 2.0 before the recording, 4.2 before the run with live work, 1.5 before the run without. transformers 5.27.0, PyTorch on the processor. The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run.
- `2026-12-10-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it`: Processor cores busy with other programs: 6.2 before the recording, 1.4 before the run with live work, 2.3 before the run without. transformers 5.27.0, PyTorch on the processor. The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run. One turn differs from the run without live work: the worker's piece ended 0.01 s before the final one, in the first sound of the next speaker's word, and the speech model heard 'deaths we're getting for' instead of 'desks we're getting?'. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-10-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live`: Processor cores busy with other programs: 6.2 before the recording, 1.4 before the run with live work, 2.3 before the run without. transformers 5.27.0, PyTorch on the processor. The harness measured the console host, not the worker, so the worker's processor time and memory are not recorded for this run. One turn differs from the run without live work: the worker's piece ended 0.01 s before the final one, in the first sound of the next speaker's word, and the speech model heard 'deaths we're getting for' instead of 'desks we're getting?'.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it`: Processor cores busy with other programs: 2.4 before the recording, 1.3 before the run with live work, 2.2 before the run without. transformers 5.27.0, PyTorch on the processor. Worker processor time and peak memory come from a 30-second sampler of the worker process (step1-hour-worker-samples.csv), not from play_live.py, which measured the console host; processor time is up to 30 s before the stop. 32 of 577 turns differ from the run without live work, from pieces reused with edges up to 0.1 s apart; word errors 273 against 277. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live`: Processor cores busy with other programs: 2.4 before the recording, 1.3 before the run with live work, 2.2 before the run without. transformers 5.27.0, PyTorch on the processor. Worker processor time and peak memory come from a 30-second sampler of the worker process (step1-hour-worker-samples.csv), not from play_live.py, which measured the console host; processor time is up to 30 s before the stop. 32 of 577 turns differ from the run without live work, from pieces reused with edges up to 0.1 s apart; word errors 273 against 277.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-8-bit-speech-model-everything-after-the-meeting`: Run with scripts/bench.py --no-live from a worktree of local branch nemotron-and-live at bdb4b59 (steps 1 to 5); the commit field shows the shared folder's, not that branch. Processor quiet: no other heavy jobs (checked before the run). Against the full model on the same code: speech to text 239 s against 278 s, peak memory 2.3 GB against 3.8 GB, word errors 278 against 277.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-voiceprints-without-pyannote-everything-after-the-meeting`: Run with scripts/bench.py --no-live from a worktree of local branch nemotron-and-live at bdb4b59 (steps 1 to 5); the commit field shows the shared folder's, not that branch. Processor quiet: no other heavy jobs (checked before the run). Voiceprint stage 61.9 s against 67.7 s with pyannote loaded (step 1 code); transcript identical, flags included.
- `2026-12-10-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-all-steps-8-bit-speech-model`: Processor cores busy with other programs: 1.8 before the recording, 0.2 before the run with live work, 1.2 before the run without. transformers 5.27.0, PyTorch on the processor. Code: local branch nemotron-and-live at bdb4b59 (steps 1 to 5), run from a worktree; the commit field shows the shared folder's. The check after the meeting reused 19 segment voiceprints made by the worker. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-10-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-all-steps-8-bit-speech-model`: Processor cores busy with other programs: 1.8 before the recording, 0.2 before the run with live work, 1.2 before the run without. transformers 5.27.0, PyTorch on the processor. Code: local branch nemotron-and-live at bdb4b59 (steps 1 to 5), run from a worktree; the commit field shows the shared folder's. The check after the meeting reused 19 segment voiceprints made by the worker.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-all-steps`: Processor cores busy with other programs: 0.3 before the recording, 2.5 before the run with live work, 1.0 before the run without. transformers 5.27.0, PyTorch on the processor. Code: local branch nemotron-and-live at bdb4b59 (steps 1-5, full Parakeet model, voiceprints without pyannote, voiceprints made during the meeting). 951 of the check's segments reused from the live worker. Played at meeting speed on a quiet machine. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-10-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-all-steps`: Processor cores busy with other programs: 0.3 before the recording, 2.5 before the run with live work, 1.0 before the run without. transformers 5.27.0, PyTorch on the processor. Code: local branch nemotron-and-live at bdb4b59 (steps 1-5, full Parakeet model, voiceprints without pyannote, voiceprints made during the meeting). 951 of the check's segments reused from the live worker. Played at meeting speed on a quiet machine.
- `2026-12-11-2026-12-11-112511-real-board-room-recording-in-the-app-0.2.11-4.6-min-one-speaker-live-worker-on`: Recorded by the user in the installed app on 11 Dec 2026, 11:25, Jabra Link 370 mic, no interruptions, to test processing speed. Live worker ran during the meeting (speakers first pass to 272 s, transcribed to 216 s before Stop). Stop to transcript on disk: about 45 s wall clock (pipeline 37.9 s). No hand-checked reference, so no accuracy scores; 60 of 618 words below 0.6 confidence, mean 0.914. Misheard terms: ONNX, TensorRT, Nemotron, pyannote, diarization; vocabulary entries added after this run. Other sessions' load at the time not known.
- `2026-12-11-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14`: Processor cores busy with other programs: 0.7 before the recording, 0.7 before the run with live work, 1.4 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on). Run as a check of the harness just before the hour-long run. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-11-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-app-0.2.14`: Processor cores busy with other programs: 0.7 before the recording, 0.7 before the run with live work, 1.4 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on). Run as a check of the harness just before the hour-long run.
- `2026-12-11-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14`: Processor cores busy with other programs: 3.1 before the recording, 0.5 before the run with live work, 4.0 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on). Other sessions were using the PC: 4.0 of 12 processor threads were busy with other programs just before the run without live work, so its 589.1 s is likely overstated (561.2 s on 10 Dec on a quieter PC). The run with live work started with 0.5 threads busy elsewhere. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-11-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-app-0.2.14`: Processor cores busy with other programs: 3.1 before the recording, 0.5 before the run with live work, 4.0 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14), run from a clean worktree with the default settings (full Parakeet model, fast voiceprints, live work on). Other sessions were using the PC: 4.0 of 12 processor threads were busy with other programs just before the run without live work, so its 589.1 s is likely overstated (561.2 s on 10 Dec on a quieter PC). The run with live work started with 0.5 threads busy elsewhere.
- `2026-12-13-01-teams-call-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass`: Processor cores busy with other programs: 0.9 before the recording, 1.6 before the run with live work, 0.5 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The second pass read 108.8 of 123.2 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-13-01-teams-call-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass`: Processor cores busy with other programs: 0.9 before the recording, 1.6 before the run with live work, 0.5 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The second pass read 108.8 of 123.2 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14.
- `2026-12-13-02-board-room-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass`: Processor cores busy with other programs: 1.0 before the recording, 0.3 before the run with live work, 0.5 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The second pass read 108.8 of 112.1 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-13-02-board-room-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass`: Processor cores busy with other programs: 1.0 before the recording, 0.3 before the run with live work, 0.5 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The second pass read 108.8 of 112.1 s (4 of 5 pieces), so nothing is saved on a recording this short. Scores identical to 0.2.14.
- `2026-12-13-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-app-0.2.14-quiet-pc-baseline-for-the-shorter-second-pass`: Processor cores busy with other programs: 3.1 before the recording, 0.7 before the run with live work. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14), unchanged. The hour was not played again: the live worker's saved work from the 11 Dec 2026 playback was reused (finish_saved.py), so the 'during the meeting' figures are that playback's. Run minutes before the shorter-second-pass run on the same saved work, as its baseline. 144.9 s here against 182.4 s on 11 Dec, when other sessions were using the PC. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-13-03-board-room-hour-nemotron-in-the-app-started-during-the-meeting-finished-after-it-shorter-second-pass`: Processor cores busy with other programs: 3.1 before the recording, 0.7 before the run with live work, 0.7 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The hour was not played again: the live worker's saved work from the 11 Dec 2026 playback (0.2.14, same worker code) was copied beside a fresh copy of the recording and the pipeline run on it (finish_saved.py). The 'during the meeting' figures and the first cores-busy figure are that playback's. The second pass read 1088 of 3649 s. With live work: 76.9 s after Stop (77.4 s on a first run minutes earlier) against 144.9 s for 0.2.14 on the same saved work the same quarter-hour; speaker separation 36.3 s against 103.3 s. Wrongly labelled words 15 against 26, word errors 269 against 273. Without live work: 504.1 s against 561.2 s (10 Dec, quiet PC) and 589.1 s (11 Dec, busy PC) for the full second pass; speaker separation 132.5 s against 205.4 s and 210.8 s. Recording played to the live worker at 1.0 x meeting speed; the timings are for the work left after Stop.
- `2026-12-13-03-board-room-hour-nemotron-in-the-app-everything-after-the-meeting-no-live-shorter-second-pass`: Processor cores busy with other programs: 3.1 before the recording, 0.7 before the run with live work, 0.7 before the run without. transformers 5.27.0, PyTorch on the processor. Code: main at d8a9e8e (app 0.2.14) plus the shorter second pass (uncommitted change to app/pipeline/nemotron.py on local branch shorter-second-pass, run from a worktree; the patch is in test-data/benchmark-runs/2026-12-14-shorter-second-pass). The commit field shows the shared folder's. The hour was not played again: the live worker's saved work from the 11 Dec 2026 playback (0.2.14, same worker code) was copied beside a fresh copy of the recording and the pipeline run on it (finish_saved.py). The 'during the meeting' figures and the first cores-busy figure are that playback's. The second pass read 1088 of 3649 s. With live work: 76.9 s after Stop (77.4 s on a first run minutes earlier) against 144.9 s for 0.2.14 on the same saved work the same quarter-hour; speaker separation 36.3 s against 103.3 s. Wrongly labelled words 15 against 26, word errors 269 against 273. Without live work: 504.1 s against 561.2 s (10 Dec, quiet PC) and 589.1 s (11 Dec, busy PC) for the full second pass; speaker separation 132.5 s against 205.4 s and 210.8 s.
- `2026-12-13-02-board-room-meeting-finished-by-its-live-worker-kept-after-stop-first-run`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 2.9 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. First run of this recording: about 3 processor cores were busy with other programs when the playback began. Repeated on a quiet PC (second run). Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 11.75 s after Stop and was gone 1.03 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-13-02-board-room-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-first-run`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 2.9 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. First run of this recording: about 3 processor cores were busy with other programs when the playback began. Repeated on a quiet PC (second run). The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 24.7 s.
- `2026-12-13-01-teams-call-meeting-finished-by-its-live-worker-kept-after-stop`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.7 before the recording, 1.0 before the new program's run. transformers 5.27.0, PyTorch on the processor. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 8.74 s after Stop and was gone 1.29 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-13-01-teams-call-the-same-live-work-finished-by-a-new-program-as-0.2.15-does`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.7 before the recording, 1.0 before the new program's run. transformers 5.27.0, PyTorch on the processor. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 19.2 s.
- `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-kept-after-stop`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.5 before the new program's run. transformers 5.27.0, PyTorch on the processor. The unit tests (7 minutes) and a 2-minute test of the processing panel ran alongside between minutes 17 and 28 of the playback; nothing else ran in the last half hour or at Stop. The new program's run straight after the worker's took 93.5 s, 14 s longer than this PC usually takes for it (55.9 s on the speakers against about 38 s), for no reason found. It was repeated twice from the same saved live work: 79.4 s and 78.9 s. Compare the worker's 70.6 s with those. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 70.61 s after Stop and was gone 1.27 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.5 before the new program's run. transformers 5.27.0, PyTorch on the processor. The unit tests (7 minutes) and a 2-minute test of the processing panel ran alongside between minutes 17 and 28 of the playback; nothing else ran in the last half hour or at Stop. The new program's run straight after the worker's took 93.5 s, 14 s longer than this PC usually takes for it (55.9 s on the speakers against about 38 s), for no reason found. It was repeated twice from the same saved live work: 79.4 s and 78.9 s. Compare the worker's 70.6 s with those. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 93.5 s.
- `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-first-repeat`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs before the run: 0.5. A copy of the recording and of the live work the kept worker saved, processed by `python -m app.pipeline`. From start to exit it took 79.4 s. The transcript is the same as the kept worker's, times included.
- `2026-12-14-03-board-room-hour-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-second-repeat`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs before the run: 0.6. A copy of the recording and of the live work the kept worker saved, processed by `python -m app.pipeline`. From start to exit it took 78.9 s. The transcript is the same as the kept worker's, times included.
- `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-kept-after-stop-second-run-quiet-pc`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.9 before the recording, 0.9 before the new program's run. transformers 5.27.0, PyTorch on the processor. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 11.56 s after Stop and was gone 1.58 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-02-board-room-the-same-live-work-finished-by-a-new-program-as-0.2.15-does-second-run-quiet-pc`: Code: local branch keep-worker-after-stop, a worktree on main at 71209f1 (0.2.15), not committed. Processor cores busy with other programs: 0.9 before the recording, 0.9 before the new program's run. transformers 5.27.0, PyTorch on the processor. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 21.1 s.
- `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-speech-found-during-the-meeting`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 1.5 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 11.6 s after Stop with the kept worker. A first playback with the detector on the library's default threads and woken for every block of sound finished in 10.2 s too, but the worker used 2.1 cores during the meeting instead of 0.5 to 0.6. This is the run after the detector was put on one thread and given five seconds of sound at a time: 0.62 of a core. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 10.4 s after Stop and was gone 1.02 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-02-board-room-the-same-live-work-speech-reading-included-finished-by-a-new-program`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 1.5 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 11.6 s after Stop with the kept worker. A first playback with the detector on the library's default threads and woken for every block of sound finished in 10.2 s too, but the worker used 2.1 cores during the meeting instead of 0.5 to 0.6. This is the run after the detector was put on one thread and given five seconds of sound at a time: 0.62 of a core. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 20.4 s.
- `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-speech-found-during-the-meeting`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 0.7 before the recording, 2.3 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 70.6 s after Stop with the kept worker (voiceprints stage 26.6 s; here 5.4 s). The unit tests (7 minutes), the ONNX export and timings of idea 3, and two short pipeline runs ran alongside during the first 20 minutes of the playback; nothing else ran in the last 40 minutes or at Stop. The worker's peak memory was 4.5 GB, against 4.0 GB in that morning's hour run. The cause was not looked for; the two 2-minute recordings peak at 3.5 GB as before. The 'new program' comparison here is the same new code started fresh on the saved live work, so it also has the detector's reading from the meeting: 58.5 s against 79 s for 0.2.16's new program that morning. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 49.2 s after Stop and was gone 1.2 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-03-board-room-hour-the-same-live-work-speech-reading-included-finished-by-a-new-program`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 0.7 before the recording, 2.3 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 70.6 s after Stop with the kept worker (voiceprints stage 26.6 s; here 5.4 s). The unit tests (7 minutes), the ONNX export and timings of idea 3, and two short pipeline runs ran alongside during the first 20 minutes of the playback; nothing else ran in the last 40 minutes or at Stop. The worker's peak memory was 4.5 GB, against 4.0 GB in that morning's hour run. The cause was not looked for; the two 2-minute recordings peak at 3.5 GB as before. The 'new program' comparison here is the same new code started fresh on the saved live work, so it also has the detector's reading from the meeting: 58.5 s against 79 s for 0.2.16's new program that morning. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 58.5 s.
- `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-speech-found-during-the-meeting`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.3 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 8.7 s after Stop with the kept worker (stages: speakers 4.4 s, voiceprints 2.2 s, speech to text 1.0 s). That run was on a busier PC, so only the voiceprint step's 2.2 s to 1.0 s is this change; 0.2.16 run in one program on a quiet PC the same afternoon took 6.6 s (voiceprints 1.8 s). Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 5.63 s after Stop and was gone 0.97 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-01-teams-call-the-same-live-work-speech-reading-included-finished-by-a-new-program`: Code: local branch faster-voiceprint-step, a worktree on main at ffe7813 (0.2.16), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.3 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.16 that morning: 8.7 s after Stop with the kept worker (stages: speakers 4.4 s, voiceprints 2.2 s, speech to text 1.0 s). That run was on a busier PC, so only the voiceprint step's 2.2 s to 1.0 s is this change; 0.2.16 run in one program on a quiet PC the same afternoon took 6.6 s (voiceprints 1.8 s). The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 15.6 s.
- `2026-12-14-01-teams-call-count-nemotron-speaker-count-given`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-01-teams-call-nothing-nemotron-no-speaker-count-and-no-names`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-02-board-room-count-nemotron-speaker-count-given`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-02-board-room-nothing-nemotron-no-speaker-count-and-no-names`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-03-board-room-hour-count-nemotron-speaker-count-given`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-03-board-room-hour-nothing-nemotron-no-speaker-count-and-no-names`: Nemotron is not given the count; this checks whether leaving it (and the names) out changes anything. --no-live. Other sessions idle. Transcript identical, turn for turn (speakers, times and words), with the speaker count and with neither count nor names. The 'How many people spoke?' question on Stop was removed after this.
- `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-draft-transcript-saved-at-stop`: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed. Processor cores busy with other programs: 3.8 before the recording, 7.5 before the new program's run. transformers 5.27.0, PyTorch on the processor. The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 12.25 s after Stop and was gone 1.47 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-02-board-room-the-same-live-work-draft-included-finished-by-a-new-program`: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed. Processor cores busy with other programs: 3.8 before the recording, 7.5 before the new program's run. transformers 5.27.0, PyTorch on the processor. The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 30.3 s.
- `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-draft-transcript-saved-at-stop`: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed. Processor cores busy with other programs: 2.6 before the recording, 3.8 before the new program's run. transformers 5.27.0, PyTorch on the processor. The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 10.68 s after Stop and was gone 1.14 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-01-teams-call-the-same-live-work-draft-included-finished-by-a-new-program`: Code: local branch draft-transcript-at-stop (worktree i5, on 17d8cb6), not committed. Processor cores busy with other programs: 2.6 before the recording, 3.8 before the new program's run. transformers 5.27.0, PyTorch on the processor. The wait after Stop is not what this change is about (it adds 0.02 s of work at Stop on these); other sessions' tests and idea 1's hour playback ran alongside. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 27.9 s.
- `2026-12-14-03-board-room-hour-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 3.0 before the recording, 4.1 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 49.2 s after Stop (stages: load 4.6, speakers 29.7, voiceprints 5.4, speech to text 8.4). The second pass caught up at 2 min 43 s, started again when the fifth voice was met at 17 min and caught up again by 19 min, stopping at 18 min 8 s as the pass after Stop does. After Stop the speaker step took 0.8 s. Other sessions' tests ran throughout: about 10 cores busy at Stop, which is why reading the sound took 7.5 s. The worker's processor time, logged each minute: 14:57:39 366.1 s, 15:07:40 928.9 s, 15:17:40 1933 s, 15:27:41 2555.7 s, 15:37:41 3040.2 s, 15:47:41 3440.3 s. Memory: the sound kept from the start for the second pass is up to 30 minutes, about 115 MB; the peak was 4.1 GB. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 19.81 s after Stop and was gone 2.25 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-03-board-room-hour-the-same-live-work-second-pass-included-finished-by-a-new-program`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 3.0 before the recording, 4.1 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 49.2 s after Stop (stages: load 4.6, speakers 29.7, voiceprints 5.4, speech to text 8.4). The second pass caught up at 2 min 43 s, started again when the fifth voice was met at 17 min and caught up again by 19 min, stopping at 18 min 8 s as the pass after Stop does. After Stop the speaker step took 0.8 s. Other sessions' tests ran throughout: about 10 cores busy at Stop, which is why reading the sound took 7.5 s. The worker's processor time, logged each minute: 14:57:39 366.1 s, 15:07:40 928.9 s, 15:17:40 1933 s, 15:27:41 2555.7 s, 15:37:41 3040.2 s, 15:47:41 3440.3 s. Memory: the sound kept from the start for the second pass is up to 30 minutes, about 115 MB; the peak was 4.1 GB. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 62.7 s.
- `2026-12-14-02-board-room-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 3.5 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 10.4 s after Stop. Here the second pass had reached 81.6 s of 108.8 at Stop; it could go no further during the meeting, as the first pass had not scored the end yet. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 7.96 s after Stop and was gone 0.98 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-02-board-room-the-same-live-work-second-pass-included-finished-by-a-new-program`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 3.5 before the recording, 0.6 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 10.4 s after Stop. Here the second pass had reached 81.6 s of 108.8 at Stop; it could go no further during the meeting, as the first pass had not scored the end yet. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 18.0 s.
- `2026-12-14-01-teams-call-meeting-finished-by-its-live-worker-second-speaker-pass-made-during-the-meeting`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.7 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 5.6 s after Stop. The second pass had caught up at Stop. Recording played to the live worker at 1.0 x meeting speed. At Stop the worker was told, then asked to finish the meeting; it reported done 4.0 s after Stop and was gone 1.0 s later. Its speech-to-text and voiceprint models stay on the 3 processor threads they were loaded with.
- `2026-12-14-01-teams-call-the-same-live-work-second-pass-included-finished-by-a-new-program`: Code: local branch second-pass-during-meeting (worktree i1, on 17d8cb6), not committed. Processor cores busy with other programs: 0.7 before the recording, 0.7 before the new program's run. transformers 5.27.0, PyTorch on the processor. Baseline, 0.2.17 that morning: 5.6 s after Stop. The second pass had caught up at Stop. The comparison for the kept worker: a copy of the recording and of the live work that worker saved, processed by `python -m app.pipeline`. From start to exit it took 14.7 s.
- `2026-12-15-01-teams-call-whole-pipeline-with-parakeet-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check`: Run from the cohere-engine branch, one engine after the other on fresh copies, 15 Dec 2026. Cohere uses every core (the pipeline sets no thread limit).
- `2026-12-15-02-board-room-whole-pipeline-with-parakeet-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check`: Run from the cohere-engine branch, one engine after the other on fresh copies, 15 Dec 2026. Cohere uses every core (the pipeline sets no thread limit).
- `2026-12-15-01-teams-call-whole-pipeline-with-cohere-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check`: Run from the cohere-engine branch, one engine after the other on fresh copies, 15 Dec 2026. Cohere uses every core (the pipeline sets no thread limit).
- `2026-12-15-02-board-room-whole-pipeline-with-cohere-as-the-speech-engine-nothing-done-during-the-meeting-server-engine-check`: Run from the cohere-engine branch, one engine after the other on fresh copies, 15 Dec 2026. Cohere uses every core (the pipeline sets no thread limit).

## Computers

| Key | Processor | Logical cores | Memory GB | System | Notes |
|---|---|---|---|---|---|
| `amd-ryzen-5-3600-6-core-processor` | AMD Ryzen 5 3600 6-Core Processor | 12 | 32 | Windows-11-10.0.26200-SP0 | 6 cores, 12 threads. No GPU used. Every run up to 2026-12-10 was made on this PC. |
