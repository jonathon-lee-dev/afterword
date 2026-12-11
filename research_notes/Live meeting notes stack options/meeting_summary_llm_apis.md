# LLM APIs for turning a meeting transcript into meeting notes (state of the world: 9 December 2026)

All prices are USD per million tokens (MTok), list price, read from the cited page on 9 December 2026 unless stated. Labels used throughout: **VP** = vendor-published, **IM** = independently measured (third party), **EST** = this researcher's own estimate or arithmetic from cited inputs. "Search snippet" means the figure came from a search-result extract of the named page rather than a full read of the page, so treat it as lower confidence.

Caveat on the model line-up: it changed a lot during 2026. The names below (Claude 5.x, GPT-6.x "Astra/Sol/Terra/Luna", Gemini 4 "Carbon/Neon/Hydrogen") are what the official pages showed on the day; none are from memory.

## 1. Transcript size: how many tokens is a one-hour and a two-hour speaker-labelled transcript?

### Takeaway
Plan on roughly 12,000 to 21,000 tokens per meeting hour on OpenAI/Gemini-style tokenisers and roughly 16,000 to 27,000 tokens per hour on current Claude models (their tokeniser produces about 30% more tokens for the same text). A two-hour meeting is therefore about 24,000 to 54,000 tokens, which fits every candidate model's context window many times over; no chunking is needed.

