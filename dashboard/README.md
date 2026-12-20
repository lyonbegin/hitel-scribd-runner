# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-21 06:40:53**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟠 일부 장애 | 2026-12-20T21:40:52.310638+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | RECOVERING | 2026-12-15T10:19:33.221525+00:00 | COLLECTOR_EXITED | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🔴 접근 제한 | 2026-12-13T17:31:57.340810+00:00 | 실행 중 | collector: 중지, watchdog: 실행 |
| Scribd | 🔴 접근 제한 | 2026-12-13T11:17:00.564799+00:00 | 실행 중 | search: 중지, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **29,627**
- listing_observation: **133,501**
- detail_observation: **24,559**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **9,942**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **1**
- capture_task: COMPLETED 88, PARTIAL 353, PENDING 22, RUNNING 1, SKIPPED 1,404
- detail_task: COMPLETED 24,559, PENDING 4,764, SKIPPED 304
- 복구: decision=HEALTHY, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **6,298**
- capture_response: **870**
- search_page: **585**
- search_page_member: **36,433**
- place_observation: **36,433**
- stored_place_entity: **395**
- stored_place_base_entity: **2,345**
- stored_detail_event: **824**
- stored_base_event: **2,760**
- stored_place_component: **395**
- stored_excluded_response: **12,032**
- detail_recent_30m: **0**
- collection_task: COMPLETED 530, PARTIAL 693, PENDING 5,764
- place_detail_task: PARTIAL 266, PENDING 6,032
- place_identity: 6,298
- capture_response: 870
- search_page: 585
- search_page_member: 36,433
- place_detail_task: 6,298
- 복구: phase=RECOVERY_STARTED, reason=COLLECTOR_EXITED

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
