# HITEL Scribd Original IMG V5

1. ZIP을 기존 실행 폴더에 모두 압축 해제합니다.
2. 기존 Chrome이 열려 있으면 그대로 사용합니다. 없으면 `1_Chrome_Start.ps1`을 실행하고 로그인합니다.
3. `2_Download_Start.ps1`을 실행합니다.

페이지를 이동하며 브라우저가 받는 IMG 응답 데이터를 즉시 보관합니다. 문서 페이지별 IMG 주소와 응답을 대조하고, 페이지 번호 및 그 안의 이미지 순서로 PDF를 만듭니다. 다운로드 버튼, 화면 캡처, 인쇄 창은 사용하지 않습니다. 이미지 면적·화면 위치·뷰포트·텍스트 레이어·MIME 헤더를 저장 조건으로 사용하지 않습니다. 이미지 주소에 별도 HTTP 요청을 보내지 않습니다.

JPEG·PNG는 원본 바이트 그대로 PDF에 사용합니다. WebP·AVIF 등 Pillow가 읽을 수 있는 단일 프레임 이미지는 원본도 보관하고 PDF용 PNG를 만듭니다. 잘못된 이미지 데이터 또는 응답 누락은 구체적인 원인으로 기록됩니다. 실제 문서 안에 복수 IMG가 있으면 모두 DOM 순서대로 PDF에 넣습니다. 이미지 하나가 PDF 한 쪽이므로 이 경우 원문 쪽수와 PDF 쪽수가 다를 수 있으며 `PDF_IMAGE_COUNT` 로그에 각각 표시합니다. 별도 HTML 텍스트는 이미지에 합성하지 않습니다.

원래 CSV 7,210건, D:\Scribd 저장 경로, 파일명 규칙, 최대 3개 워커와 기존 PDF 제외 처리를 유지합니다. 삭제 안내는 기존 방식으로 제외합니다. 한 문서 실패 후 다음 문서를 처리합니다. Ctrl+C는 워커와 응답 수집 작업을 취소하고 정리 후 종료합니다. 기존 사용자 탭은 닫지 않습니다.

캐시: `%LOCALAPPDATA%\HITEL\ScribdPC\viewer-pages-img-v5\문서번호`
- `000001_001.source`: 브라우저가 받은 원본 이미지 데이터
- `000001_001.img`: PDF에 넣을 이미지(JPEG·PNG 원본 또는 변환 PNG)
- `pages.json`: 문서 페이지별 이미지 목록·크기·해시

이번 V5 실행에서 받은 이미지는 중단 후 재사용합니다. V3/V4의 캐시는 새 형식과 혼합하지 않습니다. 완료 PDF는 `.part`로 만든 후 페이지 수와 이미지 데이터를 검사하고 최종 파일명으로 확정합니다.

로그: `%LOCALAPPDATA%\HITEL\ScribdPC\download-results.jsonl`
주요 출력: `VIEWER_OPEN`, `PAGE_NAV`, `IMG_RECEIVED`(HTTP·MIME·실제 포맷·바이트), `PAGE_SAVED`, `PAGE_REUSED`, `PDF_IMAGE_COUNT`, `PDF_SAVED`, `VIEWER_FAILED`.

기준 이력: 사용자 지정 `01bb986a592e6a2f689ca7a3afae20cce35e9697` → 기존 viewer 브랜치 `25ad1ba8` → `fix/scribd-img-response-only-20261204`. 사용자 첨부 V3 모듈·실행기를 반영하여 수정했습니다. Chrome 실행 파일과 CSV는 첨부본과 동일합니다. 다운로드 실행기는 이미지 수 검증, AVIF 의존성 확인, Ctrl+C 종료 부분이 변경되었습니다.

검증용 브라우저 페이지는 자체 테스트 자료입니다. 실제 사용자님의 로그인된 Scribd 문서 전체 수집은 아직 검증하지 못했습니다.
