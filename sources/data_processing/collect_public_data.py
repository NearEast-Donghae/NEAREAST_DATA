"""Standalone data.go.kr exporter. Standard library only; never writes to backend."""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
BASES = {
    'train': 'https://apis.data.go.kr/1613000/TrainInfo',
    'traffic': 'https://apis.data.go.kr/4210000/DonghaeTrafficFacilityInfoService',
    'tour': 'https://apis.data.go.kr/B551011/KorService2',
}
SOURCES = {'train': '15098552', 'traffic': '15095898', 'tour': '15101578'}


def read_key():
    for line in (ROOT.parent / 'NearEast_Backend' / '.env').read_text(encoding='utf-8-sig').splitlines():
        match = re.match(r'^\s*(?:export\s+)?NEAREAST_DATA_GO_KR_KEY\s*=\s*(.*?)\s*$', line)
        if match:
            value = match[1]
            if value[:1] in ('"', "'"):
                value = value[1:value.find(value[0], 1)]
            else:
                value = re.split(r'\s+#', value)[0]
            if value:
                return urllib.parse.unquote(value)
    raise RuntimeError('NEAREAST_DATA_GO_KR_KEY missing or empty')


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def xml_value(element):
    if not len(element):
        return element.text or ''
    result = {}
    for child in element:
        value = xml_value(child)
        if child.tag in result:
            if not isinstance(result[child.tag], list):
                result[child.tag] = [result[child.tag]]
            result[child.tag].append(value)
        else:
            result[child.tag] = value
    return result


class Api:
    def __init__(self, refresh=False, timeout=75, attempts=3):
        self.key = read_key()
        self.refresh = refresh
        self.timeout = timeout
        self.attempts = attempts
        self.rate_locks = {service: threading.Lock() for service in BASES}
        self.next_call = {service: 0.0 for service in BASES}

    def throttle(self, service):
        with self.rate_locks[service]:
            delay = self.next_call[service] - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.next_call[service] = time.monotonic() + 0.2

    def redact(self, text):
        for value in (self.key, urllib.parse.quote(self.key, safe=''), urllib.parse.quote_plus(self.key)):
            text = text.replace(value, '[REDACTED]')
        return text

    def call(self, service, operation, **params):
        common = {'resultType': 'json'} if service == 'traffic' else {'_type': 'json'}
        if service == 'tour':
            common.update(MobileOS='ETC', MobileApp='NearEastDataExport')
        params = {**common, **params}
        identity = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]
        cache = ROOT / 'raw' / service / f'{operation}_{identity}.json'
        if cache.exists() and not self.refresh:
            return json.loads(cache.read_text(encoding='utf-8'))
        endpoint = BASES[service] + '/' + operation
        url = endpoint + '?' + urllib.parse.urlencode({'serviceKey': self.key, **params})
        for attempt in range(self.attempts):
            try:
                self.throttle(service)
                req = urllib.request.Request(url, headers={'User-Agent': 'NearEastDataExport/1.0'})
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    raw = self.redact(response.read().decode('utf-8-sig'))
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    try:
                        tree = ET.fromstring(raw)
                        data = {tree.tag: xml_value(tree)}
                    except ET.ParseError:
                        raise RuntimeError('Non-JSON/XML response: ' + raw[:160]) from None
                resp = data.get('response', data)
                header = resp.get('header', {})
                code = str(header.get('resultCode', ''))
                if code and code not in ('0', '00', '0000'):
                    raise RuntimeError('API ' + code + ': ' + str(header.get('resultMsg', '')))
                if 'OpenAPI_ServiceResponse' in data:
                    raise RuntimeError(json.dumps(data, ensure_ascii=False))
                result = {'fetched_at': dt.datetime.now(KST).isoformat(), 'endpoint': endpoint,
                          'parameters': params, 'response': data}
                save(cache, result)
                return result
            except urllib.error.HTTPError as exc:
                body = self.redact(exc.read().decode('utf-8', errors='replace'))[:300]
                error = f'HTTP {exc.code}: {body}'
                if exc.code == 429 and 'PER_SECOND' in body:
                    time.sleep(3 * (attempt + 1))
                elif exc.code in (400, 401, 403, 404, 429):
                    raise RuntimeError(error) from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                error = type(exc).__name__
            if attempt < self.attempts - 1:
                time.sleep(1 + attempt)
        raise RuntimeError(error)

    def pages(self, service, operation, **params):
        records, requests = [], []
        total = None
        previous = None
        for page in range(1, 10001):
            record = self.call(service, operation, pageNo=page, numOfRows=100, **params)
            requests.append({k: v for k, v in record.items() if k != 'response'})
            response = record['response'].get('response', record['response'])
            body = response.get('body', response)
            items = body.get('items', body.get('item', []))
            if isinstance(items, dict):
                items = items.get('item', items)
            if not items:
                items = []
            elif isinstance(items, dict):
                items = [items]
            if not isinstance(items, list):
                raise RuntimeError('Unexpected item structure')
            if body.get('totalCount') is not None:
                current_total = int(body['totalCount'])
                if total is not None and total != current_total:
                    raise RuntimeError('totalCount changed while paging')
                total = current_total
            if items and items == previous:
                raise RuntimeError('API repeated a page')
            previous = items
            records.extend(items)
            if total is not None and len(records) >= total:
                break
            if not items or (total is None and len(items) < 100):
                break
        if total is not None and len(records) != total:
            raise RuntimeError(f'Incomplete pagination: {len(records)}/{total}')
        return {'count': len(records), 'api_total_count': total, 'items': records, 'requests': requests}


