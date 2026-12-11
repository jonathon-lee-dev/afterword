# Batch (offline) versus streaming (online) speaker diarization, state of the field in December 2026

Notes compiled 2026-12-09. Conventions used throughout:

- DER = diarization error rate, in percent, lower is better. Scoring conditions (collar, overlap scored or not) are given with each figure. Figures scored under different conditions, or against different reference annotations, are not comparable, and this is flagged where it applies.
- "Latency" for the NVIDIA models means input buffer latency (chunk plus right context) and excludes compute time. For other systems it is as the source defines it.
- RTF = processing time / audio time (below 1 is faster than real time). RTFx is the inverse (above 1 is faster than real time).
- "OLD" marks a figure published before about June 2025 (more than 18 months before these notes), which may be superseded.
- "Snippet only" marks a claim taken from a search-result summary where the page itself was not opened. Treat those as leads, not facts.

## 1. How batch diarization works and why seeing the whole recording helps; how streaming diarization works and what it loses

### Takeaway
Batch pipelines (such as pyannote community-1) segment the audio locally, embed each local speaker, then cluster all embeddings from the whole recording at once (VBx), so every label decision can use every minute of the meeting. Streaming systems must commit labels within about 0.3 to 5 seconds, using either incremental clustering against running centroids (diart, FASTDIAR) or a fixed-size speaker memory inside an end-to-end model (Sortformer's arrival-order cache, LS-EEND's online attractors). They lose multi-pass global clustering, and in the older designs they also lose the ability to go back and fix earlier labels.

### Cited Findings

