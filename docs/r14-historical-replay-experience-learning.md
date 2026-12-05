# R14 Historical Replay와 경험 학습

2026-12-05 실행에서 승인된 KOSPI 과거 자료로 **1,142건을 재생하고 경험 기반 로지스틱 회귀를 4회 fit**했다. H1 후보는 유효한 동일 표본에서 RF Legacy보다 7건을 더 맞혔으나 AP와 Brier가 악화됐다. H5 후보는 Accuracy, Balanced Accuracy, AP, Brier 모두 악화됐다. RF Legacy를 유지한다.

## 실행과 조회

```sh
dsv experience-replay inspect --request "$request" --request-pin "$request_pin"
dsv experience-replay plan --request "$request" --request-pin "$request_pin" --root "$run_root" --plan-pin "$plan_pin"
dsv experience-replay run --root "$run_root" --plan-pin "$plan_pin" --seconds 240
dsv experience-replay resume --root "$run_root" --plan-pin "$plan_pin" --seconds 240
dsv experience-replay report --root "$run_root" --plan-pin "$plan_pin"
dsv experience-replay memory --root "$run_root" --plan-pin "$plan_pin" --horizon 5 --state released --limit 10
```

- UTF-8 JSON 요청의 필드는 `version` (`r14_experience_replay_v1`), `prior_source`, `baseline_models`, `calendars`, `closures`, `tickers`, `horizons`, `start`, `end`, `max_predictions`, `retrain_sessions`, `gemma`다. `FrozenJSON.freeze(request).identifier`를 독립된 비공개 Pin 파일에 한 줄로 기록한다.
- `prior_source`는 기존 Failure Feedback의 R3 과거 연구 소유권 참조다. `baseline_models`는 Horizon별 문자열 키에 기존 R12의 RF Legacy 등록 참조를 둔다. `calendars`는 기존 KIND `raw`, `source`, `normalized_pin` 참조다. 원본에서 휴장 분류가 빠진 날짜는 `closures`의 `day`, `official_reference`로 승인된 공지와 함께 고정한다.
- `tickers`는 승인된 개발 코호트의 정렬된 종목 코드, `horizons`는 `[1]`, `[5]` 또는 `[1, 5]`다. `start`와 `end`는 기준일 범위다. 마지막 기준일 이후에도 목표일과 결과 사용 가능일까지 달력이 필요하다. `max_predictions`는 종목·일자·Horizon의 상한이고, `retrain_sessions`는 첫 학습 이후 갱신 간격이다. `gemma`는 기존 로컬 `ModelConfig` 또는 `null`이다.
- `--root`는 아직 존재하지 않는 절대 경로다. `--plan-pin`은 모드 0700인 별도 디렉터리의 새 파일이다. `plan`이 가격 SQLite 사본과 계획을 봉인한다. `run`과 `resume`은 같은 이벤트 저널에서 완료된 날짜를 건너뛴다. `--seconds`는 새 세션·학습 작업 시작을 제한한다. `--until YYYY-MM-DD`로 중간에 반환받을 수 있다. `memory`는 `--state pending`으로 봉인됐지만 아직 공개되지 않은 예측도 조회한다. 완료 여부는 실행 결과의 `complete`와 Horizon별 `pending`에서 확인한다.

## 시간과 저장 계약

