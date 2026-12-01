# 블로그 영어 locale 지원 설계

작성일 2026-12-01

## 의도

해외 회사 지원에 블로그를 포트폴리오로 쓰기 위해, 사이트 전체를 한국어와 영어 두 언어로 제공한다. 영어권 채용 담당자나 면접관이 어느 페이지로 들어오든 영어로 읽을 수 있어야 하고, 언어 전환은 모든 페이지에서 가능해야 한다.

## 목표

- 모든 페이지가 `/`(한국어)와 `/en/`(영어) 두 경로로 존재한다.
- 모든 페이지 상단에 KO/EN 전환 링크가 있고, 같은 글의 다른 언어 페이지로 이동한다.
- 72편 전체 글과 About, 목록 페이지 문구를 영어로 제공한다.
- 번역이 아직 없는 글은 영어 사이트에서 한국어 원문으로 보인다(깨진 링크 없음).
- 기존 한국어 URL은 하나도 바뀌지 않는다.

## 비목표

- 브라우저 언어 감지 후 자동 redirect.
- category, tag slug의 번역(URL을 양쪽에서 동일하게 유지한다).
- 3개 이상 언어 지원.
- 검색 provider 변경. `jekyll-algolia` 는 Gemfile에 없고 사용되지 않으므로 plugin 목록에서 제거만 한다.

## 반목표 (이렇게 되면 실패)

- 기계 번역 티가 나는 영어 글. 기술 용어, 수치, 실험 결과가 원문과 달라지는 번역.
- 한국어 홈/archive/pagination에 영어 글이 섞여 나오는 것.
- 배포 방식 전환 중 라이브 사이트가 내려가는 것.

## 제약

- 현재 GitHub Pages `build_type: legacy`(main branch 자동 빌드, Jekyll 3.10, `github-pages` gem). 이 빌드는 허용 목록 밖 plugin을 실행하지 않으므로 polyglot을 쓰려면 GitHub Actions 빌드로 바꿔야 한다.
- Pages source를 "GitHub Actions"로 바꾸는 것은 repo 설정 변경이며 배포 시점에 사용자 확인 후 1회 수행한다.
- 테마는 `remote_theme: mmistakes/minimal-mistakes@4.27.3` 이고 `_layouts/home.html`, `_includes/head/custom.html`, `_includes/footer/custom.html` 등 override가 있다.
- 로컬 Ruby는 3.0.7.
- 글쓰기 규칙(CLAUDE.md): 모든 글 front matter 바로 아래 AI 작성 고지 블록. push는 사용자 확인 후, PR은 draft.

## 접근 방식

검토한 방법은 세 가지다.

1. **`jekyll-polyglot` + GitHub Actions 빌드 (선택)**. plugin이 사이트를 언어별로 한 번씩 빌드해 `/en/` 트리를 만든다. 미번역 글 fallback, 내부 링크의 `/en/` 재작성이 자동이다. 대가로 배포 방식을 Actions로 바꾸고 Jekyll 4로 올려야 한다.
2. **plugin 없이 수동 구성**. 영어 글을 별도 collection으로 두고 홈/archive/categories/tags 영어판을 직접 만든다. 지금 빌드를 그대로 쓰지만 목록 페이지가 전부 이중 관리가 되고 미번역 글은 영어 쪽에 아예 없다.
3. **브라우저 자동 번역 위젯**. 기술 글 번역 품질이 낮아 지원용으로 역효과라 제외했다.

사용자가 1번을 선택했다. 목표가 "사이트 전체 locale"이고, fallback 덕분에 구조를 먼저 올리고 번역을 나눠 진행할 수 있기 때문이다.

## 검증된 사실 (throwaway spike, 2026-12-01)

repo 복사본에서 Jekyll 4.4.1 + jekyll-polyglot 1.9.0 + jekyll-remote-theme 0.6.3 + jekyll-paginate 1.1.0 으로 빌드해 확인했다.

