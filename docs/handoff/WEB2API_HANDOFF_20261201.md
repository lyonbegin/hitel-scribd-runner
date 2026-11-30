# HITEL Web2API 개발 인계서
작성 기준: 2026-12-01 KST. 소스 기준 커밋: 6f845cd625bcff7c02479983a4b5696ff5b42817.

## 1. 결론 — 실동작 실패
현재 수정본은 실제 ChatGPT 화면에서 질문을 전송하고 답변을 표시하는 단계까지 확인했으나, 실제 답변을 Web2API 호출자에게 정상 반환한 사례는 없다. 실제 파일·이미지 회수 역시 실패하였다. 단위 테스트 75/75 및 로컬 브라우저 테스트 100/100은 실서비스 성공이 아니다. 전체 기동 시험도 어댑터/브라우저 미기동으로 실패했다. Fly.io에 이번 수정본을 배포하지 않았다.

## 2. 저장소와 정확한 버전
- 저장소: lyonbegin/hitel-scribd-runner
- 브랜치: fix/web2-composer-readiness-20261130
- 소스 고정본: https://github.com/lyonbegin/hitel-scribd-runner/tree/6f845cd625bcff7c02479983a4b5696ff5b42817
- 소스 ZIP: https://github.com/lyonbegin/hitel-scribd-runner/archive/6f845cd625bcff7c02479983a4b5696ff5b42817.zip
- upstream: Octo-Lex/ChatGPT-Web2API, 497527dceabfa3f95961e23c291e618c5570f1ac (Dockerfile에서 취득 후 패치 적용)
- 핵심 디렉터리: web2api/, .github/scripts/web2api_*, .github/workflows/web2api-*, .github/workflows/chatgpt-live-dom-inspection.yml

## 3. 실패 지점과 증거
| 기능 | 확인된 결과 | 장애 |
|---|---|---|
| 브라우저 입력 | 실제 공개 페이지 접속·전송 성공 | 로그인 환경 E2E 미실행 |
| 답변 | 화면에 고유 문자열 표시, HTTP 200 | 네트워크 본문 추출 실패 |
| 게스트 파서 | 종료 이벤트 및 갱신 순서 확인 | public markdown 길이 0, NDJSON_EMPTY_PUBLIC_TEXT 또는 이전 NDJSON_FINAL_AMBIGUOUS_OR_MISSING |
| 로그인 SSE | 사용자 제공 자료의 응답을 재구성한 오프라인 테스트 통과 | 실제 로그인 API E2E 미실행 |
| Excel | 공개 페이지에 질문 전송·응답 수신 | 다운로드 링크 0, 실제 바이너리 없음 |
| 이미지 | 공개 페이지에 질문 전송·응답 수신 | 다운로드 링크 0, 실제 바이너리 없음 |
| 런타임 | Docker 이미지 빌드 및 외부 API 기동 | 전체 entrypoint 시험에서 어댑터/Chromium 기동 실패 |
| 파일 receipt | 크기·형식·SHA256 검증 모듈 작성 | 운영 worker 연결 및 요청과 파일 연결 미구현 |

실제 시나리오 6개 중 0개 통과. 연속 질문은 첫 답변 추출 실패로 두 번째 질문까지 가지 못했다. 이미지 검증은 파일 형식·크기뿐이고 의미적 이미지 내용 검증은 없다.

