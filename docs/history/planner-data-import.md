# 플래너 데이터 적재 및 통합 검토

## 적재 범위

`hayeons_data`의 JSON 5개를 PostgreSQL에 적재한다. `locations.csv`는 JSON과 모든 행·필드를 대조한 뒤 중복 저장하지 않는다. 원본 파일 6개의 SHA-256과 크기는 `planner_datasets.manifest`에 보관한다. PDF는 사용하지 않는다.

| 테이블 | 내용 | 확인한 건수 |
| --- | --- | ---: |
| planner_datasets | 파일 해시로 식별하는 데이터 버전 | 1 |
| planner_locations | 모든 장소, 좌표, 방문·경로 사용 가능 여부 | 138 |
| planner_stations | 장소 중 역의 취급업무·TAGO 코드 | 6 |
| planner_transport_hubs | 장소 중 교통거점의 상세 정보 | 3 |
| planner_railway_lines | 노선·열차 서비스 그룹 | 6 |
| planner_line_stations | 노선과 역의 연결 | 9 |
| planner_train_segments | 날짜·출발역·도착역별 조회 구간 | 1,145 |

역 6개와 교통거점 3개는 장소 138개에 포함된다. 열차 1,145행은 1,145개의 운행편이나 전체 경로가 아니다. 같은 열차가 여러 조회 구간에 중복 등장할 수 있다. 현재 자료는 2026-11-19 스냅샷으로, 실시간 운행이나 다른 날짜의 운행을 보장하지 않는다.

검색·조인용 필드는 SQL 컬럼과 외래키로 관리하고, 중첩된 `sources`, `field_sources`, `stops`, 원본의 추가 필드는 JSONB `payload`에 보존한다. `station_order_verified=false`, `full_route=null`, `intermediate_stops_available=false`를 임의로 변경하지 않는다. 노선 역 목록의 저장 순서를 실제 운행 순서로 해석하면 안 된다.

## 실행

백엔드 저장소에서 실행한다. `hayeons_data`는 백엔드 폴더의 형제 폴더이며 원본 파일을 Git이나 Docker 이미지에 넣지 않는다.

```bash
docker compose -p neareast-dev up --build -d
docker compose -p neareast-dev exec backend alembic upgrade head
docker compose -p neareast-dev cp ../hayeons_data backend:/tmp/hayeons_data
docker compose -p neareast-dev exec backend python scripts/import_planner_data.py /tmp/hayeons_data --dry-run
docker compose -p neareast-dev exec backend python scripts/import_planner_data.py /tmp/hayeons_data
```

컨테이너를 재생성하면 `/tmp`의 원본은 다시 복사해야 한다. PostgreSQL에 적재한 데이터는 DB 볼륨에 남는다. 같은 파일을 다시 적재하면 내용까지 대조한 후 `unchanged`를 반환한다. 변경된 원본은 별도 버전으로 보관하며 이전 데이터 버전을 덮어쓰지 않는다. 파일 누락, 중복 ID, 잘못된 좌표, CSV 불일치, 연결 대상 누락은 적재를 거절한다. SQL 읽기 검증까지 한 트랜잭션에서 실행한다.

추가 마이그레이션은 `0003_planner_datasets`이며 `0002_reference_content` 다음이다. 기존 서비스 테이블과 챗봇·루트 생성 코드는 변경하지 않는다.

## 향후 SQL 조회 연결

`PlannerDatasetRepository.loadRecords(session, datasetId, "locations.json")`은 파일을 읽는 대신 SQL에서 같은 ID·필드·목록 순서의 레코드를 반환한다. `stations.json`, `transport_hubs.json`, `railway_lines.json`, `trains.json`도 같은 방식이다. 소비자는 사용할 `datasetId`를 명시해야 한다. 적재만으로 실서비스 데이터 버전이 자동 전환되지는 않는다.

현재 데이터 ID:

```text
56668e5821e2889df1cc451ffcac5be10cddd64fccd25ced7add499a40795253
```

`planner_locations.canonical_place_id`는 기존 서비스의 `places.id`와 연결한다. 역은 유일하게 일치하는 역 이름, 관광지는 원본 TourAPI 콘텐츠 ID로만 연결한다. 현재 69곳이 연결되며, 이름이 비슷하다는 이유로 관광지를 합치지 않는다. 매핑만 추가했으므로 기존 `places` 좌표나 지식 문서를 덮어쓰지 않는다. 예를 들어 묵호역은 두 자료의 좌표가 다르므로 통합 전에 사용할 출처를 결정해야 한다.

## 자료에서 확인한 범위

