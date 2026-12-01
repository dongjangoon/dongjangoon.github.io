---
layout: single
title: "Benchmarking Several Speculative Decoding Methods"
date: 2026-11-21 21:00:00 +0900
categories: mlops
tags: [speculative-decoding, vllm, sglang, benchmark, llm-serving, inference, eagle3, dflash, dspark, kubernetes, troubleshooting]
excerpt: "I ran EAGLE-3, DFlash, DFlash2, and DSpark on vLLM and SGLang and measured them on an RTX 5070 Ti 16GB. With a single user they were 1.14 to 1.57x faster, but at 8 concurrent requests every one of them was slower than baseline, and for Korean conversation turning it on was a net loss. I also wrote up the troubleshooting I went through along the way."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

Speculative decoding (specdec from here on) is a feature I often hear described as "turn it on and it gets faster." The vLLM and SGLang docs show that a single flag enables it, and model cards claim 2x or 3x speedups. In a project I am working on, I turned on the MTP head built into a Qwen model and saw TPOT improve by about 2x (70% acceptance rate, a concurrency of 8).

That model was meant to run an internal coding agent, and the performance was good enough at that concurrency.

I still had open questions, so I looked at how other specdec models perform, and I ran NVIDIA SPEED-Bench plus some Korean-language tests while changing several variables.

I focused on the three questions below.

1. How much faster does it get when turned on, and does that differ by method
2. Does it still get faster when several requests arrive at once
3. Which requests does it work well on, and which does it not

So I measured it on the single RTX 5070 Ti I have at home. The conclusions up front are as follows.

- With a single user (a concurrency of 1), every method was **1.14 to 1.57x** faster
- At 8 concurrent requests, every method was **slower** than leaving it off
- Code and math got close to 3x faster, but Korean conversation was **a net loss**
- On an H200 with a 27B model, though, it was close to 2x faster even at a concurrency of 8

On the H200, responses got faster up to 8 concurrent requests, whereas on the 5070 Ti they seem to have slowed down because there was not enough spare compute. This shows that the result depends on the GPU and the model size.

That is why I added one more case at the end, measured on an H200 with a 27B model, for comparison.

This post is about direction more than the numbers themselves. These are single runs per method of a 4-bit quantized 8B model on a 16GB GPU, so they cannot be put side by side with the numbers in model cards or papers.

## A one-page summary of speculative decoding

An LLM does one full pass (forward) through the model for every token it produces, so producing 100 tokens takes 100 passes. Specdec tries to reduce that count. It cheaply writes several tokens ahead (draft), and the original model verifies them in one pass (verify).

![What happens in one draft and verify step - the drafter proposes 7 tokens, and the target verifies them in one pass and commits the 3 that matched plus 1 it corrected](/assets/images/posts/specdec/fig0_draft_verify.png)

If the drafter proposes 7 tokens and the first 3 are correct, the target model commits 4 tokens (the 3 correct ones + the 1 it corrected itself) with a single forward pass. The target model does the verification itself, so the target's weights do not change, and only the drafter is trained.

This post uses two terms.

- **Acceptance length** is the average number of tokens committed per verification. A value of 1.00 means none of the draft tokens were correct
- **TPOT speedup** is the baseline's time per output token (TPOT) divided by the specdec time per output token. A value above 1 means it got faster

Baseline here means the same engine with only specdec turned off. I used two engines, vLLM and SGLang.

### The drafter is not a "small model"

At first I thought the drafter was something like a small 0.5B LLM. That approach was in fact used in the past, but I understand that current architectures are closer to a small head that takes hidden states from the target model's intermediate layers and predicts the next tokens. The DFlash drafter, for example, has neither its own embeddings nor an output head, so it cannot write anything without the target.

I measured four methods this time, all based on the drafters published for Qwen3-8B.

| | EAGLE-3 | DFlash | DFlash2 | DSpark |
|---|---|---|---|---|
| How it proposes | One token after another | A block at once | A block at once + candidate selector | A block at once + sequential correction |
| Drafter size | 1 layer, 1.02B | 5 layers, 1.05B | 2.3GB of weights | 5 layers, 2.37B |
| What it reads from the target | Hidden states of 3 layers | Hidden states of 5 layers | Hidden states of 5 layers | Hidden states of 5 layers |
| Draft length used here | 5 | 7 | 7 | 11 |
| Engines measured | vLLM, SGLang | vLLM, SGLang | vLLM | vLLM |