1. 승인된 코호트와 날짜 범위만 기존 읽기 전용 연구 소유자에서 추출한다. Source, Dataset, Snapshot, Calendar, Plan PIN과 RF 체크포인트를 확인한다. 기준일마다 공식 달력에 따른 최근 최대 63개 세션을 조회하며, 기존 35일 warm-up, 완료된 주·월, 무거래 및 가격 급변 검사를 적용한다.
2. RF Legacy, 학습 구간 상승 비율(Training Prior), 가용한 경험 모델을 추론한다. 예측 시뮬레이션 시각과 실제 기록 시각을 각각 저장한다. 예측 행을 SQLite에 커밋하고 SHA-256 연결을 확인한 뒤에만 후속 결과 조회가 가능하다.
3. 진입일은 T 다음 거래일이다. H1은 진입 뒤 1번째, H5는 5번째 거래일의 종가를 쓴다. 수익률은 `(목표 종가 - 진입 종가) / 진입 종가`다. ±20bps 포함 구간을 중립으로 처리한다. 중립과 가격 누락·무거래는 이진 지표에서 각각 제외한다. 0.5 이상은 상승 예측이다.
4. 결과일의 다음 검증 세션 08:00 KST를 모의 공개 시각으로 설정한다. 실제 과거 API 게시 이력은 입증되지 않았다. 학습에는 공개일이 학습일보다 앞선 이진 경험만 사용한다. Horizon별로 진입~목표 구간이 겹치지 않는 날짜 앵커를 시간순으로 선택하고 같은 앵커의 종목들을 묶는다. 최소 앵커 20개, 클래스별 10개가 필요하다.
5. 첫 적격 시점과 35세션 후 각각 한 번씩 fit했다. 로그는 트리거, 경험 ID, 데이터 범위, 분포, 모델 ID와 체크포인트 SHA, 실제 시작·종료 시각을 저장한다. 각 갱신 이후 가장 최근 모델과 직전 모델을 같은 행에서 동시에 비교한다. SQLite의 예측·경험·fit 행은 추가 전용이며, 중단 당시 기록된 예측의 ID와 연결 해시는 이후 재개에서도 동일하다.
6. Gemma에는 성숙한 H5 경험 묶음의 방향 오류, 종목·추세·변동성·거래량·신뢰도별 오류 건수와 RF 요약 지표를 전달했다. 이후 가격과 결과는 입력하지 않았다. 기존 R11의 JSON Schema 및 인용 검증을 사용했고, 후보는 `v2_legacy` 입력의 Logistic Regression `C∈{0.1, 1, 10}`으로 제한했다. 예약된 fit은 TrisLocalAI에서 실행 슬롯을 받은 뒤 단일 스레드로 실행한다.

## 실제 실행 근거

