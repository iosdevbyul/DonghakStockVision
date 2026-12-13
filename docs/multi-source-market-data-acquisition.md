# 무인증 시장 데이터 수집과 KRX 대조

2026-12-14 KST 운영 확인 기준. 공개 파일을 비공개 대조 경로에 추가했다. 기존 공식 KRX 수집, 2027년 1월 정책, 08:30 봉인, RF Legacy, 고정 R17 및 독립 미래 평가의 계약을 적용한다.

## 실제 자료와 권한

| 원천·접근 경로 | 계정 및 인증 | 실제 실행과 판단 |
| --- | --- | --- |
| KoreanStockData 날짜별 공개 CSV | 계정·키 없이 게시된 파일 | 명시된 날짜별 원본을 가져와 KOSPI 8종목의 OHLCV와 실제 거래대금을 읽었다. 출처 표시가 포함된 비공개 비상업적 대조에 한정했다. |
| KoreanStockData 기존 종목별 기록 | 계정·키 없이 게시된 파일 | 보존된 R13 기록은 기존 4/8 피어의 공통 OHLCV 172행에서 일치했다. 종목별 파일에서 거래대금은 확인할 수 없다. 공개 일별 CSV와 같은 FSC 계열이다. |
| FinanceDataReader 0.9.208 | 조회 원천에 따라 다름 | Python 3.12 격리 설치와 실제 호출 분기 확인. 국내 기본 경로는 네이버, Yahoo 지정은 Yahoo를 호출할 경로다. KRX 지정은 격리 실험에서 `ValueError`로 끝났다. 원천 시장 데이터 요청 0회. |
| PyKRX 1.2.10 | KRX 인증 경로는 일반 KRX 계정 로그인 | 격리 환경에서 기간별 `adjusted=False`와 날짜별 전체 시장 함수가 KRX 웹 POST로 향하는 것을 확인했다. 문서의 인증 범위에 따랐으며 실제 로그인·가격 요청 0회. KRX 웹 다운로드와 기존 OPEN API 종료의 계약은 별도다. |
| 네이버 금융 | 화면과 자동 수집 권한이 별도 | 데이터 제공자 약관에 따른 자동 수집·저장 권한을 확인하지 못했다. 시장 데이터 요청 0회. |
| Yahoo Finance / yfinance 1.8.0 | 코드 실행과 원천 이용 권한이 별도 | 격리 실행으로 Yahoo 쿠키 요청 경로를 확인했다. Yahoo가 자동 수집에 사전 허락을 요구하므로 실제 요청 0회. `.KS`는 KOSPI 매핑 후보이며 이번에 원천 응답으로 검증하지 않았다. |
| KRX 정보데이터시스템 공식 파일 | 공식 화면에서 다운로드, 파일 이용 권리는 개별 확인 | 이용안내에서 CSV·엑셀 다운로드를 확인했다. 별도 Source Owner 증빙과 PIN으로 원본 CSV를 등록하는 오프라인 경로를 추가했다. 실제 승인 다운로드 원본 0개. XLSX·ZIP은 이번에 구현하지 않았다. |
| FSC 공공데이터포털 | 직접 Open API는 키 필요 | 원천은 다음 영업일 13:00 이후 갱신으로 명시됐다. KoreanStockData와 독립 공급원으로 계산하지 않는다. 직접 시세 요청 0회. |
| KIS | 인증과 제공자 권한 필요 | 기존 어댑터를 비활성 후보로 유지했다. 인증 요청 0회. |