For draft length I used the example values from the engine docs and blog posts as they were. For DFlash2 I could not confirm the number of layers or parameters, so I listed only the weight file size.

One thing to note is that the EAGLE-3 drafter differs by engine. The checkpoint formats are different, so I used the one uploaded by RedHatAI for vLLM and the one by Tengyunw for SGLang. As a result, DFlash is the only method where the two engines can be compared with the same drafter.

## How I measured

| Item | Value |
|---|---|
| GPU | RTX 5070 Ti 16GB (k3s on WSL2) |
| Target model | `Qwen/Qwen3-8B-AWQ` (4-bit), `--dtype bfloat16` |
| Engines | vLLM v0.33.0, SGLang v0.5.23 |
| Prompts | 160 (100 from a subset of SPEED-Bench + 60 Korean prompts I wrote separately) |
| Sampling | temperature 0, thinking off, max output 1,024 tokens |
| Concurrency | 1, 8 (up to 16 for the draft length sweep) |
| Failed requests | 0 |

### Fitting into 16GB

Specdec requires the target and the drafter to sit on the same GPU together.

- The 8B model in plain BF16 is 16.4GB, so it does not fit at all
- FP8 (8.8GiB) does fit, but once the drafter is loaded there is no room left for the KV cache, and DFlash failed to start on both engines
- So I went with 4-bit AWQ (5.7GB)

This GPU also drives my desktop display, so about 1.3GiB was already in use. Because of that, starting vLLM with defaults was refused for being 0.05GiB short, and I fixed it by lowering `--gpu-memory-utilization` to 0.85.

### Prompts

I took 20 prompts each from 5 categories of NVIDIA's SPEED-Bench (code, math, RAG, summarization, conversation), and added 60 Korean prompts that I wrote separately. The 60 are 40 Korean conversations plus 10 conversations written once in English and once in Korean (10 prompts per language).

So this test is not an official "SPEED-Bench score." The SPEED-Bench result run with the official procedure appears once, separately, further down.

### Measurement method

- I wrote and used a client that measures the gap between tokens in a streaming response
- For each method I started a fresh server, sent 3 warmup requests, then measured
- I recorded the acceptance statistics returned by the server along with each request
- The server ran on k3s as a Deployment + Service + HTTPRoute, and I measured through the gateway

I tend to test things I want to try on k8s anyway, and I thought the measurement should go through the same path as a real deployment. Startup took about 4 to 5 minutes for vLLM and 6 to 11 minutes for SGLang, and measuring one method took around 30 minutes.

## Concurrency of 1

First, the results at a concurrency of 1.

![TPOT speedup and acceptance length by method at a concurrency of 1](/assets/images/posts/specdec/fig1_c1_speedup.png)

| Engine | Method | Acceptance length | TPOT | TPOT speedup | Output tok/s |
|---|---|---|---|---|---|
| vLLM | baseline | | 7.50ms | | 128 |
| vLLM | DFlash2 | 3.23 | 4.90ms | 1.57× | 240 |
| vLLM | DSpark | 3.37 | 4.96ms | 1.51× | 222 |
| vLLM | DFlash | 2.80 | 5.57ms | 1.35× | 214 |
| vLLM | EAGLE-3 | 2.25 | 5.56ms | 1.35× | 172 |
| SGLang | baseline | | 7.18ms | | 133 |
| SGLang | DFlash | 2.78 | 6.02ms | 1.19× | 200 |
| SGLang | EAGLE-3 | 2.28 | 6.29ms | 1.14× | 149 |

Every method was 1.14 to 1.57x faster, and up to here it matched my expectations. Two things in the table caught my eye, though.

The first is that a longer acceptance length does not necessarily make things that much faster. On vLLM, DFlash (2.80) and EAGLE-3 (2.25) have quite different acceptance lengths, yet the speedup is the same 1.35x. That is because the cost of producing one draft differs by method.

