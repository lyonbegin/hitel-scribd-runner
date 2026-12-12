# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-13 00:18:17**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟡 대기 | 2026-12-12T15:17:46.199824+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟠 일부 장애 | 2026-12-12T15:17:47.095786+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T15:16:52.458762+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T15:16:36.257225+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,903**
- listing_observation: **34,603**
- detail_observation: **21,245**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **845**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **2**
- capture_task: COMPLETED 88, PARTIAL 347, PENDING 24, SKIPPED 1,409
- detail_task: COMPLETED 21,245, PENDING 4,304, SKIPPED 354
- 복구: decision=LOCAL_PROCESS_STOPPED, result=START_REQUESTED, recent_technical_faults=2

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
- collection_task: COMPLETED 8, PARTIAL 150, PENDING 6,387, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 946
- place_identity: 1,212
- capture_response: 318
- search_page: 33
- search_page_member: 2,249
- place_detail_task: 1,212
- 복구: phase=RECOVERED, reason=OPERATOR_DETAIL_PACING_UPDATE

## 교보문고

- books: **31,390**
- rankings: **49,095**
- catalog_pages: **3,563**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 7,109, failed 69, pending 3,733, running 1
- books: 31,390
- rankings: 49,095
- pages: 3,563
- categories: 4,588
- edges: 4,557
- search_jobs: 30,907

## Scribd

- candidates: **8,776**
- book_links: **31,397**
- jobs: candidates_ready 2,254, no_result 9,334, partial 73, pending 19,246
- candidates: 8,776
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
