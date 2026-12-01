---
layout: single
title: "Why LLM Inference Is Memory-Bound and How Batching Helps"
date: 2026-01-11 00:00:00 +0000
last_modified_at: 2026-06-19
categories: [ai, infrastructure]
tags: [llm, vllm, gpu, inference, memory-bandwidth, prefill, decode, batch, optimization]
excerpt: "Why LLM inference is memory-bound, how the prefill and decode phases differ, and how batch size affects throughput, with benchmark results from an RTX 5070 Ti."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

The first problems you run into when deploying an LLM (Large Language Model) to production are **throughput** and **latency**. GPUs are expensive, so you want a single GPU to serve as many requests as possible, but responses also have to come back quickly for the sake of user experience.

In this post I explain the **memory-bound** behavior that defines LLM inference, the difference between the prefill and decode phases, and the effect of batch size on throughput, using benchmark results I measured myself on an RTX 5070 Ti.

## Why is LLM inference memory-bound?

### Compute-Bound vs Memory-Bound

GPU workloads can be divided into compute-bound and memory-bound work as follows.

| Property | Compute-Bound | Memory-Bound |
|------|--------------|--------------|
| Bottleneck | GPU compute capacity (FLOPS) | Memory bandwidth (GB/s) |
| Characteristic | A lot of computation | A lot of data movement |
| Examples | Large matrix operations, training | LLM decode, small-batch inference |

Of the two, the main bottleneck in LLM inference is **the memory-bound decode phase**. Every time the model generates one token, it has to read all of its weights from GPU memory.

### Llama 70B on 2×H100

As a stark example, consider running the Llama 3.1 70B model (BF16) on H100s. The weights alone take 140GB, which does not fit on a single 80GB H100, so assume they are split across two cards with tensor parallelism (TP=2).
```
Model size: 70B × 2 bytes (BF16) = 140GB
GPU memory: 80GB × 2 cards = 160GB
Memory bandwidth: 3.35 TB/s × 2 cards = 6.7 TB/s

Generating 1 token:
- Memory read time: 140GB / 6,700GB/s ≈ 21ms
- Actual compute time: 140B FLOPs / (2 × 989 TFLOPS) ≈ 0.07ms

Bottleneck ratio: reading memory is 300x slower than the computation
Result: 95% of the GPU cores sit idle waiting on memory
```

This shows that no matter how much compute a GPU has, performance does not materialize if the rate of reading data from memory cannot keep up.


### How a token is generated

Generating one token in a Transformer model goes like this.

```
Input: hidden state of the previous token [1 × hidden_size]

Layer 1:
  - Q, K, V projection: [hidden × hidden] × 3 → read weights
  - Attention computation
  - FFN: [hidden × 4×hidden] + [4×hidden × hidden] → read weights

Layer 2 ~ Layer N: (same process repeated)

Output projection: [hidden × vocab_size] → read weights

→ Every weight in every layer has to be read in sequence
```

Take a 3B-parameter model (FP16) as an example.

```
Parameter count: 3B = 3,000,000,000
FP16 size: 3B × 2 bytes = 6GB

Generating 1 token = reading 6GB of memory + a comparatively small amount of computation
```

### Arithmetic Intensity

**Arithmetic intensity** is a metric that expresses the amount of computation relative to the amount of memory transferred.

```
AI = FLOPs / Bytes Transferred

Decode phase: AI ≈ 1-2 (very low → memory-bound)
Prefill phase: AI ≈ tens to hundreds (high → compute-bound)
```

The decode phase reads the same amount of weights but does very little computation. It is the difference between running a matrix operation over 100 tokens and running a vector operation over 1 token.

## Prefill vs decode

LLM inference is split into two phases.

### The prefill phase

- **Purpose**: process the entire input prompt in one pass
- **Behavior**: compute-bound
- **Operation**: matrix × matrix (large-scale parallel computation)

```
Input: "Please explain microservice architecture" (100 tokens)

Processing: [100 × hidden] × [hidden × hidden] = large matrix operation
Output: KV cache created (K and V vectors stored)
```

### The decode phase

- **Purpose**: generate tokens one at a time, sequentially
- **Behavior**: memory-bound
- **Operation**: vector × matrix (little computation)

```
Input: 1 previously generated token

Processing: [1 × hidden] × [hidden × hidden] = vector-matrix operation
Output: 1 next token generated
```

### Benchmark results (RTX 5070 Ti + Qwen 3B)

| Prompt tokens | TTFT (Prefill) | Decode time | Prefill throughput | Decode throughput |
|------------|----------------|-------------|---------------|--------------|
| 168 | 0.068s | 3.53s | 2,461 t/s | 24.9 t/s |
| 823 | 0.058s | 3.36s | 14,071 t/s | 26.6 t/s |
| 3,312 | 0.067s | 3.36s | 49,109 t/s | 27.1 t/s |