The second is that the same drafter runs at different speeds depending on the engine. The acceptance length of DFlash is 2.80 on vLLM and 2.78 on SGLang, effectively the same, which is expected since the same drafter proposes the same tokens. The speedup, however, is 1.35x on vLLM and 1.19x on SGLang. That means the cost of processing the same draft differs by engine.

The gap between DFlash2 and DSpark (1.57x and 1.51x) comes from single runs, so it is hard to say which one is faster.

Overall, DFlash2 and DSpark were at the front.

## Concurrency of 8

This is the part I most wanted to write about. Raising the same measurement to a concurrency of 8 gives the following.

| Engine | Method | TPOT | TPOT speedup | Throughput speedup |
|---|---|---|---|---|
| vLLM | baseline | 9.59ms | | |
| vLLM | EAGLE-3 | 10.46ms | 0.92× | 0.96× |
| vLLM | DFlash2 | 11.18ms | 0.86× | 1.18× |
| vLLM | DFlash | 11.94ms | 0.80× | 1.08× |
| vLLM | DSpark | 12.94ms | 0.74× | 0.93× |
| SGLang | baseline | 9.24ms | | |
| SGLang | EAGLE-3 | 10.59ms | 0.87× | 0.91× |
| SGLang | DFlash | 11.43ms | 0.81× | 1.07× |

The time per token of every method became longer than baseline (0.74 to 0.92x). DSpark, which was near the front at 1.51x at a concurrency of 1, is the slowest here.

The table has two speedup columns, and in some cells they do not point in the same direction. TPOT speedup is computed from the per-request time per token (median), and throughput speedup is computed from the number of tokens the server emitted per second over the whole measurement window. DFlash is 0.80x by TPOT but 1.08x by throughput. I used TPOT speedup as the reference in this post, because specdec is a technique for raising the token speed the user perceives. I will note throughput alongside it where needed.

### Changing the draft length

I measured again while varying the draft length as well. I raised the concurrency up to 16.

![TPOT speedup by draft length at concurrencies of 1, 8, and 16](/assets/images/posts/specdec/fig2_concurrency_sweep.png)

| Engine | Method | Length | Acceptance length | Concurrency 1 | Concurrency 8 | Concurrency 16 |
|---|---|---|---|---|---|---|
| vLLM | DSpark | 3 | 2.58 | 1.44 | 1.05 | 1.01 |
| vLLM | DSpark | 7 | 3.32 | 1.67 | 0.94 | 0.94 |
| vLLM | DSpark | 11 | 3.37 | 1.52 | 0.72 | 0.67 |
| vLLM | DFlash | 3 | 2.31 | 1.21 | 0.88 | 0.87 |
| vLLM | DFlash | 7 | 2.76 | 1.31 | 0.75 | 0.70 |
| vLLM | DFlash | 15 | 3.09 | 1.43 | 0.57 | 0.46 |
| vLLM | EAGLE-3 | 3 | 2.12 | 1.50 | 1.04 | 0.98 |
| vLLM | EAGLE-3 | 5 | 2.26 | 1.36 | 0.91 | 0.80 |
| vLLM | EAGLE-3 | 8 | 2.32 | 1.11 | 0.67 | 0.63 |
| SGLang | DFlash | 3 | 2.32 | 1.08 | 0.92 | 0.77 |
| SGLang | DFlash | 7 | 2.78 | 1.16 | 0.77 | 0.62 |
| SGLang | DFlash | 15 | 3.05 | 1.26 | 0.58 | 0.42 |
| SGLang | EAGLE-3 | 3 | 2.11 | 1.18 | 0.99 | 0.81 |
| SGLang | EAGLE-3 | 5 | 2.28 | 1.09 | 0.85 | 0.66 |
| SGLang | EAGLE-3 | 8 | 2.34 | 0.90 | 0.65 | 0.56 |

All numbers are TPOT speedups. These were measured on a different day from the previous table, so the values differ slightly even under the same conditions (vLLM DFlash at length 7 was 1.35x before and is 1.31x here).

