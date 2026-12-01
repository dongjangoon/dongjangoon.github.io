---
layout: single
title: "vLLM Internals: CPU Scheduling, the GPU Forward Pass, and Async Scheduling"
date: 2026-02-08 10:00:00 +0900
last_modified_at: 2026-02-18
categories: mlops
tags: [vllm, llm-serving, gpu, cuda, inference, scheduling, async-scheduling, paged-attention, continuous-batching]
excerpt: "Why do we need vLLM? An LLM is just a function that takes tokens and returns logits, so when thousands of users send requests at once, who builds the batches, manages memory, and keeps the GPU busy? This post looks inside vLLM V1, from the role of a serving engine to the split between CPU scheduling and the GPU forward pass and the pipeline structure of async scheduling."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

`vllm serve meta-llama/Llama-3.3-70B-Instruct --tensor-parallel-size 4`

Anyone who has used vLLM knows this command. One line brings up a 70B-parameter model and it starts handling thousands of concurrent requests.

But what exactly happens inside? Most of us know that "a request comes in and the model generates tokens." Far fewer can explain precisely how the CPU and the GPU divide the work, why asynchronous scheduling raises throughput, or why the Python GIL is a problem and how vLLM gets around it.

In this post I work through these questions one at a time, based on the official vLLM documentation, the source code, and design documents from core contributors. I start with the basic reason a serving engine is needed, then cover the split between CPU scheduling and the GPU forward pass, and finish with the pipeline structure of async scheduling.

## Why a serving engine is needed

### An LLM by itself is just a "function"

An LLM (Llama, DeepSeek, and so on) is at its core a single `torch.nn.Module`. It is a pure mathematical function that takes input tokens and returns the probability distribution (logits) of the next token.

```python
# What the LLM itself does (drastically simplified)
logits = model(input_ids, positions, kv_cache)
next_token = sample(logits)
```

That is all there is. The model knows nothing about who sent the request, how much GPU memory is left, or whether other requests are waiting. Supplying that information to the model and running it under the best possible conditions is the job of the serving engine.

### What if you serve directly with HuggingFace transformers?

What happens if you skip the serving engine and call `model.generate()` from `transformers` directly?

```python
# Naive serving (without a serving engine)
for request in requests:
    output = model.generate(request.input_ids, max_new_tokens=256)
    # The next request is handled only after the current one finishes
```

This approach has three fundamental problems.

**Problem 1: wasted GPU utilization**

In the decode phase, the GPU reads the model's entire set of weights (tens of GB) from memory to generate a single token. Most of the GPU's compute units (Tensor Cores) sit idle while this happens, because the bottleneck is waiting for data to move from HBM to the SMs (Streaming Multiprocessors). The workload is memory-bandwidth bound.

If tokens from several requests are batched together, N tokens can be generated at once for the same memory loading cost. Processing one request at a time gives up that advantage entirely.

**Problem 2: no memory management**

Each request accumulates KV cache for every token it generates. Request A may be 100 tokens and request B 5000 tokens. Statically preallocating memory for the maximum length wastes a great deal in most cases. If there is too little, on the other hand, the service goes down with an OOM (Out of Memory).

**Problem 3: the inefficiency of static batching**

With static batching, the next batch starts only after every request in the current batch has finished. Short requests that have already finished generating keep holding GPU resources while they wait for the long ones.

### What the serving engine is responsible for

A serving engine (vLLM, SGLang, and others) handles **all of the orchestration** between the model and the outside world. Its territory is clearly separated from what the model itself does.

```
[User requests] → [Serving engine] → [Model]
                  │                    │
                  │  ┌─────────────┐   │  ┌──────────────┐
                  │  │ API Server  │   │  │ torch.nn.    │
                  │  │ Scheduler   │   │  │ Module       │
                  │  │ KV Cache Mgr│   │  │ (Attention,  │
                  │  │ Tokenizer   │   │  │  FFN etc.)   │
                  │  │ Sampler     │   │  │              │
                  │  │ Batching    │   │  │ GPU Kernels  │
                  │  │ Memory Mgr  │   │  │ (FlashAttn,  │
                  │  │ Parallelism │   │  │  PagedAttn)  │
                  │  └─────────────┘   │  └──────────────┘
```

