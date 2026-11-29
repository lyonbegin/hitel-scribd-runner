# HITEL 작업 서버 복원

11월 27일 릴리스의 생산자 요청, 요청 ID 재조회, job·room 식별자 및 결과 바이트 검증 규약을 기준으로 구성했습니다. 서버와 작업자는 기존 독립 개발본 HITEL_Web2API_Fly_Stream_v3에서 복원했습니다. 이 배치는 한 호스트에서 한 작업자와 한 Task를 사용합니다. SQLite, 미확정 요청 기록, 로그인 프로필은 Docker 볼륨에 보존합니다.

1. Docker 호스트에서 이 디렉터리로 이동해 `docker compose up --build -d`를 실행하십시오. 서버가 restore-live-check-20261129 Task를 등록합니다. 호스트의 8080과 5900 포트는 루프백으로만 게시합니다. 관리자와 작업자 API를 포함하므로 외부로 포워딩하지 마십시오.
2. `docker compose exec hitel sh /app/runtime/login-display.sh`로 로그인 화면을 열고 같은 호스트의 VNC 클라이언트에서 127.0.0.1:5900에 연결해 브라우저에 직접 로그인하십시오.
3. `curl http://127.0.0.1:8080/integrations/v1/public/isolated/tasks/restore-live-check-20261129/status`로 Task를 조회하십시오. 실제 AI 검증은 답변 수신 후 수행합니다.
4. 같은 호스트의 신뢰된 GitHub Actions 러너에 전용 레이블을 지정하고 저장소 Actions 변수 HITEL_LOCAL_RUNNER를 그 레이블로 지정하십시오. HITEL_ALLOW_LIVE=true로 설정한 뒤 복원 브랜치의 universal-ai.yml을 실행하십시오. 러너는 로컬 서버에 연결합니다. 이 로컬 모드는 동일 호스트 접근을 신뢰하며 공개 서버용 OIDC 인증 배포를 제공하지 않습니다.
5. universal/state/restore-live-check-20261129에서 verified_ai_completed=1, CSV의 check-1,sum=42를 확인하십시오. 워커는 업스트림 전송 및 응답 근거를 요구하며 모의 응답은 실적에서 제외합니다.

원본 전체의 동작 동일성 및 기존 Scribd 전용 예외 복구 API는 검증 범위 밖입니다. 기존 데이터 볼륨이나 종료된 Scribd 작업을 이 시험에 연결하지 마십시오.