- The higher the concurrency and the longer the draft, the bigger the drop. The worst cell is DFlash at length 15 and a concurrency of 16, at 0.42 to 0.46x. Turning it on halved the speed
- Acceptance length saturates quickly even with longer drafts. Going from 7 to 11 on DSpark only moves it from 3.32 to 3.37. The number of tokens to verify, on the other hand, grows by the full amount
- Cutting the draft to 3 makes the loss almost disappear. At a concurrency of 16, the only one at break-even or better is vLLM DSpark at length 3 (1.01x)
- The best length at a concurrency of 1 differs by method. It was 15 for DFlash, 7 for DSpark, and 3 for EAGLE-3

With a single user there is GPU compute to spare, and drafting and verification can be absorbed by that slack. As the batch grows, the slack disappears, and the compute spent verifying wrong drafts appears to become a direct loss.

### Same direction with the official SPEED-Bench

The prompt set I put together could have been the problem, so I ran SPEED-Bench once more with the official procedure (11 categories, 80 requests per category, a concurrency of 16).

| Engine | Baseline throughput | Specdec throughput speedup |
|---|---|---|
| vLLM | 929 tok/s | 0.79~0.85× |
| SGLang | 920 tok/s | 0.87~0.88× |

On both engines, throughput was lower with specdec turned on.

## Splitting the prompts

Going back to a concurrency of 1, this time I broke the results down by request type.

![Heatmap of TPOT speedup by category - code and math in blue, Korean in red](/assets/images/posts/specdec/fig3_category_heatmap.png)

Code and math get up to 3.13x faster. Korean conversation, in contrast, is slower than baseline with every method (0.52 to 0.94x).

One could ask whether Korean conversation is slower because the content is different, so I compared the same 10 conversations with only the language changed.

![TPOT speedup for the English and Korean versions of the same conversations](/assets/images/posts/specdec/fig4_en_vs_ko.png)

In English it is 1.02 to 1.32x, and in Korean it is 0.52 to 0.92x. It is the same conversation, yet changing only the language decides between a gain and a loss. Looking at how far into the draft the tokens stay correct shows why.

![Acceptance rate by position within the draft - code, overall, Korean conversation](/assets/images/posts/specdec/fig5_position_accept.png)

For code, 91% of first draft tokens are correct, and even the 11th is correct 7% of the time. For Korean conversation, only 31% of first tokens are correct, and from the fourth onward it is almost 0. It gets almost none of the draft right and still pays the drafting and verification cost.

The natural reading is that the drafter was trained on mostly English data. I could not check the drafter's training data directly, though.

### Does it favor long generations

I have also heard that specdec does better on long generations, so I split the results by output length too (vLLM, a concurrency of 1).

| Output tokens | DFlash | DSpark | EAGLE-3 | Requests |
|---|---|---|---|---|
| Under 128 | 0.93× | 0.97× | 0.76× | 57~59 |
| 128~384 | 1.35× | 1.52× | 1.42× | 61~65 |
| 384~900 | 2.57× | 2.59× | 1.64× | 21~22 |
| 900 or more | 2.62× | 2.74× | 1.62× | 17~18 |

On the surface, longer is faster. But length and content are entangled in this data, because short responses are mostly Korean conversation and long responses are math and code. So I fixed the category and split it into a shorter half and a longer half, and the difference was not clear (for DSpark, code 3.08x / 3.30x, RAG 2.27x / 1.94x, summarization 1.76x / 1.67x).

With 10 in each group it is hard to be definitive, but in this data it was content, not length, that separated the results, and what mattered was whether the output was easy for the drafter to predict.

## Testing on an H200

After writing this far, I was left with the question of whether this was all because of the small GPU. So I rented a single H200 and measured one more case. The target was Qwen3.8-27B (BF16), the engine was SGLang, and the prompts were the same 160.

| Method | Acceptance length | TPOT speedup at concurrency 1 | TPOT speedup at concurrency 8 | Throughput speedup at concurrency 32 | TTFT p50 at concurrency 32 |
|---|---|---|---|---|---|
| baseline | | (14.43ms) | (16.89ms) | (1,078 tok/s) | 0.1s |
| DFlash2 | 3.62 | 2.56× | 1.95× | 1.22× | 3.8s |
| MTP | 2.95 | 2.15× | 1.87× | 1.31× | 2.0s |

