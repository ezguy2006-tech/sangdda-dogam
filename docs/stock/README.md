# 상따도감 — 흐름·책임·운영

## 1. 흐름 (수집 → 대본 → 렌더 → 업로드)

```mermaid
flowchart LR
  subgraph 수집
    IDX[거래소 지수<br/>LF.fetch_index] --> X
    SNAP[네이버 시세 스냅샷<br/>T._fetch_snapshot] --> X
    DART[DART 공시 원문<br/>WK.dart_range · LF.fetch_dart_text] --> X
    CAL[market_calendar<br/>휴장·거시 일정] --> X
    US[나스닥 실적 캘린더<br/>SP.us_earnings] --> X
    IPO[38커뮤니케이션 공모주<br/>ipo_week] --> X
    NEWS[언론 RSS<br/>google_news] --> X
  end
  X[(입력 dict<br/>X / F)] --> S[build_script<br/>템플릿 대본·LLM 없음]
  S --> L{lint_script<br/>금지어·요청 1개}
  L -- 위반 --> STOP[제작 중단 + 텔레그램 알림]
  L --> TTS[tts_budget.prepare → D.synth_lines<br/>타입캐스트 → OpenAI]
  TTS --> R[stock_lf_case.render<br/>PIL 1920×1080 → ffmpeg]
  R --> P[제목·챕터·설명·썸네일]
  P --> UP[YU.upload_long<br/>예약 공개]
  UP --> TG[텔레그램 알림<br/>취소 / 지금 공개]
```

| 단계 | 장마감(평일) | 주간 일정표(일요일) |
|---|---|---|
| 수집 | `stock_lf_daily.collect` (`stock_lf_daily.py:84-194`) | `stock_lf_week_auto.collect` (`stock_lf_week_auto.py:356`) |
| 대본 | `build_script` (`stock_lf_daily.py:197`) | `build_script` (`stock_lf_week_auto.py:475`) |
| 검사 | `A.lint_script` (주간과 같은 코드, `stock_lf_week_auto.py:711`) | 같음 |
| 음성 | `TB.prepare` → `D.synth_lines` → `TB.record` (`stock_lf_daily.py:542-544`) | `D.synth_lines` (`stock_lf_week_auto.py:890`) |
| 길이 검사 | 90~300초 밖이면 중단 (`stock_lf_daily.py:43`, `:546-550`) | 120~300초 밖이면 중단 (`stock_lf_week_auto.py:48-49`, `:893-896`) |
| 렌더 | `C.render` | `C.render` |
| 업로드 | 바로 19시 예약 공개(`upload_scheduled`, `stock_lf_daily.py:463-471`) | 텔레그램 검수 후 업로드(`PB.offer`, `stock_lf_publish.py:49`) |

모든 단계의 대본은 템플릿 조립이다. 숫자·날짜는 코드가 넣고 LLM은 쓰지 않는다(`stock_lf_week_auto.py:9-11`, `stock_lf_daily.py:15`). 예전 쇼츠 경로(`stock_ticker`·`stock_dialog.make_dialog`)만 LLM으로 대사를 쓴다(`stock_dialog.py:210`).

## 2. 모듈별 책임

| 모듈 | 책임 | 상태 |
|---|---|---|
| `stock_lf_daily.py` | 평일 장마감 롱폼: 수집, 대본, 업로드, 취소 대기 | 운영 중 (`:2`) |
| `stock_lf_week_auto.py` | 일요일 이번 주 일정표 롱폼. 장마감이 import하는 공용 도우미(`won`·`josa`·`lint_script`·`parse_*`)도 여기 있음 | 운영 중 (`:2`) |
| `stock_lf_case.py` | 16:9 화면: 카드·사건 메모·말풍선·캐릭터·`render()` | 운영 중 |
| `stock_lf_publish.py` | 롱폼 검수·업로드 승인 봇, 롱폼 원장(`lf_ledger`) | 운영 중 |
| `tts_budget.py` | 타입캐스트 월 무료 한도(기본 28,000자) 장부. 넘으면 OpenAI로 전환 (`:1-10`, `:20`) | 운영 중 |
| `market_calendar.py` | KRX·미국 휴장일, FOMC·CPI·고용·PCE·금통위, 옵션 만기 | 운영 중. 2026·2027 등록. **2027 KRX 휴장일은 잠정**(`KRX_PROVISIONAL_YEARS`, 거래소 12월 공지와 대조 필요) |
| `stock_dialog.py` | 캐릭터·폰트·말풍선 그림 재료, TTS(`synth_lines`), 쇼츠 대사 LLM | 공용 |
| `stock_ticker.py` | 시세·상한가·DART 수집, 쇼츠 판정, 자동 선택(`auto_pick`), 예약 시각(`publish_time`) | 쇼츠(예전), 롱폼이 일부 import |
| `stock_video.py` | 텔레그램 전송·승인, YouTube 공개 상태·재생목록, 경로 상수(`WORK`·`OUT`) | 공용 |
| `stock_weekly.py` | 토요일 한 주 정리(판정 후속) 롱폼 (`:2`) | **미확인**(현재 예약 여부) |
| `stock_longform.py`, `stock_preview*.py`, `stock_lf_story.py`, `stock_lf_build.py`, `lf_engine.py`, `stock_lf_render.py` | 이전 형식의 롱폼 제작기·수집 함수. 롱폼이 `LF.fetch_index`·`SP.us_earnings` 등을 import | 일부 공용 |

