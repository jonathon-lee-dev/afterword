# Processing server: design

14 December 2026. Phase 1 is built (section 10), and not yet agreed with the client: the questions in section 11 need answers before it is switched on there. The image was built and run on 15 December 2026, on a laptop under Docker Desktop (section 9); it has not yet been run on a server.

## 1. Summary

Laptops keep recording meetings exactly as they do now. When a meeting ends, the laptop sends the two sound tracks to a server on the client's own network. The server works out who spoke and what they said, and sends the transcript back. Everything else stays on the laptop: reviewing and correcting the transcript, naming voices, exporting and summaries.

The server runs the same processing code the laptop runs today (`python -m app.pipeline`), packaged as a Docker image. The laptop also keeps its own copy of that code. **If the server cannot be reached, the app still works** (section 4).

Why do this:

- **Lighter laptops.** The processing needs about 4.7 GB of memory at its peak and every CPU core for several minutes. On a server, the laptop stays free during and after the meeting.
- **A smaller install, later.** A laptop that always uses the server would not need the 4.5 GB of models (phase 3, section 10).
- **Faster with a graphics card.** One server with a graphics card can serve everyone. Nobody has timed this yet (section 9).
- **One place to update.** A better model goes on the server once, not on every laptop.

What it costs:

- The README's promise "nothing is uploaded" becomes "nothing leaves your organisation's network". This is a change to requirement N1 and needs the client's sign-off.
- Someone at the client has to run and update a server.
- Without phase 2, a meeting may take longer to come back than it does today on a fast laptop (section 9).

## 2. What stays on the laptop and what moves

| | Today | With the server |
|---|---|---|
| Recording (both tracks, Teams detection) | Laptop | Laptop: no change. It cannot move, because the Teams call is heard on the laptop. |
| Speaker separation, speech to text, voiceprint matching, flags | Laptop | **Server**, or the laptop when the server cannot be reached |
| Recordings and transcripts, kept | Laptop | Laptop. The server keeps a copy only while it works on it (section 5). |
| People and voiceprints (`app.db`) | Laptop | Laptop. A copy of what processing needs is sent with each job and deleted with it. |
| Review, naming, editing, export | Laptop | Laptop: no change |
| AI summaries, word checks | Laptop to the chosen AI service | No change |
| Voice sample on the People page | Laptop | Laptop. A laptop installed without models sends it to the server instead (phase 3). |

The laptop stays the master copy. The server holds nothing that is not also on a laptop, so losing the server loses no data.

## 3. How a meeting goes through

```mermaid
sequenceDiagram
    participant L as Laptop app
    participant S as Processing server
    L->>L: Record the meeting (no change)
    L->>L: Stop: the recording is saved first
    L->>S: Create job: meeting.json + job context
    L->>S: Upload mic.flac and system.flac
    L->>S: Start
    loop Until done
        L->>S: What step is it on?
        S-->>L: The same progress lines the pipeline prints today
    end
    L->>S: Fetch the result
    S-->>L: transcript.json, transcript.raw.json, embeddings.npz, exports
    L->>L: Save into the meeting folder, open the transcript
    L->>S: Delete the job
    S->>S: Delete the recording and the result
```

1. **Stop.** The recording is closed and saved, as now. Nothing waits on the network before that.
2. **Job.** The laptop sends `meeting.json` and the **job context**: the vocabulary, the voiceprints (person number, name, email and embedding, but not the voice clip; the email lets the pipeline compare a voice with the invited people first), the owner's person number, the match threshold and margin, and the chosen speaker-separation model and voiceprint method. These are the only things the pipeline reads from `app.db` today (`app/pipeline/run.py`, from line 214).
3. **Upload.** Both tracks go up over HTTPS, each with its SHA-256 so the server can check it arrived whole. On the office network an hour's meeting takes seconds. A recording cut short by a crash is repaired on the laptop first, as the pipeline would. Resampling to 16 kHz mono on the laptop first would make the upload several times smaller; it must use the pipeline's own resampling, so the transcript comes out identical (not done in phase 1).
4. **Processing.** The server makes a temporary meeting folder and a temporary `app.db` holding only the job context, built with the existing `Database` class. It then runs `python -m app.pipeline <folder> --db <temporary db>`, the same command as on the laptop, with the network still blocked inside that process. The pipeline needs no changes.
5. **Progress.** The server keeps the pipeline's JSON progress lines. The laptop reads them and passes them to the processing panel's existing `_take()` (`app/ui/processing.py`), so the panel shows the same steps it shows today.
6. **Result.** The laptop downloads a zip of what the pipeline wrote, unpacks it into the meeting folder, and from then on everything works as if the laptop had done the processing.
7. **Clean-up.** The laptop deletes the job. The server deletes its folder anyway after 24 hours, collected or not.

