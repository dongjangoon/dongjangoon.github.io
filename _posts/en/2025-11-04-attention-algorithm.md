---
layout: single
title: "The Attention Algorithm"
date: 2025-11-04 22:30:00 +0900
categories: ai
tags: [llm, ai, attention]
excerpt: "Notes on the Attention algorithm, the backbone of LLMs."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

### What is the Attention mechanism?

It is a mechanism that automatically learns which information to **attend** to.

### What Q, K, and V mean

**Query(Q) - the question**
```
# What am I looking for right now?
query = "The cat"  # the token currently being processed
-> I want to find information related to the cat
```

**Key(K) - the index**
```
# What information does each position hold?
keys = ["animal", "fluffy", "meow", "house", "cat food"]  # features of each token
-> the topic or characteristic of each position
```

**Value(V) - the actual content**
```
# What information is actually passed along?
values = [animal_info, fur_info, sound_info, place_info, food_info]  # actual meaning
-> the "actual content" of each position
```

### How Attention is computed

**1. Similarity computation**
```
# Similarity between Query and Key (dot product)
scores = Q @ K.T  # similarity between Q and each K
-> which of ["animal", "fluffy", "meow"] should "The cat" attend to
```

**2. Conversion to probabilities**
```
# Build a probability distribution with Softmax
attention_weights = softmax(scores / sqrt(d_k))
-> [0.1, 0.3, 0.6] -> 60% attention on "meow"
```

**3. Information extraction**
```
# Final output as a weighted sum
output = attention_weights @ V
-> 0.1 * animal_info + 0.3 * fur_info + 0.6 * sound_info
```

### Multi-Head Attention
```
# Run several attentions in parallel
head_1: attends to grammatical relations  # subject-verb
head_2: attends to semantic relations  # cat-meow
head_3: attends to positional relations  # adjacent tokens
```

**Combine the results of all heads**
```
final_output = concat(head_1, head_2, head_3) @ W_o
```

- **head**: one of the units Attention is divided into, each processing the input from its own independent viewpoint

### Self-Attention vs Cross-Attention

**Self-Attention (within the same sequence)**
```
Q, K, V = all generated from the same input sentence
```

**Cross-Attention (between different sequences)**
```
Q = decoder (the sentence to translate)
K, V = encoder (the source sentence)
```
