## 데이터 수집·임베딩

역 좌표 CSV는 한국철도공사 `역 위치 정보` 또는 국가철도공단 `철도역 정보` 형식을 지원합니다.
UTF-8/CP949를 판별하고 기존 역 ID에 연결합니다. 파일에 없는 역 좌표는 추정하지 않습니다.
좌표·출처만 갱신하므로 이 작업에는 새 Alembic 이력이나 재임베딩이 필요하지 않습니다.

```bash
# 새 수집기가 포함된 코드를 받은 뒤 실행
docker compose -p neareast-dev up --build -d
docker compose -p neareast-dev cp "../한국철도공사_역 위치 정보_20240401.csv" backend:/tmp/stations.csv
docker compose -p neareast-dev exec backend python scripts/import_station_coordinates.py /tmp/stations.csv --reference-date 2024-04-01 --dry-run
docker compose -p neareast-dev exec backend python scripts/import_station_coordinates.py /tmp/stations.csv --reference-date 2024-04-01
```

파일 경로와 `--reference-date`는 받은 자료에 맞춥니다. 다른 원천으로 빈 좌표만 보완하려면
`--only-missing`을 추가합니다. 파일 SHA-256, 원천 URL, 기준일, 적재 시각을 DB에 함께 저장합니다.
2024-04-01 한국철도공사 파일은 현재 등록된 동해시 역 중 묵호역만 포함합니다.
국가철도공단 자료로 동해역을 추가 보완했으며 나머지 역은 추가 원천이 필요합니다.

관광지·문화시설·레포츠와 북평민속오일장은 한국관광공사 TourAPI에서 수집합니다.
공공데이터포털의 국문 관광정보 서비스 활용 승인이 필요합니다.
`NEAREAST_TOUR_API_KEY`를 설정하거나 기존 `NEAREAST_DATA_GO_KR_KEY`를 사용합니다.
법정동 코드로 동해시를 확인하고 기존 장소 ID·별칭을 유지하면서 좌표와 설명을 갱신합니다.
출처·원천 수정일·수집일은 DB에 저장하며, 원문이나 벡터 파일을 Git에 추가하지 않습니다.

```bash
# 수집기 및 키 전달 설정을 컨테이너에 반영
docker compose -p neareast-dev up --build -d
# 관광 API는 호출하지만 DB는 변경하지 않음
docker compose -p neareast-dev exec backend python scripts/fetch_tourism.py --dry-run
# 공식 관광 정보와 지도 좌표를 PostgreSQL에 적재
docker compose -p neareast-dev exec backend python scripts/fetch_tourism.py
docker compose -p neareast-dev exec backend python scripts/ingest.py --dry-run
docker compose -p neareast-dev exec backend python scripts/ingest.py
```

수집 API의 모든 응답을 확인한 뒤 한 트랜잭션으로 반영합니다. 중간 호출 실패 시 DB는 변경하지 않습니다.
관광 API의 안내 시간은 실시간 영업 상태가 아니므로 `liveStatus`는 `unknown`으로 저장합니다.
수집 명령은 수동 갱신이며 자동 스케줄러는 포함하지 않습니다. 역 좌표와 열차 시간표는 별도 자료입니다.

관광 수집은 `detailCommon2`, `detailIntro2`, `detailInfo2`를 모두 조회합니다.
입장료·시설 이용안내 등 반복 상세정보도 DB와 임베딩 원문에 포함합니다.
일시적 통신 오류와 HTTP 429/5xx는 최대 3회 시도하며, 실패를 빈 데이터로 저장하지 않습니다.
DB 연결과 테이블 유무를 먼저 확인하므로 DB가 꺼져 있으면 API 수집을 시작하지 않습니다.

```bash
# TAGO 역 코드·코레일 화물취급역·공식 과거 운영 기록 대조
docker compose -p neareast-dev exec backend python scripts/fetch_station_reference.py
# DB를 변경하지 않는 항목별 품질 검사
docker compose -p neareast-dev exec backend python scripts/audit_data.py
docker compose -p neareast-dev exec backend python scripts/audit_data.py --details
# 좌표 누락/오류가 남으면 종료 코드 2(수집·DB 오류와 구분)
docker compose -p neareast-dev exec backend python scripts/audit_data.py --require coordinates
```

