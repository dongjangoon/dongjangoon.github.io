---
layout: single
title: "AWQ Quantization: Why a 7B Model Runs Faster Than a 3B One"
date: 2026-01-11 00:00:00 +0000
last_modified_at: 2026-06-19
categories: [ai, infrastructure]
tags: [llm, vllm, awq, quantization, gpu, inference, memory-bandwidth, optimization]
excerpt: "An analysis of how AWQ quantization affects LLM inference performance. I explain why a 7B AWQ model is faster than a 3B FP16 model, with benchmark results to back it up."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

"A bigger model is slower" sounds intuitively obvious. Apply **quantization**, though, and that piece of common sense is turned on its head.

In this post I compare benchmarks of **Mistral 7B AWQ** and **Qwen 3B FP16** on an RTX 5070 Ti and explain how a 7B model can end up faster than a 3B model.

## What is quantization?

### The basic idea

Quantization is a technique that lowers the **precision** of a model's weights.

```
FP32 (32bit) → FP16 (16bit) → INT8 (8bit) → INT4 (4bit)
```

As precision goes down
- **Pros**: smaller model, lower memory usage, faster inference
- **Cons**: a possible small loss of accuracy

### Comparing quantization methods

| Method | Bits | Model size (for 7B) | Quality loss |
|------|-----|-------------------|----------|
| FP16 | 16bit | 14GB | None |
| INT8 | 8bit | 7GB | ~1% |
| **AWQ** | 4bit | 3.5GB | ~2-3% |
| GPTQ | 4bit | 3.5GB | ~3-5% |

### AWQ (Activation-aware Weight Quantization)

AWQ is a 4-bit quantization technique published in 2023 that preserves the important weights by **taking the activation distribution into account**.

```
Conventional quantization: quantize every weight the same way
AWQ: analyze the activation distribution → identify important channels → scale selectively

→ Minimal quality loss even at the same 4 bits
```

## Benchmark environment

### Test setup

```
GPU: RTX 5070 Ti (16GB VRAM)
CUDA: 13.1

Model A: Qwen2.5-3B-Instruct (FP16)
  - Parameters: 3B
  - Weight size: ~6GB

Model B: Mistral-7B-Instruct-v0.2-AWQ (INT4)
  - Parameters: 7B
  - Weight size: ~3.5GB
```

### VRAM usage

```
Qwen 3B FP16:
  Model weights: ~6GB
  GPU utilization: ~60%

Mistral 7B AWQ:
  Model weights: ~3.5GB
  GPU utilization: ~97%
  (the remaining space is used for the KV cache)
```

## Benchmark results

### Throughput by batch size

| Batch | Qwen 3B (FP16) | Mistral 7B (AWQ) | Difference |
|-------|---------------|------------------|------|
| 1 | 21.0 t/s | 31.1 t/s | **+48%** |
| 2 | 43.2 t/s | 59.1 t/s | +37% |
| 4 | 90.0 t/s | 115.3 t/s | +28% |
| 8 | 182.8 t/s | 231.1 t/s | +26% |
| 16 | 383.6 t/s | 447.8 t/s | +17% |
| 32 | 701.6 t/s | 777.5 t/s | +11% |

```
Throughput comparison chart:

800 ┤  ●─────● Mistral 7B AWQ
    │ ○─────○ Qwen 3B FP16
700 ┤                    ●
    │                   ○
600 ┤
    │
500 ┤              ●
    │             ○
400 ┤
    │
300 ┤        ●
    │       ○
200 ┤    ●
    │   ○
100 ┤ ●
    │○
    └────────────────────→ Batch Size
     1  2  4  8  16 32
```

### What the results show

1. **7B AWQ was faster than 3B FP16 at every batch size**
2. **The gap was largest at batch 1** (+48%)
3. The gap narrowed as the batch grew (as the workload shifted to compute-bound)

## Why is 7B AWQ faster than 3B FP16?

### What matters in a memory-bound regime

As I explained in the [previous post]({% post_url 2026-01-11-llm-inference-memory-bound %}), the decode phase of an LLM is **memory-bound**. Every time the model generates one token, it has to read all of its weights from memory.

```
Decode throughput ∝ Memory Bandwidth / model size
```

### Model size comparison

```
Qwen 3B FP16:   3B × 2 bytes = 6GB
Mistral 7B AWQ: 7B × 0.5 bytes = 3.5GB  ← half!
```

In parameter count 7B > 3B, but **the actual weight size is 3.5GB < 6GB**.

