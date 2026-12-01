---
layout: single
title: "Experimenting with KV Cache Routing (3): Cache Pressure and KV Offloading"
date: 2026-11-24 22:00:00 +0900
categories: mlops
tags: [vllm, llm-d, kv-cache, kv-offloading, prefix-caching, routing, llm-serving, inference, kubernetes]
excerpt: "I shrank the GPU KV cache on purpose so that prefixes would get evicted, then turned on KV offloading, which also keeps a copy of the cache in CPU memory. The hit rate recovered from 0.58 to 0.84 but speed did not change, and I found out why by measuring TTFT separately for each prompt length."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

[Part 1]({{ site.baseurl }}{% post_url 2026-11-21-kv-cache-routing-1-prefix-cache-and-routing %}) showed that routing on the prefix raises the cache hit rate, and [Part 2]({{ site.baseurl }}{% post_url 2026-11-23-kv-cache-routing-2-go-proxy-vs-llm-d %}) showed that the difference between a Go proxy and llm-d appears in situations such as a router restart or a change in the number of pods.

Both sets of experiments shared one assumption, though. The cache was large enough. Each pod could use about 66,000 tokens of KV cache, so a prefix that had been cached once was never evicted. In real serving, models are large and prompts are long, GPU memory is always short, and old cache entries get pushed out by new requests.

So this time I shrank the GPU cache on purpose to create a situation where prefixes get evicted. I also checked what changes when KV offloading, which keeps a copy of the cache in CPU memory as well, is turned on.

## Shrinking the cache

The environment was the same k3s cluster as in Part 2, and I compared two vLLM configurations.

| Configuration | GPU KV cache (per pod) | Evicted blocks | vLLM options |
|---|---|---|---|
| A. Cache pressure | 10,240 tokens | Discarded | `--num-gpu-blocks-override=160` |
| B. Cache pressure + offloading | 10,240 tokens | A copy remains in 1GB of CPU memory | A + `--kv-offloading-backend=native --kv-offloading-size=1` |

One block holds 64 tokens, so 160 blocks is 10,240 tokens. That is about one sixth of the roughly 66,000 tokens in Part 2.

I ran 2 pods instead of 3. A vLLM instance with offloading enabled used about 6GiB of memory (about 3GiB with it off), and 3 of them were a tight fit in the 24GB allocated to WSL. The GPU cache across the two pods therefore totals 20,480 tokens.

For the load I reused the 32-system-prompt workload from Part 2. One system prompt is about 560 tokens, so 32 of them come to about 18,000 tokens, and once the growing conversation history is added on top, it does not all fit in the cache. I also added a phase that sends the same conversations one more time, to see what happens to requests that come back to a prefix that has been evicted.

I added one router to the four from Part 2. It is a configuration from the llm-d guides that keeps separate approximate indexes for the GPU cache and the CPU tier. I call it llm-d tiered below.

## When the cache runs short

First, the results for A, where the cache was shrunk and offloading was off. I ran each policy 2 times in a different order, and the baseline is the value from sending the 4-system-prompt workload on the same configuration (1 run).

| Policy | Baseline (4 prompts) | 32 prompts | 32 prompts, resent | First turn when resent |
|---|---|---|---|---|
| Round robin | 0.76 | 0.58\~0.60 | 0.58\~0.60 | 0.03\~0.09 |
| Go proxy | 0.85 | 0.75 | 0.77\~0.79 | 0.27 |
| llm-d approximate | 0.84 | 0.75 | 0.78 | 0.20\~0.22 |
| llm-d precise | 0.85 | 0.75 | 0.79 | 0.27 |
| llm-d tiered | 0.81 | 0.75\~0.76 | 0.77\~0.78 | 0.12\~0.20 |

With a workload that fits in the cache, the hit rate was 0.76 / 0.81\~0.85. With a workload that does not fit, it dropped to 0.58\~0.60 / 0.75. More cached prefixes were evicted before they could be reused, so they had to be computed again.

