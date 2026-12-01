---
layout: single
title: "Experimenting with KV Cache Routing (2): Go Proxy and llm-d"
date: 2026-11-23 22:00:00 +0900
categories: mlops
tags: [vllm, llm-d, kv-cache, prefix-caching, routing, llm-serving, inference, kubernetes, k3s, go]
excerpt: "I moved the Go proxy from part 1 to k3s and compared it with llm-d's approximate and precise modes under the same load. In steady state all three had nearly the same cache hit rate. The differences showed up when I restarted the router or changed the number of pods."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In [part 1]({{ site.baseurl }}{% post_url 2026-11-21-kv-cache-routing-1-prefix-cache-and-routing %}), I built a Go proxy that routes on the prompt prefix and compared it with round-robin. The cache hit rate rose from 0.71 to 0.90, and the throughput gap widened as the load went up.

That left me with a question. If a proxy of about 400 lines gets this result, what does an inference scheduler like llm-d do better? So this time I moved the experiment to k3s and compared the Go proxy and llm-d under the same load, on top of the same vLLM pods.

To give the result first, the cache hit rate in steady state was nearly the same. The differences showed up when I restarted the router and when I changed the number of pods, which are the things that actually happen in operation.

## Moving to k3s

For the environment I used a k3s cluster (1 node) that was already running on my home PC. The GPU is the same single RTX 5070 Ti as in part 1.

Kubernetes counts GPUs as whole numbers, so if a node has only 1 `nvidia.com/gpu`, only one pod that requests a GPU can be scheduled. I therefore used the time-slicing setting of the NVIDIA device plugin so that the node shows up with `nvidia.com/gpu=4`. Time-slicing is a software setting in which the device plugin reports an inflated GPU count, and unlike MIG it does not partition memory. So, as in part 1, I capped each vLLM instance with `--gpu-memory-utilization=0.22`.

The setup I deployed on top of that is as follows.

| Component | Details |
|---|---|
| vLLM | StatefulSet with 3 replicas (`vllm-0`, `vllm-1`, `vllm-2`), v0.33.0 |
| Round-robin | Go proxy (`-policy=rr`) |
| Go proxy | The prefix-aware proxy from part 1 (`-policy=prefix`) |
| llm-d approximate | llm-d v1.0.0, approximate prefix routing |
| llm-d precise | llm-d v1.0.0, precise prefix routing |

All four routers pointed at the same 3 vLLM pods, and I sent load through only one router at a time. Before each run I cleared vLLM's prefix cache and restarted the router so that its index started empty as well.

I installed llm-d with the standalone chart. In this setup Envoy runs as a sidecar to the router (the Endpoint Picker), and the list of pods is managed through a resource called `InferencePool`. There is also a gateway chart, but it would have required upgrading the cluster's Gateway API and istio versions, so I did not choose it.

### Approximate and precise

llm-d has two modes of prefix routing.

| | Approximate | Precise |
|---|---|---|
| How it knows where the cache is | The router remembers where it sent each request | It subscribes to the KV cache events that vLLM emits |
| Tokenization | None | Tokenizes every request through vLLM's render endpoint |
| Settings required on vLLM | None | `--kv-events-config`, `--enable-scale-out`, `--block-size=64` |

Approximate mode works on the same principle as the Go proxy from part 1. It sent the request there, so it trusts that the cache is there. Precise mode, in contrast, receives the events that vLLM publishes over ZMQ whenever it stores or removes a block, and builds an index of which blocks actually live on which pod. ZMQ (ZeroMQ) is the messaging library that came up in [an earlier post]({{ site.baseurl }}{% post_url 2026-02-08-vllm-async-scheduling %}) on vLLM's architecture as the channel between the API server and the EngineCore process. Here it is used to send cache events out of the pod to the router.

To use precise mode, I had to set vLLM's block size to 64 tokens, the same as the router's configuration. The docker compose experiment in part 1 used the default of 16 tokens, so the numbers in part 1 and part 2 cannot be compared with each other. Every comparison in this post is between values measured on k3s under the same conditions.

There was also one value I had to set for my environment when installing llm-d. llm-d's prefix filter concentrates requests on the pods that hold the cache, but if too many requests are queued on such a pod, it relaxes the filter, gives up the cache, and allows the request to go to other pods too. It judges how backed up a pod is by its estimated TTFT, and it computes the estimated TTFT by dividing the number of tokens the pod is processing by the number of tokens it can prefill per second. That prefill tokens-per-second figure is `peakPrefillThroughput`.