MTP uses a head built into the model as the drafter.

- It is close to 2x faster even at a concurrency of 8. On the 5070 Ti, everything was slower than baseline at the same concurrency
- The gain at a concurrency of 1 is also larger than on the 5070 Ti (1.14 to 1.57x). This appears to be because saving one forward pass is worth more with a larger target
- On the 27B model, Korean was not a loss either (1.14 to 1.61x). The gap to English remained, however (on the same conversation pairs, DFlash2 was 2.04x in English and 1.14x in Korean)

The model, the precision, and the measurement path are all different from the 5070 Ti setup, so the numbers cannot be compared directly. Still, it became clear that the earlier conclusion, "higher concurrency means a loss," applies when the GPU has no spare compute.

A different cost showed up instead. At a concurrency of 32, time to first token (TTFT) is 0.1 seconds for baseline but 2 to 4 seconds for specdec. SGLang reduced the number of requests it processes at once from 42 for baseline to 21 for MTP and 14 for DFlash2, and the remaining requests wait in a queue. This is because the drafter takes up GPU memory, which lowers the cap on how many requests SGLang can run at once.

## Troubleshooting

These are the problems I ran into during measurement that seemed worth recording.

### 1. The dtype issue

**Situation**

At first I started the 4-bit checkpoint with default settings. When I turned on DFlash in vLLM, all 320 requests succeeded and the response content looked fine, but it was 36 to 59% slower than baseline.

| Engine | Method | What it looked like | Acceptance length | TPOT speedup (concurrency 1 / 8) |
|---|---|---|---|---|
| vLLM | DFlash | All succeeded, responses normal | 1.00 | 0.64× / 0.41× |
| vLLM | DSpark | Normal | 3.39 | 1.55× / 0.77× |
| vLLM | EAGLE-3 | Normal | 2.27 | 1.41× / 0.95× |
| SGLang | DFlash | Server crashed on the first request | | |
| SGLang | EAGLE-3 | Crashed during startup | | |

The acceptance length is exactly 1.00, which means not a single draft token was accepted. When I checked again by sending just 3 requests, 2,646 tokens were proposed and 0 were accepted. And with the same combination, SGLang crashed outright.

```
expected mat1 and mat2 to have the same dtype, but got: c10::Half != c10::BFloat16
```

**Cause**

The 4-bit AWQ checkpoint has its dtype written as float16 in `config.json`, and the drafters are all trained in bfloat16. The engines reacted differently when the two met.

- SGLang loads the two with their different dtypes as they are, and crashes at the point where the target's hidden states are passed to the drafter
- vLLM casts the drafter to float16 when loading it. But during the DFlash drafter's computation, values appear that exceed the range float16 can represent (65,504). One value I confirmed in the logs was 403,321. After that everything becomes NaN, and no draft token is ever correct

**Fix**

On both engines, passing `--dtype bfloat16` to the server fixes it. All of the 5070 Ti results shown above were measured with this option set.

This was a case where an engine that crashes loudly, like SGLang, was the one to be thankful for. On the vLLM side there was no way to tell from the error logs alone, and if I had not been recording acceptance statistics as well, I think I would have moved on with "so DFlash is slow on this model." I learned that when using a combination that differs from the published examples (BF16 or FP8 targets), the acceptance length is the first thing to check. It also reproduced unchanged on the latest vLLM version (v0.34.0), and there is a similar report in issue #55250. I wrote up how I traced the cause through the code and logs in [part 2]({% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %}).

### 2. Number of captured CUDA graphs

**Situation**

When I ran the official SPEED-Bench at a concurrency of 16, the SGLang baseline was 402 tok/s and the vLLM baseline was 929 tok/s. SGLang had been slightly faster at a concurrency of 8, so this was an odd result.

**Cause**

On this GPU, SGLang had built CUDA graphs for decode only up to batch 8. So once there are more than 8 concurrent requests, it runs without a graph. This was printed plainly in the startup log and the decode log.

