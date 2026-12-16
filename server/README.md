# Afterword processing server

For the IT team running it. The design, and the reasons behind it, are in [docs/server-design.md](../docs/server-design.md).

Afterword records meetings on each person's laptop. With this server, a laptop sends the recording here when a meeting ends, the server makes the transcript, and the laptop collects it. The server then deletes everything, unless you switch on the shared library ([below](#shared-library-optional)). Laptops that cannot reach the server process meetings themselves, or wait for it, as each person chooses in Settings. The server is optional, and nothing on the laptops depends on it.

## What it keeps

| What | How long |
|---|---|
| The recording, and the people's names and voiceprints sent with it | Until processing ends, whether it worked or not. If a laptop sends a meeting but processing never starts (the laptop lost its connection part way, say), they are kept until the job is cleaned away: 24 hours after it was made (`AFTERWORD_SERVER_KEEP_HOURS`), checked every 5 minutes. |
| The transcript | Until the laptop collects it, which is usually seconds after it is made, and never more than 24 hours. |
| The list of laptops (`devices.json`) | Until removed. It holds each laptop's name and a hash of its key, not the key itself. |
| Logs (standard output) | As long as your container platform keeps them. They hold job numbers, times, sizes and success or failure, but no names, words or audio. |

Put the data folder on an encrypted disk.

## What it needs

