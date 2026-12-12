# R25 시장 데이터 공급원 전환과 운영 검증

기준일은 2026-12-13 KST다. 공식 KRX 일봉은 12월 11일까지 41,265개 저장됐다. 새 공급원의 권한과 제공 시각이 확인될 때까지 기존 KRX 공급 계약을 적용한다.

| 완료 조건 | 실제 상태 |
| --- | --- |
| 신규 공급원 선정 | 한국투자증권을 1순위 검증 후보로 선정했다. 계정별 시세 이용 권한, 적재 허용 범위, 비용, 한도 및 공개 시각은 미확정이다. |
| 공급원 호환성 | 저장된 보조 시세와 공식 KRX의 공통 OHLCV 172/172행 일치. 거래대금을 포함한 대조 가능 행 0개. |
| 12월 7~10일 복구 | 확인 완료, 복구 0일·0행. 기존 KRX의 추가 요청 승인과 대체 공급원의 적격 원본이 필요하다. |
| 실제 예측 및 성능 | R12 H1의 기존 4건은 `DATA_UNAVAILABLE`. H5의 기존 4건은 `PENDING`. 신규 R12/R17 예측·평가 0건, 정확도 `null`. 독립 평가 0/320 슬롯. |
| 2027년 운영 | 1월 4~28일 19세션을 후보로 검증했다. 활성 운영 달력·공급 계약 갱신 대기. |
| 지속 연구 | R24의 `EVIDENCE_SATURATED` 유지. 신규 적격 성숙 경험·역사 Dataset 0개. fit·Backtest·Gemma·신규 연구 실행 각 0회. |
| 운영 API와 모니터링 | 운영 8000의 기존 건강 상태와 인증 조회 확인. 실제 publication을 사용해 R25 API를 격리 검증했다. R24/R25 운영 설치와 Prometheus·Grafana 기동은 승인 대기. |
| 설치 및 롤백 | wheel·sdist 격리 설치와 R24 패키지로의 격리 롤백을 확인했다. |

## 공식 종료 일정과 후보