- `languages: ["ko", "en"]`, `default_lang: "ko"` 로 `/en/` 트리 전체가 생성된다.
- `lang` 이 없는 기존 글은 한국어로 취급된다. 기존 글 front matter는 수정할 필요가 없다.
- `_posts/en/<같은 파일명>.md` 에 `lang: en` 을 넣으면 같은 permalink로 영어판이 된다. `_posts` 하위 디렉터리는 category에 영향을 주지 않는다.
- 영어 홈, archive, categories 목록에는 영어판 제목이 나오고 한국어 쪽에는 섞이지 않는다. pagination 페이지 수도 그대로다(13페이지).
- 미번역 글은 `/en/...` 에서 한국어 원문으로 fallback 된다.
- 영어 페이지의 내부 링크와 nav는 `/en/...` 으로 자동 재작성된다.
- 빌드 시간은 약 7초, Sass deprecation warning만 발생한다.

spike에서 드러난 손볼 점은 다음과 같다.

- `<html lang>` 이 양쪽 다 `en` 으로 나온다. 테마가 `site.locale` 을 쓰기 때문이며 `site.active_lang` 기준으로 바꿔야 한다.
- hreflang `<link>` 는 자동으로 들어가지 않는다. polyglot의 `{% I18n_Headers %}` 를 head에 넣어야 한다.
- root `sitemap.xml` 에 `/en/` URL이 없고 `en/sitemap.xml` 이 따로 생긴다.
- `exclude_from_localization` 에 `assets` 를 넣었는데도 `en/assets/css`, `en/assets/js` 가 생긴다. 동작에는 문제없다.

## 설계

### 빌드와 배포

- `Gemfile` 에서 `github-pages` 를 빼고 `jekyll ~> 4.3`, `jekyll-remote-theme`, `jekyll-polyglot` 과 기존 plugin들을 명시한다.
- `.github/workflows/` 에 Pages 배포 workflow를 추가한다(main push 시 build, `actions/deploy-pages` 로 배포).
- 순서는 workflow가 포함된 PR merge 직후 사용자 확인을 받아 Pages source를 Actions로 전환하는 것이다. 전환 전까지는 legacy 빌드가 계속 서비스하므로 사이트가 내려가지 않는다. 단, legacy 빌드는 polyglot을 무시하므로 전환 전에는 영어 글이 한국어 목록에 섞여 보일 수 있다. merge와 전환을 연달아 수행한다.

### 언어 구조

- 한국어가 default이며 `/` 에 그대로 둔다. 영어는 `/en/`.
- 영어 글은 `_posts/en/` 에 원문과 같은 파일명으로 두고 front matter는 `lang: en` 추가, `title` 과 `excerpt` 번역, 나머지(date, categories, tags)는 원문과 동일하게 유지한다.
- About 등 단독 페이지는 같은 permalink의 영어 파일을 `lang: en` 으로 추가한다.
- 목록 페이지 문구, site description, author bio처럼 짧은 문자열은 `_data` 의 언어별 값에서 `site.active_lang` 으로 고른다.

### 전환 UI와 SEO

- masthead에 KO/EN 전환 링크를 넣는다. 현재 페이지의 같은 경로를 가리키며, polyglot의 링크 재작성을 피하도록 `static_href` 를 쓴다.
- head에 hreflang, `<html lang>` 을 언어별로 올바르게 출력한다.
- sitemap에 두 언어 URL이 모두 포함되게 한다.

### 번역

- 대상은 72편 전체. 최근 글부터 시리즈 단위로 진행한다. 순서는 KV cache routing(3), speculative decoding(2), NVFP4(4), SGLang(5), 이후 날짜 역순.
- 코드 블록, 로그, 명령어, 수치는 그대로 둔다. 코드 주석이 한국어면 번역한다.
- 이미지 안 한국어 레이블은 1차 범위에서 그대로 두고, 해당 글 목록만 기록한다.
- 직역이 아니라 영어 기술 블로그 문체로 쓴다. 원문의 주장, 수치, 순서는 바꾸지 않는다.
- AI 고지 블록은 영어로 넣는다. `**This post was written with the help of AI.**` + `{: .notice--info}`.
- 글 내부의 다른 글 링크는 상대 경로를 유지한다(polyglot이 `/en/` 으로 바꾼다).