The concrete responsibilities on each side are as follows.

| Area | Serving engine (vLLM) | LLM |
|-----|-----------------|---------|
| Scheduling | Decides which requests to process, how many tokens each, and in what order | Not involved |
| Memory | Allocates and frees KV cache blocks dynamically with PagedAttention | Only reads and writes KV according to the block table it is given |
| Batching | Adds and removes requests dynamically with continuous batching | Computes on whatever batch it receives |
| Parallelism | Creates TP/PP/EP workers and coordinates their communication | Loaded with its weights already sharded |
| Tokenization | Converts text ↔ token IDs | Takes only token IDs as input |
| Sampling | Applies temperature, top-p, top-k, guided decoding | Outputs only logits |
| API | Provides OpenAI-compatible HTTP/gRPC endpoints | None |

![vLLM LLM Engine structure](/assets/images/posts/vllm/vllm_llm_engine.png)

The key point is that **the model only performs the pure function "tokens of this batch → logits"**, and all the orchestration before and after it belongs to the serving engine. This is why the throughput gap between calling `generate()` from `transformers` directly and using vLLM is typically 5x to 20x.

## vLLM V1 architecture overview

With the role of the serving engine in place, here is the overall architecture of vLLM V1. It helps to see where each component sits relative to CPU scheduling and the GPU forward pass.

```
┌──────────────────────────────────────────────────────┐
│  Process 1: API Server / AsyncLLM                    │
│                                                      │
│  ┌────────────────┐  ┌──────────────┐                │
│  │ HTTP Server    │  │ Tokenizer /  │                │
│  │ (FastAPI)      │  │ Detokenizer  │                │
│  └───────┬────────┘  └──────────────┘                │
│          │                                           │
│          │ ZeroMQ IPC                                │
└──────────┼───────────────────────────────────────────┘
           │
           ▼
┌──────────────────────────────────────────────────────┐
│  Process 2: EngineCore                               │
│                                                      │
│  ┌────────────────────────────────────────────┐      │
│  │  Scheduler                                  │      │
│  │  ├─ waiting queue (new prefill requests)    │      │
│  │  ├─ running queue (decoding requests)       │      │
│  │  ├─ KVCacheManager                          │      │
│  │  │   └─ free_block_queue (free KV blocks)   │      │
│  │  └─ StructuredOutputManager (FSM)           │      │
│  └────────────────────────────────────────────┘      │
│                                                      │
│  ┌────────────────────────────────────────────┐      │
│  │  ModelExecutor                              │      │
│  │  └─ Manages workers, triggers forward pass  │      │
│  └────────────────────────────────────────────┘      │
└──────────────────────────────────────────────────────┘
           │
           ▼
┌──────────────────────────────────────────────────────┐
│  Processes 3 to N: GPU Workers                       │
│                                                      │
│  Worker 0 (GPU 0)     Worker 1 (GPU 1)     ...       │
│  ┌───────────────┐   ┌───────────────┐              │
│  │ ModelRunner    │   │ ModelRunner    │              │
│  │ ├─ InputBatch │   │ ├─ InputBatch │              │
│  │ ├─ Model      │   │ ├─ Model      │              │
│  │ │  (nn.Module)│   │ │  (nn.Module)│              │
│  │ └─ CUDA Graphs│   │ └─ CUDA Graphs│              │
│  └───────────────┘   └───────────────┘              │
└──────────────────────────────────────────────────────┘
```

The central design decision in vLLM V1 is to **split each role into its own process**. The API Server, EngineCore, and GPU Workers each run as independent processes. I cover why this split is necessary in the Python GIL section below.

![vLLM V1 Process Architecture (TP=4)](/assets/images/posts/vllm/vllm_v1_process_architecture_tp4.png)

## Engine Step: CPU scheduling and the GPU forward pass

To generate tokens, vLLM runs two core tasks on every **engine step**.

```
[Engine Step N]
  ├── (1) CPU scheduling   → runs on the CPU
  └── (2) GPU Forward Pass → runs on the GPU
```

### CPU scheduling: "what do we process in this step?"

