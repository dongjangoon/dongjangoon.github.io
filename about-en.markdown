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

I'm Donghyun Kim, a software engineer working on LLM inference serving and GPU platforms. I enjoy learning and applying new technologies, and I value simplicity over complexity. I care about clear communication and make progress one small step at a time.

## Contact

- **Email**: [easygoinglife2@gmail.com](mailto:easygoinglife2@gmail.com)
- **Blog**: [https://dongjangoon.github.io/en/](https://dongjangoon.github.io/en/)
- **GitHub**: [github.com/dongjangoon](https://github.com/dongjangoon)

## Experience

### LG CNS, AI Architecture Team
**Application Architect** | *Jan 2025 – Present*

#### Hybrid Cloud DR for a bank's AI platform (Aug 2026 – Present)

Azure-based disaster recovery for an on-premise AI platform.

- Owned the recovery architecture for the application and AI service layers in a DR setup between on-premise RKE2/Rancher and Azure AKS (the MSP handled AKS infrastructure and data-layer replication and failover). Shared Helm charts with per-site values and pre-deployed the standby site so failover needs no new builds, then completed the DR failover test and wrote the runbook.
- Reviewed GPU layouts for the reduced DR site (such as gpt-oss-120b on H100 with TP2) and ran Locust load tests against both the production and DR environments.

#### Gen AI Platform for a public institution (Jul 2025 – May 2026)

Hybrid IaaS + PaaS multi-cluster platform for a service population of about 4M.

- Served gpt-oss-120b, the Qwen series, EXAONE 4.0, Gemma 4, and Whisper on a B200 GPU farm, giving LLMs full GPUs and partitioning GPUs with MIG for embedding, OCR, and STT models.
- Designed KEDA-based vLLM autoscaling that combines Prometheus metric triggers with a cron warm-up for business hours.
- Improved throughput from 59 to 72 TPS by tracing bottleneck LangGraph nodes with Langfuse and LiteLLM.
- Traced a recurring nvidia-smi hang on production nodes to long uptime (60+ days), matched it to an upstream NVIDIA issue, and escalated it to the vendor. It was confirmed as a GPU firmware defect, and a reboot-cycle guide kept LLM serving available until the fix.

#### Gen AI Platform for a bank (Feb 2025 – Jul 2025)

Enterprise-wide AI platform serving 7 services.

- Improved TTFT by 38% (5.5s → 3.4s) and response time by 31% (18.9s → 13.0s) by tuning vLLM (TP2, batching and memory parameters) and the application layer.
- Built an observability stack with DCGM Exporter, vLLM metrics, OpenTelemetry, and Tempo, and verified 12 hours of uninterrupted operation with 322 concurrent users.

#### Other projects

- FinOps system deployment in an air-gapped RHEL + Podman environment (Aug 2026)
- Integration architecture for a core banking knowledge-search chatbot (Jun 2026 – Aug 2026)
- Agentic OLAP analytics environment for a bank (Jun 2026)

## Open Source

- **KEDA HTTP Add-on** ([issue #1692](https://github.com/kedacore/http-add-on/issues/1692)). Found the root cause of a scaling failure, where low request rates were truncated to 0 when rounded to 3 decimal places. It was addressed in [PR #1708](https://github.com/kedacore/http-add-on/pull/1708).
- **vLLM** ([PR #68620](https://github.com/vllm-project/vllm/pull/68620)). Provided CUDA verification for a speculative decoding draft dtype fix, showing that mean acceptance length recovers from 1.00 to 3.93. The experiment is written up in [this post]({{ site.baseurl }}{% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %}).

## Skills

- **Infrastructure**: Kubernetes, Helm, Docker, Terraform, Linux
- **AI/ML serving**: vLLM, LiteLLM, Langfuse
- **Observability**: Prometheus, Grafana, OpenTelemetry, Jaeger, Loki, Tempo, OpenSearch
- **CI/CD**: GitHub Actions, GitLab CI/CD, Jenkins, ArgoCD
- **Cloud**: AWS, NHN Cloud NKS
- **Backend**: Kotlin, Java, Spring Boot, Python

## Certifications

- **AWS Certified Solutions Architect – Professional** (Nov 2026)
- **NVIDIA-Certified Associate: Generative AI LLMs** (Nov 2025)
- **Certified Kubernetes Administrator (CKA)** (Nov 2024)

## Education

**Seoul National University** | *Mar 2017 – Feb 2025*

- B.S. in Earth and Environmental Sciences, double major in Computational Science

## Languages

- **Korean**: Native
- **English**: TOEIC Speaking Advanced Low
- **Japanese**: JLPT N3