- 2025-09-01~2026-06-18 기준일 193세션, 가격 문맥과 평가일까지 244세션 및 실제 관측 976개. 종목은 `001620`, `002020`, `010100`, `066570`이다. 최초 10세션에서 중단하고 80건의 예측을 보존한 채 `resume`으로 마쳤다.
- 기존 모델 선택에 사용된 R3 개발 구간의 Source PIN은 `2e59ecc5c3e506f716c7a2f91cd356fb0bcb33ced3c60570b812da981cde2527`이다. 제목의 재생은 과거 시점부터 차례로 점수를 생성하는 연구를 뜻한다. 원본 수집 시각과 체크포인트 선택에 사용된 구간 때문에 strict PIT와 독립 검증 자격은 없다.
- 최종 Plan PIN은 `e4bee3dcf5fd0b6450fd192a2d1c66b2e5a1236ee6b59675987e276c9275e103`이고, Calendar PIN은 `4377b5c7215e3fb010d0e348a4c4984a90484e7b3f8212b5987f75fe93beadd6`이다. 최종 저널 해시는 `47dddc6f717d1c71aa74ad6317e81759f880742657af9bf493e63f56a7973400`이다.
- 계획상 772개 종목·기준일 중 165개는 가격 급변, 36개는 누락·무거래가 포함된 준비 구간으로 추론에서 제외됐다. 결과로 571×2건을 봉인했다. 예측 이후 평가 시 가격 누락·무거래가 확인된 건은 H1 2건, H5 6건이다. 전체 결과는 저장된 경험 1,142건, Pending 0건이다.
- 공휴일 증거는 KIND 원본 12개월과 공식 휴장 자료로 고정했다. 첫 검증 실행에서 기존 관측일 기준 검사로 확인된 연휴 뒤 144개 종목·기준일이 누락 판정을 받았다. 공식 달력을 특징 검사에 적용하고 동일한 기간과 라벨 계약으로 기술 수정 후 다시 실행했다. 최초 검증 실행의 854건, fit 3회, 로컬 Gemma 1회는 별도의 봉인 저널에 유지했다. 전체 두 실행의 합계는 fit 7회와 Gemma 2회다. 신규 KRX 일봉 가격 API 호출은 0회였다. [KRX 거래 안내](https://global.krx.co.kr/contents/GLB/01/0109/0109000000/guide_to_trading_in_the_korean_stock_market.pdf), [KRX 휴장 안내](https://open.krx.co.kr/contents/OPN/01/01041401/Guide_to_Night_Session_in_KRX_Derivatives_Market.pdf), [2026년 월력요항](https://www.kasa.go.kr/prog/plcyBrf/brief/kor/sub01_01_04/view.do?plcyBrfNo=202)
- 보정 실행의 재생 프로세스는 3.91초 및 31.91초, 합계 35.82초였다. 프로세스 최대 RSS는 약 140MiB, 연구 저장소는 7.3MiB였다. Fit 합계는 0.049초였다. TrisLocalAI가 로컬 Gemma 1회를 확인했다. 모델 실행 12.57초, 요청 전체 13.08초, 입력 922토큰과 출력 42토큰이다. 관측 구간 호스트 CPU 피크는 84.6%, 최소 가용 메모리는 5.53GiB였다.
- RF 학습 종료일은 두 Horizon 모두 2023-06-30이며 기존 체크포인트를 재사용했다. H1 Experiment ID는 `917c19b517f9cdc334531612010ff2121d37d9e2c12bf88544c49dd16845df89`, SHA는 `59c9ca01ea8ec5e54c141852d506d0a3fc820d171583942a689698fab8459b10`이다. H5 Experiment ID는 `f9d87f32baae6d732c71fa66c7f320954f9809e431a9e79f5648a934f0593a3f`, SHA는 `4ac09e168fbb8761a37a6bd4bb7597454df2e7121fbfa587caec9172254eab06`이다.

| Horizon | 학습 시점 | 경험 (하락/상승) | 비중첩 앵커 | C | 새 체크포인트 SHA |
| --- | --- | ---: | ---: | ---: | --- |
| H1 | 2025-11-05 | 70 (34/36) | 20 | 1 | `b766761741db80e74abaa16a809167f1355267acdce75622feb3f2088b339378` |
| H1 | 2025-12-24 | 131 (67/64) | 37 | 1 | `7aa4550221e1ff86d15f895653f4191feed42d284639fcce2a0370752dfab16a` |
| H5 | 2026-03-06 | 71 (31/40) | 20 | 10 | `bbe07b6861d021164956ea3ca04b6ec5ef44a10336aa06eb609b56662307d4f5` |
| H5 | 2026-04-24 | 77 (32/45) | 25 | 10 | `4f1329e6c747d86668e80c8b56ec67e1f5a96a2d47b7f830a478478ff0d6e2bb` |

## 평가

RF Legacy의 전체 H1 이진 표본은 523건으로 260건 정답, 263건 오답, 중립 46건이다. H5 이진 표본은 547건으로 262건 정답, 285건 오답, 중립 18건이다.

| Horizon | 동일 이진 표본 | 모델 | 정답/오답 | Accuracy | Balanced Accuracy | AP | Brier | 상승 Recall | FPR |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| H1 | 375 | RF Legacy | 181/194 | 48.27% | 49.09% | .5146 | .2507 | 25.26% | 27.07% |
| H1 | 375 | Training Prior | 181/194 | 48.27% | 50.00% | .5173 | .2520 | 0.00% | 0.00% |
| H1 | 375 | 경험 LR | 188/187 | 50.13% | 50.25% | .5068 | .2794 | 46.91% | 46.41% |
| H5 | 120 | RF Legacy | 64/56 | 53.33% | 55.69% | .6997 | .2449 | 20.31% | 8.93% |
| H5 | 120 | Training Prior | 56/64 | 46.67% | 50.00% | .5333 | .2522 | 0.00% | 0.00% |
| H5 | 120 | 경험 LR | 44/76 | 36.67% | 36.16% | .5131 | .3429 | 43.75% | 71.43% |

| 갱신 뒤 구간 | 동일 이진 표본 | 모델 | 정답/오답 | Accuracy | Balanced Accuracy | AP | Brier |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| H1 | 245 | 직전 경험 LR | 118/127 | 48.16% | 47.94% | .5120 | .2845 |
| H1 | 245 | 갱신 경험 LR | 123/122 | 50.20% | 50.72% | .5198 | .2905 |
| H1 | 245 | RF Legacy | 120/125 | 48.98% | 50.72% | .5422 | .2515 |
| H5 | 79 | 직전 경험 LR | 42/37 | 53.16% | 55.32% | .5113 | .3167 |
| H5 | 79 | 갱신 경험 LR | 27/52 | 34.18% | 34.77% | .4536 | .3620 |
| H5 | 79 | RF Legacy | 47/32 | 59.49% | 55.45% | .6322 | .2366 |

- H1 `010100`, 2025-11-05 기준일, 2025-11-07 평가일. 경험 LR 상승 점수 34.69%, 실제 하락으로 정답(`b43cdd4d…`). 같은 기준일 `001620`은 상승 점수 51.32%, 실제 하락으로 오답(`188d38d0…`)이었다.
- H5 `001620`, 2026-03-12 기준일, 2026-03-20 평가일. 경험 LR 상승 점수 98.81%, 실제 상승으로 정답(`b04f4700…`). 2026-03-06 기준 예측은 상승 점수 67.54%, 2026-03-16 실제 하락으로 오답(`ee040ce4…`)이었다.
- 전체 RF에서 고변동성 상승 누락은 H1 122/315, H5 133/321건이었다. H5 경험 LR은 동일 표본에서 하락 56개 중 40개를 상승으로 분류했다. RF의 같은 오류는 5개였다. H5 후보의 상승 Recall 증가는 높은 오탐과 동반됐다. 이 점수는 비중립 결과에 대한 이진 분류 점수다.
- Gemma는 H5의 성숙 경험 71건을 보고 `absolute-c10.0`, 가설 `higher_ap`를 제안했다. `compare_feature_sets` 사유 코드도 통과했으며, 이번 실행의 비교 마스크는 고정이었다. 실험에서 AP는 .6997에서 .5131로 하락했다. 같은 시간 계약에서 더 낮은 C, 균형 클래스 가중치에 대한 대조군, 사전 고정한 오탐 비용을 후속 가설로 남긴다. 이번 연구에는 C에 대한 별도 대조 실험과 통계적 독립성이 없다.

## R12 호환성과 운영 격리

`GET /api/v1/research/predictions/r12` 및 ID별 상세 응답의 `outcomeTradingDate`는 마지막 평가 세션이다. 기존 최상위 `targetTradingDate`는 최초 평가 세션이다. API Schema가 두 의미를 각각 설명한다. 기존 Publication 파일과 Forecast Hash는 같은 포맷을 유지한다.

실제 운영 Publication을 사용하는 격리 API에서 봉인된 예측 8건을 목록과 상세로 조회했다. H1 4건의 두 날짜는 2026-12-08이었다. H5 4건에서는 `targetTradingDate`가 2026-12-08, `outcomeTradingDate`가 2026-12-14였다. 8건 모두 Pending이며, 예측 ID와 Forecast Hash, Model SHA를 각각 검증했다. 원본 Publication 및 저널 파일의 SHA는 조회 전후 일치했다. R14는 별도의 연구 자료와 체크포인트를 사용했다. Final Test와 Protected Q3는 봉인 상태를 유지했고, R13 보조 데이터, 운영 수집 일정, 운영 예측과 모델, 주문 시스템에 대한 쓰기 작업은 0건이었다.