def probe(api):
    tests = [('train', 'GetCtyCodeList', {}),
             ('traffic', 'getDonghaeTrafficFacilityInfoList', {'pageNo': 1, 'numOfRows': 2}),
             ('tour', 'ldongCode2', {'lDongRegnCd': '51', 'pageNo': 1, 'numOfRows': 100})]
    results = []
    def run(test):
        service, operation, params = test
        try:
            result = api.call(service, operation, **params)
            results.append({'service': service, 'status': 'success', **result})
            print(service, json.dumps(result['response'], ensure_ascii=False)[:3000], flush=True)
        except Exception as exc:
            error = api.redact(str(exc))
            results.append({'service': service, 'status': 'failed', 'error': error})
            print(service, error, flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, tests))
    save(ROOT / 'probe_results.json', results)


def metadata(service, scope):
    return {'service': service, 'source_url': f'https://www.data.go.kr/data/{SOURCES[service]}/openapi.do',
            'exported_at': dt.datetime.now(KST).isoformat(), 'scope': scope}


def diagnose_traffic():
    api = Api(refresh=True, timeout=95, attempts=1)
    tests = [{'pageNo': 1, 'numOfRows': 1, 'resultType': 'json'},
             {'pageNo': 1, 'numOfRows': 1, 'resultType': 'xml', 'CRT_YMD': '20151231', 'DONG_NM': '삼화동'}]
    def run(params):
        start = time.monotonic()
        try:
            result = api.call('traffic', 'getDonghaeTrafficFacilityInfoList', **params)
            result['status'] = 'success'
        except Exception as exc:
            result = {'status': 'failed', 'parameters': params, 'error': api.redact(str(exc))}
        result['elapsed_seconds'] = round(time.monotonic() - start, 2)
        print('traffic diagnostic:', json.dumps(result, ensure_ascii=False)[:1000], flush=True)
        return result
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, tests))
    save(ROOT / 'traffic_diagnostics.json', results)


def collect_traffic(api):
    result = metadata('traffic', '동해시 전체, 날짜·행정동 필터 없음')
    try:
        result.update(api.pages('traffic', 'getDonghaeTrafficFacilityInfoList'))
        result['status'] = 'complete'
    except Exception as exc:
        result.update(status='failed', error=api.redact(str(exc)))
    save(ROOT / 'donghae_traffic_facilities.json', result)
    print('traffic:', result['status'], result.get('count', 0), flush=True)
    return result


def collect_tour(api):
    result = metadata('tour', '강원특별자치도 동해시 전체 관광유형; 기본목록, 공통정보, 소개정보')
    codes = api.pages('tour', 'ldongCode2', lDongRegnCd='51')
    city = next(x for x in codes['items'] if x['name'] == '동해시')
    result['region_codes'] = {'lDongRegnCd': '51', 'lDongSignguCd': city['code']}
    result.update(api.pages('tour', 'areaBasedList2', arrange='A', **result['region_codes']))
    save(ROOT / 'donghae_tourism.json', {**result, 'status': 'collecting_details'})
    print('tour list:', result['count'], flush=True)
    errors = []
    def detail(item):
        output = dict(item)
        for label, op, extra in [('common', 'detailCommon2', {}),
                                 ('intro', 'detailIntro2', {'contentTypeId': item['contenttypeid']})]:
            try:
                output[label] = api.pages('tour', op, contentId=item['contentid'], **extra)['items']
            except Exception as exc:
                errors.append({'contentid': item['contentid'], 'operation': op, 'error': api.redact(str(exc))})
        return output
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        items = []
        for item in pool.map(detail, result['items']):
            items.append(item)
            if len(items) % 25 == 0:
                print('tour details:', len(items), '/', result['count'], flush=True)
    result.update(items=items, errors=errors, status='complete' if not errors else 'partial')
    save(ROOT / 'donghae_tourism.json', result)
    print('tour:', result['status'], result['count'], flush=True)
    return result