CPU scheduling refers to the whole process in which **the CPU decides which requests to process in this step and how much of each**. It includes the following work.

**a) The Scheduler's batching decision**

The vLLM V1 scheduler represents its scheduling result as a dictionary of the form `{request_id: num_tokens}`. This one simple representation covers chunked prefill, prefix caching, and speculative decoding.

```
Scheduler behavior:

1. Walk the running queue (requests already decoding)
   ├── Decide the number of new tokens for each request (usually 1)
   ├── Call KVCacheManager.allocate_slots()
   └── Deduct from the token budget

2. Walk the waiting queue (new prefill requests)
   ├── As much as can be allocated within the token budget
   ├── Call KVCacheManager.allocate_slots()
   ├── Move the request from waiting → running
   └── Deduct from the token budget

Result: {req_1: 1, req_2: 1, req_3: 128, req_4: 1}
         ↑ decode    ↑ decode    ↑ prefill     ↑ decode
```

The scheduler processes **decode requests first**, to protect the latency of requests already in progress. The policy can be either FCFS (first come, first served) or Priority.

**b) Input preparation (prepare_inputs)**

Once scheduling is done, the CPU assembles the tensors that will be handed to the GPU.

```
prepare_inputs steps:

1. Build input_ids
   [req_1's token][req_2's token][req_3's 128 tokens][req_4's token]
   → flatten the tokens of all requests into one

2. Compute positions
   [500][300][0,1,2,...,127][150]
   → the position index of each token

3. Build slot_mapping
   → which block/slot of the KV cache each token maps to

4. Build attention metadata
   → FlashAttention backend settings, block table, etc.

5. CPU → GPU memory copy (buffer transfer)
```

**c) Other CPU work**

Post-processing of the previous step's results also runs on the CPU. This includes detokenizing output tokens (token ID → text), checking stop conditions (EOS, max_tokens, stop strings), updating the FSM (finite state machine) bitmask for structured output, and returning the KV cache blocks of finished requests.

### GPU forward pass: the model's actual computation

The GPU forward pass is **the stage that runs the Transformer model's neural network**. It applies the weights of every layer to compute logits from the input tokens.

```
Inside the forward pass (Transformer architecture):

input_ids
    │
    ▼
Embedding Layer (token ID → hidden state vector)
    │
    ▼
┌─────────────────────────────────────────────┐
│  Transformer Block × N layers               │
│                                             │
│  ┌─────────────────────────────────────┐    │
│  │ RMSNorm                             │    │
│  │         ▼                           │    │
│  │ Self-Attention                      │    │
│  │ ├─ Q, K, V projection (Linear)     │    │
│  │ ├─ RoPE (positional encoding)      │    │
│  │ ├─ PagedAttention kernel           │    │
│  │ │   (FlashAttention etc.)          │    │
│  │ └─ Output projection (Linear)      │    │
│  │         ▼                           │    │
│  │ RMSNorm                             │    │
│  │         ▼                           │    │
│  │ FFN / MLP                           │    │
│  │ ├─ Gate + Up projection             │    │
│  │ ├─ SiLU activation                  │    │
│  │ └─ Down projection                  │    │
│  └─────────────────────────────────────┘    │
└─────────────────────────────────────────────┘
    │
    ▼
LM Head (Linear → logits)
    │
    ▼
Sampling (applies temperature, top-p, top-k, etc.)
    │
    ▼
output_token_ids
```

There are two execution modes for this stage.

**Eager mode**: runs the standard PyTorch forward pass as is. It is useful for debugging but carries kernel launch overhead.

**CUDA Graph mode**: at engine initialization, the sequence of GPU operations is captured (recorded) in advance for a range of batch sizes, and at run time the captured graph is replayed. This removes the kernel launch overhead and reduces latency.

### Is the forward pass prefill or decode?

**It includes both.** The GPU forward pass means the whole act of "feeding tokens to the model and getting logits out," so every computation the model runs on the GPU is a forward pass, whether it is prefill or decode.

In vLLM V1, a single forward pass can **mix** prefill requests and decode requests.

