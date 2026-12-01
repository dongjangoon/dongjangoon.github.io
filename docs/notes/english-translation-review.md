# 영어 번역 검수 메모

영어판을 만들면서 검수 에이전트가 "저자 확인 필요"로 남긴 항목이다. 번역은 한국어 원문을 그대로 따랐고, 아래 항목은 원문 자체가 모호하거나 오타, 기술적 불일치로 보이는 곳이다. 원문을 고치면 영어판도 같이 고쳐야 한다.

## KV cache routing 시리즈

- 3편. "전체 적중률도 0.07에서 0.25까지 올랐습니다"는 값처럼 읽히지만 표(0.78→0.85, 0.58→0.83) 기준으로는 증가폭이다. 영어판은 증가폭으로 옮겼다.
- 3편. "1편에서 언급했던 5,000~12,000토큰짜리 프로덕션 시스템 프롬프트"라고 하지만 1편에는 이 수치가 없다.
- 2편. "StatefulSet 3개"는 StatefulSet이 세 개인 것처럼 읽힌다. 영어판은 "StatefulSet with 3 replicas"로 옮겼다.
- 2편. "밀려난 캐시를 CPU 메모리에 옮겨 두는 KV 오프로딩"은 3편의 "밀려날 때 옮기는 것이 아니라 미리 복사"와 어긋난다.

## Speculative decoding 시리즈

- 1편. "타깃은 Qwen3.8-27B(BF16)". 다른 곳의 타깃은 Qwen3-8B라서 오타처럼 보인다. 원문대로 두었다.

## 2026-02 글

- CRI gRPC 글. "`hostname`이라는 9바이트 문자열"인데 `hostname`은 8바이트다.
- CRI gRPC 글. "JSON (텍스트, 58 bytes)"인데 예시 JSON은 약 87바이트다.
- Langfuse 글. "기존 프로젝트에서는 Jaeger를 사용했지만"의 기존 프로젝트가 "실제 프로젝트", "저희 프로젝트"와 같은 프로젝트인지 불분명하다.
- Langfuse 글. "테스트 환경을 만들고 있습니다"는 진행 중으로 읽히는데 글은 완료된 것으로 서술한다.
- Prometheus Operator 글. "이것이 가능한 이유는 API Server의 API Aggregation Layer 때문입니다". CRD는 aggregation layer가 아니라 apiextensions-apiserver가 처리한다.
- Prometheus Operator 글. Operator 그림은 `retention: 7d`인데 도입부와 CR은 15일이다.
- Prometheus Operator 글. CRD 표는 scrape_config가 "Prometheus ConfigMap에" 들어간다고 하지만 뒤 절에서는 Secret이라고 한다.
- Packet flow 글, 네트워크 심화 글. "이전 글" 링크 형식이 서로 다르다. `/kubernetes/kubernetes-packet-flow-multicluster` 는 실제 URL과 달라 깨진 링크로 보인다.
- Packet flow 글. Pod sandbox, same-node, Transit Gateway 그림은 원문에서 테두리가 1~2칸 어긋나 있다. 한글이 없는 블록이라 영어판에도 그대로 남았다.
- Resource creation flow 글. Control Plane 그림도 같은 이유로 테두리가 어긋난 채 남았다.

## 2026-01 글

- vLLM Kubernetes 배포 글. 파라미터 표의 "(awq, gptq, fp8)". `gptq` 표기가 오타인지 확인 필요.
- AWQ 글. "Batch 32: +11% (… 연산량 차이로 역전 가능성)"이 "모든 배치 크기에서 AWQ가 우위"와 나란히 있어 어색하다. 영어판은 batch 32 이후의 가능성으로 옮겼다.
- AWQ 글. "VRAM 사용량" 아래의 "GPU 사용률: ~60% / ~97%"는 VRAM 사용률을 뜻하는 것으로 보인다. 영어판은 "GPU utilization"으로 옮겼다.
- systemd 글. "# 여러 파일 (없어도 에러 안남)" 아래에 `EnvironmentFile=-...` 한 줄만 있다. "여러 파일"이 맞지 않아 보인다.
- systemd 글. `journalctl` 예시 날짜가 2026년 글인데 "2025-01-27"이다.
- vCPU 글. `lscpu` 출력은 socket당 96코어, NUMA node 4개인데 NUMA 그림은 "48코어×2스레드", node 2개다.

## 2025-11, 12 글

- LLM 기초 노트(2025-11-04). 기술적으로 느슨해 보이는 문장을 원문 그대로 옮겼다.
  - transformer. "첫 출력 토큰이 다음 트랜스포머 블록의 입력값으로 들어감" (다음 block이 아니라 다음 forward pass로 보인다)
  - llm-inference. "사용자 입력과 중간 토큰을 종합하여 최종 토큰 생성 여부를 결정"
  - llm-inference. "파라미터 크기를 줄여 메모리 대역폭 감소"
  - kv-caching. "첫번째 토큰은 앞선 (N-1)개 토큰과의 조합을" (첫 번째인지 마지막 토큰인지)
  - kv-caching. "각 레이어의 계산이 동시에 이루어짐"
  - vllm-pagedattention. "동일한 개수의 토큰(바이트)"
