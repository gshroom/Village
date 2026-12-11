# Unity에서 V3 질문 결과 받기

## 예시 먼저 열어 보기

아래 JSON은 테스트 관람객 두 명의 응답을 실행 중인 V3 서버에 전송한 뒤 `GET /api/events`로 받아 저장했습니다. Unity에서는 각 파일의 `events`를 순서대로 처리합니다.

| 파일 | 내용 | 예상 집 수 |
| --- | --- | --- |
| `01_first_visitor.json` | Q1~Q5 이벤트 5개와 첫 관람객의 완료 이벤트 1개 | 1 |
| `02_second_visitor.json` | 같은 출생 정보와 같은 선택을 보낸 두 번째 관람객. 새 `sessionId`로 구분 | 2 |
| `03_replay.json` | 두 번째 완료 요청을 재전송한 뒤 기존 완료 이벤트를 다시 조회한 사례 | 2 |

첫 관람객의 입력은 **양력 2000년 4월 5일, 시각 모름 → 세모지붕 집 → 추천색 → 내추럴 → 화분**입니다.

| 시점 | 첫 사례에서 읽을 값 |
| --- | --- |
| Q1 | `characterElement = earth`(대표 오행 토), `complementElement = wood`(보완 테마 목). `representativeColor`와 `complementColor`가 각각 대표색·보완색 |
| Q2 | `roof = gable`. 세모지붕 집은 현관에도 작은 세모지붕이 있는 외관 |
| Q3 | `base_color = recommended`는 선택값. 실제 적용할 색은 `resolvedBaseColor = teal` |
| Q4 | `style = natural`, `resultKey = wood_natural` |
| Q5 | `element_object = potted_plant`. 보완 테마 목의 소품 |
| 집 완성 | `type = house_completed`. 같은 응답에 집을 구성하는 최종 선택값 전체 포함. `sessionId`당 집 한 채 |

## 실제 응답 연결

1. 서버 PC와 휴대폰을 같은 Wi-Fi에 연결하고 ZIP의 `start_web_server.cmd`를 실행합니다. 휴대폰에서는 서버 창의 관람객용 주소를 엽니다.
2. Unity가 서버와 같은 PC에 있으면 `http://127.0.0.1:8766/api/events?after=0`, 다른 PC에 있으면 `http://서버PC의IPv4:8766/api/events?after=0`을 조회합니다.
3. `sequence` 순서대로 응답을 처리하고, 성공적으로 반영한 뒤 응답의 `nextAfter`를 다음 요청의 `after`로 사용합니다. 빈 배열이면 같은 방식으로 다음 응답을 기다립니다.
4. `schemaVersion = 3`의 `question_answered`는 문항별 누적 선택입니다. 이전 답이나 출생 정보를 수정하면 같은 `sessionId`에 새 상태가 오므로, 해당 관람객의 미리보기를 최신 상태로 교체합니다. `house_completed`에서만 집을 확정하고, 이미 처리한 `sessionId`이면 다시 추가하지 않습니다.

V3에는 집터 선택값이 없습니다. 마을 구분에는 기존 `villageId`가 전달됩니다. 마을 안의 배치 위치는 Unity에서 정합니다. `sceneKey`와 `mainSceneKey`는 장면 식별용 문자열입니다. 실제 Unity 에셋 파일명은 팀 프로젝트에서 연결합니다.

`POST /api/preview`는 선택 또는 이전 동작의 미리보기 이벤트를 발행합니다. 이벤트 형식은 `question_answered`이며 `preview: true`가 붙습니다. Unity는 각 이벤트를 해당 단계의 전체 화면 상태로 처리합니다. 이전 단계의 이벤트에 빠진 외관, 색, 실내, 소품 값은 제거합니다. `POST /api/progress`와 `POST /api/complete`는 확정 및 완료에 사용합니다.

서버는 실행 중인 세션과 이벤트를 메모리에 보관합니다. 서버를 재시작하면 새 체험 회차가 시작됩니다. Unity에서도 해당 회차의 조회 번호를 0으로 초기화합니다.
