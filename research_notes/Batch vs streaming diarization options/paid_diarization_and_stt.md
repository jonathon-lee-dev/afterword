# Paid (commercial) speaker diarization and speech-to-text: cloud APIs and licensed on-premises / on-device products, as of December 2026

Reading notes for the report writer:

- Every price and feature below was read on **9 December 2026** unless another date is given. Currency is stated per item (most are USD; pyannoteAI and Gladia publish in EUR). No AUD conversion was done.
- Pages were read through an automated page-to-text fetcher. Numbers that vendors show only in charts or script-rendered tables could not be read (flagged under Gaps). Where a column mapping or label was ambiguous, that is flagged in the bullet.
- "Vendor-published" means the vendor measured its own product. DER = diarization error rate, WER = word error rate, lower is better. DER figures from different sources are **not comparable** with each other (different collars, overlap scoring, annotations, speaker-count settings).
- Product generations have moved on from the names in the brief: pyannoteAI now sells Precision-3 and Live-1; AssemblyAI's current models are "AssemblyAI-STT-3.7" (batch) and "-Realtime"; ElevenLabs has Scribe v3 and Scribe v3 Live; OpenAI has gpt-transcribe and gpt-live-transcribe and has deprecated gpt-4o-transcribe-diarize; Mistral has Voxtral 3; Soniox is on v6 real-time.

## 1. pyannoteAI: current paid models, DER versus community-1, price, self-hosting, streaming, voiceprints, data handling

### Takeaway
pyannoteAI's paid batch model is now Precision-3 (vendor-published DER 13.5% on AMI-SDM versus 19.9% for the open community-1) at about EUR 0.11 per audio hour inside a minimum EUR 19/month plan, and it now sells a streaming model, Live-1 (up to 8 speakers, sub-300 ms labels, no voiceprint matching). Running Precision models without sending audio to pyannoteAI is Enterprise-only with no published price; the hosted service deletes results after 24 hours and processes in the EEA on request, with no Australian region.

### Cited Findings