## 3. 예약 작업과 텔레그램 승인·취소

작업 스케줄러 설정은 저장소에 없어서, 시각은 운영자가 알려 준 값이다. 코드에는 근거가 있는 것만 적었다.

| 작업 | 실행 명령 | 시각 | 코드 근거 |
|---|---|---|---|
| 토요일 주간 판정 | `python stock_weekly.py` | 토 09:00(**미확인**) | `stock_weekly.py:2-4` "토요일 롱폼" |
| 일요일 이번 주 일정표 | `python stock_lf_week_auto.py` | 일 10:00(**미확인**) | `stock_lf_week_auto.py:4` "예약 작업이 이걸 돈다" |
| 평일 장마감 롱폼 | `python stock_lf_daily.py` | 평일 15:40(**미확인**) | `stock_lf_daily.py:14` "스냅샷(15:40)", `:113-115` 16:05가 넘으면 거래대금을 말하지 않음 |

**장마감 (자동 공개 + 취소 버튼)**
1. 제작이 끝나면 `T.publish_time()`으로 공개 시각을 정한다. 오늘 19시와 지금+60분 중 늦은 쪽이다(`stock_ticker.py:1087-1090`, 시각은 `.env`의 `STOCK_PUBLISH_HOUR`).
2. 비공개 예약 업로드를 한다(`stock_lf_daily.py:463-471`).
3. 미리보기 영상·썸네일·제목 후보와 함께 [❌ 취소(비공개로)] [▶️ 지금 공개] 버튼을 보낸다(`:474-485`).
4. 공개 예정 10분 뒤까지 버튼을 기다린다(`:486`).
   - 취소: `sv.set_privacy(id, "private")`. 예약(`publishAt`)이 함께 지워진다(`stock_video.py:1075-1084`, `tests/stock_core/test_core_units.py`).
   - 지금 공개: `"public"`.

**주간 일정표 (검수 후 업로드)**
1. `PB.offer(pkg)`가 미리보기와 제목 후보 버튼을 보낸다(`stock_lf_publish.py:49-71`).
2. `lfu:<키>:<번호>`를 누르면 그 제목으로 업로드하고(`:113-135`), `lfx:<키>`를 누르면 버린다.
3. 대기는 최대 10시간이다(`stock_lf_publish.py:23`).

**토큰 주의**: 텔레그램 봇 토큰 하나당 `getUpdates` 소비자는 하나뿐이다. 평일 쇼츠와 롱폼이 같은 상따도감 토큰을 쓰므로 동시에 대기하면 서로 버튼을 빼앗는다(`stock_lf_publish.py:6`).

## 4. 숫자 출처 규칙

| 숫자 | 출처 | 근거 |
|---|---|---|
| 종목 등락률·종가 | 네이버 스냅샷의 **거래소 정규장** 필드(`regularMarketChangeRate`·`regularMarketClosingPrice`). 없을 때만 통합가(`changeRate`·`currentPrice`) | `stock_ticker.py:227-244` |
| 거래대금 | 15:40~16:05 실행일 때만 말한다. 그 뒤에는 넥스트레이드 거래가 섞이므로 생략 | `stock_lf_daily.py:110-115` |
| 코스피·코스닥 | 거래소 지수 | `stock_lf_daily.py:88-94` |
| 지난주 종목 움직임(주간) | 15:40 쇼츠 원장 `verdicts.json`(기사와 교차 확인된 값). 네이버 시세는 통합가라 차트 모양만 씀 | `stock_lf_week_auto.py:12-13`, `:340-347` |
| 유상증자 규모 | 공시 원문의 주식수×발행가가 자금조달 합계와 1% 안에서 맞을 때만 말함. 정정 공시는 변경 후 값 | `stock_lf_week_auto.py`의 `parse_rights` |
| 잠정실적 | 공시 표(백만원)에서 읽고, 공시된 증감률과 직접 계산이 0.6%p 넘게 어긋나면 버림. 적자 기준 기간의 증감률은 말하지 않음 | `parse_earnings` |
| 금액 표기 | `won()`: 억 단위 사사오입, 0.5억 미만은 "1억 원 미만" | `won` |

