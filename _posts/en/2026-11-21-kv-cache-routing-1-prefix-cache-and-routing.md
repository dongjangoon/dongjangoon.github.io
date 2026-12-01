---
layout: single
title: "Experimenting with KV Cache Routing (1): Prefix Cache and Routing"
date: 2026-11-21 10:00:00 +0900
categories: mlops
tags: [vllm, llm-d, kv-cache, prefix-caching, routing, llm-serving, inference, go, quantization]
excerpt: "LiteLLM already does load balancing, so I wondered why an inference scheduler like llm-d is needed on top of it, and ran experiments to see how much it actually helps. I started 3 vLLM replicas on a single RTX 5070 Ti and compared round-robin against a prefix-aware proxy written in Go. This post puts the predictions I wrote down before the experiments next to the actual results."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

I have used LiteLLM as an LLM gateway before. It lets an AI service pick a model and routes the request there, and if that model is unavailable it can fall back to another model or to an external model API. It can also load balance by latency, by token usage, or at random. Recently, an internal seminar at work gave me a chance to look at the difference between two layers, the AI gateway and the inference scheduler, with LiteLLM and llm-d as their representative examples.

At first I wondered why llm-d was needed when LiteLLM already does load balancing. If the two are used together, llm-d is presumably the one doing the actual load balancing. So does LiteLLM just end up with llm-d as its only destination, and does LiteLLM's load balancing go away?

So I looked at how each of them balances load. llm-d looks directly at the state of the model server (vLLM) pods. It sees which prefixes are in which pod's KV cache and what the queues look like. LiteLLM, on the other hand, sees values observed from the outside, such as token usage and response time. It is closer to a traditional load balancer that works from requests and responses than from the current state of the model server.

![LiteLLM gateway architecture - a request passes through authentication and budget checks, rate limiting, the router, and provider translation before going to the LLM provider](/assets/images/posts/kv-routing/litellm-architecture.png)

