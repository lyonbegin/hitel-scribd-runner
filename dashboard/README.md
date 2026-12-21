# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-21 15:26:14**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟡 대기 | 2026-12-21T06:26:04.005347+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-21T06:26:09.194851+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🔴 접근 제한 | 2026-12-13T17:31:57.340810+00:00 | 실행 중 | collector: 중지, watchdog: 실행 |
| Scribd | 🔴 접근 제한 | 2026-12-13T11:17:00.564799+00:00 | 실행 중 | search: 중지, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **32,223**
- listing_observation: **161,379**
- detail_observation: **26,263**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **12,394**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **69**
- capture_task: COMPLETED 88, PARTIAL 446, SKIPPED 1,334
- detail_task: COMPLETED 26,263, PENDING 5,426, SKIPPED 534
- 복구: decision=QUEUE_WAITING_RETRY, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **7,004**
- capture_response: **998**
- search_page: **713**
- search_page_member: **43,988**
- place_observation: **43,988**
- stored_place_entity: **478**
- stored_place_base_entity: **2,792**
- stored_detail_event: **1,004**
- stored_base_event: **3,408**
- stored_place_component: **478**
- stored_excluded_response: **15,062**
- detail_recent_30m: **24**
- collection_task: COMPLETED 645, PARTIAL 716, PENDING 5,721
- place_detail_task: PARTIAL 266, PENDING 6,738
- place_identity: 7,000
- capture_response: 997
- search_page: 712
- search_page_member: 43,918
- place_detail_task: 7,000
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
