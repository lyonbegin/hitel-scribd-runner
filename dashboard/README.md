# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-13 00:28:52**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T15:28:49.478487+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟠 일부 장애 | 2026-12-12T15:27:53.036515+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T15:28:46.884484+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T15:28:46.183458+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,928**
- listing_observation: **34,743**
- detail_observation: **21,247**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **845**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **4**
- capture_task: COMPLETED 88, PARTIAL 353, PENDING 5, RUNNING 1, SKIPPED 1,421
- detail_task: COMPLETED 21,247, PENDING 4,312, SKIPPED 369
- 복구: decision=HEALTHY, result=START_REQUESTED, recent_technical_faults=1

## 네이버 플레이스

- place_identity: **1,282**
- capture_response: **320**
- search_page: **35**
- search_page_member: **2,359**
- place_observation: **2,359**
- stored_place_entity: **66**
- stored_place_base_entity: **228**
- stored_detail_event: **86**
- stored_base_event: **228**
- stored_place_component: **66**
- stored_excluded_response: **298**
- detail_recent_30m: **0**
- collection_task: COMPLETED 10, PARTIAL 156, PENDING 6,380, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 1,016
- place_identity: 1,282
- capture_response: 320
- search_page: 35
- search_page_member: 2,359
- place_detail_task: 1,282
- 복구: phase=RECOVERED, reason=OPERATOR_DETAIL_PACING_UPDATE

## 교보문고

- books: **31,655**
- rankings: **49,501**
- catalog_pages: **3,596**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 7,174, failed 69, pending 3,679, running 1
- books: 31,655
- rankings: 49,501
- pages: 3,596
- categories: 4,588
- edges: 4,557
- search_jobs: 31,167

## Scribd

- candidates: **8,829**
- book_links: **31,662**
- jobs: candidates_ready 2,265, no_result 9,375, partial 74, pending 19,453
- candidates: 8,829
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