## 4. 파일별 인계
- web2api/Dockerfile, runtime/entrypoint.sh, runtime/supervisor.py: 기존 Chrome/Xvfb/adapter 시작 및 운영 구성.
- runtime/patch_vendor.py: upstream 소스 패치, 입력창 및 송신 버튼 탐색, 네트워크 관측 결과 연결. 기존 송신 확인 및 메시지 식별과의 결합까지 다시 검증 필요.
- runtime/stream_capture.py: SSE 본문 조각 복원, NDJSON 별도 파서. 게스트 본문은 빈 문자열이라 실패. 실제 로그인 자료 기반 재구성은 fixture에 한정됨.
- runtime/artifact_receipt.py: 사용자 선택 파일의 반환 참조와 바이트 검증. 독립 모듈이며 네트워크 다운로드 또는 운영 반환 구현이 아님.
- runtime/worker.py: 텍스트 응답만 검증·저장·완료 처리. 파일 결과를 전달하지 않음.
- server/app.py: 로컬 작업 API. client/: 호출자 구현.
- tests/test_captured_response.py: 제공 자료의 사용자 표시 답변 및 중간 종료 상태를 재구성한 회귀 fixture. 실제 원본 전체가 아님.
- tests/test_ndjson_final.py, test_stream_capture.py, test_artifact_receipt.py: 합성 fixture 기반 단위 테스트.
- tests/scenarios.json: 숫자 42, 한글 문장, JSON, 연속 대화, XLSX A1/B1, 이미지 형식/크기.
- .github/scripts/web2api_scenario_runner.py: 6개 사례 실행 및 증거 기록.
- .github/scripts/web2api_guest_artifact_probe.py: 정상 브라우저가 제공하는 다운로드 검증.
- .github/workflows/web2api-isolated-regression.yml: 75개 단위 및 100회 로컬 브라우저 검증, 게스트 실서비스 시험.
- .github/workflows/web2api-scenario-validation.yml: 시나리오 실행 및 report.json 업로드.

## 5. 사용자가 제공한 원자료에서 확인한 사실
로그인 상태의 일반 답변: 사용자 표시 텍스트는 여러 조각으로 전달됨. 최종 성공, end_turn=true, 스트림 완료 및 DONE이 관측됨. 재현 결과: "아이들이 좋아할 만한 캐릭터죠. 😊 이름은 **몽몽이**라고 하면 귀엽고 친근할 것 같습니다."
Excel 생성 캡처: 중간 메시지에 finished_successfully와 end_turn=false가 동시에 나타남. 최종 파일 및 스트림 종료는 제공 범위에 없음.
이미지 캡처: 별도 성공 다운로드 응답에 status=success, download_url, file_name(.png), file_size_bytes=1766952, mime_type=null이 확인됨. 응답끼리 삽입되어 JSON 전체의 계층 관계가 불명확. 실제 파일 연결 및 바이트 회수 미검증.
서명 URL·계정 식별자·비공개 내부 데이터는 인계서나 저장소로 복사하지 않는다. 사용자 원첨부는 사용자 본인이 보관한 원본을 이용할 것. 전체 네트워크 원본은 기존 실행에서 보존하지 않았으며, 현재 존재하는 것은 Actions 로그 및 구조/상태 요약 보고서와 재현용 fixture이다. 원본 전체가 있는 것처럼 주장하면 안 된다.

## 6. 인수 검증 우선순위
1. 먼저 실제 정상 사용자 인터페이스에서 결과 텍스트가 표시되는지, 승인된 API/출력 경로에서 동일 본문이 수신되는지 확인. 고유 문자열 1건의 실제 API 반환을 입증하기 전에는 다른 기능을 확대하지 않는다.
2. 기존 런타임 기동 실패의 stdout/stderr와 health를 보존하고 원인 분석. 모의 실행을 운영 성공으로 보고하지 않는다.
3. 질문/기대 답변 6개 사례를 실행하고 실패 원인, 응답 시간, 실제 결과를 분리 기록. 계정 및 대화 격리, 중복 송신 방지 유지.
4. Excel과 이미지 파일은 정상적으로 생성 및 제공된 파일만 실제 다운로드 검증. 확장자, 파일 크기, 콘텐츠 검증과 요청 귀속을 확인. 사용자 권한이 없거나 인증이 필요하면 종료한다.
5. 실제 로그인 환경 검증 및 승인된 배포 전에는 운영 서버 변경 금지. 비로그인 테스트와 로그인 테스트 구분. 저장된 비밀 및 서명 URL 복제 금지. 필요시 지원되는 OpenAI API 사용 검토.

