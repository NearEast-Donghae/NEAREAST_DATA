# NearEast Data

공개 데이터 수집·정제·출처 관리·문서 임베딩·seed 발행 작업입니다. HTTP 서비스 코드는 형제 폴더 `NearEast_Backend`에 있습니다.

## 최초 clone과 호환 버전

저장소 이름과 로컬 폴더 이름이 다릅니다. Docker build 경로와 테스트 fixture 경로 때문에 아래 폴더 이름을 사용합니다.

```bash
git clone https://github.com/NearEast-Donghae/NEAREAST_DATA.git NearEast_Data
git clone https://github.com/NearEast-Donghae/NEAREAST_BACK.git NearEast_Backend
git -C NearEast_Backend checkout cbadcf9b2eb1f9d8966c318816e464b826177d9a
```

위 백엔드 커밋은 initial release를 검증한 기준입니다. 이미 백엔드를 개발 중이면 기존 작업 폴더를 checkout하지 말고 별도 경로에 clone하거나, 현재 브랜치에 동일한 통합 기능이 포함됐는지 확인합니다. 패키지 버전 `0.1.0`만으로는 DB/seed 호환성을 판정할 수 없습니다. 이 seed의 필요 Alembic revision은 `0006_train_type_contract`입니다.

```text
작업 폴더/
├── NearEast_Backend/
└── NearEast_Data/
```

## 데이터 복구

위 호환 백엔드의 `.env.example`을 백엔드 `.env`로 복사해 DB 설정을 채웁니다. seed만 복구할 때는 Data 폴더의 `.env`가 필요하지 않습니다. 복구에는 OpenAI·공공데이터·TMAP API 키가 필요 없습니다.

```bash
# NearEast_Data/neareast.seed.gz를 NearEast_Backend 루트로 복사한 다음,
# NearEast_Backend 폴더에서 실행 (.env 설정은 최초 1회 필요)
docker compose up --build -d
docker compose exec backend python scripts/seed_data.py
```

첫 명령에서 Alembic도 자동 적용합니다. 기존 DB에 적용하면 공개 데이터만 병합하고 사용자 계정·대화·여행은 유지합니다. 단일 seed를 한 DB 트랜잭션 안에서 적재하므로 실패하면 전부 롤백합니다. Data의 `scripts/restore.py --dry-run`도 DB에 연결해 스키마·기존 레코드 충돌을 조회하지만 쓰지는 않습니다. 실제 쓰기 제약은 import 시 검사합니다. DB 없이 파일을 확인하려면 아래 `scripts/check_release.py`를 사용합니다.

팀원은 백엔드에 동봉된 파일만으로 복구할 수 있습니다. 수집·보강 작업을 맡지 않는 팀원에게 Data 프로젝트나 카카오톡 원본을 다시 보낼 필요가 없습니다. 새 파일을 복사했다면 이미지에 반영되도록 `up --build`를 다시 실행합니다.

## 포함 내용

- `neareast.seed.gz`: 장소·지식·1536차원 large 벡터·원본 장소 payload·출처·열차·정차·구간을 담은 한 파일. SHA-256·필요 Alembic revision·임베딩 모델·확인 근거도 내부에 포함합니다. **시간표는 실시간 자료가 아닙니다.**
- `sources/curation/train-types-20261121.json`: 팀원 PR #19의 63편 차종·확인 날짜·1814→1804 보정 근거. 2026-11-21에만 적용하고 정차 시각은 바꾸지 않습니다.
- `sources/manifest.json`: 확보한 공개 원본의 파일 목록·해시. `sources/provenance.json`: 장소·문서별 출처와 기준일.
- [SOURCES.md](SOURCES.md): 출처 링크 목록. 원본을 전달받지 못하고 가공본만 있는 경우도 구분합니다.
- `scripts`, `src/neareast_data`: 현재 수집·보강·임베딩·품질 검사 진입점.
- `sources/data_processing/*.py`, `tools/rail_planner`: 수집 당시 코드와 팀원 실험 도구를 보존한 참고 자료. 과거 폴더 경로·환경변수·실험용 API를 포함하며 현재 seed 발행 진입점이 아닙니다. `sources/` 원본을 직접 실행·수정하면 manifest 검증이 실패합니다.
- `reports`: 결측·프론트 계약·PR #19 검토 결과. `docs/history`: 과거 기록이며 현재 명령은 이 README를 기준으로 합니다.

## 고정·갱신 데이터 관리

좌표·역 이름·노선 관계·역사 설명은 검토한 버전의 seed로 배포합니다. 좌표도 출입구 변경 등 근거가 생기면 새 seed를 발행합니다.
관광지 소개·운영시간·휴무·요금·행사 기간은 변경 가능한 데이터입니다. seed 안의 값은 최초 복구용 기준값이며 영구 고정 정보가 아닙니다.
열차 운행정보·운영 공지·행사 변경은 별도 갱신 작업이 맡습니다. 현재 자동 스케줄러는 없으며 수집 명령을 수동 실행합니다. 공급자가 제공하지 않는 당일 운행·영업 여부를 실시간이라고 표시하지 않습니다.