What stood out more was resending the same conversations. Even though they had just been sent, the first-turn hit rate was only 0.03\~0.27. In Part 2, where the cache was large enough, the first turn of a resent conversation was around 0.9, so this means that almost all of a conversation's cache was evicted while other requests came in after it ended.

### Approximate versus precise

I expected the difference between approximate and precise to show up once the cache was being evicted, but the hit rate showed none. On 32 prompts, the Go proxy, llm-d approximate and llm-d precise were all at 0.75, and on the resend they were close as well, at 0.77\~0.79.

Where they differed was the hit rate the router predicted.

| Policy | Hit rate predicted by the router | Actual hit rate |
|---|---|---|
| Go proxy | 0.89\~0.90 | 0.77\~0.79 |
| llm-d precise | 0.79 | 0.79 |

When the same conversations were resent, the Go proxy expected 0.89\~0.90 to hit, but the actual figure was 0.77\~0.79. It only keeps a record of what it sent, so it assumes evicted cache is still there. For llm-d precise, predicted and actual were the same at 0.79. It receives the events vLLM emits when it removes blocks, so it knew exactly what had been evicted.

My understanding of why the hit rates were still equal is that evicted cache is not on any pod. The precise mode knows exactly that the cache is gone, but knowing that does not make the missing cache usable. Routing is about finding cache that exists, and a cache that is too small was not a problem routing alone could solve.

## Turning on KV offloading

KV offloading is a feature that also copies KV cache blocks to CPU memory. It does not move a block when the block is evicted. It copies each block ahead of time, as soon as the block is complete. So when a block that has not been used for a while is evicted from the GPU cache, a copy remains in CPU memory, and when the same prefix comes back later, the block is loaded from CPU memory back to the GPU instead of being computed from scratch. In effect, host memory, which is far more plentiful than GPU memory, serves as a second tier of the cache.

![KV offloading - completed blocks are copied to the CPU memory tier and loaded back to the GPU when the same prefix returns](/assets/images/posts/kv-routing/kv-offloading.png)

Where the cache lives is checked in order for each request. vLLM first looks at how far the prefix matches in the GPU cache, then looks up the hashes of the remaining unmatched blocks in the CPU tier. It only checks whether the hash exists rather than reading the KV data, so the lookup itself is cheap, and if the block is in the CPU tier, it is loaded to the GPU at that point.

In vLLM, the two options in the configuration table above were enough to enable it. `--kv-offloading-backend=native` turns the feature on and `--kv-offloading-size=1` sets the size of the CPU tier in GB, and here I gave each pod 1GB. These are the results of sending the load in the same order as for A.

| Policy | 32 prompts, resent (A → B) | First turn when resent (A → B) | Tokens loaded from the CPU tier |
|---|---|---|---|
| Round robin | 0.58\~0.60 → 0.83\~0.84 | 0.03\~0.09 → 0.87\~0.92 | 38,272\~42,944 |
| Go proxy | 0.77\~0.79 → 0.89 | 0.27 → 0.88\~0.90 | 20,224\~20,864 |
| llm-d approximate | 0.78 → 0.85 | 0.20\~0.22 → 0.64\~0.68 | 15,168\~15,296 |
| llm-d precise | 0.79 → 0.89\~0.90 | 0.27 → 0.90\~0.92 | 20,416\~20,864 |
| llm-d tiered | 0.77\~0.78 → 0.88 | 0.12\~0.20 → 0.83 | 19,072\~19,904 |

The values in the table come from the summary the load generator writes for each run. Below is part of the summary from one run that resent the same conversations with round robin.

```json
{
  "label": "k8s-rr-offload-cold-replay",
  "requests": 240,
  "errors": 0,
  "prompt_tokens": 197695,
  "cached_tokens": 164096,
  "actual_hit_ratio": 0.8300462834163737,
  "offload_hit_tokens": 38272,
  "offload_load_bytes": 1097334784
}
```

