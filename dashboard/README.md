# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-15 14:44:31**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-15T05:44:30.825651+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟠 일부 장애 | 2026-12-15T05:44:24.543842+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🔴 접근 제한 | 2026-12-13T17:31:57.340810+00:00 | 실행 중 | collector: 중지, watchdog: 실행 |
| Scribd | 🔴 접근 제한 | 2026-12-13T11:17:00.564799+00:00 | 실행 중 | search: 중지, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **29,236**
- listing_observation: **122,781**
- detail_observation: **24,198**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **9,003**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **86**
- capture_task: COMPLETED 88, PARTIAL 445, PENDING 3, RUNNING 1, SKIPPED 1,331
- detail_task: COMPLETED 24,198, PENDING 4,567, SKIPPED 471
- 복구: decision=HEALTHY, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **6,056**
- capture_response: **820**
- search_page: **535**
- search_page_member: **33,358**
- place_observation: **33,358**
- stored_place_entity: **377**
- stored_place_base_entity: **2,225**
- stored_detail_event: **746**
- stored_base_event: **2,582**
- stored_place_component: **377**
- stored_excluded_response: **10,838**
- detail_recent_30m: **16**
- collection_task: COMPLETED 484, PARTIAL 671, PENDING 5,792, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 5,790
- place_identity: 6,056
- capture_response: 820
- search_page: 535
- search_page_member: 33,358
- place_detail_task: 6,056
- 복구: phase=RECOVERED, reason=COLLECTOR_EXITED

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
