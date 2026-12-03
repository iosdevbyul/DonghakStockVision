# R12 Prospective Price Forecasting & Independent Validation

## 2026-12-03 KST 실제 실행

**첫 H1/H5 미래 예측은 BLOCKED다.** KRX 운영 아카이브의 최신 거래일은
**2026-11-23**이다. 마지막 수집 영수증은 **2026-11-28 17:13:25.851319 KST**이며
기존 원본 검증기로 해당 KOSPI 응답의 원본 Capture PIN과 Batch PIN을 다시 검증했다.
검증된 배치에는 935개 관측이 있다. 전체 운영 아카이브에는 2026-10-06~2026-11-23
34거래일, 31,916개 관측, 942종목이 있다. 승인된 역사 자료의 마지막 거래일은
2026-10-01이다. 검증된 달력에서 10월 2일이 거래일이며 해당 운영 입력에 그날의
원본이 없다. 역사 자료를 이어 붙여도 그 공백을 건너뛸 수 없다.

| 등록 종목 | 11월 23일 종가 (KRW) | 운영 관측 | 실제 R12 적격 여부 |
|---|---:|---:|---|
| 001620 | 1,939 | 34 | 기준 시점 만료, 연속 warm-up 부족 |
| 002020 | 17,420 | 34 | 기준 시점 만료, 연속 warm-up 부족 |
| 010100 | 2,900 | 34 | 기준 시점 만료, 연속 warm-up 부족 |
| 066570 | 123,600 | 34 | 기준 시점 만료, 연속 warm-up 부족 |

네 종목은 원본 R5 운영 검증 등록의 승인 종목이다. 등록 밖 종목은 이번 실행 범위에
포함하지 않았다. 기존 특징 계약은 35개의 연속 확인 거래일과 완결된 주간·월간 창을
요구한다. 오래된 기준일의 예상 다음 세션은 11월 24일이며 진입 마감은 이미 지났다.
R12가 확인한 원본 달력은 10월과 11월이며, 11월 23일 기준의 H5 종료일까지 이어지는
12월 출처를 확보하지 못했다. 12월의 새 완료 거래일과 H5 목표일은 이 실행에서
검증되지 않았다.

기존 LaunchAgent는 등록되어 있다. 마지막 실제 실행은 12월 2일 19:00 KST였고,
`no_due_dates`, 처리 결과 0건으로 종료했다. 설치된 설정이 가리키는 승인 정책은
11월 13·16·17·18·19·20일만 포함하며 11월 22일 00:00 KST에 만료됐다.
11월 28일 수동 정책은 11월 23일만 포함한다. 11월 27·30일을 지정한 운영 초안에는
승인된 정책 PIN이 없고 제안 창도 종료됐다. 현재 read-only preflight는
`plan_scope_not_ready`, `archive_access_not_ready`를 반환했고 허용된 수집일을
고르지 못했다.

### 모델 확인

두 RF Legacy 체크포인트는 기존 R3 결과·계획·Dataset PIN과 학습 모집단을 재검증하고
학습 환경과 함께 역직렬화했다. 두 체크포인트의 학습 종료일은 **2023-06-30**이다.

| Horizon | 원본 Experiment ID | 체크포인트 SHA-256 | R12 결과 |
|---|---|---|---|
| H1 | `917c19b517f9cdc334531612010ff2121d37d9e2c12bf88544c49dd16845df89` | `59c9ca01ea8ec5e54c141852d506d0a3fc820d171583942a689698fab8459b10` | 등록 성공, 데이터 차단 |
| H5 | `f9d87f32baae6d732c71fa66c7f320954f9809e431a9e79f5648a934f0593a3f` | `4ac09e168fbb8761a37a6bd4bb7597454df2e7121fbfa587caec9172254eab06` | 등록 성공, 데이터 차단 |
| H20 | `ab81d0140812c8bd6c4334d786c8b83e363820060fd876b9419d6ae8d5aefaec` | `7d548c175493c13064b98ec1aeaff06cd44a5271bc196c6126c37cb9daf4ea70` | 체크포인트는 검증됨. R3 계보의 기술 통계 전용이며 R12 등록 제외 |

R11 상대 강도 LR, R11.1 상대 강도·가격 LR, 20일 혼합 유사 패턴 및
HistGradientBoosting, R11.2 다기간 LR, R11.3 84일 LR은 기존 Fold별 연구
산출물이다. 이번 실행에서 이 후보들의 고정 최종 체크포인트·실시간 특징·스케일러
계약을 승인된 등록으로 검증하지 않았으므로 추론에 사용하지 않았다. R11.3 H1
52.99%는 동일 역사 개발 표본의 항상 하락 53.18%보다 낮았고, H5 49.64%는
RF Legacy 49.85%보다 낮았다. 운영 RF Legacy를 유지한다. 방향 분류 모델에는
기대 수익률, 예상 가격, 예측 구간, 중립 확률이 없다.

