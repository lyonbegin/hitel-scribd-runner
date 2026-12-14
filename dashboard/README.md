# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-14 17:46:10**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-14T08:46:09.964587+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-14T08:46:10.286942+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🔴 접근 제한 | 2026-12-13T17:31:57.340810+00:00 | 실행 중 | collector: 중지, watchdog: 실행 |
| Scribd | 🔴 접근 제한 | 2026-12-13T11:17:00.564799+00:00 | 실행 중 | search: 중지, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **28,196**
- listing_observation: **88,994**
- detail_observation: **23,244**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **6,692**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **90**
- capture_task: COMPLETED 88, PARTIAL 434, PENDING 22, RUNNING 1, SKIPPED 1,323
- detail_task: COMPLETED 23,244, PENDING 4,479, SKIPPED 473
- 복구: decision=COOLDOWN, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **5,393**
- capture_response: **680**
- search_page: **395**
- search_page_member: **24,971**
- place_observation: **24,971**
- stored_place_entity: **298**
- stored_place_base_entity: **1,832**
- stored_detail_event: **524**
- stored_base_event: **2,014**
- stored_place_component: **298**
- stored_excluded_response: **7,431**
- detail_recent_30m: **8**
- collection_task: COMPLETED 358, PARTIAL 624, PENDING 5,860, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 5,127
- place_identity: 5,393
- capture_response: 680
- search_page: 395
- search_page_member: 24,971
- place_detail_task: 5,393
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
