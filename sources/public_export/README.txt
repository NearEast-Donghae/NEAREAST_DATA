동해시 공공데이터 JSON 추출 결과

수집 범위: 사용자 선택에 따라 동해시 중심
생성 시각: 2026-11-19T21:45:06.897765+09:00
인코딩: 모든 JSON은 UTF-8, 한글 원문 유지
결과 위치: data_processing 폴더. 백엔드는 .env의 NEAREAST_DATA_GO_KR_KEY만 읽음.

1. donghae_train_timetables.json
   국토교통부_(TAGO)_열차정보
   출발일 20261119, 운행 구간 1145건
   전국 역 349개와 동해시 역 4개 사이 양방향 2772개 역 조합 조회 완료.
   동해시 역: 망상, 동해, 묵호, 추암
   items: API 원본 운행 구간 + depPlaceId/arrPlaceId
   cities, vehicle_types, stations: 전국 도시·차종·역 코드
   queries: 0건 결과도 포함한 구간별 조회 결과
   station_summary: 역별 중복 제거 출발·도착 편수
   구간 건수는 실제 열차 편수와 다름. 같은 열차가 여러 역 구간에 반복 등장함.
   운임 adultcharge는 원, 시간 depplandtime/arrplandtime은 YYYYMMDDHHMMSS.
   adultcharge=0은 API 원문값이며 무료 운임이라는 의미로 확인되지 않음.
   직통편 스냅샷이며 실시간 지연, 예약 가능 여부, 환승 경로는 포함하지 않음.
   https://www.data.go.kr/data/15098552/openapi.do

2. donghae_tourism.json
   한국관광공사_국문 관광정보 서비스_GW
   동해시 법정동 코드 51/170, 전체 114건. API totalCount와 일치.
   유형별: {"관광지": 48, "음식점": 28, "쇼핑": 14, "숙박": 8, "레포츠": 11, "문화시설": 3, "축제공연행사": 1, "여행코스": 1}
   items: 기본 목록에 common(공통정보), intro(소개정보)를 연결함.
   모든 항목의 공통·소개정보 수집 완료. 그 외 반복정보·추가이미지·반려동물 전용 상세 API는 수집 범위에 포함하지 않음.
   여행코스 1건은 API 기본 주소가 비어 있으나 동해시 지역코드로 제공되는 콘텐츠임.
   좌표 mapx/mapy는 경도/위도. 이미지 URL은 원문만 보존하며 이미지 파일 자체는 내려받지 않음.
   https://www.data.go.kr/data/15101578/openapi.do

3. donghae_traffic_facilities.json
   강원도 동해시_교통시설정보 조회 서비스
   상태: failed
   HTTP 504 / SERVICETIMEOUT_ERROR / returnReasonCode 05: 서비스 연결실패 에러
   최소 1건 JSON, 공식 예제 날짜·행정동을 지정한 XML 모두 약 60초 뒤 504 오류 반환.
   실패 상태에서는 items/count가 null이며, 실제 데이터가 0건이라는 의미가 아님.
   이 서비스는 개별 정류장 목록이 아닌 100m 격자별 도로·주차·버스노선 등 시설 지수임.
   정상화 후 아래 명령으로 이 서비스만 재수집 가능.
   https://www.data.go.kr/data/15095898/openapi.do

부속 파일
   tago_train_codes.json: 전국 코드 및 동해시 역 목록 별도 파일
   collection_summary.json: 수집 상태, 건수, 검증 결과
   traffic_diagnostics.json: 교통시설 API 재현 조건과 오류
   raw/: 키를 제거한 요청 메타데이터와 API 응답 캐시(폴더에 보관, ZIP에는 미포함)
   collect_public_data.py: 표준 라이브러리만 사용하는 독립 수집 스크립트
   finalize_export.py: 오프라인 결과 검증 및 ZIP 생성

실행 방법 (data_processing 폴더에서)
   python collect_public_data.py --date 20261119
   python collect_public_data.py --services traffic
   python collect_public_data.py --diagnose-traffic
   python finalize_export.py
기존 성공 응답은 재사용. 최신 데이터 재조회가 필요할 때만 --refresh 사용.
API 키는 ../NearEast_Backend/.env에서 읽으며 결과물 및 로그에 기록하지 않음.
초당 요청 제한에 맞춰 호출 간격 적용. API 이용 한도와 서버 상황에 따라 재수집에 시간이 걸릴 수 있음.