## 7. 실제 실행 기록
- 최신 회귀 검증: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46439031259/job/141918901052 (실패)
- 6개 실제 시나리오: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46430930621/job/141890186176 (실패)
- Excel·이미지 응답 분석: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46402713099/job/141793032123 (실패)
- 실제 화면 답변 관측: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46392285988/job/141757457904 (실패)
- 실제 입력창 검사: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46387610791/job/141741786049 (실패)
- 전체 런타임 기동 검사: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46389599304/job/141748427273 (실패)
- 파일/이미지 조사 아티팩트: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46402713099/artifacts/15370327739
- 브라우저 검사 아티팩트: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46387610791/artifacts/15361272859
- 아티팩트는 저장소 권한 및 보존기간에 따라 다운로드 가능 여부가 달라진다.
- 이번 인계는 소스 기준 고정과 증거 정리만 수행하며 배포·예약 실행·운영 변경은 하지 않는다.

## 8. 로그 발췌
아래는 GitHub Actions에서 이번 인계 작성 시 다시 조회한 관련 줄이다. 일부 시나리오 결과는 민감정보와 과도한 부수 자료를 제외하여 재직렬화했다. 전체 원본 Actions 로그는 위 링크를 사용한다.

## 최신 회귀 검증 — 46439031259
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46439031259/job/141918901052

```text
2026-11-30T14:28:33.2389406Z test_excel_capture_intermediate_message (test_captured_response.CapturedResponseTests.test_excel_capture_intermediate_message) ... ok
2026-11-30T14:28:33.2392250Z test_guest_observed_empty_markdown_is_not_success (test_captured_response.CapturedResponseTests.test_guest_observed_empty_markdown_is_not_success) ... ok
2026-11-30T14:28:33.2397801Z test_multiple_text_parts (test_captured_response.CapturedResponseTests.test_multiple_text_parts) ... ok
2026-11-30T14:28:33.2403323Z test_replace_part (test_captured_response.CapturedResponseTests.test_replace_part) ... ok
2026-11-30T14:28:33.2409022Z test_user_capture_exact_visible_answer (test_captured_response.CapturedResponseTests.test_user_capture_exact_visible_answer) ... ok
2026-11-30T14:28:33.2416545Z test_user_capture_no_done (test_captured_response.CapturedResponseTests.test_user_capture_no_done) ... ok
2026-11-30T14:28:33.2421477Z test_user_capture_no_stream_completion (test_captured_response.CapturedResponseTests.test_user_capture_no_stream_completion) ... ok
2026-11-30T14:28:34.5060345Z Ran 75 tests in 1.271s
2026-11-30T14:29:46.2420894Z {"local_browser_cases": 100, "live_chatgpt_verified": false, "fly_deployed": false}
2026-11-30T14:30:09.9783021Z DISPLAY :99 HEADLESS False
2026-11-30T14:30:16.6384724Z NAVIGATION https://chatgpt.com/ 200
2026-11-30T14:30:16.8870198Z LIVE_COMPOSER_READY https://chatgpt.com/
2026-11-30T14:30:18.2921060Z LIVE_INPUT_VERIFIED
2026-11-30T14:30:18.3526213Z LIVE_SEND_DISPATCHED
2026-11-30T14:30:20.7151723Z NETWORK_FINISHED {"path": "/unauth-mweb/conversation/updates", "kind": "Fetch", "status": 200, "mime": "application/vnd.openai.conversation-source+ndjson", "finished": true, "ndjson_lines": 17, "ndjson_object_lines": 17, "ndjson_shapes": ["dict"], "schema_keys": ["status", "type"], "revision_modes": ["append", "replace"], "terminal_observed": true, "end_observed": true, "assistant_start_observed": true, "completed_content_count": 1, "body_check": "StreamError"}
2026-11-30T14:30:21.5261121Z LIVE_VISIBLE_EXPECTED_TEXT [{"tag": "P", "role": null, "in_assistant_unit": false, "complete": false}]
2026-11-30T14:32:19.7528867Z     raise RuntimeError("LIVE_ASSISTANT_REPLY_NOT_VERIFIED")
2026-11-30T14:32:19.7529370Z RuntimeError: LIVE_ASSISTANT_REPLY_NOT_VERIFIED
```

