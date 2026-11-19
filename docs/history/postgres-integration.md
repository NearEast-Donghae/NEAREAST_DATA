# PostgreSQL 통합 운영

기준 main: `207780f` (#21·#22 포함, #19 제외). 서비스의 장소·지식·플래너 데이터는 PostgreSQL에서 읽습니다.
기존 인증, 사용자별 담기, 대화·여행 저장 계약을 유지합니다.

## 기존 DB 업그레이드

먼저 DB 백업을 보관합니다. 기존 본문을 바꾸는 upstream migration이 있으므로 보존 단계를 생략하지 않습니다.
빈 DB에서는 보존 단계가 아무것도 변경하지 않습니다.

```bash
docker compose -p neareast-dev build backend
docker compose -p neareast-dev run --rm -T backend python scripts/integrate_data.py preserve
docker compose -p neareast-dev run --rm -T backend alembic upgrade head
docker compose -p neareast-dev run --rm -T backend python scripts/integrate_data.py catalog
docker compose -p neareast-dev run --rm -T backend python scripts/ingest.py
docker compose -p neareast-dev up -d backend
```

`0003_planner_datasets`는 이미 적용한 로컬 이력을 유지합니다. `0004_integrate_postgres`는
그 이력과 main의 `knowledge_enrichment`를 합칩니다. `0005_reference_records`는
기존 참조 CSV 내용을 보관하는 테이블을 추가합니다. 최종 head는 하나이며 테이블은 23개입니다.

## 팀원이 원본 없이 실행하기

공유 파일은 `public-data.seed.gz`입니다. 사용자·비밀번호·세션·대화·여행 기록·환경변수는
내보내기 대상에서 제외됩니다. 기본적으로 large 1536차원 임베딩도 포함합니다.
동일한 모델과 원문이면 팀원이 다시 임베딩할 필요가 없습니다.

```bash
docker compose -p neareast-dev up -d db
docker compose -p neareast-dev build backend
docker compose -p neareast-dev run --rm -T backend alembic upgrade head
docker compose -p neareast-dev up -d backend
docker compose -p neareast-dev cp public-data.seed.gz backend:/tmp/public-data.seed.gz
docker compose -p neareast-dev exec backend python scripts/seed_data.py import /tmp/public-data.seed.gz --dry-run
docker compose -p neareast-dev exec backend python scripts/seed_data.py import /tmp/public-data.seed.gz
docker compose -p neareast-dev exec backend python scripts/ingest.py --dry-run
```

이미 데이터가 있는 DB는 앞 절의 보존·업그레이드부터 적용합니다. seed import는 트랜잭션 안에서
기본키 기준으로 병합합니다. 반복 실행 시 같은 행을 추가하지 않습니다. dry-run은 형식·해시·컬럼 검증이며
실제 FK 검증은 import 트랜잭션에서 수행합니다. 해시는 파일 무결성 검사용이며 발신자 인증은 아닙니다.
기존 본문이 다르면 별도 보존 문서를 남깁니다. 원천 없는 구형 seed 보존본은 검색·임베딩에서 제외합니다.
동일 플래너 스냅샷 ID에 다른 원본 payload를 넣으려 하면 실패합니다.

```bash
# 새로운 공용 seed 생성: 생성 파일은 Git에서 제외하고 팀 공유 저장소로 전달
docker compose -p neareast-dev exec backend python scripts/seed_data.py export /tmp/public-data.seed.gz
docker compose -p neareast-dev cp backend:/tmp/public-data.seed.gz ./public-data.seed.gz
```

## 합집합과 갱신 규칙

- `places`는 공통 장소입니다. 원본 `place-*` ID는 `planner_locations.canonical_place_id`로 연결합니다.
  동일 TourAPI 콘텐츠 ID, 역명, 유일한 이름·별칭 일치를 사용하고 모호한 이름은 강제로 합치지 않습니다.
- `knowledge_documents`는 출처별 문서입니다. 팀원 보강과 TourAPI·플래너 설명을 함께 보존합니다.
  같은 출처·본문·장소 집합은 재사용하고, 동일 출처의 갱신은 해당 문서에만 적용합니다.
- 좌표는 유효성 → 출처 우선순위 → 기준일 순으로 선택합니다. 직접 확인 자료(100), 철도 공식 위치(90),
  TourAPI(70), 기타 수집 자료(50) 순입니다. 빈 값·범위 밖 값·오래된 값이 유효한 좌표를 지우지 않습니다.
  후보와 선택 근거를 JSONB에 보관합니다. 좌표의 존재는 출입구·현장 접근성 검증을 뜻하지 않습니다.
- 참조 CSV 3개, 총 20행은 `data_reference_records`에 저장했습니다. 수집 도구도 이 테이블을 읽습니다.
- `planner_*`에는 받은 5개 JSON 원본의 payload와 출처를 보존합니다. 원본 JSON/CSV는 최초 입력이나
  수집 캐시 용도이며 서비스 요청 중에는 읽지 않습니다.

```bash
# 새로운 원본 디렉터리를 컨테이너 /tmp/hayeons_data에 복사한 경우
docker compose -p neareast-dev exec backend python scripts/import_planner_data.py /tmp/hayeons_data --dry-run
docker compose -p neareast-dev exec backend python scripts/import_planner_data.py /tmp/hayeons_data
docker compose -p neareast-dev exec backend python scripts/ingest.py
```

추가 수집 명령은 [공공데이터 수집 안내](public-data-ingestion.md)를 참고합니다.

## 플래너 실행 계약

`POST /api/v1/planning-requests/{requestId}/generations`는 로그인·소유권·CSRF를 검사합니다.
SQL 장소 → TMAP 도보 이동시간·geometry → 팀원의 방문 순서 최적화·일정 생성 순으로 실행합니다.
실행 가능한 결과는 `itineraries`·`itinerary_revisions`에 저장하고 `itinerary` 필드로 반환합니다.
독립적인 `POST /itineraries` 저장 API도 유지하며 원본 장소 ID는 저장 전에 공통 ID로 변환합니다.

- 필수: `travelDate`, `startTime`, `endTime`, `departurePlaceId`, 방문지 1~5개.
- 선택 도착지·왕복, 시간 예산·총 도보 상한을 검증합니다. 초과하면 infeasible이며 저장하지 않습니다.
- 현재 계산기는 단일 날짜 도보 일정입니다. 열차 선택·선호 차종·여러 날짜는 422로 명시합니다.
- 좌표·방문 가능성·체류시간 미확보는 422, TMAP 키 미설정은 503, 공급자 장애는 502입니다.
  가짜 경로로 대체하지 않습니다. 키는 `NEAREAST_TMAP_API_KEY` 또는 `TMAP_API_KEY`입니다.
- 지도 좌표는 `[경도, 위도]` 순서입니다. TMAP 예상 시간은 현장 통행 보장이 아닙니다.

실제 검증 명령: `python scripts/verify_planner_live.py`.
임시 계정으로 생성·저장·조회하고 마지막에 계정과 관련 기록을 삭제합니다.

## 남은 데이터 제한

원본의 routing_ready·visit_allowed가 모두 확인된 장소는 동해역, 묵호역, 동해시종합버스터미널 3곳입니다.
다른 장소는 지도·검색·담기·저장에 사용할 수 있지만 도보 자동 생성에는 추가 접근성 근거가 필요합니다.
누락 좌표·시설 설명은 임의 생성하지 않습니다. 열차 스냅샷은 특정 날짜의 추정 자료이며 실시간 자료가 아닙니다.
새 데이터 추가 후 검색 하한선 0.27의 추천 품질은 별도 평가 대상입니다.
