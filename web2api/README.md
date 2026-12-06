# HITEL 작업 서버 복원

11월 27일 릴리스의 생산자 요청, 요청 ID 재조회, job·room 식별자 및 결과 바이트 검증 규약을 기준으로 구성했습니다. 서버와 작업자는 기존 독립 개발본 HITEL_Web2API_Fly_Stream_v3에서 복원했습니다. 이 배치는 한 호스트에서 한 작업자와 한 Task를 사용합니다. SQLite, 미확정 요청 기록, 로그인 프로필은 Docker 볼륨에 보존합니다.

1. Docker 호스트에서 이 디렉터리로 이동해 `docker compose up --build -d`를 실행하십시오. 서버가 restore-live-check-20261129 Task를 등록합니다. 호스트의 8080과 5900 포트는 루프백으로만 게시합니다. 관리자와 작업자 API를 포함하므로 외부로 포워딩하지 마십시오.
2. `docker compose exec hitel sh /app/runtime/login-display.sh`로 로그인 화면을 열고 같은 호스트의 VNC 클라이언트에서 127.0.0.1:5900에 연결해 브라우저에 직접 로그인하십시오.
3. `curl http://127.0.0.1:8080/integrations/v1/public/isolated/tasks/restore-live-check-20261129/status`로 Task를 조회하십시오. 실제 AI 검증은 답변 수신 후 수행합니다.
4. 같은 호스트의 신뢰된 GitHub Actions 러너에 전용 레이블을 지정하고 저장소 Actions 변수 HITEL_LOCAL_RUNNER를 그 레이블로 지정하십시오. HITEL_ALLOW_LIVE=true로 설정한 뒤 복원 브랜치의 universal-ai.yml을 실행하십시오. 러너는 로컬 서버에 연결합니다. 이 로컬 모드는 동일 호스트 접근을 신뢰하며 공개 서버용 OIDC 인증 배포를 제공하지 않습니다.
5. universal/state/restore-live-check-20261129에서 verified_ai_completed=1, CSV의 check-1,sum=42를 확인하십시오. 워커는 업스트림 전송 및 응답 근거를 요구하며 모의 응답은 실적에서 제외합니다.

원본 전체의 동작 동일성 및 기존 Scribd 전용 예외 복구 API는 검증 범위 밖입니다. 기존 데이터 볼륨이나 종료된 Scribd 작업을 이 시험에 연결하지 마십시오.

### 원본 대화 삭제와 탭 종료

- **탭만 종료**: 해당 방 Chrome 탭만 종료합니다. ChatGPT 계정의 기록을 보존합니다.
- **원본 대화 삭제**: 보유 대화 ID를 검증한 후 기존 인증 세션에서 원본 삭제를 요청하고,
  동일 세션의 대화 조회 결과가 404 또는 410일 때만 탭을 닫고 `deleted`로 표시합니다.
  같은 계정의 Android 앱에서도 기록이 사라져야 합니다. Android 앱 자체의 동기화는 별도로 확인해야 합니다.
- 대기 또는 실행 중인 작업이 없는 방만 삭제 가능합니다. 페이지가 공개되어 있으므로 SSH 운영자만
  방과 대화 ID에 묶인 일회용 승인 코드를 발급합니다. 페이지의 원본 삭제 버튼에 명령이 표시됩니다.
  컨테이너 작업 디렉터리 `/app`에서 `python -m runtime.room_delete --task TASK --room ROOM --conversation CID`
  를 실행합니다. 코드는 5분간 유효하며 재사용할 수 없습니다.
- `deleting`은 접수 상태일 뿐 성공이 아닙니다. `uncertain`이면 자동 재삭제하지 않고 운영자가
  원본 상태를 확인해야 합니다. 삭제 완료 후에는 재개할 수 없고 새 이름으로 방을 생성해야 합니다.
- 서버의 작업 감사 기록과 이전 API 결과는 이 기능의 삭제 대상이 아닙니다.
- 이 기능은 비공개 웹 인터페이스에 의존하므로 사용자 계정에서 실제 삭제 검증 전에는 운영 검증 완료로 간주하지 않습니다.
