---
layout: single
title: "vLLM and PagedAttention"
date: 2025-11-04 22:30:00 +0900
categories: ai
tags: [llm, ai, vllm]
excerpt: "A short summary of vLLM and PagedAttention."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### What is vLLM?

It is an open-source library for LLM inference and serving.

### The problem

- The main bottleneck in LLM serving is memory
- During autoregressive decoding, the LLM's input tokens produce attention key and value tensors
- These tensors are kept in GPU memory to generate the next token → KV cache
- The KV cache is large and dynamic, so fragmentation, over-reservation and the like can waste around 60-80% of memory

### The fix: PagedAttention

- The idea comes from virtual memory and paging in operating systems
- When a query becomes a contiguous run of K and V vectors, they are split into block units (pages) that each hold the same number of tokens (bytes) and stored in non-contiguous memory
- As a result there is no fragmentation, and memory is wasted only at the tail end of a sequence
- It also makes parallel queries faster