The value depends on the model and the GPU, and the one in the guide is for Qwen3-32B on an H100, so I measured it again in this environment. When I sent an uncached 8,000-token prompt to a single pod, the median TTFT was 390ms, so 8,000 divided by 0.39 seconds gives about 20,500 tokens per second. For reference, I left `maxTTFTPenaltyMs`, the threshold for giving up the cache, at its default of 18,000ms. This means the filter is relaxed only when the estimated TTFT of the pod with the cache is more than 18 seconds longer than that of the other pods. TTFT in this experiment was a few hundred ms at most, so this behavior most likely never triggered.

## Comparing the four routers

First I sent the same default load as in part 1 (48 conversations, 5 turns, a concurrency of 8, 4 system prompts), and a load with the number of system prompts raised to 32. I ran each condition 2 times, changing the order between runs.

| Load | Policy | Hit rate | Throughput (tok/s) | TTFT p50 |
|---|---|---|---|---|
| Default | Round-robin | 0.65\~0.66 | 725\~733 | 65\~66ms |
| | Go proxy | 0.85 | 756\~778 | 62\~63ms |
| | llm-d approximate | 0.84 | 764\~776 | 61\~64ms |
| | llm-d precise | 0.85 | 757\~767 | 69\~70ms |
| 32 system prompts | Round-robin | 0.47\~0.49 | 668\~688 | 76\~77ms |
| | Go proxy | 0.79 | 763\~770 | 67\~70ms |
| | llm-d approximate | 0.79 | 759\~772 | 71\~77ms |
| | llm-d precise | 0.79 | 755\~762 | 76\~87ms |

The three cache-aware routers had nearly the same hit rate, and with 32 system prompts all three came out at exactly 0.79. Only round-robin was lower, at 0.47\~0.49.

I was a little surprised that precise mode did not have a higher hit rate than approximate mode, but on reflection there is nothing for approximate mode to get wrong under this load. The cache has plenty of room, so no blocks are evicted, and the pods stay up, so the cache is still where the request was sent. I set up the situations where approximate mode is wrong separately, later in this post.

## Raising the load

A concurrency of 8 does not saturate the GPU, so I increased the number of conversations to 96 and raised the number of concurrent conversations to 24 and 48.

| Concurrent conversations | Policy | Hit rate | Throughput (tok/s) | TTFT p50 | TTFT p99 |
|---|---|---|---|---|---|
| 24 | Round-robin | 0.71 | 1,684\~1,729 | 88\~89ms | 310\~324ms |
| | Go proxy | 0.84\~0.85 | 1,976\~2,009 | 106\~111ms | 245\~254ms |
| | llm-d approximate | 0.83 | 1,857\~1,896 | 92\~103ms | 350\~352ms |
| | llm-d precise | 0.85 | 1,945\~1,957 | 123\~128ms | 344\~346ms |
| 48 | Round-robin | 0.69 | 2,436\~2,440 | 132\~150ms | 464\~472ms |
| | Go proxy | 0.84 | 3,179\~3,203 | 170\~189ms | 365\~377ms |
| | llm-d approximate | 0.82 | 2,865\~2,962 | 137\~180ms | 544\~576ms |
| | llm-d precise | 0.85 | 3,000\~3,046 | 166\~217ms | 542\~559ms |

With the load raised, the routers separated on throughput. At a concurrency of 48, round-robin stayed at 2,440 tok/s, while the three cache-aware routers reached 2,865\~3,203 tok/s. Among those three the order was Go proxy, llm-d precise, llm-d approximate, and I did not expect the Go proxy to come out on top. llm-d's router is also written in Go, so the language is not the difference. The two differ in the criteria they use to spread requests based on load, and in llm-d a request passes through Envoy and several plugins, but I could not isolate which of these had an effect. These are also results from only 2 runs per condition, so they are not enough to say that the Go proxy is faster than llm-d.

There are two more results I could not explain. The first is that the TTFT p50 of precise mode tended to be the highest (123\~128ms at a concurrency of 24). This may be the cost of asking vLLM to tokenize every request, but I did not measure it separately. The second is that at a concurrency of 24, round-robin had the lowest TTFT p50 at 88\~89ms and yet the lowest throughput. I did not find the cause of this either.