def collect_train(api, date):
    result = metadata('train', '전국 역·도시·차종 코드 및 동해시 역↔전국 역의 지정일 직통 운행 구간')
    result['departure_date'] = date
    result['cities'] = api.pages('train', 'GetCtyCodeList')['items']
    result['vehicle_types'] = api.pages('train', 'GetVhcleKndList')['items']
    stations = []
    for city in result['cities']:
        data = api.pages('train', 'GetCtyAcctoTrainSttnList', cityCode=city['citycode'])
        stations.extend([{**s, **city} for s in data['items']])
    result['stations'] = stations
    names = {'동해', '묵호', '추암', '망상', '망상해수욕장', '한섬'}
    local = [s for s in stations if s['nodename'] in names and str(s['citycode']) == '32']
    if not local:
        raise RuntimeError('No Donghae stations in the API station list')
    result['donghae_stations'] = local
    save(ROOT / 'tago_train_codes.json', result)
    pairs = sorted({(a['nodeid'], b['nodeid']) for s in local for t in stations
                    for a, b in [(s, t), (t, s)] if a['nodeid'] != b['nodeid']})
    result.update(query_count=len(pairs), queries=[], items=[], errors=[], status='collecting')
    print('train stations:', len(stations), 'local:', ','.join(x['nodename'] for x in local), 'pairs:', len(pairs), flush=True)
    def query(pair):
        dep, arr = pair
        params = dict(depPlaceId=dep, arrPlaceId=arr, depPlandTime=date)
        try:
            data = api.pages('train', 'GetStrtpntAlocFndTrainInfo', **params)
            return {**params, 'status': 'complete', 'count': data['count']}, data['items']
        except Exception as exc:
            return {**params, 'status': 'failed', 'error': api.redact(str(exc))}, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for query_info, items in pool.map(query, pairs):
            result['queries'].append(query_info)
            result['items'].extend([{**item, 'depPlaceId': query_info['depPlaceId'], 'arrPlaceId': query_info['arrPlaceId']} for item in items])
            if query_info['status'] == 'failed':
                result['errors'].append(query_info)
            if len(result['queries']) % 100 == 0:
                print('train queries:', len(result['queries']), '/', len(pairs), 'rows:', len(result['items']), flush=True)
                save(ROOT / 'donghae_train_timetables.json', result)
    result['count'] = len(result['items'])
    result['status'] = 'complete' if not result['errors'] else 'partial'
    save(ROOT / 'donghae_train_timetables.json', result)
    print('train:', result['status'], result['count'], flush=True)
    return result


def collect(api, date, services):
    functions = {'traffic': lambda: collect_traffic(api), 'tour': lambda: collect_tour(api),
                 'train': lambda: collect_train(api, date)}
    summary_path = ROOT / 'collection_summary.json'
    summary = json.loads(summary_path.read_text(encoding='utf-8')) if summary_path.exists() else {'services': {}}
    summary['started_at'] = dt.datetime.now(KST).isoformat()
    def run(service):
        try:
            result = functions[service]()
            return service, {k: v for k, v in result.items() if k in ('status', 'count', 'scope', 'error', 'source_url', 'query_count')}
        except Exception as exc:
            error = api.redact(str(exc))
            print(service, 'failed:', error, flush=True)
            return service, {'status': 'failed', 'error': error}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(services)) as pool:
        for service, result in pool.map(run, services):
            summary['services'][service] = result
    summary['finished_at'] = dt.datetime.now(KST).isoformat()
    save(ROOT / 'collection_summary.json', summary)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--diagnose-traffic', action='store_true')
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--services', nargs='+', choices=list(BASES), default=list(BASES))
    parser.add_argument('--date', default=dt.datetime.now(KST).strftime('%Y%m%d'))
    args = parser.parse_args()
    api = Api(args.refresh)
    if args.diagnose_traffic:
        diagnose_traffic()
    elif args.probe:
        probe(api)
    else:
        dt.datetime.strptime(args.date, '%Y%m%d')
        collect(api, args.date, args.services)