**Process again** works the same way: it is a new job with the new options.

## 4. When the server cannot be reached

**Recording never depends on the server.** A meeting is always recorded and saved on the laptop first.

After that, the laptop does what Settings says, with two choices:

- **Process on this laptop (default).** If the server does not answer within a few seconds, or a job fails part way, the laptop runs the pipeline itself, exactly as it does today. This is slower and uses the laptop, but the transcript is always made. It needs the models on the laptop, which the normal install has.
- **Wait for the server.** The meeting shows a new badge, *Waiting for server*, and is sent as soon as the server answers again. This is the same idea as summaries, which already wait for Windows to report the connection is back. Use this for laptops installed without models (phase 3), or when the client would rather not have processing on laptops.

Only a server that gives no answer at all is waited for. One that answers and refuses (a key it does not know, a certificate this laptop does not trust, a different voice model, a recording larger than it accepts) would refuse again. In *Process on this laptop* mode the laptop then does it; in *Wait* mode the meeting fails with the server's reason, its recording kept, so it is never left waiting for ever.

Everything else carries on without the server: the meetings list, reviewing and editing transcripts, the People page, exports and summaries.

Cases to handle:

| Case | What happens |
|---|---|
| Laptop away from the office, no VPN | Server not reachable: the Settings choice above applies. |
| Server goes down during a job | The laptop sees no progress for a set time (two minutes to start with), drops the job and applies the Settings choice. The recording is still on the laptop. |
| Server busy | The job waits in the server's queue and the panel says *Waiting its turn on the processing server (2 ahead)*. A limit on the wait, after which the laptop does it itself, is not built. |
| Laptop asleep during a job | On waking, the laptop asks the server again and carries on, and collects the transcript if the server has it. If the server has lost the job, or does not answer for two minutes, the Settings choice applies. |
| Afterword closed during a job | The laptop tells the server to delete the job, and the meeting shows as *Interrupted*, with its recording kept, as it does today. |
| Server and laptop versions do not match | Section 8. |

## 5. What is sent, what is kept, and for how long

- **Sent to the server:** the two sound tracks, `meeting.json` (mode, start time, attendee names, device names), the vocabulary, and the voiceprints with names and emails. Not sent: voice clips, other meetings, other settings, Microsoft 365 sign-ins, AI keys.
- **Kept on the server:** only while the job runs, and until the laptop has collected the result or 24 hours have passed, whichever is first. The job folder sits on an encrypted disk.
- **Server logs:** job number, device, times, sizes and success or failure. No names, words or audio.
- **Voiceprints are not pooled.** Each laptop's people stay on that laptop, as now. Sharing voices across the organisation would be useful, but plan.md section 10 already says it needs consent and sign-off. It is designed separately, in docs/shared-library-design.md: a shared library the server keeps only when it is switched on. Without it, everything in this section holds.
- **Forgetting someone** (`app/store/forget.py`) needs no server change, because the server keeps nothing after a job.

## 6. The server

### 6.1 API

HTTPS only, versioned under `/v1`. Every call except `health` needs a device token (section 7).

| Call | Does |
|---|---|
| `GET /healthz` | `{"ok": true}`, without a key, for Docker's health check. Says nothing else. |
| `GET /v1/health` | Server version, the voiceprint model's hash from `scripts/model_hashes.json`, whether a graphics card is in use, queue length. |
| `POST /v1/jobs` | Create a job from `meeting.json` and the job context. Returns its number. |
| `PUT /v1/jobs/{id}/tracks/{mic\|system}` | Upload one track, with its SHA-256 in a header. Can be repeated after a dropped connection. |
| `POST /v1/jobs/{id}/start` | Put the job in the queue. |
| `GET /v1/jobs/{id}` | The job's state, its error if it failed, and its place in the queue. |
| `GET /v1/jobs/{id}/events?after=N` | Progress lines after line N. Waits up to 20 seconds for a new one (long poll), so no rapid polling. A failed job says whether it failed for the server's own reasons (`retry`), when the laptop may process it itself. |
| `GET /v1/jobs/{id}/result` | Zip of the pipeline's output. |
| `DELETE /v1/jobs/{id}` | Delete the job and everything in it. |
| `POST /v1/enroll` | Phase 3: make a voiceprint from a sample, for laptops without models. |

A device can only see its own jobs.

### 6.2 Inside