`actual_hit_ratio` is `cached_tokens` divided by `prompt_tokens`, and `offload_hit_tokens` is the number of tokens loaded from the CPU tier back to the GPU. It is read as the increase in vLLM's `vllm:external_prefix_cache_hits_total` metric between the start and the end of the run. In this run, 38,272 of the 164,096 tokens that hit came from the CPU tier.

When the same conversations were resent, the first-turn hit rate recovered from 0.03\~0.27 to 0.64\~0.92. Blocks that had been evicted from the GPU cache but were still in CPU memory were loaded back. The overall hit rate also rose, by 0.07 to 0.25.

It rose a little in the phase that sends prefixes for the first time as well (round robin 0.58\~0.60 → 0.67, cache-aware policies 0.75 → 0.77\~0.79). System prompts that had been evicted in the middle of a conversation appear to have been fetched back from the CPU tier.

### Cache reset and the CPU tier

The table above is from my second measurement. The first time, I did what I had done for A, calling vLLM's cache reset endpoint (`/reset_prefix_cache`) on every run and sending the same conversations. The results looked wrong. Even though I had cleared the cache, the first turns of the first 8 conversations right after the start of a run already hit 4,096 tokens and 4,473 tokens. In A, the same point was 0.

The cause was that the cache reset only clears the GPU cache. The blocks left by the previous run were still in the CPU tier, and because I sent the same conversations, those blocks were loaded from the very start. So I changed the runs to use prompts that had never been sent before and measured again.

This property turned out to be useful later. Clearing only the GPU cache and resending the same prompt makes it possible to measure the CPU-tier load case in isolation.

## Offloading and routing

In the offloading results table above, round robin recovered the most. It rose from 0.58\~0.60 to 0.83\~0.84, and as a result its gap to the cache-aware policies narrowed from about 0.19 to about 0.05.

The number of tokens loaded from the CPU tier differed, however. Round robin loaded about 40,000 tokens, and the cache-aware policies about 20,000. Round robin often sends a request to a pod that does not have the cache, so it leans on the CPU tier that much more often.

Does routing matter less, then, once offloading is available? All this experiment lets me say is that the gap narrowed but did not disappear, and that round robin had to load twice as much from the CPU tier for the same result. Loading from the CPU has a cost too, which I checked separately below.

The llm-d tiered router, which keeps separate GPU and CPU indexes, did not score higher than llm-d precise or the Go proxy (0.88 versus 0.89\~0.90). With offloading on, llm-d approximate had a lower first-turn hit rate than the other policies (0.64\~0.68).

## Hit rate and speed

Looking at speed raised a question, though. The hit rate had gone up this much, yet throughput and TTFT were almost unchanged.

| | Throughput (tok/s) |
|---|---|
| A. Cache pressure | 976\~1,084 |
| B. Cache pressure + offloading | 956\~1,105 |

TTFT p50 also just moved between 60\~110ms depending on the policy and the run, and did not go down because offloading was on. It is the same thing I saw in Part 1, where the hit rate differed by 0.19 but TTFT differed by only 4\~5ms.

A cache hit skips that much of the prefill computation, so why does it not get faster? My guess was that the prompts were so short that the skipped computation was small to begin with, and to check this I measured separately while varying the prompt length.

## TTFT by prompt length

I sent requests one at a time to a single vLLM pod with offloading enabled, without a router. I measured three cases for four prompt lengths, taking 5 measurements with a fresh prompt for each length and reporting the median.

- No cache. A prompt sent for the first time
- GPU hit. The same prompt sent again right away
- CPU tier hit. The same prompt sent again after clearing only the GPU cache

| Prompt tokens | No cache | GPU hit | CPU tier hit |
|---|---|---|---|
| 524 | 52ms | 29ms | 37ms |
| 1,979 | 144ms | 31ms | 39ms |
| 3,914 | 266ms | 37ms | 55ms |
| 6,841 | 506ms | 40ms | 70ms |

