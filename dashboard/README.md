# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-12 21:42:41**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T12:42:40.843438+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-12T12:42:41.193852+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T12:42:39.598052+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T12:42:35.476694+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,749**
- listing_observation: **33,584**
- detail_observation: **21,211**
- region: **493**
- complex_inventory: **1,093**
- watchdog_retry_history: **51**
- legal_dongs: **467**
- districts: **25**
- capture_task: COMPLETED 90, FAILED 6, PARTIAL 465, PENDING 17, RUNNING 1, SKIPPED 1,289
- detail_task: COMPLETED 21,211, FAILED 64, PENDING 3,693, SKIPPED 781
- 복구: decision=COOLDOWN, result=START_REQUESTED, recent_technical_faults=5

## 네이버 플레이스

- place_identity: **1,154**
- capture_response: **312**
- search_page: **27**
- search_page_member: **1,890**
- place_observation: **1,890**
- stored_place_entity: **56**
- stored_place_base_entity: **64**
- stored_detail_event: **56**
- stored_base_event: **64**
- stored_place_component: **56**
- collection_task: COMPLETED 3, PARTIAL 98, PENDING 6,439, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 888
- place_identity: 1,154
- capture_response: 312
- search_page: 27
- search_page_member: 1,890
- place_detail_task: 1,154
- 복구: phase=RECOVERED, reason=OPERATOR_BASE_MODULE_ACTIVATION

## 교보문고

- books: **29,392**
- rankings: **44,827**
- catalog_pages: **3,197**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 6,372, failed 127, pending 4,292, running 1
- books: 29,392
- rankings: 44,827
- pages: 3,197
- categories: 4,588
- edges: 4,557
- search_jobs: 28,951

## Scribd

- candidates: **8,037**
- book_links: **29,397**
- jobs: candidates_ready 2,071, no_result 8,809, partial 120, pending 17,951
- candidates: 8,037
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
