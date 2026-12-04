# R13 다중 소스 시장 데이터

## 실제 확인 결과

2026년 12월 4일 13:52 KST, 한국주식데이터의 공개 종목별 역사 JSON에 국내 6종목을 각각 1회 요청해 모두 HTTP 200을 받았다. 응답 10,186행 가운데 10,172행을 비공개 DB에 조회 가능한 관측으로 등록했다. 001620의 14행은 거래량과 시가·고가·저가가 0이고 종가가 양수여서 OHLC 범위 검증에서 제외했다. 공급처 원본은 그대로 보존했다. 이 기록만으로 정지나 상장 상태를 판정할 수 없다.

| 종목 | 유효 관측 | 최초 거래일 | 최신 거래일 | KRX OHLCV 일치 |
| --- | ---: | --- | --- | ---: |
| 001620 | 1,684 | 2020-01-02 | 2026-12-02 | 8/8 |
| 002020 | 1,698 | 2020-01-02 | 2026-12-02 | 8/8 |
| 010100 | 1,698 | 2020-01-02 | 2026-12-02 | 8/8 |
| 066570 | 1,696 | 2020-01-02 | 2026-12-02 | 8/8 |
| 005930 | 1,698 | 2020-01-02 | 2026-12-02 | 8/8 |
| 000660 | 1,698 | 2020-01-02 | 2026-12-02 | 8/8 |

공식 저장소에서 실제 KRX 영수증이 연결된 2026-11-23~12-03 일봉과 대조했다. 양쪽에 있는 48개 종목·거래일 조합의 시가·고가·저가·종가·거래량이 일치했다. 12월 3일 공식 원본은 6종목 모두 있었고 같은 날의 보조 일봉은 응답 범위에 없었다. 공급처의 거래 세션 정의, 거래량 정의와 KRX·NXT 합산 여부는 이 일치로 확인할 수 없다. 보조 시세를 공식 결과의 대체 입력으로 사용할 수 없다.

초회 수집은 3.55초, 최대 RSS 약 52.3 MiB였다. 대조 보고서 6건을 포함한 SQLite는 2,191,360바이트였다. 같은 명령을 다시 실행했을 때 외부 요청과 신규 저장은 각각 0건이었다. 별도 loopback 포트에서 실제 DB를 사용해 제공처, 종가 스냅숏, 봉, 범위, 품질, 수집 상태 응답이 모두 HTTP 200인 것을 확인했다. 무인증 요청은 401이었다. 운영 API의 기존 health는 200이었다.

## 사용 범위

