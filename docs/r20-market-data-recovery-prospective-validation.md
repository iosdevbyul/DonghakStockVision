# R20 KRX 수집 복구와 독립 미래 검증

## 2026-12-11 KST 운영 확인

기준 main은 `b18136ba4a16b59c0afa035e1de1e009e38a904d`다. 보존된 KRX 수집 영수증, 공식 거래일 달력, 운영 DB의 감사 상태, R12 publication을 대조했다. 최신 성공 원본은 **2026-12-04**, 935관측, 로컬 완료 기록은 12월 5일 08:05:37 KST다. 운영 DB에는 40,331관측이 있었으며, 12월 7~9일에 검증된 저장 기록이나 미등록 성공 저장분은 없었다.

| 원본 거래일 | 실행한 슬롯 | 원본 요청 수 | HTTP 상태 | 본문 | 검증·신규 저장 | 현재 분류 |
| --- | --- | ---: | --- | ---: | --- | --- |
| 2026-12-07 | 12월 8일 08:05, 08:20 | 2 | 미수신 | 각 0B | 0 · 0 | 전송 실패, 두 시도 소진 |
| 2026-12-08 | 12월 9일 08:05, 08:20 | 2 | 미수신 | 각 0B | 0 · 0 | 전송 실패, 두 시도 소진 |
| 2026-12-09 | 12월 10일 08:05, 08:20 | 2 | 미수신 | 각 0B | 0 · 0 | 전송 실패, 두 시도 소진 |
| 2026-12-10 | 12월 11일 05시대 확인 | 0 | 해당 없음 | — | 0 · 0 | 08:00 KST 가용성 조건 전 |

최근 여섯 요청은 약 20.06~20.47초 후 `network_transport_error`로 봉인됐다. 응답 헤더와 본문은 수신되지 않았다. 각 원본 Hash는 빈 응답의 SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`다. 여섯 원본 Capture PIN은 아래와 같다. 빈 바이트는 가격 자료 및 성공 영수증으로 사용할 수 없다.

| 원본 거래일 | 최초 Capture PIN | 전송 재시도 Capture PIN |
| --- | --- | --- |
| 12월 7일 | `5196ab5ed4c9fa255e12501571aee671851dece2210b10373a682a8730e4db14` | `eb26297cacde10946b7e4cab8e2c87e9e6713411637259477b9cd9ed7088734a` |
| 12월 8일 | `cadaad76169ebbb95e3cdf4a52ff1d5591aec0706bc29ece80b9787a18bb7c8d` | `d7f0b0186bb1ebd3fd7e653360b333d87fc6d843b67a22822154af43ec50bec4` |
| 12월 9일 | `831d0fa97ee71ba021369f3436955a32e2a188d04f525c564e90a339bbfa6825` | `758127099e0c65e3053b92dc1b1461527e60e73ec76befe8f74ceff4db996b5a` |

당시 영수증에는 예외 세부 유형이 없었다. 경과 시간은 기존 20초 요청 시간 제한과 가깝지만, Connect Timeout과 Read Timeout을 소급 구분할 수 없다. 401·403·429·5xx는 관측되지 않았다. 현재 동일 호스트에서 가격 요청 없이 DNS 조회, TCP 443, 인증서 검증이 켜진 TLS 1.3 연결을 확인했다. 현재 네트워크 점검 결과는 당시 실패의 세부 원인을 확정하지 않는다.

운영 요청은 `GET https://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd`, 매개변수는 `basDd=YYYYMMDD`이고 기존 `AUTH_KEY` 헤더를 사용한다. 승인된 설정과 현재 자격 증명의 바인딩을 기존 검증기로 확인했다. 자격 증명 값, 헤더 내용, 응답 본문은 보고하지 않았다. 이 확인은 제공자가 당시 요청을 인증했다는 증거와 구분한다.

LaunchAgent는 기존 08:05 및 08:20 슬롯에 실제 시작됐다. 승인된 일간 예산 8회, 거래일 최대 지연 31일, 원본당 기존 시도 계약을 유지했다. 12월 7~9일은 지연 범위에 포함되지만 각각 전송 재시도까지 소진한 `reserved_without_verified_completion`이다. 저장된 다른 KRX capture 원본 인덱스에서도 해당 거래일의 HTTP 200 응답이 없었다. 11월 단회 Backfill 권한은 11월 14일 00:00 KST에 만료됐고 해당 자료는 이 세 날짜를 포함하지 않는다. 12월 11일 05시대에는 현재 허용된 재요청 대상이 0일이었다.

**R20 신규 KRX 데이터 요청 0회, 복구 거래일 0일, 신규·정정·제외·중복 저장 0건**이다. 12월 10일 원본은 기존 계약에 따라 12월 11일 08:05 슬롯의 정상 수집 대상이다. 누락된 12월 7~9일을 포함한 연속 문맥, 원본 PIN 및 저장이 확인되기 전에는 수집 정상화나 미래 예측 준비 완료를 판단할 수 없다.

## 진단 코드와 조회