- **A Linux host for the container.** On Windows Server, use a Linux virtual machine under Hyper-V (simplest), or WSL 2 with Docker inside it. Docker on Windows Server runs Windows containers by default, and this is a Linux image.
- **Memory and processor.** Each meeting being processed uses all of about 6 CPU cores while it runs, and up to about 5 GB of memory (4.7 GB measured), so allow 6 GB. On a six-core desktop processor, a one-hour meeting takes about 8 to 9 minutes. No server has been timed yet. Set `AFTERWORD_SERVER_WORKERS` to the number of meetings to process at once; others wait their turn.
- **Disk.** Allow about 20 GB: the image is 10.7 GB and the models 6.3 GB (measured on 0.2.30). Each meeting in progress adds a few hundred MB per hour of recording, briefly.
- **The models**, as installed for the laptops (next section).
- **An HTTPS certificate** that the laptops trust (below).
- **Port 8443** open to the laptops, and only to them. The server needs no outbound internet access, so it is safest to block it. (One speech library's Linux build sends usage data to Microsoft unless told not to; the image tells it not to, and blocking outbound traffic is a second guard.)

A graphics card is not used by this build, except by the optional Cohere speech engine (below), which uses one when the container is given it (`docker run --gpus all`, with NVIDIA's container toolkit). That has not been tried yet.

### The speech engine

By default the server transcribes with the engine each laptop chose (Parakeet). Set `AFTERWORD_SERVER_ENGINE=cohere` to transcribe every meeting with Cohere Transcribe 2 instead. It is more accurate: on a real recording of technical talk it got about half as many words wrong as Parakeet (10.5% against 14.1%) and 13 of 18 technical terms against 6, and on the two test meetings 2.1% against 4.0% and 2.8% against 3.2%, with every word under the right speaker (15 December 2026, `benchmarks/README.md`).

It is much more work, which is why it is the server's and not the laptops'. On a six-core desktop processor, the whole pipeline took 0.6 to 1.6 times the recording's length with it, against 0.3 to 0.5 with Parakeet, so an hour's meeting could take one to one and a half hours on a server without a graphics card; a graphics card should be far quicker, but none has been timed. Each meeting being processed then needs about **9 GB of memory** rather than 6; the container counts 10.4 to 11.1 GB with the model file in its cache, so give it **12 GB a meeting**. Its model is 4.3 GB more: download it with `scripts/setup_models.py --cohere`. The server refuses to start with this setting if the model is missing.

The image itself has been tried (16 December 2026, built from this repository and run with no network, on the same six-core processor through Docker Desktop): the same words as on Windows with both engines, and the board-room test meeting in 120 s with Cohere against 37 s with Parakeet. Keep the models on the server's own disk: read from a Windows folder through Docker Desktop's file sharing, Parakeet took three to five times as long.

## Setting it up

### 1. The models

The server must use exactly the models the laptops use, or voices learned on a laptop would not be recognised on the server. Copy the `models` folder from a laptop's Afterword folder, or from the install zip. Alternatively, run `scripts/setup_models.py` on a machine signed in to Hugging Face, as `docs/INSTALL.md` describes. The server checks every file against `scripts/model_hashes.json` when it starts, and refuses to start if any differs.

Mount the folder writable: the first meeting makes faster copies of two models in it. A `models` folder copied from a laptop that has already processed a meeting has those copies, and can then be mounted read-only.

Keep the models on the Linux machine's own disk or in a Docker volume. On Docker Desktop for Windows, a Windows folder shared into the container is read at about 20 MB a second, which makes the first meeting after each start a minute or more slower.

### 2. The certificate

Laptops connect only over HTTPS. Either:

- **Issue a certificate from your organisation's certificate authority** for the server's name, as for any internal site. Laptops already trust it. Or:
- **Use a certificate the server makes for itself.** Laptops then trust it only by its fingerprint, which each person enters in Settings. Get the fingerprint with `openssl x509 -in cert.pem -noout -fingerprint -sha256`.

Put `cert.pem` (with its chain) and `key.pem` in one folder.

### 3. Build and start

From the Afterword folder (the same version as the laptops; put its version, such as 0.2.26, in place of VERSION):

```
docker build -f server/Dockerfile -t afterword-server:VERSION .   # downloads several GB the first time

sudo mkdir -p /srv/afterword/data
sudo chown 10001 /srv/afterword/data /srv/afterword/models   # the container runs as user 10001

docker run -d --name afterword-server --restart unless-stopped \
  -p 8443:8443 \
  -v /srv/afterword/models:/app/models \
  -v /srv/afterword/data:/data \
  -v /srv/afterword/certs:/certs:ro \
  afterword-server:VERSION
```

#### Behind a reverse proxy (optional)

If a reverse proxy you already run does the HTTPS, the server can serve plain HTTP to it instead: `serve --behind-proxy`, with no certificate. It then listens only on 127.0.0.1, which suits a proxy on the same machine. Inside a container the proxy is outside, so also give `--host 0.0.0.0`, and publish the port to the proxy alone, never to the laptops: nothing on it is encrypted. Let the proxy pass recordings of up to 2 GB and keep each request open for at least 60 seconds.

The image's health check asks `https://127.0.0.1:8443/healthz`, so with plain HTTP it always fails and Docker reports the container as unhealthy. Give it a health check over HTTP instead:

```
docker run -d --name afterword-server --restart unless-stopped \
  -p 127.0.0.1:8443:8443 \
  -v /srv/afterword/models:/app/models \
  -v /srv/afterword/data:/data \
  --health-cmd "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8443/healthz', timeout=5)\"" \
  afterword-server:VERSION serve --behind-proxy --host 0.0.0.0
```

### 4. Give each laptop a key

```
docker exec afterword-server python -m server add-device "Reception laptop"
```

The key is shown once. On that laptop, open Afterword's Settings, then Processing server. Choose to process meetings on the server, and enter the server's address (for example `https://afterword.example.org:8443`) and the key. Add the certificate's fingerprint too, if you used one the server made for itself. **Test connection** confirms it works.

To list the laptops, or to take a lost laptop's key away (it stops working at once):

```
docker exec afterword-server python -m server list-devices
docker exec afterword-server python -m server remove-device "Reception laptop"
```

## Settings

All are environment variables (`docker run -e NAME=value`).

| Variable | Default | Meaning |
|---|---|---|
| `AFTERWORD_SERVER_WORKERS` | 1 | Meetings processed at once |
| `AFTERWORD_SERVER_KEEP_HOURS` | 24 | A job, collected or not, is deleted this long after it was made |
| `AFTERWORD_SERVER_JOB_HOURS` | 6 | Processing one meeting is stopped after this long |
| `AFTERWORD_SERVER_MAX_TRACK_MB` | 2048 | The largest recording accepted, per track |
| `AFTERWORD_SERVER_ENGINE` | (the laptop's) | `cohere` transcribes every meeting with Cohere Transcribe 2 (above); also `parakeet`, `parakeet-int8`, `whisper` |
| `AFTERWORD_SERVER_LIBRARY` | off | `on` makes the server keep a shared library (next section) |
| `AFTERWORD_SERVER_MIN_FREE_MB` | 2048 | The shared library refuses a file that would leave the disk with less free space than this |
| `AFTERWORD_SERVER_KEEP_SOUND_DAYS` | 0 | The shared library deletes a meeting's sound this many days after the meeting, keeping its transcript, summary and voices; 0 keeps it until the meeting is deleted |

## Shared library (optional)

Off unless you switch it on with `AFTERWORD_SERVER_LIBRARY=on`. The design is in [docs/shared-library-design.md](../docs/shared-library-design.md).

**The laptops take part once their users choose to.** Under Settings, Processing server, *Share people and voices with the other computers that use this server* shares people and voiceprints, and *Share meetings too* shares processed meetings, recordings included. Both are off to begin with.

With a shared library, the server keeps meetings, people and voiceprints so that every laptop shows the same meetings and recognises the same voices. This changes what the server keeps:

| What | How long |
|---|---|
| Each meeting's recording, transcript, summary and voices | Until someone deletes the meeting on a laptop. A meeting processed here for a laptop that shares its meetings keeps its recording in the library instead of having it deleted with the job. |
| People's names and emails, and their voiceprints, each with a few seconds of their speech | Until someone forgets the person, or deletes the voiceprint, on a laptop |
| A record that a meeting, person or voiceprint was deleted: its id only, with no name, voice or file | For good, so a laptop that was switched off cannot put the data back |

It is all under `library` in the data folder: `library.db`, and one folder per meeting in `library/meetings`.

- **Back it up.** With a library, the server holds the master copy. A laptop keeps the meetings it recorded or opened, but not the others. Back up the whole data folder while the server is stopped, or with a snapshot of the volume.
- **Encrypt the disk.** It now holds recordings and voiceprints for as long as they are kept.
- **Disk.** Sound is nearly all of it: up to about 400 MB for each hour of meeting (to be measured). The library refuses new files when the disk is nearly full, and the laptops say so.
- **Keeping sound for a set time.** Set `AFTERWORD_SERVER_KEEP_SOUND_DAYS` to delete each meeting's two tracks that many days after the meeting (looked for once an hour). The transcript, summary and voices stay, and so does any copy a laptop already has. Elsewhere the meeting says *sound no longer kept*, and it can no longer be played there or processed again. Off by default. Each laptop has its own limit for its copies, in Settings (Recording), also off by default; a laptop's own limit never deletes the server's copy, and a recording the server still keeps is fetched again when the meeting is opened.

### Libraries

Laptops in the same library share everything in it. Laptops in different libraries share nothing. A laptop is put in a library when it is given its key, and every laptop is in `Everyone` unless you name another:

```
docker exec afterword-server python -m server add-device "Board laptop" --library Board
docker exec afterword-server python -m server list-libraries
```

`list-libraries` shows what each library holds (and how much of it is sound), which laptops are in it, how much room is left on the disk, and how long sound is kept. To move a laptop to another library, remove it and add it again; it gets a new key.

A removed laptop's key stops working at once, but what that laptop already holds stays on it. Disk encryption on the laptops is what protects a lost one.

## Updating

Laptops and server should run the same version of Afterword. A laptop compares the server's voice model with its own before sending anything. If they differ, the laptop processes its meetings itself and says why. To update, build the image from the new version's folder, replace the container, and keep the same `/data` and `/models` volumes. Update the models first if the new version's `scripts/model_hashes.json` has changed.

## Checking on it

- `docker logs afterword-server` shows each job as it is created, finished or failed, with how long it took.
- `https://<server>:8443/healthz` answers `{"ok": true}` without a key. Docker's health check uses it, over HTTPS (behind a proxy, see above).
- A meeting that fails on the server for the server's own reasons (a restart, an unexpected error) is processed by the laptop instead. A meeting that fails because of the recording itself fails on the laptop with the same message.
