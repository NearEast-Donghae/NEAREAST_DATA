# 수집 데이터와 출처

수집한 공개 원본은 `sources/`, 원본 파일별 SHA-256은 `sources/manifest.json`, 행·문서별 출처와 기준일은 `sources/provenance.json`에 있습니다. API 원본 전체를 확보하지 못한 자료도 가공된 payload와 DB seed로 복원됩니다. 원본 파일명만 전달받은 자료는 해당 출처 메타데이터를 보존하며, 파일 원본을 새로 확보했다고 주장하지 않습니다. PDF는 요청에 따라 복구 입력에서 제외했습니다.

## PR #19의 수동 확인 자료

`sources/curation/train-types-20261121.json`은 [PR #19](https://github.com/NearEast-Donghae/NEAREAST_BACK/pull/19)의 head `f1d02aea4d4704102e69e9f219d5124df736c51d`에서 가져온 63편 차종과 1814→1804 번호 대응입니다. 팀원이 2026-11-20 레일블루 화면에서 확인했다고 기록한 자료이며, 우리 코드가 공식 API로 이 사실을 재확인한 것은 아닙니다. 적용 날짜는 2026-11-21로 제한합니다.

원래 API 번호 1814는 `original_no`, 표시 번호 1804는 `no`, 확인 근거·날짜는 `number_correction`에 함께 보관합니다. 열차 서비스 ID와 정차 시각은 바꾸지 않습니다. 두 번호가 동시에 있는 입력은 합치지 않고 실패 처리합니다. PR의 시각 보정은 보류했습니다.

## 수집 원본에 기록된 URL

- http://chuamautocamping.or.kr
- http://dhsisul
- http://donghaecc.co.kr
- http://donghaesilver.com/
- http://sbook.allabout.co.kr/magazine/i815/sm-31/pt-post/nd-323
- http://www.campingkorea.or.kr/
- http://www.dh.go.kr/forest
- http://www.dh.go.kr/mubu
- http://www.dh.go.kr/tour
- http://www.dh.go.kr/tour/
- http://www.mangsangcamping.or.kr/
- http://www.samhwasa.or.kr/
- https://access.visitkorea.or.kr/ms/detail_print.do?cotId=3d80ed0f-e004-4032-b0a6-312f218c3d4b
- https://badaon.or.kr/seantour_map/travel/destination/detail.do?destId=FCID111738
- https://blog.naver.com/cheongokcave
- https://cafe.daum.net/catholicBukpyeong
- https://info.korail.com/info/contents.do?key=870
- https://info.korail.com/info/selectBbsNttView.do?bbsNo=199&key=911&nttNo=25904
- https://info.korail.com/info/selectBbsNttView.do?bbsNo=199&key=911&nttNo=6418
- https://js119.gwd.go.kr/dh119/partici/partici_notice?articleSeq=11070643
- https://theme.archives.go.kr/next/gazette/viewGazetteDetail.do?gazetteEventId=0028030725&actionType=keyword
- https://theme.archives.go.kr/viewer/common/archWebViewerStream.do?filePath=R:/EBOOK//R/gazette-ebook-20061019/1969/eBook_Contents/ba0191276/ba0191276_4.jpg&pageInfo=1
- https://www.campingkorea.or.kr
- https://www.codil.or.kr/filebank/original/RK/OTKCRK180993/OTKCRK180993.pdf
- https://www.data.go.kr/data/15029894/fileData.do
- https://www.data.go.kr/data/15040144/fileData.do
- https://www.data.go.kr/data/15067652/fileData.do
- https://www.data.go.kr/data/15098552/openapi.do
- https://www.data.go.kr/data/15101578/openapi.do
- https://www.data.go.kr/data/15127532/fileData.do
- https://www.dh.go.kr
- https://www.dh.go.kr/tour
- https://www.dh.go.kr/tour/
- https://www.dh.go.kr/tour/index.do
- https://www.dh.go.kr/www/index.do
- https://www.dhsisul.org/pages/sub.htm?nav_code=new1701855784&mv_data=aWR4PTE0JnR5cGU9dHJhZmZpYw==||
- https://www.durunubi.kr
- https://www.gangwon.to/gwtour
- https://www.gangwon.to/gwtour/
- https://www.gangwon.to/page/gwtour2022/images/map/tourmap_04.pdf
- https://www.instagram.com/byeolnuri_observatory/
- https://www.instagram.com/zanzan_bookshop
- https://www.khs.go.kr/
- https://www.pencilmuseum.co.kr/
- https://www.seantour.kr/newseantour/recommend/thematour/themaTourDetail.do?tourNttSn=THEME0000000428
- https://www.telltrip.com/domestic-travel/chuam-beach-candlestick-rock-suspension-bridge/