## 6개 실제 시나리오 — 46430930621
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46430930621/job/141890186176

```text
2026-11-30T13:43:18.8925135Z SCENARIO_RESULT {"id":"T01","type":"text","verified":false,"reason":"NETWORK_FINAL_NOT_VERIFIED","turns":[{"expected":"42","verified":false,"sent":true,"network":[{"http":200,"mime":"application/vnd.openai.conversation-source+ndjson","decoded":true,"events":16,"terminal":true,"end":true,"assistant_start":true,"content_revisions":[{"revision":1,"base_revision":null,"mode":"replace","status":"streaming","markdown_length":0},{"revision":2,"base_revision":1,"mode":"append","status":"complete","markdown_length":0}],"error":"NDJSON_FINAL_AMBIGUOUS_OR_MISSING","decode_ms":30}]}]}
2026-11-30T13:43:24.6559316Z SCENARIO_RESULT {"id":"T02","type":"text","verified":false,"reason":"NETWORK_FINAL_NOT_VERIFIED","turns":[{"expected":"한글 응답 검증","verified":false,"sent":true,"network":[{"http":200,"mime":"application/vnd.openai.conversation-source+ndjson","decoded":true,"events":17,"terminal":true,"end":true,"assistant_start":true,"content_revisions":[{"revision":1,"base_revision":null,"mode":"replace","status":"streaming","markdown_length":0},{"revision":2,"base_revision":1,"mode":"append","status":"streaming","markdown_length":0},{"revision":3,"base_revision":2,"mode":"append","status":"complete","markdown_length":0}],"error":"NDJSON_FINAL_AMBIGUOUS_OR_MISSING","decode_ms":2}]}]}
2026-11-30T13:43:32.0252993Z SCENARIO_RESULT {"id":"T03","type":"text","verified":false,"reason":"NETWORK_FINAL_NOT_VERIFIED","turns":[{"expected":{"ok":true,"value":42},"verified":false,"sent":true,"network":[{"http":200,"mime":"application/vnd.openai.conversation-source+ndjson","decoded":true,"events":17,"terminal":true,"end":true,"assistant_start":true,"content_revisions":[{"revision":1,"base_revision":null,"mode":"replace","status":"streaming","markdown_length":0},{"revision":2,"base_revision":1,"mode":"append","status":"streaming","markdown_length":0},{"revision":3,"base_revision":2,"mode":"append","status":"complete","markdown_length":0}],"error":"NDJSON_FINAL_AMBIGUOUS_OR_MISSING","decode_ms":26}]}]}
2026-11-30T13:43:38.0309806Z SCENARIO_RESULT {"id":"T04","type":"text","verified":false,"reason":"NETWORK_FINAL_NOT_VERIFIED","turns":[{"expected":"OK","verified":false,"sent":true,"network":[{"http":200,"mime":"application/vnd.openai.conversation-source+ndjson","decoded":true,"events":16,"terminal":true,"end":true,"assistant_start":true,"content_revisions":[{"revision":1,"base_revision":null,"mode":"replace","status":"streaming","markdown_length":0},{"revision":2,"base_revision":1,"mode":"append","status":"complete","markdown_length":0}],"error":"NDJSON_FINAL_AMBIGUOUS_OR_MISSING","decode_ms":29}]}]}
2026-11-30T13:43:41.2467169Z ARTIFACT_REQUEST_SENT xlsx
2026-11-30T13:46:11.9085748Z SCENARIO_RESULT {"id":"F01","verified":false,"reason":"NO_VERIFIED_DOWNLOAD","ui_indicators":{"signals":["log in","unable to generate","download"],"file_link_candidates":0,"large_rendered_images":[]},"network":[{"category":"conversation","status":200,"mime":"application/vnd.openai.conversation-source+ndjson","finished":true,"records":23,"transfer_bytes":30206},{"category":"conversation","status":200,"mime":"application/json","finished":true,"records":1,"transfer_bytes":644},{"category":"conversation","status":200,"mime":"application/json","finished":true,"records":1,"transfer_bytes":575}]}
2026-11-30T13:46:15.2059079Z ARTIFACT_REQUEST_SENT image
2026-11-30T13:48:45.8924805Z SCENARIO_RESULT {"id":"I01","verified":false,"reason":"NO_VERIFIED_DOWNLOAD","ui_indicators":{"signals":["log in","image generation"],"file_link_candidates":0,"large_rendered_images":[]},"network":[{"category":"conversation","status":200,"mime":"application/json","finished":true,"records":1,"transfer_bytes":896},{"category":"conversation","status":200,"mime":"application/vnd.openai.conversation-source+ndjson","finished":true,"records":21,"transfer_bytes":28480},{"category":"conversation","status":200,"mime":"application/json","finished":true,"records":1,"transfer_bytes":780},{"category":"conversation","status":200,"mime":"application/json","finished":true,"records":1,"transfer_bytes":642}]}
2026-11-30T13:48:47.9524415Z SCENARIO_SUMMARY {"passed": 0, "total": 6, "authenticated": false, "fly_deployed": false}
```