검사 결과의 `present`는 원천 값이 있다는 의미이며 현재 정확성까지 검증했다는 뜻은 아닙니다.
`notCollected`(미수집), `sourceMissing`(조회한 원천의 값 없음), `failed`(호출 실패),
`invalid`(형식·좌표 검증 실패), `notApplicable`(해당 없음)를 구분합니다.
수집 배치가 실패하면 오류로 종료하고 마지막 성공 데이터를 유지합니다. 과거 성공 자료의 감사 결과가
최근 실패를 뜻하지는 않으므로 수집 명령의 종료 코드도 확인해야 합니다.
원천 수정일과 수집일을 구분하며 `--max-age-days 180`은 검토 기준이지 유효기간 보장이 아닙니다.
입장료 누락을 무료로, 반려동물 정보 누락을 허용으로, 열차 검색 결과 없음을 폐역으로 해석하지 않습니다.

역 대조 범위는 기존 역 7개와 평능역 유산 후보입니다. TAGO 역 코드 목록은 폐역 전체 목록이
아니므로 `historicalCompletenessVerified`는 `false`입니다. 지역 좌표 범위 통과도 정확한
출입구 위치 검증을 의미하지 않습니다. CSV 재적재 시 역별로 어느 파일에 없었는지 DB에 기록합니다.
공식 폐지·이설 기록과 좌표 근거가 확보되기 전에는 해당 역의 상태나 위치를 임의로 채우지 않습니다.
이번 보강은 기존 JSONB 컬럼을 사용하므로 새 Alembic revision은 필요하지 않습니다.
역 대조는 코레일 공식 화물취급 표와 국가기록원 평능신호소 사용 중지 고시도 반영합니다.
평능신호소의 시행일은 직접 읽은 관보 이미지의 SHA-256으로 재검증합니다. 원문 이미지가
변경되면 자동 수용하지 않고 재검토를 요구합니다. 망상해수욕장역의 과거 계절 운영 자료는
현재 운영 근거로 사용하지 않습니다. 화물취급 등재도 여객 정차·일반인 출입 허가를 뜻하지 않습니다.
관광 수집과 역 근거 수집 후에는 각각 `scripts/ingest.py`로 변경 문서를 임베딩합니다.

```bash
# 공공데이터 운행 기록 수집 후 PostgreSQL 적재; 원본 응답은 data/raw/에 임시 캐시
.venv/Scripts/python.exe scripts/fetch_timetable.py
# 원본 캐시를 재사용하지 않을 때
.venv/Scripts/python.exe scripts/fetch_timetable.py --refresh
# PostgreSQL 원문의 변경 여부만 확인(유료 API 호출 없음)
docker compose -p neareast-dev exec backend python scripts/ingest.py --dry-run
# 변경된 문서만 OpenAI 임베딩 후 DB에 적재
docker compose -p neareast-dev exec backend python scripts/ingest.py
```

철도 수집은 현재 로컬 Python 스크립트 기준이며 DB는 Docker의 PostgreSQL에 적재합니다.
컨테이너에서 수집하려면 해당 작업에 키와 쓰기 가능한 원본 캐시 경로를 별도로 제공해야 합니다.
`NEAREAST_DATA_GO_KR_KEY`는 한국철도공사 개발계정 디코딩 키입니다.
OpenAI는 `NEAREAST_OPENAI_API_KEY` 또는 `OPENAI_API_KEY`를 사용하며, 앞의 값이 비어 있지 않으면 우선합니다.
실제 LLM 응답은 `NEAREAST_CHAT_MOCK=false`, 기본 테스트 모드는 `true`입니다.
`text-embedding-3-large` 1536차원을 사용합니다. 원문/모델/벡터 유무를 비교해 필요한 문서만 재임베딩합니다.
임베딩을 바꾼 문서는 재적재 전까지 오래된 벡터 검색에서 제외됩니다.
초기 문서 20개와 추가 수집 문서를 제목+본문 단위로 임베딩하며, 기존 챗봇의 검색 순서와 점수 계산은 유지합니다.
대규모 문서 분할·DB 내부 유사도 검색·자연어 여행 조건 수집은 별도 고도화 대상입니다.
