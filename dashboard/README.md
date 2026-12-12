# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-12 23:30:32**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T14:30:25.640216+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-12T14:30:23.882451+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T14:30:15.738231+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T14:29:49.342497+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,875**
- listing_observation: **34,360**
- detail_observation: **21,243**
- region: **493**
- complex_inventory: **1,093**
- watchdog_retry_history: **769**
- legal_dongs: **467**
- districts: **25**
- capture_task: COMPLETED 89, FAILED 2, PARTIAL 365, PENDING 23, RUNNING 1, SKIPPED 1,388
- detail_task: COMPLETED 21,243, PENDING 4,310, SKIPPED 322
- 복구: decision=COOLDOWN, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **1,182**
- capture_response: **315**
- search_page: **30**
- search_page_member: **2,039**
- place_observation: **2,039**
- stored_place_entity: **66**
- stored_place_base_entity: **195**
- stored_detail_event: **86**
- stored_base_event: **195**
- stored_place_component: **66**
- stored_excluded_response: **244**
- collection_task: COMPLETED 5, PARTIAL 136, PENDING 6,401, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 916
- place_identity: 1,182
- capture_response: 315
- search_page: 30
- search_page_member: 2,039
- place_detail_task: 1,182
- 복구: phase=RECOVERED, reason=STALLED

## 교보문고

- books: **30,867**
- rankings: **47,856**
- catalog_pages: **3,448**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 6,877, failed 68, pending 3,934, running 1
- books: 30,867
- rankings: 47,856
- pages: 3,448
- categories: 4,588
- edges: 4,557
- search_jobs: 30,390

## Scribd

- candidates: **8,504**
- book_links: **30,873**
- jobs: candidates_ready 2,185, no_result 9,196, partial 71, pending 18,938
- candidates: 8,504
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