- **한국주식데이터**는 키 없이 조회할 수 있으며 출처를 표시하는 비영리 이용 범위에서 사용했다. 상류 금융위원회 가격은 공공누리 제4유형이 적용된다. SQLite에는 응답 바이트와 캡처 영수증, 원래 행의 위치 및 해시를 보존한다. 로컬 API는 바뀌지 않은 숫자를 해당 출처와 함께 조회한다. 이 구현의 사용 범위는 비공개 비교 및 조회다. [공개 API 문서](https://aikstockdata.com/en/api) · [제공처 라이선스](https://aikstockdata.com/licenses/aiksd-public-1.1.txt) · [공공누리 제4유형](https://www.kogl.or.kr/info/licenseType4.do)
- 실제 역사 JSON은 날짜, 시가, 고가, 저가, 종가, 거래량을 반환했다. 조회 시점의 제공 범위는 2020-01-02~2026-12-02다. 공급처가 밝힌 시세 지연은 다음 영업일(T+1)이다. 조회 당시 최신 파일은 공급처 기준 12월 3일 18:12 KST 발행분이었다. 개별 봉의 정확한 시각과 지연 초, 종목별 역사 응답의 거래대금, 장중 현재가는 제공되지 않았다. /quotes는 최신 확정 종가를 반환한다. [시세 데이터 명세](https://aikstockdata.com/datasets)
- **Yahoo Finance/yfinance**는 자동 접근에 사전 명시 허가가 필요하다. **Naver Finance**는 공식 허가 조건과 finance.naver.com의 robots 전체 금지를 확인했다. **FinanceDataReader**는 국내 종목 기본 소스로 Naver를 호출하는 라이브러리다. 세 항목의 등록 상태는 비활성이며 해당 시세 URL에 자동 요청을 보내지 않았다. Yahoo의 KOSPI .KS와 KOSDAQ .KQ 형식은 입력 검증으로 확인했다. 실제 심볼 응답, 상장 상태와 보존 기간은 미확인이다. [Yahoo 약관](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) · [yfinance 문서](https://ranaroussi.github.io/yfinance/) · [Naver 약관](https://policy.naver.com/policy/disclaimer.html) · [Naver Finance robots](https://finance.naver.com/robots.txt) · [FinanceDataReader 소스](https://github.com/FinanceData/FinanceDataReader/blob/master/src/FinanceDataReader/data.py)
- 적격 키 없는 제공처에서는 1·5·15·30분봉과 시간봉을 확보하지 못했다. 한국주식데이터는 장중 시세를 배포하지 않으며, Twelve Data의 국내 거래소는 EOD와 유료 등급을 표시한다. 장중 데이터와 시세 지연 검증은 사용할 수 있는 별도 권한 및 실제 응답이 필요하다. [한국주식데이터 제공 범위](https://aikstockdata.com/en/api) · [Twelve Data 한국 거래소 목록](https://twelvedata.com/exchanges?country=South+Korea) · [KRX 공식 일봉 목록](https://openapi.krx.co.kr/contents/OPP/INFO/service/OPPINFO004.cmd)

## 유한 실행과 조회

~~~sh
dsv market-data providers
dsv market-data collect --root "$R13_PRIVATE_ROOT"
dsv market-data bars --root "$R13_PRIVATE_ROOT" --ticker 005930 \
  --start 2026-11-23 --end 2026-12-03 --limit 20
dsv market-data compare --root "$R13_PRIVATE_ROOT" --krx-root "$KRX_OPERATIONAL_ROOT" \
  --ticker 005930 --start 2026-11-23 --end 2026-12-03 --record
dsv market-data collection-status --root "$R13_PRIVATE_ROOT"
~~~

collect는 기본 등록 4종목을 확인하고 종료한다. 비교 종목까지 포함한 유한 검증은 --listing TICKER:MARKET을 최대 여섯 번 사용한다. 거래소는 등록 시 명시하고 공식 대조도 동일 거래소로 제한한다. 한 실행의 요청은 종목당 1회이며, 재실행 시 12시간 내 조회는 건너뛴다. 서버의 ETag와 Last-Modified가 제공되면 다음 요청에 사용한다. 429/5xx에는 Retry-After와 로컬 backoff 중 늦은 시각을 적용한다. 관측은 출처·종목·거래일로 중복을 막고 충돌을 별도 집계한다. 일봉 누락은 실제 공식 영수증과 대조해 확인한다.

기존 dsv-api에 --supplemental-market-root, --supplemental-read-token-env를 붙이면 /api/v1/market-data 아래에 로컬 인증 읽기 API가 열린다. KRX 대조에도 --supplemental-krx-root를 지정한다. /bars는 날짜, as_of(UTC 수집 시각 상한), 출처, 간격, 종목, 페이지를 지원한다. 공식 OHLCV는 기존 /api/v1/operational/stocks/{ticker}/ohlcv에서 조회한다. 보조 수집은 유한 실행으로 검증했다. 운영 R12와 기존 LaunchAgent는 그대로 실행 중이다.

## R12·R13 운영 통합

R12 수집이 끝나면 기존 계약으로 진입 마감 전에 새 예측을 먼저 봉인한다. 이후 최근 최대 10개 주간 저널의 성숙한 예측을 기존 resolve로 평가한다. 공식 가격 증빙이 부족한 결과는 보류하고, 완료된 평가를 다시 추가하지 않는다. 보존된 주간 저널은 원본으로 남는다. API publication에는 기존 배치 한도 내 최근 10개 저널을 함께 집계한다. 새 예측의 진입 마감 경과나 최신 원본 누락은 이미 기록된 예측에 대한 공식 평가를 막지 않는다. R13은 별도 수집 프로세스와 DB를 사용한다. 운영 API에서 보조 DB가 없으면 해당 조회가 503을 반환하고 R12는 계속 서비스한다.

보조 수집은 여섯 종목으로 고정한 로컬 유한 LaunchAgent에서 자료 발행 예정 시각 이후인 월~금 19:05 KST에 실행하도록 구성한다. 기존 12시간 여유와 ETag, 요청 한도, 서버 backoff를 이용한다. R12는 기존 08:05·08:20 KST 일정을 사용한다. 증분 수집과 로컬 비교만 허용했다. 상류 공공누리 제4유형에는 변경 제한이 있고 이 자료에는 AI유형 또는 학습 허가가 확인되지 않았다. 내부 비교는 원본 그대로의 수치 대조와 품질 집계 범위로 진행했다. 보조 자료를 가공해 특징이나 학습 Dataset을 생성하지 않았다. [공공누리 AI유형](https://www.kogl.or.kr/info/licenseTypeAi.do)

12월 5일 04:12 KST의 유한 실행은 12월 3일자 6행을 추가해 10,178행을 보유하게 됐다. 기존 10,172행은 동일했고 가격 충돌은 없었다. 같은 001620 제외 14행은 새 응답에서도 그대로였다. 이 행의 거래 정지는 2026년 4월 24일부터 5월 15일까지였고 변경상장·거래 재개일은 5월 18일로 공시됐다. 공급처가 남긴 4월 24일~5월 15일의 14개 행은 거래량과 시가·고가·저가가 0인 참조 종가 행으로 유지했으며 유효 OHLCV에는 포함하지 않았다. [거래정지 공시](https://spn.stockplus.com/news/api/v1/disclosure_views/koscom/456385) · [변경상장 공시](https://stock.mk.co.kr/news/disclosure/template/1021045)

확대 대조는 2022-01-03~2023-06-30의 기존 PIN 고정 KRX 역사 스냅숏 2,214건과 2026-10-01~12-04의 영수증 연결 운영 자료 252건으로 구성했다. 공통 2,466건에서 OHLCV 각 필드는 2,466/2,466 일치했다. 운영 영수증 대조에서 10월 1·2일은 보조에만 12건 있었다. 계보가 다른 공식 자료는 별도로 집계했다. 2020~2021년 추가 범위에는 6종목이 공통 496개 관측일에 각각 가격을 보유해 총 2,976행이 있었다. 제공처 관측일 합집합 기준으로 누락과 거래량 0은 없었다. 이 결과로 공식 달력과의 완전 일치나 기업행위 조정 여부를 확정하지 않는다. 기간상 장기 특성의 원천을 제공할 수 있지만 학습 자격은 확인되지 않았다.