## Restarting only the router

From here on, I set up situations where approximate mode gets it wrong. The first is a router restart. After filling the cache with the 32-system-prompt load, I left vLLM as it was, restarted only the router, and sent the same conversations again. vLLM's cache is still alive, and only the router's memory is gone.

| Policy | First-turn hit rate | Overall hit rate |
|---|---|---|
| Go proxy | 0.71 | 0.86 |
| llm-d approximate | 0.53\~0.63 | 0.83\~0.85 |
| llm-d precise | 0.91 | 0.90 |

The difference appeared on the first turn of each conversation. Precise mode held at 0.91, while the Go proxy dropped to 0.71 and llm-d approximate to 0.53\~0.63.

In approximate mode, the record of where requests were sent exists only in the router's memory, so a restart makes it forget everything about what is on which pod. As a result, some first turns go to a pod that does not have the cache. Precise mode, on the other hand, subscribes to the events of the vLLM pods again after the restart, receives the events that vLLM has kept in its buffer from the beginning through the replay socket, and rebuilds the index. The router knows where the cache is even after it dies and comes back.

From the second turn on, however, the three were the same again (0.85\~0.92). Approximate mode builds its record back up as it sends the first turns. So the difference in overall hit rate was about 0.04\~0.07. The effect of a router restart can be said to be limited to the requests right after the restart.

For reference, round-robin's first-turn hit rate in the same experiment came out high, at 0.87\~0.91. This is because round-robin spread every prefix evenly across the three pods while the cache was being filled, not because its routing was good.

## Changing the number of pods

The second is a change in the number of pods. After filling the cache with 3 pods, I left the router running, scaled the StatefulSet down to 2, and then scaled it back up to 3. The `vllm-2` that came back has the same name but is a new pod with an empty cache. I ran this experiment only 1 time per policy.

### From 3 to 2

| Policy | Requests | Errors | Hit rate | Requests per pod (vllm-0 / 1) |
|---|---|---|---|---|
| Go proxy | 180 | 15 | 0.89 | 90 / 75 |
| llm-d approximate | 240 | 0 | 0.86 | 125 / 115 |
| llm-d precise | 240 | 0 | 0.86 | 115 / 125 |

Only the Go proxy produced errors, 15 of them, all 502. The Go proxy takes its backend list as arguments at startup and keeps it fixed, so it kept sending requests to the `vllm-2` that no longer existed. The load generator stops a conversation at the point where it hits an error, so the total number of requests was also 180 rather than 240.

The per-request records left by the load generator show that all 15 errors were requests sent to the missing `vllm-2` (`v2`).

```json
{"conv":5,"turn":1,"backend":"v2","status":502,"err":"HTTP 502","ttft_ms":0,"total_ms":0,"prompt_tokens":0,"cached_tokens":0,"completion_tokens":0}
{"conv":1,"turn":1,"backend":"v2","status":502,"err":"HTTP 502","ttft_ms":0,"total_ms":0,"prompt_tokens":0,"cached_tokens":0,"completion_tokens":0}
```

llm-d, in contrast, had no errors. It follows pod changes through `InferencePool`, so when `vllm-2` disappeared it redistributed requests across the two remaining pods.

### Back to 3

| Policy | Errors | Hit rate | Hit rate predicted by the router | Requests per pod (vllm-0 / 1 / 2) |
|---|---|---|---|---|
| Go proxy | 0 | 0.86 | 0.93 | 90 / 75 / 75 |
| llm-d approximate | 0 | 0.90 | 0.90 | 125 / 115 / 0 |
| llm-d precise | 0 | 0.90 | 0.90 | 115 / 125 / 0 |

Once the pod was back, the Go proxy's errors went away, but a different problem appeared. The Go proxy sent 75 requests to the new, empty `vllm-2`. Its record of requests sent to the old `vllm-2` was still there, so it believed that the new pod with the same name had the cache too. The proxy predicted a hit rate of 0.93, the actual value was 0.86, and the first-turn hit rate fell to 0.71.

llm-d, in both approximate and precise mode, sent not a single request to the new pod and held a hit rate of 0.90. The hit rate predicted by the router was also 0.90, the same as the actual value, so it appears that approximate mode was not still trusting its record for the pod that had disappeared.

### Is the new pod left unused?

