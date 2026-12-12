# R24 운영 준비와 연속 학습

## 현재 상태

| 항목 | 확인 결과 |
| --- | --- |
| 공식 데이터 공급 | 2026-12-11 원본 934관측 정상 저장. 12월 7~10일 복구 시도 4회에서 새 관측 0개 |
| 기존 미래 예측 | R12 H1 원본 부족 4건, H5 Pending 4건. 성숙 이진 평가 0건, Accuracy null |
| 독립 미래 검증 | R17 실제 발행 0건, 공통 0/320, `OBSERVING` |
| 감독 연구 | 같은 R24 PIN에서 중단·재개. 실제 전략 검증 1건, fit 1회, Gemma 0회 |
| 연구 성능 | 청산 대기 전략 손실, 점수 보정 개선 기준 미충족 |
| 운영 읽기 및 모니터링 | 기존 8000 운영 조회 정상. R24 읽기, 인증, 실제 지표의 격리 검증과 운영 배포는 별도 |
| 릴리즈·상시 연구 | 검토용 패키지와 운영 가이드를 준비했다. 정식 릴리즈와 24시간 무인 연구는 승인 대기 |

기준 main은 `95781df3c0f2e4749ef2727cf56913b0e697090e` (#284)다. 기존 수집, R12/R17 인증, 독립 평가 일정 및 H1/H5 모델은 보존했다.

## 공식 KRX 공급과 승인

12월 12일 08:05 KST 자동 수집은 HTTP 200, 본문 54,386바이트, 응답 1.596초, 검증 934관측, 신규 DB 저장 934관측이었다. 08:20에는 같은 원본에 재요청하지 않았다. LaunchAgent는 총 16회 실행, 마지막 종료 코드 0이었다. 검증된 DB는 12월 11일, **41,265관측**까지다.

- 원본 SHA-256 `2f20038f0c30ab29499327c39336627ffb2de0bcb22d5ac01da26abc635e06f7`
- Capture PIN `8c90b651577a5e4c1dd123c07a40a0592cfc3f56e99a89b89fa21dfa66f5ba4b`
- 저장 Batch PIN `0a99d57f46570596fba7e67963f1913c1b8fb771effcb9b623070782f477c534`

기존 v2 정책의 `operator_id`는 로컬 수집 운영자를 가리킨다. 이 계약의 복구 승인은 이미 검증한 외부 KRX 원본 세 가지와 같은 운영자, 부모 정책 PIN 및 과거 두 실패 Capture PIN을 연결한다. 별도 서명 리뷰가 필요한 미래 신호·주문 계약과 달리 이번 복구는 private capture에 한정된다. 기존 계정의 권한 문서와 동일 자격 증명 바인딩을 검증했다. 프로젝트 소유자가 이전에 승인한 네 날짜와 날짜별 1회 범위를 기존 `operator_krx_transport_recovery_v1`으로 실제 등록했다. 독립 PIN `1d2e21a5537f9e7cc880dc9ab56bcbb08b2ce384a266391a16cc272bd78a8d93`은 기존 신뢰 디렉터리에 보관했다. 승인 만료는 12월 16일 00:00 KST이며 네 날짜의 일회성 예약은 아래 요청으로 소진됐다.

| 원본 거래일 | 12월 12일 요청 시작 KST | 경과 | 결과 | 새 관측 | Capture PIN |
| --- | --- | ---: | --- | ---: | --- |
| 12-07 | 14:38:44 | 20.051초 | ReadTimeout | 0 | `8133d5b38a89175436b91fde31ad425c26deedcbe7df29181ff81d1313d10fe4` |
| 12-08 | 14:39:05 | 20.335초 | ReadTimeout | 0 | `5ad60c761c3e4da577c8fc71ec26ac53d23a6cb549d320aee1a5dfb0511364d0` |
| 12-09 | 14:39:28 | 20.057초 | ReadTimeout | 0 | `3fc097768e9d63071e68a245a1e1924e6557edc787410029bfde6466594d4d65` |
| 12-10 | 14:39:49 | 20.086초 | ReadTimeout | 0 | `f696121fa8c0098024c6aef0169dfc2a7e7992943d1d13546f551cae6d71c8d4` |

모든 복구 실패의 HTTP 상태는 미수신, 본문 0바이트, 가격 검증 미실행, 저장 Batch PIN 미발행이다. 빈 본문 SHA-256은 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`다. 같은 날 자동 성공 1회와 복구 요청 4회로 로컬 한도 8회 중 5회를 사용했다. 새 기록에서는 Connect, Write, Pool Timeout이나 HTTP 인증 오류가 관측되지 않았다. 운영 Python의 기존 CA 검증으로 DNS가 돌려준 IPv4 두 주소 모두 TCP 및 TLS 1.3 연결에 성공했다. IPv6 주소는 반환되지 않았다. 운영 HTTPX는 0.28.1, 환경 프록시 미사용(`trust_env=False`), 리다이렉트 미사용, 응답대기 상한 20초다. LaunchAgent가 넘긴 환경 변수 이름에는 프록시·TLS 재정의가 없다. 운영 OpenSSL과 시스템 Python OpenSSL 버전은 달랐다. 일반 연결 검사는 HTTP 0회였으며 해당 과거 원본에 응답을 주지 않은 제공자 내부 원인은 미확정이다. 시간 설정은 유지했다.

인증키 발급과 서비스별 활용 승인은 KRX의 권한이다. 프로젝트 운영자는 로컬 수집 작업과 비공개 보관 범위를 검토·등록할 수 있다. PIN은 원본과 검토 기록을 묶는다. 추가 12종목의 H1/H5 평가 권한은 프로젝트 소유자가 범위를 지정했다. 현재 확인한 수집 계약은 private capture용이고, 기존 역사 Owner의 `source.pin`, `snapshot.pin`, `dataset.pin` 및 원본 DB SHA는 기존 종목·기간·역할만 재현한다. 추가 12종목의 승인된 원본과 독립 등록 파일을 확인하지 못했다. 신규 12종목 가격 접근 및 평가 0건이다. 원본 관리자는 해당 기간·종목·평가 역할을 담은 요청과 자체 원본의 이용 근거를 제공하고 기존 `dsv autonomous-research prepare`로 분리 등록할 수 있다. [기존 역사 등록 절차](r20-1-operational-recovery-research-activation.md), [KRX 서비스 이용 방법](https://openapi.krx.co.kr/contents/OPP/INFO/OPPINFO003.jsp), [KRX 이용 약관](https://openapi.krx.co.kr/contents/OPP/INFO/OPPINFO002.jsp)

### 수집 달력 및 서비스 종료

기존 운영 달력 증거는 2026-12-31까지이고 마지막 거래 세션은 12월 30일이다. 계정 정책 만료는 2027-09-29 00:00 KST다. KRX는 **2026-12-25부터 기존 OPEN API 키 신규 발급과 연장을 중단하며, 2027-01-29까지 서비스를 제공**한다고 공지했다. 기존 코드는 계정 만료와 서비스 종료를 읽기 응답에서 분리하고, R24 코드의 수집 검증은 종료일 이후의 기존 제공자 요청을 거절한다. 이 변경은 운영 런타임 배포와 별도로 검증했다. [KRX 종료 공지](https://openapi.krx.co.kr/contents/OPP/MAIN/main/index.cmd)

월별 KIND 원본·정규화 PIN과 보존된 공식 휴장 근거를 다시 검증했다. 기존 일정을 기준으로 2027-01-04~01-28의 19개 원본 세션이 새 운영 달력 후보이며 수정 독립 계획과 일치한다. 1월 29일 거래 원본은 다음 정상 수집 시각이 기존 API 종료 이후다. 운영 반영에는 공식 휴장 보정이 적용된 v2 일정과 기존 증거의 이어받기, 별도 운영 정책 PIN이 필요하다. 기존 운영 달력 및 과거 계획은 유지했다.

대체 공공데이터포털의 주식시세는 기준일 다음 영업일 **13:00 이후** 공개되므로 현재 R12/R17의 08:30 봉인 마감을 충족하지 못한다. 자료의 이용·가공 조건과 공공데이터포털 서비스 사용권도 별도 검증 대상이다. 새 소스나 새 마감 계약은 사전 검증이 필요한 별도 결정이다. [금융위원회 주식시세정보 명세](https://www.data.go.kr/data/15094808/openapi.do)

## 연속 연구와 실제 검증

R24는 기존 R19의 증거 계보와 R23 고정 연구를 읽기 전용 확인한 후 별도 사전 계획을 봉인한다. 후보의 Trigger는 R23 결과에 실제 기록된 미체결 청산과 보정 이후 상승 Recall 하락이다. 실행기는 기존 가상 원장, 가격·저널 검증, 분류 평가, Compute Coordinator를 그대로 활용한다. 같은 Run ID에서 완료 Backtest나 fit을 다시 수행하지 않는다. 독립 미래 입력이나 평가 전용 새 자료를 학습으로 가져오는 Action은 등록하지 않는다.

| Action | 실제 실행 형태 | 결과 |
| --- | --- | --- |
| R19 Memory 확인 | 선행 독립 Plan/Head 대조 및 보존된 R19 자료의 282회 예측·평가와 5회 신규 fit 조회 | 재학습 0회 |
| R23 원본 검증 | 학습 및 평가 집단, 실제 OHLCV, 예측 Seal, 저장된 기준 모의검증 및 실패 근거 확인 | 기존 결과 재사용 |
| 예정 청산 대기 | R17 H1 동일 가중, 실제 종가와 거래량으로 예정일 이후 최대 2개 세션. 포지션이 남으면 다음 기회 건너뜀 | 신규 Backtest 1건 |
| 클래스 균형 보정 | 앞선 R16 선택 구간의 성숙 점수·라벨 527행에서 Logistic Regression, 단일 스레드 및 기존 Compute Lease | 신규 fit 1회, 평가 1,020행 |
| 기존 특징 제거, 앙상블, H20 연구 | 기존 연구 실행기와 PIN 경로 보존 | 이번 R24 순환에서 신규 실행 0건 |

기존 동일 가중 전략은 첫 미체결에서 종료 수익률이 null이었다. 같은 R17 H1 진입 정책과 기본 비용에서 2세션 청산 대기를 적용했더니 실제 저거래량 청산 2건을 완료했고, 포지션이 남아 기회 2건을 건너뛰었다. **66거래일 −3.255%, 최대 낙폭 3.354%, 완료 144거래, Turnover 10.42배, 비용 ₩233,769, 일평균 배정 8.38%**였다. 같은 구간의 현금은 0%였다. 결과를 보고 이미 노출된 기간에서 추가 청산 조건을 탐색하는 대신 적격 새 평가를 기다리기로 기록했고, 독립된 방향 문제인 Recall 하락을 다음 Action으로 처리했다. 체결은 해당 세션의 1% 거래량 한도를 검증하고 대기 중에는 실제 종가로 평가했다. 원래 연구의 청산 실패 및 미확정 수익률은 보존했다.

| H1 R16 평가 1,020 이진행 | 고정 점수 | 클래스 균형 보정 |
| --- | ---: | ---: |
| 정답 / 오답 | 533 / 487 | 532 / 488 |
| Accuracy | 52.25% | 52.16% |
| Balanced Accuracy | .5158 | .5223 |
| AP | .5084 | .5084 |
| Brier | .24917 | .24992 |
| 상승 Recall | 35.17% | 53.99% |
| 상승 오탐률 | 32.02% | 49.53% |

BA 개선 .0065 및 FPR 증가 .1751로 기존 개선 기준을 통과하지 못했다. 클래스 균형 보정은 R23의 상승 Recall 붕괴의 후속 가설을 검증했다. 실제 시장 일반화 근거는 아직 없다. H20은 기존 636행에 대한 RF/Logistic Regression 결과와 선행 코호트 각각 7개의 비중첩 앵커를 재사용했다. 새 사전 투자 가능 Universe가 확보될 때까지 H20 가상 포트폴리오는 미확정이다.

- R24 Plan PIN `5e0b5640c533e4bb54d5d77b12e7d6685872f38d3613b0eeec56e024fe7119ce`, 중단 Head `332eb81e0423ad1becb23967cc55fe890820d82ed7494440b6424412564b361f`, 완료 Head `c81eaed66d23e932a2b6b03b2bd3b268f7b10f139009182d8747990e1cecfaa2`
- Backtest 산출물 PIN `30cac1871e6f70a870f96b15e96a8d8c3acbe15a9a0afb03aeecf20f67ae8d5e`, 보정 checkpoint PIN `7219e39a708c2ec3445825b436c90c430551f0c3489a4aa7d73ca0198456b836`
- 익일 새 독립 결과가 없어 `EVIDENCE_SATURATED`로 종료했다. 중단 7.539초, 재개 9.552초, 총 17.090초. CPU 총 15.524초, 최고 Python RSS 208.6 MiB. 실제 fit 0.108초. Lease 요청·획득·반환 각 1회, Gemma 호출 0회. 60분 감독 상한을 등록했고 같은 평가 자료의 반복 실행을 피하기 위해 조기 종료했다.
- 확인 시 가용 저장 공간 약 208GiB, 운영 데이터 36MiB, 수집 원본 6.0MiB, R12 연구 저널 및 관련 파일 2.1MiB, R24 산출물 76KiB. 런타임과 기존 롤백 사본은 각각 12MiB, 11MiB다. 증거와 롤백 파일은 보존한다.

## 미래 평가와 운영 API

12월 11일 원본으로 정기 인계·publication을 실제 수행했다. R12는 누락된 연속 입력 때문에 `direction_r12_no_eligible_ticker`를 반환했고 신규 예측 0건이었다. 과거 H1 4건의 12월 7일 진입가와 12월 8일 결과가가 없어 원본 부족이며, H5 4건은 12월 14일 결과 기준 Pending이다. 기존 R12 예측 저널 Head `4cbb51d34cc382e607ee4e94531f626d9209e589d2fefda0961f7f1706d27b3d`와 등록 계약을 보존했다. R17 등록 `974633826a09be5b549ec15f4555afd89c777a46c3c3e6468be1dd2c20bc76d4`, 실제 예측 0건, 고정 계획 `dc4386889ef51ddd3605772ae1509355890652391444e6bac2e6f0397a15f01c`를 확인했다. 12월 14일 기준일부터 시작되는 계획은 320개 평가 슬롯과 학습 자격 false를 유지한다.

기존 운영 `127.0.0.1:8000`의 Health, 인증 R12/R17 및 KRX 진단은 200이었다. R24는 기존 투자 연구 GET 응답을 확장해 보존된 연구 스냅샷의 생성 시각, 연구 상태, 모델 fit·Backtest·Lease 수, 남은 예산과 현재 수집 상태를 제공한다. 추가 `GET /api/v1/research/investment/metrics`는 같은 인증 경계에서 고정 label 값만 노출한다. 출판 시점 성능과 현재 운영 상태를 따로 표시한다. 새 경로를 운영 서버에 연결하려면 기존 서비스의 설치 및 재시작이 필요하다. 기존 운영 권한 범위의 확인을 요청했으며 작업 검증은 격리 환경에서 했다.

Prometheus 9090과 Grafana 3000의 운영 연결은 성립하지 않았다. Prometheus의 기존 자체 지표 수집과 Compose를 유지하고, 로컬 인증 scrape 예제 및 기존 Grafana provisioning의 다섯 운영 패널을 추가했다. 운영 모니터링 서비스를 새로 기동하지 않았다. [모니터링 설치와 확인](observability.md)

## 수동 운영 가이드

기존 API·학습 extras와 고정 wheel/sdist 버전을 선택한다. 자료 원본과 권한·PIN·런타임 디렉터리를 분리하고 Credential의 환경 변수 이름 및 파일 접근권을 기존 설정에서 유지한다. PIN은 SHA 무결성 증거이며 인증키나 권한을 대신하지 않는다. 신규 운영 요청과 연구는 각 목적의 사전 승인을 사용한다. [기존 수집 운영 가이드](r20-1-operational-recovery-research-activation.md)

```sh
# 읽기 전용. 현재 승인 소유자, 실제 부모 정책, 날짜 및 실패 영수증을 대조
dsv krx-scheduler recovery-authority --config "$config" --config-pin "$config_pin" \
  --recovery-operator "$owner" --recovery-expires "$expires_with_zone" \
  --recovery-scope-date "$trade_date"

# 기존 운영자 검토 확인 시에만 로컬 승인서를 등록
dsv krx-scheduler recovery-authority --config "$config" --config-pin "$config_pin" \
  --recovery-operator "$owner" --recovery-expires "$expires_with_zone" \
  --recovery-scope-date "$trade_date" --apply --confirm-operator-authorization \
  --recovery-authorization "$grant" --recovery-authorization-pin "$grant_pin"
dsv krx-scheduler recover-date --config "$config" --config-pin "$config_pin" \
  --recovery-date "$trade_date" --recovery-authorization "$grant" \
  --recovery-authorization-pin "$grant_pin"
```

`recover-date`의 명령은 기본 미리보기다. 실제 승인된 날짜만 기존 `--execute --allow-network --confirm-operator-authorization`을 추가한다. 이번 네 날짜는 이미 예약을 소비했다. `dsv krx-scheduler diagnose`는 실제 수집 상태, 최신 원본, 예산을 읽는다. 성공한 새 원본만 기존 수집 후 자동 결과 인계 경로에 들어간다.

```sh
dsv production-research plan --root "$research" --plan-pin "$plan_pin" \
  --request "$retained_r23_reference" --request-pin "$request_pin"
dsv production-research run --root "$research" --plan-pin "$plan_pin" --seconds 1200 --pause
dsv production-research status --root "$research" --plan-pin "$plan_pin"
dsv production-research run --root "$research" --plan-pin "$plan_pin" --seconds 1200
dsv production-research publish --root "$research" --plan-pin "$plan_pin" --output "$report"
```

참조 요청 JSON은 봉인된 R23 연구 `root`, `pin`, `head`를 지정한다. `--pause`는 첫 Action 뒤 멈춘다. 전경 실행에 Ctrl-C를 보내면 현재 저널에 중단 상태를 남긴다. 다음 실행은 같은 루트와 PIN을 사용한다. 피팅 시작만 보존되고 체크포인트가 없다면 자동 재피팅을 막고 검토가 필요하다. API에는 기존 `--investment-publication` 옵션과 별도로 `--continuous-operations-publication` 및 `--continuous-operations-publication-sha256`을 지정한다. 기존 `research:read`와 loopback을 유지한다.

향후 무인 연구의 준비 단위는 일회성 감독 명령과 실제 새 승인 근거의 도착 확인이다. 최대 누적 3,600초, 신규 fit 1회, Backtest 1회, Gemma 0회, fit 스레드 1개, 기존 호스트 메모리·디스크·온도 guard를 사용한다. 일정 등록 및 반복 권한은 별도다. 기존 운영자 서비스의 복구는 이전 설정·Python 설치 사본에서 서비스 명령을 되돌리고 Health와 R12/R17 저장 PIN과 게시 경계를 다시 검증한다. 동일 소스와 종료 이유가 유지되는 동안 연구 재실행은 기존 결과를 반환한다. 매수·매도, 모델 자동 승격, Final Test·Protected Q3·미승인 2024·R13 학습 입력 사용은 0건이다.

## 검증과 복원

관련 수집·권한·API·연구·Architecture 검증은 101건 통과했다. 최종 변경의 Architecture와 신규 기능 검증은 45건 통과했다. Ruff lint·format 및 Strict Mypy도 통과했다. wheel과 sdist를 별도 Python 환경에 인터넷 없이 설치했고 CLI와 `pip check`를 확인했다. 임시 서비스 경로를 두 빌드 사이에서 바꾸는 격리 복원 시험으로 새 R24 옵션의 노출과 이전 R22·R23 API 옵션의 복원을 검증했다. 기존 운영 서비스 프로세스 및 설치는 그 시험에 관여하지 않았다.

격리 API에서 실제 R23/R24 publication, R12 성능, 등록된 R17, 현재 KRX 진단과 17개 지표를 호출했다. 인증 결과 200, 미인증 401이었다. 기존 Compose 구성 검사를 통과했고, Grafana 5개 패널의 15개 쿼리가 실제 지표 이름에 대응함을 확인했다. Grafana 화면의 실제 서비스 검증은 활성화 전까지 미확정이다.
