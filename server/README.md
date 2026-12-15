# Afterword processing server

For the IT team running it. The design, and the reasons behind it, are in [docs/server-design.md](../docs/server-design.md).

Afterword records meetings on each person's laptop. With this server, a laptop sends the recording here when a meeting ends, the server makes the transcript, and the laptop collects it. The server then deletes everything. Laptops that cannot reach the server process meetings themselves, or wait for it, as each person chooses in Settings. The server is optional, and nothing on the laptops depends on it.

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

A graphics card is not used by this build.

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

## Updating

Laptops and server should run the same version of Afterword. A laptop compares the server's voice model with its own before sending anything. If they differ, the laptop processes its meetings itself and says why. To update, build the image from the new version's folder, replace the container, and keep the same `/data` and `/models` volumes. Update the models first if the new version's `scripts/model_hashes.json` has changed.

## Checking on it

- `docker logs afterword-server` shows each job as it is created, finished or failed, with how long it took.
- `https://<server>:8443/healthz` answers `{"ok": true}` without a key. Docker's health check uses it, over HTTPS (behind a proxy, see above).
- A meeting that fails on the server for the server's own reasons (a restart, an unexpected error) is processed by the laptop instead. A meeting that fails because of the recording itself fails on the laptop with the same message.
