# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-13 00:25:27**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟡 대기 | 2026-12-12T15:25:26.494415+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟠 일부 장애 | 2026-12-12T15:24:04.646981+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T15:25:22.837051+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T15:25:20.733607+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,926**
- listing_observation: **34,703**
- detail_observation: **21,247**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **845**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **4**
- capture_task: COMPLETED 88, PARTIAL 352, PENDING 12, SKIPPED 1,416
- detail_task: COMPLETED 21,247, PENDING 4,312, SKIPPED 367
- 복구: decision=HEALTHY, result=START_REQUESTED, recent_technical_faults=3

## 네이버 플레이스

- place_identity: **1,212**
- capture_response: **318**
- search_page: **33**
- search_page_member: **2,249**
- place_observation: **2,249**
- stored_place_entity: **66**
- stored_place_base_entity: **228**
- stored_detail_event: **86**
- stored_base_event: **228**
- stored_place_component: **66**
- stored_excluded_response: **298**
- detail_recent_30m: **0**
- collection_task: COMPLETED 8, PARTIAL 156, PENDING 6,382
- place_detail_task: PARTIAL 266, PENDING 946
- place_identity: 1,212
- capture_response: 318
- search_page: 33
- search_page_member: 2,249
- place_detail_task: 1,212
- 복구: phase=RECOVERED, reason=OPERATOR_DETAIL_PACING_UPDATE

## 교보문고

- books: **31,552**
- rankings: **49,378**
- catalog_pages: **3,586**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 7,155, failed 69, pending 3,696, running 1
- books: 31,552
- rankings: 49,378
- pages: 3,586
- categories: 4,588
- edges: 4,557
- search_jobs: 31,066

## Scribd

- candidates: **8,810**
- book_links: **31,559**
- jobs: candidates_ready 2,261, no_result 9,363, partial 74, pending 19,368
- candidates: 8,810
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
