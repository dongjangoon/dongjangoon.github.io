---
layout: single
title: "About"
permalink: /about/
lang: en
author_profile: true
sidebar:
  nav: "main"
toc: true
toc_sticky: true
---

I'm Donghyun Kim, a software engineer working on LLM inference serving and GPU platforms.

At LG CNS, I build and operate vLLM-based LLM inference services and Kubernetes platforms on GPU clusters (B200, H200, H100) for banks and public institutions. Outside of work, I experiment with vLLM and SGLang inference performance and runtime behavior on a personal GPU setup, and contribute to open-source projects through issue analysis and fix verification.

## Contact

- **Email**: [easygoinglife2@gmail.com](mailto:easygoinglife2@gmail.com)
- **Blog**: [https://dongjangoon.github.io/en/](https://dongjangoon.github.io/en/)
- **GitHub**: [github.com/dongjangoon](https://github.com/dongjangoon)

## Summary

- **LLM Serving Operations**: Served multiple models including gpt-oss-120b on B200 and H100 clusters, building GPU allocation, KEDA autoscaling, and unified observability.
- **Performance Optimization**: Reduced TTFT by 38% (5.5s → 3.4s) and total response time by 31% (18.9s → 13.0s) on an enterprise AI platform for a major bank by tuning both serving and application layers, and increased workflow E2E throughput from 59 to 72 req/s (+22%) on a public-sector AI platform.
- **Platforms & Regulated Environments**: Operated multi-cluster Kubernetes environments spanning hundreds of nodes, and handled air-gapped deployments and application-layer disaster recovery across four banking projects.
- **Personal Experiments & Open Source**: Profiled speculative decoding step costs and evaluated KV-cache-aware routing and offloading on a personal GPU, sharing findings on my blog and contributing root-cause analysis and verification to vLLM and KEDA.

## Skills

- **LLM Serving**: vLLM, SGLang (personal experiments), Tensor Parallelism, Speculative Decoding, KV Cache (prefix caching, KV offloading), llm-d, LiteLLM, Langfuse, AWQ/FP8 serving
- **Profiling & Performance**: Nsight Systems, PyTorch Profiler, py-spy, DCGM, nccl-tests, Locust, k6
- **Kubernetes & GPU**: Kubernetes, KEDA, Helm, ArgoCD, NVIDIA MIG, RKE2/Rancher, NHN Cloud NKS, k3s
- **Languages**: Python, Go, Kotlin, Java, Shell Script
- **Infrastructure & CI/CD**: Linux, AWS, Terraform, Docker, Podman, Nginx, GitLab CI/CD, Jenkins, GitHub Actions
- **Observability**: Prometheus, Grafana, OpenTelemetry, Tempo, Jaeger, Loki, OpenSearch, FluentBit
- **Backend & Data**: Spring Boot, Redis, PostgreSQL, MySQL, MongoDB, Elasticsearch, Airflow

## Work Experience

### LG CNS | AI Architecture Team | Application Architect (Jan 2025 – Present)

#### Hybrid Cloud DR for a Bank's AI Platform (Aug 2026 – Present)

Azure-based disaster recovery for an on-premise AI platform (including H200 GPUs). I owned the recovery architecture and performance verification for the application and AI service layers (RPO 3h / RTO 1d target), while the MSP handled AKS infrastructure provisioning and data-layer replication and failover (RPO 5m / RTO 30m target).

- Established a site-level active/standby mutual DR model between on-premise RKE2 and Azure AKS, designing the RAG pipeline startup sequence around replication constraints such as read-only Elasticsearch CCR.
- Standardized Helm charts with per-site values and pre-deployed the standby site at zero replicas so failover runs via Jenkins scale-up and GSLB switching without rebuilding artifacts, completing DR failover drills and runbooks.
- Evaluated reduced-DR GPU layouts (such as gpt-oss-120b on H100 TP2 and smaller models) against memory capacity, bandwidth, and TP constraints to verify serving feasibility.
- Built Locust load scripts, load-generation nodes, and monitoring dashboards to run performance tests across production and DR environments while varying vLLM batching and serving parameter combinations (`max_num_batched_tokens`, `max_num_seqs`, etc.).

#### Gen AI Platform for a Public Institution (Jul 2025 – May 2026)

Hybrid IaaS + PaaS multi-cluster AI platform serving a total eligible population of about 4M users

- **GPU Allocation & Serving**: Deployed gpt-oss-120b, Qwen, EXAONE 4.0, Gemma 4, and Whisper on B200 and H100 GPUs in alignment with modeling and application teams. Assigned full GPUs to LLMs for KV-cache headroom and isolation and MIG slices to embedding, OCR, and STT models, resolved a `gpt-oss-120b` CPU over-utilization issue on B200 by tuning `OMP_NUM_THREADS`, and tested TP configurations alongside `max_num_batched_tokens` and `max_num_seqs` combinations to settle serving settings.
- **Autoscaling**: Accounted for long LLM pod cold starts by maintaining minimum replicas and scheduling KEDA cron pre-scaling before business hours in production, paired with request concurrency and KV-cache utilization triggers; restricted Scale-to-Zero to development.
- **Workflow E2E Throughput 59 → 72 req/s (+22%)**: Compared per-node token usage across LangGraph workflows using Langfuse and LiteLLM traces to tighten prompts and reasoning levels on high-usage nodes alongside quality checks, reducing generated tokens per request. Also resolved application-layer CPU throttling found during load testing by adding CPU cores and doubling Python worker counts.
- **B200 GPU Incident Response**: Isolated recurring `nvidia-smi` hangs on production nodes below the Kubernetes layer, matched node uptime patterns to a known NVIDIA open-source issue, escalated to the vendor, and instituted a scheduled reboot policy until the vendor's firmware fix arrived.
- **Multi-Cluster & Observability**: Operated hundreds of nodes across environment- and function-isolated NHN Cloud NKS clusters via ArgoCD GitOps, unified metrics, traces, and logs with Prometheus Federation, OpenTelemetry, Jaeger, and OpenSearch, and participated in `nccl-tests` acceptance validation for NVLink and inter-node RDMA with the MSP.
- **Upgrades & Leak Diagnosis**: Upgraded all clusters from Kubernetes 1.31.4 to 1.33.4, and diagnosed an SSO session-server OOM during endurance testing via `jstat` and heap dumps to pinpoint a memory leak for vendor resolution.

#### Gen AI Platform for a Bank (Feb 2025 – Jul 2025)

Enterprise-wide H100 AI platform serving 7 services including KMS

- **TTFT −38%, Response Time −31%**: Combined serving and application tuning to reduce TTFT from 5.5s to 3.4s and total response time from 18.9s to 13.0s, iterating load tests per change across vLLM TP2 and batch/memory flags (`max_num_seqs`, `max_num_batched_tokens`, `chunked prefill`, etc.), Redis cache eviction policies, system prompt deduplication, and async call conversion.
- **Observability & Load Validation**: Integrated DCGM Exporter, vLLM metrics, OpenTelemetry, and Tempo to correlate GPU usage, inference metrics, and request traces, and validated 12 hours of continuous operation with 322 concurrent users across 7 AI services.
- **Deployment**: Built GitLab CI/CD and Helm deployment pipelines on on-premise Kubernetes.

#### FinOps System Deployment for an Enterprise Client (Aug 2026)

First external delivery of an employee AI usage dashboard; independently handled environment setup, installation, and deployment

- Adapted the standard stack for an air-gapped RHEL + Podman environment by replacing MinIO with SeaweedFS and pairing Podman rootless with Docker Compose across two servers (PostgreSQL, Airflow, SeaweedFS), verifying all 7 S3 compatibility requirements with real clients.
- Resolved Podman rootless cgroup resource-limit and container-to-host networking issues via systemd delegation and shared networking, narrowed external API failures down to TLS inspection and URL category filtering, and proposed targeted inspection exemptions without weakening security policies.
- Completed the 5-day installation plan within 2 days and documented 7+ undocumented environment issues to propose spec improvements.

#### Core Banking Chatbot Integration Architecture (Jun 2026 – Aug 2026)

Integration design connecting branch teller terminals with IDP and AI platforms for RAG and OCR chatbot workflows

- Proposed routing through the terminal web reverse proxy instead of building a dedicated middleware WAS to meet schedule constraints, centralizing credential injection, timeouts, and fallback handling at the proxy to enforce security boundaries and fault isolation.
- Designed an asynchronous job-submission and polling pattern for long-running OCR calls so teller terminal connections would not block, along with the batch pipeline for source normalization, chunking, embedding, and vector DB ingestion.

#### Agentic OLAP Analytics Environment for a Bank (Jun 2026)

Added four agent services (including OLAP guidance and AI report generation) to an MSTR BI portal

- Configured GitLab CI/CD pipelines, path-based reverse proxies, and session affinity under strict internal banking network and storage policies, completing production launch and performance testing.

## LLM Serving Research & Open Source

I run experiments on inference engine performance and runtime behavior on a personal GPU (RTX 5070 Ti 16GB) and k3s homelab, documenting findings on my blog.

### Step-Level Profiling of Speculative Decoding (Dec 2026)

vLLM 0.33.0, Qwen3-8B-AWQ + DSpark drafter, RTX 5070 Ti

- Decomposed why TPOT speedup drops from 1.55x at C=1 to 0.42x at C=32 despite constant acceptance lengths using `py-spy`, PyTorch Profiler, and Nsight Systems.
- At text C=8, verifying 12 tokens per request raised target verification GPU forward time from 6.6ms to 25.2ms; although engine CPU hit 100%, 60% of main-thread samples were waiting on GPU completion while the GPU stayed 94–98% busy.
- Loading the drafter halved available KV-cache capacity (about 44K → 23K tokens), causing queuing at high concurrency (JSON C=32) and raising median TTFT from 0.31s to 2.80s.

### vLLM — Speculative Decoding Draft Dtype Analysis & CUDA Verification (Nov 2026)

[Issue #55250](https://github.com/vllm-project/vllm/issues/55250) · [PR #68620](https://github.com/vllm-project/vllm/pull/68620) (merged, verification contributor) · Blog [Benchmark]({{ site.baseurl }}{% post_url 2026-11-21-speculative-decoding-benchmark-5070ti %}) · [Root-Cause Analysis]({{ site.baseurl }}{% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %})

- Reproduced silent zero-acceptance failures when attaching a BF16-trained DFlash drafter to an FP16 AWQ target, tracing the overflow during FP16 casting to NaNs persisted in the drafter KV cache.
- Verified an early version of the fix PR on RTX 5070 Ti (CUDA), demonstrating mean acceptance length recovery from 1.00 to 3.93 when preserving BF16 for the drafter, with results incorporated into the PR description.

### KV-Cache-Aware Routing & KV Offloading (Nov 2026)

Blog [Part 1: Prefix Cache & Routing]({{ site.baseurl }}{% post_url 2026-11-21-kv-cache-routing-1-prefix-cache-and-routing %}) · [Part 2: Go Proxy vs. llm-d]({{ site.baseurl }}{% post_url 2026-11-23-kv-cache-routing-2-go-proxy-vs-llm-d %}) · [Part 3: KV Offloading]({{ site.baseurl }}{% post_url 2026-11-24-kv-cache-routing-3-cache-pressure-and-kv-offloading %})

- Built a prefix-aware Go proxy and compared it against round-robin and `llm-d` across 3 vLLM pods on k3s; steady-state cache hit rates matched `llm-d` (0.79 vs. ~0.48 for round-robin), while operational events such as router restarts and pod scale-in exposed edge cases (15 HTTP 502 errors on the custom Go proxy).
- Applied CPU KV offloading under GPU KV-cache pressure, recovering first-turn hit rates on replayed conversations from 0.03–0.27 to 0.64–0.92 while measuring the tail-latency trade-off.

### vLLM vs. SGLang Inference Benchmarks (Dec 2026)

- Built a Python automation tool covering server startup, streaming load generation, GPU metric collection, and output equivalence checks to compare both engines under identical conditions.
- Identified SGLang's default decode CUDA Graph batch cap (8) as the cause of its slowdown at concurrency >= 32 on RTX 5070 Ti, restoring C=32 throughput from 232 to 323 tok/s (~40%) by raising the cap to 32, and ran regression checks from vLLM v0.34.0 to v0.35.0 (within ±1% throughput, 8/8 temperature-0 output match).

### KEDA HTTP Add-on — Scaling Bug Analysis (Jul 2026)

[Issue #1692](https://github.com/kedacore/http-add-on/issues/1692) → [PR #1708](https://github.com/kedacore/http-add-on/pull/1708) (merged)

- Traced a scaling failure in Go code where low request rates rounded to 3 decimal places were truncated to zero and treated as inactive; the maintainer expanded precision to 6 decimal places in the merged PR.

## Side Projects

6 Personal & Team Projects | Backend / Infrastructure | Oct 2023 – Present

Stock Agent (multi-agent stock analysis), Qriz (SQLD study app on App Store & Google Play), Michi (random chat, team lead), WagleWagle (community), TeenyBox (theater info), OTT Service

- Provisioned AWS environments (ECS Fargate, EC2, S3) with Terraform and ran Blue/Green zero-downtime CI/CD with GitHub Actions and Jenkins.
- Built NestJS and Spring Boot (Kotlin) backend APIs and improved search and caching performance using `k6` and `Locust` load tests.

## Certificates

- **AWS Certified Solutions Architect – Professional (SAP-C02)** (Nov 2026)
- **NVIDIA-Certified Associate: Generative AI LLMs** (Nov 2025)
- **Certified Kubernetes Administrator (CKA)** (Nov 2024)

## Education

**Seoul National University** | *Mar 2017 – Feb 2025*

- B.S. in Earth and Environmental Sciences, Interdisciplinary Major in Computational Science
- Completed core CS coursework including Data Structures, Algorithms, Computer Architecture, Systems Programming, and Databases
- Weather/Climate Dynamics Lab Intern (Dec 2021 – Feb 2022) — U-Net cloud image analysis and Random Forest PM 2.5 regression (Python, TensorFlow, scikit-learn)

## Languages

- **Korean**: Native
- **English**: TOEIC Speaking Advanced Low
- **Japanese**: JLPT N3
