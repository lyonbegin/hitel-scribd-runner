# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-12 21:36:45**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T12:36:43.892342+00:00 | BETWEEN_TASKS | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🔴 중지 | 2026-12-12T11:41:51.538408+00:00 | RUNNING | watchdog: 실행, collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T12:36:32.537350+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟠 일부 장애 | 2026-12-12T12:36:28.410042+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,749**
- listing_observation: **33,584**
- detail_observation: **21,211**
- region: **493**
- complex_inventory: **1,093**
- watchdog_retry_history: **27**
- capture_task: COMPLETED 90, FAILED 14, PARTIAL 480, PENDING 2, RUNNING 1, SKIPPED 1,281
- detail_task: COMPLETED 21,211, FAILED 64, PENDING 3,693, SKIPPED 781
- 복구: decision=HEALTHY, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **1,154**
- capture_response: **312**
- search_page: **27**
- search_page_member: **1,890**
- place_observation: **1,890**
- place_identity: 1,154
- capture_response: 312
- search_page: 27
- search_page_member: 1,890
- place_detail_task: 1,154
- 복구: phase=RECOVERED, reason=OPERATOR_BASE_MODULE_ACTIVATION

## 교보문고

- books: **29,258**
- rankings: **44,640**
- catalog_pages: **3,185**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 6,347, failed 126, pending 4,311, running 1
- books: 29,258
- rankings: 44,640
- pages: 3,185
- categories: 4,588
- edges: 4,557
- search_jobs: 28,819

## Scribd

- candidates: **8,033**
- jobs: candidates_ready 2,069, no_result 8,782, partial 119, pending 17,849
- pid: 67,483
- candidates: 8,033
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