FDR·PyKRX·yfinance의 실제 함수 실행에서 외부 전송은 격리 프로브가 차단했다. 프로브는 함수가 선택한 원천과 자격 증명 분기를 확인했다. 승인된 실제 가격 요청과 HTTP 성공 횟수에는 포함하지 않았다. 설치 버전은 해당 격리 환경에서 확인했으며 운영 의존성에 추가하지 않았다. [FDR 공식 저장소](https://github.com/FinanceData/FinanceDataReader) · [PyKRX 공식 저장소](https://github.com/sharebook-kr/pykrx) · [yfinance 공식 저장소](https://github.com/ranaroussi/yfinance) · [네이버 이용약관](https://policy.naver.com/policy/service.html) · [Yahoo 이용약관](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html?.intl=us&.lang=en-US)

KoreanStockData의 공지 범위는 `/data/public/**` 자료의 출처 표시와 비영리 이용이다. 그 가격 원천에는 공공누리 제4유형과 제공기관의 재배포 조건이 함께 적용된다. 이 작업은 원본의 비공개 보관과 내부 수치 대조에 한정했다. 운영 모델 입력, 머신러닝 학습, 결과 가격 대체 및 파생 데이터 공개 권한은 확인되지 않았다. [공개 CSV 안내](https://aikstockdata.com/downloads) · [공급원 라이선스](https://aikstockdata.com/licenses/aiksd-public-1.1.txt) · [FSC 주식시세정보](https://www.data.go.kr/data/15094808/openapi.do) · [KRX 공식 다운로드 안내](https://data.krx.co.kr/contents/MDC/INFO/informationController/MDCINFO002.cmd)

## 가격·거래대금 실측

- 검증 기간 **2026-10-26~12-11**. 독립 PIN으로 검증한 공식 거래일 35일 중 공개 CSV가 있는 앞의 30개 연속 세션을 수집했다.
- 일별 CSV 본 수집 **30회 요청·30회 HTTP 200**, 필드 확인용 CSV 요청 2회, 카탈로그 조회 2회도 모두 HTTP 200이었다. 같은 2개 파일을 스키마 확인과 정식 영수증 수집에서 한 번씩 받았다. 원본 파일에는 전체 시장 83,331행과 KOSPI 27,292행이 있었다. 연구 비교 범위는 **8종목, 30거래일, 240관측**이다. 파일 응답 완료 시간 중앙값은 0.374초였다.
- 최초 및 마지막 원본 관측은 2026-12-13 15:16:45부터 2026-12-14 04:59:53 KST까지다. 이 시각은 실제 조회 완료 시각이다. 파일의 최초 게시 시각과 당일·익일 08:30 이전 이용 가능성은 확인되지 않았다.
- 대상 8종목은 `001060 001620 002020 003555 010100 066570 134790 136490`이다. 거래일·종목을 정렬해 가격과 거래대금 0원, 거래량 0주의 허용 오차를 적용했다. **전 항목이 240/240행에서 정확히 일치**했다. 종목별 30행, 불일치 0행, 각 필드 최대 절대 차이 0이다. 비교 Publication PIN은 `876f98b53edf72686969a34115ad34a73abbfc82d1bedad6de632a30bd68ed6e`다.
- 60세션 목표에는 30세션이 부족하다. 현물시장 구분은 KOSPI로 확인했다. 정규장·통합장 계약, 수정주가 및 기업행위 정의는 독립적으로 검증하지 못했다.
- 12월 7~10일 복구는 **0/32**다. 12월 14일 카탈로그 재조회에서도 시세 기준은 12월 4일이었다. 12월 7~11일의 공시·발행 기록은 시세 파일이 아니다. 해당 거래일에 파일 URL을 추정하여 요청하지 않았다.

공개 파일 원본과 SHA, Capture/Receipt PIN, 파일별 관측 시각, 공식 비교 원본의 Receipt PIN을 비공개 위치에 보관한다. 원본 가격이 다른 행은 불일치로 집계한다. 거래대금은 원본 값만 읽으며 값이 없는 칼럼은 결측 상태를 보존한다. 같은 FSC 원천의 두 접근 경로는 하나의 원천으로 본다.

## 실행 경로

`dsv market-data public-daily-capture`는 공개 제공자가 열거한 날짜와 독립 PIN이 있는 KIND 정규 세션의 교집합을 반환한다. 기본은 미리보기다. 실제 수집은 운영자가 `--execute --confirm-operator-authorization`을 함께 적용한다. 보관소에서 먼저 날짜를 예약하고 원본을 한 번 요청한다. 이 보관소에 이미 예약된 날짜는 건너뛰며, 응답 실패 시 배치를 멈추고 영수증을 남긴다. 제공자의 명시된 권리와 제한에 따라 보관소를 운영한다.

`dsv market-data official-file-import`는 별도로 받은 원래 KRX CSV를 읽는다. `krx_private_csv_comparison_approval_v1` 문서에 `operator_id`, `role=cross_validation`, `reviewed_at`, `downloaded_at`, `day`, 공식 페이지 `source_url`, 원본 `file`·`sha256`, `price_definition=krx_kospi_unadjusted_daily`, 비공개 이용 권리 증빙 `permission`·`permission_sha256`를 지정한다. 문서 외부의 독립 승인 PIN과 KIND 원본·출처·PIN을 함께 전달한다. 로그인, 파일 생성 승인 및 공식 사이트에서의 다운로드는 기존 제공 절차를 따른다.

`dsv market-data market-file-compare`는 날짜별 `--receipt YYYY-MM-DD:PIN`으로 원본과 정규화 결과를 재검증하고 공식 KRX만 비교 기준으로 읽는다. `migration-status --file-proof ... --file-proof-pin ...`으로 집계 결과를 기존 인증 전환 API의 publication에 첨부할 수 있다. 지표의 네 집계는 기존 투자 연구 Metrics와 Grafana의 **Keyless File Comparison** 패널에 연결된다. 권한·정의·시간 검증이 충족될 때까지 기존 운영 수집기로의 자동 전환이나 기존 가격 대체는 발생하지 않는다.

## 운영과 검증 상태

12월 14일 실제 운영의 최신 공식 KRX 거래일은 **12월 11일**, 저장 관측은 **41,265개**였다. R12 총 8건 중 H1 4건은 `DATA_UNAVAILABLE`, H5 4건은 `PENDING`이었다. 실제 이진 평가 0건으로 Accuracy는 `null`이며 R17 예측은 0건, 독립 평가 쌍은 0/320이다. 12월 14일 H5 결과가 확정되기 전이라 성숙 평가를 실행하지 않았다. 해당 가격을 승인된 공식 결과로 바꾸거나 기존 저널을 변경하지 않았다.

공개 파일 30일은 기존 연속 거래일 요구사항과 시간·이용 계약을 충족하지 않는다. Feature Hash나 모델 예측 출력의 차이는 미검증이다. 별도 적격 역사 Dataset, 신규 fit, Backtest, Gemma 실행은 각 0건이며 기존 포화 상태 `EVIDENCE_SATURATED`를 유지했다.

기존 8000 API 인증, Prometheus의 운영 스크레이프, Grafana 건강 상태를 실제 조회했다. 새 비교 증거를 연결한 인증 API·지표와 대시보드 표현식은 격리 환경에서 검증했다. 운영 서비스나 수집 스케줄을 갱신하는 작업은 수행하지 않았다. 보호된 자료, 기존 모델, Prediction ID, Forecast Hash 및 원본 저널을 보존했다.

최종 로컬 검증은 관련 테스트 20개, Architecture 39개, Ruff 검사·포맷, Strict Mypy, wheel·sdist 빌드를 포함한다. 테스트의 모의 전송과 위 공개 CSV의 실제 수신 결과를 구분했다.