### 실제 결과

신규 KRX 요청, 실제 fit, 실제 추론, 예측 또는 결과 이벤트는 각각 **0건**이다.
`direction-shadow register`가 H1·H5 등록물을 생성했다. `preflight`는
`direction_r12_entry_cutoff_passed`로 차단했고 `record`가 해당 입력을 거절했다.
예측 ID와 SQLite 저널이 생성되지 않았다. 아래 수치는 기존 R5 평가나 테스트를
포함하지 않는다.

| H | 적격 종목 | 실제 예측 | Pending | Matured | 평가 완료 | 정답 / 오답 / 중립 | Accuracy |
|---|---:|---:|---:|---:|---:|---|---|
| H1 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 | 미산출 |
| H5 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 | 미산출 |

기존 자료에서 11월 24·25·26·27·30일의 원본 운영 영수증을 찾지 못했다. 최신
기준일을 쓰려면 공식 달력으로 다음 적격 기준일과 H5 종료일까지를 확인하고, 35개
연속 운영 세션에 필요한 원본만 확보해야 한다. 기존 관측 지연 계약은 최대 7일이므로
12월 3일 현재 11월 24·25일은 그 정책으로 수집할 수 없다. 그 기간이 필요한 경우
이미 승인되어 별도로 보관된 원본을 확인하거나, 해당 거래일만 명시한 별도 소급
승인이 필요하다. 또는 유효한 수집 창 안에서 새 연속 warm-up을 쌓는다.

미래 기준일 수집에는 동일 KRX KOSPI 읽기 서비스와 승인 날짜, 사전 검토된
보관 경로, 날짜당 1회·재시도 0회를 유지한다. 기존 19:00 평일 스케줄과 수집의
익일 하한을 조합하면 연속 평일에는 다음 진입일 08:30 KST 마감까지 자료를 확보할
수 없다. 같은 계약의 별도 수동 실행은 진입일 08:30 전에 승인과 실제 원본 제공이
확인된 경우에만 가능하다. KRX의 게시 시각은 이번에 검증하지 않았다. 스케줄
변경, 요청 정책 확대, 주문, 운영 승격, Gemma, Final Test 및 보호 Q3 접근은 0건이다.

## 기록과 평가

R12는 기존 `direction-shadow`의 v5 H1/H5 등록과 동일 append-only SQLite,
분리된 의도 파일 및 저널 head PIN을 사용한다. 한 슬롯은 종목, 기준일, Horizon,
체크포인트 SHA로 식별한다. H1과 H5의 진입일은 관측 기준일 다음의 세션이고, 목표일은
진입 이후 각각 1번째와 5번째 세션이다. 기준일은 검증된 달력의 최신 완료 거래일이어야
한다. 내부 접수 마감은 진입일 08:30 KST이며 실제 기록 시각과 모든 원본 영수증을
검사한다. 예측 기록에서 진입 종가는 null이다. 이후 평가에서만 진입·목표 종가가
채워진다. 기존 ±20 bps 중립 라벨 및 0.5 방향 결정 계약을 유지한다.

Training Prior, 5세션 모멘텀 및 역방향 평균회귀 점수는 봉인된 특징·학습 사전율에
고정된 규칙을 적용한다. 세 점수는 동일한 ML 예측 슬롯 안에 연결되어 같은 결과와
비교된다. RF 점수와 비교 점수에는 비중립 결과에 대한 조건부 점수라는 의미를
표시한다. 성숙은 각 Horizon의 전체 필요 세션, 마감, 실제 원본 가용 시각을 검증한다.
거래 정지는 `INELIGIBLE`, 필요한 원본 부재는 `DATA_UNAVAILABLE`, 검증된 중립은
`EVALUATED`로 집계한다. 중립은 전체 평가에 포함하고 이진 지표 분모에서 별도로
센다. 결과 이벤트는 원본 예측을 변경하지 않는다. 로컬 봉인·원본 검증은 독립 타임스탬프
공증이나 엄격한 PIT 승인에 해당하지 않는다.