Without a cache, TTFT grew almost in proportion to the prompt length. It is about 0.07ms per token, and 506ms at 6,841 tokens. With a GPU cache hit, it was 29\~40ms almost regardless of length, because prefill is skipped and generation starts right away.

Loading from the CPU tier fell in between, taking 8\~30ms longer than a GPU hit. It grows a little as more blocks have to be loaded, but even at 6,841 tokens it is 70ms, which is nowhere near the 506ms without a cache.

This table answered the earlier question. The prompts in the load experiment start at about 560 tokens, and at that length a cache hit saves only a little over 20ms. A 0.1 increase in hit rate works out to a few ms less per request on average, and that much was buried in run-to-run variance and could not be seen. With a 7,000-token prompt, on the other hand, a single hit saves more than 450ms. For the 5,000\~12,000-token production system prompts mentioned in Part 1, the cache hit rate directly becomes TTFT.

That said, this calculation applies the per-length measurements to the load experiment. I did not isolate and measure it under load.

## Closing thoughts

This is what I confirmed in Part 3.

| Situation | Result | Evidence |
|---|---|---|
| When the cache runs short | The hit rate drops, and the first turn of a returning conversation almost never hits | 0.76 / 0.81\~0.85 → 0.58\~0.60 / 0.75, first turn 0.03\~0.27 |
| Benefit of the precise mode | It knows exactly what was evicted, but the hit rate is the same | Predicted 0.79 versus actual 0.79, Go proxy 0.89\~0.90 versus 0.77\~0.79 |
| KV offloading | The hit rate recovers | 0.83\~0.90 when resent, first turn 0.64\~0.92 |
| Offloading and routing | The worse the routing, the more offloading makes up, but the more it has to load | Gap of about 0.19 → about 0.05, about 40,000 versus 20,000 tokens |
| Speed | Unchanged for this workload, with a larger gain the longer the prompt | 506ms / 40ms / 70ms at 6,841 tokens |

There are limitations, of course.

- The CPU tier lives inside the pod, so it disappears when the pod restarts. It does not help a freshly started pod or pods added by autoscaling. That would take a tier shared outside the pods, which I did not consider here.
- Offloading appeared to have a cost as well. In the phase that sends prefixes for the first time, with offloading on, the TTFT of the slowest requests (p99) was 416\~577ms, more than twice the figure without offloading (194\~225ms). The medians were similar. I suspect that copying newly computed blocks to CPU memory delayed some requests, but I could not confirm it.
- The per-length measurements come from sending requests one at a time to a single pod, so they may differ from behavior under load. Also, 1 of the 5 no-cache measurements at 524 tokens hit blocks from a previous run, and excluding it the median is 58ms.

### Looking back on the three parts

The question I started with was why an inference scheduler like llm-d is needed when LiteLLM already has load balancing. Here is what I confirmed over the three parts.

- Routing on the prefix raises the cache hit rate and throughput. A 400-line Go proxy was enough for this.
- What the inference scheduler adds is keeping that routing intact while pods are added and removed and the router restarts.
- When the cache runs short, routing alone is not enough, and a cache tier such as offloading fills the gap.
- I also learned that the difference becomes more meaningful when prompts are long.

These experiments used a single GPU with 16GB of VRAM and a 1.5B model, so the numbers themselves cannot be carried over as they are. But for prefix caching, cache-aware routing and KV offloading, which I had only read about in documentation, I was able to confirm with numbers which problem each one solves and how far it goes in solving it.

## References

- vLLM Documentation. *Automatic Prefix Caching*. [docs.vllm.ai](https://docs.vllm.ai/en/stable/design/prefix_caching/)
- llm-d. [llm-d.ai](https://llm-d.ai/)
- llm-d GitHub Repository. [github.com/llm-d/llm-d](https://github.com/llm-d/llm-d)
