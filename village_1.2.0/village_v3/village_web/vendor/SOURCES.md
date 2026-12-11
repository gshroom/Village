# 달력 계산 자료

- 한국 음력 평달·윤달 변환에는 `korean-lunar-calendar` 0.3.1의 소스와 MIT 라이선스를 동봉했다. 배포 wheel의 SHA-256은 `392757135c492c4f42a604e6038042953c35c6f449dda5f27e3f86a7f9c943e5`다. 파일 줄바꿈만 통일했다. [공식 배포](https://pypi.org/project/korean-lunar-calendar/0.3.1/) · [동봉 라이선스](korean_lunar_calendar/LICENSE)
- 연·월주 경계에는 1900~2050년의 12절을 한국 표준시 분 단위로 반올림한 표를 쓴다. 개발용 `tools/build_solar_terms.py`에서 Astronomy Engine 2.1.19로 태양의 겉보기 황경이 각 목표값을 지나는 시각을 계산했다. 천문 계산 라이브러리는 표를 다시 만들 때만 필요하다. [라이브러리 문서](https://github.com/cosinekitty/astronomy/tree/master/source/python#SearchSunLongitude) · [고정 버전](https://pypi.org/project/astronomy-engine/2.1.19/)
- 2024년 12절의 경계는 한국천문연구원 자료와 분 단위로 대조했다. 최대 차이는 1분이다. 2024년 설, 2025년 윤6월 및 평6월 양력 환산일도 검증했다. [2024년 달력자료](https://astro.kasi.re.kr/kor/life/post/calendarData?search_year=2024) · [2025년 달력자료](https://astro.kasi.re.kr/kor/life/post/calendarData?year=2025)
- 사주의 입춘 기준과 두 시간 단위 시주에는 한국학중앙연구원의 설명을 참고했다. 프로토타입은 출생지와 무관하게 고정 UTC+9를 적용하고 23:00에 다음 일주를 시작한다. 시각을 모르면 정오로 연·월주를 결정하고 시주는 생략한다. 출생지 경도, 과거 표준시 및 일광절약시간은 보정하지 않는다. [한국민족문화대백과사전 ‘사주’](https://encykorea.aks.ac.kr/Article/E0025957)
