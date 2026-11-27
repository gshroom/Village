# 오행 마을 집 구성

1. `start_web_server.cmd`를 실행합니다. 서버 PC에는 Python 3.10 이상이 필요합니다.
2. Unity Hub에서 `UnityHousePreview` 폴더를 프로젝트로 엽니다. `Assets/VillageHousePreview/HousePreview.unity` 씬을 열고 **Play**를 누른 뒤 Game 탭을 봅니다.
3. 같은 PC의 브라우저에서 `http://127.0.0.1:8766/`를 엽니다. 휴대폰은 같은 Wi-Fi에서 서버 창에 나온 주소로 접속합니다. Unity가 다른 PC에 있으면 씬의 **House Preview → Server Address**를 서버 PC 주소로 변경합니다.
4. 출생 정보 확인 후 선택지를 하나씩 눌러 봅니다. **다음**을 누르기 전에 Unity 미리보기가 갱신됩니다.

| 확인할 답변 | Unity 화면에서 확인할 변화 |
|---|---|
| Q1, Q2 | 캐릭터와 마을이 나타나고 고른 집터가 강조됩니다. |
| Q3, Q4, Q5 | 층 높이와 창, 지붕 모양, 마당 소품이 각각 바뀝니다. |
| Q6, Q6-1 | 캐릭터 옆 취미 소품이 바뀝니다. 이전 문항으로 돌아가 취미를 바꾸면 이전 활동과 설비가 지워집니다. |
| Q7 | 고른 방이 넓어집니다. |
| Q8, Q9 | 실내 분위기와 소재를 나타내는 색, 가구, 무늬가 바뀝니다. |
| Q10 | 입력한 문장이 실내 화면의 자막에 반영됩니다. 완료하면 외관 → 내부 → 취미 장면 → 자막 → 평면도 순서로 전환됩니다. |

라이브 화면은 한 화면을 기준으로 가장 최근에 답한 관람객의 집을 보여줍니다. 기존 카테고리·완료 기록은 `/api/events`에서 확인할 수 있고, 메인 화면은 `/api/preview`를 0.2초마다 조회합니다.

## 기존 Unity 프로젝트에 추가

기존 프로젝트의 `Assets`에 `UnityHousePreview/Assets/VillageHousePreview` 폴더를 복사합니다. 포함된 씬을 열거나, 기존 씬의 빈 GameObject에 `HousePreview` 컴포넌트를 붙입니다. 이 컴포넌트는 Game 화면 전체를 그립니다. 기존 프로젝트의 HTTP 설정으로 인해 접속이 막히면 Player Settings에서 **Allow downloads over HTTP**를 개발 빌드에 허용합니다.

미리보기에는 시안용 2D 도형을 사용했습니다. 최종 실내 이미지가 준비되면 `Assets/Resources/HouseInteriors/house_metal_natural.png`처럼 `house_<집 오행>_<분위기>.png` 이름으로 추가하면 해당 조합에 연결됩니다. 이미지 위에는 선택한 소재의 예시 무늬가 표시됩니다. 화면 자동 전환 간격은 **Result Step Seconds**에서 바꿀 수 있습니다.

웹 없이 확인하려면 `unity_samples/01_first_visitor.json`을 Unity의 Assets 폴더에 넣고 **Sample Feed**에 연결합니다. 샘플은 기존 카테고리 완료 단위로 재생됩니다. 실시간 입력을 확인할 때는 **Sample Feed**를 비웁니다.