검증: `tests/e2e/test_flow.py`가 대사에 나오는 모든 숫자가 입력에서 유도되는지 검사한다.

## 5. 설정 키 (`clip-auto\.env`, 값은 적지 않음)

`pipeline.load_env()`가 읽는다(`pipeline.py:68-79`).

| 키 | 쓰는 곳 | 기본값(코드) |
|---|---|---|
| `TELEGRAM_BOT_TOKEN_STOCK` | 상따도감 봇(없으면 `TELEGRAM_BOT_TOKEN`) | `stock_video.py:74` |
| `TELEGRAM_CHAT_ID` | 주인 채팅(없으면 `state.json`) | `remote_bot.py:102` |
| `STOCK_TTS` | `typecast` / `openai` | `typecast` (`stock_dialog.py:344`) |
| `STOCK_TC_ANT`, `STOCK_TC_OWL`, `STOCK_TC_TEMPO` | 타입캐스트 목소리·배속 | `Woony`·`Sanghyun`·`1.4` (`stock_dialog.py:345-346`) |
| `TC_FREE_LIMIT` (환경변수) | 타입캐스트 월 한도 | `28000` (`tts_budget.py:20`) |
| `STOCK_PUBLISH_HOUR` | 예약 공개 시각 | `19` (`stock_ticker.py:1058`) |
| `STOCK_AUTO`, `STOCK_AUTO_WAIT_MIN` | 쇼츠 자동 선택·대기 | `1`·`20` (`stock_ticker.py:1056-1057`) |
| `STOCK_FORMAT` | 쇼츠 형식 | `dialog` (`stock_ticker.py:866`) |
| `STOCK_LLM`, `STOCK_OPENAI_MODEL` | 쇼츠 LLM 우선순위·모델 | `openai`·`gpt-4.1-mini` (`stock_video.py:55-57`) |
| `DART_API_KEY` | DART 회사코드·공시 | `stock_ticker.py:91`, `:125` |
| `YOUTUBE_CATEGORY_STOCK`, `YOUTUBE_PRIVACY` | 업로드 기본값 | 위치 **미확인**(grep으로 이름만 확인) |
| `TYPECAST_API_KEY`, `TYPECAST_VOICE_ID` | 타입캐스트 | `typecast_tts.py:10-12` |
| OpenAI·Gemini 키 | `pipeline.POOL`(clip-auto `gemini_keys.KeyPool`) | **미확인**(저장소 밖) |

## 6. 장애 대응 런북

| 증상 | 확인 | 조치 |
|---|---|---|
| "제작 실패" 텔레그램 알림 | 알림 문구(오류 앞 300자, `stock_lf_daily.py:604`, `stock_lf_week_auto.py:945`), `logs\stock_<날짜>.log` | 원인을 고친 뒤 같은 명령을 다시 실행. 날짜 지정은 `--date YYYY-MM-DD` |
| "대본 검사 실패: … 금지어" | 알림에 나온 줄 번호·단어 | 뉴스 제목이 원인이면 그날은 건너뛰거나 `NEWS_BAD_TITLE`(`stock_lf_week_auto.py:55`)에 추가 |
| "길이 …초 — 재료 부족 / 5분 초과" | `--facts-only`로 대본만 보기 | 재료가 적은 날은 올리지 않는 것이 정상 동작 |
| "지수가 아직 없음(장 마감 전?)" | 실행 시각 | 거래소 지수 반영 후 다시 실행(`stock_lf_daily.py:91`) |
| 연말·새해에 날짜가 이상함 | `market_calendar.py`의 `COVERED_YEARS`·`KRX_PROVISIONAL_YEARS` | 2027 KRX 휴장일은 거래소 공지(보통 12월)와 대조. PCE 2027년 1·2·10월 발표일은 비어 있음. 2028년은 2027년 하반기에 채움. 미등록 연도는 양력 고정 휴장일만 막음 |
| 음성이 갑자기 OpenAI 목소리 | `python tts_budget.py`로 이번 달 사용량 확인 | 정상(월 한도 도달). `--set N`으로 장부 보정(`tts_budget.py:67-71`) |
| 버튼을 눌러도 반응 없음 | 같은 토큰으로 다른 봇 프로세스가 대기 중인지 | 다른 대기 프로세스 종료(§3 토큰 주의) |
| 업로드 "구글 로그인을 완료하세요" | 토큰 만료·폐기 | `python youtube_upload.py --auth --channel stock`. 대화형이라 PC 앞에서 실행(`youtube_upload.py:208-230`) |
| 원격으로 멈추고 싶음 | — | 원격 봇 `/중지`(`remote_bot.py:230-233`) |