Key findings.

1. **TTFT (Time To First Token)** stayed flat at ~0.06 seconds, almost independent of prompt length
2. Prefill throughput: 2,461 → 49,109 t/s (a 20x increase)
3. Decode throughput: flat at ~27 t/s

The RTX 5070 Ti has plenty of compute headroom for a 3B model, so prefill finishes quickly. Decode, on the other hand, is limited by memory bandwidth and runs at a constant speed.

## The effect of batch size

### Sharing weight loading

The point of batching is that **multiple requests share one pass of weight loading**.

```
Batch=1:  read 6GB of weights once → generate 1 token (inefficient)
Batch=32: read 6GB of weights once → generate 32 tokens at once (32x more efficient!)
```

### Benchmark results (RTX 5070 Ti + Qwen 3B FP16)

| Batch Size | Throughput (t/s) | Estimated BW utilization | Batch efficiency |
|------------|--------------|---------------|----------|
| 1 | 21.0 | 14% | baseline |
| 2 | 43.2 | 29% | 2.1x |
| 4 | 90.0 | 60% | 4.3x |
| 8 | 182.8 | 122% | 8.7x |
| 16 | 383.6 | 257% | 18.3x |
| 32 | 701.6 | 470% | 33.4x |

```
Throughput growth curve:

       ↑ Throughput (tokens/sec)
   800 ┤                            ●  (Batch 32: 702)
       │                        ●
   600 ┤
       │
   400 ┤                ●  (Batch 16: 384)
       │
   200 ┤        ●  (Batch 8: 183)
       │    ●  (Batch 4: 90)
   100 ┤●  ●
       │1  2
       └──────────────────────────────→ Batch Size
```

### Why utilization exceeds 100%

The simple estimate `throughput × model_size` assumes that every token reads the full set of weights, but in practice several things break that assumption.

1. **GPU L2 cache effect**: frequently accessed weights stay in the 48MB L2 cache
2. **Batched computation efficiency**: a larger batch → grouped into matrix operations → higher Tensor Core utilization
3. **Weight reuse**: multiple requests in a batch share the same weights

### The Memory-Bound → Compute-Bound transition point

The rate at which throughput grows with batch size shows where the transition happens.

```
Batch 1→2:   21 → 43 t/s  (+105%)  ← nearly 2x = Memory-bound
Batch 2→4:   43 → 90 t/s  (+109%)  ← nearly 2x = Memory-bound
Batch 4→8:   90 → 183 t/s (+103%)  ← transition point
Batch 16→32: 384 → 702 t/s (+83%)  ← under 2x = shifting to Compute-bound
```

| Property | Memory-Bound | Compute-Bound |
|------|--------------|---------------|
| Utilization | Below 100% | Above 100% |
| When the batch doubles | Throughput ~2x | Throughput < 2x |

## What this means in practice

### Continuous batching in vLLM

vLLM manages batch size dynamically through **continuous batching**.

```
Time →
Req1: ████████ (done)
Req2: ████████████████ (done)
Req3: ████████████ (done)
Req4:     ████████████████ (added as soon as Req1 finishes)
Req5:         ████████████ (added as soon as Req3 finishes)

→ The batch stays as large as possible even when requests arrive irregularly
→ Memory bandwidth efficiency is maximized
```

### Theoretical maximum throughput

```
RTX 5070 Ti memory bandwidth: ~896 GB/s
Qwen2.5-3B model size: ~6GB (FP16)

Theoretical max for a single request: 896 / 6 = 149 tokens/s
Measured (Batch=1): 21 tokens/s (14% utilization)
→ Real efficiency drops because of cache misses, overhead, and so on
```

The higher a GPU's memory bandwidth, the better its decode performance.

```
RTX 5070 Ti (896 GB/s)  → ~27 t/s
A100 (2,039 GB/s)       → ~60 t/s
H100 (3,350 GB/s)       → ~100 t/s
```

## Conclusion

In LLM inference, **the decode phase is memory-bound**, because generating each token requires reading all of the model's weights from memory. Once you understand this, it becomes clear why batching matters and why quantization improves performance.

Key insights

1. **Prefill is compute-bound, decode is memory-bound**: the bottleneck differs by phase even on the same GPU
2. **Larger batch size = higher throughput**: sharing weight loading makes better use of memory bandwidth
3. **Continuous batching in vLLM**: dynamic batching keeps efficiency at its maximum at all times


## Reference

- [vLLM: Easy, Fast, and Cheap LLM Serving](https://docs.vllm.ai/en/latest/)
- [Efficient Memory Management for Large Language Model Serving with PagedAttention](https://arxiv.org/abs/2309.06180)
- [NVIDIA GPU Architecture](https://developer.nvidia.com/cuda-gpus)
