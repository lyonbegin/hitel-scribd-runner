# 수집기 4종 통합 현황

갱신 시각 (KST): **2026-12-13 13:53:29**

[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)

| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |
|---|---|---|---|---|
| 네이버 부동산 | 🟠 일부 장애 | 2026-12-13T04:53:09.163612+00:00 | RUNNING | collector: 실행, watchdog: 실행 |
| 네이버 플레이스 | 🟢 실행 중 | 2026-12-13T04:52:31.712015+00:00 | RUNNING | watchdog: 실행, legacy_collector: 중지 |
| 교보문고 | 🟢 실행 중 | 2026-12-13T04:53:11.073169+00:00 | 실행 중 | collector: 실행, watchdog: 실행 |
| Scribd | 🟢 실행 중 | 2026-12-13T04:51:56.930554+00:00 | 실행 중 | search: 실행, ingest: 실행, watchdog: 실행 |

## 네이버 부동산

- article: **26,040**
- listing_observation: **39,463**
- detail_observation: **21,304**
- region: **493**
- complex_inventory: **1,097**
- watchdog_retry_history: **2,265**
- legal_dongs: **467**
- districts: **25**
- detail_recent_30m: **0**
- capture_task: COMPLETED 88, PARTIAL 345, SKIPPED 1,435
- detail_task: COMPLETED 21,304, PENDING 4,410, SKIPPED 326
- 복구: decision=QUEUE_WAITING_RETRY, result=START_REQUESTED, recent_technical_faults=1

## 네이버 플레이스

- place_identity: **2,540**
- capture_response: **397**
- search_page: **112**
- search_page_member: **7,264**
- place_observation: **7,264**
- stored_place_entity: **124**
- stored_place_base_entity: **649**
- stored_detail_event: **177**
- stored_base_event: **667**
- stored_place_component: **124**
- stored_excluded_response: **1,605**
- detail_recent_30m: **6**
- collection_task: COMPLETED 87, PARTIAL 360, PENDING 6,167, RUNNING 1
- place_detail_task: PARTIAL 266, PENDING 2,274
- place_identity: 2,540
- capture_response: 397
- search_page: 112
- search_page_member: 7,264
- place_detail_task: 2,540
- 복구: phase=RECOVERED, reason=STALLED

## 교보문고

- books: **49,890**
- rankings: **88,228**
- catalog_pages: **6,186**
- categories: **4,588**
- category_edges: **4,557**
- jobs: completed 10,748, failed 193, pending 1,532, running 1
- books: 49,890
- rankings: 88,228
- pages: 6,186
- categories: 4,588
- edges: 4,557
- search_jobs: 49,040

## Scribd

- candidates: **10,809**
- book_links: **49,920**
- jobs: candidates_ready 2,839, no_result 12,209, partial 134, pending 33,858
- candidates: 10,809
- network_requests: 0

이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.
