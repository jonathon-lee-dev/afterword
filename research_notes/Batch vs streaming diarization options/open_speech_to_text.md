# Open speech-to-text models for local CPU use (batch and streaming), state as of 9 December 2026

Reading notes for the report writer:

- All figures are quoted from the named source with its date. "Vendor" means the number is published by the model's author. "Secondary" means a blog or aggregator that I could not check against the primary leaderboard table (the Hugging Face leaderboard is a Gradio app and its table could not be read directly).
- RTFx = audio seconds / processing seconds (higher is faster). RTF = the inverse (lower is faster). The developer's current figures in these terms: Parakeet v2 via onnx-asr about RTF 0.1 (RTFx about 10); Whisper large-v3 via faster-whisper RTF 3 to 4 (RTFx about 0.25 to 0.33).
- IMPORTANT comparability warning: the Open ASR Leaderboard changed its English test sets in autumn 2026. Averages before and after the change are NOT comparable (for example Parakeet TDT v2 is 6.05 on the old eight sets and 6.93 on the new nine sets). Every average below is labelled "old 8-set" or "new 9-set".

## 1. Current standings on the Hugging Face Open ASR Leaderboard, and meeting-style versus read-speech WER

### Takeaway
On the new nine-set English average (November to December 2026) the best open-weight models sit at roughly 5.0 to 6.2% WER (Cohere Transcribe 2.0 at 4.97, then large LLM-based or ensemble systems, Nemotron 3.5 Transcribe 6.13, Qwen3-ASR 1.7B 6.15), while Parakeet TDT 0.6B v2 is 6.93 and Whisper large-v3 is 8.24; the only 0.6B-class models clearly ahead of Parakeet v2 are Parakeet-v3 derivatives (Fluid Speech Pro 6.06, Parakeet Ultra 6.56) and the 450M Cohere Transcribe 2.0 Nano (5.77). On the meeting set (AMI) every model is several times worse than on LibriSpeech: about 10 to 16% versus 1.5 to 2.2% on the old sets.

### Cited Findings

