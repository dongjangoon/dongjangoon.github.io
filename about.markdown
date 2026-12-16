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

LLM 추론 서비스와 GPU 플랫폼을 다루는 소프트웨어 엔지니어 김동현입니다.

LG CNS에서 은행과 공공기관의 GPU 클러스터(B200, H200, H100)에 vLLM 기반 LLM 추론 서비스와 Kubernetes 플랫폼을 구축하고 운영해 왔습니다. 업무 밖에서는 개인 GPU 환경에서 vLLM과 SGLang의 추론 성능·동작을 실험하고, 오픈소스 프로젝트의 이슈 분석과 수정안 검증에도 참여하고 있습니다.

## Contact

- **Email**: [easygoinglife2@gmail.com](mailto:easygoinglife2@gmail.com)
- **Blog**: [https://dongjangoon.github.io/](https://dongjangoon.github.io/)
- **GitHub**: [github.com/dongjangoon](https://github.com/dongjangoon)

## Summary

- **LLM 서빙 운영**: B200·H100 환경에서 gpt-oss-120b 등 다수 모델을 서빙하며 GPU 배분, KEDA 오토스케일링, 통합 Observability를 구축했습니다.
- **성능 개선**: 금융권 전사 AI 플랫폼에서 서빙·애플리케이션 계층을 함께 조정해 TTFT를 38%(5.5초 → 3.4초), 응답시간을 31%(18.9초 → 13.0초) 줄였고, 공공 AI 플랫폼에서는 워크플로 E2E 처리량을 59 → 72 req/s(+22%)로 높였습니다.
- **플랫폼·금융권**: 수백 개 노드 규모의 멀티 클러스터 Kubernetes를 운영했고, 은행 프로젝트 4건에서 폐쇄망 배포와 애플리케이션 계층 DR을 맡았습니다.
- **개인 실험·오픈소스**: 개인 GPU에서 speculative decoding 프로파일링과 KV 캐시 라우팅·오프로딩을 실험해 블로그에 정리하고, vLLM·KEDA 이슈의 원인 분석과 검증에 참여했습니다.

## Skills

- **LLM Serving**: vLLM, SGLang(개인 실험), Tensor Parallelism, Speculative Decoding, KV Cache(prefix caching, KV offloading), llm-d, LiteLLM, Langfuse, AWQ·FP8 서빙
- **Profiling & Performance**: Nsight Systems, PyTorch Profiler, py-spy, DCGM, nccl-tests, Locust, k6
- **Kubernetes & GPU**: Kubernetes, KEDA, Helm, ArgoCD, NVIDIA MIG, RKE2/Rancher, NHN Cloud NKS, k3s
- **Languages**: Python, Go, Kotlin, Java, Shell Script
- **Infrastructure & CI/CD**: Linux, AWS, Terraform, Docker, Podman, Nginx, GitLab CI/CD, Jenkins, GitHub Actions
- **Observability**: Prometheus, Grafana, OpenTelemetry, Tempo, Jaeger, Loki, OpenSearch, FluentBit
- **Backend & Data**: Spring Boot, Redis, PostgreSQL, MySQL, MongoDB, Elasticsearch, Airflow

## Work Experience

### LG CNS | AI아키텍처 팀 | Application Architect (2025.01 ~ 현재)

#### XX은행 AI 플랫폼 Hybrid Cloud DR 구축 (2026.08 ~ 현재)

온프레미스 AI 플랫폼(H200 포함)의 Azure 기반 DR 구축. 애플리케이션·AI 서비스 계층(RPO 3시간 / RTO 1일 목표)의 복구 아키텍처와 성능 검증을 맡았고, AKS 인프라와 데이터 복제·전환(RPO 5분 / RTO 30분 목표)은 MSP가 담당했습니다.

- 온프레미스 RKE2와 Azure AKS 간 서비스별 주/보조 센터 상호 DR 모델을 수립하고, Elasticsearch CCR 읽기 전용 같은 데이터 복제 제약을 반영해 RAG 파이프라인 기동 순서를 설계했습니다.
- Helm Chart를 공통화하고 센터별 values를 분리해 반대 센터에 Replica 0으로 사전 배포했습니다. 재해 시 신규 빌드 없이 Jenkins Scale-up과 GSLB 전환이 되도록 구성하고 전환 테스트와 절차서 작성을 마쳤습니다.
- 축소 DR 환경에서 gpt-oss-120b의 H100 TP2 구성과 소규모 모델의 GPU 배치를 메모리·대역폭·TP 가능 여부 기준으로 비교해 서빙 가용성을 평가했습니다.
- Locust 부하 스크립트와 부하 생성 환경, 모니터링 대시보드를 구성해 운영·DR 두 환경에서 `max_num_batched_tokens`·`max_num_seqs` 등 vLLM 배치·서빙 파라미터 조합을 바꿔 가며 성능 테스트를 수행했습니다.

#### XXX 기관 Gen AI 플랫폼 (2025.07 ~ 2026.05)

전체 대상 인원 약 400만 명 규모의 공공 AI 플랫폼, IaaS + PaaS 하이브리드 멀티 클러스터

- **GPU 배분과 서빙**: 모델러·응용 개발 파트의 도입 요구사항을 수렴해 B200·H100에 gpt-oss-120b, Qwen, EXAONE 4.0, Gemma 4, Whisper를 배치했습니다. LLM은 KV 캐시 확보와 성능 격리를 위해 GPU 전체를, 임베딩·OCR·STT에는 MIG를 할당했고, B200에서 발생한 gpt-oss-120b CPU 과점유 이슈는 OpenMP 스레드 수(`OMP_NUM_THREADS`) 조정으로 대응하며 TP 구성과 `max_num_batched_tokens`·`max_num_seqs` 등 vLLM 파라미터 조합을 실험해 서빙 설정을 잡았습니다.
- **오토스케일링**: LLM pod의 긴 기동 시간을 고려해 운영 환경은 최소 replica와 업무 시작 전 KEDA cron 선확장을 기본으로 두고, 요청 대기·실행 수와 KV 캐시 사용률 트리거로 부하 변동을 따라가게 구성했습니다. Scale-to-Zero는 개발 환경에만 적용했습니다.
- **워크플로 E2E 처리량 59 → 72 req/s(+22%)**: Langfuse·LiteLLM 트레이스로 LangGraph 노드별 토큰 사용량을 비교해 소모가 큰 노드의 프롬프트와 추론 레벨을 조정했습니다. 품질 테스트를 병행해 요청당 생성 토큰을 줄여 동일 부하 시나리오에서 다중 LLM 호출 워크플로의 E2E 처리량을 높였고, 부하 테스트 중 포착한 애플리케이션 계층 CPU 쓰로틀링은 CPU 코어 증설과 Python 워커 수 2배 조정으로 해소했습니다.
- **B200 GPU 장애 대응**: 프로덕션 클러스터에서 반복 발생한 `nvidia-smi` 무응답을 드라이버 이하 계층으로 좁히고, NVIDIA 공개 이슈와 노드 uptime을 대조해 장기 가동 조건을 찾아 벤더에 에스컬레이션했습니다. 벤더 펌웨어 수정 전까지 재부팅 주기 가이드로 서빙 가용성을 유지했습니다.
- **멀티 클러스터·Observability**: NHN Cloud NKS에서 수백 개 노드 규모의 클러스터를 기능·환경별로 분리해 ArgoCD GitOps로 운영하고, Prometheus Federation·OpenTelemetry·Jaeger·OpenSearch로 지표·트레이스·로그를 통합했습니다. CSP의 NVLink·RDMA 구성 후 MSP와 함께 nccl-tests 인수 검증에도 참여했습니다.
- **업그레이드·메모리 누수 분석**: 전체 클러스터의 Kubernetes 1.31.4 → 1.33.4 업그레이드를 완료했고, 내구성 테스트 중 발생한 SSO 세션 서버 OOM을 jstat과 힙 덤프로 메모리 누수로 좁혀 솔루션 벤더에 전달해 해결로 이어졌습니다.

#### XX은행 Gen AI 플랫폼 (2025.02 ~ 2025.07)

H100 기반 전사 AI 플랫폼 구축 및 KMS 등 7개 AI 서비스 서빙

- **TTFT 38%, 응답시간 31% 단축**: 서빙과 애플리케이션 계층을 함께 개선해 TTFT를 5.5초 → 3.4초, 응답시간을 18.9초 → 13.0초로 줄였습니다. vLLM의 TP2 구성과 배치·메모리 파라미터(`max_num_seqs`, `max_num_batched_tokens`, `chunked prefill` 등), Redis 캐시 정책, 시스템 프롬프트 중복 제거, 비동기 호출 전환을 변경 단위로 부하 테스트하며 조정한 결과입니다.
- **Observability·부하 검증**: DCGM Exporter, vLLM 메트릭, OpenTelemetry, Tempo로 GPU·추론 지표·요청 트레이스를 통합하고, 성능 테스트 팀과 7개 AI 서비스의 동시 접속자 322명·12시간 무중단 운영을 검증했습니다.
- **배포**: 온프레미스 Kubernetes에 GitLab CI/CD와 Helm 기반 배포 파이프라인을 구축했습니다.

#### XX사 FinOps 시스템 구축 (2026.08)

임직원 AI 사용량 대시보드의 첫 외부 납품 건. 운영 환경 구성, SW 설치, 서비스 배포를 단독 수행

- 폐쇄망 RHEL·Podman 환경에 맞춰 MinIO를 SeaweedFS로 대체하고 Podman rootless + Docker Compose 연동 구조를 채택했습니다. 서버 2대에 PostgreSQL·Airflow·SeaweedFS를 배포하고 S3 호환성 요건 7개를 실제 클라이언트로 검증했습니다.
- Podman rootless의 cgroup 자원 제한과 컨테이너 통신 문제를 systemd 위임 설정과 공유 네트워크로 해결했고, 외부 API 차단은 TLS 인터셉트와 URL 필터링까지 원인을 좁혀 보안 수준 완화 없는 예외 적용안을 제시했습니다.
- 5일로 배정된 SW 설치를 2일 만에 완료하고, 현장에서 발견한 문제 7건 이상을 문서화해 납품 사양서 개선을 제안했습니다.

#### XX은행 차세대 계정계 챗봇 아키텍처 설계 (2026.06 ~ 2026.08)

영업점 통합단말에서 RAG·OCR 챗봇을 쓸 수 있도록 단말 ↔ IDP·AI 플랫폼 연계 구조 설계

- 전용 중계 WAS 구축 공수·일정 제약을 고려해 단말 WEB의 리버스 프록시를 연계 지점으로 쓰는 구조를 제안했고, 자격증명 주입과 타임아웃·fallback 정책을 프록시에 집중해 보안 경계와 장애 격리를 확보했습니다.
- 장시간 OCR 호출이 단말 업무를 지연시키지 않도록 비동기 job 등록·폴링 구조를 설계하고, 원천 데이터 정규화부터 청킹·임베딩·Vector DB 적재까지의 배치 파이프라인을 설계했습니다.

#### XX은행 에이전틱 OLAP 분석환경 구축 (2026.06)

MSTR 기반 BI 포털에 OLAP 가이드·AI 보고서 생성 등 4종 에이전트 서비스 도입

- 은행 내부망 보안·스토리지 요구사항을 반영해 GitLab 기반 CI/CD 파이프라인과 구간별 리버스 프록시, Session Affinity를 구성하고 운영 기동과 성능 테스트를 마쳤습니다.

## LLM Serving Research & Open Source

개인 GPU(RTX 5070 Ti 16GB)와 k3s 홈랩에서 추론 엔진의 성능과 동작을 실험하고 블로그에 정리하고 있습니다.

### Speculative Decoding 한 스텝 프로파일링 (2026.12)

vLLM 0.33.0, Qwen3-8B-AWQ + DSpark 드래프터, RTX 5070 Ti

- 수락 길이는 동시성과 무관하게 유지되는데 TPOT 개선 배율이 C=1 1.55배에서 C=32 0.42배로 떨어지는 원인을 py-spy, PyTorch Profiler, Nsight Systems로 분해했습니다.
- 텍스트 C=8 조건에서 요청당 12토큰을 검증하면서 타깃 모델의 스텝당 검증 GPU 연산이 6.6 → 25.2ms로 늘었습니다. CPU 사용률이 100%였지만 메인 스레드 표본의 60%는 GPU 완료 대기였고, GPU는 측정 구간의 94~98% 동안 연산 중이었습니다.
- 드래프터 적재로 KV 캐시 용량이 약 4.4만에서 2.3만 토큰으로 절반 가까이 줄어들어, 높은 동시성(JSON C=32)에서는 대기열이 생기며 첫 토큰 응답시간 중앙값이 0.31초 → 2.80초로 증가했습니다.

### vLLM — Speculative Decoding dtype 오류 분석 및 CUDA 검증 (2026.11)

[Issue #55250](https://github.com/vllm-project/vllm/issues/55250) · [PR #68620](https://github.com/vllm-project/vllm/pull/68620) (머지, 검증 참여) · 블로그 [벤치마크]({{ site.baseurl }}{% post_url 2026-11-21-speculative-decoding-benchmark-5070ti %}) · [원인 분석]({{ site.baseurl }}{% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %})

- BF16으로 학습된 DFlash 드래프터를 FP16 AWQ 타깃에 붙이면 에러 없이 초안이 전부 거절되는 현상을 재현했습니다. FP16 변환 과정에서 발생한 overflow가 NaN으로 변해 드래프터 KV 캐시에 남는 경로를 코드와 계측 로그로 추적해 이슈에 공유했습니다.
- 기존 수정 PR의 초기 버전을 RTX 5070 Ti(CUDA)에서 검증해 드래프터 BF16 유지 시 평균 수락 길이가 1.00 → 3.93으로 회복된 결과를 제공했고, 해당 내용이 PR 설명에 반영됐습니다.

### KV 캐시 인지 라우팅과 KV 오프로딩 (2026.11)

블로그 [1편: 프리픽스 캐시와 라우팅]({{ site.baseurl }}{% post_url 2026-11-21-kv-cache-routing-1-prefix-cache-and-routing %}) · [2편: Go 프록시와 llm-d]({{ site.baseurl }}{% post_url 2026-11-23-kv-cache-routing-2-go-proxy-vs-llm-d %}) · [3편: KV 오프로딩]({{ site.baseurl }}{% post_url 2026-11-24-kv-cache-routing-3-cache-pressure-and-kv-offloading %})

- 프리픽스 인지 Go 프록시를 구현해 k3s 위 vLLM 파드 3개 환경에서 라운드로빈·llm-d와 비교했습니다. 평상시 캐시 적중률은 llm-d와 동일했으나(0.79, 라운드로빈 약 0.48), 라우터 재시작과 파드 축소(Go 프록시에서만 502 오류 15건) 같은 운영 이벤트에서 차이가 드러났습니다.
- GPU KV 캐시가 부족한 압박 상황에서 CPU KV 오프로딩을 적용해 재전송 첫 턴 적중률을 0.03~0.27에서 0.64~0.92로 회복했고, 지연시간 트레이드오프도 함께 측정했습니다.

### vLLM · SGLang 추론 성능 비교 (2026.12)

- Python으로 모델 서버 기동, 스트리밍 부하 생성, GPU 메트릭 수집, 생성 출력 비교를 자동화하는 벤치마크 도구를 작성해 두 엔진을 동일 조건에서 측정했습니다.
- RTX 5070 Ti에서 SGLang이 동시성 32 이상에서 느려지는 원인을 decode CUDA Graph 배치 상한(기본 8)에서 찾아 상한을 32로 조정했고, C=32 출력 처리량을 232 → 323 tok/s(약 40%)로 회복했습니다.
- vLLM v0.34.0 → v0.35.0 업그레이드 전후의 처리량(±1% 이내)과 temperature 0 출력 일치(8/8)를 비교하는 회귀 검증을 수행했습니다.

### KEDA HTTP Add-on — 스케일링 미동작 원인 분석 (2026.07)

[Issue #1692](https://github.com/kedacore/http-add-on/issues/1692) → [PR #1708](https://github.com/kedacore/http-add-on/pull/1708) (머지)

- 낮은 요청률이 소수점 3자리 반올림에서 0으로 절삭돼 scaler가 비활성으로 판정되는 원인을 Go 코드에서 찾아 이슈에 공유했고, 메인테이너가 정밀도를 6자리로 확장하는 PR을 작성해 머지됐습니다.

## Side Projects

개인·팀 프로젝트 6건 | 백엔드 / 인프라 | 2023.10 ~ 현재

Stock Agent(멀티 에이전트 주식 분석), Qriz(SQLD 학습 앱, App Store·Google Play 출시), Michi(랜덤채팅, 팀 리더), 와글와글(커뮤니티), TeenyBox(연극 정보), OTT 서비스

- AWS(ECS Fargate, EC2, S3) 환경을 Terraform으로 구성하고 GitHub Actions·Jenkins 기반 CI/CD와 Blue/Green 무중단 배포를 운영했습니다.
- NestJS·Spring Boot(Kotlin) 기반 백엔드 API를 설계·개발하고 k6·Locust 부하 테스트로 검색 API와 캐싱 성능을 개선했습니다.

## Certificates

- **AWS Certified Solutions Architect – Professional (SAP-C02)** (2026.11)
- **NVIDIA-Certified Associate: Generative AI LLMs** (2025.11)
- **Certified Kubernetes Administrator (CKA)** (2024.11)

## Education

**서울대학교** | *2017.03 ~ 2025.02*

- 지구환경과학부 학사, 계산과학 연합전공
- 자료구조, 알고리즘, 컴퓨터구조, 시스템프로그래밍, 데이터베이스 등 컴퓨터공학 전공 과목 수강
- 날씨/기후역학 연구실 인턴(2021.12 ~ 2022.02) — U-Net 기반 구름 이미지 분석, Random Forest 기반 PM 2.5 회귀 분석(Python, TensorFlow, scikit-learn)

## Languages

- **Korean**: Native
- **English**: TOEIC Speaking Advanced Low
- **Japanese**: JLPT N3