## Excel·이미지 응답 분석 — 46402713099
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46402713099/job/141793032123

```text
2026-11-30T10:45:54.4983660Z ARTIFACT_REQUEST_SENT xlsx
2026-11-30T10:48:26.7006183Z ARTIFACT_REQUEST_SENT image
```

## 실제 화면 답변 관측 — 46392285988
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46392285988/job/141757457904

```text
2026-11-30T09:38:53.6523918Z Ran 48 tests in 1.247s
2026-11-30T09:40:04.0336278Z {"local_browser_cases": 100, "live_chatgpt_verified": false, "fly_deployed": false}
2026-11-30T09:40:27.1529417Z DISPLAY :99 HEADLESS False
2026-11-30T09:40:30.7404342Z NAVIGATION https://chatgpt.com/ 200
2026-11-30T09:40:30.8097276Z LIVE_COMPOSER_READY https://chatgpt.com/
2026-11-30T09:40:31.8692451Z LIVE_INPUT_VERIFIED
2026-11-30T09:40:31.9360057Z LIVE_SEND_DISPATCHED
2026-11-30T09:40:34.0228738Z LIVE_VISIBLE_EXPECTED_TEXT [{"tag": "P", "role": null, "in_assistant_unit": false, "complete": false}]
2026-11-30T09:40:34.1781209Z NETWORK_FINISHED {"path": "/unauth-mweb/conversation/updates", "kind": "Fetch", "status": 200, "mime": "application/vnd.openai.conversation-source+ndjson", "finished": true, "body_check": "JSONDecodeError"}
2026-11-30T09:42:33.1544690Z     raise RuntimeError("LIVE_ASSISTANT_REPLY_NOT_VERIFIED")
2026-11-30T09:42:33.1545223Z RuntimeError: LIVE_ASSISTANT_REPLY_NOT_VERIFIED
```

## 실제 입력창 검사 — 46387610791
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46387610791/job/141741786049

```text
2026-11-30T09:07:58.5211509Z [36;1m    print("DISPLAY", os.environ.get("DISPLAY"), "HEADLESS", False, flush=True)[0m
2026-11-30T09:07:58.5225875Z [36;1m      raise SystemExit("LIVE_SEND_BUTTON_NOT_OBSERVED")[0m
2026-11-30T09:07:59.6978615Z DISPLAY :99 HEADLESS False
2026-11-30T09:08:26.4868678Z LIVE_SEND_BUTTON_NOT_OBSERVED
```

## 전체 런타임 기동 검사 — 46389599304
원본: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46389599304/job/141748427273

```text
2026-11-30T09:21:55.4418249Z [36;1melse: raise SystemExit("FULL_RUNTIME_STARTUP_NOT_VERIFIED")[0m
2026-11-30T09:23:25.9219911Z FULL_RUNTIME_STARTUP_NOT_VERIFIED
```
