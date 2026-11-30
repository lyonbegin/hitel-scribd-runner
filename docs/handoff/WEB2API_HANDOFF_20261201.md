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


## 9. GitHub Actions 테스트 환경 상세 (실제 YAML, Dockerfile 및 실행 로그 대조)

### 9.1 실행 환경의 구분

| 항목 | GitHub Actions 호스트 (공개 페이지 테스트) | Docker 컨테이너 (운영 이미지 및 로컬 테스트) |
|---|---|---|
| OS | runs-on: ubuntu-latest; 당시 로그는 Ubuntu 26.04, runner image ubuntu26/20261122.9 | python:3.12-slim-bookworm (Debian Bookworm) |
| Python | 호스트의 기본 python 사용, 버전 미고정 | Python 3.12 계열, 이미지 digest 미고정 |
| 브라우저 | 호스트에 설치된 google-chrome; DOM 검사 #46387610791에서 158.0.8127.36 확인 | apt chromium, 정확한 버전 미고정 |
| 디스플레이 | xvfb-run, 1440x900x24, headless=False; 실제 로그 DISPLAY :99 | 런타임 Xvfb :99, 1280x900x24, headless=False |
| 인증 | 비로그인, 매 사례 새로운 브라우저 컨텍스트 | 전체 기동 시험은 빈 프로필, 실제 운영은 사용자가 정상 로그인한 프로필 |
| 네트워크 | 공개 페이지에 정상 브라우저 요청; 인증 정보나 운영 볼륨 미사용 | 루프백 어댑터 및 CDP, 로컬 작업 서버 |
| 검증 범위 | 설치된 패키지의 일부 동작 및 실제 공개 응답 | 단위 테스트, 로컬 브라우저, 전체 기동 별도 검사 |

중요: 시나리오 테스트는 Docker에서 완성된 chatgpt_web2api 패키지를 호스트로 복사하여 Playwright와 함께 실행한다. 운영 supervisor/worker/API 전체를 실행하는 테스트가 아니다. 따라서 호스트 브라우저 성공이 운영 API 반환 성공을 의미하지 않는다. 브라우저 버전 158.0.8127.36은 실제 DOM 검사 로그에서 확인한 값이지 모든 실행에서 검증한 값이나 고정 설정은 아니다.

### 9.2 Docker 이미지 설정

기준 파일: web2api/Dockerfile, web2api/requirements.txt, web2api/runtime/entrypoint.sh.
- Base: python:3.12-slim-bookworm; WORKDIR /app.
- ENV PYTHONDONTWRITEBYTECODE=1, PYTHONUNBUFFERED=1.
- apt: git chromium xvfb x11vnc gosu tini fonts-liberation fonts-noto-cjk ca-certificates.
- 서버 의존성: fastapi==0.128.2, uvicorn==0.48.0, pydantic==2.13.5.
- upstream: Docker 빌드 중 Octo-Lex/ChatGPT-Web2API를 497527dceabfa3f95961e23c291e618c5570f1ac에 detach한 뒤 HEAD 검증. patch_vendor.py 및 stream_capture.py로 변경 적용 후 pip 설치.
- server/, runtime/을 /app에 복사; 셸 스크립트 CRLF 정리 및 문법 검사.
- 시스템 계정 hitel 생성. entrypoint는 /data, /data/worker-journal, /data/chrome-profile 생성, 소유권 지정, 저널/프로필 권한 700 지정 후 gosu hitel로 supervisor 실행.
- 컨테이너 entrypoint: /usr/bin/tini -s -- /app/runtime/entrypoint.sh.
- Dockerfile EXPOSE 8080. Base digest, apt 버전 및 upstream의 모든 전이 의존성은 고정되지 않았다.

### 9.3 운영 supervisor 설정 (실제 코드)

| 설정 | 값 |
|---|---|
| DISPLAY | :99 |
| Xvfb | 1280x900x24, -nolisten tcp, -noreset |
| API | uvicorn server.main:app, 0.0.0.0:8080, workers=1 |
| Web2API adapter | 127.0.0.1:18080 |
| CDP | 9222 |
| chrome_path | /usr/bin/chromium |
| user_data_dir | /data/chrome-profile |
| headless | false |
| tab_mode | owned |
| parallel_tabs | false |
| request_timeout | 1000초 |
| detector_hard_timeout_seconds | 900초 |
| worker | python -m runtime.worker, 10초 주기 상태 확인 |
| HITEL_TASK_ID 기본값 | artemis-web2-20261129 |
| adapter 설정 파일 | /tmp/hitel-upstream.json, 권한 600 |

위 값은 코드 설정이지 정상 기동이 입증된 값이 아니다. 전체 기동 시험에서는 API 8080만 정상, 18080 및 9222 접근 실패, adapter 종료와 Chromium 미기동이 관측되었다. 원인 확정에 필요한 컨테이너 stdout/stderr가 해당 시험에 보존되지 않은 결함이 있다. 로컬 compose는 8080 및 5900을 127.0.0.1에만 매핑하고 hitel-data 볼륨을 /data에 연결한다. VNC 로그인은 별도 사용자 작업이며 GitHub 호스트 시험에서는 사용하지 않았다.