### 단계

legacy 빌드는 polyglot을 실행하지 않으므로, `lang: en` 파일이 legacy 빌드에 들어가면 같은 permalink의 한국어 페이지를 덮을 수 있다. 그래서 영어 콘텐츠는 Pages source 전환이 끝난 뒤에만 merge한다.

1. **PR 1, 빌드 전환**. Jekyll 4, workflow, `jekyll-algolia` 제거, CLAUDE.md 수정. polyglot과 영어 콘텐츠는 넣지 않는다. 이 PR은 legacy 빌드에서도 결과가 같다. merge 후 사용자 확인을 받아 Pages source를 Actions로 전환하고 라이브 사이트가 그대로인지 확인한다.
2. **PR 2, locale 구조**. polyglot, 전환 UI, hreflang, sitemap, 영어 About과 한국어 About 최신화, KV cache routing 3편 번역. 여기까지 되면 영어 사이트가 동작한다.
3. **PR 3 이후, 번역**. 시리즈 단위로 PR을 나눈다. 미번역 글은 fallback으로 보이므로 중간 상태도 배포 가능하다.

### 검증

- 로컬 `bundle exec jekyll build` 후 확인. 한국어 URL 목록이 전환 전후 동일한지, `/en/` 의 번역 글과 fallback 글, 전환 링크, hreflang, pagination.
- 번역 글마다 원문과 코드 블록, 수치가 일치하는지 대조.

## 내가 정한 것 (사용자가 뒤집을 수 있음)

- 한국어 사이트의 UI 문구는 지금처럼 영어로 둔다. nav, "Recent Posts", site description, author bio는 이미 영어이므로 두 언어가 같은 문구를 쓴다. 따라서 언어별로 나눌 문자열은 현재 한국어로 쓰인 것(About 본문, 글 본문, 일부 페이지 안내 문구)뿐이다.
- PR을 빌드 전환과 locale 구조로 나눈다(위 단계 참고).
- 한국어를 `/` 에 두고 영어를 `/en/` 에 둔다. 기존 URL 보존이 이유이며, 지원서에는 `/en/` 링크를 적으면 된다.
- 번역 순서(최근 시리즈 우선).
- 이미지 내 한국어 레이블은 1차에서 제외.
- 조회수(Firebase)는 `/en/` prefix를 떼고 집계해 두 언어가 같은 카운트를 공유한다.
- CLAUDE.md의 테마/빌드 설명(Minima, 자동 배포)을 PR 1에서 실제 구성에 맞게 고친다.

## builder에게 맡기는 것

- workflow 세부(action 버전, Ruby 버전, cache).
- 전환 링크와 `<html lang>` 을 위해 테마의 어떤 include/layout을 override할지.
- sitemap을 합치는 방식(`jekyll-sitemap` 유지 또는 직접 템플릿).
- 언어별 문자열을 담을 `_data` 파일 구조.
- 번역 작업을 나누는 단위와 검수 절차.

## 영어 About 페이지

원본은 사용자의 영문 CV(10쪽, 2026-12-01 제공)다. 직함, 팀명, 프로젝트명, 수치는 CV 표기를 그대로 따르고 분량만 한 화면 남짓으로 줄인다.

- 남기는 것. 한 줄 소개, Contact, LG CNS 경력 중 대표 프로젝트 3개(공공기관 Gen AI 플랫폼, 은행 Gen AI 플랫폼, Hybrid Cloud DR)와 프로젝트당 수치 중심 bullet 2~4개, 나머지 프로젝트 3개는 한 줄 요약, Open Source 2건, Skills, Certifications, Education, Languages.
- 빼는 것. Side Projects 상세, Community, Research Internship, Self Study, 프로젝트별 세부 파라미터와 절차 설명.
- Open Source와 speculative decoding 항목은 관련 블로그 글로 링크한다.
- 고객사명은 CV에서 익명 처리된 곳은 그대로 익명으로 두고, CV에 실명이 적힌 FinOps 납품 고객사는 공개 웹 페이지이므로 익명으로 쓴다(사용자가 뒤집을 수 있음).
- 한국어 About도 같은 구조와 내용으로 최신화한다(사용자 결정, 2026-12-01). 영어 초안을 기준으로 한국어로 쓰고, 팀명과 고객사 표기는 기존 한국어 About의 표기("AI아키텍처 팀", "XX은행", "XXX 기관")를 따른다. 한국어 About 수정은 `lang` 과 무관하므로 PR 1에 넣어도 된다.

