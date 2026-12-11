---
layout: single
title: "About"
permalink: /about/
author_profile: true
sidebar:
  nav: "main"
toc: true
toc_sticky: true
---

LLM 추론 서빙과 GPU 플랫폼을 다루는 소프트웨어 엔지니어 김동현입니다. 새로운 기술을 배우고 적용하는 것을 좋아하고, 복잡한 것보다 단순한 것을 선호합니다. 명확한 커뮤니케이션을 중요하게 생각하며 작은 단계를 하나씩 밟아 나갑니다.

## Contact

- **Email**: [easygoinglife2@gmail.com](mailto:easygoinglife2@gmail.com)
- **Blog**: [https://dongjangoon.github.io/](https://dongjangoon.github.io/)
- **GitHub**: [github.com/dongjangoon](https://github.com/dongjangoon)

## Career

### LG CNS - AI아키텍처 팀
**Application Architect** | *2025.01 - Present*

#### XX은행 AI 플랫폼 Hybrid Cloud DR 아키텍처 (2026.08 -)

온프레미스 AI 플랫폼의 Azure 기반 재해 복구 구성

- 온프레미스 RKE2/Rancher와 Azure AKS 사이의 DR에서 애플리케이션·AI 서비스 계층의 복구 아키텍처를 담당(AKS 인프라와 데이터 계층 복제·전환은 MSP 담당). Helm Chart 공통화와 센터별 values 분리, 반대 센터 사전 배포로 신규 빌드 없이 전환되게 구성했고, DR 전환 테스트와 절차서 작성을 완료
- 축소 DR 환경의 GPU 구성(gpt-oss-120b의 H100 TP2 등)을 검토하고, Locust로 운영/DR 두 환경의 성능 테스트를 수행

#### XXX 기관 Gen AI 플랫폼 구축 프로젝트 (2025.07 - 2026.05)

서비스 대상 약 400만 명 규모의 IaaS + PaaS 하이브리드 멀티 클러스터 플랫폼

- B200 GPU Farm에서 gpt-oss-120b, Qwen 시리즈, EXAONE 4.0, Gemma 4, Whisper를 서빙. LLM에는 GPU를 통째로 할당하고 embedding, OCR, STT 모델은 MIG로 GPU를 분할
- Prometheus metric trigger와 업무 시간 warm-up용 cron trigger를 결합한 KEDA 기반 vLLM autoscaling 설계
- Langfuse와 LiteLLM으로 병목 LangGraph 노드를 추적해 처리량을 59 TPS에서 72 TPS로 개선
- 운영 노드에서 반복되던 nvidia-smi hang의 발생 조건이 긴 uptime(60일 이상)임을 확인하고, NVIDIA upstream issue와 대조해 벤더에 escalation. GPU firmware 결함으로 확정됐고, 수정 전까지 재부팅 주기 가이드로 LLM 서빙 가용성을 유지

#### XX은행 Gen AI 플랫폼 구축 프로젝트 (2025.02 - 2025.07)

7개 서비스를 제공하는 전사 AI 플랫폼

- vLLM(TP2, batching 및 memory 파라미터)과 애플리케이션 계층을 튜닝해 TTFT를 38%(5.5s → 3.4s), 응답 시간을 31%(18.9s → 13.0s) 개선
- DCGM Exporter, vLLM metric, OpenTelemetry, Tempo로 observability stack을 구축하고, 동시 사용자 322명으로 12시간 무중단 운영을 검증

#### 그 외 프로젝트

- 폐쇄망 RHEL + Podman 환경의 FinOps 시스템 구축 (2026.08)
- 코어뱅킹 지식 검색 챗봇 연동 아키텍처 설계 (2026.06 - 2026.08)
- XX은행 Agentic OLAP 분석 환경 구축 (2026.06)

## Open Source

- **KEDA HTTP Add-on** ([issue #1692](https://github.com/kedacore/http-add-on/issues/1692)). 낮은 request rate가 소수점 셋째 자리 반올림 과정에서 0으로 잘리는 것이 scaling 실패의 원인임을 찾았고, [PR #1708](https://github.com/kedacore/http-add-on/pull/1708)에서 수정
- **vLLM** ([PR #68620](https://github.com/vllm-project/vllm/pull/68620)). speculative decoding draft dtype 수정에 대한 CUDA 검증을 제공해 mean acceptance length가 1.00에서 3.93으로 회복됨을 확인. 실험 과정은 [이 글]({{ site.baseurl }}{% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %})에 정리

## Skills

- **Infrastructure**: Kubernetes, Helm, Docker, Terraform, Linux
- **AI/ML serving**: vLLM, LiteLLM, Langfuse
- **Observability**: Prometheus, Grafana, OpenTelemetry, Jaeger, Loki, Tempo, OpenSearch
- **CI/CD**: GitHub Actions, GitLab CI/CD, Jenkins, ArgoCD
- **Cloud**: AWS, NHN Cloud NKS
- **Backend**: Kotlin, Java, Spring Boot, Python

## Certifications

- **AWS Certified Solutions Architect – Professional** (2026.11)
- **NVIDIA-Certified Associate: Generative AI LLMs** (2025.11)
- **Certified Kubernetes Administrator (CKA)** (2024.11)

## Education

**Seoul National University** | *2017.03 - 2025.02*

- 지구환경과학부 학사, 계산과학 연합전공

## Languages

- **Korean**: Native
- **English**: TOEIC Speaking Advanced Low
- **Japanese**: JLPT N3