성공·실패 및 중립 경험은 별도 쓰기 없이 봉인된 예측과 평가의 결합으로 재구성한다.
경험 ID는 두 이벤트 ID로 고정되며, private export는 특징과 당시 가격 패턴의
특징 표현, 레이블 확정 시각, 원본 PIN을 보존한다. 재학습 검토에는 단일 모델과
Horizon별 실제 운영 결과, 시각 순서, 비중첩 날짜 앵커 20개와 클래스별 10개를
요구한다. 훈련용 후보 경험은 지정한 as-of 이후 검증에서 다시 사용하지 않도록
제외 ID와 최소 검증 시각을 내보낸다. 현재 학습 가능 경험은 0건이다. 학습이나 운영
승격은 별도 승인 사항이다.

기존 저널의 256 이벤트 한도에 도달하기 전에 서로 겹치지 않는 기준일에서 새 저널로
전환한다. 각 저널의 요청 및 head PIN을 그대로 보존한다. 같은 v5 등록과 운영 원본을
사용한 저널들을 `direction_shadow_collection_v1`의 `direction_v3` 스트림으로
지정하면 `publish`와 private `experiences`가 함께 검증한다. 같은 예측 ID가 두
저널에 등장하면 거절한다. 컬렉션 요청의 `experiences`는 스트림별 PIN을 사용하며
별도 `--journal` 또는 `--head-pin-file`을 받지 않는다.


## 실제 명령

아래 `run`은 이번 로컬 실행에서 생성한 요청과 PIN이 있는 private 작업 경로다.
`publication.json`을 직접 편집하는 대신 최신 검증 요청과 head로 새 파일을 만든다.
서로 독립된 결과 디렉터리와 PIN 디렉터리를 유지하며 한 번 쓴 보고서 이름을 재사용하지
않는다.

```sh
repo="$HOME/Documents/iOS Project/DonghakStockVision"
code="/private/tmp/dsv-r12-prospective-price-forecasting"
run="/private/tmp/dsv-r12-run.e5oUA2"
py="$repo/.venv/bin/python"
export PYTHONPATH="$code/src"
activation="$HOME/KRX-Private/Production/activation-20261128-acc59a4"
trusted="$HOME/KRX-Private/TrustedPins/activation-20261128-acc59a4"

"$py" -m donghak_stock_vision krx-scheduler diagnose \
  --config "$activation/runtime-only-config.json" \
  --config-pin "$(cat "$trusted/runtime-only-config.pin")"

r12() {
  action="$1"; name="$2"; shift 2
  "$py" -m donghak_stock_vision direction-shadow "$action" \
    --request "$run/request.json" --request-pin-file "$run/request.pin" \
    --report "$run/reports/$name.json" --report-pin-file "$run/report-pins/$name.pin" "$@"
}
journal="$run/journal/forecasts.sqlite3"
head="$run/genesis.pin"
r12 preflight preflight-next
r12 maturity maturity-next --journal "$journal" --head-pin-file "$head"
r12 report publication-next --journal "$journal" --head-pin-file "$head"

# 새로 승인된 정책, 원본, 달력 PIN이 준비된 실제 실행 요청으로 바꾼 뒤 사용한다.
# 첫 슬롯부터 등록 종목 전부 실행할 경우 --ticker 옵션을 생략한다.
r12 record forecast-next --journal "$journal" --head-pin-file "$head" \
  --intents "$run/intents" --pins-root "$run/journal-pins" --ticker 001620

# record/resolve 성공 시 운영자가 별도로 보존된 최신 head PIN 파일을 head로 지정한다.
r12 resolve resolve-next --journal "$journal" --head-pin-file "$head" \
  --intents "$run/intents" --pins-root "$run/journal-pins"
r12 audit verify-next --journal "$journal" --head-pin-file "$head"
r12 experiences experience-h1 --journal "$journal" --head-pin-file "$head" \
  --as-of "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --horizon 1 \
  --model-id 917c19b517f9cdc334531612010ff2121d37d9e2c12bf88544c49dd16845df89
```

새 수집 권한이 기존 안전장치에서 확인되고 날짜·창을 검토한 뒤 기존 one-shot은 다음
명령으로 실행한다. `approved_config`와 `approved_config_pin`은 새로 검토·보관한
설정과 그 별도 PIN 파일이다. 수동 `run-once`는 서울 기준 실행일과
소스 거래일의 기존 날짜 검사를 모두 적용한다. 중복 방지에 걸리면 기존 배치를
재사용한다. 이 실행에서는
수집 명령을 호출하지 않았다.

```sh
"$py" -m donghak_stock_vision krx-scheduler preflight \
  --config "$approved_config" --config-pin "$(cat "$approved_config_pin")"
"$py" -m donghak_stock_vision krx-scheduler run-once --execute \
  --config "$approved_config" --config-pin "$(cat "$approved_config_pin")"
```

