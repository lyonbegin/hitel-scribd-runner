# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-13 00:08:38**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟢 실행 중 | 2026-12-12T15:08:35.661152+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-12T15:08:37.781133+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-12T15:08:39.181813+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-12T15:08:33.567651+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **25,902**
- listing_observation: **34,541**
- detail_observation: **21,244**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **818**
- legal_dongs: **467**
- districts: **25**
- capture_task: COMPLETED 88, PARTIAL 349, PENDING 15, RUNNING 1, SKIPPED 1,415
- detail_task: COMPLETED 21,244, PENDING 4,301, SKIPPED 357
- 복구: decision=COOLDOWN, result=START_REQUESTED

## 네이버 플레이스

- place_identity: **1,207**
- capture_response: **317**
- search_page: **32**
- search_page_member: **2,179**
- place_observation: **2,179**
- stored_place_entity: **66**
- stored_place_base_entity: **227**
- stored_detail_event: **86**
- stored_base_event: **227**
- stored_place_component: **66**
- stored_excluded_response: **297**
- collection_task: COMPLETED 7, PARTIAL 145, PENDING 6,392, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 941
- place_identity: 1,207
- capture_response: 317
- search_page: 32
- search_page_member: 2,179
- place_detail_task: 1,207
- 복구: phase=RECOVERED, reason=STALLED

## 교보문고

- books: **31,274**
- rankings: **48,913**
- catalog_pages: **3,544**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 7,070, failed 69, pending 3,768, running 1
- books: 31,274
- rankings: 48,913
- pages: 3,544
- categories: 4,588
- edges: 4,557
- search_jobs: 30,794

## Scribd

- candidates: **8,724**
- book_links: **31,281**
- jobs: candidates_ready 2,242, no_result 9,305, partial 73, pending 19,174
- candidates: 8,724
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
