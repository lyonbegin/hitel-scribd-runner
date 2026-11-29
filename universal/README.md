# HITEL 범용 배치 프레임워크 복원본

기준 릴리스는 `f9673064aa4141bbf991793753413ecea5e8aea6`입니다. [당시 운영 인계서](../docs/HITEL_AI_BATCH_FRAMEWORK_HANDOFF_20261127.md)에 Scribd 생산자와 체크포인트 복구 방식이 기록되어 있습니다. 범용 엔진, UI, 알림과 Actions는 기능 브랜치의 `8da83f02a0740a3d0b82fa61c740aa9840e6752b`에서 가져왔습니다. 과거 업무 상태와 특정 주식 파일럿의 개별 실행 승인은 새 작업에 승계하지 않았습니다.

## 실행 방법

1. [예제 프로젝트](projects/demo-mock-001/project.json)를 복사해 `universal/projects/<project_id>/project.json`을 만드십시오. 폴더와 JSON의 ID를 일치시키고 prompt, fields, records를 작성하십시오. 각 행에 고유한 record_id를 지정하십시오.
2. `command=start`로 복원 브랜치에 커밋하면 universal-ai.yml이 실행됩니다. 웹 화면을 사용하시려면 저장소 루트에서 `python -m http.server 8000 --bind 127.0.0.1 --directory universal/web`을 실행하고 http://127.0.0.1:8000 을 여십시오. Pages 배포는 별도 수동 실행입니다.
3. `universal/state/<project_id>/state.json`, `events.json`, `results.csv`에서 상태, 이력, 출력 행을 확인하십시오. mock은 합성 응답입니다. 실사용은 provider=hitel, 해당 브랜치의 OIDC 생산자 권한, 승인된 task_id와 작업자, HITEL_ALLOW_LIVE=true 설정이 필요합니다.
4. 같은 정의에서 command를 pause 또는 start로 커밋해 일시정지하거나 재개하십시오. 입력이나 출력 스키마를 바꾸실 때는 새 project_id를 사용하십시오. 전송 결과가 불명확하면 기존 request_id 상태를 대조합니다.
5. 로컬 회귀시험은 저장소 루트에서 `cd universal && python -m unittest -v test_engine test_notifications`로 실행합니다.

[API 계약](API.md)과 [기존 기능 브랜치의 한국어 API 안내서](../docs/HITEL_UNIVERSAL_AI_PUBLIC_API_GUIDE_KO.md)를 참조하십시오. 안내서에 나오는 과거 브랜치명은 실행 시 `restore/hitel-ai-batch-framework-20261129`로 지정하십시오.