```
# Startup log (defaults)
'decode': {'backend': 'full', 'max_bs': 8, 'bs': [1, 2, 4, 8], ...}

# With 8 concurrent requests and with 9
Decode batch, #running-req: 8, #token: 16400, token usage: 0.43, cuda graph: True, ...
Decode batch, #running-req: 9, #token: 1900, token usage: 0.05, cuda graph: False, ...
```

The moment there are 9 requests, it switches to `cuda graph: False`. Overall, 3,007 of the 4,240 decode batches were `cuda graph: False`.

**Fix**

Passing `--cuda-graph-max-bs-decode 16` took the baseline from 402 to 920 tok/s.

The specdec speedup also changed between before and after.

| | Before the fix (cap 8) | After the fix (cap 16) |
|---|---|---|
| baseline | 402 tok/s | 920 tok/s |
| DFlash | 677 tok/s (1.68×) | 801 tok/s (0.87×) |
| EAGLE-3 | 592 tok/s (1.47×) | 809 tok/s (0.88×) |

Had I only looked at the numbers before the fix, I would have written "on SGLang, specdec is 1.68x faster even at a concurrency of 16," when it was actually 0.87x. When comparing engines, the first thing to check is whether the default settings can handle the load you are applying.

### 3. Same requests, rejected by only one side

In the official SPEED-Bench, only SGLang rejected 9 to 11 requests per method (out of 880) with a 400. vLLM rejected 0.

I had reduced the context to 8,192 to fit into 16GB, and the official SPEED-Bench requests a max output of 4,096. When the prompt length plus the requested max output length exceeds the context (8,192), SGLang rejects the request and vLLM accepts and processes it. SGLang's rejection message shows the arithmetic as is.

```
Requested token count exceeds the model's maximum context length of 8192 tokens.
You requested a total of 8259 tokens: 4163 tokens from the input messages and 4096 tokens for the completion.
```

This is a policy difference between the engines more than a bug. But it is a point where the set of requests the two engines processed diverges by about 1% in an engine comparison, so it is worth recording the failure count per engine alongside the results.

## Conclusion

**Specdec is a technique that converts spare compute into speed.** On the 5070 Ti it was 1.14 to 1.57x faster at a concurrency of 1, but at a concurrency of 16 throughput dropped to 0.79 to 0.88x, while on the H200 it was close to 2x faster even at a concurrency of 8. It is worth enabling when the GPU has headroom.

**Turning it on without knowing the workload can be a loss.** It was 3x on code and 0.52 to 0.94x on Korean conversation.

**Draft length is a value to set according to load.** The best length at a concurrency of 1 differed by method, and at a concurrency of 16 the shortest, 3, was the best for all of them. The docs of both engines describe a feature that adjusts the length based on load, but I did not measure it this time. Those docs would be a good reference when choosing a draft length.

**If you do not watch acceptance length as a metric, things slow down silently.** That is what happened in the case with 0 errors, an acceptance length of 1.00, and a speed of 0.64x. If you put specdec into production, I think acceptance length is a metric that belongs on the dashboard.

## Limitations

- I measured each method only once. There are no repeats, so I do not know the variance
- With 20 requests per category (10 for the Korean/English pairs), the per-category numbers come from small samples
- I looked at only three draft length values per method
- Even at temperature 0, the specdec output often did not match baseline character for character (22 to 27% exact match). However, changing only the concurrency from 1 to 8 without specdec produced differences at the same level (22 to 30% exact match), so I did not conclude that specdec changed the output. It appears to come from running 4-bit weights in bfloat16, and I will cover this in the next post as well

In the [next post]({% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %}), I go through how I traced the dtype problem at the code level, and, with figures, which layers of the target the drafter reads and how it proposes tokens.

## References

- [vLLM Speculative Decoding docs](https://docs.vllm.ai/en/latest/features/speculative_decoding/)
- [SGLang Speculative Decoding docs](https://docs.sglang.io/docs/advanced_features/speculative_decoding.md)
- [vLLM issue #55250](https://github.com/vllm-project/vllm/issues/55250)
- [SPEED-Bench preparation script (NVIDIA NeMo Skills)](https://raw.githubusercontent.com/NVIDIA-NeMo/Skills/refs/heads/main/nemo_skills/dataset/speed-bench/prepare.py)
