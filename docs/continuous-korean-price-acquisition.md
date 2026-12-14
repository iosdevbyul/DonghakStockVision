# 한국 주식 일별 가격 수집

`dsv market-data continuous-public`는 한국주식데이터의 공개 카탈로그에서 게시된 날짜를 찾아 독립 PIN으로 검증한 KIND 거래일과 대조한다. 기준일은 KST로 판정하며, 완료한 거래일부터 받는다. KOSPI와 KOSDAQ의 시가·고가·저가·종가·거래량·거래대금을 검사한다. 공개 파일과 운영 KRX는 별도 출처다.

## 운영 계약

- 계정과 API 키를 사용하지 않는다. 현재 발행 라이선스의 출처 표시 및 비영리 조건과 금융위원회의 공공누리 제4유형을 적용한다. 비공개 보관에는 수집·교차검증 역할을 사용한다. [출처 및 이용 조건](https://aikstockdata.com/licenses/aiksd-public-1.1.txt)
- 최초 운영일은 `--start`로 지정한다. 기존 수집 원본을 별도 보관했다면 마지막 아카이브 날짜 다음 날을 사용한다. 이후 최근 45일 범위에서 누락을 확인하며 프로그램 재시작 후 같은 저장소를 사용한다.
- 실행당 공개 카탈로그 1회와 CSV 최대 5회다. 정상 저장한 날짜는 다시 다운로드하지 않는다. 연결·읽기 실패와 지정된 일시적 HTTP 오류는 4시간 이후 한 번 더 시도한다. 권한 오류, 요청 한도 오류, 파일 검증 실패는 실행 결과에 남긴다. 요청을 예약한 뒤 중단된 경우에도 두 번의 시도 한도를 적용한다.
- 원본 파일 바이트와 SHA-256, 다운로드 성공 시각, 카탈로그·달력 PIN을 `public-prices.sqlite3`에 보관한다. 날짜·종목·시장과 OHLC를 확인하고, 양 시장의 완전한 일봉 수가 KOSPI 800행과 KOSDAQ 1,500행 이상일 때 확정한다. 실패한 파일의 응답 바이트와 오류도 남긴다.
- 운영 KRX DB를 조회할 때는 읽기 전용으로 최신 날짜의 행 수를 확인한다. KRX 공급원 호출은 기존 승인 수집기가 담당한다. 공개 파일 수집을 승인한 운영자는 별도 LaunchAgent를 평일 13:45와 19:00 KST에 등록할 수 있다. 제공자의 카탈로그가 갱신된 후 파일이 게시되는 시차를 반영한 일정이다. [제공자 데이터 발행 안내](https://aikstockdata.com/downloads/history)

수동 실행은 macOS 실행 환경의 실제 경로를 넣어 다음 명령을 사용한다. `--calendar-root`의 월별 HTML·JSON과 `--calendar-pins`의 별도 PIN을 유지한다. 출력 JSON의 `missing`에는 확인 범위의 미확보 거래일, `unpublished`에는 공급자가 아직 게시하지 않은 거래일이 표시된다.

```sh
dsv market-data continuous-public --root "$PRIVATE_DAILY_ROOT" \
  --start 2026-12-14 --calendar-root "$VERIFIED_KIND_CALENDAR" \
  --calendar-pins "$INDEPENDENT_KIND_PINS" \
  --official-db "$OFFICIAL_RUNTIME_DB" --confirm-operator-authorization
```

## 통합 조회

읽기 전용 프로필 JSON을 0600으로 저장한다. `legacy`에는 초기 가격 SQLite, `continuation`에는 추가 자료 SQLite, `additional`에는 같은 추가 자료 계약을 사용한 장기 보관 SQLite, `public_daily`에는 지속 수집 SQLite, `krx_operational`에는 기존 공식 운영 SQLite의 절대 경로를 지정할 수 있다. 필요한 항목만 등록한다. 각 행에 가격 정의, 원천 SHA, 확인된 수집 시각과 이용 범위를 제공한다.

```sh
dsv market-data price-inventory --profile "$PRIVATE_PRICE_PROFILE" \
  --start 2026-12-07 --end 2026-12-14 --market KOSDAQ --limit 100
```

공급원별 원본과 가격 정의를 유지하며 K-Export 참고 데이터는 통합 조회에서 제외한다. 공급원의 거래 세션이나 수정 여부를 확인할 수 없으면 그 상태를 가격 정의에 표시한다.