- GPU 할당 글. "GPU를 사용하는 Pod에서 GPU를 사용하지 않기 위해 `nvidia.com/gpu: 0`으로"를 "평소 GPU를 쓰는 Pod"로 해석해 옮겼다.
- GPU 할당 글. "1번 카드", "1번 GPU"가 index 1인지 첫 번째 카드인지 불분명하다.
- Redis 글. "Cluster Bus: 16379 포트 사용"은 기본 포트 6379일 때만 맞다(bus 포트 = data 포트 + 10000).
- Redis 글. Redis Cluster 그림 안쪽 줄이 테두리보다 1칸 짧다(원문 그대로).
- containerd 글. "opensearch 작업 역시도 … cordon 작업 과정이 먼저 선행되었어야 하는 부분입니다"를 "cordon부터 했어야 했다"로 옮겼다.

## 2025-09 중순 ~ 2025-10 글

- Claude Code 오픈소스 기여 도전기 1, 3편. "Grafana Foundation"이라는 조직은 없다. Grafana Labs를 뜻하는 것으로 보인다. 영어판은 원문대로 두었다.
- 도전기 1편. "생산성 있는 기여: 60%의 DevOps 팀이…"에서 "생산성 있는"의 의미와 60% 수치의 출처가 불분명하다.
- 도전기 1편. 2편 예고가 "Alloy-Kafka 통합과 이슈 재현"인데 실제 2편은 k3d와 ingress-nginx 구성이다.
- 도전기 3편. 코드 주석 "// 로그 수집"이 Alloy 자체 로깅을 설정하는 `logging {}` 블록 위에 있다.
- 도전기 4편. "사용자가 기존 분산 모드 Loki를 제거했습니다"만 AI 화자 시점이다. 영어판도 "The user removed"로 두었다.
- OpenStack DNS 글. "`openstacklocal` 도메인을 통해 서로를 인식하고 넘버링"의 동작 방식이 불분명하다.
- OpenStack DNS 글. "오픈소스이고 검토가 부족하다고 생각해 적용은 보류"의 이유가 불분명하다(kubelet도 오픈소스).
- OpenSearch ulimit 글. "65536  # 64KB로 제한됨". `ulimit -l` 단위는 KB라서 64MB로 보인다.
- Cinder 글. "fsGroup을 3000으로 설정해도"인데 예시는 fsGroup 2000이다.
- Cinder 글. excerpt "Storageclass로 … Driver로 사용하며"는 조사 오타로 보인다.
- 원문은 "Openstack", "Github", "Storageclass"로 쓰지만 영어판은 "OpenStack", "GitHub", "StorageClass"로 통일했다.

## 2025-09-10 글

- Loki 배포 모드 글. "클라이언트에서 적절한 헤더를 전송하지 않으면 인증 에러가 발생합니다". `auth_enabled: false`면 Loki는 `X-Scope-OrgID`를 요구하지 않는다.
- Loki 배포 모드 글. `kubectl create backup loki-backup-...` 은 kubectl 명령이 아니다.
- Loki 배포 모드 글. `max_chunk_age` 주석 "청크 최대 보존 시간". 이 설정은 보존 기간이 아니라 flush 전까지의 시간이다.
- 운영 최적화 글. "PVC Retain 정책". reclaim policy는 PVC가 아니라 PV/StorageClass의 속성이다.
- 보안 강화 글. "오히려 ClusterRole의 특정 네임스페이스에서 재사용하기 위해"는 "ClusterRole을"의 오타로 보인다.
- 보안 강화 글. "스테이징 네임스페이스만 허용"이 바로 위 주석("production만")과 어긋난다.
- HA 글. "하지만 설정 자체는 비슷합니다"가 무엇과 비슷하다는 것인지 불분명하다.

## 2025-09-07 글

- Redis 아키텍처 글. "데이터베이스별 사용 패턴 고려" 절의 내용은 영역별 인스턴스다. "영역별"의 오기로 보인다.
- Redis 아키텍처 글. "지역별 캐시". 다른 곳은 "영역"을 쓴다.
- Redis 아키텍처 글. "redis_master_repl_offset: 복제 지연", "redis_keyspace_hits_total: 캐시 히트율". 각각 offset과 counter이지 지연이나 비율이 아니다.
- Redis 아키텍처 글. 원문과 코드가 Master/Slave를 써서 영어판도 Slave로 두었다(2025-12-19 글은 Replica).
- JVM GC 글. 예시 1에서 `JVM_HEAP_SIZE` 를 export만 하고 쓰지 않는데 본문은 "고정 크기 힙 메모리"라고 한다.
- Kafka 디스크 로그 글. 표의 "복제 오버헤드 | 복제본 수에 반비례"는 반대로 읽힌다. 복제본이 늘수록 처리량이 줄어든다는 뜻으로 보인다.
- Kafka 토픽 관리 글. "파티션 수는 예상 로드의 2배로 설정". 개수와 부하를 비교해서 단위가 불분명하다.
- Fluent Bit 글. "기준 2년, 향후 5년까지 확대 예정(2025년 1월 개정)"과 결론의 "최소 5년 보관" 중 어느 쪽이 현재 요건인지 불분명하다.
- HTTP 글. "미리 알려진 크기의 청크로 데이터 전송". 영어판은 "각 chunk 앞에 크기를 알린다"로 옮겼다.
- CORS 글. "세션, 쿠키 정보를 획득해서 악성 스크립트를 실행하도록 하면"은 CSRF보다 XSS나 session hijacking 설명에 가깝다.
- CORS 글. "Authentication 쿠키 외에 CSRF 토큰이 담긴 쿠키 확인"은 double-submit cookie 패턴으로 보인다. 원문대로 옮겼다.
- CORS 글. MDN 참고 링크가 `/ko/` 페이지다. URL은 그대로 두었다.
