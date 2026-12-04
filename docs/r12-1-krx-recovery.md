# R12.1 KRX 수집 복구와 실제 예측 실행

## 2026-12-03 KST 운영 증거

이미 승인된 KOSPI `stk_bydd_trd` 서비스에서 누락 세션 7개를 복구했다.
각 날짜의 원본 응답과 SHA, 수집 시각, 배치 PIN을 기존 운영 저장소에서 검증했다.

| 소스 거래일 | HTTP | 신규 관측 |
|---|---:|---:|
| 2026-11-24 | 200 | 935 |
| 2026-11-25 | 200 | 935 |
| 2026-11-26 | 200 | 935 |
| 2026-11-27 | 200 | 935 |
| 2026-11-30 | 200 | 935 |
| 2026-12-01 | 200 | 935 |
| 2026-12-02 | 200 | 935 |
| 2026-12-03 | 200 | 0 |

7거래일에서 **6,545개**를 추가했고, 최신 검증 거래일은 **12월 2일**이다.
`001620`, `002020`, `010100`, `066570`마다 10월 6일부터 이어지는 41거래일과
기존 46개 특징 입력을 확인했다. 12월 3일 17:21:53 KST의 실제 응답은
`{"OutBlock_1":[]}`였다. 0행 응답은 원본 영수증으로 보존되고 완료 배치나 가격으로
저장되지 않았다. 현재 서비스의 정확한 게시 시각은 이 응답에서 확인할 수 없다.
12월 2일 기준 예측의 기존 08:30 진입 마감도 이미 지났다.

H1·H5 실제 추론, 예측, Pending, 실제 결과 및 신규 fit은 모두 **0건**이다.
마지막 데이터 가용성 검사에서 `handoff_r12_latest_completion_missing`을
확인했다. 운영 자료로 생성한 격리 API 응답은 HTTP 200, `NO_FORECASTS`,
소스 거래일 `2026-12-02`다. 최신 종가 공개와 첫 실제 추론은 다음 실행에서
검증할 항목이다. 12월 3일 데이터가 제때 공급될 경우에 적용할 검증 달력은
진입 12월 4일, H1 목표 12월 7일, H5 목표 12월 11일이다.

## 수집 정책과 운영 시각

- 구형 정책과 원본 영수증을 유지하고, 공식 KIND 원본과 PIN에서 날짜를 계산하는
  새 운영 정책을 적용한다. 날짜마다 별도의 사용자 승인을 받던 내부 날짜 목록과
  실행일 목록 의존성을 제거했다. 이용 승인 만료, 수집일 범위, 참조한 공식 달력,
  수집·검증 PIN과 계정 키 지문이 계속 적용된다.
- 기존 7일은 프로젝트 정책 한도였다. 새 정책은 한 달 범위의 누락을 복구하도록
  설정했고, 계약 검증기는 명시한 승인 범위와 달력 안에서 더 긴 기간을 지원한다.
  이번 활성 설정의 최저 복구일은 2026-11-24, 지연 한도는 31일, 로컬 요청 한도는
  하루 8회다. KRX 약관의 계정당 요청 한도와 이용승인 범위를 유지한다.
- `com.donghakstockvision.krx-daily`는 평일 **08:05 KST**에 최신 완료일을 먼저
  수집한다. 원본으로 확인된 빈 HTTP 200에만 **08:20** 슬롯에서 한 차례 재확인을
  허용한다. 정상 데이터, HTTP 거절, 통신 실패 또는 결과 불명 요청은 그대로
  중복 방지 대상이다. 두 슬롯은 수집 성공 여부와 별개로 최신 검증 완료분을
  판단하고 기존 R12 기록 보호장치를 통과한 결과만 봉인한다. 전용 wheel로 기존
  LaunchAgent를 전환했고 설치·로드·활성 상태 및 두 실행 시각을 확인했다.
  새 스케줄의 첫 실제 수집은 아직 실행되지 않았다.
- 이용승인은 2027-09-28까지다. 활성 정책은 휴장일까지 확인한 2026년 12월 달력을
  사용한다. 2027년 KIND 조회에는 주말 외 일부 공휴일 표시가 빠진 달이 있어
  활성 PIN에 넣지 않았다. 달력 범위 종료는 `calendar_coverage_missing`으로
  구분된다. 이후 월은 확인된 공식 원본과 PIN을 추가해야 한다. 당일 단위 승인
  발급은 필요 없다.
- 993종목 역사 데이터의 역할은 공급자 이용승인과 분리해 지정한다. 원본 SHA에
  연결된 학습·개발 허용 구간을 명시하고, Final Test와 Protected Q3를 계속
  제외한다. 이 복구에서 얻은 행이 학습에 자동 편입되거나 모델이 다시 fit되는
  동작은 없다.

[KRX 유가증권 일별매매정보](https://openapi.krx.co.kr/contents/OPP/USES/service/OPPUSES002_S2.cmd?BO_ID=JvJFzlAENzZlPBDNGAWC) ·
[KRX OPEN API 이용약관](https://openapi.krx.co.kr/contents/OPP/INFO/OPPINFO002.jsp) ·
[KIND 거래일 달력](https://kind.krx.co.kr/common/stockschedule.do?method=searchTraidingCalendar&ldMktTpCd=1&selYear=2026&selMonth=12)

## 조회와 재실행

아래 `forecast-latest`는 로컬 저널과 원본만 읽어 새 예측을 시도한다. 이미
수집된 거래일의 가격을 요청하지 않는다. 새로 기록할 경우 연구용 API publication과
별도 SHA가 출력에 포함된다. 수집 스케줄 실행을 다시 시작할 때는 현재 승인
범위와 중복 상태를 먼저 확인한다.

```sh
root="$HOME/KRX-Private/Recurring/kospi-calendar-20261203"
pins="$HOME/KRX-Private/TrustedPins/kospi-calendar-20261203"
pin="$(cat "$pins/scheduler-active.pin")"
"$root/runtime/bin/python" -m donghak_stock_vision krx-scheduler status \
  --config "$root/scheduler-active.json" --config-pin "$pin"
"$root/runtime/bin/python" -m donghak_stock_vision krx-scheduler forecast-latest \
  --config "$root/scheduler-active.json" --config-pin "$pin"
```

수집 정책, 원본 데이터, 키, 내부 모델 파일과 실제 연구 저널은 로컬 전용이다.
기존 운영 RF, 자동 매매, 모형 승격, 보호 평가 자료에 대한 변경은 없다.


## 로컬 검증

수집·백로그·원본 영수증·후처리·API 및 Architecture 통합 274건을 통과했다.
Ruff 검사와 포맷, Strict Mypy, wheel·sdist 빌드, `git diff --check`를 통과했다.
격리 API는 실제 41거래일 검증 자료를 사용했다.