*Request flow through the LiteLLM gateway (source: [LiteLLM documentation](https://docs.litellm.ai/))*

![llm-d architecture - the Inference Gateway and Inference Scheduler send requests to the vLLM pods in the Inference Pool](/assets/images/posts/kv-routing/llm-d-architecture.svg)

*llm-d architecture (source: [llm-d repository](https://github.com/llm-d/llm-d))*

At company scale the two are stacked as `client → gateway → llm-d → vLLM`. In this setup you do not register the vLLM pods one by one in LiteLLM. You register a single llm-d address. From LiteLLM's point of view there is only one target to choose from, so every load balancing strategy gives the same result, and llm-d makes all the pod selection decisions. My understanding is that LiteLLM's load balancing does not go away. What remains for it is the job one level up, choosing between clusters or external APIs.

![Layers a request passes through - the request goes down from the client to the AI gateway (LiteLLM), the inference scheduler (llm-d), and the vLLM pods](/assets/images/posts/kv-routing/request-layers.png)

That was enough to convince me that the inference scheduler layer is needed.

The next question was how much it actually helps. So I ran three experiments. First, how much the cache hit rate and TTFT change just from routing on the prefix. Second, how a simple inference scheduler written in Go performs compared to llm-d. Last, I used metrics to check the performance difference between being able to reload cache evicted from the GPU through KV offloading and not being able to.

I split the write-up into three posts in that order.

| Part | Topic |
|---|---|
| Part 1 (this post) | What the prefix cache is and why routing affects it |
| Part 2 | How the Go proxy and llm-d differ |
| Part 3 | Running short of cache, and KV offloading |

In these experiments I did not use LiteLLM and looked at the scheduler layer in isolation.

As a side note, LiteLLM has a caching feature too, but it stores whole responses, which is a different thing from the KV cache this post is about. llm-d entered the CNCF Sandbox in March 2026 and reached 1.0 in October. It looks like a candidate for the standard way to serve models yourself on Kubernetes, but I think it is too early to call it that.

## Experiment setup

The GPU was a single RTX 5070 Ti 16GB, and I had to fit 3 vLLM replicas on it, so I picked a small model.

| Item | Details |
|---|---|
| GPU | 1x RTX 5070 Ti 16GB |
| OS | Windows 11 + WSL2 (AlmaLinux 9), docker-ce |
| Serving engine | 3 replicas of vLLM v0.33.0 (docker compose) |
| Model | Qwen2.5-1.5B-Instruct quantized to 4bit (W4A16, AWQ) |
| Router | Proxy written in Go (round-robin / prefix-aware) |
| Load generator | Multi-turn conversation generator written in Go |

I quantized the model with llm-compressor, which reduced the weights from 3.09GB to 1.16GB.

The 3 replicas share one GPU. With docker compose, multiple containers could use the same GPU without any extra configuration. I also had not known that time-slicing works on the 5070 Ti. For the Kubernetes experiments in part 2, I used the device plugin's time-slicing setting so that the node showed up as `nvidia.com/gpu=4`, and each pod requested one GPU. Either way, unlike MIG (which is only available on datacenter GPUs), memory is not partitioned for you, so I capped each replica with `--gpu-memory-utilization 0.22`. With all 3 running, 12.1GB of the 16.3GB of VRAM was in use, and each replica had room for 66,640 tokens of KV cache. I also checked what happens without this option. The default is 0.92, so the very first replica failed to start.

```
ValueError: Free memory on device cuda:0 (14.57/15.89 GiB) on startup is less than desired GPU memory utilization (0.92, 14.62 GiB). Decrease GPU memory utilization or reduce GPU memory used by other processes.
```

Windows display output and the like were already using a little over 1GiB, leaving 14.57GiB free. The default asked for 14.62GiB, so it was 0.05GiB short.

## Seeing the prefix cache in action

Before looking at routing, I checked how vLLM's prefix cache behaves.

When vLLM is started with `--enable-prompt-tokens-details`, the `usage` field of the response includes `cached_tokens`, which tells you how many of the prompt tokens were reused from the cache. I sent the same prompt to a single replica with curl. The system prompt was one sentence repeated 60 times, and the user message was `hello`.

| Request | prompt_tokens | cached_tokens | Time |
|---|---|---|---|
| First send | 675 | 0 | 0.196s |
| Same prompt again | 675 | 672 | 0.080s |
| Only the last character changed (`hello` → `ello`) | 675 | 656 | 0.063s |

The first request has no cache to use, so the value is 0. Sending the same prompt again serves 672 of the 675 tokens from the cache. It is 672 and not 675 because vLLM caches in blocks of 16 tokens and only caches full blocks. So the hit stops at 672, a multiple of 16.

Changing the last character gives 656, which is exactly one block (16 tokens) less than 672. Only the last block, the one containing the changed character, became unusable.

So what happens if the very first character changes?

| Request | prompt_tokens | cached_tokens |
|---|---|---|
| Original prompt (cache empty) | 675 | 0 |
| Only the first character changed to `X` | 676 | 0 |

The result was 0, even though 675 tokens had been cached just before. Changing the end still reused 656 tokens, but changing the start reuses nothing. A block's hash depends on all the blocks before it, so the cache is reused only as far as the prompt matches continuously from the start. It is a prefix cache, exactly as the name says.

This is where routing comes in. Each replica has its own cache, so a request that starts with the same system prompt still has to be computed from scratch if it lands on a replica that has never seen that prefix. In a multi-turn conversation, everything up to the previous turn is the prefix, so the loss is larger when a conversation goes to a different replica on every turn.

## A proxy written in Go

What the proxy does is simple.

1. It cuts the request's prompt into 256-byte blocks and builds a chained hash in which each block depends on the blocks before it, as vLLM does.
2. It remembers which block it sent to which replica in an LRU table.
3. When a new request arrives, it counts how many blocks from the start each replica is likely to have and scores the replicas.

The score is `2 × prefix match ratio + 1 × headroom`, where headroom is higher the fewer requests a replica has in flight. I also excluded from the candidates any replica with more than 4 in-flight requests above the least busy replica. Without this rule, every request piles onto the replica that first received the shared system prompt. The weights 2 and 1 and the threshold 4 have no real basis. They are values I picked arbitrarily at the start.

One thing to note is that this proxy does not know the actual state of vLLM's cache. It only trusts that what it sent is still there. It has no tokenizer either, so it splits blocks by bytes, not tokens. This is called approximate mode, and llm-d's approximate prefix routing works the same way. I cover the other option, precise mode, in parts 2 and 3.

## Round-robin vs. the Go proxy

### Load

I built the load generator to imitate multi-turn conversations.

- 48 conversations, 5 turns each, 8 conversations in progress at a time (240 requests)
- 4 system prompts (about 560 tokens each) shared across the conversations
- Up to 64 tokens generated per turn

The hit rate is the sum of `cached_tokens` in the responses divided by the sum of `prompt_tokens`. It is not the proxy's estimate. It is what vLLM reported as actually reused.

### Prediction

This is what I expected before running the experiment.

> Round-robin sends each request to the next replica without recognizing that, in a multi-turn conversation, the earlier turns lead into the current question, so its hit rate is low. The prefix-aware side sends the request to the replica where the earlier turns are cached, so its hit rate is high.
>
> TTFT on the first turn is similar. The prefix-aware side gets faster as the conversation accumulates.

### Results

I ran each policy 2 times, alternating the order.

| Policy | Hit rate | Throughput (tok/s) | TTFT p50 | TTFT p50, later turns |
|---|---|---|---|---|
| Round-robin | 0.71 | 749~785 | 57~59ms | 58~60ms |
| Go proxy | 0.90 | 819~827 | 53~54ms | 54~55ms |

The load generator writes a summary after each run. Here is the first run of each policy, with only some of the fields.

```json
{"label": "rr", "prompt_tokens": 198329, "cached_tokens": 141216, "actual_hit_ratio": 0.7120290023143363, "per_backend": {"v0": 80, "v1": 80, "v2": 80}}
{"label": "prefix", "prompt_tokens": 198333, "cached_tokens": 178400, "actual_hit_ratio": 0.8994973100795127, "per_backend": {"v0": 120, "v1": 60, "v2": 60}}
```

`actual_hit_ratio` is `cached_tokens` divided by `prompt_tokens`, and `per_backend` is the number of requests sent to each replica. For the same amount of prompt, the tokens reused from the cache went from about 140 thousand to about 180 thousand.

The direction matched the prediction. The hit rate rose from 0.71 to 0.90, and throughput rose as well. But the size of the effect was smaller than I expected, and two things stood out.

The first is that round-robin reached a hit rate of 0.71, even though it does not consider the cache at all. The reason was the load. The system prompt of about 560 tokens makes up most of each prompt, yet there are only 4 of them and 3 replicas, so before long every replica has all 4 cached. Wherever a request goes, the system prompt portion hits, and the only thing round-robin misses is the accumulated conversation.

The second is that the TTFT difference was only 4~5ms. The hit rates were 0.19 apart, yet TTFT barely moved, and the prediction that it would get faster as the conversation accumulated did not show up in any noticeable way either. The cause was that the prompts were very short. Compared to the production system prompts I have seen, 560 tokens is small. Once I measured TTFT separately by prompt length in part 3, I could see a larger difference.

I also checked how requests were distributed. The Go proxy sent requests to the 3 replicas as 120 / 60 / 60. Spreading 4 system prompts over 3 replicas left one replica handling 2 of them. The rule that drops a replica more than 4 requests busier than the least busy one never kicked in under this load.

Following the cache concentrates requests, and spreading them evenly throws the cache away. This is where I got a concrete feel for the fact that this is the problem an inference scheduler has to solve.

## Widening the gap

Round-robin also scored a high hit rate under the default load, so I changed the conditions to widen the gap. My prediction before the experiment was as follows.

> A longer system prompt increases cache efficiency by that much, so TTFT on the prefix-aware side becomes relatively faster. Likewise, the more turns there are, the higher the cache efficiency relative to the whole prompt.

Of these, I tested the number of turns by increasing it from 5 to 12. I did not change the system prompt length here. I checked that in part 3, where I measured TTFT by prompt length separately. What I added here was a condition that increases the number of distinct system prompts from 4 to 32. With 4, every replica quickly cached all of them, which buried the difference between policies.

| Condition | Policy | Hit rate | Throughput (tok/s) | TTFT p50, later turns |
|---|---|---|---|---|
| 12 turns | Round-robin | 0.77 | 712~733 | 64~65ms |
| | Go proxy | 0.94 | 809~814 | 52~55ms |
| 32 system prompts | Round-robin | 0.50~0.53 | 673~705 | 67~68ms |
| | Go proxy | 0.83 | 797~809 | 56~61ms |

The prediction about the number of turns held. Going to 12 turns raised the hit rate on both sides, because the longer a conversation gets, the larger the share of the prompt that has already been seen.

Increasing the number of system prompts, in contrast, lowered the hit rate on both sides (round-robin 0.71 → 0.50~0.53, Go proxy 0.90 → 0.83). With more distinct prompts, more prefixes arrive that do not match what is in the cache, so this is the expected result.

The gap widened, though. A difference of 0.19 became 0.30 or more. At 32 prompts, the difference between knowing which replica holds what and not knowing becomes visible. More variety lowers cache efficiency but makes routing more valuable.

## An unexpected result, 1 replica is faster than 3

I also ran experiments that deliberately changed the configuration to break things, and one of them produced a result I did not expect. It compares running 1 replica against running 3 on the same GPU (96 conversations, 1 run per condition).

| Concurrent conversations | 1 replica | 3 replicas, round-robin | 3 replicas, Go proxy |
|---|---|---|---|
| 8 | 1,698 tok/s | 753 | 797 |
| 24 | 3,472 tok/s | 1,788 | 2,030 |
| 48 | 3,827 tok/s | 2,775 | 3,489 |

The single replica was fastest at every level, and at a concurrency of 8 the difference was more than 2x.

My guess is that this is because the 3 replicas split the compute of one GPU. A single vLLM instance groups incoming requests into one batch, but with 3 instances the batch is split in three and they take turns on the GPU. I was not able to isolate and confirm this cause, though. Latency behaved a little differently. At a concurrency of 8, TTFT p50 was actually lower with 3 replicas (55~59ms vs. 69ms).

This result made the premise of the experiments clear. With one GPU there is no reason to add replicas, and these are not experiments about increasing throughput. They **imitate, on one GPU, a setup with multiple GPUs and one replica on each**. So the meaningful numbers are the comparisons between policies on the same 3 replicas, not the absolute throughput.

Seen that way, the figures that stand out are round-robin at 2,775 vs. the Go proxy at 3,489 tok/s at a concurrency of 48. The higher the load, the larger the throughput difference that routing made.

## Closing thoughts

Going back to the original question, here is what part 1 confirmed about the value of the inference scheduler layer.

| Question | Answer | Evidence |
|---|---|---|
| Does it raise the cache hit rate? | Yes | 0.71 → 0.90, and 0.50~0.53 → 0.83 with 32 system prompts |
| Does it raise throughput? | Yes, more so at higher load | 749~785 → 819~827 tok/s, and 2,775 → 3,489 tok/s at a concurrency of 48 |
| Does it reduce TTFT? | A little, under this load | p50 57~59 → 53~54ms |
| Does it spread requests evenly? | No | Skewed to 120 / 60 / 60 |

There are limitations, of course.

- The setup has 3 replicas sharing one GPU, so the numbers cannot be the same as in an environment with multiple GPUs.
- I ran most conditions only 2 times, and the replica count comparison only 1 time.

Having come this far, I wanted to know what llm-d does better if a Go proxy of roughly 400 lines can do this much. In [part 2]({{ site.baseurl }}{% post_url 2026-11-23-kv-cache-routing-2-go-proxy-vs-llm-d %}), I move the experiment to k3s and compare llm-d's approximate and precise modes with the Go proxy under the same load. I moved there because llm-d assumes k8s, and because I am more familiar with k8s. To give away the result, there was no difference in normal operation. The difference appeared when the router restarted or the number of pods changed.

## References

- vLLM Documentation. *Automatic Prefix Caching*. [docs.vllm.ai](https://docs.vllm.ai/en/stable/design/prefix_caching/)
- llm-d. [llm-d.ai](https://llm-d.ai/)
- LiteLLM Documentation. *Router - Load Balancing*. [docs.litellm.ai](https://docs.litellm.ai/docs/routing)
- llm-compressor. [github.com/vllm-project/llm-compressor](https://github.com/vllm-project/llm-compressor)