### Cited Findings
- Claude: "1M tokens is roughly 555k words ... on the current tokenizer (introduced with Claude Opus 4.7); models before it fit about 750k words in 1M tokens" (VP). That is about 1.80 tokens per word on current Claude models (Haiku 5.5, Sonnet 5.5, Opus 5.5, Fable 5.2) and about 1.33 tokens per word on older ones. — [Anthropic models overview](https://platform.claude.com/docs/en/about-claude/models/overview)
- Claude: "Claude 4.7 and later models ... use a newer tokenizer ... This tokenizer produces approximately 30% more tokens for the same text"; Claude Sonnet 4.6 and earlier (which includes Haiku 4.5) use the previous tokeniser (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Gemini: "a token is equivalent to about 4 characters. 100 tokens is equal to about 60-80 English words" (VP), i.e. 1.25 to 1.67 tokens per word. — [Gemini API token docs](https://aistudio.google.com/docs/tokens)
- OpenAI rule of thumb: one token is about 0.75 English words, i.e. about 1.33 tokens per word (secondary source quoting the vendor rule; search snippet). — [Tactiq explainer](https://tactiq.io/learn/token_limit_chatgpt_3_5_and_chatgpt_4)
- Published planning figures for a one-hour meeting transcript vary widely: one cost blog uses 10,000 input tokens and 2,000 output tokens per one-hour meeting (search snippet; does not say whether labels/timestamps are included) — [AI Cost Check](https://aicostcheck.com/blog/ai-meeting-notes-costs-2026); a token-compression vendor blog puts a 60-minute transcript at 30,000 to 50,000 tokens (VP, a vendor with an interest in large numbers; search snippet) — [The Token Company](https://thetokencompany.com/blog/coqa)
- Claude Haiku 5.5 pricing steps up five-fold for any request whose prompt exceeds 100,000 tokens (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Anthropic's own guidance: count tokens with the model's token-counting endpoint rather than estimating (VP). — [Anthropic pricing FAQ](https://platform.claude.com/docs/en/about-claude/pricing)

### Inferences
- EST word counts at the brief's 130 to 170 words per minute of speech: 7,800 to 10,200 words per hour; 15,600 to 20,400 words per two hours. Real meetings have pauses, so these are upper-leaning.
- EST label overhead: a turn prefix such as `[00:12:34] Speaker 3:` is about 8 to 12 tokens. At 150 turns per hour (speaker-turn granularity) that is about 1,500 tokens; at 500 to 700 short segments per hour (Whisper-style segment granularity) it is 5,000 to 8,000 tokens. Emitting one timestamp per speaker turn rather than per ASR segment is the cheapest single way to shrink the prompt.
- EST totals used for the cost arithmetic in section 3:

| Scenario | OpenAI/Gemini/other tokenisers | Claude 4.7+ tokeniser |
|---|---|---|
| 1-hour, low (130 wpm, turn-level labels) | ~12,000 | ~16,000 |
| 1-hour, high (170 wpm, segment-level timestamps) | ~21,000 | ~27,000 |
| 2-hour, low | ~24,000 | ~32,000 |
| 2-hour, high | ~42,000 | ~54,000 |

- Even a four-hour meeting at the high estimate (about 108,000 Claude tokens) would only just cross Haiku 5.5's 100,000-token price step; normal 30 to 120 minute meetings never reach it.

### Gaps
- No primary, measured token count for a real diarised, timestamped one-hour transcript was found; the published figures (10k vs 30k to 50k) disagree by 3 to 5 times. The app should run its own transcripts through each provider's token counter before finalising cost numbers.
- An INLG 2026 paper and an AssemblyAI token-counting guide surfaced in search but were not read.

## 2. Current models and list prices (official pricing pages, read 9 December 2026)

### Takeaway
The cheapest capable tier from all three majors now costs about $0.10 per MTok in and $0.40 to $0.50 out (Claude Haiku 5.5, GPT-6 Luna, Gemini 2.5 Flash-Lite), and the mid tier sits at $1 to $2 in and $5 to $10 out (GPT-6.1 Terra, Claude Sonnet 5.5, GPT-6.2 Sol, Gemini 4 Hydrogen). All current flagship-family models have 1M-token context windows, so context is not a constraint for this task.

### Cited Findings

**Anthropic Claude** (all VP) — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing), [models overview](https://platform.claude.com/docs/en/about-claude/models/overview)

The brief's line-up is confirmed: the current family is Claude Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5.

| Model (API ID) | Input | Output | 5-min cache write | 1-h cache write | Cache read | Batch in / out | Context | Max output |
|---|---|---|---|---|---|---|---|---|
| Fable 5.2 (`claude-fable-5-2`) | $8 | $40 | $10 | $16 | $0.20 | $4 / $20 | 1M | 128K |
| Opus 5.5 (`claude-opus-5-5`) | $4 | $20 | $5 | $8 | $0.20 | $2 / $10 | 1M | 128K |
| Sonnet 5.5 (`claude-sonnet-5-5`) | $2 | $10 | $2.50 | $4 | $0.10 | $1 / $5 | 1M | 128K |
| Haiku 5.5 (`claude-haiku-5-5`), prompts up to 100K tokens | $0.10 | $0.50 | $0.125 | $0.20 | $0.01 | $0.05 / $0.25 | 1M | 128K |
| Haiku 5.5, prompts over 100K tokens | $0.50 | $2.50 | $0.625 | $1 | $0.05 | $0.25 / $1.25 | 1M | 128K |
| Haiku 4.5 (previous generation, older tokeniser) | $1 | $5 | $1.25 | $2 | $0.10 | $0.50 / $2.50 | 200K | 64K |

- Anthropic describes Haiku 5.5 as "for high-volume, latency-sensitive tasks such as classification, extraction, and routing" (comparative latency "Fastest") and Sonnet 5.5 as "the best combination of speed and intelligence" ("Fast"); thinking is adaptive on both, default effort `medium` on Haiku 5.5 and `high` on Sonnet 5.5 (VP). — [models overview](https://platform.claude.com/docs/en/about-claude/models/overview)
- The Claude API has no free tier; minimum credit purchase is $5 (VP). Batch and caching discounts stack (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)

**OpenAI** (all VP; short-context rates for requests up to 272K input tokens) — [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

| Model | Input | Cached input | Output | Batch in / out |
|---|---|---|---|---|
| gpt-6.2-astra | $8.00 | $0.40 | $40.00 | $4.00 / $20.00 |
| gpt-6.2-sol | $2.00 | $0.10 | $10.00 | $1.00 / $5.00 |
| gpt-6.1-sol | $2.00 | $0.10 | $10.00 | $1.00 / $5.00 |
| gpt-6.1-terra | $1.00 | $0.05 | $5.00 | $0.50 / $2.50 |
| gpt-6-luna | $0.10 | $0.01 | $0.50 | $0.05 / $0.25 |
| gpt-5.6-luna | $0.20 | $0.02 | $1.20 | $0.10 / $0.60 |
| gpt-5.4-mini | $0.75 | $0.075 | $4.50 | $0.375 / $2.25 |
| gpt-5.4-nano | $0.20 | $0.02 | $1.25 | $0.10 / $0.625 |
| gpt-5-mini | $0.25 | $0.025 | $2.00 | $0.125 / $1.00 |
| gpt-5-nano | $0.05 | $0.005 | $0.40 | $0.025 / $0.20 |

- The pricing page does not label the GPT-6 variants as mini/nano; by price, Luna is the nano-class tier, Terra the mini-class tier, Sol the mainstream tier and Astra the flagship (EST classification). Context windows of 1M tokens for GPT-6 Luna and GPT-6.1 Terra are as listed by Artificial Analysis (IM listing of vendor spec). — [Artificial Analysis: GPT-6.1 Terra](https://artificialanalysis.ai/models/gpt-6-1-terra), [Haiku 5.5 vs GPT-6 Luna](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-high-vs-gpt-6-luna-high)
- Data-residency endpoints: "charged a 10% uplift for models released on or after March 5, 2026" (VP). Priority ("Fast") tier costs 2x; Flex is being wound down (VP). — [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

**Google Gemini** (all VP; standard paid tier) — [Gemini API pricing](https://aistudio.google.com/docs/pricing)

| Model | Input | Output (incl. thinking) | Cached | Batch in / out | Free tier |
|---|---|---|---|---|---|
| Gemini 4 Carbon (most capable) | $4.00 | $20.00 | $0.20 | $2.00 / $10.00 | No |
| Gemini 4 Neon (balanced) | $3.00 | $15.00 | $0.15 | $1.50 / $7.50 | No |
| Gemini 4 Hydrogen (everyday) | $1.50 | $7.50 | $0.075 | $0.75 / $3.75 | Yes |
| Gemini 3.8 Flash | $0.75 until 31 Dec 2026; $1.50 from 1 Jan 2027 | $3.75 until 31 Dec 2026; $7.50 from 1 Jan 2027 | $0.075 then $0.15 | $0.375 / $1.875 (until 31 Dec 2026) | Yes |
| Gemini 3.5 Flash-Lite | $0.30 | $2.50 | $0.03 | $0.15 / $1.25 | Yes |
| Gemini 3.1 Flash-Lite | $0.25 | $1.50 | $0.025 | $0.125 / $0.75 | Yes |
| Gemini 2.5 Flash-Lite | $0.10 | $0.40 | $0.01 | $0.05 / $0.20 | Yes |

- Free tier: prompts and responses ARE used to improve Google's products; on the paid tier they are not (VP). The free tier is therefore unsuitable for board content. — [Gemini API pricing](https://aistudio.google.com/docs/pricing)
- Gemini 3.8 Flash doubles in price on 1 January 2027 (VP); any recommendation of it should use the 2027 price. — [Gemini API pricing](https://aistudio.google.com/docs/pricing)
- Gemini 3.5 Flash-Lite context window is 1M tokens (IM listing). — [Artificial Analysis: Gemini 3.5 Flash-Lite](https://artificialanalysis.ai/models/gemini-3-5-flash-lite)

**Lower-cost providers** (all VP)

| Provider / model | Input | Output | Context | Notes | Source |
|---|---|---|---|---|---|
| Mistral Small 4 (`mistral-small-latest`) | $0.15 | $0.60 | 256K | Batch "reduces the price by 50%" | [Mistral Small 4 model page](https://docs.mistral.ai/models/mistral-small-4-0-26-03), [Mistral pricing](https://mistral.ai/pricing) |
| Mistral Large 4 | $0.50 | $1.50 | 1M (per Artificial Analysis) | | [Mistral pricing](https://mistral.ai/pricing), [AA leaderboard](https://artificialanalysis.ai/leaderboards/models) |
| DeepSeek V4.1 Flash (`deepseek-flash`) | $0.15 off-peak / $0.30 peak (cache miss) | $0.60 off-peak / $1.20 peak | 1M, max output 384K | Peak = 01:00–04:00 and 06:00–10:00 UTC weekdays; China-based provider | [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing) |
| DeepSeek V4 Pro | $0.66 / $1.32 | $1.98 / $3.96 | 1M | | [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing) |
| xAI Grok 4.3 | $1.25 (cached $0.20) | $2.50 | 1M | Prices double for prompts of 200K+ tokens | [xAI models](https://docs.grok.com/docs/models) |
| xAI Grok 4.7 | $2.00 (cached $0.50) | $6.00 | 500K | | [xAI models](https://docs.grok.com/docs/models) |
| Groq `openai/gpt-oss-120b` | $0.33 | $0.71 | 131,072 (max output 65,536) | Vendor-stated speed 500 tokens/s | [Groq models](https://console.groq.com/docs/models) |
| Groq `openai/gpt-oss-20b` | $0.17 | $0.36 | 131,072 | Vendor-stated 1,000 tokens/s | [Groq models](https://console.groq.com/docs/models) |
| Groq Llama 3.3 70B / 3.1 8B | "ContactSales" (enterprise tier) | | 131,072 | No published per-token price any more | [Groq models](https://console.groq.com/docs/models) |
| Cerebras `gpt-oss-120b` | not shown on page | | 131K paid / 65K free | Vendor-stated ~3,000 tokens/s | [Cerebras models](https://inference-docs.cerebras.ai/models/overview) |
| Cerebras `qwen-3.8-27b` | not shown on page | | 128K paid / 64K free | Vendor-stated ~1,850 tokens/s | [Cerebras models](https://inference-docs.cerebras.ai/models/overview) |
| Amazon Bedrock, Sydney region: gpt-oss-120b | $0.1545 | $0.6180 | | Open-weight model processed in ap-southeast-2 | [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |
| Amazon Bedrock, Sydney region: gpt-oss-20b | $0.0721 | $0.3090 | | | [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |

### Inferences
- Price is no longer a meaningful differentiator between the three majors at the small tier (all about $0.10 in); the choice should be driven by quality, data terms and Australian processing options.
- The open-weight hosted options (Groq, Cerebras, Bedrock gpt-oss) are no cheaper than Haiku 5.5 / GPT-6 Luna / Gemini 2.5 Flash-Lite and have 131K context, so their only advantages are raw speed (Groq/Cerebras) or in-Australia processing (Bedrock Sydney).

### Gaps
- Together, Fireworks and OpenRouter prices were not read. Cerebras per-token prices did not render on its pricing page. Mistral Medium 3.5 and Ministral prices and Mistral maximum-output limits were not shown on the pages read.
- Amazon Bedrock's own price table for Claude models did not load (page truncated), so Bedrock Claude prices are not confirmed beyond Anthropic's statement about a 10% regional premium (see section 6). Vertex AI prices were not read.
- OpenAI maximum output tokens for GPT-6 models were not read.

## 3. Cost arithmetic: per one-hour meeting, per two-hour meeting, and per year (260 hours)

### Takeaway
Every candidate is in "cents per meeting" territory. The small tier (Claude Haiku 5.5, GPT-6 Luna, Gemini 2.5 Flash-Lite, Mistral Small 4) costs roughly 0.2 to 0.7 US cents per one-hour meeting and about US$0.50 to $1.70 per year; the mid tier (Claude Sonnet 5.5, GPT-6.1 Terra, GPT-6.2 Sol, Gemini 4 Hydrogen) costs about 2 to 12 cents per meeting and US$5 to $32 per year. At these volumes the batch discount saves at most a few dollars a year and is not worth the delay.

### Cited Findings
- Inputs to the arithmetic are the list prices in section 2 (VP) and the token estimates in section 1 (EST).
- Batch APIs: Anthropic, 50% off input and output (VP) — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing); OpenAI batch prices are exactly half of standard (VP) — [OpenAI API pricing](https://developers.openai.com/api/docs/pricing); Gemini batch is half of standard (VP) — [Gemini API pricing](https://aistudio.google.com/docs/pricing); Mistral batch "reduces the price by 50%" (VP) — [Mistral pricing](https://mistral.ai/pricing); Bedrock batch is "at a 50% lower price compared to on-demand" (VP) — [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
- Anthropic batch latency: "most batches completing within 1 hour"; results are available when all requests finish or after 24 hours, whichever is first; results are retained 29 days (VP; search snippet of the docs page). — [Anthropic batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)
- Anthropic batch processing is NOT eligible for zero data retention ("29-day retention; async storage required") (VP). — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- On Gemini, output price "includes thinking" tokens (VP) — [Gemini API pricing](https://aistudio.google.com/docs/pricing). On Claude, thinking "happens and is billed" as output regardless of whether it is displayed (VP, Anthropic API reference material).

### Inferences
Assumptions (EST): **Low case** = low transcript estimate + 1,000-token prompt, 1,500 billed output tokens (1-hour) or 2,000 (2-hour). **High case** = high transcript estimate + 1,500-token prompt, 5,000 billed output tokens (1-hour: 2,000 tokens of notes plus about 3,000 reasoning/thinking tokens) or 6,000 (2-hour). Claude 4.7+ models use the Claude-tokeniser counts from section 1 with input and output scaled about 1.3x. Year = 260 one-hour meetings (260 hours). All figures EST from VP prices.

| Model | 1-hour low | 1-hour high | 2-hour low | 2-hour high | Year low | Year high | Year high with 50% batch |
|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | $0.0027 | $0.0062 | $0.0046 | $0.0095 | $0.71 | $1.60 | $0.80 |
| Claude Sonnet 5.5 | $0.055 | $0.123 | $0.093 | $0.190 | $14.20 | $31.98 | $15.99 |
| Claude Opus 5.5 | $0.109 | $0.246 | $0.185 | $0.380 | $28.39 | $63.96 | $31.98 |
| Claude Fable 5.2 | $0.218 | $0.492 | $0.370 | $0.760 | $56.78 | $127.92 | $63.96 |
| GPT-6 Luna | $0.0021 | $0.0047 | $0.0035 | $0.0073 | $0.53 | $1.23 | $0.62 |
| GPT-6 Luna via Australian residency endpoint (+10%) | $0.0023 | $0.0052 | $0.0039 | $0.0081 | $0.59 | $1.36 | $0.68 |
| GPT-6.1 Terra | $0.021 | $0.048 | $0.035 | $0.074 | $5.33 | $12.35 | $6.17 |
| GPT-6.2 Sol | $0.041 | $0.095 | $0.070 | $0.147 | $10.66 | $24.70 | $12.35 |
| GPT-5 mini | $0.0063 | $0.0156 | $0.0103 | $0.0229 | $1.62 | $4.06 | $2.03 |
| Gemini 2.5 Flash-Lite | $0.0019 | $0.0043 | $0.0033 | $0.0067 | $0.49 | $1.10 | $0.55 |
| Gemini 3.5 Flash-Lite | $0.0076 | $0.0192 | $0.0125 | $0.0280 | $1.99 | $5.00 | $2.50 |
| Gemini 3.8 Flash (price from 1 Jan 2027) | $0.031 | $0.071 | $0.053 | $0.110 | $8.00 | $18.52 | $9.26 |
| Gemini 4 Hydrogen | $0.031 | $0.071 | $0.053 | $0.110 | $8.00 | $18.52 | $9.26 |
| Gemini 4 Carbon | $0.082 | $0.190 | $0.140 | $0.294 | $21.32 | $49.40 | $24.70 |
| Mistral Small 4 | $0.0029 | $0.0064 | $0.0050 | $0.0101 | $0.74 | $1.66 | $0.83 |
| Mistral Large 4 | $0.0088 | $0.0187 | $0.0155 | $0.0307 | $2.28 | $4.88 | $2.44 |
| DeepSeek V4.1 Flash (peak) | $0.0057 | $0.0127 | $0.0099 | $0.0203 | $1.48 | $3.31 | $1.66 |
| Grok 4.3 | $0.020 | $0.041 | $0.036 | $0.069 | $5.20 | $10.56 | $5.28 |
| Groq gpt-oss-120b | $0.0054 | $0.0110 | $0.0097 | $0.0186 | $1.39 | $2.85 | $1.43 |
| Bedrock Sydney gpt-oss-120b | $0.0029 | $0.0066 | $0.0051 | $0.0104 | $0.76 | $1.71 | $0.85 |

- Even the most expensive sensible choice (Claude Opus 5.5 or Gemini 4 Carbon) is under 40 US cents for a two-hour meeting and under US$65 a year. Only Fable 5.2 approaches a dollar per long meeting, and it also carries a mandatory 30-day retention requirement (section 6), so it is a poor fit.
- Batch is not acceptable for "notes reasonably fast": the service level is "most within 1 hour, up to 24 hours" versus 10 to 40 seconds for a streamed synchronous call (section 4). The absolute saving is at most about US$16 a year on Sonnet 5.5 and under US$1 a year on Haiku 5.5. Batch would also take Anthropic usage outside zero-data-retention eligibility. Batch could be a tidy fit only for the offline catch-up queue, and even there the saving is trivial.
- Running two passes (for example a cheap extraction pass plus a mid-tier verification pass, or regenerating notes with a different template) roughly doubles these numbers and still stays in cents.

### Gaps
- Real billed output including thinking tokens was not measured; the 3,000-token reasoning allowance in the high case is an assumption. Effort settings change it materially.

## 4. Latency: time to produce about 1,500 output tokens from a 15,000 to 40,000-token input

### Takeaway
At low or medium reasoning effort, the small and mid-tier models from Anthropic and OpenAI should return complete notes in roughly 10 to 30 seconds, with the first visible text after 2 to 10 seconds; high or maximum reasoning effort pushes first-token delay to 20 seconds or several minutes and should be avoided for this task. Streaming makes the wait feel short because text appears as soon as thinking ends.

### Cited Findings
All figures below are IM by Artificial Analysis on each vendor's own API, averaged over the previous 5 days with runs every 6 hours; the pages read did not state the input prompt length (one search snippet of the provider page says 10,000 input tokens). "TTFAT" = time to first answer token, which includes reasoning time.

| Model, effort | Output speed (tokens/s) | TTFAT (s) | AA mean end-to-end single-request time (s) | AA Intelligence Index | Source |
|---|---|---|---|---|---|
| Claude Haiku 5.5, low | 214 | 6.22 | 23.08 | 19 | [AA Haiku 5.5 vs Sonnet 5.5](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-medium-vs-claude-sonnet-5-5-high) |
| Claude Haiku 5.5, medium (default) | 214 | 9.87 | 29.12 | 25 | same |
| Claude Haiku 5.5, high | 225 | 19.40 | 44.22 | 30 | same |
| Claude Haiku 5.5, max | 257 | 181.96 | 317.58 | 37 | same |
| Claude Sonnet 5.5, low | 139 | 2.51 | 24.72 | 26 | same |
| Claude Sonnet 5.5, medium | 139 | 4.04 | 29.37 | 31 | same |
| Claude Sonnet 5.5, high (default) | 139 | 9.85 | 41.80 | 41 | same |
| Claude Sonnet 5.5, max | 140 | 260.86 | 486.46 | 55 | same |
| GPT-6 Luna, non-reasoning | 110 | 1.44 | 15.35 | 9 | [AA Haiku 5.5 vs GPT-6 Luna](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-high-vs-gpt-6-luna-high) |
| GPT-6 Luna, low | 125 | 1.87 | 14.51 | 10 | same |
| GPT-6 Luna, medium | 137 | 3.77 | 18.24 | 18 | same |
| GPT-6 Luna, high | 142 | 7.61 | 25.14 | 21 | same |
| GPT-6.1 Terra, non-reasoning | 62 | 2.61 | n/a | 30 | [AA GPT-6.1 Terra](https://artificialanalysis.ai/models/gpt-6-1-terra) |
| GPT-6.1 Terra, low | 61 | 3.29 | n/a | 29 | same |
| GPT-6.1 Terra, medium | 65 | 4.98 | n/a | 38 | same |
| GPT-6.1 Terra, high | 63 | 11.65 | n/a | 43 | same |
| Gemini 3.5 Flash-Lite (default minimal reasoning) | 339 | 5.05 | n/a | 12 | [AA Gemini 3.5 Flash-Lite](https://artificialanalysis.ai/models/gemini-3-5-flash-lite) |

- Gemini 3.8 Flash (medium): about 125 tokens/s; TTFAT reported as 24.3 s on one AA comparison page and 13.08 s on another (IM; search snippets only, pages dated at different times). — [AA search listing for Haiku 5.5 vs Gemini 3.8 Flash](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-high-vs-gemini-3-8-flash), [AA GPT-6.1 Terra vs Gemini 3.8 Flash](https://artificialanalysis.ai/models/comparisons/gpt-6-1-terra-xhigh-vs-gemini-3-8-flash-medium)
- Artificial Analysis snapshots for the same model vary between pages (Haiku 5.5 medium appears as 137, 158, 169 and 214 tokens/s, and TTFAT 9.9 to 14.7 s, on different pages) (IM). — [AA Haiku 5.5 providers page](https://artificialanalysis.ai/models/claude-haiku-5-5-medium/providers)
- Vendor-stated speeds for hosted open-weight models: Groq gpt-oss-120b 500 tokens/s, gpt-oss-20b 1,000 tokens/s (VP) — [Groq models](https://console.groq.com/docs/models); Cerebras gpt-oss-120b about 3,000 tokens/s, Qwen 3.8 27B about 1,850 tokens/s (VP) — [Cerebras models](https://inference-docs.cerebras.ai/models/overview)
- Anthropic fast mode (up to 2.5x output speed at 2x price) exists only for Fable 5.2 and Opus 5.5/5, not for Sonnet or Haiku (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)

### Inferences
EST time to complete 1,500 output tokens = TTFAT + 1,500 / output speed (ignores extra prompt-processing time for 40K-token inputs, which is likely to add a second or more):

| Model, effort | First visible text | All 1,500 tokens done |
|---|---|---|
| Claude Haiku 5.5, low | ~6 s | ~13 s |
| Claude Haiku 5.5, medium | ~10 s | ~17 s |
| Claude Sonnet 5.5, low | ~3 s | ~13 s |
| Claude Sonnet 5.5, medium | ~4 s | ~15 s |
| Claude Sonnet 5.5, high | ~10 s | ~21 s |
| GPT-6 Luna, low/medium | ~2 to 4 s | ~14 to 15 s |
| GPT-6.1 Terra, low/medium | ~3 to 5 s | ~28 s |
| Gemini 3.5 Flash-Lite | ~5 s | ~10 s |
| Gemini 3.8 Flash, medium | ~13 to 24 s | ~25 to 36 s |
| Groq gpt-oss-120b | not measured | ~3 s of generation plus queue/first-token time |

- "Notes within about 30 seconds of the meeting ending" is achievable with any small or mid-tier model at low/medium effort. That matches the best commercial claims (Fathom: under 30 seconds; see section 10).
- Reasoning effort is the dominant latency lever, far more than model choice: the same model ranges from 6 s to 180 s to first token. The app should pin effort explicitly (low or medium) rather than accept defaults.

### Gaps
- No independent measurement at 15K to 40K input tokens specifically. Artificial Analysis does not state the prompt length on the pages read.
- No independent speed data found for Mistral Small 4, DeepSeek V4.1 Flash or Grok 4.3 on single requests, or for Bedrock/Vertex/Azure-hosted variants (cloud-hosted versions are often slower than first-party APIs).

## 5. Quality: is a small cheap model good enough, and how to reduce invented action items?

### Takeaway
The evidence found supports small models for faithful summarising but shows that action items with correct owners are the weak point for every model: in the one 2026 benchmark that scores it, assignee accuracy was only about 0.49 to 0.69 even with a frontier-class summariser, and it improved far more from giving the system names and context than from anything else. A mid-tier model is a defensible default for owner attribution, but no head-to-head small-versus-mid evaluation on real meeting action items was found, so this should be tested on the organisation's own transcripts.

### Cited Findings
- Vectara hallucination leaderboard (IM; updated 30 November 2026; task = summarise a document using only its facts; over 7,700 articles of roughly 50 to 24K words; judged by Vectara's HHEM-2.3 model; temperature 0). Hallucination rates: GPT-5.4 nano 3.1%, Gemini 2.5 Flash-Lite 3.3%, Phi-4 3.7%, Llama 3.3 70B 4.1%, DeepSeek V4.1 Flash 4.2%, Gemma 3 12B 4.4%, Qwen3-8B 4.8%, GPT-6 Sol 6.5%, GPT-6 Astra 8.7%, GPT-5.5 9.3%, Claude Haiku 4.5 9.8%, Claude Opus 5.5 9.9%, GPT-5 nano 10.5%, Claude Sonnet 4.6 10.6%, Gemini 4 Argon 12.1%, GPT-5 mini 12.9%, gpt-oss-120b 14.2%, Mistral Large 3 14.5%, Phi-4-mini 23.5%. Claude Haiku 5.5, Claude Sonnet 5.5, GPT-6 Luna, GPT-6.1 Terra, GPT-6.2 Sol, Gemini 3.8 Flash, Gemini 3.5 Flash-Lite and Gemini 4 Hydrogen are not listed yet. — [Vectara hallucination leaderboard](https://github.com/vectara/hallucination-leaderboard)
- On that leaderboard, small non-reasoning models often score better than large reasoning models (for example Gemini 2.5 Flash-Lite 3.3% versus Claude Opus 5.5 9.9%) (IM). — [Vectara hallucination leaderboard](https://github.com/vectara/hallucination-leaderboard)
- Artificial Analysis general-capability index (IM; not summarisation-specific): Claude Sonnet 5.5 scores 26/31/41 at low/medium/high effort; Claude Haiku 5.5 19/25/30; GPT-6.1 Terra 29/38/43; GPT-6 Luna 10/18/21; Gemini 3.5 Flash-Lite 12. AA-Omniscience non-hallucination rate (knowledge questions, not summarisation): Gemini 3.5 Flash-Lite 73.29%, Claude Haiku 5.5 65.77%, GPT-6.1 Terra (max) 65.50%. — [AA Haiku 5.5 vs Sonnet 5.5](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-medium-vs-claude-sonnet-5-5-high), [AA GPT-6.1 Terra](https://artificialanalysis.ai/models/gpt-6-1-terra), [AA Gemini 3.5 Flash-Lite](https://artificialanalysis.ai/models/gemini-3-5-flash-lite), [AA Haiku 5.5 low](https://artificialanalysis.ai/models/claude-haiku-5-5-low)
- OSynth benchmark (arXiv 2610.29319, 2026; synthetic English corpus, 2,126 meetings, 570 hours; evaluation on 238 held-out meetings) (IM, academic). Action-item assignee accuracy for an OpenAI pipeline (gpt-4o-transcribe-diarize + gpt-5.5 summaries): 0.485 with audio only, 0.504 with the system's own prior-meeting outputs, 0.690 when given workspace context (voice enrolments, name lists, slides, emails). A Gemini pipeline (gemini-3-flash): 0.069, 0.071, 0.630 (exact-match scoring, so not comparable across the two). Faithfulness judged 3.10 rising to 3.40 out of 5 (OpenAI stack); coherence 4.60 to 4.91. The paper shows an example where the assignee is an invented name until workspace context is supplied; residual transcription errors concentrate in named entities, numbers/dates and technical terms and propagate into action items. — [OSynth, arXiv 2610.29319](https://arxiv.org/html/2610.29319)
- OmniCSEval (arXiv 2606.15974, June 2026): 1,800 conversations across six scenarios, context lengths 128 to 32K tokens, 28 LLMs in four groups by reasoning capability and scale, scored on completeness, conciseness and faithfulness; the abstract says it gives "guidance for system selection in real-world deployments" and covers "efficient small models" (IM, academic; only the abstract could be read). — [OmniCSEval abstract](https://arxiv.org/abs/2606.15974)
- AWS vendor test on 30 QMSum meetings: Nova Premier faithfulness 0.83 (4.94 s), Nova Pro 0.80 (2.03 s) for action-item extraction, i.e. the larger model was only marginally more faithful (VP; search snippet, page body would not load). — [AWS blog: meeting summarization and action item extraction with Amazon Nova](https://aws.amazon.com/blogs/machine-learning/meeting-summarization-and-action-item-extraction-with-amazon-nova)
- A review of the CHiME-7/8 challenges notes that diarisation output "usually contains errors", that LLM summarisation "can sometimes compensate for imperfect input", and that the dependence of summary quality on correct speaker attribution is still to be quantified (IM, academic; search snippet). — [CHiME-7/8 review, arXiv 2507.18161](https://arxiv.org/pdf/2507.18161)
- Related work uses an LLM to repair speaker labels (DiarizationLM) and to flag likely attribution errors for a human to correct during the meeting (academic; search snippets, not read in full). — [DiarizationLM, arXiv 2401.03506](https://arxiv.org/pdf/2401.03506), [Interactive in-meeting speaker correction, arXiv 2509.18377](https://arxiv.org/pdf/2509.18377)
- Anthropic's published anti-hallucination techniques (VP): allow the model to say it does not know; "For tasks involving long documents (>20k tokens), ask Claude to extract word-for-word quotes first before performing its task"; have it cite a supporting quote for each claim and "If it can't find a quote, it must retract the claim"; restrict it to the provided documents; run the prompt several times and compare ("Inconsistencies across outputs could indicate hallucinations"). The page warns these reduce but do not eliminate hallucination. — [Anthropic: reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)
- Structured outputs with a JSON schema are available on all three majors: Anthropic (`output_config.format`, schema cached up to 24 hours, ZDR-eligible "qualified") — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention); OpenAI (`json_schema` with `strict: true`, Pydantic via `client.responses.parse`) — [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs); Gemini (JSON schema in `response_format`, Pydantic, works with streaming) — [Gemini structured output](https://aistudio.google.com/docs/structured-output)
- Dialpad research found that asking for several outputs (summary, action items, and so on) in one prompt over the same transcript can "significantly optimize the inference costs in meeting summarization" (academic; search snippet). — [Query-OPT, arXiv 2403.00067](https://arxiv.org/pdf/2403.00067)

### Inferences
- Faithful gist summarising is within reach of the cheapest tier: several small models sit at 3 to 5% on Vectara, below most frontier reasoning models. The Vectara task (short-to-medium articles, 20% length cap) is not a multi-speaker meeting, so it supports "small models do not invent more facts" rather than "small models attribute owners correctly".
- Owner attribution is limited mostly by inputs, not model size: OSynth's jump from about 0.5 to about 0.7 came from supplying names and enrolments. For this app that means passing the attendee list and the speaker-name mapping (from voiceprints) in the prompt, and telling the model to assign an owner only when the transcript shows a named person accepting or being given the task, otherwise "unassigned".
- Practical grounding design that follows from the cited techniques: require each decision and action item to carry a transcript timestamp and a short verbatim quote; validate in code that the quote actually occurs in the transcript near that timestamp and that the owner is in the attendee list; drop or flag items that fail. This is cheap (no second model call) and directly targets invented action items and invented names. A JSON schema makes that validation mechanical.
- Given the cost table, the price of choosing mid-tier over small is about US$10 to $30 a year. A defensible position for board-meeting content is: mid-tier default (Claude Sonnet 5.5 or GPT-6.1 Terra at low/medium effort), small tier (Claude Haiku 5.5 / GPT-6 Luna / Gemini 2.5 Flash-Lite) as the economy option, pending an in-house check on 10 to 20 real transcripts.
- Per Anthropic's API reference material, Claude's native citations feature cannot be combined with schema-constrained structured output in the same request, so "quote + timestamp fields inside the JSON schema, verified in code" is the simpler route than native citations.

### Gaps
- No 2025–2026 evaluation was found that compares the current small and mid-tier models head-to-head on real-meeting action items with owners (QMSum, AMI, ICSI, MeetingBank results for these exact models were not found). The OmniCSEval per-model results could not be extracted (PDF text unreadable); the report writer should treat "mid-tier is better for owners" as a reasoned judgement, not a measured fact.
- No study was found that quantifies how diarisation error rate translates into wrong action-item owners; OSynth's ablation (Appendix D) was beyond the portion of the paper retrieved.
- No measured evidence was found for how much quote-grounding or timestamp citation reduces invented action items specifically; the techniques are vendor guidance.

## 6. Data terms and location (retention, zero data retention, training use, Australian processing)

### Takeaway
None of the three majors trains on paid API data by default, and all keep API content for about 30 days unless a zero-retention arrangement is agreed. Anthropic's own API has no Australian processing option (only "global" or "us"); in-Australia inference is available today through OpenAI's Australian residency endpoint (GPT-6 Luna only, +10%, sales approval), Amazon Bedrock's Australian profile for Claude (Sydney and Melbourne, about +10%), Google Vertex AI in Sydney (Gemini 3.5 Flash and 2.5 Flash) and Azure regional deployments in Australia East (GPT-5.6 Sol, GPT-4.1 mini, GPT-4o).

### Cited Findings

**Anthropic (first-party Claude API)**
- Default retention: "we automatically delete inputs and outputs on our backend within 30 days of receipt or generation"; content flagged for usage-policy violations may be kept up to 2 years (VP). — [Anthropic privacy centre: commercial data retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
- Training: "Retained data is never used for model training without your express permission" (VP). — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- Zero data retention (ZDR): available by request through sales, per organisation; under it prompts and responses are not stored at rest after the response is returned; flagged content can still be retained up to 2 years (VP). The Messages API, prompt caching and structured outputs are ZDR-eligible; the Batch API (29-day retention) and Files API are not (VP). — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- Claude Fable 5.2 (and the other Fable/Mythos models) "require 30-day data retention" and are not available under ZDR unless expressly authorised (VP). Opus 5.5, Sonnet 5.5 and Haiku 5.5 are not on that list. — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- Data residency: inference geography options are only `"global"` (default, "may run in any available geography") and `"us"` (1.1x price); workspace (storage) geography: "Currently, `"us"` is the only available workspace geo" (VP). There is no Australian or Asia-Pacific option on the first-party API. — [Anthropic data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)

**Claude on Amazon Bedrock**
- Claude in Amazon Bedrock is listed in Asia Pacific (Sydney) `ap-southeast-2` with endpoint types "Global, AU" and Asia Pacific (Melbourne) `ap-southeast-4` with "Global, AU, In-region only"; an AU inference profile routes across regions within the geography; "Regional endpoints carry a 10 percent pricing premium over global endpoints" (VP). — [Anthropic: Claude in Amazon Bedrock](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)
- AWS documents that the Australian (`au.`) profiles route only between Sydney and Melbourne, and lists them for Claude Opus 4.6, Sonnet 4.6, Sonnet 4.5 and Haiku 4.5 (VP; search snippets). AWS advises verifying destination regions with `GetInferenceProfile` and not relying on the prefix alone (VP). — [AWS blog: cross-Region inference in Japan and Australia](https://aws.amazon.com/blogs/machine-learning/introducing-amazon-bedrock-cross-region-inference-for-claude-sonnet-4-5-and-haiku-4-5-in-japan-and-australia), [AWS inference profile docs](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html)
- On Bedrock, AWS (not Anthropic) is the data processor; "Anthropic personnel have no access to the inference infrastructure"; model providers "don't have access to Amazon Bedrock logs or to customer prompts and completions" (VP). — [Anthropic: Claude in Amazon Bedrock](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock), [AWS Bedrock data protection](https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html)
- Bedrock's Messages endpoint supports prompt caching, structured outputs and citations but not Anthropic's Message Batches API (VP). Authentication is via AWS IAM roles or Bedrock bearer tokens; long-term bearer tokens are "Recommended by AWS only for exploration" (VP). — [Anthropic: Claude in Amazon Bedrock](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)

**OpenAI**
- API data is "not used to train or improve OpenAI models" unless the customer opts in; abuse-monitoring logs are "retained for up to 30 days"; Zero Data Retention and Modified Abuse Monitoring exist but are "subject to prior approval by OpenAI" (VP). — [OpenAI: your data](https://developers.openai.com/api/docs/guides/your-data)
- Data residency: Australia is a listed region (`au.api.openai.com`) with both regional storage and regional processing; in Australia, regional processing covers only `/v1/chat/completions` and `/v1/responses` and only the model `gpt-6-luna`; hosted tools are unavailable; only standard pay-as-you-go is supported; the project must be created in the region and the region cannot be changed; organisations must "Contact sales ... to become eligible"; system data (account, usage, billing metadata) may be processed outside the region; 10% price uplift (VP). — [OpenAI data residency](https://developers.openai.com/api/docs/guides/data-residency), [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

**Azure (Microsoft Foundry) OpenAI models**
- Prompts and completions "are NOT available to OpenAI", "are NOT used to train any generative AI foundation models without your permission"; data at rest stays in the customer's chosen Azure geography; abuse-monitoring storage can be switched off only for approved customers, and "Modified Abuse Monitoring will no longer be available" for models released on or after 1 November 2026 from a future date (VP; change dated 17 November 2026). — [Microsoft Foundry data, privacy and security](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy)
- Deployment types: Global = processed in any Azure region; Data Zone = processed anywhere in the zone (US, EU, or Asia Pacific, meaning "any Asia Pacific nation"); Standard/Regional = processed in the deployment's region (VP). — [Foundry region availability](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability)
- Australia East availability (VP; page updated 19 October 2026 with later rows): Standard/Regional (processed in Australia): only `gpt-5.6-sol`, `gpt-4.1-mini` and `gpt-4o` among chat models. Data Zone Standard (Asia Pacific zone): `gpt-5.4-mini`, `gpt-5.6-sol`, `gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6.2-astra`, `gpt-6.2-sol`. Global Standard: the full GPT-6 family including `gpt-6-luna`. — [Foundry region availability](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability)
- Claude in Microsoft Foundry: the only geographic control is the US Data Zone deployment type; no Australian option (VP). — [Anthropic data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)

**Google**
- Gemini API paid tier: prompts and responses are not used to improve products; Google "logs prompts and responses for a limited period of time solely for detecting violations" (no number of days given); zero retention requires avoiding certain features, and "If your workload requires guaranteed zero data retention or enterprise data processing agreements, use Vertex AI"; on Gemini 4, implicitly cached prefixes "may be stored at rest ... for up to 12 hours" unless the project has an approved ZDR exception (VP). The page makes no data-location commitment for the Gemini API. — [Gemini API zero data retention](https://aistudio.google.com/docs/zdr)
- Vertex AI: "Data stored at rest in the customer selected location remains at rest in that location"; guaranteed ML processing in Sydney (`australia-southeast1`) is listed for Gemini 3.5 Flash and Gemini 2.5 Flash; no Claude models are listed for any Australian location (VP). — [Vertex AI data residency](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/learn/data-residency)

### Inferences
- Options ranked by strength of "stays in Australia" (EST judgement from the cited terms):
  1. Amazon Bedrock AU profile for Claude (inference confined to Sydney/Melbourne, AWS as processor, no Anthropic access) — strongest fit if current Claude 5.5 models are offered on the AU profile; about 10% dearer; needs an AWS account and IAM-based credentials, which is more set-up for a desktop app.
  2. OpenAI Australian residency endpoint with GPT-6 Luna (storage and inference in Australia, +10%) — simplest API, but requires a sales conversation and limits the app to the smallest GPT-6 model.
  3. Vertex AI Sydney with Gemini 3.5 Flash, or Azure Australia East regional with GPT-5.6 Sol — in-country processing but on older or dearer models.
  4. First-party Anthropic, OpenAI or Gemini APIs on default routing — best models and simplest keys, no-training terms, 30-day retention (or ZDR by agreement), but processing may occur outside Australia.
- For an organisation that needs "no training, short retention" rather than strict in-country processing, the first-party Anthropic API with a ZDR request, or default 30-day retention, is adequate and cheapest to integrate. If the board requires in-Australia processing, Bedrock (Claude) or OpenAI-AU (GPT-6 Luna) are the realistic routes.
- The extra cost of Australian residency is negligible in absolute terms: 10% of at most about US$32 a year.

### Gaps
- Not confirmed: whether Claude Haiku 5.5 / Sonnet 5.5 / Opus 5.5 are available on the Bedrock `au.` profile today. Anthropic's page lists Sydney and Melbourne with the AU endpoint type and says only that the global endpoint is available for those models; AWS model cards could not be read. This must be checked with `aws bedrock list-inference-profiles --region ap-southeast-2` before recommending it.
- Bedrock's own statements on prompt/completion storage and abuse-detection retention, and Bedrock Claude list prices, were not retrieved in full.
- Gemini API paid-tier abuse-log retention period is not stated on the page read (a "55 days" figure circulates but was not confirmed). Vertex AI pricing and ZDR procedure were not read.
- Whether OpenAI's Australian eligibility is realistically obtainable by a small organisation (versus enterprise contracts only) is unknown.
- Mistral, DeepSeek, xAI, Groq and Cerebras data terms were not researched; DeepSeek is China-hosted, which is likely unsuitable for board content.

## 7. Access models for a desktop app: keys, streaming, and features that help a configurable prompt

### Takeaway
All three majors support streaming, system prompts and JSON-schema structured outputs from their Python SDKs, so a user-editable prompt/template is straightforward on any of them. The main design choice is who holds the key: a per-user or organisation key entered in settings and stored in the OS keychain is the simplest and is what open-source meeting apps do; routes that need cloud IAM (Bedrock, Vertex, Azure) add set-up friction.

### Cited Findings
- Anthropic's Bedrock Messages endpoint "uses standard SSE streaming and the same request body shape as the Claude API"; the Python SDK has a dedicated `AnthropicBedrockMantle` client, so switching between first-party and Bedrock is a client swap (VP). — [Anthropic: Claude in Amazon Bedrock](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)
- Anthropic prompt caching: cache writes cost 1.25x (5-minute) or 2x (1-hour) base input; cache reads cost 0.1x on most models and 0.05x on Sonnet 5.5; caching pays off "after one cache read" at the 5-minute duration; "Automatic caching" needs one top-level `cache_control` field (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- OpenAI cached input is 10% of input price or less on current models (for example GPT-6 Luna $0.01 vs $0.10; GPT-6.1 Terra $0.05 vs $1.00) (VP). — [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)
- OpenAI structured outputs: JSON schema with `strict: true`; Python helper `client.responses.parse(...)` with a Pydantic model (VP). — [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- Gemini structured outputs: JSON schema via `response_format`, Pydantic supported, and `stream=True` "returns partial JSON chunks" (VP). — [Gemini structured output](https://aistudio.google.com/docs/structured-output)
- Anthropic structured outputs are ZDR-eligible (only the JSON schema is cached, up to 24 hours); schemas should not contain sensitive content (VP). — [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- Anthropic ZDR and data-residency settings are applied per organisation/workspace, and workspace defaults can restrict which inference geographies keys in that workspace may use (VP). — [Anthropic data residency](https://platform.claude.com/docs/en/manage-claude/data-residency), [Anthropic API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- Open-source precedent: Meetily lets the user "Choose from Ollama (local), Claude, Groq, OpenRouter, or use your own OpenAI-compatible endpoint" (bring-your-own key/endpoint) — [Meetily README](https://raw.githubusercontent.com/Zackriya-Solutions/meetily/main/README.md); Scriberr connects to "Ollama or OpenAI API compatible providers" — [Scriberr repository](https://github.com/rishikanthc/Scriberr)
- Bedrock credentials are AWS IAM roles/SSO or bearer tokens; short-term tokens last up to 12 hours and long-term tokens are recommended only for exploration (VP). — [Anthropic: Claude in Amazon Bedrock](https://platform.claude.com/docs/en/build-with-claude/claude-in-amazon-bedrock)

### Inferences
- Key model for a small single-organisation deployment: one organisation-owned API key (in a workspace with a low monthly spend limit) entered once per machine and stored in Windows Credential Manager / macOS Keychain gives central billing and central data terms (ZDR, residency are set on the organisation, not the user). Per-user bring-your-own keys make data terms depend on each user's account. Shipping a key inside the installer should be avoided; at this spend level (a few dollars a year) a leaked low-limit key is a small financial risk but still a data-governance problem.
- Per Anthropic's API reference material, the Python SDK streams with `client.messages.stream(...)` and offers a `get_final_message()` helper; Anthropic recommends streaming for long inputs to avoid HTTP timeouts. This suits showing notes as they are written.
- Configurable prompt design that keeps caching useful: put the fixed instructions and the transcript first and the user's editable template/instructions last. Then "regenerate with a different template" (as Granola offers) re-reads the transcript from cache at 5 to 10% of input price within the cache lifetime. For a single end-of-meeting pass, caching a roughly 1,000-token system prompt saves essentially nothing (it may be below the minimum cacheable length and each transcript is unique).
- With structured output, streaming yields partial JSON; the UI either renders progressively from partial JSON or streams a Markdown summary first and requests the structured decisions/action items in the same or a second call.
- A provider-neutral layer (OpenAI-compatible base URL plus native Anthropic) would let the organisation switch between first-party, Bedrock AU and OpenAI-AU without changing the prompt templates.

### Gaps
- Anthropic's streaming and prompt-caching documentation pages (minimum cacheable prompt length per model) were not read directly today; details above beyond the pricing page come from Anthropic's SDK reference material and should be confirmed.
- No vendor guidance specific to distributing API keys in desktop applications was found.

## 8. Live or incremental summarisation versus one pass at the end

### Takeaway
Rolling summaries during the meeting are feasible but cost several times a single end-of-meeting pass and are measurably slightly worse; research finds online summaries rated about 4.1 to 4.4 out of 5 against 4.5 for offline, with 2 to 12 times redundant computation. In dollar terms even the expensive version is cents per meeting on a small model, so the decision is about quality and complexity, not cost.

### Cited Findings
- "Policies and Evaluation for Online Meeting Summarization" (Zoom/KIT, arXiv 2502.03111; AutoMin 2023 test set, 12 meetings; BART and GPT-4) (IM, academic): human ratings 4.5 for offline GPT-4 versus 4.4 (model-based policy), 4.2 (full rewriting with GPT-4), 4.1 (sliding window) and 3.6 (fixed-length chunks) for online policies; computational redundancy 1.0x (fixed chunks), 2.1 to 4.1x (sliding window), 3.9x (fully incremental) and 12.2x (full rewriting); full rewriting also rewrites text the user has already seen. The authors conclude online systems "cannot yet reach the same level of quality as offline ones" but adaptive policies beat fixed schedules. — [arXiv 2502.03111](https://arxiv.org/html/2502.03111v1)
- A patent filing on real-time summary evaluation notes that checkpointed approaches re-send the running summary each time so input grows with each call and total price scales unpredictably with meeting length (problem statement, not measurement; search snippet). — [US patent document 12626051](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12626051)
- Prompt caching prices: Anthropic cache read 0.1x (Haiku 5.5) or 0.05x (Sonnet 5.5) of input, 5-minute write 1.25x, 1-hour write 2x (VP). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)

### Inferences
- EST cost model, one-hour meeting, high transcript estimate (27,000 Claude tokens), full re-summarisation of the growing transcript every 5 minutes (12 updates, about 1,300 output tokens each), versus a single final pass:

| Model | Single pass at end | Rolling, no caching | Rolling, with prompt caching |
|---|---|---|---|
| Claude Haiku 5.5 | $0.0036 | $0.028 (7.8x) | $0.013 (3.7x) |
| Claude Sonnet 5.5 | $0.071 | $0.56 (7.8x) | $0.25 (3.5x) |

- Caching roughly halves the rolling cost by making the already-seen transcript nearly free; what remains is mostly the repeated output tokens, which caching cannot reduce. Updating only a short "delta" summary (new 5 minutes plus the previous summary in, a few hundred tokens out) would cut this further.
- Cache lifetime matters: a 5-minute cache expires if updates are 5 or more minutes apart, so live updates need either a shorter interval or the 1-hour cache (2x write price).
- Annualised (260 hours): rolling with caching is about US$3.40 on Haiku 5.5 and about US$64 on Sonnet 5.5, versus about US$1 and US$18 for single-pass at the same assumptions. A sensible hybrid is a small model for live rolling notes and one mid-tier final pass at the end for the notes of record.
- Live summarising needs the internet during the meeting and adds failure modes (mid-meeting network loss, partial speaker labels before diarisation settles); the final pass should always be regenerated from the complete, relabelled transcript.

### Gaps
- No published head-to-head cost numbers for rolling versus single-pass summarisation with prompt caching on 2026 models were found; the table is this researcher's arithmetic.
- The online-summarisation study used 2023–2024 models and 12 meetings; no replication on current models was found.

## 9. Local alternative for the offline case (CPU-only laptop, 16 GB)

### Takeaway
A 3 to 4 billion-parameter model can technically summarise a one-hour transcript on a CPU-only laptop, but on the evidence found it would take on the order of 5 to 20 minutes and the models small enough to run are the ones with poor faithfulness (Phi-4-mini hallucination rate 23.5%); the models with good faithfulness (12 to 14 billion parameters) are too slow on CPU. "No summary while offline, generate when back online" is the right default.

### Cited Findings
- CPU-only test on an older Intel i5 laptop with about 12 GB RAM, Ollama, Q4_K_M quantisation (IM; It's FOSS, 15 May 2026): Phi-4 Mini 3.8B: 6.90 tokens/s generation, 20.06 tokens/s prompt evaluation ("long answers take minutes"); Ministral 3 8B: 3.16 tokens/s generation, 7.49 tokens/s prompt evaluation; Gemma 4 E2B: about 9.9 tokens/s generation ("slow but workable"); Granite 4 3B: 8.5 to 9 tokens/s; Gemma 3 1B: 18.6 tokens/s; Qwen 3 0.6B: 34 to 36 tokens/s with "limited depth and reasoning". The article says 3B–4B models fit comfortably in about 12 GB at Q4 and larger ones need swap. — [It's FOSS: testing local LLMs without a GPU](https://itsfoss.com/testing-local-llms-without-gpu)
- CPU benchmark on a 6-core/12-thread Xeon E-2176G (AVX2), stock llama.cpp, Q4_K_M (IM; search snippet): Qwen 3.5 4B 9.79 tokens/s generation; Gemma 4 E4B 8.59 tokens/s. — [llama CPU benchmarks](https://deemwar-products.github.io/llama-cpu-benchmarks/article-engines)
- Faithfulness of small open-weight models on Vectara's summarisation leaderboard (IM, 30 November 2026): Phi-4 (14B) 3.7% (but answered only 80.7% of documents), Gemma 3 12B 4.4%, Qwen3-8B 4.8%, Gemma 3 27B 7.4%, Phi-4-mini 23.5%. — [Vectara hallucination leaderboard](https://github.com/vectara/hallucination-leaderboard)
- Hyprnote (now "anarlog") can run fully offline through LM Studio or Ollama and ships its own roughly 1.1 GB model trained for meeting summarisation (third-party review; search snippet). — [Hyprnote blog](https://hyprnote.com/blog/open-source-meeting-transcription-software)
- Meetily offers Ollama local summaries alongside cloud providers and requires an AVX2-capable x64 CPU on Windows; its README gives no RAM requirement and does not describe how long transcripts are chunked (VP). — [Meetily README](https://raw.githubusercontent.com/Zackriya-Solutions/meetily/main/README.md)

### Inferences
- EST time for a one-hour transcript (about 15,000 tokens in, 1,500 out) with Phi-4 Mini on the older laptop measured above: prompt evaluation 15,000 / 20 = about 12.5 minutes, plus generation 1,500 / 6.9 = about 3.6 minutes, about 16 minutes total with the CPU saturated. An 8B model at the measured rates would take about 33 + 8 = 41 minutes. A current laptop CPU may be 2 to 4 times faster (assumption, not measured), giving perhaps 4 to 8 minutes for a 4B model.
- Context length: a one-hour transcript needs a 16K to 32K context window configured in llama.cpp/Ollama (Ollama's small default context would silently truncate), and the attention cache for that context adds memory on top of the 2.5 to 4 GB of weights. A two-hour meeting (24K to 54K tokens) would need chunked map-reduce summarising, which further hurts action-item/owner consistency.
- The quality evidence cuts against the smallest models: the 3.8B model that runs acceptably has a 23.5% hallucination rate on a simpler task, while the 12B–14B models with 4% rates would run at roughly 2 to 3 tokens/s on CPU (extrapolating from the 8B result), i.e. 10 or more minutes of generation alone. For board-meeting notes, a delayed cloud summary is better than a fast unreliable local one.
- The laptop will also have just finished CPU-only transcription and diarisation, so a further 5 to 40 minutes of full-CPU work is a poor user experience on battery.
- If an offline option is wanted later, the least risky form is an explicitly labelled "draft summary (local model)" that is replaced by the cloud version once online.

### Gaps
- No measurement was found of prompt-evaluation speed for a 16K to 32K-token prompt on a current (2025–2026) laptop CPU with 16 GB; the timing above extrapolates from short-prompt figures on older hardware. Two other benchmark pages returned errors.
- No meeting-summarisation quality evaluation of Gemma 4, Qwen 3.5 or Phi-4-mini-class models on long transcripts was found; Vectara's task uses shorter documents.

## 10. How existing products handle it (models, templates, speed)

### Takeaway
User-editable templates or custom prompts are now standard: Granola, Microsoft Teams Copilot, Fathom, Fireflies, tl;dv and (as a paid add-on) Zoom all let users define the shape of the notes, usually as named sections with per-section instructions. The speed benchmark to match is Fathom's claim of notes within 30 seconds of the meeting ending, with independent reviewers reporting one to four minutes.

### Cited Findings
- Granola: users can create custom templates; "You can add specific prompts inside each section"; templates can be private or shared with the workspace; applying a different template after the meeting regenerates the notes in the new format (VP). — [Granola: customise notes with templates](https://docs.granola.ai/help-center/taking-notes/customise-notes-with-templates.md)
- Granola "recipes" are saved prompts run after the notes are generated; on the Basic plan the model is chosen automatically ("Auto"); Business and Enterprise users can choose standard or "thinking" models from OpenAI, Anthropic and Google (VP; search snippet). — [Granola: recipes](https://docs.granola.ai/help-center/getting-more-from-your-notes/recipes)
- Microsoft Teams: Copilot-licensed users can "Create and save custom summary templates to easily reformat recap summaries", by describing the desired format in a text box or choosing a suggested prompt; rollout ran from mid-December 2025 to late February 2026; summaries exist only for transcribed meetings (VP; search snippet). — [Microsoft Support: customise recap summaries in Teams](https://support.microsoft.com/en-us/office/customize-recap-summaries-in-microsoft-teams-04c45d0b-a729-4013-8351-beaa0dc2031c)
- Zoom AI Companion: pre-built summary templates are free on Business, Business Plus, Enterprise and Education accounts; creating custom templates "requires the separate custom AI Companion add-on", configured by admins in AI Studio (VP community post; search snippet). — [Zoom community: pre-built custom templates](https://community.zoom.com/t5/Zoom-AI-Companion/Level-up-your-AI-Companion-Meeting-Summaries-with-Zoom-s-Pre/m-p/243879), [Zoom blog: custom AI Companion](https://www.zoom.com/en/blog/custom-ai-companion-for-your-organization)
- Fathom markets summaries ready in under 30 seconds after the meeting ends (VP; search snippet) — [Fathom](https://fathom.video); independent reviewers report "usually within a minute or two" and "3-4 minutes" (IM, user reviews; search snippets) — [G2 Fathom reviews](https://g2.com/products/fathom-video/reviews_and_filters?page=2), [Capterra Fathom reviews](https://www.capterra.com/p/276054/Fathom/reviews/?page=20). Custom summary templates are on paid plans, with more than a dozen built-in templates (third-party comparison; search snippet). — [Zapier: Fathom vs Fireflies](https://zapier.com/blog/fathom-vs-fireflies.md)
- Fireflies: custom summary templates and AI prompts are cited among its strengths; tl;dv: custom templates with a rules engine that auto-applies a template by detected meeting type (third-party comparisons; search snippets). — [Zapier: Fathom vs Fireflies](https://zapier.com/blog/fathom-vs-fireflies.md), [tl;dv vs Fathom](https://tldv.io/blog/tldv-vs-fathom/)
- Meetily (open source, MIT): providers are Ollama (recommended), Claude, Groq, OpenRouter or any OpenAI-compatible endpoint; "Custom Summary Templates" are a paid PRO feature, not in the community edition (VP). — [Meetily README](https://raw.githubusercontent.com/Zackriya-Solutions/meetily/main/README.md)
- Hyprnote/anarlog (open source): enhances the user's own notes into a summary based on a chosen template; runs offline with LM Studio or Ollama (third-party review; search snippet). — [Hyprnote blog](https://hyprnote.com/blog/open-source-meeting-transcription-software)
- Scriberr (open source, self-hosted): speaker diarisation plus summaries via "Ollama or OpenAI API compatible providers" (VP). — [Scriberr repository](https://github.com/rishikanthc/Scriberr)

### Inferences
- The common template pattern is: a named template made of sections, each with a short instruction, plus a free-text "describe the format you want" box. A sensible minimum for this app is a default template (summary, attendees, decisions, action items with owners) that the user can copy and edit, with the fixed grounding rules (quote + timestamp, attendee list, "unassigned" owners) kept in a non-editable part of the prompt so user edits cannot remove the anti-hallucination safeguards.
- Template choice by meeting type (as tl;dv does) and regenerate-with-another-template (as Granola and Teams do) are both cheap to support given the per-run costs in section 3.
- Commercial products that let users pick among OpenAI, Anthropic and Google models (Granola) suggest a provider-neutral design is normal rather than exotic.

### Gaps
- No source found states which model generates Granola's main notes, or which LLM providers Otter, Fireflies, Fathom or tl;dv use, or how fast Otter, Fireflies, tl;dv, Teams or Zoom notes appear after a meeting. Otter's custom-template or custom-prompt support could not be confirmed.
- Most product details for Fathom, Fireflies, tl;dv, Zoom and Hyprnote come from search snippets of vendor marketing or third-party comparisons, not from full reads of official documentation; plan gating may have changed.
