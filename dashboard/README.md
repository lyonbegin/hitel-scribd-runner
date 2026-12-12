# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-12 22:52:32**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T13:52:27.713354+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-12T13:52:24.712837+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T13:52:28.800769+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T13:52:29.653930+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,818**
- listing_observation: **34,008**
- detail_observation: **21,213**
- region: **493**
- complex_inventory: **1,093**
- watchdog_retry_history: **431**
- legal_dongs: **467**
- districts: **25**
- capture_task: COMPLETED 89, FAILED 6, PARTIAL 406, PENDING 3, RUNNING 1, SKIPPED 1,363
- detail_task: COMPLETED 21,213, FAILED 21, PENDING 4,026, SKIPPED 558
- 복구: decision=COOLDOWN, result=START_REQUESTED, recent_technical_faults=2

## 네이버 플레이스

- place_identity: **1,160**
- capture_response: **314**
- search_page: **29**
- search_page_member: **1,969**
- place_observation: **1,969**
- stored_place_entity: **66**
- stored_place_base_entity: **173**
- stored_detail_event: **86**
- stored_base_event: **173**
- stored_place_component: **66**
- stored_excluded_response: **222**
- collection_task: COMPLETED 4, PARTIAL 117, PENDING 6,420, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 894
- place_identity: 1,160
- capture_response: 314
- search_page: 29
- search_page_member: 1,969
- place_detail_task: 1,160
- 복구: phase=RECOVERED, reason=STALLED

## 교보문고

- books: **30,259**
- rankings: **46,544**
- catalog_pages: **3,354**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 6,689, failed 67, pending 4,078, running 1
- books: 30,259
- rankings: 46,544
- pages: 3,354
- categories: 4,588
- edges: 4,557
- search_jobs: 29,789

## Scribd

- candidates: **8,328**
- book_links: **30,264**
- jobs: candidates_ready 2,140, no_result 9,060, partial 71, pending 18,518
- candidates: 8,318
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