Leaderboard versions and test-set change
- The leaderboard Space's latest commit is "Release Open ASR Leaderboard v1.18.1 (December 7)" (2026) — [HF Space repo](https://huggingface.co/spaces/hf-audio/open_asr_leaderboard/tree/main)
- A secondary write-up reading leaderboard v1.17.0 as of 26 November 2026 states the English average now covers nine test sets and that LibriSpeech was removed on 2 November 2026 — [ThinkScribe, updated 29 Nov 2026](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)
- The nine sets are seven public (AMI, Earnings-22, GigaSpeech, SPGISpeech, URGENT 2024 noisy, Voice Arena Monsoon, VoxPopuli) plus two private sets — [Fluid Speech Pro model card, Nov 2026](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro); the two hidden sets are called "Scripted" and "Conversational" on [Cohere Transcribe 2.0 Nano card, Dec 2026](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)
- The leaderboard repo describes "Earnings22-Cleaned-AA-chunked: 6 earnings calls split into 341 chunks, scored against call-level references", and all runs execute on one Nvidia H200 (141 GB, 23 vCPU) — so RTFx is data-centre GPU throughput, not laptop speed — [huggingface/open_asr_leaderboard](https://github.com/huggingface/open_asr_leaderboard)
- NVIDIA's Nemotron 3.5 Transcribe card (released 28 Oct 2026) reports against a different, transitional nine-set list that still included LibriSpeech clean/other (plus AMI, Earnings22 "Open ASR subset", GigaSpeech, Monsoon English, SPGISpeech, URGENT24, VoxPopuli "Open ASR subset"): average 4.71 — [Nemotron 3.5 Transcribe card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B). A search summary of other blogs gave 5.33% for the same model on a 28 October snapshot; the two were not reconciled.

New 9-set averages (secondary source reading leaderboard v1.17.0, 26 Nov 2026; RTFx on data-centre GPU) — [ThinkScribe](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)

| Model | Maker | Size | Avg WER (new 9-set) | RTFx (GPU) | Licence |
|---|---|---|---|---|---|
| Ishiki-ASR-1.0 | Ishiki Labs | 13.3B (seven models together) | 5.02 | 281 | CC-BY-4.0 |
| oruk-fourier-2b | Oruk | 2B | 5.52 | 254 | CC-BY-NC-4.0 |
| TheWhisper large-v3-turbo | TheStage AI | 0.8B | 5.65 | 1,211 | CC-BY-4.0 |
| Musci-ASR-qwen-1019 | Musci-research | 2B | 5.70 | 775 | Apache 2.0 |
| SOV-Transcribe-1 | Salesforce | 26.6B (4.6B active) | 5.96 | 601 | Apache 2.0 |
| Fluid Speech Pro | FluidVoice Labs | 0.6B | 6.06 | 3,690 | CC-BY-4.0 |
| Nemotron 3.5 Transcribe | NVIDIA | 34B (4.3B active) | 6.13 | 473 | OpenMDW 1.1 |
| Qwen3-ASR 1.7B | Alibaba | 1.7B | 6.15 | 836 | Apache 2.0 |
| Parakeet Ultra | moondream | 0.6B | 6.56 | 1,198 | CC-BY-4.0 |
| Rumble-2-Flash | Reson8 | 0.5B | 6.60 | 6,338 | Apache 2.0 |
| Granite Speech 5.0 2B | IBM | 2B | 6.68 | 548 | Apache 2.0 |
| Cohere Transcribe 03-2026 | Cohere | 2B | 6.72 | 924 | Apache 2.0 |
| MOSS-Transcribe-Diarize | OpenMOSS | 0.9B | 6.91 | 387 | Apache 2.0 |
| Canary-Qwen 2.5B | NVIDIA | 2.5B | 6.92 | 882 | CC-BY-4.0 |
| Parakeet TDT 0.6B v2 | NVIDIA | 0.6B | 6.93 | 6,148 | CC-BY-4.0 |
| Granite Speech 4.1 2B | IBM | 2B | 7.03 | 547 | Apache 2.0 |
| Parakeet TDT 0.6B v3 | NVIDIA | 0.6B | 7.04 | 6,322 | CC-BY-4.0 |
| Qwen3-ASR 0.6B | Alibaba | 0.6B | 7.07 | 750 | Apache 2.0 |
| Granite Speech 5.0 TurboCTC | IBM | 0.47B | 7.41 | 21,435 | Apache 2.0 |
| Voxtral Small | Mistral | 24B | 7.44 | 101 | Apache 2.0 |
| Whisper large-v3 | OpenAI | 1.55B | 8.24 | 471 | MIT |
| Whisper large-v3-turbo | OpenAI | 0.8B | 8.75 | 809 | MIT |
| VibeVoice-ASR | Microsoft | ~9B | 9.54 | 218 | MIT |

- Same source, other entries: Kroko-ASR-XL 6.59 (gated, community licence), ARK-ASR 0.6B 6.75, Phonon-2.5-English 7.05, Phonon-2.5 7.16; closed systems for reference: yoob-asr-pro-v1 4.47, Zoom scribe_v2.1_pro 4.87, Otter.ai speech-v3.1 5.21, Azure September speech model 5.50, ElevenLabs Scribe v2 5.93, OpenAI gpt-transcribe 6.80 (read 9 Nov 2026). Long-form track: Parakeet long-form fine-tune 9.81, Nemotron 3.5 Transcribe 10.52, Cohere Transcribe 11.88, "NVIDIA small Parakeet" 12.60 — [ThinkScribe](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)
- Same source notes Qwen3-ASR 1.7B's average moved 4.31 (earlier eight public sets) → 5.40 (October average with LibriSpeech) → 6.15 (current), illustrating that the test-set change, not the model, moved the numbers — [ThinkScribe](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)
- Newest snapshot (aggregator, scores published 7 Dec 2026, top 25 of 78 systems shown, open/closed not labelled): yoob-asr-pro-v1 4.47; zoom/scribe_v2.1_pro 4.87; CohereLabs/cohere-transcribe-2.0 4.97; ishiki-asr-1.0 5.02; eesi-ai/nur-v1 5.07; OtterAI speech-v3.1 5.21; p99lab/audrey-1 5.37; Sonaflow/bessel-consensus3-r1 5.40; Banafo/KrokoMusci 5.49; azure-speech-09-2026 5.50; oruk-fourier-2b 5.52; modulate/velma-2-stt-batch 5.57; thewhisper-large-v3-turbo 5.65; opusclip/steno-v1-preview 5.67; Musci-ASR-qwen-1019-hf 5.70; CohereLabs/cohere-transcribe-2.0-nano 5.77; mistral/voxtral-small-transcribe-3 5.89; elevenlabs/scribe_v2 5.93; mistral/voxtral-mini-transcribe-3 5.93; reson8/rumble-2 5.95; SOV-Transcribe-1 5.96; HojoAI/Hojo-ASR-V1.5 5.97; oruk/orukqwen-asr-1.7b 5.97; gabsy/gabsy-ear 5.98; fluid-speech-pro 6.06 — [models.fru.dev Open ASR page](https://models.fru.dev/benchmarks/open-asr)

Old 8-set averages (AMI, Earnings22, GigaSpeech, LibriSpeech clean/other, SPGI, TED-LIUM, VoxPopuli), from the leaderboard authors' paper, leaderboard state as of 27 March 2026 — [Open ASR Leaderboard paper v4](https://arxiv.org/html/2510.06961)

| Model | Short-form avg WER (old 8-set) | RTFx (GPU) | Long-form avg WER | Long-form RTFx |
|---|---|---|---|---|
| NVIDIA Canary-Qwen 2.5B | 5.63 | 418 | 11.2 | 16.1 |
| IBM Granite Speech 3.3 8B | 5.76 | 145 | – | – |
| IBM Granite Speech 3.3 2B | 6.00 | 271 | – | – |
| Microsoft Phi-4 Multimodal Instruct | 6.02 | 151 | – | – |
| NVIDIA Parakeet TDT 0.6B v2 | 6.05 | 3390 | – | – |
| NVIDIA Parakeet TDT 0.6B v3 | 6.32 | 3330 | 10.7 | 1000 |
| Mistral Voxtral Small 24B | 6.62 | 54.1 | – | – |
| Nyra Health CrisperWhisper | 6.67 | 84.1 | – | – |
| NVIDIA Canary 1B v2 | 7.15 | 749 | – | – |
| Distil-Whisper large-v3.5 | 7.21 | 202 | 11.7 | 156 |
| NVIDIA Parakeet CTC 1.1B | 7.40 | 2730 | 12.9 | 2790 |
| OpenAI Whisper large-v3 | 7.44 | 146 | 11.2 | 68.6 |
| OpenAI Whisper large-v3-turbo | 7.83 | 200 | 11.0 | 148 |

- Paper conclusions: Conformer/FastConformer encoders with LLM decoders give best English WER but are slow; CTC and TDT decoders give much higher RTFx at a modest accuracy cost and suit long-form; closed systems lead on long-form — [Open ASR Leaderboard paper](https://arxiv.org/html/2510.06961)

Per-dataset WER, OLD sets (meeting-style AMI and Earnings22 versus read LibriSpeech). All vendor/self-reported on model cards unless noted.

| Model (source date) | AMI | Earnings22 | LS clean | LS other | GigaSpeech | SPGI | TED-LIUM | VoxPopuli | Avg |
|---|---|---|---|---|---|---|---|---|---|
| Parakeet TDT 0.6B v2 | 11.16 | 11.15 | 1.69 | 3.19 | 9.74 | 2.17 | 3.38 | 5.95 | 6.05 |
| Parakeet Unified EN 0.6B, offline (Apr 2026) | 10.14 | 11.16 | 1.63 | 3.11 | 10.05 | 2.04 | 3.39 | 5.77 | 5.91 |
| Canary-Qwen 2.5B | 10.18 | 10.42 | 1.60 | 3.10 | 9.41 | 1.90 | 2.72 | 5.66 | 5.63 |
| Canary 1B v2 | 16.01 | 11.79 | 2.18 | 3.56 | 10.82 | 2.28 | 4.29 | 6.25 | 7.15 |
| Whisper large-v3 (Distil-Whisper authors' table) | 15.95 | 11.29 | 2.01 | 3.91 | 10.02 | 2.94 | 3.86 | n/a | 7.14 (7 sets) |
| Whisper large-v3-turbo (same table) | 16.13 | 11.63 | 2.10 | 4.24 | 10.14 | 2.97 | 3.57 | n/a | 7.25 (7 sets) |
| Distil-large-v3.5 (same table) | 14.63 | 11.29 | 2.37 | 5.04 | 9.84 | 2.87 | 3.64 | n/a | 7.10 (7 sets) |
| Moonshine v2 Medium streaming, 245M (Feb 2026) | 10.68 | 11.90 | 2.08 | 5.00 | 9.46 | 2.58 | 2.99 | 8.54 | 6.65 |
| Moonshine v2 Small streaming, 123M | 12.54 | 13.53 | 2.49 | 6.78 | 10.41 | 3.19 | 3.77 | 9.98 | 7.84 |
| Moonshine v2 Tiny streaming, 34M | 19.03 | 20.27 | 4.49 | 12.09 | 13.90 | 6.16 | 6.12 | 14.02 | 12.01 |
| Nemotron Speech Streaming EN 0.6B, 1.12 s chunk (Mar 2026) | 11.73 | 12.52 | 2.32 | 4.84 | 9.66 | 2.97 | 3.50 | 7.91 | 6.93 |
| Parakeet realtime EOU 120M, 160 ms streaming | 15.62 | 15.76 | 3.61 | 7.79 | 13.31 | 3.79 | 5.48 | 9.07 | 9.30 |

Sources for the table: [Parakeet v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2); [Parakeet Unified](https://huggingface.co/nvidia/parakeet-unified-en-0.6b); [Canary-Qwen 2.5B](https://huggingface.co/nvidia/canary-qwen-2.5b); [Canary 1B v2](https://huggingface.co/nvidia/canary-1b-v2); [Distil-large-v3.5 card](https://huggingface.co/distil-whisper/distil-large-v3.5); [Moonshine v2 paper](https://arxiv.org/html/2602.12241v1); [Nemotron Speech Streaming](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b); [Parakeet realtime EOU 120M](https://huggingface.co/nvidia/parakeet_realtime_eou_120m-v1)

- Kyutai stt-2.6b-en: leaderboard mean WER 6.4, AMI 12.17, RTFx 88.37 (old sets; other per-set values not shown on card) — [Kyutai stt-2.6b-en card](https://huggingface.co/kyutai/stt-2.6b-en)
- Parakeet TDT 0.6B v3 versus derivatives (moondream's own measurements, 7 English sets, old style): v3 average 6.26, AMI 10.86, Earnings-22 10.75, LS clean 1.52, LS other 3.13; Parakeet Ultra average 5.80, AMI 9.77, Earnings-22 9.76; Parakeet Redux (1.58-bit, 178 MB) average 6.55, AMI 10.80, Earnings-22 9.95, LS clean 1.96, LS other 4.34 — [Parakeet Redux card](https://huggingface.co/moondream/parakeet-redux); [Parakeet Ultra card](https://huggingface.co/moondream/parakeet-ultra)
- Qwen3-ASR card (vendor) lists no AMI or Earnings22; English WER 0.6B / 1.7B: LibriSpeech clean 2.11 / 1.63, other 4.55 / 3.38, GigaSpeech 8.88 / 8.45, CommonVoice-en 9.92 / 7.39, Fleurs-en 4.39 / 3.35, MLS-en 6.00 / 4.58, TED-LIUM 3.85 / 4.50, VoxPopuli 9.96 / 9.15 — [Qwen3-ASR-1.7B card](https://huggingface.co/Qwen/Qwen3-ASR-1.7B)

Per-dataset WER, NEW sets (cleaned AMI, chunked cleaned Earnings-22, cleaned VoxPopuli, etc.; vendor-reported)

| Model (date) | AMI | Earnings-22 | GigaSpeech | SPGI | URGENT24 (noisy) | Monsoon | VoxPopuli | 7 public avg | 9-set avg |
|---|---|---|---|---|---|---|---|---|---|
| Cohere Transcribe 2.0, ~2B (Dec 2026) | 6.52 | 4.27 | 7.11 | 1.98 | 6.77 | 2.75 | 1.34 | 4.39 | 4.97 |
| Cohere Transcribe 2.0 Nano, 450M (Dec 2026) | 7.70 | 5.05 | 7.33 | 2.18 | 9.82 | 2.85 | 1.60 | 5.22 | 5.77 |
| Fluid Speech Pro, 0.63B (Nov 2026) | 7.55 | 5.42 | 7.51 | 2.31 | 9.83 | 3.71 | 1.70 | 5.43 | 6.06 |
| Nemotron 3.5 Transcribe, 34B/4.3B active (Oct 2026; its 9-set also had LS clean 1.09, LS other 2.60) | 7.81 | 5.29 | 7.18 | 1.91 | 11.00 | 3.65 | 1.84 | – | 4.71 (transitional list) |

Sources: [Cohere Transcribe 2.0 Nano card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano); [Fluid Speech Pro card](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro); [Nemotron 3.5 Transcribe card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B)

- Cohere's hidden-set results show the scripted/conversational gap directly: Transcribe 2.0 scores 2.38 on "Scripted" versus 11.61 on "Conversational"; Nano 3.10 versus 12.26; "Far-field ASR" 8.13 (2.0) and 12.95 (Nano) — [Cohere Transcribe 2.0 Nano card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)
- Parakeet v3 versus Ultra on what moondream calls "Business speech" (same cleaned/chunked sets): AMI (cleaned) 9.52 → 8.48; Earnings-22 (30-second chunks) 5.90 → 5.78; VoxPopuli (cleaned) 3.02 → 3.10; average 6.15 → 5.79 — [Parakeet Ultra card](https://huggingface.co/moondream/parakeet-ultra)
- Granite Speech 5.0 TurboCTC (470M, Apache 2.0 variant): AMI 7.71, Earnings22 (chunked) 6.75 in the leaderboard pull request (reported via search summary, page not opened) — [open_asr_leaderboard PR 231](https://github.com/huggingface/open_asr_leaderboard/pull/231); IBM's blog gives aggregate 5.00% (Apache model) and 4.85% (non-commercial model) on the public English sets, 25 Aug 2026 — [IBM Granite blog](https://huggingface.co/blog/ibm-granite/granite-speech-5-0-470m-turboctc)
- Nemotron 3.5 Transcribe long-form (vendor): average 10.98 (CORAAL 13.39, Earnings21 7.57, Earnings22 11.99) versus Parakeet TDT 0.6B v3 at 13.37 — [Nemotron 3.5 Transcribe card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B)

Cross-check: Artificial Analysis AA-WER v2.2 (50% AA-AgentTalk, 25% VoxPopuli-Cleaned-AA, 25% Earnings22-Cleaned-AA; hosted endpoints, 10-minute audio; no snapshot date on page, footer 2026)
- Voxtral Small (Mistral) 2.77%; Nemotron 3.5 Transcribe (DeepInfra) 3.42% (the page FAQ says 2.81% — internal discrepancy); Voxtral Mini (DeepInfra) 3.84%; Whisper large-v2 (OpenAI) 4.06%; Whisper large-v3 (fal.ai) 4.07%; WhisperX (Replicate) 4.11%; Canary-Qwen 2.5B (Replicate) 4.27%; Whisper large-v3 (Groq) 4.49%; Parakeet TDT 0.6B v3 (Together) 4.55%; Cohere transcribe-03-2026 4.57%; Whisper large-v3-turbo (Groq) 4.62%; Parakeet TDT 0.6B v2 (NVIDIA) 6.43%; Whisper large-v3 (Replicate) 10.06%. FAQ names SOV-Transcribe-1 (2.28%) as top open-weights model — [Artificial Analysis speech-to-text](https://artificialanalysis.ai/speech-to-text)

### Inferences
- The new leaderboard appears to use cleaned or re-referenced AMI, a chunked cleaned Earnings-22 (the Artificial Analysis "Cleaned-AA" sets) and cleaned VoxPopuli, which is why AMI figures fell from about 10–16% (old) to about 6.5–9.5% (new) and Earnings-22 from about 10–12% to about 4–6% for the same class of model. Old and new per-set figures must not be mixed.
- On like-for-like old sets, the Parakeet-family and Canary-Qwen models are far better than Whisper on AMI (about 10–11% versus about 16%) while being roughly equal on Earnings22 (about 10.5–11.8% for all). Whisper's weakness on the leaderboard is concentrated in conversational meeting audio.
- For a 0.6B-class CPU model, the practical "better than Parakeet v2" candidates by leaderboard evidence are: Parakeet Unified (old 8-set 5.91 vs 6.05; AMI 10.14 vs 11.16), Parakeet Ultra (new 9-set 6.56 vs 6.93), Fluid Speech Pro (6.06 vs 6.93), and Cohere Transcribe 2.0 Nano (5.77 vs 6.93). The gains are about 0.1 to 1.2 points absolute; none is a step change, and the bigger wins (about 5.0) need 2B+ or ensemble models.
- Artificial Analysis ranks Whisper large-v3 and Parakeet v3 close together and Parakeet v2 much lower (6.43%); this disagrees with the HF ordering, which suggests results depend heavily on the test mix (agent-style speech) and the hosting endpoint, so neither ranking should be taken as decisive for meeting audio.

### Gaps
- I could not read the live leaderboard table itself (Gradio app; API needs a token), so there are no primary-source per-dataset numbers for Parakeet v2, Whisper large-v3/turbo, Qwen3-ASR, Granite Speech 5.0 2B or Canary-Qwen on the NEW nine sets. New-set averages come from a secondary blog and an aggregator.
- No leaderboard figures were found in this pass for Parakeet RNNT 1.1B, Voxtral Mini (3B), Rev Reverb, Kyutai stt-1b-en_fr, or Granite Speech 3.3 on per-dataset AMI/Earnings22.
- Whether "voxtral-small-transcribe-3" / "voxtral-mini-transcribe-3" (5.89 / 5.93, Dec 2026) are open-weight or API-only was not established.
- Several high-ranked late-2026 entries (Ishiki-ASR, oruk-fourier-2b, TheWhisper, Musci-ASR, Rumble-2, ARK-ASR, Kroko, Phonon, MOSS-Transcribe) were not investigated individually; only the secondary table's size/licence is available.
- "Useful Sensors" is the earlier name of the Moonshine team (the repo is now moonshine-ai/moonshine); I found no separate Useful Sensors model line beyond Moonshine.

## 2. Per-model practicalities: licence, size, timestamps, token probabilities, vocabulary prompting, CPU feasibility and packaging

### Takeaway
The models that are genuinely practical on a CPU-only laptop are the 0.1–0.6B transducer/CTC families (Parakeet TDT v2/v3 and derivatives, Parakeet Unified, Nemotron streaming, Moonshine, Granite TurboCTC, Zipformer) through ONNX Runtime (onnx-asr, sherpa-onnx) or ggml/GGUF ports; published CPU speeds for Parakeet 0.6B int8 are roughly 12–45x real time on laptop/desktop CPUs. LLM-decoder models (Canary-Qwen, Granite Speech 2B/8B, Qwen3-ASR 1.7B, Voxtral, Phi-4, VibeVoice-ASR, Nemotron 3.5 Transcribe) are GPU-only in practice; Whisper large-v3 on CPU is slower than real time.

### Cited Findings

Parakeet TDT 0.6B v2 (NVIDIA, English)
- CC-BY-4.0, "ready for commercial and non-commercial use"; 600M parameters; word, segment and character timestamps via `timestamps=True`; up to 24 minutes in a single pass with full attention; noise robustness (vendor): average WER 6.05 clean, 6.95 at SNR 10, 8.23 at SNR 5, 11.88 at SNR 0, 20.26 at SNR −5 — [Parakeet v2 card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)
- Packaging: onnx-asr (`nemo-parakeet-tdt-0.6b-v2`, repo istupakov/parakeet-tdt-0.6b-v2-onnx, int8 option) — [onnx-asr usage](https://istupakov.github.io/onnx-asr/usage/); sherpa-onnx `sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8` (encoder 622M / decoder 6.9M / joiner 1.7M, fp16 and unquantised variants linked) — [sherpa-onnx NeMo transducer page](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html)
- CPU speed, onnx-asr author's benchmark: Parakeet v2/v3 RTFx 36 on a Ryzen 9800X3D CPU and 1.0 on a Cortex-A53; Canary v2 RTFx 8 on the 9800X3D; GigaAM CTC 55 — [onnx-asr README](https://github.com/istupakov/onnx-asr)
- CPU speed, sherpa-onnx docs (hardware not stated, 2 threads): Parakeet TDT v2 int8 RTF 0.118 on a 7.4 s clip and 0.028 on a 334 s file; on an RK3588 Cortex-A76: RTF 0.220 / 0.142 / 0.118 / 0.088 at 1 / 2 / 3 / 4 threads — [sherpa-onnx NeMo transducer page](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html)
- Context biasing in NeMo: GPU-PB phrase boosting is supported for CTC, RNN-T/TDT and AED (Canary) models without retraining (per search summary of NVIDIA docs) — [NeMo word boosting docs](https://docs.nvidia.com/nemo/speech/latest/asr/asr_customization/word_boosting.html)

Parakeet TDT 0.6B v3 (NVIDIA, 25 European languages) and derivatives
- v3 CPU, independent benchmark on Apple M1 Pro 16 GB, CPU only, 4 threads, batch 1, 300 clips per set, ONNX Runtime 1.31.0: LibriSpeech WER 1.93 for PyTorch fp32, ONNX fp32 and ONNX int8 alike; RTF 0.1119 (PyTorch), 0.0586 (ONNX fp32), 0.0279 (ONNX int8); EdAcc (accented) WER 14.82 fp32 vs 14.73 int8; weights on disk 2432 MB fp32 vs 892 MB int8; peak RSS 5413 MB (PyTorch), 3070 MB (ONNX fp32), 1886 MB (ONNX int8); load time 19.9 s / 5.1 s / 1.1 s — [mironable/parakeet-int8-bench](https://github.com/mironable/parakeet-int8-bench)
- v3 CPU, runtime comparison (moondream, one utterance at a time): on AMD EPYC 9575F with 8 physical cores, parakeet.cpp 45x, sherpa-onnx 42x, onnx-asr 28x real time (Photon running the ternary Redux model: 113x); on a MacBook Air M2 16 GB, onnx-asr 33x on CPU, parakeet.cpp 38x on Metal GPU (Photon/Redux 38x CPU, 43x GPU) — [Parakeet Redux card](https://huggingface.co/moondream/parakeet-redux)
- A self-reported figure for v3 int8 ONNX on an i7-12700KF: about 29.7x, RTF 0.033 (search summary, repo not opened) — [groxaxo/parakeet-tdt-0.6b-v3-fastapi-openai](https://github.com/groxaxo/parakeet-tdt-0.6b-v3-fastapi-openai)
- Parakeet Ultra (moondream): CC-BY-4.0, 0.6B, post-trained v3 with same architecture and tokenizer, "better than the original on every benchmark group"; word and segment timestamps; built-in voice-activity head that cuts long audio at pauses into at most 30 s segments; recommended runtime Photon via the `moondream` Python package; accuracy measured on NVIDIA GPU; ONNX/onnx-asr/sherpa-onnx/Windows support and CPU speed are not stated for Ultra; card metadata lists mean WER 5.32 while the card text says 5.80 (discrepancy) — [Parakeet Ultra card](https://huggingface.co/moondream/parakeet-ultra)
- Parakeet Redux (moondream): 1.58-bit (ternary) v3, 178 MB download versus 1.2 GB; CC-BY-4.0; Photon runtime uses AVX-512 VNNI on x86, NEON on ARM, Metal on Apple GPUs; word timestamps via `timestamps="word"`; worse in noise (MUSAN 9 conditions average 9.04 vs 6.72 for v3) — [Parakeet Redux card](https://huggingface.co/moondream/parakeet-redux)
- Fluid Speech Pro (FluidVoice Labs, v1.0 Nov 2026): CC-BY-4.0; 0.63B FastConformer-TDT with one extra small block; 25 European languages; description says built on Parakeet TDT 0.6B v3 while the model tree lists moondream/parakeet-ultra as base (unexplained); formats: NeMo/Transformers, ONNX for onnx-asr and sherpa-onnx (targets CPUs), MLX (parakeet-mlx), GGUF (parakeet.cpp), Core ML (FluidAudio, 652 MB build per ThinkScribe); card says word/segment timestamps are supported only in the NeMo version; no CPU speed figures — [Fluid Speech Pro card](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro)

Parakeet Unified EN 0.6B (NVIDIA, released on HF 7 April 2026)
- NVIDIA Open Model License, "ready for commercial/non-commercial use"; 600M; one set of weights for offline (full context) and streaming; punctuation and capitalisation; card lists GPUs only and prefers Linux — [Parakeet Unified card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b)
- sherpa-onnx ships `sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming` (encoder 624M); RTF 0.032 with 2 threads on a 7.4 s clip (hardware not stated); only non-streaming mode supported by the ONNX export — [sherpa-onnx NeMo transducer page](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html)
- transcribe.cpp GGUF port: offline and buffered streaming; GGUF sizes and LibriSpeech test-clean WER: F32 2.47 GB 1.59%, F16 1.24 GB 1.59%, Q8_0 731 MB 1.60%, Q6_K 602 MB 1.61%, Q5_K_M 541 MB 1.58%, Q4_K_M 477 MB 1.62%; Q8_0 compute speed: Apple M4 Max CPU 38.55x (11 s clip) / 36.09x (35 s clip), M4 Max Metal 187.72x / 228.39x, AMD Ryzen 7 PRO 4750U CPU 15.45x / 12.46x, same laptop Vulkan 24.55x / 26.01x; token- and word-level timestamps available; confidence not mentioned; Windows not stated — [transcribe.cpp Parakeet Unified doc](https://github.com/handy-computer/transcribe.cpp/blob/main/docs/models/parakeet-unified-en-0.6b.md)

Canary family (NVIDIA)
- Canary 1B v2: CC-BY-4.0; 978M; word and segment timestamps (via auxiliary CTC model); long-form by dynamic chunking with 1 s overlap; long-form WER Earnings-22 13.78%; needs at least 6 GB RAM; "designed for NVIDIA GPU-accelerated systems" — [Canary 1B v2 card](https://huggingface.co/nvidia/canary-1b-v2); CPU RTFx 8 on a 9800X3D in onnx-asr (versus 36 for Parakeet) — [onnx-asr README](https://github.com/istupakov/onnx-asr)
- Canary-Qwen 2.5B: CC-BY-4.0; 2.5B; RTFx 418 (GPU); timestamps not mentioned on card; trained on clips up to 40 s, 1024-token limit; prompt-driven (ASR prompt or LLM mode); NVIDIA GPU hardware listed, no CPU guidance — [Canary-Qwen card](https://huggingface.co/nvidia/canary-qwen-2.5b)

Nemotron 3.5 Transcribe 30B-A4B (NVIDIA, 28 Oct 2026)
- OpenMDW-1.1, commercial use allowed; about 34B total / 4.3B active parameters; deployment target one H100 80 GB (also RTX 5090 etc.); Linux or WSL2; no CPU-only path stated; word timestamps via CTC heads with speaker tags; built-in diarisation; prompt with "Context terms: …" for domain vocabulary — on Contextual Earnings22 WER 12.54% without context vs 9.58% with local context (vendor) — [Nemotron 3.5 Transcribe card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B)

Qwen3-ASR (Alibaba)
- Apache-2.0 (1.7B card); offline and streaming with one model; streaming only through the vLLM backend and without batch or timestamps; timestamps come from a separate Qwen3-ForcedAligner-0.6B (up to 5 minutes; English average alignment error 37.5 ms vs 107.5 ms NFA and 92.1 ms WhisperX, vendor); vendor streaming vs offline average for 1.7B: 3.33 vs 2.69 — [Qwen3-ASR-1.7B card](https://huggingface.co/Qwen/Qwen3-ASR-1.7B)
- CPU: Microsoft's April 2026 study measured Qwen3-ASR-1.7B at 2.4 s chunks at 10.45% WER with CPU RTFx 0.49 (below real time) on an AMD EPYC 7V12 with 32 cores; model size 4.70 GB — [Microsoft on-device streaming ASR paper](https://arxiv.org/html/2604.14493v1)

IBM Granite Speech
- Granite Speech 5.0 TurboCTC 470M (25 Aug 2026): two variants — Apache 2.0, and "-nc" under CC-BY-NC-SA-4.0; encoder-only 16-block Conformer with CTC; over 12,600 RTFx on an H200 GPU; "suit edge devices" but no CPU/laptop/phone speed reported; the encoder-only design gives up keyword biasing and speech translation; timestamps not mentioned; WebGPU streaming demo; runs in Transformers — [IBM Granite blog](https://huggingface.co/blog/ibm-granite/granite-speech-5-0-470m-turboctc)
- A community GGUF port (transcribe.cpp) of TurboCTC exists with files from 948 MB down to 279 MB (Q4_K_M), LibriSpeech test-clean WER about 1.33% (search summary, page not opened) — [handy-computer GGUF repo](https://huggingface.co/handy-computer/granite-speech-5.0-470m-turboctc-gguf)
- Granite Speech 3.3 8B / 2B old 8-set averages 5.76 / 6.00 at RTFx 145 / 271 on GPU — [Open ASR Leaderboard paper](https://arxiv.org/html/2510.06961)

Cohere Transcribe
- Transcribe 2.0 and 2.0 Nano (tech report dated 7 Dec 2026): Apache 2.0; Nano 450M, FastConformer encoder plus light Transformer decoder with timestamp heads; word timestamps yes (10 ms in Transformers, 80 ms CTC-based in vLLM); token confidence not mentioned; "custom vocabulary lists are not supported"; no native streaming (VAD-segmented streaming over WebSockets in vLLM); Transformers auto-splits audio longer than 35 s; GGUF builds for local CPU/GPU through CrispASR, MLX through mlx-audio, a Rust port; no CPU speed figures (GPU: 8,120 RTFx Nano, 4,310 RTFx 2.0 on one H100 in vLLM) — [Cohere Transcribe 2.0 Nano card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)

Whisper family
- Whisper large-v3 1.55B and large-v3-turbo 0.8B, MIT — [ThinkScribe table](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026); Distil-large-v3.5: MIT, 756M, runs in Transformers, whisper.cpp (GGML), faster-whisper (CTranslate2), Candle; about 1.46x turbo's speed — [Distil-large-v3.5 card](https://huggingface.co/distil-whisper/distil-large-v3.5)
- faster-whisper: `word_timestamps=True` gives per-word start/end; `BatchedInferencePipeline`; only CPU benchmark published is the small model, 13-minute clip, Intel Core i7-12700K, 8 threads: faster-whisper int8 1m42s (1477 MB), int8 batch 8 51 s, whisper.cpp fp32 2m05s, openai/whisper 6m58s — [faster-whisper README](https://github.com/SYSTRAN/faster-whisper)
- Whisper large-v3 on an Apple M3 CPU via faster-whisper (Moonshine authors' measurement): response latency 11,286 ms and compute load 330.65% of audio duration (i.e. about 3.3x slower than real time); Whisper small 56.84%, base 16.19%, tiny 8.46% — [Moonshine v2 paper](https://arxiv.org/html/2602.12241v1)
- CrisperWhisper v1: CC-BY-NC-4.0, built on whisper-large-v3; the nyralabs page says v1 is superseded by CrisperWhisper 2.0 and no longer maintained (search summary) — [nyralabs/CrisperWhisper](https://huggingface.co/nyralabs/CrisperWhisper); old 8-set average 6.67, RTFx 84.1 — [Open ASR Leaderboard paper](https://arxiv.org/html/2510.06961); it scored 57.20% WER on the background-noise track of an independent July 2026 benchmark — [RW-Voice-EQ Bench](https://arxiv.org/html/2607.14846v1)

Voxtral (Mistral)
- Voxtral Small 24B: Apache 2.0, old 8-set 6.62 at RTFx 54.1; new 9-set 7.44 at RTFx 101 — [Open ASR Leaderboard paper](https://arxiv.org/html/2510.06961); [ThinkScribe](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)
- Voxtral Mini 4B Realtime 2602: Apache 2.0; about 4B (3.4B LM + 970M causal audio encoder); "single GPU with at least 16GB of memory"; vLLM recommended; community C, MLX, Rust and ExecuTorch paths listed as untested; timestamps not mentioned — [Voxtral Realtime card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602)

Others
- Microsoft VibeVoice-ASR: MIT; 9B; accepts up to 60 minutes in one pass; joint ASR + diarisation + timestamps; customised hotwords supported; no hardware/CPU guidance on card — [VibeVoice-ASR card](https://huggingface.co/microsoft/VibeVoice-ASR); new 9-set average 9.54 — [ThinkScribe](https://thinkscribe.ai/en/blog/open-speech-recognition-models-2026)
- Microsoft Phi-4 Multimodal Instruct: old 8-set 6.02, RTFx 151 — [Open ASR Leaderboard paper](https://arxiv.org/html/2510.06961)
- Rev Reverb ASR: licence tagged "other" ("See LICENSE"); joint CTC/attention WeNet fork; `verbatimicity` control from 0 to 1; "can be run on either CPU or GPU"; no WER on card — [Reverb ASR card](https://huggingface.co/Revai/reverb-asr)
- Kyutai STT: weights CC-BY 4.0; code MIT/Apache; word timestamps supported; runtimes PyTorch (`moshi`), Rust server (CUDA), MLX (`moshi-mlx`), 1B model "works on an iPhone 16 Pro"; no CPU-only speed figures — [Kyutai DSM repo](https://github.com/kyutai-labs/delayed-streams-modeling)
- Moonshine: library MIT and models "MIT by default … in every language and at every size", except legacy non-streaming non-English models under the non-commercial Moonshine Community License; runs on Python, Windows, macOS, Linux, iOS, Android, WASM, Raspberry Pi; `pip install moonshine-voice` — [moonshine-ai/moonshine](https://github.com/moonshine-ai/moonshine)
- sherpa-onnx hotwords: "Only transducer models support hotwords", offline and streaming, and only with `modified_beam_search` (not the default greedy search); hotwords file with optional per-word score; no WER figures given — [sherpa-onnx hotwords](https://k2-fsa.github.io/sherpa/onnx/hotwords/index.html)

### Inferences
- The developer's measured RTF of about 0.1 (10x real time) for Parakeet v2 on a six-core desktop is slow relative to published onnx-asr figures (28x on 8 EPYC cores, 33x on an M2, 36x on a 9800X3D) and int8 results (RTF 0.028–0.033 on M1 Pro and i7-12700KF). Quantisation (int8 roughly halves time versus fp32 with no measured WER loss on LibriSpeech/EdAcc), thread settings, VAD segment lengths, or the model precision in use are the likely levers; this is worth checking before changing models.
- Any 0.6B FastConformer-TDT derivative (Parakeet Ultra, Fluid Speech Pro, Parakeet Unified offline) should cost about the same CPU time as Parakeet v2, because the architecture is the same; so an accuracy upgrade within this family is essentially free in speed terms. The LLM-decoder models are 10x or more slower even on GPU (RTFx 100–900 versus 3,000–6,000) and have no credible CPU path.
- Custom vocabulary support is the weak point of the CPU-friendly models: Cohere Transcribe and Granite TurboCTC explicitly lack it; Parakeet has it only in NeMo (GPU-PB) and possibly through sherpa-onnx modified beam search; prompt-style vocabulary biasing is a feature of the GPU-only LLM models (Nemotron 3.5 Transcribe, VibeVoice-ASR, Canary-Qwen).

### Gaps
- No measured CPU speed was found for: Fluid Speech Pro, Parakeet Ultra via ONNX, Granite TurboCTC, Cohere Transcribe 2.0 Nano, Whisper large-v3-turbo via faster-whisper (only estimates and other runtimes turned up), Kyutai STT, or Voxtral Realtime.
- I did not confirm from a primary page that faster-whisper exposes per-word `probability`, `avg_logprob`, `hotwords` and `initial_prompt` (the README excerpt did not mention them; a third-party tutorial says `hotwords` exists). Treat as likely but unverified here.
- Whether sherpa-onnx hotwords work with NeMo TDT (Parakeet) transducers is not stated in the official page; only a third-party wrapper lists `nemo_transducer` as supported.
- Whether onnx-asr returns usable word timestamps and logprobs for Fluid Speech Pro is unclear: the vendor card says timestamps exist only in the NeMo version, while onnx-asr generally returns token timestamps and logprobs for the models it loads.
- Licence terms for Phi-4 Multimodal, Reverb (exact commercial terms) and CrisperWhisper 2.0 were not verified.
- No WhisperKit/Core ML or MLX-Whisper benchmark figures were collected in this pass.

## 3. Streaming (live) speech-to-text that runs locally on CPU

### Takeaway
The strongest CPU-practical true-streaming option with published evidence is NVIDIA's cache-aware Nemotron Speech Streaming EN 0.6B (old 8-set 6.93–7.07% at 1.12 s / 0.56 s chunks, versus 6.05 offline for Parakeet v2; int8/int4 ONNX builds exist, packaged in sherpa-onnx, measured at more than 6x real time on a server CPU), with Parakeet Unified (6.29 at 1.12 s, buffered streaming) and Moonshine v2 Medium (6.65, MIT, CPU-native) as the alternatives; a well-designed streaming model gives up roughly 0.2 to 1.0 points of average WER at about 0.5–1 s latency, far less than naive chunking of an offline model. Kyutai STT and Voxtral Realtime are the most accurate streamers but are GPU (or Apple GPU) models in practice.

### Cited Findings

NVIDIA cache-aware streaming FastConformer family
- Nemotron Speech Streaming EN 0.6B (HF release 13 Mar 2026; older checkpoint 5 Jan 2026): NVIDIA Open Model License, commercial use allowed; 600M; cache-aware FastConformer (24 layers) + RNN-T, each frame processed once with cached state; punctuation and capitalisation built in; card lists NVIDIA GPUs and gives no CPU figures; a q8_0 GGUF is provided for NeMo-Speech.cpp. Vendor WER (old 8 sets) by chunk size — 1.12 s: avg 6.93 (AMI 11.73, Earnings22 12.52, LS clean 2.32, LS other 4.84); 0.56 s: avg 7.07 (AMI 11.88, Earnings22 12.82); 0.16 s: avg 7.67 (AMI 14.71, Earnings22 13.01); 0.08 s: avg 8.43 (AMI 18.29, Earnings22 13.16) — [Nemotron Speech Streaming card](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b)
- sherpa-onnx packages it as `sherpa-onnx-nemotron-speech-streaming-en-0.6b-{80,160,560,1120}ms-int8-2026-04-25` (560 ms variant: encoder 623M, decoder 6.9M, joiner 1.7M); example run: 1 thread, 1.1 s for 6.6 s of audio, RTF 0.16 (hardware not stated); per-token timestamps in JSON output; `sherpa-onnx-microphone` support; endpoint rules 2.4 s / 1.2 s trailing silence and 20 s max utterance — [sherpa-onnx Nemotron streaming page](https://k2-fsa.github.io/sherpa/onnx/nemo/nemotron-streaming.html)
- Microsoft CoreAI study (April 2026; AMD EPYC 7V12, inference pinned to 32 cores; ONNX Runtime CPU): Nemotron-0.6B batch 7.07% → streaming 7.28% at 0.56 s delay with 5.6 s history (batch-to-stream factor 1.03); cutting history to 1.12 s raised it to 8.51%; a 0.16 s configuration gave 8.89%. Quantisation: FP32 2.47 GB 8.03% WER; int8 k-quant 1.28 GB 8.01%; int4-mixed 0.73 GB 8.12%; int4 k-quant 0.67 GB 8.20% with RTFx about 7.2; int4 RTN 0.66 GB 8.46%. Recommendation: Nemotron-0.6B int4 k-quant at (7,10,7): 8.20% average WER, 0.56 s algorithmic delay, 0.67 GB, "more than 6× faster than real-time on CPU" — [Microsoft on-device streaming ASR paper](https://arxiv.org/html/2604.14493v1)
- Third-party Voxtral paper measurement of Nemotron Streaming (different test mix): short-form average 9.59 (560 ms) / 9.41 (1120 ms), Earnings22 12.48 / 12.33; long-form average 14.29 / 13.02 with Earnings21 20.92 / 18.75 and Earnings22 23.53 / 21.65 — much worse long-form than Kyutai 2.6B (7.72) or Voxtral Realtime (7.73 at 480 ms) — [Voxtral Realtime paper](https://arxiv.org/html/2602.11298v3)
- Nemotron 3.5 ASR Streaming 0.6B (4 Jun 2026): OpenMDW-1.1, commercial; multilingual (40 locales), same cache-aware architecture with language-ID prompt; chunk sizes 80 ms, 160 ms, 320 ms, 560 ms, 1.12 s; English FLEURS WER 9.43 / 8.88 / 8.27 / 7.99 / 7.91 respectively; q8_0 GGUF for NeMo-Speech.cpp — [Nemotron 3.5 ASR Streaming card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b); sherpa-onnx int8 builds `sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-{80,160,560,1120}ms-int8-2026-06-11` — [sherpa-onnx Nemotron streaming page](https://k2-fsa.github.io/sherpa/onnx/nemo/nemotron-streaming.html)
- Parakeet Unified EN 0.6B streaming: buffered only ("left context is recomputed for each chunk; cache-aware streaming is not supported in the current pipeline"), default left 5.6 s / chunk 0.56 s / right 0.56 s. Vendor old 8-set average by latency: offline 5.91; 2.08 s 6.14; 1.12 s 6.29; 0.56 s 6.52; 0.40 s 6.70; 0.32 s 6.92; 0.24 s 7.35; 0.16 s 8.44; 0.08 s 15.63. Same table for Nemotron streaming: offline 6.92; 2.08 s 7.46; 1.12 s 6.92; 0.56 s 7.09; 0.32 s 7.64; 0.24 s 8.01; 0.16 s 7.84; 0.08 s 8.70. NVIDIA recommends Nemotron streaming for 80 ms — [Parakeet Unified card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b)
- transcribe.cpp runs Unified in buffered streaming; LibriSpeech test-clean (512 utterances) WER by lookahead: 80 ms 5.76%, 160 ms 1.90%, 320 ms 1.64%, 480 ms 1.55%, 1.12 s 1.40%, 2.08 s 1.44% — [transcribe.cpp Parakeet Unified doc](https://github.com/handy-computer/transcribe.cpp/blob/main/docs/models/parakeet-unified-en-0.6b.md)
- Parakeet realtime EOU 120M v1: NVIDIA Open Model License; 120M cache-aware FastConformer-RNNT (17 layers); 80–160 ms latency; emits `<EOU>` end-of-utterance token (EOU latency p50 160 ms, p90 280 ms, p95 320 ms on TTS-generated data); no punctuation or capitalisation; old 8-set average 9.30 at 160 ms (AMI 15.62, Earnings22 15.76); intended for voice agents — [Parakeet realtime EOU card](https://huggingface.co/nvidia/parakeet_realtime_eou_120m-v1)
- Multitalker Parakeet Streaming 0.6B v1: NVIDIA Open Model License; needs a streaming diarisation model (Streaming Sortformer) and "one model instance per speaker"; cpWER at 1.12 s latency with Streaming Sortformer v2: AMI IHM 21.26, AMI SDM 37.44, CH109 15.81, Mixer 6 23.81; single-speaker mode old 8-set average 7.44 (AMI 11.62, Earnings 14.68) versus 7.16 for Nemotron streaming in the same table; examples use CUDA — [Multitalker Parakeet Streaming card](https://huggingface.co/nvidia/multitalker-parakeet-streaming-0.6b-v1)

Kyutai STT (delayed streams modelling)
- stt-1b-en_fr: about 1B, 0.5 s delay, semantic VAD, English and French; stt-2.6b-en: about 2.6B, 2.5 s delay, English only; throughput claims are GPU: 64 simultaneous streams at 3x real time on an L40S, "a H100 can process 400 streams in real-time" — [Kyutai DSM repo](https://github.com/kyutai-labs/delayed-streams-modeling)
- Independent-of-Kyutai numbers (Mistral's paper): DSM 1B En-Fr (500 ms) short-form average 12.26, Earnings22 16.76, long-form average 13.83; DSM 2.6B En (2500 ms) short-form average 8.11, Earnings22 11.72, long-form average 7.72 (Earnings21 10.52, Earnings22 12.18) — [Voxtral Realtime paper](https://arxiv.org/html/2602.11298v3)

Voxtral Realtime (Mistral, Feb 2026)
- 4.4B parameters (970M causal audio encoder, 3.4B decoder), Apache 2.0; trained natively for streaming with a delay-conditioned decoder. English short-form average by delay: 240 ms 9.95; 480 ms 8.47; 960 ms 7.94; 2400 ms 7.72; versus offline Whisper 8.39 and offline Voxtral Mini Transcribe V2 7.27. Earnings22 short-form: 13.39 / 11.71 / 11.24 / 10.80. Long-form average: 9.29 / 7.73 / 7.13 / 6.93 versus Whisper 7.97 and Voxtral Mini Transcribe V2 7.11. AMI not evaluated in the paper; no hardware section — [Voxtral Realtime paper](https://arxiv.org/html/2602.11298v3)
- Card: recommended delay 480 ms; AMI IHM 15.05% at 480 ms; Fleurs English 6.46 (160 ms), 5.91 (240 ms), 4.90 (480 ms), 4.34 (960 ms), 4.05 (2400 ms) versus offline 3.32; needs a GPU with at least 16 GB — [Voxtral Realtime card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602)
- Community quantised builds exist for Apple Silicon and GGUF (MLX 4-bit about 2.3 GB; Q4_0 GGUF about 2.5 GB versus about 9 GB BF16); no real-time-factor figures were found for CPU (search summary) — [MLX 4-bit build](https://huggingface.co/T0mSIlver/Voxtral-Mini-4B-Realtime-2602-MLX-4bit); [GGUF build](https://huggingface.co/TrevorJS/voxtral-mini-realtime-gguf)

Moonshine v2 streaming (Moonshine AI, paper 12 Feb 2026)
- Sliding-window ("ergodic") streaming encoder; Tiny 33.57M, Small 123.36M, Medium 244.93M parameters; old 8-set averages 12.01 / 7.84 / 6.65 (per-set values in section 1). Response latency and compute load on an Apple MacBook M3 (C++ library, ONNX Runtime on CPU): v2 Tiny 50 ms / 8.03%; v2 Small 148 ms / 17.97%; v2 Medium 258 ms / 28.95%; compared with Whisper tiny 289 ms / 8.46%, Whisper small 1940 ms / 56.84%, Whisper large-v3 11,286 ms / 330.65%. Caveat stated by the authors: accuracy was measured in Transformers, a path that "does not yet perform fully efficient streaming", while latency was measured in the C++ runtime — [Moonshine v2 paper](https://arxiv.org/html/2602.12241v1)
- Shipped 8-bit quantised models versus paper float on LibriSpeech test-clean: Tiny 4.83% vs 4.49%; Small 2.61% vs 2.49%; Medium 2.17% vs 2.08%; docs say the built-in VAD "adds roughly 1.5–2% WER on Tiny" on pre-segmented clips — [Moonshine accuracy docs](https://moonshine-voice.readthedocs.io/en/latest/models/accuracy/)
- Independent probe on one AMI meeting file (IS1009a, 839 s, Apple Silicon, `moonshine-voice` 0.1.5 on CPU, 200 ms chunks, vendor quantised build, 21 Sep 2026): about 1.41x real time (the report's wording), 2.25 cores busy, 2.6 GB peak memory; WER with fillers removed 23.1% versus 17.7% for the tester's Parakeet-v3 pipeline; 48.2% deletion on overlapped speech; word timestamps unreliable (7.9% end before they start, 55% repeat the previous word's start); Core ML provider failed — [MimicScribe ASR bake-off](https://github.com/MimicScribe/benchmarks/blob/main/asr-bakeoff/RESULTS.md)

sherpa-onnx streaming Zipformer and Vosk (older, small)
- English streaming Zipformer transducers in sherpa-onnx: `streaming-zipformer-en-2023-06-26` (LibriSpeech-trained; int8 encoder 68M; RTF 0.077 fp32 / 0.062 int8 at 2 threads), `-2023-06-21` (LibriSpeech + GigaSpeech; int8 encoder 179M; RTF 0.076 / 0.062), `-2023-02-21` (RTF 0.125 / 0.096); per-token timestamps; no WER or hardware given on the page; also a 20M-parameter English model and an LSTM transducer — [sherpa-onnx Zipformer page](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/online-transducer/zipformer-transducer-models.html); [sherpa-onnx pretrained models index](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/index.html)
- Vosk English models (Kaldi; Apache 2.0): vosk-model-en-us-0.22 (1.8 GB) WER 5.69 LibriSpeech test-clean, 6.05 TED-LIUM, 29.78 call-centre; vosk-model-en-us-0.42-gigaspeech (2.3 GB) 5.64 / 6.24 / 30.17; vosk-model-small-en-us-0.15 (40 MB) 9.85 / 10.38; small models need about 300 MB RAM, big models up to 16 GB — [Vosk models page](https://alphacephei.com/vosk/models)

Whisper-based streaming wrappers
- Whisper-Streaming (LocalAgreement) reported 3.3 s latency on unsegmented long-form speech in its original paper; Simul-Whisper/AlignAtt gives lower WER at the same latency, with latency "generally 1 to 2 times the chunk length" (search summary of the papers) — [Whisper-Streaming paper](https://arxiv.org/pdf/2307.14743); [Simul-Whisper paper](https://arxiv.org/pdf/2406.10052)
- SimulStreaming (UFAL): MIT licence per README; merges Simul-Whisper (AlignAtt) with Whisper-Streaming's interface; claims about 5x faster than WhisperStreaming; recommends a GPU with at least 10 GB VRAM for large-v3; on CPU it "would be too slow for real-time" — [ufal/SimulStreaming](https://github.com/ufal/SimulStreaming)
- WhisperLiveKit: Apache-2.0; default policy SimulStreaming (AlignAtt), LocalAgreement optional; backends faster-whisper, mlx-whisper, Voxtral (MLX or HF), Qwen3-ASR (vLLM/Metal/HF streaming incl. CPU), SenseVoice, Canary-1b-v2 (LocalAgreement only; "GPU strongly recommended"); Parakeet not listed; streaming diarisation via Sortformer (1–4 speakers); benchmarks only as scatter plots measured on an H100; no CPU numbers — [WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit)

Other small streaming models (late 2026)
- Earlybird (arXiv 10 Nov 2026, single author): 29M parameters, 16.8 MB at 4-bit, CC BY 4.0; predicts words before they finish (median −90 ms on LibriSpeech test-clean versus +270 ms Moonshine Tiny, +230 ms Nemotron 0.6B); old 8-set mean WER 12.6 (4-bit) / 11.4 (full precision) versus Moonshine Tiny runtime 14.4, Whistle 12.2, Whisper tiny.en 12.0, base.en 9.7, small.en 8.0; CPU: 39 ms per 80 ms step on one thread of a Xeon Platinum 8488C — [Earlybird paper](https://arxiv.org/html/2611.14421v1)

Independent meeting-audio comparison of streaming versus batch (MimicScribe, Apple Silicon, Sept 2026; 27 files of AMI and Earnings-21, 18.8 hours, 178,703 reference words; the report warns its absolute levels are biased and only differences between arms are meaningful) — [MimicScribe ASR bake-off](https://github.com/MimicScribe/benchmarks/blob/main/asr-bakeoff/RESULTS.md)

| Arm | Verbatim WER | Content-basis WER | AMI (content) | Earnings-21 (content) |
|---|---|---|---|---|
| Parakeet Ultra, tester's pipeline | 15.58% | 13.63% | 20.68% | 7.65% |
| Parakeet v3 int8, tester's pipeline | 15.36% | 14.14% | 21.72% | 7.72% |
| Parakeet v3 int8, FluidAudio batch | 16.38% | 15.09% | 23.49% | 7.98% |
| Nemotron Speech Streaming, 1,120 ms | 17.28% | 15.09% | 22.43% | 8.88% |
| Nemotron Speech Streaming, 2,240 ms | – | 15.11% | 22.56% | 8.82% |
| Parakeet v3, NeMo | – | 15.44% | 22.33% | 9.61% |
| Parakeet v2, FluidAudio batch | – | 16.48% | 24.26% | 9.89% |
| Parakeet v2, NeMo | – | 16.62% | 23.90% | 10.46% |
| Parakeet Unified 0.6B, streaming 1,120 ms | 19.15% | 16.77% | 23.85% | 10.77% |
| Cohere Transcribe (loop-patched) | – | 17.28% | 25.92% | 9.98% |

- Same report: Parakeet Unified's gap "is almost entirely deletion" (25,052 deletions versus 13,232 for the v3 pipeline); offline versus streaming on two files was 25.95% vs 26.50% and 10.13% vs 10.08%, i.e. streaming mode is not what costs it; Nemotron streaming ran at 30.0x real time at 1,120 ms on a busy M1 Max; Voxtral Realtime 4-bit (MLX on Apple GPU, 480 ms) on one AMI file: WER with fillers removed 19.8% versus 17.7% for the pipeline, 11.4% deletion on clean speech, best sentence-end marking — [MimicScribe ASR bake-off](https://github.com/MimicScribe/benchmarks/blob/main/asr-bakeoff/RESULTS.md)

### Inferences
- Accuracy cost of true streaming versus the same vendor's offline model (old 8-set averages, vendor numbers): Nemotron streaming 6.93 (1.12 s) / 7.07 (0.56 s) versus Parakeet v2 offline 6.05 — about +0.9 to +1.0 points; Parakeet Unified 6.29 (1.12 s) / 6.52 (0.56 s) versus its own offline 5.91 — about +0.4 to +0.6; Voxtral Realtime 7.94 (960 ms) versus offline Voxtral Mini Transcribe V2 7.27 — about +0.7. On AMI specifically the streaming penalty at about 1 s is small (Nemotron 11.73 vs Parakeet v2 11.16), but it grows sharply below 0.2 s (14.71 at 0.16 s, 18.29 at 0.08 s).
- For a CPU-only Windows/Mac laptop app wanting live captions during a meeting, the option with the most supporting evidence is Nemotron Speech Streaming EN 0.6B, int8, 560 ms or 1120 ms chunk, through sherpa-onnx: it is the only 0.6B true cache-aware streamer with ready-made ONNX int8 packages, token timestamps, a commercial-use licence, a CPU measurement (>6x real time, 32 server cores; RTF 0.16 single-thread on unstated hardware), and an independent meeting-audio result that put it level with batch Parakeet v3 on content WER (15.09% vs 15.09%) and ahead of batch Parakeet v2 (16.48%).
- Parakeet Unified has better vendor numbers at 0.56–2 s latency but (a) only buffered streaming, which re-encodes 5.6 s of left context every chunk and so costs several times more CPU than cache-aware streaming, (b) no streaming ONNX export in sherpa-onnx, and (c) an independent meeting test where it dropped many more words than Nemotron or Parakeet v2/v3. It looks risky for meetings despite the leaderboard numbers.
- Moonshine v2 Medium is the lightest credible option (245M, MIT, purpose-built CPU runtime, about 29% compute load on an M3) and matches Nemotron on vendor leaderboard averages (6.65) but the vendor's accuracy numbers were not measured in the streaming runtime, and one independent meeting probe found more deletions and unreliable word timestamps. If word timestamps from the live pass matter, this is a concern.
- Kyutai STT 2.6B and Voxtral Realtime are more accurate on long-form (7.7% average versus 13–14% for Nemotron streaming in Mistral's table) but have no demonstrated CPU-only real-time path; on Windows without a GPU they are not practical, and on Macs they need the GPU via MLX.
- Whisper-based streaming (LocalAgreement/AlignAtt) is not viable for this developer on CPU: the offline large-v3 already runs 3–4x slower than real time on their machine, and the wrappers' authors say CPU is too slow for real time. Vosk and 2023 Zipformer models are fast but a generation behind in accuracy (Vosk about 30% WER on call-centre audio).
- Since the live transcript need not be the final one, a two-pass design (streaming model for live display, existing offline Parakeet pass after the meeting for the record) avoids paying the streaming accuracy penalty in the saved transcript; sherpa-onnx documents exactly this "simulated streaming plus second pass" pattern for Parakeet.

### Gaps
- No like-for-like CPU benchmark (same laptop CPU, same audio) across Nemotron streaming, Parakeet Unified, Moonshine v2, Kyutai and Voxtral Realtime exists in what I found; memory figures are available only for Moonshine (2.6 GB peak in one probe) and offline Parakeet int8 (1.9 GB peak RSS).
- No CPU-only real-time measurements for Kyutai STT (either size) or Voxtral Realtime; Kyutai's own project page could not be read.
- No WER figures for the sherpa-onnx English streaming Zipformer models or for newer (2025–2026) English Zipformer/Kroko streaming models were retrieved; the Zipformer page was truncated.
- The Nemotron streaming card does not state whether the NeMo model outputs word timestamps (sherpa-onnx output shows token timestamps); token probabilities for streaming models in sherpa-onnx were not confirmed.
- The "1.41x real time" figure for Moonshine in the MimicScribe report is ambiguous as to direction (faster or slower than real time); the vendor's M3 figure (29% compute load) implies faster than real time.
- Windows-specific performance of any streaming model was not found; sherpa-onnx documents Windows binaries generally but the Nemotron page shows only Android/macOS-style examples.

## 4. Measured evidence: VAD-chunked or sliding-window use of an offline model versus full context, and versus true streaming

### Takeaway
Yes, there is measured evidence, and it splits into two cases: (a) cutting an offline model's input at pauses into roughly 20–30 s segments (the VAD approach the developer uses) costs little or nothing and can even beat whole-file decoding — about 0 to 0.4 points on an independent multi-model study; (b) using an offline model as a pseudo-streamer with short chunks is very lossy — Parakeet TDT v2 goes from 6.04% offline to 7.99% at 2.08 s, 22.83% at 1.12 s and 69.55% at 0.56 s latency, whereas true streaming models stay near 7% at those latencies.

### Cited Findings
- NVIDIA's own table (old 8-set average, whisper-normalizer 0.1.12): parakeet-tdt-0.6b-v2 run in buffered streaming gives offline 6.04; 2.08 s 7.99; 1.12 s 22.83; 0.56 s 69.55; 0.40 s 95.12. At the same latencies nemotron-speech-streaming-en-0.6b gives 7.46 / 6.92 / 7.09 / 9.52 and parakeet-unified-en-0.6b gives 6.14 / 6.29 / 6.52 / 6.70 — [Parakeet Unified card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b)
- Microsoft CoreAI (April 2026, eight ESB sets): Parakeet TDT-0.6B-v3 batch 6.32% versus best chunked configuration 9.22% (a 46% relative increase) and 12.83% at 2.4 s chunks; Canary-1B-v2 batch 7.15% versus 12.45% at 4.8 s chunks; Qwen3-ASR-1.7B batch 5.90% versus 10.45% at 2.4 s chunks; Conformer Transducer XL 11.06% at 2.4 s chunks; the true streaming Nemotron-0.6B went 7.07% batch → 7.28% streaming (factor 1.03); sufficient history (5.6 s) is critical — [Microsoft on-device streaming ASR paper](https://arxiv.org/html/2604.14493v1)
- AppTek Call-Center Dialogues (submitted 30 Apr 2026; long-form role-played agent–customer calls in 14 English accents; average WER by segmentation: manual / proprietary segmenter "RD" / Silero VAD / fixed 30 s / fixed 60 s) — [AppTek benchmark paper](https://arxiv.org/html/2604.27543)

| Model | Manual | RD | Silero VAD | Fixed 30 s | Fixed 60 s |
|---|---|---|---|---|---|
| Parakeet v2 | 9.2 | 9.5 | 9.6 | 10.1 | 9.4 |
| Parakeet v3 | 8.8 | 9.0 | 9.2 | 9.9 | 12.1 |
| Qwen3-ASR 0.6B | 8.9 | 8.9 | 9.2 | 8.9 | 8.7 |
| Qwen3-ASR 1.7B | 7.9 | 8.0 | 8.3 | 7.8 | 7.4 |
| Canary-1B v2 | 10.6 | 11.2 | 11.2 | 10.9 | 13.3 |
| Canary-Qwen 2.5B | 8.6 | 9.2 | 9.2 | 8.9 | 10.0 |
| Whisper large-v2 | 18.5 | 26.9 | 16.0 | 48.4 | – |
| Whisper large-v3 | 10.7 | 18.9 | 15.0 | 42.9 | – |
| Granite 2B | 10.8 | 11.6 | 13.1 | 14.0 | 19.7 |
| Granite 8B | 10.5 | 10.9 | 11.9 | 12.2 | 13.8 |
| Kyutai STT 2.6B | 11.1 | 11.1 | 11.3 | 12.1 | 13.2 |
| Phi-4 Multimodal | 9.2 | 9.8 | 10.0 | 11.9 | 18.8 |

- Same paper, without any segmentation: Parakeet v2 8.8%, Parakeet v3 10.4%, Kyutai STT 13.9% (text-only figures; may be a slightly different setup from the table) — [AppTek benchmark paper](https://arxiv.org/html/2604.27543)
- Kestrel (moondream) pull request, Sept 2026, parakeet-tdt-0.6b-v3 on six Earnings-22 calls of 15–22 minutes, word-level WER: pause-aligned ≤30 s segments with no overlap 6.37 (model's VAD head), 6.43 (Silero pauses), 6.81 (energy pauses); pause-aligned with ±4 s context margins 6.60; fixed 30 s grid 7.97; whole recording with full attention 10.42; fixed 180 s windows 10.82 (959 deletions); whole recording with local attention 512/256/128/64: 10.39 / 11.35 / 11.59 / 12.70. Stated conclusion: cut at pauses, never mid-word; overlap margins made results worse than clean pause cuts. Caveat: the PR notes validation was partly by unit tests and reference agreement, hardware not stated — [m87-labs/kestrel PR 251](https://github.com/m87-labs/kestrel/pull/251)
- MimicScribe: the same Parakeet v3 int8 model scored 16.38% verbatim WER through a vendor batch path and 15.36% through a pipeline that repairs joins between decoding windows and re-decodes voiced regions where the decoder emitted nothing (0.92 points better, credited to the recovery layers; deletions 15,666 → 13,232) — [MimicScribe ASR bake-off](https://github.com/MimicScribe/benchmarks/blob/main/asr-bakeoff/RESULTS.md)
- Seam and boundary effects reported by practitioners (search summaries; pages not opened): one project found chunking "still costs about 1 WER point" versus clip-by-clip and that neighbouring chunks timestamp the same word up to about 0.5 s apart — [ParakeetSTT PR 3](https://github.com/JohanesSetiawan/ParakeetSTT/pull/3); another found WER against a verified reference swinging from 0.75% to 12.45% purely by changing the maximum chunk length, with speech silently dropped — [parakeet-tdt-0.6b-v3-fastapi-openai issue 36](https://github.com/scagood/parakeet-tdt-0.6b-v3-fastapi-openai/issues/36)
- Moonshine docs: enabling the built-in VAD on already-segmented clips "adds roughly 1.5–2% WER on Tiny" — [Moonshine accuracy docs](https://moonshine-voice.readthedocs.io/en/latest/models/accuracy/)

### Inferences
- VAD chunking at pauses is not a meaningful accuracy liability for Parakeet v2 in batch use: Silero-VAD segmentation cost +0.4 points versus manual segmentation (9.6 vs 9.2) on call-centre audio, and Parakeet v2 was the least segmentation-sensitive of the Parakeet/Canary models. The developer's current batch design (Silero VAD + Parakeet v2) is close to the best achievable for that model; the main risk is silent deletions at boundaries or in very long windows, which shows up as deletions rather than substitutions.
- For Parakeet-family models, long uninterrupted windows are worse than pause-cut segments (v3: 10.4–12.1% with 60 s or no segmentation versus 8.8–9.2%; 10.42 vs 6.37 on earnings calls). Keeping VAD segments at or under about 30 s, cut at pauses and with no overlap, is the evidence-backed configuration. Parakeet v2 appears more tolerant of long windows than v3 (9.4 at 60 s, 8.8 unsegmented).
- Using Parakeet v2 as a live engine by sliding-window or short fixed chunks is the wrong tool: at about 1 s latency it is roughly three times worse than a true streaming model (22.83 vs 6.92/6.29), and only at about 2 s chunks does it become usable (7.99, still worse than Unified's 6.14 or Nemotron's 7.46). A VAD-gated "transcribe each finished utterance" mode (latency = utterance length plus decode time) keeps near-offline accuracy but is not word-by-word live.
- Whisper is by far the most segmentation-sensitive (10.7 with manual segments versus 15.0 with Silero VAD and 42.9 with fixed 30 s chunks), which matters if Whisper large-v3 remains the comparison engine: its results depend heavily on how the audio is cut.

### Gaps
- No controlled study was found that measures Parakeet TDT v2 specifically with Silero-VAD chunking versus single-pass full context on meeting audio (AMI or similar); the closest are the AppTek call-centre table (v2, VAD vs manual vs none) and the Kestrel earnings-call test (v3).
- No measurement was found of a "sliding window with LocalAgreement" wrapper around Parakeet TDT (as opposed to NeMo's buffered streaming) on standard sets.
- The Kestrel numbers come from a pull request with stated caveats and should be treated as indicative.

## 5. Independent 2025–2026 comparisons on meeting, conversational and far-field audio

### Takeaway
Independent tests agree that conversational and distant-microphone audio is several times harder than headline benchmarks: models scoring 5–7% on leaderboards score about 8–11% on call-centre dialogue, about 20–26% on AMI meetings under strict scoring, and a simulated far-field benchmark found mean WER rising from 4.4% near-field to 10.1%, 20.5% and 41.3% at high, mid and low SNR. Qwen3-ASR 1.7B is the most consistent open leader on conversational speech; Parakeet v2/v3 remain competitive and are the most robust small models, while Whisper degrades badly with poor segmentation and hallucinates at low SNR.

### Cited Findings
- AppTek Call-Center Dialogues (Apr 2026, independent vendor benchmark, 14 accents, previously unreleased audio): with manual segmentation, Qwen3-ASR 1.7B 7.9; Canary-Qwen 2.5B 8.6; Parakeet v3 8.8; Qwen3-ASR 0.6B 8.9; Parakeet v2 9.2; Phi-4 Multimodal 9.2; Granite 8B 10.5; Canary-1B v2 10.6; Whisper large-v3 10.7; Granite 2B 10.8; Kyutai STT 2.6B 11.1; Whisper large-v2 18.5. Authors' conclusion: results vary substantially across accents and segmentation methods, and strong performance on general American English benchmarks does not necessarily carry over — [AppTek benchmark paper](https://arxiv.org/html/2604.27543); [abstract](https://arxiv.org/abs/2604.27543)
- RW-Voice-EQ Bench (Hume AI, submitted 16 Jul 2026; four English tracks: accented 230 clips, emotional 620 clips, background noise/music 460 clips, conversational 14,142 segments / 15.4 h dyadic; 40 systems): lowest average WER ElevenLabs Scribe 6.72%; top open-source model Qwen3-ASR-1.7B 7.43% average and best of all systems on conversational speech at 6.45% (Google Chirp-3 7.05, Scribe 7.32); Parakeet-TDT-0.6B-v3 8.34% average at 411x real time ("strongest when throughput matters"); among the top ten, noise-clip WER ranges 12.46%–19.51% versus 2.63%–3.96% on music; CrisperWhisper 57.20% on noise; "no single system dominates all four tracks" — [RW-Voice-EQ Bench](https://arxiv.org/html/2607.14846v1)
- MimicScribe bake-off (Sept 2026, AMI + Earnings-21, 18.8 h; see table in section 3): content-basis WER on AMI is 20.7–25.9% for every arm versus 7.7–10.8% on Earnings-21; Parakeet v2 (NeMo) 23.90% AMI / 10.46% Earnings-21; Parakeet v3 (NeMo) 22.33% / 9.61%; Cohere Transcribe (03-2026, loop-patched) 25.92% / 9.98% — worse than Parakeet on meetings despite a better leaderboard rank; "no model dominates" — [MimicScribe ASR bake-off](https://github.com/MimicScribe/benchmarks/blob/main/asr-bakeoff/RESULTS.md)
- FFASR far-field benchmark (arXiv 30 Sep 2026; 15,637 utterances; anechoic speech convolved with simulated room impulse responses from 14 furnished rooms; source–microphone distance 0.3–13.8 m, mean 3.98 m; validated against measured office RIRs, about 1.7 points mean difference): mean WER across 15 leading systems — near-field 4.4%; static high SNR 10.1%; static mid SNR 20.5%; static low SNR 41.3%; moving low SNR 43.5%. Near-field WER is tightly clustered (3.8–5.4%) but far-field spreads systems by roughly 30 points at low SNR. Whisper-base reaches 117% and Whisper-tiny 137% WER at low SNR through insertion-dominated hallucination — [FFASR paper](https://arxiv.org/html/2609.38897)
- On the FFASR far-field leaderboard, Granite Speech 5.0 TurboCTC (Apache) ranked ninth in accuracy and the non-commercial variant fifth, both being the two fastest models (vendor statement) — [IBM Granite blog](https://huggingface.co/blog/ibm-granite/granite-speech-5-0-470m-turboctc)
- Distant versus close microphones, same model (vendor, speaker-attributed cpWER, full sessions): Nemotron 3.5 Transcribe — AMI headset 10.29 versus AMI distant microphone 17.34; NOTSOFAR-1 headset 14.94 versus NOTSOFAR-1 distant 25.91; CALLHOME 11.50; Mixer 6 14.80; average 15.80 — [Nemotron 3.5 Transcribe card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B)
- Streaming multi-speaker, same contrast (vendor): Multitalker Parakeet Streaming with Streaming Sortformer v2 — cpWER AMI IHM 21.26 versus AMI SDM 37.44 — [Multitalker Parakeet Streaming card](https://huggingface.co/nvidia/multitalker-parakeet-streaming-0.6b-v1)
- Cohere's own "Far-field ASR" figure: 8.13 for Transcribe 2.0 and 12.95 for the 450M Nano (versus 6.52 / 7.70 on leaderboard AMI) — [Cohere Transcribe 2.0 Nano card](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano)
- Noise robustness of Parakeet v2 (vendor, MUSAN): average WER 6.05 clean → 8.23 at 5 dB → 11.88 at 0 dB → 20.26 at −5 dB — [Parakeet v2 card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2); a search summary of NVIDIA's paper reports Parakeet-TDT-0.6B-v3 at 12.21% versus Canary-1B-v2 at 19.38% on LibriSpeech with MUSAN noise at −5 dB — [Canary-1B-v2 & Parakeet-TDT-0.6B-v3 paper](https://arxiv.org/pdf/2509.14128)
- CHiME-7/8 review (2025): state-of-the-art speaker-attributed WER is still above about 20% on AMI; on NOTSOFAR-1 the best challenge systems reach around 11% time-constrained minimum-permutation WER with multi-channel processing (search summary) — [CHiME-7/8 DASR review](https://arxiv.org/html/2507.18161v2)

### Inferences
- The far-field penalty for the same model is roughly 1.7x in WER (AMI headset 10.29 → distant 17.34; NOTSOFAR-1 14.94 → 25.91; streaming multitalker 21.26 → 37.44), and simulated far-field at realistic room distances doubles to quadruples near-field WER even at high-to-mid SNR. For a laptop-microphone meeting recorder, expected WER is therefore well above any leaderboard number, and the choice between models that differ by 0.5–1 point on the leaderboard matters less than microphone distance and noise.
- Leaderboard rank does not reliably predict meeting performance: Cohere Transcribe 03-2026 (above Parakeet v2 on the leaderboard) was worse than Parakeet v2 and v3 on AMI in the MimicScribe test; Parakeet Unified (better AMI on its card) dropped more words on the same corpus. Any model swap should be validated on the developer's own meeting recordings, with deletion counts as well as WER.
- Small models degrade more in far-field than large ones (Cohere Nano 12.95 vs 8.13 for the 2B model; FFASR's 30-point spread), and compressed models degrade more in noise (Parakeet Redux 9.04 vs 6.72 for v3 on MUSAN), so aggressive quantisation or tiny streaming models are a poor fit for distant-microphone meetings.

### Gaps
- I found no independent 2025–2026 table giving plain WER for Parakeet TDT v2/v3, Whisper large-v3, Canary or Qwen3-ASR on AMI-SDM, CHiME-6/7/8 or NOTSOFAR-1 single-channel audio. Available distant-microphone numbers are vendor-reported cpWER (speaker-attributed, not comparable to plain WER) for Nemotron 3.5 Transcribe and Multitalker Parakeet.
- The FFASR paper's per-model table (which includes Whisper, Parakeet-style TDT, Canary, Granite and Moonshine according to a search summary) could not be extracted; only aggregate means and the two Whisper hallucination figures are reported here.
- The RW-Voice-EQ full per-track table for all 40 systems was not extracted (page too long); only the figures quoted in its text are given. Parakeet v2 is not in its model list.
- Artificial Analysis publishes per-dataset charts (AA-AgentTalk, VoxPopuli-Cleaned-AA, Earnings22-Cleaned-AA) but the numbers were not readable; it does not report AMI-SDM in what I could see.

## 6. What `onnx-asr` supports (streaming, newer models) and what sherpa-onnx offers on Windows and macOS

### Takeaway
`onnx-asr` (latest release found: v0.12.0) is an offline-only library: it supports Parakeet TDT v2 and v3, Parakeet CTC/RNNT 0.6B, Canary 1B v2 and Canary flash, GigaAM v2–v4 and multilingual, Whisper ONNX exports, Vosk/Zipformer and T-one, with Silero or pyannote VAD, token timestamps and log-probabilities, but has no streaming mode and no Nemotron streaming, Parakeet Unified or Moonshine support. sherpa-onnx covers the gap: it ships int8 ONNX builds of Nemotron Speech Streaming (true streaming at 80/160/560/1120 ms), Parakeet TDT v2/v3 and Parakeet Unified (offline only), Canary 180M flash, streaming Zipformers, plus microphone, VAD and endpointing tooling with Windows and macOS builds.

### Cited Findings

onnx-asr
- Supported model names (usage guide): `nemo-parakeet-ctc-0.6b`, `nemo-parakeet-rnnt-0.6b`, `nemo-parakeet-tdt-0.6b-v2`, `nemo-parakeet-tdt-0.6b-v3`, `nemo-canary-1b-v2`, `istupakov/canary-180m-flash-onnx`, `istupakov/canary-1b-flash-onnx`, GigaAM v2/v3/v4 (CTC, RNN-T, e2e variants) and GigaAM multilingual, NeMo FastConformer RU, `whisper-base` and `onnx-community/whisper-*` (including large-v3-turbo), Vosk (`alphacep/vosk-model-ru`, small-ru), `t-tech/t-one`; most models have quantised versions selectable with `quantization="int8"` — [onnx-asr usage guide](https://istupakov.github.io/onnx-asr/usage/)
- README also names community models "Orukeet" and "Fluid Speech Pro" as usable, and lists architectures Kaldi Icefall Zipformer (including Vosk 0.52+), T-one, Wav2Vec2/XLS-R, Whisper, and NeMo QuartzNet/Jasper/Conformer/FastConformer; long-form recognition is via VAD ("most models handle 20–30-second segments comfortably") — [onnx-asr README](https://github.com/istupakov/onnx-asr)
- Streaming: the only mention is that for T-one "streaming is not yet supported"; neither the README nor the usage guide documents a streaming mode for any model — [onnx-asr README](https://github.com/istupakov/onnx-asr); [onnx-asr usage guide](https://istupakov.github.io/onnx-asr/usage/)
- Timestamps and probabilities: `with_timestamps()` returns tokens, timestamps and log probabilities as a `TimestampedResult` (token-level; word grouping is not described); VAD via `load_vad("silero")` or `onnx-community/pyannote-segmentation-3.0`, attached with `with_vad()`; no hotword or context-biasing feature documented — [onnx-asr usage guide](https://istupakov.github.io/onnx-asr/usage/)
- Release history (dates without year on the page): v0.12.0 (15 Jul) added GigaAM Multilingual CTC models and fixed zero-length segments after VAD; v0.11.0 (23 Mar) added a NumPy CPU preprocessor "up to 10x faster", Silero VAD v6.2, pyannote VAD, Canary 1B Flash, DirectML/WebGPU preprocessors, and fixed missed logprobs in VAD `recognize_batch`; v0.10.0 (26 Dec) added logprobs to results; v0.9.0 (4 Dec) added `nemo-canary-1b-v2` and T-one; v0.7.0 (16 Aug) added `nemo-parakeet-tdt-0.6b-v3` and fixed TDT decoding. No release mentions streaming, Parakeet Unified, Nemotron streaming or Moonshine — [onnx-asr releases](https://github.com/istupakov/onnx-asr/releases)
- Author's CPU benchmark: Parakeet v2/v3 RTFx 36, Canary v2 RTFx 8 on a Ryzen 9800X3D — [onnx-asr README](https://github.com/istupakov/onnx-asr); independent: onnx-asr with Parakeet v3 at 28x on 8 EPYC 9575F cores and 33x on a MacBook Air M2 CPU, versus sherpa-onnx at 42x on the same EPYC — [Parakeet Redux card](https://huggingface.co/moondream/parakeet-redux)
- Fluid Speech Pro's card lists its ONNX build as running in "onnx-asr, sherpa-onnx; CPUs" — [Fluid Speech Pro card](https://huggingface.co/FluidVoice-Labs/fluid-speech-pro)

sherpa-onnx
- Streaming NVIDIA models: `sherpa-onnx-nemotron-speech-streaming-en-0.6b-{80,160,560,1120}ms-int8-2026-04-25` (English) and `sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-{80,160,560,1120}ms-int8-2026-06-11` (multilingual, language set per stream); real-time microphone decoding with `sherpa-onnx-microphone`; per-token timestamps in output; endpointing rules; C, C++, Python and Swift APIs; 1-thread RTF 0.16 example for the English 560 ms model — [sherpa-onnx Nemotron streaming page](https://k2-fsa.github.io/sherpa/onnx/nemo/nemotron-streaming.html); [sherpa-onnx NeMo index](https://k2-fsa.github.io/sherpa/onnx/nemo/index.html)
- Offline NVIDIA models: `sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8`, `…-v3-int8`, `sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming`, `sherpa-onnx-nemo-parakeet_tdt_ctc_110m-en-36000-int8`, `sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8`; each has microphone and VAD examples using a "simulated-streaming ASR" path and a VAD-plus-offline recipe for long files; offline outputs include token timestamps while the `words` array is empty in the examples; Windows runs via `build/bin/Release/sherpa-onnx-offline.exe`; macOS-style example output is shown — [sherpa-onnx NeMo transducer page](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html); [sherpa-onnx NeMo index](https://k2-fsa.github.io/sherpa/onnx/nemo/index.html)
- Other categories: online (streaming) transducer (Zipformer, Conformer, LSTM), online Paraformer, online CTC (Zipformer-CTC, T-one), offline transducer/Paraformer/CTC, Whisper, SenseVoice, TeleSpeech, WeNet, small models; the pretrained-model index did not list Canary 1B, Moonshine, or Nemotron under its main categories (Nemotron is under the separate NeMo section) — [sherpa-onnx pretrained models index](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/index.html)
- Hotwords: transducer models only, `modified_beam_search` required — [sherpa-onnx hotwords](https://k2-fsa.github.io/sherpa/onnx/hotwords/index.html)

Other local runtimes seen for the same models
- transcribe.cpp (ggml/GGUF): Parakeet Unified offline and buffered streaming, token and word timestamps, CPU/Metal/Vulkan; also ports of Granite TurboCTC and "nemotron-labs-unified-asr-0.6b" exist on Hugging Face — [transcribe.cpp doc](https://github.com/handy-computer/transcribe.cpp/blob/main/docs/models/parakeet-unified-en-0.6b.md)
- NeMo-Speech.cpp with q8_0 GGUF files is NVIDIA's own local C++ path for Nemotron Speech Streaming and Nemotron 3.5 ASR Streaming — [Nemotron Speech Streaming card](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b); [Nemotron 3.5 ASR Streaming card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
- Community ONNX exports of Nemotron streaming with int4/int8 encoders exist (for example DimQ1/nemotron-speech-onnx converted with Olive; onnx-community/nemotron-3.5-asr-streaming-0.6b-onnx-int4), per search results — [DimQ1/nemotron-speech-onnx](https://huggingface.co/DimQ1/nemotron-speech-onnx); [onnx-community int4 export](https://huggingface.co/onnx-community/nemotron-3.5-asr-streaming-0.6b-onnx-int4)
- Moonshine ships its own cross-platform runtime (`moonshine-voice`, ONNX Runtime underneath) for Windows, macOS, Linux and Python rather than relying on onnx-asr or sherpa-onnx — [moonshine-ai/moonshine](https://github.com/moonshine-ai/moonshine)

### Inferences
- Staying on onnx-asr, the developer can already try Parakeet v3, Canary 1B v2 (about 4.5x slower than Parakeet on CPU and worse on AMI: 16.01 vs 11.16), and community Parakeet-v3 derivatives such as Fluid Speech Pro, with the same token-timestamp and logprob interface; none of these adds live transcription.
- Adding live transcription requires a second runtime. sherpa-onnx is the lowest-friction choice: one Python package covering Windows and macOS, the Nemotron streaming int8 models, endpointing, microphone examples and token timestamps; it can also run the existing Parakeet v2 offline (and was faster than onnx-asr in one independent test, 42x vs 28x), so it could in principle replace onnx-asr for both passes — at the cost of re-validating per-token probability output, which I could not confirm in sherpa-onnx.
- A single-model design (Parakeet Unified for both live and final passes) is attractive on paper but is not available as a streaming ONNX build; it would mean adopting transcribe.cpp/GGUF or NeMo, and the independent meeting test argues against it.

### Gaps
- onnx-asr's year-less release dates: v0.12.0 is dated "15 Jul" (presumably 2026); I could not confirm whether any later release exists beyond what the releases page showed, nor whether Fluid Speech Pro/Orukeet are loaded by name or by repo id.
- onnx-asr's documented execution providers on the page read were TensorRT and DirectML/WebGPU preprocessors; CoreML and OpenVINO guidance (in a separate "Hardware Acceleration" page) was not read.
- Whether sherpa-onnx exposes per-token probabilities/confidence for NeMo transducers, and whether its word-level timestamps are populated for Parakeet (the examples show an empty `words` array), were not confirmed — both matter for the developer's requirement of word timestamps and token probabilities.
- No Windows-specific benchmark of sherpa-onnx Nemotron streaming was found, and the hardware behind the documented RTF 0.16 figure is not stated.