- 장소 138개 중 좌표 130개, 설명 119개.
- 역 좌표는 동해역·묵호역 2개뿐이다. 묵호항역·삼화역·망상역·추암역은 null을 유지한다. 망상해수욕장역과 평능은 이 자료에 없다.
- `routing_ready=true`는 동해역·묵호역·동해시종합버스터미널 3곳뿐이다. 좌표가 있는 130곳 모두를 방문·경로 후보로 허용한 자료가 아니다.
- 새로운 역 좌표나 완목신호기 설명을 확보한 것은 아니다. 이번 작업은 원본을 검증해 SQL에 보관하는 작업이며, 새 임베딩이나 기존 챗봇 데이터 교체는 하지 않는다.

## GitHub PR 통합 검토 — 구현하지 않음

검토 기준은 PR #18 `c8e7f52984a2027ecc9d00d2387922c7c0b98a4c`, PR #17 `ad0ccdec342a9db9e757b9e771ee47571e269c2a`이다.

- [PR #18](https://github.com/NearEast-Donghae/NEAREAST_BACK/pull/18): base가 `feat/vector-search`이고 추천 PR #7도 포함한다. 도보 시간 질문을 서버가 처리하고 하평·장날 출처를 고정한다. 지식 보강은 촛대바위·논골담길·망상해수욕장·도째비골 4개이며 완목신호기 문서는 없다.
- [PR #17](https://github.com/NearEast-Donghae/NEAREAST_BACK/pull/17): base가 `feat/rail-planner-step3`이다. STEP 4 자체는 일정 생성 함수와 테스트 2개 파일 추가다. 누적 브랜치에는 파일 기반 장소 로더, TMAP 도보 경로, 최대 5개 목적지 순서 최적화가 있다. `backend/app/main.py`는 `/health`만 제공하며, 여행 계획 API·인증·저장·LLM 온보딩까지 연결된 상태는 아니다.

두 PR 모두 조회 당시 자기 base에 대해 `mergeable=true`였지만, 이는 main·로컬 데이터 작업과의 전체 통합이 자동으로 된다는 뜻이 아니다. 실제 병합 검증은 수행하지 않았다.

통합은 가능하지만 단순 병합으로 끝나지 않는다. 다음 순서로 연결하는 것이 적절하다.

1. 선행 PR의 병합 관계와 Alembic 그래프를 정리한다. 챗봇의 `saved_items → market_aliases → knowledge_enrichment`와 이번 `0003_planner_datasets`가 `0002_reference_content`에서 갈라지므로 통합 시 merge revision이 필요하다. 이미 적용된 revision을 임의로 다시 작성하지 않는다.
2. 장소 ID·종류·좌표를 통일한다. 기존 `station_*`, `poi_*`, `lat/lng`, `poi`와 플래너의 `place-*`, `latitude/longitude`, `tourism` 사이 변환 계층을 둔다. 방문 가능 여부가 불명인 장소는 자동 승인하지 않는다.
3. 공통 이동시간 서비스를 정한다. 챗봇은 직선거리 × 1.3 / 시속 4.5km의 추정이고 플래너는 TMAP의 도보 경로다. 동일 질문·장소에 다른 시간을 확정값으로 주지 않도록 실제 경로와 추정을 구분한다.
4. 플래너 SQL 로더를 연결하고 기존 로그인·계획 저장 API에 생성 서비스를 연결한다. 플래너 결과의 `visits`, `legs`, 초 단위 시간과 기존 `timeline`, `fromPlaceId/toPlaceId`, 분 단위 시간 사이 DTO 변환이 필요하다. 지도 선은 TMAP geometry를 별도로 결과에 포함해야 한다. STEP 4 일정 함수만 호출하면 지도 경로가 자동으로 생기지 않는다.
5. 챗봇에서 자연어 조건을 `PlanningConditionsDto`로 모으고 동일한 생성 서비스를 호출한다. 현재 도보 일정 엔진은 철도 환승·열차 시간표 제약·LLM 온보딩을 구현한 엔진이 아니므로 이 부분은 별도 작업이다.
6. 지식 마이그레이션의 덮어쓰기를 조정한다. PR #18은 4개 문서 본문·키워드·출처를 조건 없이 교체한다. 이미 적재한 TourAPI 운영시간·요금 등의 설명이 사라질 수 있으므로 원본별 보관 또는 병합 정책이 먼저 필요하다. 벡터 모델도 기존 `text-embedding-3-small`과 PR 기본값 `text-embedding-3-large`를 통일하고 전체 문서·질문에 같은 모델을 사용해야 한다. 해당 PR도 출력 차원은 1536이므로 차원이 같다는 이유만으로 모델이 다른 벡터를 혼용하면 안 된다.

검증은 실제 PostgreSQL 적재·재실행·전체 원문 읽기 대조·외래키 연결과 기존 테이블 내용 보존을 확인했다. 로컬 전체 테스트 226개가 통과했다. 이는 두 PR을 병합한 상태의 통합 테스트 결과는 아니다.
