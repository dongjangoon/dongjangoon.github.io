---
layout: single
title: "The Basics of LLM Inference"
date: 2025-11-04 22:30:00 +0900
categories: ai
tags: [llm, ai]
excerpt: "A look at how text is generated during LLM inference and the metrics used to measure its performance."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### The LLM text generation process
An LLM generates text in a two-phase process.

1. Prefill (understanding the meaning of the query)

- The input prompt is tokenized and its tokens are processed in parallel
- This is the phase that works out the intent of the user's query

2. Decode (generating the model's answer)

- Text is generated autoregressively, one token at a time
- Each generated token is appended to the context given so far and fed back into the model to generate the next token
- After generating the current token, the LLM combines the user input and the intermediate tokens to decide whether to generate the final token

→ The rules for tokenizing text differ from model to model, so token-based metrics (e.g. tokens per second) are not a good yardstick for performance.

### Key metrics for LLM performance

The following 4 metrics are used for inference speed.

1. Time to First Token (TTFT)

- Measures how soon the user sees the model's output after entering a query

2. Time Per Output Token (TPOT)

- The time it takes to generate an output token for each user

3. Latency

- The total time the model takes to generate the full response for a user
- Latency = TTFT + TPOT * number of tokens to generate

4. Throughput

- Usually the number of output tokens per second the server can generate across all users' requests

Goal: the lowest TTFT and TPOT and the highest Throughput → a model that generates text as fast as possible for as many users as possible

### The tradeoff between throughput and time per output token

Processing 16 user queries at the same time raises throughput, but TPOT gets longer.

### What to consider in LLM computation

1. How fast the model parameters can be loaded from GPU memory into the local caches/registers (of the GPU)
2. How fast the loaded data can be computed

→ Computation in the GPU's compute units is very fast, but when the GPU loads weights from memory into registers, memory bandwidth becomes the bottleneck. The following inference optimization techniques were developed to address this.

- Quantization: shrinks parameter size to reduce the memory bandwidth needed
- KV caching: avoids redundant computation
- Weight pruning: removes unnecessary parameters to reduce the amount of memory transferred
