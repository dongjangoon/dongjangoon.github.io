---
layout: single
title: "Speculative Decoding Drafter Architecture and the dtype Issue"
date: 2026-11-23 21:00:00 +0900
categories: mlops
tags: [speculative-decoding, vllm, sglang, dflash, eagle3, dspark, dtype, quantization, awq, llm-serving, inference, troubleshooting]
excerpt: "In the previous post, turning on specdec made serving slower without a single error. This post traces that problem through the engine code. It starts with which target layers the drafter reads, then explains why the same combination crashes SGLang and drives the acceptance rate to 0 on vLLM."
lang: en
---

**This post was written with the help of AI.**
{: .notice--info}

## Introduction

In the [previous post]({{ site.baseurl }}{% post_url 2026-11-21-speculative-decoding-benchmark-5070ti %}) I measured several speculative decoding (specdec from here on) methods on an RTX 5070 Ti and ran into a dtype issue along the way. When I attached a DFlash drafter to a 4-bit AWQ model, the SGLang server crashed, while on vLLM every request succeeded but ran 36 to 59% slower than baseline.

The previous post only went as far as saying that `--dtype bfloat16` fixes it. This post covers the two questions below.

1. Which layers of the target model the drafter reads, and how it proposes tokens from them
2. Why the same combination crashes SGLang, while vLLM stays up and ends with an acceptance rate of 0

The short version is as follows.

- The drafter runs on hidden states from the intermediate layers of the target, and every dtype problem appeared where those values cross over into the drafter
- SGLang loads the target and the drafter with different dtypes, so it crashes when the drafter's `fc` multiplies the target's hidden state
- vLLM loads the drafter after casting it to the target's dtype (float16), the drafter's computed values exceed the float16 range and turn into NaN, and every draft is rejected
- So the rule is not "make the two models use the same dtype" but "make them use the same dtype, and one that both models can run on safely"
- I posted these findings on a vLLM issue and tested, on the 5070 Ti, a fix PR that runs only the drafter in bfloat16

The versions covered are vLLM v0.33.0 and v0.34.0 and SGLang v0.5.23, and the target is `Qwen/Qwen3-8B-AWQ`. The code quotes are from these versions as well.

## Drafter architecture

In the previous post I wrote that a drafter is less a small LLM than a small head that borrows the target model's intermediate computation. This time I opened the `config.json` and weight files of the drafter checkpoints to see what they actually look like.

### What it receives from the target

Using DFlash as the example, it looks like this.

![The drafter takes hidden states from five target layers, reduces them through the fc layer, and proposes tokens](/assets/images/posts/specdec/fig6_drafter_tap.png)

The target, Qwen3-8B, has 36 layers, and each layer outputs a hidden state of 4,096 dimensions. A hidden state is the vector of intermediate results the model holds for each token at each layer. The DFlash drafter takes the hidden states of five of those layers (`aux_hidden_state_layer_ids` in `config.json` is 1, 9, 17, 25, 33), concatenates them side by side into 20,480 dimensions, and reduces them back to 4,096 with a single `fc` layer. `fc` is short for fully connected, the most basic kind of layer, which changes the size of a vector with one multiplication by a weight matrix. This value is normalized and stored as the K/V that every drafter layer attends to, and the drafter proposes the next tokens while looking at it.

It reads several layers because different layers are known to carry different information. The target computes every layer anyway in order to verify, so from the drafter's side these are values that already exist and only need to be borrowed. On the other hand, reading every layer would make `fc` that much larger, so it picks a few at intervals.

### Differences between methods

The drafters of the three methods compare as follows.