- A small web service (FastAPI with uvicorn) that accepts jobs and serves results.
- A queue with a fixed number of workers. Each worker starts `python -m app.pipeline` as a child process, as the laptop does, so a crash in a model affects one job only. Start with one worker per graphics card, or one per 6 CPU cores and 6 GB of memory, and adjust after measuring.
- Job folders under one data folder on a mounted volume. A clean-up task deletes anything older than 24 hours.
- **Its own speech engine (optional).** `AFTERWORD_SERVER_ENGINE=cohere` transcribes every meeting with Cohere Transcribe 2 (2B parameters, Apache 2.0), passed to the pipeline as `--engine cohere`. Through the whole pipeline (15 December 2026, `benchmarks/README.md`) it got 10.5% of words wrong against Parakeet's 14.1% on a real recording of technical talk, and 13 of 18 technical terms against 6; on the test meetings 2.1% against 4.0% and 2.8% against 3.2%. On a six-core processor the pipeline took 0.6 to 1.6 times the recording's length with it (0.3 to 0.5 with Parakeet) and 9 GB of memory (3.3 GB), too much for a laptop during a meeting, which is why it is the server's alone. Without a graphics card an hour's meeting could take one to one and a half hours. It runs on the graphics card when the container has one. It takes no word list, so the vocabulary list is applied afterwards as with Parakeet. A laptop's live worker always uses Parakeet; with this setting the server transcribes the whole meeting itself and reuses none of those words (run.py reuses them only for a Parakeet engine). Each transcript records its engine in `meta`.

### 6.3 Docker image

- Linux, Python 3.12, built with `uv sync` from the same `uv.lock`, so the server runs exactly the library versions the laptops run. Two variants: CPU, and NVIDIA graphics card (ONNX Runtime with CUDA, PyTorch with CUDA for Nemotron).
- Models are **not** baked into the image. They live on a mounted volume, filled by `scripts/setup_models.py`, and their hashes are checked against `scripts/model_hashes.json` when the server starts. This keeps the image small and lets the models be updated on their own. The pyannote licence question already open for the zip applies here too.
- Runs as an unprivileged user, with a read-only file system except the data volume.
- The window's libraries (Qt) and the Windows sound library are left out of the image with `uv sync --no-install-package`, so the laptops' install is unchanged. The pipeline imports none of them. The server's own libraries (FastAPI, uvicorn) are a `server` dependency group, which `uv sync --no-dev` on the laptops leaves out.
- PyPI's Linux build of PyTorch carries NVIDIA's libraries, so the image is large: 10.7 GB for 0.2.30, with the models (6.3 GB) on top. A CPU-only PyTorch would make it smaller but needs a second lock; not done in phase 1.
- ONNX Runtime's Linux build (1.32) has Microsoft's usage telemetry built in, sent over HTTPS from its native code, where the pipeline's `block_network` cannot stop it. The first build was seen connecting to Microsoft addresses on every model load. The image and `app/pipeline` now set `ORT_DISABLE_TELEMETRY=1`, after which a whole job made no outbound connection. The Windows build the laptops use has no such code, only the local Windows event log.

### 6.4 On the client's Windows Server

Docker on Windows Server runs Windows containers by default. This image is a Linux image, so it needs one of:

- **A Linux virtual machine on the server (Hyper-V).** The simplest and best-supported option. A graphics card can be given to the VM by passing the whole device through.
- **WSL 2 on the Windows Server, with Docker inside it.** Whether a graphics card can be used this way depends on the Windows Server version and the card's driver. This must be checked with the client's IT before relying on it.

Without a graphics card it runs on the CPU, and is still useful (section 9).

## 7. Security

- **HTTPS only.** The laptop refuses an `http://` server address, like the rule the audit set for AI services. The certificate comes from the client's own certificate authority. If they have none, the server makes its own, and the laptop pins its fingerprint when it is first connected.
- **Device tokens.** An administrator creates a token for each laptop on the server (`python -m server add-device "Reception laptop"`; server/README.md). The token is shown once, pasted into Settings, and kept with `app/store/protected.py` (encrypted for the Windows user), tied to the server address it was saved with. A lost laptop's token is revoked on the server.
- **Microsoft 365 sign-in stays optional.** Entra ID sign-in to the server could be added later as an option, but a device token is always enough. Not built.
- **One laptop cannot fill the server.** A laptop may hold at most ten jobs at once; it uses one at a time.
- **Uploads are checked.** Size limit per track, SHA-256 match, FLAC only, and the pipeline's existing handling of damaged files.
- **Nothing from the server is shown as rich text.** Error messages from the server go through the same plain-text rule the audit set for labels and tooltips.

## 8. Keeping laptops and server in step

Voiceprints are only comparable when they come from the same embedding model. A voiceprint made on the laptop and matched on the server, or the other way round, must use the identical model.

- The laptop calls `health` before each job and compares the server's model hashes with its own.
- **Embedding model differs:** the laptop does not send the job, and applies the Settings choice from section 4. It shows a message once: "The processing server has a different version of Afterword. Meetings are processed on this laptop until the two match."
- **Only the server is newer in other ways** (a better speech model, a newer pipeline): jobs are sent. Each transcript records which pipeline version made it, in its `meta` block.
- Server and app releases share a version number, and the release steps gain one: publish the image with the zip.