Still, 0 requests to the new pod looked a little odd. If no requests go to a pod after scaling up, there is no point in scaling up. So I sent a new set of conversations with prefixes the routers had never seen.

| Policy | Hit rate | Requests per pod (vllm-0 / 1 / 2) |
|---|---|---|
| llm-d approximate | 0.79 | 85 / 75 / 80 |
| llm-d precise | 0.91 | 85 / 75 / 80 |

This time `vllm-2` also received 80 requests. The new pod had not been left out of the pool. The earlier conversations had simply been kept on the pods that held their cache. The effect I saw in part 1, where following the cache concentrates requests on one side, appeared here in the same way. Under a cache-following policy, adding pods does not move the load of existing conversations to the new pod.

The precise hit rate in this table is high, at 0.91, because of the order of the runs. I sent the conversations through the approximate router first and then right away through the precise router, so the cache was already populated. This is not a comparison under equal conditions, but it did confirm that precise mode knows, through events, about cache that another router created.

## Closing thoughts

Here is what I confirmed in part 2 about how the Go proxy and llm-d differ.

| Situation | Result | Evidence |
|---|---|---|
| Cache hit rate in steady state | Same | 0.84\~0.85 under the default load, all three at 0.79 with 32 system prompts |
| Throughput under high load | The three cache-aware routers are higher than round-robin. The cause of the order among the three is unconfirmed | 2,440 vs. 2,865\~3,203 tok/s at a concurrency of 48 |
| Overhead of the Envoy hop | Unclear | Go proxy 38\~42ms vs. llm-d 41\~46ms |
| Right after a router restart | Only precise holds | First turn 0.91 vs. 0.71 and 0.53\~0.63 |
| When pods are removed | Only the Go proxy has errors | 15 errors with status 502 |
| When pods are added back | Only the Go proxy sends to the empty pod | Predicted 0.93 vs. actual 0.86 |

Of these, the overhead of the Envoy hop is something I measured in addition, because I wanted to know how much one extra hop matters. I sent requests one at a time to compare only the paths. TTFT was about 22\~37ms when calling vLLM directly, 38\~42ms through the Go proxy, and 41\~46ms through llm-d with Envoy. The llm-d path is slightly higher, but two measurements under the same condition also differed by up to 15ms, so it is unclear whether this difference comes from the hop.

Routing on the prefix can itself be done in 400 lines, and at this scale its accuracy was the same as llm-d's. Even so, there are reasons to use llm-d.

- When pods are added or removed, it follows the list through `InferencePool`, so it does not send requests to a pod that is gone.
- It does not mistake an empty pod that came back under the same name for one that has the cache.
- In precise mode, it finds out where the cache is again even after the router restarts.

These things happen every day when you run serving on Kubernetes, and I expect that implementing them yourself would take far more work than the prefix matching.

There are limitations, of course.

- As in part 1, 3 pods share a single GPU.
- I ran the four-router comparison and the restart experiment only 2 times each, and the pod count experiment only 1 time each.
- I ran only 1 llm-d router. I did not look at the behavior with multiple routers.
- I did not try other llm-d features such as disaggregated serving, which separates prefill and decode.

One more thing remains. In this experiment the cache had plenty of room, so no blocks were evicted, and that is why the difference between approximate and precise mode was visible only right after a restart. In [part 3]({{ site.baseurl }}{% post_url 2026-11-24-kv-cache-routing-3-cache-pressure-and-kv-offloading %}), I will shrink the GPU cache on purpose so that prefixes get evicted, and see what changes when I turn on KV offloading, which moves evicted cache to CPU memory.

## References

- llm-d. [llm-d.ai](https://llm-d.ai/)
- llm-d GitHub Repository. [github.com/llm-d/llm-d](https://github.com/llm-d/llm-d)
- Gateway API Inference Extension. [github.com/kubernetes-sigs/gateway-api-inference-extension](https://github.com/kubernetes-sigs/gateway-api-inference-extension)
- NVIDIA k8s-device-plugin. *Shared Access to GPUs (Time-Slicing)*. [github.com/NVIDIA/k8s-device-plugin](https://github.com/NVIDIA/k8s-device-plugin)
- vLLM Documentation. *Automatic Prefix Caching*. [docs.vllm.ai](https://docs.vllm.ai/en/stable/design/prefix_caching/)