기존 CaptureHTTP는 향후 전송 오류에 고정 예외 유형, Connect/Read/Write/Pool Timeout, DNS/TLS/인증서 범주를 남긴다. 기존 원본 영수증의 Hash는 그대로 재현한다. 안전한 진단 결과는 상태 코드, 시작·종료·경과 시간, 허용된 콘텐츠 유형, 바이트 수, 시도 번호, 재시도 분류, 검증 및 차단 행 수만 내보낸다. JSON 형식 오류, 행 검증 실패, 실제 거래일의 빈 응답, 자격·권한·요청 제한, 전송 실패 및 서버 응답을 구분한다. 행 단위 판정이 불가능한 경우 제외 행은 `null`이다. 429/5xx 응답의 `Retry-After`는 기존 제한 내에서 초 값과 HTTP 날짜 모두 적용한다. 제한보다 긴 대기 또는 해석 불가능한 값에는 추가 요청을 하지 않는다. [RFC 9110 §10.2.3](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)

기존 `dsv krx-scheduler diagnose --config "$scheduler_config" --config-pin "$scheduler_sha"`는 검증한 최근 시도, 누락 날짜, 미검증 저장 수, 마지막 성공 시각 및 요청 예산을 읽는다. `krx-scheduler backlog`는 기존 실행 판단을 유지한다. 운영 런타임의 설치나 스케줄을 변경하지 않았으므로 새 진단 코드는 현재 실행 중인 LaunchAgent에 아직 반영돼 있지 않다. 기존 운영 API의 헬스는 HTTP 200이었다. 시장 데이터 및 R12 상태 경로는 인증을 요구했다. R12 publication은 같은 API 검증기로 읽었고, 운영 진단 API는 설정 미구성으로 503, R17은 미구성으로 404였다. Prometheus와 Grafana의 기존 로컬 헬스 주소에는 연결되지 않았다.

## R12 결과 복구와 R17 준비

기준일 12월 4일, 진입 거래일 12월 7일인 기존 R12 예측 8건을 검증했다. H1 결과 거래일은 12월 8일이며 **4건 DATA_UNAVAILABLE**이다. H5 결과 거래일은 12월 14일이며 **4건 Pending**이다. 이진 평가, 정답, 오답, 실제 미래 신규 Prediction ID는 모두 0건이다. 정확도는 `null`이다.

기존 저널 Head `4cbb51d34cc382e607ee4e94531f626d9209e589d2fefda0961f7f1706d27b3d`에는 불변 예측 8건과 결과 이벤트 0건이 있었다. H1의 `DATA_UNAVAILABLE`은 조회 시 산출되는 publication 상태다. 실제 12월 7일 진입 종가와 12월 8일 결과 종가의 동일 소유권·영수증·가용 시간을 검증하면 기존 `direction-shadow resolve`가 원래 Forecast Hash에 처음 결과 이벤트를 연결할 수 있다. 과거 publication, 원본 예측·점수·ID와 봉인은 보존한다. 중립은 ±20bps를 포함한다. 현재 가격 PIN과 실제 수익률이 없어 평가를 시도하지 않았다. 동일 예측이 `DATA_UNAVAILABLE → MATURED → EVALUATED`로 이동하면서 ID와 해시가 동일한 경우를 기존 통합 시험으로 검증했다.

R17 H1 후보는 `4d0a0532a400dcc6ac71584e92711f9e47d803d7dcbc709b11df221bbbcf39a3`, SHA `39f81591218e43c6d4a9c425e8bffb50a30be9260a5f185f93549bf644e04da4`다. `r16_causal_signal_groups_v1/new_only`, 임계값 .5, 최소 5개 동시점 피어를 유지한다. 운영 등록은 미승인·미구성이다. 봉인된 공식 달력에서 12월 10일 기준일의 진입은 12월 11일, H1 결과는 12월 14일이다. 예측 마감은 12월 11일 08:30 KST다. 허용 시간에 실제 12월 10일 신규 입력과 누락 세션의 연속 문맥이 갖춰져야 한다. 기존 12월 4일 예측에는 Challenger를 소급 추가할 수 없다.

별도 활성화 승인은 등록 이후의 새 기준일, 4개 대상 `001620 002020 010100 066570`, 고정 모델과 피어 `001060 001620 002020 003555 010100 066570 134790 136490`에 한정한다. 제안할 새 등록 루트는 `$HOME/KRX-Private/Production/r17-challenger`, 독립 PIN은 `$HOME/KRX-Private/TrustedPins/r17-challenger/plan.pin`이다. 기준 R12 artifact는 기존 운영 루트의 `journal` 아래에서 해당 새 주차의 요청·Head·저널을 사용한다. 별도 fit/Gemma가 필요 없는 기존 체크포인트 추론이다.