Data 작업을 할 때는 이 폴더의 `.env.example`을 `.env`로 복사하고 **백엔드 DB와 같은 DB 이름·사용자·비밀번호**를 입력합니다. `NEAREAST_DOCKER_NETWORK`는 백엔드 Compose의 실제 네트워크 이름으로 설정합니다. 기본값은 `neareast-dev_default`이며, 팀원이 다른 Compose 프로젝트 이름을 사용하면 함께 변경해야 합니다.

공공데이터 수집은 `NEAREAST_DATA_GO_KR_KEY`, 문서 임베딩은 `NEAREAST_OPENAI_API_KEY`가 필요합니다. 관광 수집 키가 다르면 `NEAREAST_TOUR_API_KEY`를 별도로 설정할 수 있습니다. `OPENAI_API_KEY`도 백엔드 설정에서 호환됩니다. TMAP 키는 실제 도보 경로 검증 시에만 필요합니다.

첫 실행 전에 이미지를 빌드합니다. 아래 수집 명령은 백엔드 DB가 실행 중이고 migration이 적용된 상태에서 사용합니다. 수집기의 `--dry-run`도 외부 API를 호출할 수 있고, `ingest.py --dry-run`은 DB에서 임베딩 대상만 확인합니다.

```bash
docker compose build data

# 새 정보 수집: .env에 관련 API 키 설정 후 실행
docker compose run --rm data python scripts/fetch_tourism.py --help
docker compose run --rm data python scripts/fetch_timetable.py --help

# 바뀐 문서만 임베딩: OpenAI 키가 필요한 단계
docker compose run --rm data python scripts/ingest.py --dry-run
docker compose run --rm data python scripts/ingest.py

# 현재 DB의 검토된 공개 데이터를 이 폴더 루트의 neareast.seed.gz로 발행
docker compose run --rm data
```

키가 있는 `.env`는 로컬에만 있습니다. `.env.example`에는 값이 없고 Git에서 `.env`를 제외합니다. 수집 시 사용하는 키를 팀원에게 Git으로 전달하지 않습니다. 문서 벡터는 seed에 포함되어 기존 자료 복구 때 다시 임베딩하지 않습니다. 사용자 질문 임베딩은 백엔드에서 계속 필요합니다.

기본 실행은 현재 DB에 검토한 차종 정보를 적용하고, 문서 임베딩 누락이 없는지 확인한 다음 공개 데이터만 내보냅니다. 새로운 원본 수집을 자동으로 시작하지 않습니다. 변경 문서가 있으면 먼저 `scripts/ingest.py`를 실행하라고 안내하고 발행을 중단합니다. 성공하면 기존 seed를 교체합니다. Data 코드 변경 후에는 이미지를 다시 build해야 합니다. 재수집부터 발행까지 전부를 한 번에 수행하는 자동 작업은 아직 아닙니다.

새 DB의 과거 migration이 만든 본문과 seed 본문이 다르면 원문 보존용 `seed-preserved:*` 문서가 추가될 수 있습니다. 이 보존본은 검색·임베딩 대상에서 제외하며, 활성 지식 203개와 별도로 집계합니다.

## 로컬 개발

Python 3.12 가상환경에서 실행합니다. 백엔드 패키지는 외부 패키지 저장소가 아닌 형제 checkout에서 설치합니다.

```bash
python -m pip install -e ../NearEast_Backend -e ".[dev]"
python scripts/check_release.py
python -m pytest tests -q
python -m ruff check src scripts tests
```

`check_release.py`는 DB나 API를 호출하지 않고 seed 해시·공개 테이블·컬럼·ID 중복·임베딩 모델/차원/누락·원본 manifest 해시를 검사합니다. 실제 PostgreSQL 복구나 credential 검사를 대체하지 않습니다. 테스트도 임시 SQLite와 mock을 사용하며 실제 API 호출·유료 임베딩을 실행하지 않습니다.

테스트는 형제 백엔드의 테스트 fixture를 사용합니다. 백엔드 API 자체는 이 폴더나 pandas에 의존하지 않습니다. `reports/`와 `docs/history/`의 이전 검증 결과는 당시 기록이며 현재 상태를 자동 보증하지 않습니다.

## Git에 포함하는 범위

수집 코드, 출처를 기록한 공개 원본, 검토한 `neareast.seed.gz`, 빈 `.env.example`을 공유합니다. 로컬 `.env`, 개인 credential 파일, DB 덤프, API 캐시, 임시 seed·로그는 `.gitignore`로 제외합니다. 새 공개 원본을 추가할 때는 URL 쿼리·오류 응답 안의 키도 제거하고 `sources/manifest.json`을 함께 갱신해야 합니다. 기존 원본은 출처 추적을 위해 중복 가공본도 보존합니다.
