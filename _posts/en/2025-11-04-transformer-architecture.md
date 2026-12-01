---
layout: single
title: "Walking Through Inference in a Transformer"
date: 2025-11-04 22:30:00 +0900
categories: ai
tags: [llm, ai, transformer]
excerpt: "Notes on what happens inside a Transformer model when an LLM runs inference."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### Inference flow through the model

> Tokenizer (CPU) → Embedding Layer + Positional Encoding (not a target for GPU parallelism) → Transformer Block * N → Output Layer

**Positional Encoding**
- Gives the Transformer model the position of each token in the sequence
- Self-attention processes every token of the input sequence at once and has no notion of order
- So each token's positional encoding is added to its token embedding

### Flow inside a Transformer Block

> LayerNorm1 → Multi-Head Self-Attention → Residual connection + Add → LayerNorm2 → FeedForward Neural Network → Residual connection + Add

**LayerNorm**: normalizes the input distribution

**MHSA (Multi-Head Self-Attention)**: refines how each token relates to the other tokens within its context

0. Linear: Q, K, V (each computed separately)
1. Head split (the N attention heads are divided to match the number of GPUs), with Q, K, V projected per head
   - The new K and V values are stored in the KV cache at this step
2. Attention score computation (Q * K^T / d^1/2) * V
   - The cached K and V are loaded at this step
3. The head results computed on each GPU are combined with AllGather or Concat
4. Output projection (O), then AllReduce

**Residual connection + Add**: merges in the context information produced by attention

**FFN (FeedForward Neural Network)**
1. Linear1 (expands the embedding dimension, matrix multiplication)
2. Activation (GELU, ReLU)
3. Linear2 (reduces the embedding dimension, matrix multiplication)
4. AllReduce - optional (with tensor parallelism the matrices are split by column and each GPU runs the matrix computation above, and AllReduce sums those results)

### Output Layer

- Linear Projection
- The vocab, which was split by tensor parallelism, is put back together with an AllGather operation
- **Softmax** (computes the probability distribution of the next token)
- **Argmax** (picks the highest probability)

→ **"The first output token is generated"**

### Prefill (understanding the meaning (intent) of the query)

- The steps above run during the prefill phase
- The first output token generated this way becomes the input to the next Transformer block

### Decode (the model's answer, generating tokens repeatedly)

- The same steps run inside the Transformer block, but the early part of MHSA is slightly different
- At first only Linear Q is computed
- Head split (for Q only)
