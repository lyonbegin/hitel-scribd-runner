# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-12 21:58:29**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T12:58:11.219013+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-12T12:55:47.963923+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T12:58:23.806650+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T12:58:18.207775+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,786**
- listing_observation: **33,628**
- detail_observation: **21,212**
- region: **493**
- complex_inventory: **1,093**
- watchdog_retry_history: **140**
- legal_dongs: **467**
- districts: **25**
- capture_task: COMPLETED 89, FAILED 6, PARTIAL 451, PENDING 16, RUNNING 1, SKIPPED 1,305
- detail_task: COMPLETED 21,212, FAILED 21, PENDING 3,793, SKIPPED 760
- 복구: decision=COOLDOWN, result=START_REQUESTED, recent_technical_faults=6

## 네이버 플레이스

- place_identity: **1,160**
- capture_response: **313**
- search_page: **28**
- search_page_member: **1,899**
- place_observation: **1,899**
- stored_place_entity: **57**
- stored_place_base_entity: **67**
- stored_detail_event: **57**
- stored_base_event: **67**
- stored_place_component: **57**
- collection_task: COMPLETED 3, PARTIAL 104, PENDING 6,434
- place_detail_task: PARTIAL 266, PENDING 894
- place_identity: 1,160
- capture_response: 313
- search_page: 28
- search_page_member: 1,899
- place_detail_task: 1,160
- 복구: phase=RECOVERED, reason=COLLECTOR_EXITED

## 교보문고

- books: **29,581**
- rankings: **45,213**
- catalog_pages: **3,231**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 6,442, failed 65, pending 4,294, running 1
- books: 29,581
- rankings: 45,213
- pages: 3,231
- categories: 4,588
- edges: 4,557
- search_jobs: 29,129

## Scribd

- candidates: **8,074**
- book_links: **29,586**
- jobs: candidates_ready 2,086, no_result 8,863, partial 69, pending 18,111
- candidates: 8,073
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