기존 opt-in 수집 후처리의 `--shadow-request`, `--shadow-request-pin-file`,
`--shadow-journal`, `--shadow-head-pin-file`, `--shadow-intents`,
`--shadow-pins-root`를 함께 지정하면 검증된 수집 완료를 R12 입력으로 전달한다.
수집 데이터와 보관 PIN은 변경하지 않는다. 기존 LaunchAgent 및 운영 API는
변경하지 않았다.

## API

기존 읽기 전용 API에 `/api/v1/research/predictions/r12`를 추가했다. 공개 자료는
검증된 저널의 SHA 고정 publication이며 `research:read` 토큰과 loopback 요청이
필요하다. 아래의 기존 API 실행 옵션은 별도 로컬 검증용이다. 운영 8000 포트 서비스와
다른 포트에서 실행한다. `DSV_R12_READ_TOKEN`은 승인된 로컬 토큰 환경 변수다.

```sh
publication="$run/reports/final-publication.json"
"$py" -m donghak_stock_vision.api_cli --direction-only \
  --direction-publication "$publication" \
  --direction-publication-sha256 "$(shasum -a 256 "$publication" | cut -d ' ' -f 1)" \
  --direction-read-token-env DSV_R12_READ_TOKEN --host 127.0.0.1 --port 18000
curl -fsS -H "Authorization: Bearer $DSV_R12_READ_TOKEN" \
  'http://127.0.0.1:18000/api/v1/research/predictions/r12/performance?horizon=1'
```

| GET 경로 | 요청 | 반환 |
|---|---|---|
| `/r12` | `modelId`, `ticker`, `horizon=1\|5`, `status`, `referenceFrom` / `referenceThrough`, `latest`, `offset`, `limit` | 최신 또는 기록 페이지, 조건부 확률, 관측 종가, 별도 진입일과 최종 목표일, 봉인 상태 |
| `/r12/{prediction_id}` | 봉인된 예측 ID | 예측과 평가, 평가 시각, 실제 진입·목표 종가, 실제 수익률, 정오 여부, 결과 원본 PIN |
| `/r12/performance` | `modelId`, `ticker`, `horizon`, 기준일 범위, `groupBy=ticker\|referenceDate\|targetDate\|confidence\|trend\|volatility`, 페이지 | RF와 동일 표본의 세 비교군, 지표·비중첩 앵커·평가 상태별 분모 |
| `/r12/experiences` | `correct=true\|false`, 페이지 | 성공·실패·중립 경험과 모델 버전, 예측 ID, 평가 ID. 원래 특징값은 private export 제공 |
| `/r12/status` | 없음 | 마지막 수집 영수증 스냅숏, 최근 예측·평가, 정체 및 차단 사유 |

페이지 응답 키는 `items`, `total`, `offset`, `limit`, `nextOffset`이며 최대
100건이다. 200은 조회 성공, 401은 인증 필요, 403은 권한 또는 loopback 제약,
404는 예측 ID 부재, 413은 요청 크기 초과, 422는 잘못된 필터, 503은 publication
무결성 또는 파일 오류다. 예측 상태는 `PENDING`, `MATURED`, `EVALUATED`,
`DATA_UNAVAILABLE`, `INELIGIBLE`이고 실행 가능성은 소스 상태의 `BLOCKED`로
표시한다. 구버전 API의 필드는 유지되며 R12의 최종 목표일은 `r12Evidence.targetDate`다.

실제 로컬 TestClient가 private publication을 열었다. `status`는 200과
`NO_FORECASTS`, `readiness: BLOCKED`, 최신 소스 거래일 `2026-11-23`을 반환했다.
아래는 실제 `GET /api/v1/research/predictions/r12?horizon=1&latest=true` 응답이다.

```json
{
  "schemaVersion": "prospective_direction_read_v1",
  "items": [],
  "total": 0,
  "offset": 0,
  "limit": 25,
  "nextOffset": null
}
```

예측·성과·경험의 페이지는 각각 `total: 0`이며 Accuracy는 null이었다. 인증 없는
조회 401, 없는 예측 404, H3 422도 확인했다.

R12의 예측 봉인, H1/H5의 독립 성숙, 별도 결과 저장 및 경험 생성은 통합 테스트에서
검증한다. 실제 운영 실행에서는 새 예측과 성숙한 결과가 없어 해당 기록의 원본 유지,
성과, 후속 학습용 경험을 실증할 수 없었다.