KRX는 2026-12-25부터 기존 OPEN API 키 신규 발급과 연장을 중단하고 2027-01-29까지 기존 서비스를 제공한다고 공지했다. 현재 계정 문서의 만료 시각은 2027-09-29 00:00 KST다. 서비스 종료일과 계정 만료일은 각각 검증하며, 서비스 종료 이후에는 기존 KRX를 적격 요청 대상으로 표시하지 않는다. 수집 런타임의 종료 차단은 R24에서 검증됐으며 해당 버전의 운영 반영은 대기 중이다. [KRX 종료 공지](https://openapi.krx.co.kr/contents/OPP/MAIN/main/index.cmd), [KRX 이용약관](https://openapi.krx.co.kr/contents/OPP/INFO/OPPINFO002.jsp)

| 공급원 | 공식 문서에서 확인한 내용 | R25 판정과 남은 확인 |
| --- | --- | --- |
| 한국투자증권 Open API | 주식기간별시세 `FHKST03010100`, KRX 시장 `J`, 일봉 `D`, 원주가 `1`. 종목별 최대 100행. OHLCV와 `acml_tr_pbmn` 거래대금, 기업행위 표지 제공. | 8개 종목에 한정한 1순위 비교 후보. 동일 조건에서 8회 요청, 12월 11일 KOSPI 934종목 규모의 일괄 대체에는 이 종목별 엔드포인트로 약 934회 필요. 계정별 비용·한도·가격 보관과 학습 권리·공개 시각 미확정. |
| 공공데이터포털 금융위원회 주식시세정보 | 거래일·시장·종목 조건, 페이지 조회, OHLCV·거래대금 제공. 상세 안내의 기준일 시세는 다음 영업일 13:00 이후 제공. | 기존 08:30 KST 봉인에 사용 불가. 원주가·기업행위·이용 역할, 계정·한도·비용 및 실제 수신을 확인한 뒤 역사 대조 또는 결과 확인 범위를 개별 검토. 게시된 공공누리 제4유형 조건 적용. |
| KoreanStockData | 기존 R13 저장 데이터에 OHLCV가 있으며 거래대금이 없다. 공개 라이선스는 비공개 비상업적 비교 용도와 FSC 가격 출처를 명시한다. | 저장된 원본의 비공개 비교에 한정. 같은 FSC 계열 자료를 독립 검증으로 이중 계산하지 않는다. 종목 범위·장 구분·최초 공개 시각 미확정. |
| KRX 데이터 마켓플레이스 | 상품·계약별 이용 조건과 데이터 제공 체계가 있다. | 거래소 직접 공급 후보. 실사용 상품, OHLCV·거래대금의 시점과 정밀도, 비용·한도, 학습·보관 권리가 명시된 별도 조건 확인 필요. |

[한국투자증권 개발자 포털](https://apiportal.koreainvestment.com/apiservice), [한국투자증권 공식 주식기간별시세 예제](https://github.com/koreainvestment/open-trading-api/blob/main/examples_llm/domestic_stock/inquire_daily_itemchartprice/inquire_daily_itemchartprice.py), [금융위원회 주식시세정보](https://www.data.go.kr/data/15094808/openapi.do), [공공누리 이용 조건](https://www.kogl.or.kr/info/licenseType4.do), [KoreanStockData 라이선스](https://aikstockdata.com/licenses/aiksd-public-1.1.txt), [KRX 마켓 데이터 이용안내](https://data.krx.co.kr/contents/MDC/INFO/informationController/MDCINFO003.cmd)

기존 공급자가 유효하고 승인된 원본을 제공하는 동안 기존 수집 경로로 유지한다. 승인된 후보 시세는 별도 보관소에서 비교할 수 있다. 인증 오류, 요청 제한, 전송·파싱 실패에는 보관한 상태와 실제 원본을 점검한다. 운영 입력의 전환에는 계정별 사용 권리, 정규장·기업행위·무거래 정의, 공식 달력, 공통 시세와 Feature 검증, 실제 08:30 이전 수신 확인 및 별도 운영 승인이 필요하다. 자동 대체, 공급원 혼합, 운영 모델 재학습은 실행하지 않는다. 종료된 공급원은 애플리케이션 롤백 이후에도 호출 대상으로 복원하지 않는다.

## 보관 원본 대조와 실제 예측

2026-10-01~12-11의 기존 수집 원본을 읽어 대상 8종목을 확인했다. 비교 허용 오차는 가격·거래대금 0원, 거래량 0주다. 거래일·종목·원주가를 정렬했고, 값이 없는 항목의 차이는 `null`로 기록했다. 비교는 공식 운영 원본의 Source Receipt 연결을 사용했다.

| 종목 | 공통 OHLCV | 일치 | 불일치 | 거래대금 공통 | 보조에만 있음 | KRX에만 있음 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 001620 | 43 | 43 | 0 | 0 | 2 | 1 |
| 002020 | 43 | 43 | 0 | 0 | 2 | 1 |
| 010100 | 43 | 43 | 0 | 0 | 2 | 1 |
| 066570 | 43 | 43 | 0 | 0 | 2 | 1 |
| 001060 · 003555 · 134790 · 136490 | 0 | 0 | 0 | 0 | 0 | 각 44 |
| 합계 | 172 | 172 | 0 | 0 | 8 | 180 |

공통 시가·고가·저가·종가·거래량의 필드별 최대 절대 차이가 모두 0이다. 보조에만 있는 값은 10월 1·2일이다. 대상 4종목의 12월 11일 값은 공식 KRX에만 있다. 두 저장소에 12월 7~10일 값이 없었다. 마지막 R13 스케줄 기록은 12월 11일 19:05 KST에 6종목을 확인했고 저장 증분이 0이었다. R13 저장소의 관측 10,184개 중 최신 거래일은 12월 4일이다. 출판 산출물 PIN은 `124cee00aa4ae0d2e16273e881c725349b370e0e3a6d0aee2579452ba1b50be1`이다. R25에서 승인 없이 시도한 외부 시세 조회, 추가 인증 시세 요청, 실제 신규 공급원 관측은 각각 0이다.

이 표본은 종목별 최소 60개 공통 세션과 8개 Peer의 계약을 충족하지 못했다. 전체 Feature 벡터, Feature Hash, 거래대금이 필요한 Peer 입력, 고정 모델의 상승 점수·방향과 최초 공개 지연은 `null`이다. 적격 원본을 받으면 기존 RF Legacy와 R17 고정 체크포인트에서 공통 날짜·종목에 대해 모델별 Feature 해시, 비결측률, Peer·정규장 일치, 점수 차이 및 방향 차이를 재현한다. KIS 대조기의 60행 검사는 가격 대조의 최소 조건으로 사용하며 공식 달력의 연속 세션을 별도로 검증해야 한다.

R12 H1의 12월 7일 진입·8일 평가 종가가 없고, H5의 결과일은 12월 14일이다. 12월 11일 공식 원본 934개가 수집됐지만 연속 입력 부족으로 `direction_r12_no_eligible_ticker`가 유지됐다. 기존 8건의 Prediction ID·봉인·모델, R17 연구 등록과 80세션 독립 평가의 PIN `dc4386889ef51ddd3605772ae1509355890652391444e6bac2e6f0397a15f01c`를 보존했다. 공급원 변경 전에도 08:30 KST에 예측 봉인이 끝나야 한다. 다음날 13:00 이후 제공되는 공급원으로 예측하려면 실제 입력 이용 가능 시각에 맞춘 별도 사전 계획이 필요하며, 이번 변경에는 기존 예측 계약 변경을 포함하지 않았다.

추가 12종목은 기존 프로젝트 승인 범위는 있으나 Source Owner 이용 권리와 독립 PIN이 확인되지 않아 열지 않았다. H20의 기존 636행 및 보존된 연구 결과, R24의 기존 감독 연구 Head `c81eaed66d23e932a2b6b03b2bd3b268f7b10f139009182d8747990e1cecfaa2`를 이어받았다. 적격 신규 근거가 없어 새 반복 학습을 실행하지 않았다. [R24 중단·복원과 결과](r24-production-readiness-continuous-learning.md)

## 검증 절차와 운영 반영

한국투자증권 계정 보유자와 Source Owner는 실제 계약과 자료 적재·비공개 대조 범위부터 검토한다. 그 뒤 별도 보관소에 `r25_kis_private_comparison_approval_v1` 문서와 PIN을 보관한다. 문서는 `operator_id`, `capture_root`, `covered_symbols`, `start`·`end`, `reviewed_at`·`expires_at` (시간대 포함), `roles`, `private_capture`, `app_key_sha256`, `market_reference` (`KOSPI/KRX`), `daily_request_limit`, 그리고 `provider_terms`·`provider_permission` 각각의 비공개 절대 경로와 SHA-256을 지정한다. 비교에는 `cross_validation` 역할이 필요하다. 이 승인과 PIN은 실제 제공자 권리를 증명하는 파일에 연결한다. 명령은 운영자 확인 후 별도 보관소에 종목별 단일 요청을 예약한다. 실제 계정 한도와 프로젝트 상한 중 더 작은 값을 설정한다. 같은 계정은 승인서를 갱신해도 같은 보관소를 사용한다.

기존 비공개 사용자 환경에서 `DSV_KIS_APP_KEY`, `DSV_KIS_APP_SECRET`, `DSV_KIS_ACCESS_TOKEN`을 공급한다. 토큰 발급과 갱신은 제공자의 기존 절차를 따른다. 실제 요청은 예시의 미리보기에 `--execute --confirm-operator-authorization`을 둘 다 추가한다. 실패도 예산에 반영하며 자동 재시도하지 않는다. 유효한 JSON 응답 본문과 SHA, 실제 요청·응답·최초 관측 시각, 정규화 PIN을 별도 저장한다. 제공자 자체 게시 시각이 없으면 `null`을 유지한다.

```sh
dsv market-data candidate-capture --root "$candidate_root" \
  --grant "$owner_grant" --grant-pin-file "$owner_pin_file" --ticker 001620

dsv market-data candidate-compare --root "$candidate_root" \
  --grant "$owner_grant" --grant-pin-file "$owner_pin_file" --krx-root "$krx_root" \
  --receipt "001620:$independent_receipt_pin" --output "$candidate_comparison"

dsv market-data migration-status --root "$supplemental_root" --krx-root "$krx_root" \
  --start 2026-10-01 --end 2026-12-11 --output "$migration_publication"
```

각 출력 파일은 최초 생성한다. 검토한 KIS 대조 파일과 별도 PIN이 있으면 `migration-status`에 `--candidate-proof`와 `--candidate-proof-pin`을 함께 사용한다. 운영 API는 기존 8000의 등록 실행 인자에 `--provider-migration-publication "$migration_publication" --provider-migration-publication-sha256 "$migration_pin"` 및 기존 R24 Publication 인자를 붙일 수 있다. `GET /api/v1/market-data/migration`은 읽기 전용 루프백 및 인증 경계를 사용한다. 인증 200, 미인증 401, PIN 오류 503을 검증한다. 기존 R12/R17, R13 및 R22~R24의 인증을 각각 적용한다.

활성 운영 달력은 2026-12-31까지이며 12월 30일이 마지막 거래 세션이다. 2027년 1월 4~28일의 19개 원본 세션은 공식 KIND 월별 증거와 보존된 휴장 근거를 대조한 구간이다. 1월 29일 원본의 다음 정기 수집은 서비스 종료 후이므로 포함하지 않는다. 운영 적용 시 월별 KIND 원본·정규화 PIN, `operator_full_market_calendar_v2` 및 독립 운영 정책 PIN을 검증한다. 기존 매일 08:05 KST와 조건부 08:20 재시도 및 제공자 한도를 유지한다. 이전에 승인받은 12월 7~10일 요청은 날짜별 예산을 이미 소비했으며 이 명령으로 되살리지 않는다. [기존 운영 달력 및 휴장 근거](r20-1-operational-recovery-research-activation.md), [KRX 공식 시장 달력](https://kind.krx.co.kr/common/stockschedule.do)

운영 반영은 기존 DonghakStockVision API 등록과 런타임·실행 명령·publication PIN의 비공개 스냅샷을 먼저 보존한다. 기존 서비스의 등록 실행 경로와 모든 인자를 보존한 상태에서 추가 인자로 격리 검증하고, 승인된 8000 서비스에서 한 번 재시작한다. Health 200과 기존 인증 경로 200·미인증 401 및 예측 ID의 일치를 확인한다. 이상이 있으면 동일 서비스 등록의 이전 환경과 명령·PIN을 복구한 뒤 Health를 재확인한다. 데이터 DB·예측 저널은 교체하지 않는다.

```sh
"$staged_python" -m pip install --no-index --no-deps --force-reinstall "$verified_wheel"
"$staged_python" -m pip check
curl --fail --silent http://127.0.0.1:8000/api/v1/health
docker compose config --quiet
```

운영 8000은 기존 Health와 인증 R12/R17·KRX 진단이 200이었다. Prometheus 9090과 Grafana 3000은 연결 거절이었으며 Docker 데몬은 중지 상태였다. 기동 승인 후 기존 Compose에서 loopback 바인딩과 인증 파일을 검증하고 `docker compose up -d prometheus grafana`로 실행한다. 모니터링의 실제 scrape·Grafana 패널은 기동 후 검증 대상이다. 정기 연구 실행 설정을 변경하거나 새 무인 스케줄을 등록하지 않았다. [기존 모니터링 구성](observability.md)

격리 환경에서 Python 3.12용 wheel과 sdist를 설치하고 각각 CLI와 `pip check`를 통과했다. 같은 환경에 병합된 R24 wheel을 다시 설치해 R24 지표 설정이 복원되고 R25 인자가 제거됨을 확인했다. Ruff와 Strict Mypy, 아키텍처 및 관련 회귀 테스트 결과는 PR 검증 기록에 포함한다.

Final Test, Protected Q3, 시간순 검증, Source/Dataset/Plan PIN, 보관된 예측과 결과, 운영 모델을 보존한다. 공식 릴리즈 태그와 운영 전환은 적격 원본·권한·실행 증거 및 별도 승인을 확인한 뒤 진행한다.