```
Tokens that go into a single forward pass:

[Request A decode, 1 token][Request B decode, 1 token][Request C prefill, 128 tokens][Request D decode, 1 token]
                    ↓ flatten everything (concatenate)
[a single sequence of 131 tokens] → processed on the GPU in one forward pass
```

Requests are told apart by position indices and the attention mask. Each request attends only to its own tokens, and kernels such as FlashAttention handle this efficiently. This is what makes **continuous batching** possible. The V0 engine had to run prefill and decode separately, but V1 can mix them in a single step.

That said, prefill and decode have **fundamentally different computational characteristics**.

```
Prefill Forward Pass:

Input: N prompt tokens (hundreds to tens of thousands)
  → Attention(Q[N], K[N], V[N]) → an attention computation of size N×N
  → FFN([N]) → MLP over N tokens
  → newly stored in the KV cache

Characteristic: Compute-bound
  Uses the GPU compute units densely
  Bottleneck = GPU compute throughput
```

```
Decode Forward Pass:

Input: the 1 token generated just before
  → Q = Linear(hidden[1]) → only the Q of 1 token is newly computed
  → Attention(Q[1], K[all], V[all]) → 1×(everything so far) attention
  → FFN([1]) → MLP over 1 token
  → 1 entry added to the KV cache

Characteristic: Memory-bandwidth-bound
  Only 1 token, yet the weights of every layer (tens of GB) must be read from memory
  Most GPU compute units sit waiting
  Bottleneck = HBM → SM data transfer bandwidth
```

The reason decode is memory-bandwidth-bound matters. Even for a single token, the full model weights and the KV cache of all previous tokens have to be read from HBM. If several requests are batched together at that point, several tokens can be processed at once for the same weight loading cost. This is the principle behind the dramatic throughput gain from continuous batching.

## The Python GIL and vLLM's multiprocessing architecture

### What the GIL is

Python (CPython) has a mutex called the **Global Interpreter Lock**. It is a lock that forces only one thread at a time to execute Python bytecode.

```
[Python process]
  Thread A: "let me run" → acquire GIL → running → release GIL
  Thread B: "me too!"    → wait for GIL...       → acquire GIL → run → release
  Thread C: "me too!"    → wait for GIL...                     → wait for GIL...
```

Even with multithreading, CPU-bound Python work does not actually run in parallel.

### Why the GIL exists

CPython manages memory by reference counting, and reference counting is not thread-safe. Every Python object has a reference counter (`ob_refcnt`), and if several threads modify that value at the same time, a race condition occurs. The GIL is the simplest way to prevent this.

### How the GIL affects vLLM

vLLM's EngineCore has several CPU tasks to run. If everything lived in a single process, the GIL would keep these tasks from running at the same time.

```
If it were a single process (the GIL becomes a problem):

├── Receive/respond to HTTP requests  ← CPU-bound, needs the GIL
├── Tokenization / Detokenization     ← CPU-bound, needs the GIL
├── Scheduling + input preparation    ← CPU-bound, needs the GIL
├── Structured output FSM updates     ← CPU-bound, needs the GIL
└── Trigger GPU forward pass          ← I/O-bound, GIL released
```

Work such as CUDA kernel launches and network I/O runs at the C level with the GIL **released**. The GPU forward pass itself is therefore not affected by the GIL. The problem is the pure Python logic in between (scheduling decisions, tensor assembly, state updates, and so on).

```python
# Where the GIL is a problem (executing Python bytecode)
scheduler_output = scheduler.schedule()           # runs holding the GIL
input_tensors = prepare_inputs(scheduler_output)  # runs holding the GIL

# Where the GIL is not a problem (C/CUDA level)
model.forward(input_tensors)  # internally releases the GIL, then runs CUDA
```

### vLLM V1's answer: bypassing the GIL with multiprocessing

The GIL is **per process**, so splitting the work into separate processes solves the problem. vLLM V1 makes heavy use of this principle.

```
[Process 1: AsyncLLM]               ← its own GIL
  ├── HTTP receive/respond
  ├── Tokenization / Detokenization
  └── Talks to EngineCore over ZeroMQ IPC
           │
           │ (inter-process communication, unaffected by the GIL)
           ▼
[Process 2: EngineCore]             ← its own GIL
  ├── Scheduler
  ├── KV Cache Manager
  └── ModelExecutor
           │
           ▼
[Processes 3 to N: GPU Workers]     ← each has its own GIL
  ├── Worker 0 (GPU 0)
  ├── Worker 1 (GPU 1)
  └── ...
```