Models and features
- Four models are documented: **Precision-3** ("latest and most accurate"; tunable detection, frame-level probabilities, speaker identification, hosted transcription), **Precision-2** (previous generation and still the API default when no `model` is set), **Live-1** (streaming over WebSocket), and **Community-1** (open source; hosted "at cost" or self-hosted via pyannote.audio 4.0) — [pyannoteAI docs, Models](https://docs.pyannote.ai/models)
- The docs state Precision-3 is "34.2% more accurate on average than Community-1" and Precision-2 "28% more accurate on average than Community-1" (vendor claim) — [pyannoteAI docs, Models](https://docs.pyannote.ai/models)
- Voiceprints / speaker identification (matching against pre-enrolled voiceprints, with confidence per candidate) are available on Precision-3 and Precision-2 only; **not** on Community-1 or Live-1 — [pyannoteAI docs, Models](https://docs.pyannote.ai/models); [pyannoteAI pricing](https://www.pyannote.ai/pricing)
- "STT Orchestration" returns speaker-attributed transcripts using Parakeet v3 0.6b or Whisper Large v3 turbo with Precision diarization; a "bring your own STT" variant is cheaper — [pyannoteAI pricing](https://www.pyannote.ai/pricing)

Vendor-published DER (%), pre-recorded models, "last updated October 2026" (evaluation collar/overlap settings not stated on the page read) — [pyannoteAI docs, Models](https://docs.pyannote.ai/models)

| Dataset | Community-1 | Precision-2 | Precision-3 |
|---|---|---|---|
| AISHELL-4 | 11.7 | 11.4 | 10.4 |
| AliMeeting (channel 1) | 20.3 | 15.2 | 11.1 |
| AMI (IHM, headset) | 17.0 | 12.9 | 10.7 |
| AMI (SDM, single distant mic) | 19.9 | 15.6 | 13.5 |
| AVA-AVD | 44.6 | 37.1 | 32.7 |
| CALLHOME (part 2) | 26.7 | 16.6 | 15.6 |
| DIHARD 3 (full) | 20.2 | 14.7 | 14.5 |
| Ego4D (dev.) | 46.8 | 39.0 | 36.8 |
| MSDWild | 22.8 | 17.3 | 15.3 |
| RAMC | 20.8 | 10.5 | 10.5 |
| REPERE (phase 2) | 8.9 | 7.4 | 7.8 |
| VoxConverse (v0.3) | 11.2 | 8.5 | 8.6 |

- Self-hosted Precision-3 has three operating modes with vendor-published average DER: accuracy 14.3, balance 14.9, speed 15.5; these modes are not available through the API — [pyannoteAI docs, Models](https://docs.pyannote.ai/models)
- Vendor blog: on speaker counting, Precision-2 "gets the exact count on 70% of a 250-file internal set (2–10 speakers)"; Community-1 beats the older 3.1 on 11 of 12 datasets (AMI-SDM 22.7% to 19.9%) — [pyannoteAI blog, build vs buy](https://www.pyannote.ai/blog/build-vs.-buy-the-real-cost-of-self-hosting-diarization)

Streaming (Live-1)
- Live-1: 16 kHz mono in 100 ms chunks over WebSocket; emits speaker start/end events; "sub-300ms speaker labels"; **up to 8 speakers and up to 5 hours per stream**; no speaker identification and no hosted transcription — [pyannoteAI docs, Models](https://docs.pyannote.ai/models)
- Vendor-published Live-1 DER on DIHARD III (all languages): 19.8% (false alarm 4.8, missed 7.7, confusion 7.3). On the DIHARD III "meeting" domain Live-1 scored 44.6% — [pyannoteAI blog, streaming diarization benchmark, 8 Dec 2026](https://www.pyannote.ai/blog/streaming-diarization-benchmark)
- The same post states early streaming predictions can be revised as more audio arrives and that its figures reflect finalized output, not the partial output an application consumes live — [pyannoteAI blog, streaming diarization benchmark](https://www.pyannote.ai/blog/streaming-diarization-benchmark)

Pricing (EUR, seen 9 Dec 2026)
- Plans: Developer EUR 19/month including EUR 19 usage credit; Starter EUR 99/month including EUR 99 credit; Enterprise custom, volume-based. Trial: "150 hours of identification and 10 voiceprints for one month" — [pyannoteAI pricing](https://www.pyannote.ai/pricing)
- Per audio hour (Developer / Starter): Precision-3 batch EUR 0.112 / 0.096; Community-1 hosted EUR 0.035 / 0.035; Live-1 streaming EUR 0.198 / 0.170; STT Orchestration EUR 0.168 / 0.144; STT Orchestration with your own STT EUR 0.146 / 0.125; voiceprint EUR 0.015 per voiceprint created. The plan-to-column mapping was inferred from an unlabeled table and is corroborated by the vendor blog's Developer/Starter figures — [pyannoteAI pricing](https://www.pyannote.ai/pricing); [pyannoteAI blog, build vs buy](https://www.pyannote.ai/blog/build-vs.-buy-the-real-cost-of-self-hosting-diarization)
- The August 2026 vendor blog lists the same EUR 0.112 / 0.096 against Precision-2, and says plan fees are "credit-inclusive rather than additional" and that streaming and on-premise are priced separately — [pyannoteAI blog, build vs buy](https://www.pyannote.ai/blog/build-vs.-buy-the-real-cost-of-self-hosting-diarization)

Self-hosted / on-premises / offline
- Self-hosting Precision-3 and Precision-2 "is available on Enterprise plans"; deployment row on the pricing page reads "SaaS-API, On-Premise, On-Device, Custom"; no licence terms, price or hardware (GPU/CPU) requirements are published — [pyannoteAI docs, Models](https://docs.pyannote.ai/models); [pyannoteAI pricing](https://www.pyannote.ai/pricing)
- An AWS Marketplace listing "pyannoteAI Precision Diarization" (Precision-2 model) runs as a SageMaker model package in the customer's own AWS account: USD 3.404 per host-hour for batch and USD 2.714 per host-hour for real-time inference on the recommended ml.g4dn.xlarge (a GPU instance), plus AWS infrastructure cost; billing is by instance running time, not audio volume — [AWS Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-lrqk7ft4fhk2c)
- The open Community-1 route is free: pyannote.audio code is MIT, Community-1 weights are CC-BY-4.0; the vendor says it runs on "a single modern NVIDIA GPU" and that the open pipeline is batch only ("Real-time streaming requires Live-1 on the API") — [pyannoteAI blog, build vs buy](https://www.pyannote.ai/blog/build-vs.-buy-the-real-cost-of-self-hosting-diarization)

Data handling and region
- Retention (all plans): audio fetched from a URL is not kept after processing; uploaded audio is deleted within 48 hours; **job results including voiceprints are deleted 24 hours after the job completes**; stream audio is never stored (metadata kept for billing) — [pyannoteAI docs, Data retention](https://docs.pyannote.ai/data-retention)
- Core services are hosted in the EEA; job processing "may run in any region by default" unless the EU processing region is selected; Live-1 sessions always run in the EEA. Customer data is never used for training — [pyannoteAI docs, Data retention](https://docs.pyannote.ai/data-retention)
- Compliance claims: GDPR, SOC 2 Type II, HIPAA with BAA for enterprise — [pyannoteAI pricing](https://www.pyannote.ai/pricing)

### Inferences
- Because voiceprints are returned in job results and deleted after 24 hours, the customer stores the voiceprint and re-sends it with each identification job; the voiceprint still transits pyannoteAI's cloud on every use, which conflicts with a "voiceprints are not uploaded" requirement unless the Enterprise self-hosted route is taken.
- Live speaker labels with enrolled-voice naming are not available from pyannoteAI in one product: Live-1 has no identification, and the Precision models are batch.
- The only published "run it in your own environment" price for a Precision model is the SageMaker listing, which is still a cloud deployment (the customer's AWS account, GPU instance), not an offline laptop.
- On the single-distant-microphone meeting benchmark closest to a board-room table microphone (AMI-SDM), the vendor's own numbers put the paid gain at 19.9% to 13.5% DER, roughly a one-third relative reduction.

### Gaps
- The comparison chart on pyannote.ai/benchmark (Precision-3 and Community-1 versus AssemblyAI Universal-Pro-3.5, Deepgram Nova-3, ElevenLabs Scribe-v2, Soniox STT-async-v5, Speechmatics on 10 DIHARD domains, 259 recordings, about 67 hours) renders its numbers in a chart; the per-system DER values could not be read — [pyannoteAI benchmark page](https://www.pyannote.ai/benchmark). A search snippet attributed "average DER from 16.02 to 14.35" (Precision-2 to Precision-3) to this benchmark, but that was not confirmed on the page.
- No published price, minimum commitment or hardware specification for the Enterprise on-premise / on-device Precision licence; whether it can run CPU-only on a Windows laptop is not stated anywhere found.
- Whether a pay-as-you-go account without the EUR 19/month plan exists was not confirmed. Billing granularity (per second/minute) was not confirmed.

## 2. Cloud speech APIs: price, diarization in batch and streaming, accuracy, limits, speaker identification, retention, residency, self-hosting

### Takeaway
Hosted batch transcription with diarization now costs roughly USD 0.10–0.36 per audio hour from the specialist vendors and streaming with speaker labels roughly USD 0.12–0.42 per hour, so price is negligible at this workload; the differences that matter are whether audio can stay in Australia (Deepgram and Speechmatics offer Australian processing; OpenAI and Azure have Australian regions; pyannoteAI, AssemblyAI, ElevenLabs and Soniox did not show one) and whether streaming diarization exists at all (not on Google Chirp 3 or OpenAI Realtime). True offline options from these vendors are enterprise-quoted and mostly need NVIDIA GPUs.

### Cited Findings

AssemblyAI (USD)
- Batch: AssemblyAI-STT-3.7 USD 0.21/h; Universal-2 USD 0.15/h. Streaming (billed on WebSocket session duration): AssemblyAI-STT-3.7-Realtime USD 0.30/h; -Realtime-Agent USD 0.45/h — [AssemblyAI pricing](https://www.assemblyai.com/pricing)
- Diarization add-on: batch +USD 0.02/h (standard) or +USD 0.065/h (experimental); streaming +USD 0.12/h. Speaker identification add-on +USD 0.02/h (batch). Keyterms +USD 0.05/h batch, included in streaming — [AssemblyAI pricing](https://www.assemblyai.com/pricing)
- Streaming diarization: `max_speakers` 1–10 (hard cap; extra speakers merged into nearest label); turns under about 1 second are labeled "PENDING"; overlapping speech is assigned to a single speaker; first 1–2 turns may be misassigned; the docs describe generic labels within one session and do not mention enrolled-voice identification in streaming — [AssemblyAI docs, streaming speaker diarization](https://www.assemblyai.com/docs/speech-to-text/universal-streaming/speaker-diarization)
- Retention: uploaded audio deletion begins at 24 hours (max 48) without a TTL; transcripts at 30 days unless a TTL (as short as one hour) is set; streaming has zero retention of audio and transcripts if opted out of training. Residency: US and EU endpoints at the same price; no Australia/APAC region mentioned — [AssemblyAI FAQ, data retention](https://www.assemblyai.com/docs/faq/how-long-is-my-data-retained); [AssemblyAI pricing](https://www.assemblyai.com/pricing)
- Self-hosted: streaming (STT-3.7-Realtime-Agent) and "Sync" (Universal-3.6 Pro, files up to an hour, with diarization) on the customer's NVIDIA GPUs (RTX PRO 6000 Blackwell, L40S, RTX PRO 4500 Blackwell); the async pre-recorded API is cloud only; priced per audio hour or flat licence via sales; a licence proxy contacts AssemblyAI to validate and report usage; air-gapped is "talk to us" — [AssemblyAI self-hosted](https://assemblyai.com/deployments/self-hosted)
- Accuracy: AA-WER 2.51% (AssemblyAI-STT-3.7) on Artificial Analysis — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text). Vendor-published diarization numbers are in section 4.

Deepgram (USD)
- Pre-recorded Nova-3 monolingual USD 0.0043/min pay-as-you-go (USD 0.0036 Growth), **diarization included**; streaming Nova-3 monolingual USD 0.0048/min, Flux English USD 0.0065/min; streaming diarization add-on USD 0.0020/min; billed per second; USD 200 free credit that does not expire; Growth plan from USD 4,000/year prepaid — [Deepgram pricing](https://deepgram.com/pricing)
- Diarization: batch diarizer has v1 and v2 (`latest` = v2) and returns speaker plus confidence per word; streaming diarizer is v1 only (v2 returns a validation error) and returns speaker only. The page does not state a maximum speaker count or whether Flux supports diarization — [Deepgram docs, diarization](https://developers.deepgram.com/docs/diarization)
- **Australian endpoint**: `api.au.deepgram.com` "runs exclusively on Australian infrastructure", storage and inference in-country; with opt-out, "no customer content is accessed or otherwise processed across Australian borders for any purpose"; an AU Data Processing Agreement and APP 8 support are stated. EU and US endpoints also exist. `mip_opt_out=true` is described as zero data retention — [Deepgram docs, data privacy compliance](https://developers.deepgram.com/docs/data-privacy-compliance)
- Self-hosted: Docker/Podman/Kubernetes require an Enterprise plan and NVIDIA GPUs; components register with Deepgram's licence server and report usage metadata; request data is held only in memory. The SageMaker deployment "runs fully airgapped" and is billed through AWS Marketplace — [Deepgram docs, self-hosted introduction](https://developers.deepgram.com/docs/self-hosted-introduction); [Deepgram pricing](https://deepgram.com/pricing)
- Accuracy: AA-WER 5.18% (Nova-3) — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text). Independent-ish DER in section 4 (OpenBench average 0.56 with a language-autodetect caveat).

Speechmatics (USD)
- List per hour: pre-recorded Standard USD 0.45, Enhanced USD 0.75; real-time Standard USD 0.45, Enhanced USD 0.80; speaker diarization "available" in all four; USD 100 free credits; opting in to model training gives 33% off — [Speechmatics pricing](https://www.speechmatics.com/pricing)
- **Data processing location choice of EU, US or AUS on Free and Pro as well as Enterprise** — [Speechmatics pricing](https://www.speechmatics.com/pricing)
- Containers (on-prem), virtual appliance, on-device and hybrid are Enterprise only, quoted by sales — [Speechmatics pricing](https://www.speechmatics.com/pricing)
- Real-time diarization: labels S1, S2… in order of appearance; no speaker limit by default (`max_speakers` optional, 2 or more); `speaker_sensitivity` and `prefer_current_speaker` tuning; punctuation is used to correct labels at sentence boundaries — [Speechmatics docs, realtime diarization](https://docs.speechmatics.com/speech-to-text/realtime/realtime-diarization)
- Speaker identification by enrolled voice: enrol from 5–30 second clips, then identifiers are passed into jobs; supported in batch, real-time and Agent STT; max 50 identifiers per session; identifiers are tied to the model version; on-prem the customer manages the identifier secrets; on-prem batch identification needs the GPU container; not supported by the Melia 1 and Oak 1 models — [Speechmatics docs, speaker identification](https://docs.speechmatics.com/speech-to-text/features/speaker-identification)
- On-prem hardware: a CPU container exists "for deployments where GPUs are not available", but the latest and most accurate models are in the GPU container (NVIDIA GPU with at least 16 GB) — [Speechmatics docs, CPU container](https://docs.speechmatics.com/deployments/container/cpu-speech-to-text); [Speechmatics docs, GPU container](https://docs.speechmatics.com/deployments/container/gpu-speech-to-text)
- Accuracy: AA-WER Enhanced 4.05%, Standard 5.12%, Melia 4.87% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Rev.ai (USD)
- Async: Reverb English USD 0.20/h; Reverb foreign language USD 0.30/h; Whisper Large USD 0.005/min; 15-second minimum; free credits equal to 5 hours — [Rev.ai pricing](https://www.rev.ai/pricing)
- Rev's 2024 blog: Reverb and Reverb Turbo "include diarization"; self-hosted Reverb USD 0.20/h and Reverb Turbo USD 0.10/h under a commercial licence (free "Rev Model Non-Production License" for evaluation, research and personal use only) — [Rev blog, Oct 2024](https://www.rev.com/blog/speech-to-text-technology/open-source-asr-diarization-models)
- Accuracy: AA-WER 5.92% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Gladia (EUR)
- Self-serve, 0–100 h/month: Solaria-3 async EUR 0.16/h, real-time EUR 0.38/h; Solaria-1 async EUR 0.27/h, real-time EUR 0.47/h; EUR 50 free credits. Diarization included in async; real-time diarization listed as a EUR 0.11/h add-on (the page also lists "Live diarization" as a self-serve feature without a price) — [Gladia pricing](https://www.gladia.io/pricing)
- On-prem, self-hosted and air-gapped hosting and zero data retention are on the custom "Pro" tier only; self-serve is opted in to model training by default with opt-out — [Gladia pricing](https://www.gladia.io/pricing)
- Accuracy: AA-WER Solaria-3 3.23%, Solaria-1 4.07% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text). AssemblyAI's November 2026 comparison recorded Gladia Solaria as returning no speaker labels in streaming, which conflicts with Gladia's pricing page — [AssemblyAI blog](https://www.assemblyai.com/blog/top-speaker-diarization-libraries-and-apis)

Soniox (USD)
- Async USD 0.10/h; real-time (stt-rt-v6) USD 0.12/h; diarization, language identification and formatting included at no extra charge — [Soniox pricing](https://soniox.com/pricing)
- Diarization: up to 15 speakers per session; the docs say to "expect higher attribution errors" in real time than async, that real-time attributions "can switch temporarily and stabilize as more context is available", and that endpoint detection reduces diarization accuracy — [Soniox docs, speaker diarization](https://docs.soniox.com/stt/concepts/speaker-diarization)
- Regions: US, EU and Japan; Australia listed as "coming soon" in a November 2025 post. Soniox says it does not store audio or transcripts unless requested through a storing service such as the async API, and never trains on API content — [Soniox blog, sovereign cloud](https://soniox.com/blog/2025-11-19-sovereign-cloud); [Soniox docs, data residency](https://soniox.com/docs/stt/data-residency); [Soniox docs, security and privacy](https://soniox.com/docs/stt/security-and-privacy)
- Accuracy: AA-WER 3.81% (v5 async) — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

ElevenLabs Scribe (USD)
- Scribe v3 and Scribe v2 batch USD 0.20/h; Scribe v3 Live and Scribe v2 Realtime USD 0.22/h; keyterm prompting +USD 0.05/h; free tier includes 4.5 h batch and 2.5 h real-time. Scribe v1 no longer listed — [ElevenLabs API pricing](https://elevenlabs.io/pricing/api)
- Diarization: batch up to 32 speakers, files up to 5 GB / 15 hours; Scribe v3 Live supports `diarize=true` with "draft speaker labels" in partial transcripts and a separate diarized transcript after each committed transcript; real-time speaker limit not stated. Vendor claims: Scribe v3 "27% fewer word errors than Scribe v2 on FLEURS"; no DER published — [ElevenLabs docs, speech to text](https://elevenlabs.io/docs/overview/capabilities/speech-to-text)
- Residency: US default; isolated EU, India and Singapore environments, Enterprise only; no Australia. Zero Retention Mode is optional and enabled separately — [ElevenLabs docs, data residency](https://elevenlabs.io/docs/overview/administration/data-residency)
- Accuracy: AA-WER Scribe v3 1.95%, Scribe v2 2.18% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

OpenAI (USD)
- gpt-4o-transcribe USD 0.006/min; gpt-4o-mini-transcribe USD 0.003/min; gpt-4o-transcribe-diarize USD 0.006/min; gpt-transcribe USD 0.0045/min; Whisper USD 0.006/min; live transcription (gpt-live-transcribe, gpt-realtime-whisper) USD 0.017/min — [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)
- gpt-4o-transcribe-diarize: up to four known-speaker reference clips of 2–10 seconds; 25 MB upload limit; needs `chunking_strategy` for audio over 30 seconds; speaker assigned only when a segment is finalized; **not available in the Realtime API**; **deprecated, shutting down 26 February 2027**. The guide recommends gpt-transcribe for recordings and gpt-live-transcribe for live audio and does not say either diarizes — [OpenAI speech-to-text guide](https://developers.openai.com/api/docs/guides/speech-to-text)
- Data: `/v1/audio/transcriptions` has no default retention, is not used for training and is Zero Data Retention eligible; Realtime keeps abuse-monitoring logs for 30 days unless ZDR — [OpenAI, your data](https://developers.openai.com/api/docs/guides/your-data)
- Residency: Australia is a data-residency region (`au.api.openai.com`), with `/v1/audio/transcriptions` among listed endpoints; region is fixed at project creation; 10% price uplift for models released on or after 5 March 2026 (read from search snippets of the page; the per-model table for Australia was not confirmed) — [OpenAI data residency guide](https://developers.openai.com/api/docs/guides/data-residency)
- Accuracy: AA-WER GPT Transcribe 3.31%, GPT-4o Transcribe 3.96% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Google Cloud Speech-to-Text (USD)
- V2 standard models including Chirp: USD 0.016/min for the first 500,000 min/month; dynamic batch USD 0.003/min — [Google Cloud STT pricing](https://cloud.google.com/speech-to-text/pricing?hl=en)
- Chirp 3: speaker diarization is supported in `Recognize` and `BatchRecognize` but **not in `StreamingRecognize`**; needs a regional endpoint (us, eu, or specific regions such as asia-southeast1); no Australian region mentioned on the page — [Google Cloud docs, Chirp 3](https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3)
- Accuracy: AA-WER Chirp 3 4.32%; Gemini 3.5 Transcribe 2.60% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Azure AI Speech (USD, Australia East retail price list)
- Australia East meters: real-time speech to text USD 1.00/h; batch USD 0.18/h; "Enhanced Feature Audio" add-on USD 0.30/h (the pricing page describes diarization as a per-hour real-time add-on; the mapping of that meter to diarization is my reading); fast transcription USD 0.36/h (promo meter USD 0.10/h); conversation transcription audio USD 1.20/h — [Azure retail prices API, australiaeast](https://prices.azure.com/api/retail/prices?$filter=serviceName%20eq%20%27Foundry%20Tools%27%20and%20armRegionName%20eq%20%27australiaeast%27%20and%20contains(productName,%27Speech%27)); [Azure Speech pricing page](https://azure.microsoft.com/en-us/pricing/details/speech/)
- Free tier: 5 audio hours of real-time transcription per month; batch not supported on free — [Azure Speech pricing page](https://azure.microsoft.com/en-us/pricing/details/speech/)
- Real-time diarization: generic labels Guest-1, Guest-2…; interim results show `Unknown` until the speaker is identified, and only if intermediate diarization is switched on; fast transcription is recommended for files — [Microsoft Learn, real-time diarization quickstart](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/get-started-stt-diarization)
- Containers: speech-to-text and a new **fast transcription container (supports speaker diarization)**; connected containers must send billing data to Azure; disconnected (offline) use requires an application, approval and a commitment plan — [Microsoft Learn, Speech containers overview, updated 30 Nov 2026](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-container-overview)
- Container prices: connected speech-to-text commitment from USD 1,520/month (2,000 h tier); disconnected speech-to-text USD 74,100/year (10K tier) plus USD 22,230/year for add-ons; "Fast Transcription Disconnected 2K" USD 8,208/year — [Azure retail prices API, australiaeast](https://prices.azure.com/api/retail/prices?$filter=serviceName%20eq%20%27Foundry%20Tools%27%20and%20armRegionName%20eq%20%27australiaeast%27%20and%20contains(productName,%27Speech%27))
- Accuracy: AA-WER Azure Speech 11-2026 2.65%; MAI-Transcribe-2.5 1.95% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

AWS Transcribe (USD)
- Worked examples on the pricing page (US East): batch USD 0.006/min, streaming USD 0.01/min; speaker diarization at no extra charge; free tier 60 min/month for 12 months — [AWS Transcribe pricing](https://aws.amazon.com/transcribe/pricing/)
- Diarization in both batch and streaming; up to 30 speakers — [AWS Transcribe docs, diarization](https://docs.aws.amazon.com/transcribe/latest/dg/diarization.html)
- Accuracy: AA-WER 4.12% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Mistral Voxtral
- Voxtral Mini Transcribe 3 (batch; speaker labels, segment timestamps, custom vocabulary), Voxtral Small Transcribe 3 (higher quality, "transcription only at launch"), Voxtral Mini Transcribe Realtime 3 (streaming delay 80–2,400 ms; diarization not mentioned) — [Mistral docs, audio overview](https://docs.mistral.ai/en/studio-api/audio/overview)
- An earlier realtime model has open weights under Apache 2.0 (`mistralai/Voxtral-Mini-4B-Realtime-2602`, 4B parameters); batch handles recordings up to 3 hours — [Mistral docs, speech to text](https://docs.mistral.ai/capabilities/audio/speech_to_text/)
- Price as listed by Artificial Analysis: Voxtral Mini Transcribe 3 USD 3.50 per 1,000 min, Small Transcribe 3 USD 4.00; AA-WER 2.22% and 2.09% — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Cohere Transcribe
- Open-weights 2B-parameter ASR model under Apache 2.0; the docs state it does not provide timestamps or speaker diarization — [Cohere docs, Transcribe](https://docs.cohere.com/docs/transcribe)
- AA-WER 4.57% at USD 0.00 listed price — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

NVIDIA Riva / Speech NIM (self-hosted)
- ASR NIM requires an NVIDIA GPU with at least 16 GB VRAM; no CPU-only mode is listed. Sortformer speaker-diarization profiles exist for Parakeet CTC/RNNT models in offline and streaming modes; Canary, Whisper and Nemotron ASR Streaming list none — [NVIDIA Speech NIM ASR support matrix 26.07](https://docs.nvidia.com/nim/speech/26.07.0/reference/support-matrix/asr.html)
- Streaming Sortformer checkpoints are four-speaker models — [Hugging Face, nvidia/diar_streaming_sortformer_4spk-v2](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2)
- Production NIM use needs NVIDIA AI Enterprise; an NVIDIA forum reply gives USD 4,500 per GPU per year for the Essentials licence; a free 90-day evaluation licence is offered — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/clarity-on-nvidia-riva-pricing-for-startups/272455); [NVIDIA Riva, get started](https://www.nvidia.com/en-au/ai-data-science/products/riva/get-started/)

### Inferences
- For a privacy position of "audio may leave the laptop but must stay in Australia", the candidates with a stated Australian processing location are Deepgram (dedicated AU endpoint with in-country storage and inference), Speechmatics (AUS selectable on self-serve tiers), Azure (Australia East) and OpenAI (AU residency project). For "audio never leaves the organisation", every cloud vendor's answer is an enterprise-quoted, GPU-based container, except Azure's published disconnected-container prices, which start at about USD 8,208/year.
- Speechmatics is the only cloud vendor found that documents enrolled-voice speaker identification in real-time mode as well as batch; OpenAI's known-speaker feature is on a model with a published shutdown date.
- Batch diarization is bundled or nearly free almost everywhere; streaming diarization is where vendors charge extra (AssemblyAI +USD 0.12/h, Deepgram +USD 0.12/h equivalent, Gladia +EUR 0.11/h, Azure +USD 0.30/h) or do not offer it (Google Chirp 3, OpenAI Realtime, apparently Mistral realtime).

### Gaps
- AWS Transcribe price for Asia Pacific (Sydney) was not shown on the page text read; only US East worked examples were confirmed.
- Azure pay-as-you-go prices are masked ("$-") on the pricing web page; the figures above come from Microsoft's retail price API for australiaeast. Speaker-count limits and regional availability of real-time diarization were in a truncated part of the Learn page.
- Rev.ai streaming price and whether streaming includes diarization were not on the pricing page; the self-hosted prices are from a 2024 blog and may be stale.
- Mistral's own per-minute Voxtral prices and whether diarization costs extra were not on the pages read (prices above are as listed by Artificial Analysis).
- Deepgram hosted retention periods (the "Your Data at Deepgram" page) and Deepgram maximum speakers were not read. Speechmatics retention periods were not read.
- No vendor other than pyannoteAI publishes per-dataset DER on its own documentation pages that I could read; Deepgram, Speechmatics, Soniox, ElevenLabs, Google, Azure, AWS and OpenAI publish no DER in the pages fetched.
- Cohere hosted API per-minute price and any streaming support were not confirmed on Cohere's own pages.

## 3. On-device commercial SDKs that run locally without the cloud

### Takeaway
The commercial on-device options are priced for product companies, not a five-person organisation: Picovoice is reported at USD 6,000/year (not confirmed on its own page) and its own benchmark shows its accuracy below open Whisper and pyannote; Argmax has a 1,000-licence monthly minimum and no Windows support found; Speechmatics On-Device supports Windows 11 and macOS with local diarization but is early-access, enterprise-licensed and needs a GPU with 2 GB VRAM on Windows.

### Cited Findings

Picovoice (Falcon diarization, Cheetah streaming STT, Leopard batch STT, Eagle speaker recognition)
- Platforms: Linux, Windows, macOS, Android, iOS, web browsers, Raspberry Pi. Picovoice states there are "no dedicated free or paid plans for personal or non-commercial use"; a one-time free trial exists for enterprise developers — [Picovoice FAQ](https://picovoice.ai/docs/faq/general/)
- Price (third-party report, **not confirmed on Picovoice's own page**, which did not render): Foundation plan USD 6,000/year for early-stage companies, 25,000 minutes/month for Cheetah, Leopard and Falcon; Enterprise from USD 30,000/year; free plan non-commercial with 250 minutes/month — [Activepieces, Picovoice pricing 2026](https://www.activepieces.com/blog/picovoice-pricing-2026-free-foundation-enterprise)
- Falcon vendor-published benchmark (VoxConverse English test subset; collar not stated): DER Falcon 10.3%, pyannote.audio 9.0%, Amazon 11.1%, Azure 15.7%, Google Enhanced 24.0%, Google 50.2%. JER Falcon 19.9%, pyannote 27.4%. Memory 0.1 GB versus 1.5 GB for pyannote; core-hours 2 versus 442 — [Picovoice speaker-diarization-benchmark, GitHub](https://github.com/Picovoice/speaker-diarization-benchmark)
- STT vendor-published benchmark, average English WER over LibriSpeech test-clean/test-other, TED-LIUM and CommonVoice: Leopard 9.7%; Cheetah (streaming) 7.7%; Whisper Large V3 5.7%; Whisper Medium 6.1%; Whisper Small 7.0%; Whisper Base 9.5%; Whisper Tiny 12.7%; Amazon 4.3%; Azure 5.5%; Google 8.9%. Core-hours: Leopard 2.6, Cheetah 8.7, Whisper Small 98.8, Whisper Medium 152.2. Model size: Leopard 37 MB, Cheetah 34 MB — [Picovoice speech-to-text-benchmark, GitHub](https://github.com/Picovoice/speech-to-text-benchmark)

Argmax (WhisperKit Pro, SpeakerKit Pro)
- Pricing: Basic is free and MIT-licensed (WhisperKit, SpeakerKit, TTSKit). Pro is USD 1.33 per device per month (monthly) or USD 1.00 (yearly), with a 1,000-licence monthly minimum, a 14-day trial costing USD 14, and a requirement that each licensed device connect to the internet once every 30 days to renew. Enterprise is custom — [Argmax pricing](https://www.argmaxinc.com/pricing)
- Platforms: iOS and macOS (Swift SDK), Android (Kotlin SDK, generally available September 2026); the local server is macOS only; Windows and Linux are not mentioned — [Argmax docs](https://app.argmaxinc.com/docs); [Argmax homepage](https://www.argmaxinc.com/#pricing)
- Pro features: file and real-time transcription, speaker diarization, real-time diarization, real-time transcription with speakers — [Argmax docs](https://app.argmaxinc.com/docs)
- Argmax's own benchmark (OpenBench) reports its on-device diarization configurations on an M2 Ultra Mac Studio; see section 4 — [OpenBench BENCHMARKS.md](https://github.com/argmaxinc/OpenBench/blob/main/BENCHMARKS.md)

Speechmatics On-Device
- A native C/C++ library embedded in the customer's application; early access by request, aimed at enterprise ISVs and OEMs; platforms are macOS 15 or later on Apple M1 or newer and **Windows 11 on Intel, AMD or ARM with a GPU of at least 2 GB VRAM**; about one CPU core and about 800 MB memory; diarization runs locally; real-time supported with under 200 ms latency; vendor claims accuracy "within 5% relative" of its cloud models; licence-based pricing, no price published — [Speechmatics, on-device in 10 questions, 24 Sep 2026](https://www.speechmatics.com/company/articles-and-news/on-device-speech-to-text-in-10-questions)

### Inferences
- On Picovoice's own numbers, paying for Falcon and Leopard would not improve accuracy over free open models (pyannote 9.0% versus Falcon 10.3% DER; Whisper Small 7.0% versus Leopard 9.7% WER); what Picovoice sells is a far smaller compute and memory footprint and a streaming engine (Cheetah).
- Argmax Pro's effective minimum is about USD 1,330 a month (1,000 licences at USD 1.33), and the periodic licence check means it is not strictly offline. With no Windows build found, it does not fit a Windows-laptop deployment.
- Speechmatics On-Device is the only commercial product found that combines Windows plus macOS, local real-time transcription and local diarization, but its Windows GPU requirement and enterprise early-access status put it out of reach of a CPU-only laptop fleet at small scale.

### Gaps
- Picovoice's official price list could not be read (the pricing and checkout pages returned empty content). Search snippets also indicated that Picovoice AccessKey validation needs internet connectivity and that Leopard embeds Falcon diarization, and that the free tier might end after 30 June 2026; none of these was confirmed on a page I read.
- Whether Falcon can run incrementally on a live stream was not established; the benchmark treats it as a batch engine.
- Soniox on-device, Sensory and Keen Research: no usable information was found in this pass (searches returned nothing on Keen Research or Sensory).
- A search snippet reported an Argmax price of USD 0.42 per device per month; the current pricing page shows USD 1.33/1.00, so the lower figure is assumed to be older.

## 4. Independent accuracy comparisons, 2025–2026

### Takeaway
The only comparisons not run by a vendor of a competing product are the ETH Zurich paper (pyannoteAI's cloud model best at 11.2% DER versus 13.3% for the best open model, DiariZen) and Artificial Analysis's WER index (leaders near 2% WER; no meeting audio and no diarization). Every other 2026 comparison was run by a vendor that sells one of the systems, and no independent 2026 test of the major APIs on single-microphone meeting audio was found.

### Cited Findings

ETH Zurich, "Benchmarking Diarization Models" (arXiv 2509.26177, September 2025; later accepted at ICML 2026 per the conference listing)
- Authors Lanzendörfer, Grötschla, Blaser, Wattenhofer (ETH Zurich); no stated conflict of interest. Systems: Pyannote 3.1, PyannoteAI cloud API (Precision-2), Sortformer, Sortformer v2 and v2-streaming, DiariZen. Data: CALLHOME, VoxConverse, AMI, AliMeeting; 196.6 hours. Scoring: pyannote.metrics, 0.25 s collar, overlap scored, no tuning — [arXiv 2509.26177](https://arxiv.org/html/2509.26177v1); [ICML 2026 listing](https://icml.cc/virtual/2026/77326)
- Overall DER: PyannoteAI 11.2%, DiariZen 13.3%. English DER: PyannoteAI 6.6%, DiariZen 7.0%, Pyannote 3.1 11.5%, Sortformer v2-streaming 14.1%, Sortformer v2 15.3% — [arXiv 2509.26177](https://arxiv.org/html/2509.26177v1)
- By speaker count: PyannoteAI 9.9% at 2 speakers and 6.6% at 5+; DiariZen 7.1% at 5+; Sortformer (4-speaker limit) 23.9% at 5+ — [arXiv 2509.26177](https://arxiv.org/html/2509.26177v1)

Argmax OpenBench (successor to SDBench; Argmax sells SpeakerKit Pro, so it is an interested party)
- DER as fractions, latest runs 22 September 2026 for all but AWS (17 February 2025); AMI rows use re-annotated forced-alignment references and are "not comparable" with original-annotation results; Deepgram was run with language autodetect, which the page says causes outliers — [OpenBench BENCHMARKS.md](https://github.com/argmaxinc/OpenBench/blob/main/BENCHMARKS.md)

| Dataset | AWS Transcribe | Deepgram | pyannoteAI Precision-3 | Argmax (pyannote community-1) | Argmax (Sortformer v2) | Argmax (Nemotron 3) |
|---|---|---|---|---|---|---|
| AMI-IHM | - | 0.36 | 0.30 | 0.36 | 0.18 | 0.09 |
| AMI-SDM | - | 0.44 | 0.32 | 0.38 | 0.23 | 0.11 |
| DIHARD-III | 0.36 | 0.37 | 0.14 | 0.22 | 0.21 | 0.13 |
| Earnings-21 | 0.18 | 0.20 | 0.10 | 0.10 | 0.45 | 0.20 |
| VoxConverse | 0.13 | 0.17 | 0.09 | 0.11 | 0.22 | 0.08 |
| CallHome | 0.37 | 0.66 | 0.15 | 0.30 | 0.19 | 0.15 |
| MSDWILD | 0.40 | 0.65 | 0.22 | 0.33 | 0.33 | 0.23 |
| Average (macro, over datasets run) | 0.37 | 0.56 | 0.20 | 0.28 | 0.31 | 0.19 |

- Speaker-count accuracy, average: pyannoteAI Precision-3 64%, AWS 53%, Argmax community-1 50%, Deepgram 32%, Argmax Nemotron 3 71% — [OpenBench BENCHMARKS.md](https://github.com/argmaxinc/OpenBench/blob/main/BENCHMARKS.md)
- Real-time transcription WER on "timit-stitched" (runs from August–September 2025): Deepgram nova-3 2.36, OpenAI GPT-4o 2.47, Gladia 2.1, Argmax Parakeet V3 2.08, Argmax Whisper Large V3 Turbo 2.17 — [OpenBench BENCHMARKS.md](https://github.com/argmaxinc/OpenBench/blob/main/BENCHMARKS.md)

Artificial Analysis speech-to-text index (independent benchmarking firm; WER only, no diarization)
- AA-WER v2.2 combines AA-AgentTalk (50%), VoxPopuli-Cleaned-AA (25%) and Earnings22-Cleaned-AA (25%), about 8 hours of audio; no far-field meeting set — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)
- AA-WER (%) and listed price per 1,000 minutes: ElevenLabs Scribe v3 1.95 (USD 3.33); MAI-Transcribe-2.5 1.95 (USD 1.67); Voxtral Small Transcribe 3 2.09 (USD 4.00); Scribe v2 2.18 (USD 3.67); AssemblyAI-STT-3.7 2.51 (USD 3.50); Gemini 3.5 Transcribe 2.60 (USD 5.00); Azure Speech 11-2026 2.65 (USD 6.00); Gladia Solaria-3 3.23 (USD 2.98); OpenAI GPT Transcribe 3.31 (USD 4.50); Soniox v5 Async 3.81 (USD 1.66); OpenAI GPT-4o Transcribe 3.96 (USD 6.00); Speechmatics Enhanced 4.05 (USD 12.50); Amazon Transcribe 4.12 (USD 6.00); Google Chirp 3 4.32 (USD 16.00); Cohere transcribe-03-2026 4.57 (USD 0.00); Deepgram Nova-3 5.18 (USD 4.30); Rev AI 5.92 (USD 3.33) — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)
- Open-model reference points on the same index: Whisper Large v3 between 4.07 and 10.06 depending on host; Whisper Large v3 Turbo (Groq) 4.62; Parakeet TDT 0.6B V3 (Together AI) 4.55; Parakeet TDT 0.6B V2 6.43; Nemotron 3.5 Transcribe 3.42 — [Artificial Analysis STT](https://artificialanalysis.ai/speech-to-text)

Vendor-run comparisons (conflict of interest: each vendor ranks itself first)
- AssemblyAI, published 19 November 2026, each vendor's production API at defaults. Pre-recorded DER averaged over six unnamed English conversation datasets: AssemblyAI-STT-3.7 10.7%, ElevenLabs Scribe v3 12.0%, Speechmatics Enhanced 16.2%, Gladia Solaria-1 16.7%, Deepgram Nova-3 17.4%. pyannote was not measured — [AssemblyAI blog](https://www.assemblyai.com/blog/top-speaker-diarization-libraries-and-apis)
- AssemblyAI, streaming DER on NOTSOFAR (129 real meetings on a single distant microphone, up to seven speakers) and CallHome (40 telephone calls): AssemblyAI-STT-3.7-Realtime 6.30% / 10.46%; Meta Muse Voice Transcribe 7.34% / 16.44%; ElevenLabs Scribe v3 Live 9.63% / 10.78%; Azure Realtime 19.19% / 20.21%; AWS Transcribe Streaming 23.79% / 27.89%; Speechmatics Enhanced Realtime 25.74% / 14.58%; Deepgram Nova-3 26.37% / 30.46%; Soniox Realtime v6 32.89% / 18.35%. The article describes the standard setup as a 0.25 s collar with overlapping speech not scored — [AssemblyAI blog](https://www.assemblyai.com/blog/top-speaker-diarization-libraries-and-apis)
- pyannoteAI, published 8 December 2026, streaming DER on DIHARD III all languages (overlap scored): pyannote Live-1 19.8%, Speechmatics real-time v2 31.3%, Deepgram Nova 3 39.1%, AssemblyAI Universal Streaming v3 39.2%. On the "meeting" domain: Live-1 44.6%, Speechmatics 58.1%, Deepgram 60.9%, AssemblyAI 67.0%. The page has internal inconsistencies between its text and tables — [pyannoteAI blog, streaming diarization benchmark](https://www.pyannote.ai/blog/streaming-diarization-benchmark)
- VoicePing (run July 2026, updated 20 September 2026): 42 synthetic stitched files, about 10.5 hours, five languages; DER VoicePing Diarization v0.1 4.01%, NeMo Neural MSDD 6.64%, pyannoteAI precision-2 8.55%; AssemblyAI and Deepgram results masked — [VoicePing blog](https://voiceping.net/en/blog/research-diarization-commercial-api-benchmark-2026/)
- Picovoice benchmarks (Falcon, Leopard, Cheetah) are in section 3 — [Picovoice speaker-diarization-benchmark](https://github.com/Picovoice/speaker-diarization-benchmark)

### Inferences
- The two vendor streaming benchmarks contradict each other about ranking (AssemblyAI puts itself first and does not test pyannote Live-1; pyannoteAI puts AssemblyAI last, testing an older AssemblyAI streaming model), which illustrates why vendor-run streaming DER should not be used to choose between them.
- The spread on meeting-style audio is very wide: the same class of product scores 6–33% DER on NOTSOFAR under AssemblyAI's lenient scoring and 45–67% on DIHARD III "meeting" under pyannoteAI's strict scoring. Scoring rules and dataset dominate the headline number.
- On the independent evidence available, a paid diarizer's advantage over the best open model is modest (11.2% versus 13.3% in the ETH study, both Precision-2-era), and on OpenBench an open/on-device configuration (Argmax with Nemotron 3) is level with Precision-3 on average; the gap versus the older pyannote 3.1 and community-1 is larger.
- For transcription, the best paid APIs sit around 2–2.7% AA-WER versus roughly 4.5–6.4% for hosted open Whisper/Parakeet models on the same index, on clean-ish, non-meeting audio.

### Gaps
- No independent 2025–2026 WER comparison of these vendors on single-distant-microphone meeting audio (for example AMI-SDM) was found; Artificial Analysis does not include a meeting set.
- No independent (non-vendor) streaming diarization benchmark was found.
- The ETH per-dataset AMI figures are only in a figure and were not extracted. The names of AssemblyAI's six pre-recorded datasets are not given.
- Whether "Argmax (Nemotron 3)" in OpenBench is available outside Apple hardware was not established.

## 5. Which vendors genuinely support live diarization with speaker labels during the stream, and the quality caveats

### Takeaway
Live speaker labels are genuinely offered by pyannoteAI (Live-1), AssemblyAI, Deepgram, Speechmatics, Soniox, ElevenLabs (Scribe v3 Live), Azure and AWS, and locally by NVIDIA Streaming Sortformer, Argmax (Apple/Android) and Speechmatics On-Device; they are not offered by Google Chirp 3 streaming or OpenAI's Realtime API. Every vendor that documents the behaviour concedes that live labels are less accurate than batch, start unreliable, and can change or stay pending.

### Cited Findings
- pyannoteAI Live-1: up to 8 speakers, 5 hours per stream, sub-300 ms labels, no enrolled-voice identification, no transcription; early predictions "can be revised as more audio arrives" — [pyannoteAI docs, Models](https://docs.pyannote.ai/models); [pyannoteAI blog, streaming diarization benchmark](https://www.pyannote.ai/blog/streaming-diarization-benchmark)
- AssemblyAI: per-turn `speaker_label` with a 1–10 `max_speakers` cap; turns under about 1 second return "PENDING"; cannot split overlapping speech; first 1–2 turns may be wrong; labels "improve as the session progresses"; docs do not say earlier turns are relabeled — [AssemblyAI docs, streaming speaker diarization](https://www.assemblyai.com/docs/speech-to-text/universal-streaming/speaker-diarization)
- Deepgram: streaming uses the older v1 diarizer while batch uses v2; streaming returns a speaker per word without confidence — [Deepgram docs, diarization](https://developers.deepgram.com/docs/diarization)
- Speechmatics: real-time speaker diarization with no default speaker limit, sentence-boundary label correction, and enrolled-speaker identification also supported in real time; latency not documented on the page — [Speechmatics docs, realtime diarization](https://docs.speechmatics.com/speech-to-text/realtime/realtime-diarization); [Speechmatics docs, speaker identification](https://docs.speechmatics.com/speech-to-text/features/speaker-identification)
- Soniox: up to 15 speakers; "expect higher attribution errors" in real time; attributions can switch temporarily and stabilize later — [Soniox docs, speaker diarization](https://docs.soniox.com/stt/concepts/speaker-diarization)
- ElevenLabs Scribe v3 Live: "draft speaker labels" in partial transcripts, then a separate diarized transcript after each commit — [ElevenLabs docs, speech to text](https://elevenlabs.io/docs/overview/capabilities/speech-to-text)
- Azure: Guest-N labels; interim results show `Unknown` until identified — [Microsoft Learn, real-time diarization quickstart](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/get-started-stt-diarization)
- AWS Transcribe: speaker partitioning available in streaming via `show-speaker-label` — [AWS Transcribe docs, diarization](https://docs.aws.amazon.com/transcribe/latest/dg/diarization.html)
- Gladia: real-time diarization priced as an add-on, but an external test in late 2026 found no speaker labels on its streaming output — [Gladia pricing](https://www.gladia.io/pricing); [AssemblyAI blog](https://www.assemblyai.com/blog/top-speaker-diarization-libraries-and-apis)
- Not supported: Google Chirp 3 `StreamingRecognize` has no diarization; OpenAI speaker labeling is "available only through /v1/audio/transcriptions, not Realtime transcription sessions" — [Google Cloud docs, Chirp 3](https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3); [OpenAI speech-to-text guide](https://developers.openai.com/api/docs/guides/speech-to-text)
- Local: NVIDIA Streaming Sortformer is a four-speaker model and degrades above that (ETH: 23.9% DER at 5+ speakers for the 4-speaker Sortformer); Argmax Pro lists real-time diarization and real-time transcription with speakers; Speechmatics On-Device runs diarization locally in real time — [Hugging Face, Streaming Sortformer](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2); [arXiv 2509.26177](https://arxiv.org/html/2509.26177v1); [Argmax docs](https://app.argmaxinc.com/docs); [Speechmatics on-device article](https://www.speechmatics.com/company/articles-and-news/on-device-speech-to-text-in-10-questions)
- pyannoteAI's vendor post recommends testing streaming systems beyond two or three speakers, saying many degrade there, and notes competitors' file coverage dropped on the hardest material (no numbers given) — [pyannoteAI blog, streaming diarization benchmark](https://www.pyannote.ai/blog/streaming-diarization-benchmark)

### Inferences
- A five-person board room on one table microphone exceeds the four-speaker limit of Streaming Sortformer, so the leading local streaming diarizer is a poor fit for that room without a different model; the cloud streaming diarizers cap at 8 (pyannote), 10 (AssemblyAI), 15 (Soniox) or are uncapped (Speechmatics).
- A practical pattern implied by every vendor's caveats is live labels as provisional and a batch pass after the meeting as the record; none of the vendors claims streaming parity with batch.
- Only Speechmatics documents naming enrolled speakers during a live stream; elsewhere live labels are anonymous per session and would need mapping to people afterwards.

### Gaps
- Measured end-to-end latency for speaker labels is published only by pyannoteAI (sub-300 ms, vendor claim) and not for the others.
- No source quantifies how often live labels are later revised.
- Mistral Voxtral realtime and Rev.ai streaming diarization support could not be confirmed either way.

## 6. Rough annual cost for a light workload (5 hours a week, about 260 audio hours or 15,600 minutes a year)

### Takeaway
At 260 hours a year every hosted API costs between about USD 26 and USD 340 a year for transcription with diarization, and several free credits cover much of the first year; the money cost of going to the cloud is trivial and the real cost is privacy. Options that keep audio fully inside the organisation are priced in the thousands to tens of thousands of dollars a year or by quote.

### Cited Findings
All prices seen 9 December 2026; annual figures are my arithmetic (hourly price × 260, or per-minute price × 15,600) on the cited list prices, excluding tax, free credits and volume discounts.

| Option | Price basis | Calculation | About per year | Source |
|---|---|---|---|---|
| pyannoteAI Precision-3, batch diarization only | EUR 0.112/h, inside Developer plan EUR 19/month | usage EUR 29.12, below the plan credit; plan 12 × 19 | EUR 228 (plan minimum) | [pricing](https://www.pyannote.ai/pricing) |
| pyannoteAI STT Orchestration (diarization plus transcript) | EUR 0.168/h | usage EUR 43.68, below plan credit | EUR 228 (plan minimum) | [pricing](https://www.pyannote.ai/pricing) |
| pyannoteAI Live-1, streaming diarization only | EUR 0.198/h | usage EUR 51.48, below plan credit | EUR 228 (plan minimum) | [pricing](https://www.pyannote.ai/pricing) |
| AssemblyAI-STT-3.7 batch + diarization | USD 0.21 + 0.02 per hour | 0.23 × 260 | USD 59.80 | [pricing](https://www.assemblyai.com/pricing) |
| AssemblyAI-STT-3.7-Realtime + streaming diarization | USD 0.30 + 0.12 per hour of session | 0.42 × 260 | USD 109.20 | [pricing](https://www.assemblyai.com/pricing) |
| Deepgram Nova-3 batch, diarization included | USD 0.0043/min | 0.0043 × 15,600 | USD 67.08 (USD 200 free credit) | [pricing](https://deepgram.com/pricing) |
| Deepgram Nova-3 streaming + diarization | USD 0.0048 + 0.0020 per min | 0.0068 × 15,600 | USD 106.08 | [pricing](https://deepgram.com/pricing) |
| Speechmatics Enhanced batch | USD 0.75/h | 0.75 × 260 | USD 195 (USD 100 free credit) | [pricing](https://www.speechmatics.com/pricing) |
| Speechmatics Enhanced real-time | USD 0.80/h | 0.80 × 260 | USD 208 | [pricing](https://www.speechmatics.com/pricing) |
| Rev.ai Reverb async | USD 0.20/h | 0.20 × 260 | USD 52 | [pricing](https://www.rev.ai/pricing) |
| Gladia Solaria-3 async, diarization included | EUR 0.16/h | 0.16 × 260 | EUR 41.60 | [pricing](https://www.gladia.io/pricing) |
| Gladia Solaria-3 real-time + diarization add-on | EUR 0.38 + 0.11 per hour | 0.49 × 260 | EUR 127.40 | [pricing](https://www.gladia.io/pricing) |
| Soniox async, diarization included | USD 0.10/h | 0.10 × 260 | USD 26 | [pricing](https://soniox.com/pricing) |
| Soniox real-time, diarization included | USD 0.12/h | 0.12 × 260 | USD 31.20 | [pricing](https://soniox.com/pricing) |
| ElevenLabs Scribe v3 batch | USD 0.20/h | 0.20 × 260 | USD 52 | [pricing](https://elevenlabs.io/pricing/api) |
| ElevenLabs Scribe v3 Live | USD 0.22/h | 0.22 × 260 | USD 57.20 | [pricing](https://elevenlabs.io/pricing/api) |
| OpenAI gpt-4o-transcribe-diarize (shuts down 26 Feb 2027) | USD 0.006/min | 0.006 × 15,600 | USD 93.60 | [pricing](https://developers.openai.com/api/docs/pricing) |
| OpenAI gpt-transcribe (diarization not confirmed) | USD 0.0045/min | 0.0045 × 15,600 | USD 70.20 | [pricing](https://developers.openai.com/api/docs/pricing) |
| OpenAI live transcription (no speaker labels) | USD 0.017/min | 0.017 × 15,600 | USD 265.20 | [pricing](https://developers.openai.com/api/docs/pricing) |
| Google Chirp 3 standard (diarization batch only) | USD 0.016/min | 0.016 × 15,600 | USD 249.60 | [pricing](https://cloud.google.com/speech-to-text/pricing?hl=en) |
| Google dynamic batch | USD 0.003/min | 0.003 × 15,600 | USD 46.80 | [pricing](https://cloud.google.com/speech-to-text/pricing?hl=en) |
| Azure batch, Australia East | USD 0.18/h | 0.18 × 260 | USD 46.80 | [retail price API](https://prices.azure.com/api/retail/prices?$filter=serviceName%20eq%20%27Foundry%20Tools%27%20and%20armRegionName%20eq%20%27australiaeast%27%20and%20contains(productName,%27Speech%27)) |
| Azure fast transcription, Australia East | USD 0.36/h | 0.36 × 260 | USD 93.60 | same |
| Azure real-time + diarization add-on, Australia East | USD 1.00 + 0.30 per hour (add-on meter mapping is my reading) | 1.30 × 260 | USD 338 | same |
| AWS Transcribe batch (US East example rate) | USD 0.006/min | 0.006 × 15,600 | USD 93.60 | [pricing](https://aws.amazon.com/transcribe/pricing/) |
| AWS Transcribe streaming (US East example rate) | USD 0.01/min | 0.01 × 15,600 | USD 156 | [pricing](https://aws.amazon.com/transcribe/pricing/) |
| Mistral Voxtral Mini Transcribe 3 (price as listed by Artificial Analysis) | USD 3.50 per 1,000 min | 3.50 × 15.6 | USD 54.60 | [Artificial Analysis](https://artificialanalysis.ai/speech-to-text) |

Options that keep audio inside the organisation (published or reported prices)
- Azure disconnected containers: "Fast Transcription Disconnected 2K" USD 8,208/year; speech-to-text disconnected 10K tier USD 74,100/year plus USD 22,230/year add-on tier; requires Microsoft approval — [Azure retail price API](https://prices.azure.com/api/retail/prices?$filter=serviceName%20eq%20%27Foundry%20Tools%27%20and%20armRegionName%20eq%20%27australiaeast%27%20and%20contains(productName,%27Speech%27)); [Microsoft Learn, containers](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-container-overview)
- Picovoice Foundation: USD 6,000/year as reported by a third party, not confirmed on the vendor page — [Activepieces](https://www.activepieces.com/blog/picovoice-pricing-2026-free-foundation-enterprise)
- Argmax Pro: 1,000-licence monthly minimum at USD 1.33 per device = USD 1,330/month, i.e. USD 15,960/year on the monthly option (my arithmetic); Apple and Android only — [Argmax pricing](https://www.argmaxinc.com/pricing)
- NVIDIA AI Enterprise for NIM in production: USD 4,500 per GPU per year (NVIDIA forum reply), plus a 16 GB NVIDIA GPU — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/clarity-on-nvidia-riva-pricing-for-startups/272455); [NVIDIA ASR NIM support matrix](https://docs.nvidia.com/nim/speech/26.07.0/reference/support-matrix/asr.html)
- pyannoteAI on AWS Marketplace (own AWS account, not offline): USD 3.404 per host-hour of a running GPU instance for batch — [AWS Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-lrqk7ft4fhk2c)
- Quote only: pyannoteAI Enterprise on-premise/on-device, Speechmatics containers and On-Device, Deepgram self-hosted, AssemblyAI self-hosted, Gladia on-prem/air-gap — [pyannoteAI pricing](https://www.pyannote.ai/pricing); [Speechmatics pricing](https://www.speechmatics.com/pricing); [Deepgram pricing](https://deepgram.com/pricing); [AssemblyAI self-hosted](https://assemblyai.com/deployments/self-hosted); [Gladia pricing](https://www.gladia.io/pricing)

### Inferences
- For a hosted API the yearly bill is well under USD 350 in every case and under USD 110 for most; Deepgram's non-expiring USD 200 credit alone would cover roughly three years of batch use at this volume (200 ÷ 67.08).
- The cheapest paid route that keeps Australian residency and includes diarization is Deepgram's AU endpoint (about USD 67/year batch, USD 106/year streaming) or Azure batch in Australia East (about USD 47/year); Speechmatics with AUS processing costs about USD 195–208/year.
- Combining pyannoteAI Precision-3 diarization with a locally run open STT model would cost the EUR 228/year plan minimum and send audio (and, for naming, voiceprints) to an EU-hosted service with 24-hour result retention.
- Any option that preserves the current "nothing leaves the laptop" design costs at least two orders of magnitude more than the hosted APIs (USD 6,000–16,000/year reported or published minimums, or enterprise quotes) and most need GPUs the laptops may not have.

### Gaps
- Enterprise self-hosted quotes (pyannoteAI, Speechmatics, Deepgram, AssemblyAI, Gladia) are unpublished, so no annual figure can be given for those.
- AWS Sydney rates and OpenAI's 10% data-residency uplift as applied to transcription models were not confirmed, so the AWS and OpenAI figures are for default regions.
- ElevenLabs and pyannoteAI may require a paid subscription tier to access the per-hour rates; ElevenLabs' tier requirements were not confirmed.
- AssemblyAI streaming is billed on session duration and Azure/Google bill per channel, so real costs for live use depend on how long sessions stay open and how many channels are sent.