| | EAGLE-3 | DFlash | DSpark |
|---|---|---|---|
| Parameters | 1.02B | 1.05B | 2.37B |
| Drafter layers | 1 | 5 | 5 |
| Target layers read | 3 layers | 5 layers (id 1, 9, 17, 25, 33) | 5 layers (id 1, 9, 17, 25, 33) |
| `fc` layer | 12,288 → 4,096 | 20,480 → 4,096 | 20,480 → 4,096 |
| Embedding and output head | Has an embedding, output uses a reduced vocabulary of 32,000 | None (uses the target's) | Has its own |
| How it proposes | One token after another | Fills the masked slots in one pass | Fills in one pass, then corrects sequentially |
| dtype | bfloat16 | bfloat16 | bfloat16 |

- **EAGLE-3** has a single-layer drafter that proposes tokens one after another. Its distinguishing feature is an output vocabulary cut down to 32,000 entries instead of the full 151,936
- **DFlash** fills the positions to be proposed with mask tokens (special tokens that mean the slot is still empty and has to be filled) and fills all of them in one forward pass. It has no embedding or output head of its own, so it cannot write anything without the target
- **DSpark** has the same parallel structure as DFlash followed by two more small heads. One corrects the next position based on the preceding token, and the other decides how much of the draft to send for verification

The EAGLE-3 figures are for the checkpoint I used with vLLM. I left DFlash2 out of the table because I could not confirm its layer count and parameter count.

Two points are worth remembering here. All three methods have a boundary where the target's hidden state enters the `fc` layer, and every drafter was trained and saved in bfloat16.

## Where the dtype is decided

What gets lumped together as "precision" is actually four separate settings.

| Setting | What it decides | Where it is decided | Value in this combination |
|---|---|---|---|
| Weight quantization | The format the target's Linear weights are stored in | Checkpoint | AWQ 4-bit |
| Compute dtype | The format of the hidden states passed between layers and of the unquantized weights | `--dtype`, default is `auto` | float16 |
| KV cache dtype | The format the attention K/V is stored in | `--kv-cache-dtype`, default is the compute dtype | float16 |
| Drafter quantization | The storage format of the drafter weights | Quantization option for the drafter | None |

This problem came from the second one, the compute dtype. Normally `--dtype` is left unset, and the default `auto` follows the value written in the checkpoint's `config.json`. But that value differed from repository to repository for what is the same model.

| Checkpoint | dtype in `config.json` | Quantization |
|---|---|---|
| `Qwen/Qwen3-8B` | bfloat16 | None |
| `Qwen/Qwen3-8B-FP8` | bfloat16 | FP8 |
| `Qwen/Qwen3-8B-AWQ` | float16 | AWQ 4-bit |
| The five drafters | bfloat16 | None |

Only the AWQ checkpoint is float16. Had I loaded the original or the FP8 model, the target and the drafter would both have been bfloat16 and nothing would have happened. The mismatch came from choosing AWQ to fit in 16GB. Neither engine had an option to set the compute dtype for the drafter alone.

### float16 and bfloat16

Both are 16 bits, but they split the bits differently.

| | Largest representable value | Precision |
|---|---|---|
| float16 | About 65,504 | High (about 3.3 significant digits) |
| bfloat16 | About 3.4 × 10³⁸ | Low (about 2.4 digits) |

float16 turns a value into `inf` once it goes past 65,504, which practically never happens with bfloat16. So casting bfloat16 to float16 narrows the range, and a model trained in bfloat16 is built on the assumption that intermediate values above 60,000 are fine.

## Why SGLang crashes

SGLang builds the target config and the drafter config with the same function, and passes the same `--dtype` value to both. The problem is in how it resolves the default `auto`.

```python
# srt/configs/model_config.py  (_get_and_verify_dtype)
        config_dtype = config.get("dtype", None) or config.get("torch_dtype", None)
    ...
        if dtype == "auto":
            if config_dtype == torch.float32:
                ...
            else:
                torch_dtype = config_dtype      # use that model's config.json value as is
```

The rule is "use the value written in that model's `config.json`", so the answer differs per model. The target loads as float16 and the drafter as bfloat16, and the startup log shows two dtypes on one server. The upper line is the target's KV cache and the lower line is the drafter's.

```
KV Cache is allocated. dtype: torch.float16, #tokens: 20300, K size: 1.39 GB, V size: 1.39 GB
KV Cache is allocated. dtype: torch.bfloat16, #tokens: 20300, K size: 0.19 GB, V size: 0.19 GB
```

### DFlash

When the first request arrives, the target's hidden state is fed into the drafter's `fc` layer. The code just before that aligns the device and the integer dtype but leaves the floating-point dtype alone.

```python
# srt/speculative/dflash_worker_v2.py
        if target_hidden.device != device:
            target_hidden = target_hidden.to(device, non_blocking=True)   # aligns the device only
        if cache_loc.dtype != torch.int64:
            cache_loc = cache_loc.to(torch.int64)                         # aligns the integer dtype
        ...
            ctx_hidden = self.draft_model.project_target_hidden(target_hidden)   # passed on as float16

# srt/models/dflash.py
        projected = self.fc(target_hidden)     # fc weights are bfloat16, input is float16
```

PyTorch refuses to multiply two matrices with different dtypes, so it crashes here. The error from the previous post was raised on this line.

```
RuntimeError: expected mat1 and mat2 to have the same dtype, but got: c10::Half != c10::BFloat16
```

Other boundaries in the same file do have dtype conversions, so it looks like only this path was missed.

### EAGLE-3

To save memory, the EAGLE-3 drafter does not copy the target's embedding table and points to it directly.

```python
# srt/models/llama.py  (set_embed)
        del self.model.embed_tokens.weight
        self.model.embed_tokens.weight = embed      # links the target's float16 embedding by reference
```

So when the drafter embeds a token the result is float16, and it goes straight into a normalization layer whose weights are bfloat16. This time the rejection does not come from a basic PyTorch operation. It comes from the RMSNorm kernel of the FlashInfer library, which SGLang calls directly and which checks the input dtype. That is why the error type and message differ from the DFlash case. It also happens in the step where the server runs the drafter once ahead of time during startup (CUDA graph capture), so the server dies before it receives a single request.

The traceback also ends after crossing from SGLang's normalization layer (`layernorm.py`) into FlashInfer's kernel (`rmsnorm.py`).

```
  File ".../sglang/srt/layers/layernorm.py", line 631, in forward_cuda
  File ".../flashinfer/norm/kernels/rmsnorm.py", line 1360, in rmsnorm_cute
ValueError: Mismatched Tensor on argument #1 ... expected dtype=float16
```

In short, on SGLang, passing `--dtype bfloat16` means the value is no longer `auto`, both models receive the same value, and the problem goes away.

## Why vLLM stays up and ends at 0%

vLLM behaves the opposite way from SGLang. When it builds the drafter config it passes the target's dtype through, and if that differs from the checkpoint's dtype it logs a one-line warning and casts the weights.

```python
# vllm/config/model.py
        else:
            # Casting between float16 and bfloat16 is allowed with a warning.
            logger.warning("Casting %s to %s.", config_dtype, torch_dtype)
```

The log of the failed run did contain the line `Casting torch.bfloat16 to torch.float16.`. So a dtype mismatch cannot crash it, but every computation in the drafter now runs in float16. The figure below shows what happens after that.

![With a float16 target, the fc output overflows to inf, NaN stays in the KV cache, and every draft is rejected](/assets/images/posts/specdec/fig7_overflow_chain.png)

### The fc output overflows

The 20,480 dimensions concatenated from the five target layers go into the `fc` layer, and the result is stored in a float16 buffer before it is normalized.

```python
# vllm/model_executor/models/qwen3_dflash.py  (combine_hidden_states)
        result = self.model.fc(hidden_states.to(self.model.fc.params_dtype))

# vllm/v1/worker/gpu/spec_decode/dflash/speculator.py
        self.hidden_states = torch.zeros(
            self.max_num_tokens, self.hidden_size, dtype=self.dtype, device=device   # float16
        )
        ...
        self.hidden_states[start:num_tokens].copy_(hidden_states)
```

This computation multiplies 20,480 values by weights and sums them, so the result grows large easily, and the float16 limit is 65,504.

### A single inf becomes NaN and stays in the cache

The stored values go through normalization (RMSNorm) and become the drafter's K/V. RMSNorm multiplies each value by `1/√(mean of squares)`.

```cpp
// csrc/layernorm_kernels.cu
    s_variance = rsqrtf(variance / hidden_size + epsilon);
    ...
        dst.val[j] = static_cast<scalar_t>(x * s_variance * w);
```

If the `fc` output contains even one `inf`, it spreads in the following order.

1. The mean of squares becomes `inf`, and `rsqrtf(inf)` becomes 0
2. `inf × 0` is NaN, so NaN appears in the normalized result for that token
3. The matrix multiplication that builds the K/V spreads the NaN into that token's K/V at every layer
4. That K/V stays in the drafter cache until the request ends, and every later draft attends to this token, so all of the drafter's output becomes NaN
5. The function that picks draft tokens replaces NaN with -∞ and takes the largest, and when everything is -∞ the result is token 0

```python
# vllm/v1/worker/gpu/sample/greedy_argmax.py
        return logits.masked_fill(logits.isnan(), float("-inf")).argmax(dim=-1)
```

The target judges token 0 wrong every time. So the acceptance rate is not "low" but exactly 0 at every position, the responses are normal because the target decides the output, and only the speed drops, by the cost of drafting and verifying. This matches every symptom from the previous post.

The acceptance statistics in the server log make the difference obvious. The upper entry is one line from a run with a float16 target, and the lower one is from a bfloat16 target.

```
# target float16
SpecDecoding metrics: Mean acceptance length: 1.00, Accepted: 0 tokens, Drafted: 2863 tokens,
  Per-position acceptance rate: 0.000, 0.000, 0.000, 0.000, 0.000, 0.000, 0.000

# target bfloat16
SpecDecoding metrics: Mean acceptance length: 2.52, Accepted: 64 tokens, Drafted: 294 tokens,
  Per-position acceptance rate: 0.524, 0.357, 0.238, 0.190, 0.143, 0.048, 0.024
```

### Confirming with added logging

Everything up to this point was an explanation built from reading code, so I checked whether it actually holds. I added logging at two places in vLLM's `speculator.py` (right after the `fc` output is stored, and right after the drafts are produced) and sent 3 requests.

| What I looked at | Result |
|---|---|
| `fc` output when the prompt is first fed in | In all 3 requests, 7 values in one row (one token) were `inf` |
| The same computation redone in float32 | Maximum absolute value 403,321 (about 6 times the float16 limit) |
| The target hidden state for that row | Finite, though the maximum absolute value is large at 20,512 |
| `fc` output fed in one step at a time during generation (62 times) | All finite. Maximum about 5,000~6,300 |
| Hidden state right before drafting (43 times) | All NaN (28,672 out of 28,672) |
| Draft tokens (43 times) | All `[0, 0, 0, 0, 0, 0, 0]` |

```
DFLASH_PROBE store call=2 rows=0:260 out_dtype=torch.float16 out_nonfinite=7/1064960 bad_rows=1 | aux: dtype=torch.float16 finite=True absmax=20512.00 per_layer_absmax=['53.2', '20096.0', '20512.0', '20512.0', '20448.0'] | fc_in_float32: absmax=403321.2 over_fp16_max=7/1064960
DFLASH_PROBE draft call=2 num_reqs=1 all_zero=True tokens_req0=[0, 0, 0, 0, 0, 0, 0] sample_hidden_nan=28672/28672
```

The log above is long, so some fields are omitted. The logs confirmed that the `fc` output overflows and that every draft becomes token 0. The part in between (NaN appearing in normalization and spreading into the K/V) I confirmed only from the code.

The logs also taught me something new. What overflowed was not the whole prompt but a single token, and the values in that row were identical across three requests with different prompt lengths. That means it is a token common to every request, most likely the first token of the chat template.

### Unchanged in v0.34.0

v0.34.0 adds one line that casts the `fc` input to the dtype of `fc` (the `.to(self.model.fc.params_dtype)` in the code above). But that is meant for the case where the target runs in float32, and when the target is float16 the dtypes already match, so it does nothing. In practice v0.34.0 also proposed 2,646 tokens and had 0 accepted. After writing this post I also ran the November 22 nightly build of `main`, and the result was the same.

## Isn't it enough to make the dtypes match?

At first I thought, "Shouldn't the target and the drafter obviously have the same dtype?" It is true that two tensors going into one operation must have the same dtype. But an engine can handle this in several ways.

| Design | Description | Engine that adopted it | Weakness |
|---|---|---|---|
| Drafter in the target dtype | Passes the target's dtype through when building the drafter | vLLM | The drafter may end up running in a narrower format than it was trained in |
| Each in its own dtype, cast at the boundary | Casts when handing over the target's values | None (SGLang casts only at some boundaries) | Several boundaries to touch |
| Fail startup on mismatch | Stops with a message if the two dtypes differ | None | Does not fix the behavior |

vLLM already has the "make them match" rule. This problem did not come from failing to match them. It came from matching them toward the side that is unsafe for the drafter (float16). SGLang has no such rule, so the models load with different dtypes, and it crashed when the drafter took the target's values and computed on them.

So what actually has to hold is "the same dtype, and one that both models can run on safely", and when a drafter was trained in bfloat16, that answer is bfloat16.

As a side note, `Qwen/Qwen3-8B-AWQ` says float16 in its `config.json`, but the unquantized tensors (embedding, output head, norm) were actually stored as BF16. `--dtype bfloat16` is not a forced override. It is also the choice that matches the stored format.

## The fix and its cost

Passing `--dtype bfloat16` to the server fixes it on both engines. The combinations I actually ran are summarized below by acceptance length (1.00 means not a single draft was accepted).

| Drafter | vLLM, float16 | vLLM, bfloat16 | SGLang, float16 | SGLang, bfloat16 |
|---|---|---|---|---|
| DFlash | 1.00 | 2.80 | Crash (first request) | 2.78 |
| DFlash2 | 1.00 | 3.23 | Cannot read the drafter format | Cannot read the drafter format |
| EAGLE-3 | 2.27 | 2.25 | Crash (during startup) | 2.28 |
| DSpark | 3.39 | 3.37 | Not supported | Not supported |

For the methods that work, the acceptance length was nearly the same across dtypes (3.39 and 3.37 for DSpark, 2.27 and 2.25 for EAGLE-3). SGLang failing to read DFlash2 happened because the drafter repository is in the vLLM format and has nothing to do with dtype.

There was one cost, though. Running a 4-bit target in bfloat16 lowers output reproducibility.

| Target dtype | Share of specdec outputs that matched baseline exactly (out of 160) |
|---|---|
| float16 | 81~83% |
| bfloat16 | 22~27% |

bfloat16 has lower precision, which seems to create more positions where the top and second-ranked tokens swap. It is not that specdec changes the answer. The same computation varies slightly with the batch shape, and that variation flips the ranking more often. This is the same story as in the previous post, where changing only the concurrency without specdec produced differences of the same size.

That leaves two options. Either use every method with bfloat16, or stay on float16 and use only the methods that work on float16 (DSpark and EAGLE-3 on vLLM).

### Afterward: the fix submitted to vLLM

I posted these findings as a comment on vLLM issue #55250. PR #68620, which addresses the same problem, happened to be open already. It adds `"dtype": "bfloat16"` to `--speculative-config` so that the target stays in float16 and only the drafter runs in bfloat16. The author noted having no CUDA machine, so I ran the same combination on the 5070 Ti.

| Build | Setting | Acceptance length | Output |
|---|---|---|---|
| nightly | No option | 1.00 | Reference |
| nightly + PR | `"dtype": "bfloat16"` | 3.93 | Same as reference |
| nightly | `--dtype bfloat16` | 3.96 | 1 of 3 differs |

These results are from 3 requests. The problem was still there on the latest `main`, and with the PR's option the acceptance length recovered while the target's output did not change. This result was added to the PR description. The PR is not merged yet, though, so until it is, the two options above still apply.

## What to check before deploying

These are the things I now check before putting specdec into service.

1. Check that the dtype written in `config.json` is the same for the target and the drafter. A 4-bit (AWQ, GPTQ) target is likely to be float16
2. Check the startup log. On vLLM, look for `Casting torch.bfloat16 to torch.float16.` printed for the drafter. On SGLang, check that `KV Cache is allocated. dtype:` is the same for the target and the drafter
3. Always check the acceptance statistics. If vLLM's `Mean acceptance length` is 1.00 and the per-position acceptance rate is 0.000 everywhere, the drafter is broken
4. Compare speed against baseline, and if the specdec side is slower, check the acceptance length first

Item 3 in particular is a problem that error logs and responses do not reveal, so it is worth setting an alert that fires when the acceptance length sits at 1.00.

## Closing thoughts

This time I looked at speculative decoding over two posts. I relied heavily on Claude Code for the experiments and troubleshooting. As always, it cut the time it takes to try an unfamiliar or new technology and made the work a good deal easier.

Each method uses different techniques and they are complicated, so I did not get to the bottom of every detail. What I take away is how specdec works and what to watch out for when serving it.

If you can secure enough GPUs to keep concurrent requests per server low, or if traffic is light but response time matters, specdec is worth considering. If instead your service gets many concurrent requests at once, turning it on can make things slower, so it is better to compare against baseline at your real traffic level before deciding.

## References

- [vLLM Speculative Decoding docs](https://docs.vllm.ai/en/latest/features/speculative_decoding/)
- [SGLang Speculative Decoding docs](https://docs.sglang.io/docs/advanced_features/speculative_decoding.md)
- [vLLM issue #55250](https://github.com/vllm-project/vllm/issues/55250), [my comment](https://github.com/vllm-project/vllm/issues/55250#issuecomment-7094689516)
- [vLLM PR #68620](https://github.com/vllm-project/vllm/pull/68620)
- [vLLM issue #61072](https://github.com/vllm-project/vllm/issues/61072)
- [DFlash paper](https://arxiv.org/abs/2602.06036)