Batch:
- pyannote speaker-diarization-community-1 cites three components: powerset speaker segmentation (Plaquet and Bredin, Interspeech 2023), WeSpeaker speaker embeddings, and VBx clustering (Bayesian HMM clustering of x-vector sequences, Landini et al. 2022). It accepts `num_speakers`, or `min_speakers` and `max_speakers`. The card does not mention streaming or real-time use. — [pyannote community-1 model card](https://huggingface.co/pyannote/speaker-diarization-community-1)
- community-1 also returns an "exclusive" diarization (one speaker at a time), intended to simplify aligning speaker turns with transcription timestamps, backported from the commercial precision-2 model. — [pyannote community-1 model card](https://huggingface.co/pyannote/speaker-diarization-community-1)
- The diart paper states that incremental clustering still trails offline multi-pass clustering, and uses offline VBx as its "topline". — [Coria et al. 2021, arXiv 2109.06483](https://arxiv.org/abs/2109.06483) (OLD)
- AssemblyAI describes the benefit of the full recording in plain terms: its end-of-stream revision returns "a corrected speaker map that's had the benefit of hearing the full conversation." — [AssemblyAI, 30 Oct 2026](https://www.assemblyai.com/blog/introducing-speakerrevision)
- Offline end-to-end models have their own long-recording problem: Sortformer's quadratic self-attention memory limits long-form audio, and an independent benchmark had to cut recordings over 12 minutes into chunks to run the offline Sortformer on AMI and AliMeeting. — [Lanzendörfer et al., "Benchmarking Diarization Models", 30 Sep 2025](https://arxiv.org/html/2509.26177v1)
- The Streaming Sortformer paper reports that the offline Sortformer underperforms on long recordings because of a mismatch with its 90-second training samples. — [Streaming Sortformer paper, Jul 2025](https://arxiv.org/html/2507.18446v1)

Streaming, incremental clustering (diart):
- diart keeps a 5 s rolling buffer updated every 500 ms. An end-to-end overlap-aware segmentation model outputs activity for up to 4 local speakers per buffer. Overlap-aware embeddings are extracted per local speaker. Local speakers are mapped to global centroids with the Hungarian algorithm, with cannot-link constraints (two local speakers in one buffer cannot map to the same centroid). A local speaker too far from every centroid starts a new cluster. Centroids are only updated when the speaker was active long enough. Latency (500 ms to 5 s) is set by how much of the buffer's tail is emitted, and higher latency averages more overlapping buffer views. — [Coria et al. 2021, arXiv 2109.06483](https://arxiv.org/abs/2109.06483) (OLD)
- diart's three tunable thresholds (tau, rho, delta) are tuned per dataset. The repo lists AMI 0.507 / 0.006 / 1.057, VoxConverse 0.576 / 0.915 / 0.648, DIHARD III 0.555 / 0.422 / 1.517. — [diart repo](https://github.com/juanmc2005/diart)

Streaming, speaker cache inside an end-to-end model (Sortformer family):
- Streaming Sortformer's Arrival-Order Speaker Cache (AOSC) stores frame-level embeddings from the pre-encoder, ordered by speaker index, which equals arrival order. The cache update keeps the highest-scoring frames with a minimum number per speaker, and appends average silence embeddings to help detect transitions. A FIFO queue of recent frames adds context and lets cache updates happen less often. Each inference step concatenates speaker cache, FIFO queue and the input buffer (current chunk plus right context). The model has four sigmoid outputs, described as "a constraint of 4 speakers by design." — [Streaming Sortformer paper, Jul 2025](https://arxiv.org/html/2507.18446v1)

Streaming, frame-in frame-out end-to-end (LS-EEND):
- LS-EEND is frame-in, frame-out with no block buffer and no speaker-tracing buffer. A causal encoder produces a frame embedding, and a non-autoregressive decoder maintains up to 8 speaker attractors (plus non-speech and a termination marker) whose history is carried by a retention module, so each attractor remembers its speaker. Latency is about 1 s (the paper computes 1.07 s of look-ahead). — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2) (v1 Oct 2024 is OLD; v2 revised Sep 2025)

Streaming, frame-level embedding plus gated online clustering (FASTDIAR):
- FASTDIAR (KTH and Microsoft, arXiv stamp 2 Oct 2026) uses a causal frame-level ReDimNet2 encoder that emits a speaker embedding every 80 ms from a two-second window of past audio, with VAD and confidence-gated online clustering (frames near a speaker change are not allowed to update centroids). Every label is emitted at a fixed 960 ms delay. — [FASTDIAR project page](https://microsoft.github.io/fastdiar); [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- FASTDIAR's authors list why streaming is harder: offline pipelines need the whole recording before emitting labels; utterance-level encoders run on overlapping chunks re-encode each sample many times; verification training assumes one speaker per utterance, so the encoder is never trained to forget a speaker or localize a change; and temporal pooling gives an unbounded past receptive field, which hurts speaker-change tracking. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)

Streaming, vendor (pyannoteAI):
- pyannoteAI describes diart-style streaming as rerunning batch logic on multi-second windows and keeping only the relevant slice. Its own streaming product retrained segmentation, embedding and a tracking stage for streaming and processes about 100 ms chunks. The inference strategy is proprietary and not disclosed. The post says predictions can be revised as more of the conversation is seen. — [pyannoteAI, "How we built streaming diarization", 8 Dec 2026](https://www.pyannote.ai/blog/how-we-built-streaming-diarization)

### Inferences
- The developer's current pipeline (community-1) is the classic three-stage batch design. Its global VBx step is exactly the part that has no streaming equivalent: a streaming system has to decide "is this a new speaker or one I already know" after hearing a second or two, where VBx decides after hearing everything.
- There are now three distinct streaming designs with different weaknesses: (a) incremental clustering (diart, FASTDIAR, FluidAudio's chunked pipeline) has no speaker cap but depends on thresholds and is prone to over- or under-clustering; (b) speaker-cache end-to-end models (Streaming Sortformer, Nemotron 3) handle overlap natively but have a hard speaker cap (4, now 8); (c) attractor-based EEND (LS-EEND, FS-EEND) is very cheap but is distributed as per-dataset research checkpoints.
- "Streaming" and "offline" are no longer strictly separate model families. NVIDIA's models run one checkpoint at several buffer sizes, including a 30.4 s "offline-style" setting, so a single model can serve both the live and the after-meeting pass (see sections 2 and 6).

### Gaps
- No primary source was opened for online VBx or for the original FS-EEND paper. FS-EEND figures in these notes come only from the comparison tables in the LS-EEND paper.
- The review paper "A Review of Common Online Speaker Diarization Methods" ([arXiv 2406.14464](https://arxiv.org/abs/2406.14464), Jun 2024, OLD) exists and has a taxonomy and a challenges list, but only its abstract was read, so its taxonomy is not reported here.
- pyannoteAI does not disclose how Live-1 keeps speaker identity across a stream.

## 2. The measured accuracy gap between offline and online, and the DER-versus-latency trade-off

### Takeaway
The gap depends heavily on the system generation. With 2021-era pyannote-based streaming (diart) the gap to offline VBx was about 3 to 9 DER points at 5 s latency and larger at 1 s; naive chunked streaming of community-1 models is far worse (38 to 56% versus 10.6% on AMI SDM in FluidAudio's tests). With the 2025 to 2026 NVIDIA cache-based models, going from a 30.4 s buffer to 1.04 s costs only about 0.2 to 3 DER points, and Nemotron 3 Diarization (Sep to Nov 2026) at 1.04 s reports lower DER than the published offline figures for community-1 on the same corpora, though with different reference annotations, so that last comparison is indicative only.

### Cited Findings

Same system, different latency (NVIDIA family). Scoring for all three sources below: overlap included; collar 0.25 s for CALLHOME-part2 and CH109, collar 0 for DIHARD III, AMI, AliMeeting, NOTSOFAR1; AMI, AliMeeting (and NOTSOFAR1 in the Nemotron sources) use forced-alignment reference labels, which the sources say are not directly comparable to results on original references.

- Streaming Sortformer paper (Jul 2025), DIHARD III Eval full set, no post-processing: offline Sortformer 21.71; streaming at 10 s 19.88; at 1.04 s 19.89; at 0.32 s 20.25. Restricted to sessions with 4 or fewer speakers: offline 15.47; 10 s 14.79; 1.04 s 14.57; 0.32 s 14.63. Sessions with 5 or more speakers: offline 47.73; 1.04 s 42.12. — [Streaming Sortformer paper](https://arxiv.org/html/2507.18446v1)
- Same paper, CALLHOME-part2 full set, no post-processing: offline 11.97; 10 s 11.10; 1.04 s 12.00; 0.32 s 13.66. With post-processing: offline 11.26; 10 s 10.09; 1.04 s 10.79; 0.32 s 11.50. CH109 (2 speakers), no post-processing: offline 5.37; 10 s 5.27; 1.04 s 5.59; 0.32 s 6.60. — [Streaming Sortformer paper](https://arxiv.org/html/2507.18446v1)
- Sortformer v2.1 model card (release date not stated on the card), 30.4 s versus 1.04 s buffer: DIHARD III full 19.49 vs 20.21; CALLHOME-part2 full 10.10 vs 11.19; CH109 5.04 vs 5.09; AliMeeting near 11.73 vs 12.60; AliMeeting far 13.55 vs 15.60; AMI IHM 15.90 vs 16.67; AMI SDM 17.80 vs 20.57; NOTSOFAR1 full 27.07 vs 28.75 (4 or fewer speakers 15.95 vs 17.26; 5 or more 34.81 vs 36.76). — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- Same card, the older v2 checkpoint, 30.4 s versus 1.04 s: AMI IHM 22.39 vs 25.11; AMI SDM 28.56 vs 31.34; AliMeeting far 21.09 vs 22.09; DIHARD III full 19.68 vs 19.85. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- Nemotron 3 Diarization (paper submitted 9 Nov 2026; model card dated 23 Sep 2026), at 30.4 s / 1.04 s / 0.32 s: DIHARD III 12.73 / 13.18 / 13.55; CALLHOME-part2 9.10 / 10.29 / 11.32; AliMeeting near 6.40 / 6.59 / 7.19; AliMeeting far 10.47 / 10.80 / 11.60; AMI MHM 9.25 / 9.48 / 10.05; AMI SDM 11.14 / 12.80 / 12.95; NOTSOFAR1 MHM 6.77 / 7.70 / 8.65; NOTSOFAR1 SC 11.00 / 12.77 / 14.53. — [Nemotron 3 Diarization paper](https://arxiv.org/html/2611.12246v1); [Nemotron-3-Diarization model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- The same paper's Sortformer v2.1 baseline at 30.4 s / 1.04 s / 0.32 s: DIHARD III 19.09 / 19.60 / 19.85; CALLHOME 10.32 / 11.31 / 12.67; AMI MHM 15.81 / 16.36 / 17.77; AMI SDM 21.42 / 21.73 / 23.89; NOTSOFAR1 SC 30.49 / 31.81 / 32.95. Note these differ from the v2.1 card's own figures (for example AMI SDM at 1.04 s: 21.73 in the paper, 20.57 on the card). — [Nemotron 3 Diarization paper](https://arxiv.org/html/2611.12246v1); differs from [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- The Nemotron paper's offline reference row, DiariZen (offline): DIHARD III 14.5; CALLHOME 14.68; AliMeeting near 16.78; AMI MHM 15.56; NOTSOFAR1 MHM 14.20; starred values on original (not forced-alignment) references: AliMeeting far 10.8, AMI SDM 13.9, NOTSOFAR1 SC 16.7. Its "SOTA 09/2026 offline" row: DIHARD III 14.1; CALLHOME 10.08; starred: AliMeeting near 8.60, AliMeeting far 10.6, AMI MHM 11.06, AMI SDM 13.7, NOTSOFAR1 SC 16.5. The paper does not formally claim state of the art on AMI, AliMeeting or NOTSOFAR-1 because of the label differences. — [Nemotron 3 Diarization paper](https://arxiv.org/html/2611.12246v1)

Online system versus offline topline, pyannote lineage (2021, OLD). Scoring: no collar, overlap included, pyannote.metrics.

- diart paper Table 1, test sets, in order DIHARD III / AMI / VoxConverse / DIHARD II: proposed online at 5 s latency 25.0 / 27.5 / 16.8 / 34.1; proposed online at 1 s (re-tuned) 27.6 / 30.4 / 20.1 / 35.1; offline VBx 22.3 / 24.1 / 11.1 / 27.7; offline VBx with overlap-aware resegmentation 19.3 / 19.9 / 11.1 / 26.3. — [Coria et al. 2021, arXiv 2109.06483](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)
- Same paper: with oracle segmentation the 5 s online system scores 10.4 / 17.7 / 10.3 / 15.8, and speaker confusion rises as latency falls. Results at 500 ms, 2 s, 3 s and 4 s are shown only as a curve (Figure 5), with no table values. The text says that at 3 s on DIHARD III the system matches the DIHARD III challenge's official offline baseline ("25.5% vs 25.4%"). — [Coria et al. 2021](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)

Online EEND versus offline EEND (LS-EEND paper; CALLHOME with 0.25 s collar, DIHARD and AMI with no collar; no oracle speech activity):

- LS-EEND online (about 1 s latency): CALLHOME 12.11; DIHARD II 27.58; DIHARD III 19.61; AMI test 20.76 (dev 20.97). Offline systems in the same tables: EEND-GLA-Large CALLHOME 11.84, DIHARD II 28.33, DIHARD III 19.49; AED-EEND-EE CALLHOME 10.08, DIHARD II 24.64; AED-EEND-EE with Conformer on AMI dev 13.63 / eval 13.00. — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2)
- Other online systems in the same tables: Coria et al. (the diart method, 1 s) DIHARD II 34.99, DIHARD III 27.55, AMI eval 30.4; EEND-EDA + FW-STB CALLHOME 14.93, DIHARD II 33.37, DIHARD III 25.09; EEND-GLA-Large + BW-STB CALLHOME 14.29, DIHARD II 30.24, DIHARD III 20.73; FS-EEND on CALLHOME by speaker count 10.1 (2 spk), 14.6 (3 spk), 21.2 (4 spk). — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2)

Same models run offline versus chunked streaming on a Mac (FluidAudio, community-1 CoreML conversion, AMI SDM 16 meetings, re-run 3 Jul 2026 on Apple M5 Pro):

- Offline pipeline: average DER 10.6% (miss 5.4, false alarm 2.0, speaker error 3.3), correct speaker count in 12 of 16 meetings. The page describes this audio as "AMI SDM ... headset mix", and its in-repo scorer for the offline tables used a 0.25 s collar with overlapped speech skipped. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Streaming pipeline by chunk / overlap: 3 s / 1 s gives DER 53.3% (speaker error 46.2); 5 s / 0 s gives 39.0% (speaker error 29.4); 5 s / 2 s gives 55.9% (speaker error 49.5); 10 s / 0 s gives 38.2% (speaker error 29.0). The page says: "Expect substantially worse DER than the offline pipeline", recommends streaming only when real-time diarization is critical, and says offline is enough in most applications. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Same page, pyannote protocol (no collar, overlap scored, AMI IHM references, 30 Oct 2026): the CoreML offline pipeline scores 18.3% to 20.3% with overlapping output and 23.1% to 24.2% with exclusive output, against pyannote's published 17.0% for community-1. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)

Published offline figures for the developer's current model (pyannote benchmark last updated 2025-09; fully automatic, no collar, overlap not skipped):

- legacy 3.1 / community-1 / precision-2 (commercial, cloud): AMI IHM 18.8 / 17.0 / 12.9; AMI SDM 22.7 / 19.9 / 15.6; AliMeeting channel 1 24.5 / 20.3 / 15.2; CALLHOME part 2 28.5 / 26.7 / 16.6; DIHARD 3 full 21.4 / 20.2 / 14.7; VoxConverse v0.3 11.2 / 11.2 / 8.5; AISHELL-4 12.2 / 11.7 / 11.4; MSDWild 25.4 / 22.8 / 17.3; RAMC 22.2 / 20.8 / 10.5. — [pyannote community-1 model card](https://huggingface.co/pyannote/speaker-diarization-community-1)

Streaming systems compared at about 1 s latency by a third party (FASTDIAR paper, Oct 2026; collar 0; values are "overlap included / overlap excluded"; Silero VAD applied to input; Sortformer is v2.1 at 1040 ms, diart at 1000 ms with its recommended thresholds, LS-EEND at 1000 ms):

- NOTSOFAR: FASTDIAR 39.63 / 21.58; diart 54.16 / 48.01; LS-EEND 45.67 / 41.58; Sortformer 27.63 / 23.39.
- VoxConverse: FASTDIAR 15.07 / 12.35; diart 18.20 / 16.12; LS-EEND 39.36 / 39.07; Sortformer 20.08 / 19.15.
- DIHARD3: FASTDIAR 32.57 / 26.06; diart 26.73 / 22.04; LS-EEND 21.41 / 17.82; Sortformer 20.36 / 17.34.
- AMI: FASTDIAR 33.36 / 22.15; diart 33.37 / 28.79; LS-EEND 21.81 / 15.98; Sortformer 30.25 / 25.56.
- MSDWild: FASTDIAR 32.61 / 24.69; diart 35.83 / 32.06; LS-EEND 31.28 / 30.20; Sortformer 23.62 / 20.81.
- The paper reports no offline system in any table. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)

Independent benchmark including a streaming model against offline ones (ETH Zurich, 30 Sep 2025; 0.25 s collar, overlap included, out-of-the-box settings):

- Overall DER: pyannoteAI (precision-2, cloud) 11.2%; DiariZen 13.3%. By speaker count (2 spk / 4 spk / 5+ spk): Sortformer v2-streaming 10.4 / 13.2 / 22.7; pyannote 3.1 19.9 / 17.1 / 10.6; DiariZen 11.4 / 12.7 / 7.1; pyannoteAI 9.9 / 10.1 / 6.6; offline Sortformer v1 11.5 / 21.3 / 23.9. Per-dataset DER is only in a figure. — [Benchmarking Diarization Models](https://arxiv.org/html/2509.26177v1)

Vendor-published (cloud), streaming plus end-of-stream revision versus async:

- AssemblyAI reported streaming with SpeakerRevision at 17.67% DER (a 24% relative improvement over streaming without it), 30.31% cpWER versus 29.61% cpWER for its async Universal-3 Pro, across four unnamed test sets. Vendor-published, datasets not named. — [AssemblyAI, 30 Oct 2026](https://www.assemblyai.com/blog/introducing-speakerrevision)

### Inferences
- For the NVIDIA cache-based models the latency penalty is small and fairly flat: 30.4 s to 1.04 s costs roughly 0.1 to 2.8 points on meeting corpora (largest on far-field AMI SDM: 17.80 to 20.57 for v2.1, 11.14 to 12.80 for Nemotron 3), and 1.04 s to 0.32 s costs roughly another 0.2 to 2 points. The big accuracy differences are between model generations, not between latency settings.
- For pyannote-lineage streaming the gap is structural, not a tuning detail: diart at 1 s was 5 to 9 points behind offline VBx on the same corpora in 2021, and FluidAudio's chunked streaming of the community-1 models is 28 to 45 points behind its own offline run, with almost all of the extra error being speaker confusion (29 to 50%).
- Indicative cross-system reading for the developer's two scenarios (not like-for-like because of forced-alignment references and different protocols): on AMI SDM (far-field table microphone, 3 to 5 speakers) community-1 offline is published at 19.9, Sortformer v2.1 streaming at 1.04 s at 20.57 (card) or 21.73 (Nemotron paper), and Nemotron 3 streaming at 1.04 s at 12.80. On DIHARD III full: community-1 20.2, precision-2 14.7, Nemotron 3 at 1.04 s 13.18, LS-EEND 19.61. If these hold up on the same references, a late-2026 streaming model can match or beat the developer's current offline model. That is an inference from vendor-published numbers, not an independently verified result.
- In the Sortformer paper the streaming model beats its own offline parent on DIHARD III (19.89 vs 21.71). This reflects the offline model's weakness on long recordings, not an advantage of low latency.
- The independent FASTDIAR comparison shows wide spread between streaming systems on the same corpus (AMI overlap-included: LS-EEND 21.81, Sortformer v2.1 30.25, diart 33.37) and no single winner across corpora, so results on the developer's own audio could rank them differently.

### Gaps
- No source reports community-1 itself in a streaming mode from pyannote. The only offline-versus-streaming comparison using community-1 models is FluidAudio's CoreML port, and the scoring conditions of its streaming table are not stated separately from the offline table.
- No source gives diart DER at 500 ms, 2 s, 3 s or 4 s as numbers (curve only).
- No independent (non-NVIDIA) evaluation of Nemotron 3 Diarization was found; it was released about 11 weeks before these notes.
- pyannoteAI publishes no DER for its streaming model Live-1 in the pages read.
- No head-to-head of a late-2026 streaming model and community-1 on identical references was found.
- No published figures were found for a "Teams-like" clean mixed digital track specifically. CALLHOME and CH109 (telephone) and AMI IHM/MHM (close-talk mix) are the nearest proxies.

## 3. Streaming diarization systems available as of late 2026

### Takeaway
The open, locally runnable options are: NVIDIA Nemotron 3 Diarization (8 speakers, Sep 2026, best published accuracy, GPU-only published speed), NVIDIA Streaming Sortformer v2 and v2.1 (4 speakers, widely ported to CoreML, MLX and ONNX), diart (MIT, pyannote-based, last release Feb 2025, now deprecated inside WhisperLiveKit), LS-EEND (research checkpoints, very cheap on CPU), and Microsoft's FASTDIAR (Oct 2026, CPU-oriented, no speaker cap). pyannoteAI's Live-1 (launched July 2026) is a paid cloud WebSocket API with up to 8 speakers and no published DER; pyannote's open models remain batch-only.

### Cited Findings

NVIDIA Nemotron 3 Diarization (newest):
- Released 23 Sep 2026 on Hugging Face as nvidia/Nemotron-3-Diarization; paper submitted 9 Nov 2026 (to ICASSP 2027). Extends Streaming Sortformer from 4 to 8 speakers, replaces the FastConformer-Transformer stack with a 31-layer pure Transformer encoder, and outputs at 10 ms resolution via a learned 8x upsampling layer. About 99M to 100M parameters (down from 117M). Speaker cache capacity 264 frames (up from 188). — [Nemotron 3 Diarization paper](https://arxiv.org/html/2611.12246v1); [model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- Licence: OpenMDW-1.1 for weights; training code open source. — [model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- Latency settings: 30.4 s (offline-style), 1.04 s, 0.64 s, 0.32 s; the paper says the same checkpoint can run at 0.08 s with further accuracy loss that it does not report. The card says the model "supports both streaming and offline inference." — [model card](https://huggingface.co/nvidia/Nemotron-3-Diarization); [paper](https://arxiv.org/html/2611.12246v1)
- Hardware: the card lists only NVIDIA GPUs and Linux as supported, and gives no CPU figures. Runtimes listed: NeMo Framework v3.0 (PyTorch), NeMo-Speech.cpp (a native C++ runtime), and Hugging Face Transformers. ONNX and TensorRT are not mentioned. — [model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- Training data: about 10,000 hours of real conversations (about 5,000 h human-annotated and about 5,000 h pseudo-labeled per the paper) plus about 82,600 hours of simulated mixtures. Languages named include English, Mandarin, Hindi, Kannada, Telugu and Bengali. — [model card](https://huggingface.co/nvidia/Nemotron-3-Diarization); [paper](https://arxiv.org/html/2611.12246v1)
- DER: see section 2 (for example AMI SDM 12.80 and DIHARD III 13.18 at 1.04 s).

NVIDIA Streaming Sortformer v2 and v2.1 (diar_streaming_sortformer_4spk-v2, -v2.1):
- Maximum 4 speakers; the v2.1 card says performance degrades with 5 or more. 117M parameters (17-layer NEST Fast-Conformer encoder plus 18-layer Transformer). Input 16 kHz mono; output is per-frame activity for 4 speakers at 0.08 s frames. Trained mainly on English. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- Licence on the v2.1 card: NVIDIA Open Model License Agreement. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- v2.1 is described on the v2 card as providing greater robustness for meeting speech (snippet only), and the v2.1 card's own table shows the meeting gains, for example AMI SDM at 1.04 s 31.34 (v2) to 20.57 (v2.1). — [Sortformer v2 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2); [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- Higher-speaker version: the v2.1 card itself announces Nemotron-3-Diarization as supporting "8 speakers and greatly improved accuracy." The July 2025 paper had listed extension to eight speakers as future work. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1); [Streaming Sortformer paper](https://arxiv.org/html/2507.18446v1)
- Latency configurations on the v2.1 card: 30.4 s (RTF 0.002) and 1.04 s (RTF 0.093), measured at batch size 1 on an NVIDIA RTX 6000 Ada GPU. The v2 card lists four settings, about 30.4 s, 10.0 s, 1.04 s and 0.32 s (snippet only). — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1); [Sortformer v2 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2)
- Ports: CoreML (FluidInference/diar-streaming-sortformer-coreml), MLX (WhisperLiveKit's `mlx-sortformer` backend, default model an MLX conversion of v2.1), and ONNX through the Rust crate parakeet-rs (v2 and v2.1, stateful `diarize_chunk()`, int8 quantized files; snippet only for parakeet-rs). — [FluidInference Sortformer CoreML](https://huggingface.co/FluidInference/diar-streaming-sortformer-coreml); [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md); [parakeet-rs](https://docs.rs/crate/parakeet-rs)

diart (pyannote-based streaming, open source):
- MIT licence (Université Paris-Saclay and CNRS, 2021). Latest release 0.9.2 on 12 Feb 2025 (earlier: 0.9.1 on 25 May 2024, 0.9.0 on 19 Nov 2023). PyPI lists Python 3.8 to 3.10. Defaults: `pyannote/segmentation` and `pyannote/embedding`; also supports `pyannote/segmentation-3.0` and WeSpeaker, SpeechBrain and TitaNet embedding models, including ONNX. Latency adjustable from 500 ms to 5 s. The repo recommends `pyannote.audio<3.1` to reproduce its results. — [diart on PyPI](https://pypi.org/project/diart/); [diart repo](https://github.com/juanmc2005/diart) (release is OLD)
- Maturity signal: WhisperLiveKit marks its diart backend deprecated ("Diart 0.9.2 requires NumPy below 2", Python 3.11 and 3.12 only, emits a FutureWarning) and says "Use Sortformer for diarization." pyannoteAI's own posts describe DIART as the predecessor that its streaming product replaces. — [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md); [pyannoteAI, Live-1 launch post](https://www.pyannote.ai/blog/introducing-live-1-streaming-diarization)
- DER: 2021 paper figures in section 2 (AMI 27.5 at 5 s, 30.4 at 1 s); third-party 2026 figures in section 2 (AMI 33.37 overlap included at 1 s). A July 2024 latency study found the diart pipeline with pyannote/embedding and pyannote/segmentation had the lowest measured latency among diart variants, UIS-RNN-SML and FS-EEND, with FS-EEND similar (abstract only read). — [Aperdannier et al., arXiv 2407.04293](https://arxiv.org/abs/2407.04293) (OLD)

pyannote open models and pyannoteAI (paid):
- Open: community-1 (CC-BY-4.0, gated on Hugging Face, works air-gapped from a local clone) is a batch pipeline; its card does not mention streaming. — [pyannote community-1 model card](https://huggingface.co/pyannote/speaker-diarization-community-1)
- Paid: pyannoteAI "Live-1" streaming diarization. The launch post body says it launched in July 2026 (page metadata shows 8 Dec 2026). Sub-300 ms latency (vendor target, "all-inclusive"; no measured figure published). 16 kHz mono in roughly 100 ms chunks over WebSocket. Up to 8 speakers per stream, up to 10 parallel streams per user. Emits `diarization_speaker_start` and `diarization_speaker_end` events. Labels are stated to stay consistent across the stream. — [pyannoteAI, "Introducing Live-1"](https://www.pyannote.ai/blog/introducing-live-1-streaming-diarization); [pyannoteAI, "How we built streaming diarization", 8 Dec 2026](https://www.pyannote.ai/blog/how-we-built-streaming-diarization)
- Deployment as described is a cloud session minted from api.pyannote.ai; self-hosting and on-device options are not mentioned. No DER figures are published in either post. — [pyannoteAI, "How we built streaming diarization"](https://www.pyannote.ai/blog/how-we-built-streaming-diarization)
- Status and price (snippet only): a changelog entry says Live-1 is generally available, the product page still describes beta access, and a Developer Plan price of €0.198/hour appears in garbled extracted text. — [pyannoteAI changelog](https://www.pyannote.ai/changelog/streaming-diarization-ga); [pyannoteAI streaming page](https://pyannote.ai/streaming)

FS-EEND / LS-EEND and other online EEND research models:
- LS-EEND (Westlake University; arXiv v1 Oct 2024, v2 Sep 2025, accepted to IEEE TASLP per search summary): up to 8 speakers, about 1 s latency, online DER CALLHOME 12.11, DIHARD III 19.61, AMI 20.76 (conditions in section 2). The paper does not report a parameter count (4 encoder blocks and 2 decoder blocks at 256 hidden units). — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2)
- LS-EEND is distributed as per-dataset checkpoints: FluidInference ships CoreML step models for four variants (AMI, CALLHOME, DIHARD II, DIHARD III), expecting 8 kHz mono (FluidAudio resamples automatically). FluidAudio labels it a research prototype. — [FluidInference ls-eend-coreml](https://huggingface.co/FluidInference/ls-eend-coreml/blob/main/README.md); [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Out-of-domain behaviour: with the DIHARD3 checkpoint, LS-EEND scored 39.36 on VoxConverse and 45.67 on NOTSOFAR (overlap included) in the FASTDIAR comparison, against 21.81 on AMI with the AMI checkpoint. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- FS-EEND: CALLHOME 10.1 / 14.6 / 21.2 for 2 / 3 / 4 speakers as quoted in the LS-EEND paper. — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2)

FASTDIAR (Microsoft / KTH, new in Oct 2026):
- 10.4M parameters; fixed 960 ms label delay; no hard speaker cap stated, evaluated on recordings with 2 to 21 speakers. The paper says code and models are available at github.com/microsoft/fastdiar; a Hugging Face demo space exists. The licence of the code and weights is not stated on the project page. — [FASTDIAR project page](https://microsoft.github.io/fastdiar); [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- DER (collar 0, overlap excluded, by speaker count 4 or fewer / 5 or more / all): NOTSOFAR 19.23 / 24.25 / 21.58; VoxConverse 10.70 / 12.88 / 12.35; DIHARD3 24.73 / 32.95 / 26.06; AMI 22.15. It assigns one label per frame, so overlapped speech counts as a miss (AMI 33.36 with overlap included). It is last of four systems on DIHARD3. — [FASTDIAR project page](https://microsoft.github.io/fastdiar); [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)

sherpa-onnx:
- The sherpa-onnx diarization docs list segmentation models `sherpa-onnx-pyannote-segmentation-3-0` and `sherpa-onnx-reverb-diarization-v1`, paired with 3D-Speaker and NeMo embedding models (each with an int8 variant), and link to a separate Speaker Identification section. The page read does not mention streaming or online diarization, or Sortformer. — [sherpa-onnx speaker diarization docs](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/index.html)

FluidAudio (Swift, CoreML, Apple platforms):
- Offers both online (streaming) and offline (batch) diarization pipelines: an offline community-1 CoreML pipeline with VBx-style clustering, a chunked streaming pipeline, Streaming Sortformer CoreML variants (about 1.04 s default, and the 30.4 s high-latency config), and LS-EEND. — [FluidAudio repo](https://github.com/FluidInference/FluidAudio); [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Its AMI SDM results: Sortformer (30.4 s config, Apple M2) 31.7% DER (miss 21.5, false alarm 0.5, speaker error 9.7); Sortformer v2.1 high-context streaming 26.4% with 2.4% speaker confusion at collar 0.25; LS-EEND (AMI variant, 500 ms step, M4 Max CPU only) 20.7% (miss 12.1, false alarm 2.7, speaker error 5.9); chunked streaming of community-1 models 38.2% to 55.9%; offline 10.6%. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Because Sortformer runs on CoreML, its tensor shapes (and so its latency configuration) are fixed at conversion time (snippet only). — [FluidInference Sortformer CoreML](https://huggingface.co/FluidInference/diar-streaming-sortformer-coreml)

WhisperLiveKit and WhisperX-style real-time stacks:
- WhisperLiveKit (Apache 2.0) offers three diarization backends: `sortformer` (default, NeMo-based), `mlx-sortformer` (Apple Silicon via mlx-audio, no NeMo, default model an MLX conversion of v2.1), and `diart` (deprecated). `--sortformer-max-speakers` accepts 1 to 4 and is "an assertion about the audio, not speaker-count estimation." It resolves each diarization frame and each ASR token to a single speaker, collapsing Sortformer's overlap output. The README gives no diarization latency or accuracy figures and does not describe provisional or corrected labels. Its benchmark plots were measured on an NVIDIA H100. — [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md)

Cloud streaming diarization (not usable offline, listed for completeness):
- ElevenLabs `scribe_v3_live` (draft labels, merge events), AssemblyAI streaming (AssemblyAI-STT-3.7-Realtime recommended for live speaker labels as of 17 Nov 2026), and pyannoteAI Live-1. — [ElevenLabs realtime diarization docs](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/diarization); [AssemblyAI](https://www.assemblyai.com/blog/introducing-speakerrevision)

### Inferences
- For a local, offline, CPU-only product, the candidate list reduces to: Streaming Sortformer v2.1 (4 speakers; has ONNX, CoreML and MLX ports), Nemotron 3 Diarization (8 speakers; needs a CPU-capable runtime to be proven, with NeMo-Speech.cpp the route to check), LS-EEND (cheap, 8 speakers, but per-dataset research checkpoints with weak out-of-domain results), FASTDIAR (cheap, no cap, new, licence unconfirmed, no overlap output), and diart (ageing; its Python and NumPy constraints conflict with a pyannote.audio 4 stack).
- The 4-speaker cap of Sortformer v2/v2.1 is a direct problem for the five-person board room and for a Teams call plus a local speaker; Nemotron 3's 8-speaker cap removes that specific blocker.
- pyannote's own answer to streaming is commercial and cloud-only, so staying inside the pyannote ecosystem does not give a local streaming option. diart was the open pyannote-based route and is no longer being actively released.
- WhisperX is a batch stack (it runs pyannote after transcription); no source read here describes a streaming mode for it.

### Gaps
- Sortformer v2 licence: the v2.1 card says NVIDIA Open Model License; a third-party note and a mirror of the CoreML conversion label the v2 lineage CC-BY-4.0. The v2 card's licence field was not read directly, so this is unresolved. — [third-party note](https://raw.githubusercontent.com/haberwooki/dia_live_captions/main/docs/diarization-research.md)
- FluidAudio's licence is not stated on the benchmarks page that was read.
- Whether sherpa-onnx has added streaming diarization or Sortformer support by December 2026 could not be confirmed; the docs page read shows only the offline pyannote-segmentation pipeline.
- FASTDIAR's code and weight licence was not found.
- No Windows-specific packaging or benchmark was found for any of these systems.
- pyannoteAI Live-1 pricing and GA status come from search snippets only.

## 4. CPU feasibility: real-time factors, memory, and running beside streaming speech-to-text on a 6-core laptop

### Takeaway
Published CPU numbers exist for the small systems and they are comfortably real-time on one thread (LS-EEND RTF 0.028 to 0.09, diart 0.16, FASTDIAR 0.19). For the 117M-parameter Streaming Sortformer the only CPU figure found is RTF 1.54 on one thread, which is slower than real time, although Apple Silicon CoreML ports run at over 100x real time. No source gives CPU figures for Nemotron 3, memory use for any streaming diarizer, or a measurement of diarization running beside streaming speech-to-text on a laptop.

### Cited Findings
- FASTDIAR paper, Table 1, RTF on one thread of an AMD Threadripper PRO 5995WX: FASTDIAR 0.19, diart 0.16, LS-EEND 0.09, Streaming Sortformer 1.54. Parameters: FASTDIAR 10.4M, diart 5.8M, Streaming Sortformer 117.7M. The paper also says Streaming Sortformer "needs a GPU", and does not say what hardware produced its 1.54 figure, so that number's provenance is unclear. A chunk-based ReDimNet2-B6 baseline on 2 s chunks has RTF 4.60. — [FASTDIAR paper, Oct 2026](https://arxiv.org/html/2610.02941v1); [FASTDIAR project page](https://microsoft.github.io/fastdiar)
- LS-EEND paper: RTF 0.028 on one thread of an AMD EPYC 7742 (2.25 GHz), no GPU. EEND-EDA + FW-STB on the same CPU: 0.247. — [LS-EEND, arXiv 2410.06670v2](https://arxiv.org/html/2410.06670v2)
- LS-EEND on Apple M4 Max, CPU only, 500 ms step: RTFx 74.5 (FluidAudio). — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- diart per-model timings for a 5 s chunk on an AMD Ryzen 9 CPU / RTX 4060 Max-Q GPU: `pyannote/segmentation` 12 ms / 8 ms; `pyannote/segmentation-3.0` 11 ms / 8 ms; `pyannote/embedding` 26 ms / 12 ms; WeSpeaker ResNet34-LM ONNX 48 ms / 15 ms; WeSpeaker ResNet34-LM PyTorch 150 ms / 29 ms; SpeechBrain ECAPA 41 ms / 14 ms; TitaNet-large 91 ms / 16 ms. — [diart repo](https://github.com/juanmc2005/diart)
- diart paper (2021): one rolling-buffer step takes about 165 ms on an Intel Xeon Cascade Lake 6248 (20 cores, 2.5 GHz) and about 50 ms on a Tesla V100, against a 500 ms update interval. — [Coria et al. 2021](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)
- Streaming Sortformer GPU figures: RTF 0.093 at 1.04 s and 0.002 at 30.4 s, batch size 1, RTX 6000 Ada. The v2.1 card does not mention CPU support. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- Streaming Sortformer on Apple Silicon via CoreML: about 125x RTFx on an M4 Max (snippet only); RTFx 126.7 on an Apple M2 for the 30.4 s configuration; 835x for the v2.1 high-context streaming variant (hardware not stated). — [FluidInference Sortformer CoreML](https://huggingface.co/FluidInference/diar-streaming-sortformer-coreml); [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- Streaming Sortformer on ONNX: the Rust crate parakeet-rs supports v2 and v2.1 with int8 quantized models and falls back to CPU when GPU providers fail; its docs give no speed figure (snippet only). — [parakeet-rs](https://docs.rs/crate/parakeet-rs)
- Nemotron 3 Diarization, GPU only (RTX PRO 5000 Blackwell, bf16, batch 1, eager / compiled RTFx): 1.04 s 38 / 164; 0.64 s 25 / 113; 0.32 s 12.5 / 54; 30.4 s 1340 / 4385. Sortformer v2.1 on the same GPU at 1.04 s: 16 / 42; at 0.32 s: 8 / 21. No CPU number is given. — [Nemotron-3-Diarization model card](https://huggingface.co/nvidia/Nemotron-3-Diarization); [paper](https://arxiv.org/html/2611.12246v1)
- Smaller latency means more compute for the cache models: Sortformer v2.1 RTF rises from 0.002 (30.4 s) to 0.093 (1.04 s) on the same GPU, and Nemotron 3 RTFx falls from 1340 (30.4 s) to 38 (1.04 s) to 12.5 (0.32 s). — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1); [Nemotron-3-Diarization model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- Offline baseline for comparison: FluidAudio's page says the PyTorch community-1 pipeline runs at about 1.5 to 2 RTFx on CPU and 20 to 25 RTFx on MPS, while its CoreML offline pipeline runs at RTFx 323.2 on an M5 Pro (AMI SDM). A community ONNX packaging of pyannote plus WeSpeaker reports about 1.9x real time on plain CPU (snippet only). — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md); [42ailab Speaker-Diarization-Models](https://huggingface.co/42ailab/Speaker-Diarization-Models)
- FluidAudio's chunked streaming pipeline on M5 Pro: RTFx 24.6 (3 s / 1 s overlap) to 207.5 (10 s / 0 s). Its overlapping-chunk configurations had to be run one meeting per process because of IOSurface memory exhaustion. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- WhisperLiveKit ships a CPU install path (`uv sync --extra cpu`, a CPU Dockerfile) but publishes no CPU real-time factor for its diarization backends; its benchmark plots are from an NVIDIA H100. — [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md)

### Inferences
- On the published single-thread figures, LS-EEND (3 to 9% of one core), diart (16%) and FASTDIAR (19%) leave most of a 6-core laptop CPU free for streaming speech-to-text. Those figures are from server and workstation CPUs; a laptop core under thermal limits will be slower, so they are a floor on cost, not a guarantee.
- Streaming Sortformer at 1.04 s on a Windows laptop CPU is the uncertain case. One thread at RTF 1.54 is not real time; real-time operation would need several of the six cores, int8 quantization, or a longer chunk (compute per second of audio falls steeply as the buffer grows), each of which competes with the speech-to-text model or raises latency. This is inference; no measured multi-thread laptop figure was found.
- Nemotron 3 is about 2.4x faster than Sortformer v2.1 at 1.04 s on the same GPU (38 vs 16 RTFx eager) with fewer parameters (99M vs 117M). If that ratio carried over to CPU it would still be borderline on one thread (1.54 / 2.4 is roughly 0.65), but this is an extrapolation across hardware and runtimes and should be measured, not assumed.
- On Apple Silicon the picture is much easier: CoreML and MLX ports of Sortformer run at over 100x real time on M-series chips, so Mac feasibility is established and Windows x86 CPU feasibility is the open question.
- The cheapest design that still gives live labels is embedding-based (segmentation plus one small embedding model per step, tens of milliseconds per 5 s chunk on a Ryzen 9 per diart's table), which is also the design that reuses models the developer already ships with pyannote.

### Gaps
- No memory (RAM) figures were found for any streaming diarization system.
- No measurement was found of streaming diarization running concurrently with a streaming speech-to-text model on a laptop CPU, on Windows or Mac.
- No CPU real-time factor was found for Nemotron 3 Diarization, for Sortformer via ONNX Runtime, or for any system on a 6-core laptop-class x86 CPU specifically.
- No figures were found for Intel or AMD integrated-GPU or NPU acceleration of these models.

## 5. Known failure modes of streaming diarization in practice

### Takeaway
The dominant streaming-specific failure is speaker confusion: the same person being split into several labels, or two people merged, because identity has to be decided from a short window with no global view. The second is hard speaker caps (4 for Sortformer v2.x, 8 for Nemotron 3 and Live-1), beyond which error roughly doubles to triples. Far-field single-microphone audio adds several DER points to every system, streaming or not.

### Cited Findings

Speaker label switching and over-clustering:
- FluidAudio's chunked streaming on AMI SDM has speaker error of 29.0% to 49.5%, against 3.3% for the same models offline; the page notes that overlapping chunks increase over-clustering. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- The diart paper reports speaker confusion rising as latency falls. — [Coria et al. 2021](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)
- ElevenLabs' realtime API is built around the expectation of duplicate speakers: a `speakers_merged` event says two IDs are the same person and earlier uses must be rewritten; IDs are never reused and merges can chain. — [ElevenLabs realtime diarization docs](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/diarization)
- AssemblyAI tracks "false-alarm speakers" as a streaming metric and reported its end-of-stream revision cut it by 84% relative, to 0.14. — [AssemblyAI, 30 Oct 2026](https://www.assemblyai.com/blog/introducing-speakerrevision)
- In the independent ETH benchmark, Sortformer models show higher speaker confusion than other models. — [Benchmarking Diarization Models, Sep 2025](https://arxiv.org/html/2509.26177v1)

New-speaker detection lag and unresolved labels:
- diart needs a full 5 s warm-up before its first output unless the initial buffer is zero-padded, and only updates a centroid when the speaker's estimated active duration exceeds a minimum. — [Coria et al. 2021](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)
- ElevenLabs: a word's `speaker_id` is `null` while its speaker is unresolved, and labels may remain `null`. — [ElevenLabs realtime diarization docs](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/diarization)
- FASTDIAR: frames near speaker changes are low-confidence and are held back from updating centroids; low-confidence stretches could delay labels, bounded by a 12-frame correction window. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)

Speaker count caps and growth:
- Streaming Sortformer, DIHARD III at 1.04 s: 14.57 for sessions with 4 or fewer speakers, 42.12 for 5 or more (paper, no post-processing). v2.1 card: 15.09 vs 41.42; NOTSOFAR1 17.26 vs 36.76. CALLHOME-part2 at 1.04 s (v2.1): 6.65 (2 spk), 11.25 (3), 13.35 (4), 22.12 (5), 24.51 (6). — [Streaming Sortformer paper](https://arxiv.org/html/2507.18446v1); [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- FASTDIAR paper: excluding overlap, Sortformer's DER grows 2.3 to 4.4 times across the four-speaker boundary; FASTDIAR's grows 1.2 to 1.5 times. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- WhisperLiveKit: if more speakers are present than the model's channels, the extra speakers can be attributed to a retained label. — [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md)
- ETH benchmark by speaker count (2 / 4 / 5+): Sortformer v2-streaming 10.4 / 13.2 / 22.7, while offline pyannoteAI stays at 9.9 / 10.1 / 6.6 and DiariZen at 11.4 / 12.7 / 7.1. — [Benchmarking Diarization Models](https://arxiv.org/html/2509.26177v1)
- Nemotron 3 is still capped at eight speakers (extension is future work); Live-1 is capped at 8 per stream. — [Nemotron 3 Diarization paper](https://arxiv.org/html/2611.12246v1); [pyannoteAI, "Introducing Live-1"](https://www.pyannote.ai/blog/introducing-live-1-streaming-diarization)

Long meetings:
- The Sortformer v2.1 card says the model may degrade on very long recordings, though it is designed for multi-hour audio. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- The LS-EEND paper notes AMI's average recording length of 33 minutes makes speaker consistency hard for online systems (search summary of the paper); its online AMI result is 20.76 against 13.00 for an offline EEND system. — [LS-EEND, arXiv 2410.06670](https://arxiv.org/html/2410.06670v2)

Overlapping speech:
- FASTDIAR assigns one label per frame, so every overlapped region is a miss: AMI 22.15 with overlap excluded, 33.36 with overlap included; NOTSOFAR 21.58 vs 39.63. — [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- WhisperLiveKit collapses Sortformer's overlap-capable output to one speaker per frame and per token. — [WhisperLiveKit README](https://raw.githubusercontent.com/QuentinFuxa/WhisperLiveKit/main/README.md)
- The diart paper calls overlapped speech detection an unsolved problem; with oracle segmentation its 5 s AMI DER falls from 27.5 to 17.7. — [Coria et al. 2021](https://ar5iv.labs.arxiv.org/html/2109.06483) (OLD)

Short turns and boundaries:
- ETH benchmark: missed speech is the dominant error across models, especially in meeting data (AMI, AliMeeting). Missed segments average about 350 ms; segments under 0.5 s account for less than 5% of errors; the authors attribute failures mainly to inaccurate speech onset and offset timestamps, not to missing short segments. — [Benchmarking Diarization Models](https://arxiv.org/html/2509.26177v1)
- FluidAudio's Sortformer run on AMI SDM shows the same pattern: 31.7% DER made up of miss 21.5, false alarm 0.5, speaker error 9.7. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)

Far-field rooms:
- Close-talk versus single distant microphone on AMI, same system: community-1 offline 17.0 (IHM) vs 19.9 (SDM); Sortformer v2.1 at 1.04 s 16.67 vs 20.57; Sortformer v2 at 1.04 s 25.11 vs 31.34; Nemotron 3 at 1.04 s 9.48 (MHM) vs 12.80 (SDM). NOTSOFAR1 for Nemotron 3 at 1.04 s: 7.70 (MHM) vs 12.77 (single channel). — [pyannote community-1 model card](https://huggingface.co/pyannote/speaker-diarization-community-1); [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1); [Nemotron-3-Diarization model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- The far-field latency penalty is also larger: Sortformer v2.1 loses 2.77 points on AMI SDM going from 30.4 s to 1.04 s, against 0.77 on AMI IHM. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)
- The Sortformer v2.1 card warns of degradation on out-of-domain data such as noisy recordings. — [Sortformer v2.1 model card](https://huggingface.co/nvidia/diar_streaming_sortformer_4spk-v2.1)

Sensitivity to tuning and domain:
- diart's thresholds are tuned per dataset; LS-EEND ships a different checkpoint per dataset and degrades sharply out of domain (39.36 on VoxConverse with the DIHARD3 checkpoint). — [diart repo](https://github.com/juanmc2005/diart); [FASTDIAR paper](https://arxiv.org/html/2610.02941v1)
- pyannoteAI states that a single DER figure is an incomplete picture for streaming. — [pyannoteAI, "How we built streaming diarization"](https://www.pyannote.ai/blog/how-we-built-streaming-diarization)

### Inferences
- For scenario (a), a Teams call arriving as one clean mixed track: the audio is close to the telephone and close-talk conditions where streaming models are strongest (Sortformer v2.1 at 1.04 s: 5.09 on CH109, 6.65 on 2-speaker CALLHOME). The main risk there is the speaker cap once more than four remote attendees speak, not audio quality.
- For scenario (b), five people on one far-field table microphone: this combines the three worst conditions for streaming (far-field, overlap, and a speaker count above Sortformer v2.x's cap). Sortformer v2.x is structurally unsuited to it. Nemotron 3 is the only open model with published numbers suggesting it would cope (AMI SDM 12.80 at 1.04 s), and that is on AMI's 3-to-5-speaker meetings with vendor scoring.
- Because most streaming errors are identity errors (who) and not timing errors (when), a design that emits live labels and later relabels the same segments is a natural fit: the segment boundaries from the live pass are mostly usable, and it is the speaker assignment that the offline pass fixes.
- Streaming label errors are visible to the user in a way batch errors are not: a label that flips mid-meeting or a "Speaker 6" that appears in a five-person room is seen live. The vendors that ship live labels (ElevenLabs, AssemblyAI) expose explicit merge or revision events for this reason.

### Gaps
- No source measured label stability over time directly (for example, the number of label flips per hour, or DER as a function of position in a long meeting).
- No quantitative source was found on new-speaker detection lag in seconds for any open system.
- No source evaluated these systems on meetings longer than the benchmark corpora (AMI averages about 33 minutes; the Nemotron speed tests used about 900 s recordings).
- No evaluation was found on compressed conferencing audio (Teams codec, noise suppression, automatic gain control).

## 6. Hybrid designs: provisional live labels replaced by an offline pass, and enrolled voiceprints for live identification

### Takeaway
"Live labels are provisional, the full-recording pass is authoritative" is how commercial APIs now describe streaming diarization (ElevenLabs draft labels and merge events; AssemblyAI's end-of-stream revision; pyannoteAI's revisable predictions), and FluidAudio's own guidance is that offline is enough in most applications. Matching live audio against enrolled voiceprints is technically well supported by the same embedding models, but published accuracy on 1 to 3 s windows is from clean VoxCeleb trials (EER 0.98% at 3 s and 1.48% at 2 s for a 2024 model) and falls off steeply at 1 s; no figures were found for far-field meeting audio.

### Cited Findings

Hybrid live-then-offline designs:
- AssemblyAI SpeakerRevision (announced 30 Oct 2026): "During the stream, you get speaker labels in real time, exactly as you do now", then a message at the end of the stream "returns revised speaker labels for the entire conversation", including only turns whose speaker assignment changed. Optional mid-session revisions were available at a recommended interval of five minutes (minimum two minutes). Stated cost: about 400 ms for the final pass. Vendor figures: DER 17.67% (24% relative improvement), cpWER 30.31% against 29.61% for async. — [AssemblyAI, 30 Oct 2026](https://www.assemblyai.com/blog/introducing-speakerrevision)
- The same page carries an update dated 17 Nov 2026: "SpeakerRevision has been removed"; the revision message and its interval parameter are no longer in the Streaming API, and AssemblyAI now recommends AssemblyAI-STT-3.7-Realtime for live speaker labels. — [AssemblyAI, update of 17 Nov 2026](https://www.assemblyai.com/blog/introducing-speakerrevision)
- ElevenLabs `scribe_v3_live`: partial transcripts carry draft speaker IDs; "Speaker labels can change as more audio arrives"; each committed segment is followed by a separate `diarized_transcript` event; later `speakers_merged` events tell the client to rewrite earlier IDs. An `infer_speaker_names` option emits a name map when it changes. — [ElevenLabs realtime diarization docs](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/diarization)
- pyannoteAI: streaming predictions can be revised as more of the conversation is seen; precision-2 is described as the batch-quality benchmark. Neither post describes a separate offline correction stage. — [pyannoteAI, "How we built streaming diarization"](https://www.pyannote.ai/blog/how-we-built-streaming-diarization); [pyannoteAI, "Introducing Live-1"](https://www.pyannote.ai/blog/introducing-live-1-streaming-diarization)
- FluidAudio ships both pipelines in one SDK and states that streaming should be used only when real-time diarization is critical, with offline being enough in most applications. — [FluidAudio Benchmarks.md](https://github.com/FluidInference/FluidAudio/blob/main/Documentation/Benchmarks.md)
- NVIDIA's Nemotron 3 Diarization supports both streaming and offline inference from one checkpoint, and its 30.4 s configuration is consistently the most accurate (AMI SDM 11.14 vs 12.80 at 1.04 s). — [Nemotron-3-Diarization model card](https://huggingface.co/nvidia/Nemotron-3-Diarization)
- Snippet only: an NVIDIA FAQ page recommends streaming Sortformer for live labels and then offline Sortformer plus Parakeet on the recorded audio for a cleaner transcript; Mistral's docs suggest running a live session and keeping the audio so it can be diarized afterward. — [NVIDIA FAQ](https://perspectives.nvidia.com/nemotron-speech/task/faq/how-do-i-automatically-add-speaker-labels-to-a-transcription-so-i-know-which-per/); [Mistral docs](https://docs.mistral.ai/studio/audio/speech-to-text/diarize-speakers)

Enrolled voiceprints for live identification:
- Short-window speaker verification, clean data: ERes2NetV2 reports EER on VoxCeleb1-O of 0.61% on full-length trials, 0.98% on 3-second trials and 1.48% on 2-second trials. — [ERes2NetV2, arXiv 2406.02167, Jun 2024](https://arxiv.org/abs/2406.02167) (OLD)
- Snippet only, much older: a 2020 study on VoxCeleb1 with cropped inputs reported a baseline of roughly 20.4% EER at 1 second and 8.9% at 2 seconds, improved to about 11% and 6% with its best configuration. — [Segment aggregation for short utterances, arXiv 2005.03329](https://arxiv.org/pdf/2005.03329) (OLD)
- A causal frame-level encoder using a two-second window of past audio pays a verification cost: FASTDIAR's frame-level encoder has EER 1.51% against 0.34% for its utterance-level teacher. — [FASTDIAR paper, Oct 2026](https://arxiv.org/html/2610.02941v1)
- A streaming enrolled-speaker pipeline exists in the literature: "Target Speaker Identification: A Low-Latency Streaming Pipeline" (18 Aug 2026) runs diart for streaming segmentation and then verifies segments against a registered speaker with pyannote or TitaNet-Large embeddings. On 17 episodes of This American Life with the host as the target, scored on 100 ms binary masks, it reports median accuracy above 0.90 and specificity of 0.95 to 0.98, with cosine distance thresholds of 0.7 to 0.75. It is one target speaker on podcast audio; no measured latency or hardware is given in the abstract. — [Burke et al., arXiv 2608.17972](https://arxiv.org/abs/2608.17972)
- Tooling: sherpa-onnx documents a Speaker Identification feature alongside diarization; FluidAudio describes its pipelines as covering speaker separation and identification; diart supports the same WeSpeaker, ECAPA and TitaNet embedding models used for verification. — [sherpa-onnx docs](https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/index.html); [FluidAudio repo](https://github.com/FluidInference/FluidAudio); [diart repo](https://github.com/juanmc2005/diart)
- pyannoteAI's Live-1 posts do not mention voiceprint or speaker identification in streaming. — [pyannoteAI, "Introducing Live-1"](https://www.pyannote.ai/blog/introducing-live-1-streaming-diarization)

### Inferences
- The hybrid pattern maps directly onto the developer's product: it already runs community-1 after the meeting, so a live pass only needs to be good enough to be useful during the meeting, and the existing batch pass remains the record. The vendors' own framing supports telling users that live labels are provisional.
- AssemblyAI shipping and then removing its end-of-stream revision within about 18 days, in favour of a better live model, is a caution that the revision step has product cost (clients must rewrite already-shown labels). For a local app that re-renders the transcript after the meeting anyway, that cost is much lower than for an API consumed by live agents.
- Enrolled voiceprints turn the hardest streaming problem (open-set clustering with an unknown number of speakers) into closed-set matching against a known list, which removes label switching for enrolled people and gives real names live. The published short-window numbers suggest about 2 to 3 s of single-speaker speech is the practical minimum for reliable matching on clean audio, with 1 s being markedly worse. This fits the Teams scenario (clean track, recurring colleagues) better than the board-room scenario.
- VoxCeleb EERs are for clean, mostly close-microphone, single-speaker clips. Far-field, reverberant, overlapped board-room audio will be worse by an amount no source here quantifies, so the board-room case should be measured on the developer's own recordings before relying on live identification there.
- A voiceprint approach also needs an unknown-speaker path (a rejection threshold and a fallback to anonymous labels), which reintroduces a small version of the online-clustering problem for guests.
- Voiceprints can be harvested from the developer's own offline pass (community-1 clusters from earlier meetings), so enrolment need not be a separate user step. This is a design inference; no product describing exactly this was found.

### Gaps
- No open-source project was found that documents a complete "live provisional labels, then offline replacement" workflow end to end; the documented examples are cloud APIs. WhisperLiveKit's README does not describe provisional or corrected labels.
- No published accuracy was found for enrolled-speaker identification on 1 to 3 s windows of far-field or conferencing audio, or for closed-set identification among about five enrolled speakers (the verification EERs above are pairwise, not N-way identification rates).
- The 1 s and 2 s EER figures from the 2020 study come from a search summary only, and both short-window sources are older than 18 months; no 2025 to 2026 short-window verification benchmark was opened.
- The NVIDIA and Mistral hybrid recommendations are from search summaries only and were not verified on the pages.
- Why AssemblyAI removed SpeakerRevision is not stated beyond the recommendation of its newer realtime model.