### Theoretical throughput

```
RTX 5070 Ti memory bandwidth: ~896 GB/s

Theoretical max throughput:
  Qwen 3B FP16:   896 / 6 = 149 t/s
  Mistral 7B AWQ: 896 / 3.5 = 256 t/s  ← 1.7x!

Measured (Batch=1):
  Qwen 3B FP16:   21 t/s (14% efficiency)
  Mistral 7B AWQ: 31 t/s (12% efficiency)
```

The efficiency is about the same, but because the model is smaller, the absolute throughput is higher.

### Key insight

```
┌─────────────────────────────────────────────────────────┐
│                     Key formula                         │
│                                                         │
│   Parameter count ≠ inference speed                     │
│                                                         │
│   Inference speed ∝ memory bandwidth / weight size      │
│                                                         │
│   → Shrink the weights with quantization                │
│   → and a bigger model can be the faster one            │
└─────────────────────────────────────────────────────────┘
```

## Why the gap narrows as the batch grows

### The Memory-Bound → Compute-Bound transition

```
Batch=1:  weight loading dominates → model size is decisive
Batch=32: more computation → GPU compute capacity starts to matter
```

As the batch size grows, the workload shifts to **compute-bound**, and **parameter count (the amount of computation)** matters more than model size.

```
Gap by batch:
Batch 1:  +48% (Memory-bound, the model size difference has a large effect)
Batch 4:  +28% (transition zone)
Batch 32: +11% (Compute-bound, the difference in computation could eventually reverse the ranking)
```

### What is special about INT4 computation

AWQ stores weights as INT4 but converts them to FP16 for computation at inference time.

```
Storage: INT4 (3.5GB)
Computation: INT4 → FP16 conversion → Tensor Core computation

→ Memory reads get the INT4 benefit
→ Computation is the same as FP16
```

In other words, in AWQ (W4A16) the 4 bits bring only a **memory benefit**, and the multiplications themselves run in FP16. Getting a **compute benefit** as well, by computing low precision directly in hardware, requires dedicated Tensor Cores. I plan to cover that difference (native vs emulation) and NVFP4 in detail in a separate post.

## AWQ vs GPTQ

Both are 4-bit quantization methods, but they take different approaches.

| Property | AWQ | GPTQ |
|------|-----|------|
| Quantization approach | Activation-based scaling | Layer-wise optimization |
| Calibration | Light (minutes) | Heavy (hours) |
| Quality loss | ~2-3% | ~3-5% |
| Inference speed | Fast | Similar |
| vLLM support | Native | Native |

### Using AWQ in vLLM

```bash
# Load the AWQ model
vllm serve TheBloke/Mistral-7B-Instruct-v0.2-AWQ \
  --quantization awq \
  --gpu-memory-utilization 0.90
```

### Choosing a model

```
Assuming 16GB VRAM

Conservative choice: Qwen 3B FP16
  - No quality loss
  - Plenty of KV cache headroom
  - Can handle many concurrent requests

Aggressive choice: Mistral 7B AWQ
  - Higher throughput
  - The quality of a larger model
  - Tight on VRAM (little KV cache headroom)

Balance point: 7B AWQ
  - 48% faster than 3B FP16
  - The performance of a 7B model
  - Minimal quality loss (AWQ)
```

## Conclusion

The common sense that "a bigger model is slower" **does not hold once quantization is involved**. Because LLM inference is memory-bound, **weight size** determines throughput.

Benchmark results
- **Mistral 7B AWQ (3.5GB)** was **48% faster** than **Qwen 3B FP16 (6GB)**
- The gap narrowed as the batch grew (the shift to compute-bound)
- AWQ was ahead at every batch size

Key insights
1. **Parameter count ≠ inference speed**: weight size is what counts
2. **Quantization is not a sacrifice of quality**: AWQ buys a 48% performance gain for a 2-3% loss
3. **The tighter the VRAM, the bigger the payoff from quantization**: the gain comes in the memory-bound regime

## Reference

- [AWQ: Activation-aware Weight Quantization for LLM Compression and Acceleration](https://arxiv.org/abs/2306.00978)
- [vLLM Quantization Documentation](https://docs.vllm.ai/en/latest/quantization/supported_hardware.html)
- [TheBloke's Quantized Models on Hugging Face](https://huggingface.co/TheBloke)
- [GPTQ: Accurate Post-Training Quantization for Generative Pre-trained Transformers](https://arxiv.org/abs/2210.17323)
