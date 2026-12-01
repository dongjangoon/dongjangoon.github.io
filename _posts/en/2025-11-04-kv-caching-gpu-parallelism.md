---
layout: single
title: "KV Caching and GPU Parallelism in LLM Inference"
date: 2025-11-04 22:30:00 +0900
categories: ai
tags: [llm, ai, KV Cache, GPU]
excerpt: "Notes on KV caching and GPU parallelism, two important parts of LLM inference optimization."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### KV (key-value) caching

- Input/context tokens are computed only once, and their Key and Value vectors are stored at each layer
- During decode (token generation) the stored KV is loaded, so only the newly generated token is computed
- Instead of repeating the same operations in the attention mechanism, the KV values are computed and stored once
- For example, with an input of N tokens, the first token has to compute its combination with each of the preceding (N-1) tokens one by one

### KV cache memory calculation

```
# KV cache memory = seq_len * hidden_size * num_layers * 2 * 2
# 2 = K,V, 2 = fp16

# Example: LLaMA-7B
hidden_size = 4096
num_layers = 32
seq_len = 2048

kv_cache_size = 2048 * 4096 * 32 * 2 * 2 bytes = 1GB (per sequence)
```

### KV storage per layer
```
# Each layer needs its own independent KV cache
Layer 0: K[seq_len, hidden_size], V[seq_len, hidden_size]
Layer 1: K[seq_len, hidden_size], V[seq_len, hidden_size]
...
Layer 31: K[seq_len, hidden_size], V[seq_len, hidden_size]

# 32 layers in total * 2 (K, V) = 64 cache tensors
```

### The key to memory optimization
```
total_memory = kv_cache_size * max_num_seqs
```

### Why using multiple GPUs is faster

Modern LLMs have billions to trillions of parameters. Parallel processing is used to handle models of this size efficiently.

**1. Model Parallelism**
- The huge set of model parameters is split across several GPUs for storage and computation
- Each GPU is responsible for only part of the model

**2. Data Parallelism**
- The same model is replicated on several GPUs, and each GPU processes a different batch of data

**3. Tensor Parallelism**
- A specific operation (e.g. matrix multiplication) is distributed across several GPUs and processed in parallel

**4. More memory bandwidth**
- Each GPU has its own memory and bandwidth, so in theory 2 GPUs give 2x the bandwidth

### Why multiple GPUs also help reduce TTFT

**1. Faster KV cache initialization**
- Before generating the first token, the model has to initialize the KV cache for the whole context and process the input prompt
- Spreading this work across several GPUs speeds up the initial processing

**2. Parallel prompt processing**
- The tokens of the input prompt can be processed in parallel
- Spreading this work across several GPUs speeds up the initial processing

**3. Parallel processing of model layers**
- The per-layer computation for the prompt is processed in parallel
- The computation of each layer happens at the same time

**4. Faster matrix operations**
- The large matrix operations needed to generate the first token can be processed faster, which reduces the initial latency
