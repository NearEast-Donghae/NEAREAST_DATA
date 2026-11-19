"""Offline validation and ZIP packaging of collected public data."""
import collections
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
import urllib.parse
import zipfile

from collect_public_data import ROOT, KST, read_key, save


def read(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


def main():
    train = read('donghae_train_timetables.json')
    tour = read('donghae_tourism.json')
    traffic = read('donghae_traffic_facilities.json')
    assert train['status'] == 'complete', 'Train collection still incomplete'
    assert train['count'] == len(train['items'])
    assert train['query_count'] == len(train['queries'])
    assert not train['errors']
    assert sum(q['count'] for q in train['queries']) == train['count']
    assert len({(q['depPlaceId'], q['arrPlaceId']) for q in train['queries']}) == train['query_count']
    local_ids = {s['nodeid'] for s in train['donghae_stations']}
    assert all(q['depPlaceId'] in local_ids or q['arrPlaceId'] in local_ids for q in train['queries'])
    assert all(str(x['depplandtime']).startswith(train['departure_date']) for x in train['items'])
    assert tour['status'] == 'complete' and not tour['errors']
    assert tour['count'] == tour['api_total_count'] == len(tour['items'])
    assert len({x['contentid'] for x in tour['items']}) == tour['count']
    assert all(x.get('common') and x.get('intro') for x in tour['items'])
    assert all(str(x['lDongRegnCd']) == '51' and str(x['lDongSignguCd']) == '170' for x in tour['items'])

    if traffic['status'] != 'complete':
        diagnostics = read('traffic_diagnostics.json')
        traffic.update(status='failed', count=None, items=None,
                       error='HTTP 504 / SERVICETIMEOUT_ERROR / returnReasonCode 05: 서비스 연결실패 에러',
                       note='실제 시설 데이터는 수집하지 못했습니다. 0건이라는 뜻이 아닙니다.',
                       diagnostics=diagnostics)
        save(ROOT / 'donghae_traffic_facilities.json', traffic)

    station_summary = []
    for station in train['donghae_stations']:
        departures = {(x['trainno'], x['depplandtime'], x['traingradename']) for x in train['items'] if x['depPlaceId'] == station['nodeid']}
        arrivals = {(x['trainno'], x['arrplandtime'], x['traingradename']) for x in train['items'] if x['arrPlaceId'] == station['nodeid']}
        station_summary.append({**station, 'distinct_departures': len(departures), 'distinct_arrivals': len(arrivals)})
    train['station_summary'] = station_summary
    train['count_definition'] = '출발역·도착역별 운행 구간 건수. 같은 열차가 여러 도착역 조회에 반복되므로 실제 열차 편수와 다릅니다.'
    train['limitations'] = ['TAGO 응답 원문 기준이며 미제공 역이나 운행편은 별도로 보완하지 않았습니다.',
                           '직통 운행 구간이며 환승 경로를 포함하지 않습니다.',
                           '운임 adultcharge=0은 API 원문값이며 무료 운임으로 확인된 것이 아닙니다.',
                           '출발일 기준 스냅샷으로 예약 가능 여부나 실시간 지연 정보를 나타내지 않습니다.']
    save(ROOT / 'donghae_train_timetables.json', train)
    type_names = {'12': '관광지', '14': '문화시설', '15': '축제공연행사', '25': '여행코스',
                  '28': '레포츠', '32': '숙박', '38': '쇼핑', '39': '음식점'}
    breakdown = {type_names[k]: v for k, v in collections.Counter(str(x['contenttypeid']) for x in tour['items']).items()}
    summary = {'exported_at': dt.datetime.now(KST).isoformat(), 'scope': '동해시 중심',
               'status': 'complete' if traffic['status'] == 'complete' else 'partial',
               'train': {'status': train['status'], 'date': train['departure_date'], 'segment_count': train['count'],
                         'query_count': train['query_count'], 'nationwide_station_count': len(train['stations']),
                         'station_summary': station_summary, 'source_url': train['source_url']},
               'tourism': {'status': tour['status'], 'count': tour['count'], 'types': breakdown, 'source_url': tour['source_url']},
               'traffic': {'status': traffic['status'], 'count': traffic.get('count'), 'error': traffic.get('error'), 'source_url': traffic['source_url']},
               'validation': {'train_queries_complete': True, 'tourism_api_total_matches': True,
                              'tourism_details_complete': True, 'tourism_content_ids_unique': True,
                              'api_key_absent_from_exports': True}}
    save(ROOT / 'collection_summary.json', summary)
    readme = f'''동해시 공공데이터 JSON 추출 결과

수집 범위: 사용자 선택에 따라 동해시 중심
생성 시각: {summary['exported_at']}
인코딩: 모든 JSON은 UTF-8, 한글 원문 유지
결과 위치: data_processing 폴더. 백엔드는 .env의 NEAREAST_DATA_GO_KR_KEY만 읽음.

1. donghae_train_timetables.json
   국토교통부_(TAGO)_열차정보
   출발일 {train['departure_date']}, 운행 구간 {train['count']}건
   전국 역 {len(train['stations'])}개와 동해시 역 {len(local_ids)}개 사이 양방향 {train['query_count']}개 역 조합 조회 완료.
   동해시 역: {', '.join(s['nodename'] for s in train['donghae_stations'])}
   items: API 원본 운행 구간 + depPlaceId/arrPlaceId
   cities, vehicle_types, stations: 전국 도시·차종·역 코드
   queries: 0건 결과도 포함한 구간별 조회 결과
   station_summary: 역별 중복 제거 출발·도착 편수
   구간 건수는 실제 열차 편수와 다름. 같은 열차가 여러 역 구간에 반복 등장함.
   운임 adultcharge는 원, 시간 depplandtime/arrplandtime은 YYYYMMDDHHMMSS.
   adultcharge=0은 API 원문값이며 무료 운임이라는 의미로 확인되지 않음.
   직통편 스냅샷이며 실시간 지연, 예약 가능 여부, 환승 경로는 포함하지 않음.
   {train['source_url']}

2. donghae_tourism.json
   한국관광공사_국문 관광정보 서비스_GW
   동해시 법정동 코드 51/170, 전체 {tour['count']}건. API totalCount와 일치.
   유형별: {json.dumps(breakdown, ensure_ascii=False)}
   items: 기본 목록에 common(공통정보), intro(소개정보)를 연결함.
   모든 항목의 공통·소개정보 수집 완료. 그 외 반복정보·추가이미지·반려동물 전용 상세 API는 수집 범위에 포함하지 않음.
   여행코스 1건은 API 기본 주소가 비어 있으나 동해시 지역코드로 제공되는 콘텐츠임.
   좌표 mapx/mapy는 경도/위도. 이미지 URL은 원문만 보존하며 이미지 파일 자체는 내려받지 않음.
   {tour['source_url']}

3. donghae_traffic_facilities.json
   강원도 동해시_교통시설정보 조회 서비스
   상태: {traffic['status']}
   {traffic.get('error', '')}
   최소 1건 JSON, 공식 예제 날짜·행정동을 지정한 XML 모두 약 60초 뒤 504 오류 반환.
   실패 상태에서는 items/count가 null이며, 실제 데이터가 0건이라는 의미가 아님.
   이 서비스는 개별 정류장 목록이 아닌 100m 격자별 도로·주차·버스노선 등 시설 지수임.
   정상화 후 아래 명령으로 이 서비스만 재수집 가능.
   {traffic['source_url']}

부속 파일
   tago_train_codes.json: 전국 코드 및 동해시 역 목록 별도 파일
   collection_summary.json: 수집 상태, 건수, 검증 결과
   traffic_diagnostics.json: 교통시설 API 재현 조건과 오류
   raw/: 키를 제거한 요청 메타데이터와 API 응답 캐시(폴더에 보관, ZIP에는 미포함)
   collect_public_data.py: 표준 라이브러리만 사용하는 독립 수집 스크립트
   finalize_export.py: 오프라인 결과 검증 및 ZIP 생성

실행 방법 (data_processing 폴더에서)
   python collect_public_data.py --date {train['departure_date']}
   python collect_public_data.py --services traffic
   python collect_public_data.py --diagnose-traffic
   python finalize_export.py
기존 성공 응답은 재사용. 최신 데이터 재조회가 필요할 때만 --refresh 사용.
API 키는 ../NearEast_Backend/.env에서 읽으며 결과물 및 로그에 기록하지 않음.
초당 요청 제한에 맞춰 호출 간격 적용. API 이용 한도와 서버 상황에 따라 재수집에 시간이 걸릴 수 있음.
'''
    (ROOT / 'README.txt').write_text(readme, encoding='utf-8')
    key = read_key()
    secrets = {key, urllib.parse.quote(key, safe=''), urllib.parse.quote_plus(key)}
    scanned = 0
    for path in ROOT.rglob('*'):
        if path.is_file() and path.suffix in {'.json', '.txt', '.py', '.html'}:
            text = path.read_text(encoding='utf-8')
            assert all(secret not in text for secret in secrets), 'Secret found in ' + path.name
            if path.suffix == '.json':
                json.loads(text)
            scanned += 1
    files = ['donghae_train_timetables.json', 'donghae_tourism.json', 'donghae_traffic_facilities.json',
             'tago_train_codes.json', 'collection_summary.json', 'traffic_diagnostics.json',
             'README.txt', 'collect_public_data.py', 'finalize_export.py']
    manifest = {name: {'bytes': (ROOT / name).stat().st_size,
                       'sha256': hashlib.sha256((ROOT / name).read_bytes()).hexdigest()} for name in files}
    save(ROOT / 'manifest.json', manifest)
    archive = ROOT / f'donghae_public_data_{train["departure_date"]}.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
        for name in files + ['manifest.json']:
            output.write(ROOT / name, name)
    with zipfile.ZipFile(archive) as output:
        assert output.testzip() is None
    print(json.dumps({'summary': summary, 'validated_files': scanned, 'zip': archive.name,
                      'zip_bytes': archive.stat().st_size}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