초안은 아래와 같다.

```markdown
Software engineer working on LLM inference serving and GPU platforms. I enjoy learning and applying new technologies, and I value simplicity over complexity.

## Contact

- Email, Blog, GitHub (한국어 About과 동일)

## Experience

### LG CNS, AI Architecture Team
**Application Architect** | *Jan 2025 – Present*

**Gen AI Platform for a public institution** (Jul 2025 – May 2026). Hybrid IaaS + PaaS multi-cluster platform serving 4M users.

- Served gpt-oss-120b, the Qwen series, EXAONE 4.0, Gemma 4, and Whisper on a B200 GPU farm, giving LLMs full GPUs and partitioning GPUs with MIG for embedding, OCR, and STT models.
- Designed KEDA-based vLLM autoscaling that combines Prometheus metric triggers with a cron warm-up for business hours.
- Improved throughput from 59 to 72 TPS by tracing bottleneck LangGraph nodes with Langfuse and LiteLLM.
- Traced a recurring nvidia-smi hang on production nodes to long uptime (60+ days), matched it to an upstream NVIDIA issue, and escalated it to the vendor. It was confirmed as a GPU firmware defect, and a reboot-cycle guide kept LLM serving available until the fix.

**Gen AI Platform for a bank** (Feb 2025 – Jul 2025). Enterprise-wide AI platform serving 7 services.

- Improved TTFT by 38% (5.5s → 3.4s) and response time by 31% (18.9s → 13.0s) by tuning vLLM (TP2, batching and memory parameters) and the application layer.
- Built an observability stack with DCGM Exporter, vLLM metrics, OpenTelemetry, and Tempo, and verified 12 hours of uninterrupted operation with 322 concurrent users.

**Hybrid Cloud DR for a bank's AI platform** (Aug 2026 – Present).

- Designed a DR architecture between on-premise RKE2/Rancher and Azure AKS, completed the failover test, and wrote the failover runbook.
- Served Qwen3.8-27B for an in-house coding assistant with speculative decoding (built-in MTP head), with a draft acceptance rate of about 70% over 7 days of production traffic.

**Other projects.** FinOps system deployment in an air-gapped RHEL + Podman environment (Aug 2026), integration architecture for a core banking knowledge-search chatbot (Jun – Aug 2026), agentic OLAP analytics environment (Jun 2026).

## Open Source

- **KEDA HTTP Add-on** (issue #1692). Found the root cause of a scaling failure, where low request rates were rounded down to 0. Fixed in PR #1708.
- **vLLM** (PR #68620). Provided CUDA verification for a speculative decoding draft dtype fix, restoring mean acceptance length from 1.00 to 3.93.

## Skills

- **Infrastructure**: Kubernetes, Helm, Docker, Terraform, Linux
- **AI/ML serving**: vLLM, LiteLLM, Langfuse
- **Observability**: Prometheus, Grafana, OpenTelemetry, Jaeger, Loki, Tempo, OpenSearch
- **CI/CD**: GitHub Actions, GitLab CI/CD, Jenkins, ArgoCD
- **Cloud**: AWS, NHN Cloud NKS
- **Backend**: Kotlin, Java, Spring Boot, Python

## Certifications

- AWS Certified Solutions Architect – Professional (Nov 2026)
- NVIDIA-Certified Associate: Generative AI LLMs (Nov 2025)
- Certified Kubernetes Administrator (Nov 2024)

## Education

**Seoul National University** | *Mar 2017 – Feb 2025*. B.S. in Earth and Environmental Sciences, double major in Computational Science.

## Languages

Korean (native), English (TOEIC Speaking Advanced Low), Japanese (JLPT N3)
```