### 9.4 Actions 워크플로별 실행 정의

| 파일 (.github/workflows/) | 실행 조건 | timeout | 실제 검증 |
|---|---|---|---|
| web2api-isolated-regression.yml | 해당 브랜치 web2api/** 또는 YAML push, workflow_dispatch | 20분 | Docker 빌드, 설치 검사, 단위, 로컬 Chromium 100회, 공개 페이지 응답 1건 |
| web2api-scenario-validation.yml | 해당 YAML push, workflow_dispatch | 25분 | 질문 6개 사례 (연속 대화 포함 총 최대 7회), 파일/이미지 포함 |
| web2api-guest-artifact-probe.yml | 해당 YAML 또는 probe 스크립트 push, workflow_dispatch | 15분 | 실제 Excel·이미지 생성 및 사용자 제공 다운로드 확인 |
| web2api-full-runtime-startup.yml | 해당 YAML push, workflow_dispatch | 12분 | 실제 운영 entrypoint와 프로세스 및 health 검증 |

모두 GitHub-hosted ubuntu-latest, actions/checkout@v4, permissions contents: read. 예약 실행 없음. 회귀 검증은 동시 실행 취소를 사용하고, 시나리오는 동시 실행 취소를 사용하지 않는다. 시나리오 JSON 또는 runner 스크립트 단독 변경은 현재 시나리오 YAML의 push paths에 포함되지 않으므로 workflow_dispatch 또는 YAML 변경이 필요하다.

### 9.5 테스트 스크립트 재현 절차 (기존 설정 기록)

회귀 검증: Docker 이미지 web2-regression:local을 web2api 디렉터리에서 빌드한다. /bin/sh entrypoint로 셸 문법 및 compileall 검사. tests를 /tests:ro, client를 /client:ro 마운트한다. httpx 설치 후 PYTHONPATH=/app python -m unittest discover -s /tests -v 실행. 별도 컨테이너에서 libatomic1, playwright 설치 후 python /tests/test_composer_browser.py 실행.

호스트 공개 페이지 시험: apt xvfb xauth 설치, pip playwright, websockets>=12, aiohttp>=3.9, portalocker>=2.7 설치. 파일/시나리오 시험에는 pillow도 추가. Docker create로 빌드한 이미지에서 /usr/local/lib/python3.12/site-packages/chatgpt_web2api를 /tmp/hitel-installed/에 복사한 후 임시 컨테이너 제거. PYTHONPATH=/tmp/hitel-installed, HITEL_TEST_CHROME은 command -v google-chrome으로 설정. xvfb-run -a -s '-screen 0 1440x900x24'에서 각 Python 테스트 스크립트 실행. 실제 로그인 쿠키, API 키, 운영 볼륨은 전달하지 않음. 접근 거부 또는 인증 필요 시 중단하고 우회하지 않는다.

실행 스크립트:
- 회귀: web2api/tests/live_chatgpt_probe.py (고유 문자열 1건)
- 시나리오: .github/scripts/web2api_scenario_runner.py, 입력 web2api/tests/scenarios.json
- 파일: .github/scripts/web2api_guest_artifact_probe.py

전체 런타임 시험: 이미지 hitel-full-runtime:local, 컨테이너 hitel-runtime-check, --shm-size=512m, HITEL_TASK_ID=isolated-startup-test, 빈 데이터. docker exec로 8080/health, 18080/health, 9222/json/version과 /proc 프로세스를 최대 45회(2초 간격) 확인. 마지막에 docker rm -f로 정리. 이 시험에는 실제 로그인 및 질문 송신 단계가 없다.

### 9.6 결과 보존 및 미비점

- 시나리오: scenario-evidence/ (report.json, 네트워크 요약, 실제 확보된 파일), upload-artifact@v4, if: always(), retention-days: 3.
- 파일/이미지: guest-artifact-evidence/ (report.json, xlsx-network.json, image-network.json, 확보 파일), 동일 보존기간 3일.
- 전체 런타임 기동 시험: 상세 컨테이너 로그 업로드 단계 없음. 재현 시 실패한 프로세스 로그부터 확보 필요.
- host Python/Chrome 및 pip 의존성 일부가 미고정이라 장기 재현성에 한계가 있다.
- 로그인 E2E는 미구현/미실행 상태다. 기존 README의 self-hosted runner 변수 HITEL_LOCAL_RUNNER, HITEL_ALLOW_LIVE 설명은 별도 로컬 구성 안내이며, 이 문서의 GitHub-hosted 시험에서 설정하거나 성공을 확인한 사항이 아니다.
- 운영 서버에 배포하거나 로그인 프로필을 옮긴 작업은 없음.

근거 파일은 섹션 2의 소스 고정 커밋에 포함되어 있다. 실행 환경 로그: https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46387610791/job/141741786049 및 https://github.com/lyonbegin/hitel-scribd-runner/actions/runs/46439031259/job/141918901052.