Because each process has its own GIL, EngineCore can run scheduling at the same time that AsyncLLM is doing tokenization. Inter-process communication uses **ZeroMQ** (an asynchronous messaging library).

In V0, the Scheduler and Worker 0 lived in the same process, which made the structure asymmetric. V1 separates the processes completely by sending workers only the state changes, as incremental diffs.

## Async Scheduling: a pipeline of CPU and GPU

### The problem with synchronous execution

In the default (synchronous) mode, CPU scheduling and the GPU forward pass run **sequentially**.

```
Synchronous execution (Sync Scheduling):

Time →
CPU: [Schedule N][Prepare N]··········[Schedule N+1][Prepare N+1]··········
GPU: ················[Forward N]·····················[Forward N+1]·····
                     ↑                              ↑
         starts after CPU finishes    CPU starts after GPU finishes
```

While the GPU forward pass runs, the CPU is idle, and while the CPU schedules, the GPU is idle. In an environment with a fast GPU (for example, Llama-8B on H100 with a forward pass of ~5ms), the CPU overhead (~4ms) ends up taking nearly half of the total time. The faster the GPU gets, the worse this problem becomes.

### Async Scheduling: turning it into a pipeline

Async scheduling **overlaps** CPU scheduling and the GPU forward pass.

```
Asynchronous execution (Async Scheduling):

Time →
CPU: [Schedule N][Prepare N][Schedule N+1][Prepare N+1][Schedule N+2]···
GPU: ············[Forward N]·············[Forward N+1]·············
                              ↑ overlap! ↑
```

While the GPU forward pass of Step N is running, the CPU does not wait. It starts scheduling Step N+1 ahead of time.

There is a central problem here. **N+1 has to be scheduled before the actual output tokens of Step N are known.**

```
Problem:
  Step N is running on the GPU
  → we do not yet know which token will be generated
  → but scheduling for Step N+1 has to start
  → what do we set the input token to?

Solution:
  For decode requests, assume that "exactly 1 token will be generated, whatever it is"
  → allocate 1 KV cache slot in advance
  → later, once the actual token is determined, update input_ids asynchronously
```

In the vLLM source, the `AsyncScheduler` class (`vllm/v1/core/sched/async_scheduler.py`) is responsible for this logic. `_update_after_schedule` updates state after scheduling, and `_update_request_with_output` swaps in the actual token once the GPU result comes back.

### Performance impact

The benchmark results show a larger effect the faster the GPU is.

```
Async Scheduling benchmark (from PR #23569):

Qwen2.5-VL-7B-Instruct:
  Sync: TPOT 29.16ms → Async: TPOT 23.22ms (20.3% improvement)

Qwen3-32B (TP=4):
  Sync: TPOT 44.20ms → Async: TPOT 41.73ms (5.6% improvement)
```

The smaller the model (the faster the forward pass), the larger the share of CPU overhead, so the improvement is larger. On the latest GPUs such as the B200, the forward pass is faster still, which makes async scheduling even more important.

Starting with vLLM 0.14.0, `--async-scheduling` is enabled by default, so this optimization applies without any extra configuration.

## Timeline of a full request

Putting the stages covered so far in the chronological order of a single request gives the following.