```sh
dsv research-challenger register --root "$challenger" --plan-pin "$pin" --study "$r17" \
  --study-pin "$r17_pin" --r12-root "$r12_journal_root" \
  --request "$live_request" --request-pin "$live_request_pin"
dsv research-challenger readiness --root "$challenger" --plan-pin "$pin" \
  --request "$live_request" --request-pin "$live_request_pin"
dsv research-challenger record --root "$challenger" --plan-pin "$pin" \
  --request "$live_request" --request-pin "$live_request_pin" \
  --r12-journal "$current_journal" --r12-head-pin "$current_head"
dsv research-challenger resolve --root "$challenger" --plan-pin "$pin" \
  --request "$resolve_request" --request-pin "$resolve_pin" \
  --r12-journal "$current_journal" --r12-head-pin "$mature_head"
dsv research-challenger publish --root "$challenger" --plan-pin "$pin" \
  --request "$live_request" --request-pin "$live_request_pin" \
  --output "$challenger/r17-publication.json"
```

승인된 기존 API 실행 설정에 `--challenger-publication`과 `--challenger-publication-sha256`으로만 노출한다. 비활성화 시 새 기록 호출을 멈추고 기존 서비스의 승인된 인자를 복원하며 저널은 보존한다. 이번 작업은 이 설정을 실행하지 않았다.

## 고정 독립 평가와 범위 승인

R12 H1 RF ID `917c19b517f9cdc334531612010ff2121d37d9e2c12bf88544c49dd16845df89`와 SHA `59c9ca01ea8ec5e54c141852d506d0a3fc820d171583942a689698fab8459b10` 및 R17 고정 H1을 2026-12-14~2027-04-06의 80개 공식 입력 거래일에 사전 고정했다. 최종 결과일은 2027-04-08, 계획과 입력 달력 PIN은 각각 `7b3a364a827342fff90a412d100e087c3ced29119dd468933213fab7e1488ac0`, `3c29915ab2b8c210050f2d1846cd1a179f23358421886b5c47af1fd47416802e`다. 운영 수집 달력의 유효 범위와 평가 계획은 별도다. 현재 수집 설정의 달력은 2026년 12월까지 검증돼 있으므로 그 뒤 실제 수집에는 사용 승인·달력 갱신이 필요하다.

최소 공통 예측 Coverage 80%, 비중첩 날짜 20, 양쪽 실제 이진 클래스 각 10행, .5 임계값, 20bps 중립 밴드, R15 계승 AP·BA 개선 및 Brier/FPR 악화 제한을 봉인했다. 현재 계획 320슬롯, RF/R17 공통 예측 및 평가 0, 정확도 `null`이다. 계획은 `$HOME/KRX-Private/Research/r20-prospective-plan-20261211/plan.json`, 독립 PIN은 `$HOME/KRX-Private/ResearchPins/r20-prospective-plan-20261211/plan.pin`에 보존했다. `dsv prospective-validation status --output "$plan" --plan-pin "$plan_pin"`은 운영 등록 없이 빈 기술 통계를 확인한다. 등록 후 `--root "$challenger" --challenger-pin "$pin"`으로 봉인 저널을 대조할 수 있다. 확인 자료는 `reserved_independent_prospective`로 기록하고 학습 입력에서 제외한다. 최종 결과일과 Coverage/앵커를 충족하기 전에는 기술 통계만 제공한다. 결과 해석의 불확실성은 거래일 비중첩 앵커와 399회 paired block bootstrap으로 평가한다.

운영 복구의 별도 승인 범위는 **2026-12-07·08·09 KOSPI `stk_bydd_trd` 원본, 날짜별 최대 1회 및 총 3회의 추가 시도**다. 장 마감 및 기존 31일 지연, 현재 일일 예약과 제공자 한도 안에서 기존 Source Owner의 새 유효·핀 고정 복구 권한이 필요하다. 기존 토큰이나 원래 실패 영수증을 변경하지 않고 저장 검증을 마친 원본에만 R12 결과를 연결한다. 별도 승인 전에는 12월 10일 이후의 정상 수집만 기존 설정으로 진행된다.

역사 연구용으로는 **000970·001750·002620·002790·003010·003960·004380·010955·011150·014825·089470·900140**의 Source Owner 접근 및 이용 승인 한 건이 필요하다. 가격 범위는 2025-07-01~08-29 준비, 2025-09-01~2026-06-18 평가 기준일, 최대 2026-06-26 H5 종가와 2026-06-29 결과 가용성 기록이다. 목적은 RF Legacy, R16 고정 모델, 일반 경험 5%, R18 `feature_025`의 고정 비교에 한정한다. 모두 R19의 메타데이터 후보이며 새 자료의 가격·라벨·실제 Coverage·과거 노출 상태는 미확인이다. 새 승인 평가 0건, R18 재평가 0건, R19 신규 순환·신규 fit·체크포인트 평가 재사용·Gemma 모두 0회다. 기존 개발 자료에서 결과를 반복 산출하지 않았다.

Final Test, Protected Q3, 별도 2024 확인 구간과 미승인 R13 가격은 접근하지 않았다. R12 운영 원본·DB·저널·publication 및 R14~R19 저널의 Hash를 대조했다. 새 주문·승격·무인 운영은 0건이다. R21 범위 확대에는 수집 실패 원인이 구분되는 실제 운영 기록, 검증된 원본 복구, 충분한 피어와 동시점 Coverage, 독립 평가 앵커 및 Source Owner 승인 범위가 필요하다.