## 9. Speed: what to expect

Measured on the six-core build PC, 61-minute board-room test meeting (`benchmarks/README.md`):

- **Today, with the live worker:** transcript about 50 seconds after Stop, because work starts during the meeting.
- **Today, live worker off:** 8 to 9 minutes after Stop.

Phase 1 sends the meeting after Stop, so a **CPU-only server** of the same speed takes the same 8 to 9 minutes, plus the upload. That is slower than a fast laptop with the live worker. On a slow laptop it may be quicker, and either way the laptop is free. No laptop and no server has been timed. **A graphics card** should cut this a lot, but there is no measurement yet. Measure each with `scripts/bench.py --record` on the real server before quoting a figure to the client.

**The image on a laptop (15 December 2026).** Afterword 0.2.30's image, run under Docker Desktop on the same six-core PC with all 12 threads given to it, and driven by the laptop's own client code over HTTPS. The 2-minute Teams call test recording took 142, 80, 68 and 114 seconds from sending to the transcript being back, against 45 and 51 seconds for the same pipeline run directly on Windows. The transcripts were identical, word for word and speaker for speaker. About 13 seconds of each run is sending the meeting and starting the pipeline; the rest is the pipeline running slower in the container. The first run after the models were copied in was the slowest, while they were read from disk; the last was slowed by a network watcher running beside it. With the models read from a Windows folder shared into the container, the first run took 200 seconds. This shows the image works; it says little about the client's server.

Phase 2 brings back "ready about a minute after Stop" by sending the sound during the meeting.

In server mode the laptop's live worker is off by default, so the laptop's CPU is free during the meeting. The cost is that a fallback to the laptop is the slow 8 to 9 minute kind. A setting can keep the live worker on for laptops that often work away from the office.

## 10. Build order

**Phase 1: process after Stop** (the useful minimum)

1. Done differently: the laptops' install is left as it is, and the image leaves out the window's libraries (section 6.3).
2. `server/`: API, queue, clean-up, device tokens, Dockerfile (CPU first), `server/README.md` for the client's IT.
3. `app/remote.py`: the laptop's client for the API (Python's own `http.client`, so the certificate can be checked against a fingerprint), and `app/job_context.py`, the job context.
4. `app/ui/processing.py`: a third way to process, beside the live worker and the child process, feeding the same `_take()`. The panel's tooltip "Everything runs on this laptop" says "on your organisation's processing server" when that is where it runs.
5. Settings: a *Processing server* page with *Where meetings are processed* (This laptop / Processing server), server address, token, a **Test connection** button, and the choice from section 4.
6. The *Waiting for server* badge (`app/ui/badges.py`), with its own icon and colour like the others.
7. README and plan.md: N1 and the privacy wording for server mode.

All seven are built, with tests (`tests/test_server.py`, `tests/test_remote.py`, `tests/test_job_context.py`, and the server tests at the end of `tests/test_ui.py`) that run a real server on the laptop with a stand-in for the pipeline. The image was built and run with the real pipeline on a laptop under Docker Desktop on 15 December 2026 (section 9). Not yet done: a run on a server, and timing an hour-long meeting there.

**Phase 2: send the sound during the meeting.** The recorder already passes the sound to the live worker as it records. It would pass it to the server as well, which runs the live worker there. Transcript about a minute after Stop again.

**Phase 3: an install without models.** A smaller zip for laptops that always use the server, with the voice sample on the People page sent to `POST /v1/enroll`. These laptops use *Wait for the server* only.

## 11. Open questions for the client

1. Is the server an ordinary Windows Server we can put a Linux VM or WSL 2 on? Who looks after it?
2. Does it have, or can it get, an NVIDIA graphics card?
3. Are they content for recordings to go to that server for the length of a job (section 5)? This changes N1.
4. Do staff work from home? If so, is there a VPN, and should home laptops use the server or process locally?
5. Should laptops ever process locally, or always wait for the server (section 4)?
6. Do they have their own certificate authority for the HTTPS certificate?
7. Later: do they want voices shared across the organisation? (Not in this design.)

## 12. Checks before release

- The same meeting processed on the laptop and on the server gives identical `transcript.json`, apart from the `meta` block. Run on the three test meetings.
- Server switched off: a meeting is recorded, processed on the laptop or marked *Waiting for server* as set, and sent when the server comes back.
- Server stopped part way through a job: the laptop recovers as in section 4.
- One laptop's token cannot read another laptop's jobs.
- After a job, the server's data folder is empty, and its logs hold no names or words.
- Network check (updated N1): in server mode the laptop talks only to the server address, and the server's pipeline process makes no outside connections (the `meta` block's count is zero).
- Every timing recorded in `benchmarks/results.json`.