```
t=0ms    POST /v1/chat/completions arrives
         │
t=1ms    AsyncLLM (Process 1):
         ├─ Authentication/validation
         ├─ Tokenization: "Hello, how are you?" → [15496, 11, 1268, 527, 498, 30]
         └─ Sent to EngineCore over ZeroMQ IPC
         │
t=3ms    EngineCore (Process 2):
         ├─ Create the Request object, add it to the waiting queue
         │
t=5ms    Scheduler: Engine Step starts
         ├─ Process the existing decode requests in the running queue
         ├─ Take this request from the waiting queue and schedule its prefill
         ├─ Allocate KV cache blocks (6 tokens → ceil(6/16) = 1 block)
         └─ Move the request to the running queue
         │
t=7ms    prepare_inputs:
         ├─ Build input_ids, positions, slot_mapping
         ├─ Build attention metadata
         └─ CPU → GPU memory copy
         │
t=8ms    GPU Forward Pass (Process 3, GPU Worker):
         ├─ Embedding → Transformer Blocks × N → LM Head
         ├─ Prefill: 6 tokens processed at once
         ├─ Store the KV cache
         └─ Sampling → first token generated
         │
t=12ms   (Async: meanwhile the CPU has already started scheduling the next step)
         │
         ├─ [Decode Step loop]
         │   ├─ CPU: scheduling (allocate 1 token) + input preparation
         │   ├─ GPU: Forward Pass (1 token) → next token generated
         │   └─ Repeat... (until EOS or max_tokens)
         │
t=200ms  Stop condition met (EOS token generated)
         ├─ Return KV cache blocks (to free_block_queue)
         ├─ EngineCore → AsyncLLM: deliver the result (ZeroMQ IPC)
         │
t=201ms  AsyncLLM:
         ├─ Detokenization: token_ids → "I'm doing well, thank you!"
         └─ Return the HTTP Response
```

## Core design principles

This section sums up the vLLM V1 design principles that run through the whole flow.

### Separating the roles of CPU and GPU

The CPU "decides what to do" and the GPU "actually executes it." Thanks to this separation, each side can be optimized independently, and async scheduling can turn them into a pipeline.

### Bypassing the GIL through process separation

vLLM resolves the constraint of the Python GIL by separating processes. AsyncLLM, EngineCore, and the GPU Workers each run as independent processes, so CPU-bound tasks do not block one another. Inter-process communication is kept to a minimum with ZeroMQ.

### Continuous Batching

Requests are added to and removed from the batch dynamically so that the GPU always processes the largest batch it can. Unlike static batching, it does not wait for every request to finish.

### Paged Attention

The KV cache is allocated and freed dynamically in fixed-size blocks (16 tokens by default). This prevents memory fragmentation and handles requests of varying lengths efficiently. The idea was inspired by virtual memory paging in operating systems, and it was proposed in the PagedAttention paper that was the starting point of the vLLM project.

## Summary

The essentials of the vLLM serving engine come down to the following.

| Concept | Description |
|-----|------|
| Role of the serving engine | The model is only a pure function (tokens → logits); the engine handles scheduling/memory/batching |
| CPU scheduling | Orchestration performed on the CPU, such as batching decisions, input preparation, and output post-processing |
| GPU Forward Pass | The Transformer model's actual computation (includes both Prefill and Decode) |
| Async Scheduling | Pipelines CPU/GPU so they overlap, removing GPU idle time |
| Bypassing the Python GIL | Multiprocessing guarantees parallel execution of CPU-bound work |
| Continuous Batching | Adds and removes requests from the batch dynamically, maximizing GPU utilization |

As GPUs get faster, the relative share of CPU overhead grows, and so does the importance of async scheduling and process separation. Enabling async scheduling by default in vLLM 0.14.0 is a decision that reflects this trend.

## References

- [vLLM Official Documentation](https://docs.vllm.ai/en/latest/)
- [vLLM V1 Architecture Blog Post](https://blog.vllm.ai/2025/01/27/v1-alpha-release.html)
- [Inside vLLM: Anatomy of a High-Throughput LLM Inference System](https://www.aleksagordic.com/blog/vllm)
- [Life of an inference request (vLLM V1)](https://www.ubicloud.com/blog/life-of-an-inference-request-vllm-v1)
- [vLLM v0.14.0 Release Notes](https://github.com/vllm-project/vllm/releases/tag/v0.14.0)
- [Async Scheduling Plan - Issue #27679](https://github.com/vllm-project/vllm/issues/27679)
- [Async Scheduling PR #23569](https://github.com/vllm-project/vllm/pull/23569)
- [Efficient Memory Management for Large Language Model Serving with PagedAttention (2023)](https://arxiv.org/abs/2309.06180)
- [vLLM Architecture Overview](https://docs.vllm.ai/en/latest/design/arch_overview/)
