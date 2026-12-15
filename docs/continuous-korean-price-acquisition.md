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

## 공식 KRX 전종목 CSV 수동 반입

이 기능은 웹에 접속하거나 수집 일정을 바꾸지 않는다. 비공개 원본 저장 및 대조 권한이 실제로 있을 때만 사용한다. PIN은 문서의 변경 여부를 확인할 뿐 별도 이용 허락이 아니다. 이 경로에서는 학습·추론·운영 시세 승격·재배포를 허용하지 않는다. 기존 8종목 비교용 `official-file-import`는 `--inbox`를 지정하지 않으면 그대로 동작한다.

1. KRX 전종목 시세 화면에서 **지난 거래일**과 **KOSPI** 또는 **KOSDAQ → 전체**를 선택한다. 화면의 날짜·시장·행 수·첫 종목과 여섯 값을 기록하고 CSV를 원본 그대로 전용 폴더에 둔다. 파일명은 다운로드 날짜일 수 있다. 당일 장중/시간외 가격과 KOSDAQ GLOBAL만 받은 파일은 대상이 아니다.
2. 전용 CSV 폴더와 새 증분 저장 폴더는 실제 절대 경로, 소유자 전용(0700), 일반 파일은 0600으로 둔다. `--prior-db`는 기존 전종목 복구 DB가 있을 때마다 같은 경로를 전달한다. 읽기 전용으로 대조하며, 신규 증분 DB와 달라야 한다.

```sh
dsv market-data official-inbox --root "$DELTA" --inbox "$INBOX" --prior-db "$PRIOR"
```

3. 미리보기의 `pending`에는 미등록 파일명과 바이트 SHA-256만 나온다. 새로 검토한 파일만 다음 구조로 묶는다. 예시값을 승인으로 사용하면 안 된다. 시각은 시간대 포함, 거래일은 KIND 영업일, 보관 권한 증빙은 원본 파일 경로와 그 SHA-256이다. `ui_first_values`는 화면에서 별도 확인한 **시가·고가·저가·종가·거래량·거래대금**의 정수 순서다. `filter`는 KOSPI의 경우 `KOSPI`, KOSDAQ의 경우 `전체`다.

```json
{
  "version": "krx_private_market_exports_v2",
  "operator_id": "<검토자>",
  "role": "cross_validation",
  "reviewed_at": "<검토 시각>",
  "permission": "<이용 권한 증빙의 절대 경로>",
  "permission_sha256": "<증빙 해시>",
  "receipts": [{
    "file": "<폴더 내 CSV 파일명>",
    "sha256": "<CSV 해시>",
    "trading_date": "YYYY-MM-DD",
    "market": "KOSDAQ",
    "filter": "전체",
    "source": "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020101",
    "retrieved_at": "<다운로드 시각>",
    "observations": 1800,
    "ui_first_ticker": "<6자리 종목코드>",
    "ui_first_values": [100, 120, 90, 110, 10, 1060]
  }]
}
```

4. 독립 검토자가 승인한 문서의 기존 `FrozenJSON(...).identifier`를 별도 PIN 파일로 제공한다. PIN은 문서와 다른 폴더, 입력·증분 폴더 외부에 둔다. 원본과 대조하는 문서는 최대 30개 파일, 90일 간격, 최대 4개월 KIND 달력을 지원한다. 필요한 달마다 `--calendar` 세 경로를 반복한다.

```sh
dsv market-data official-file-import --root "$DELTA" --inbox "$INBOX" \
  --start "$FROM" --end "$TO" --calendar "$KIND_HTML" "$KIND_SOURCE" "$KIND_PIN" \
  --prior-db "$PRIOR" --grant "$GRANT" --grant-pin-file "$GRANT_PIN"
```

5. 미승인 파일은 `unbound_files`에만 표시한다. 파일 해시, 거래일·시장, 첫 행, 행 수, 여섯 값 또는 중복이 모순되면 배치 전체를 저장하지 않는다. 기존 동일 시장·날짜·SHA는 건너뛰며 정정본도 덮어쓰지 않는다. 새 원본 바이트와 정규화한 값은 `$DELTA/official-prices.sqlite3`에 별도 저장한다. 거래대금은 원본 값만 저장한다. `observations`는 이 저장소의 추가 행 수이며, 공급원 전체의 순증이 아니다.
6. 0600 프로필 JSON에 `"official_daily": "<새 증분 DB 절대 경로>"`를 추가하고 기존 `price-inventory`를 사용한다. 이전 복구 DB는 별도의 `additional`로 함께 지정할 수 있다. 조회 가격은 정규장 비수정 OHLC와 KRX 전체 세션 누적 거래량·거래대금이다. 정의가 달라진 자료는 같은 계약으로 반입하지 않는다.
