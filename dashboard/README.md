# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-14 04:38:03**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-13T19:38:03.214803+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟠 일부 장애 | 2026-12-13T19:36:20.967014+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🔴 접근 제한 | 2026-12-13T17:31:57.340810+00:00 | 실행 중 | collector: 중지, watchdog: 실행 |
| Scribd | 🔴 접근 제한 | 2026-12-13T11:17:00.564799+00:00 | 실행 중 | search: 중지, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **26,840**
- listing_observation: **54,883**
- detail_observation: **22,237**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **4,112**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **50**
- capture_task: COMPLETED 88, PARTIAL 446, PENDING 3, RUNNING 1, SKIPPED 1,330
- detail_task: COMPLETED 22,237, PENDING 4,113, SKIPPED 490
- 복구: decision=HEALTHY, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **4,672**
- capture_response: **523**
- search_page: **238**
- search_page_member: **15,195**
- place_observation: **15,195**
- stored_place_entity: **218**
- stored_place_base_entity: **1,286**
- stored_detail_event: **336**
- stored_base_event: **1,383**
- stored_place_component: **218**
- stored_excluded_response: **4,254**
- detail_recent_30m: **0**
- collection_task: COMPLETED 206, PARTIAL 492, PENDING 6,021, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 4,406
- place_identity: 4,672
- capture_response: 523
- search_page: 238
- search_page_member: 15,195
- place_detail_task: 4,672
- 복구: phase=RECOVERED, reason=STALLED

## 교보문고

- books: **74,604**
- rankings: **148,711**
- catalog_pages: **9,516**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 14,078, failed 385, pending 740
- books: 74,604
- rankings: 148,711
- pages: 9,516
- categories: 4,588
- edges: 4,557
- search_jobs: 73,110

## Scribd

- candidates: **11,871**
- book_links: **74,643**
- jobs: candidates_ready 3,102, no_result 13,238, partial 171, pending 56,599
- candidates: 11,871
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
