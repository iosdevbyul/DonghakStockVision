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
