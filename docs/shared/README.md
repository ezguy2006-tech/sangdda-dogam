# 공통 인프라

상따도감과 다른 채널(핫이슈·업무·해양)이 같이 쓰는 모듈이다. 이 모듈을 고치면 다른 채널도 영향을 받는다.

## pipeline.py — 설정·텔레그램·업무 자동화

| 기능 | 위치 | 비고 |
|---|---|---|
| `.env` 읽기 `load_env()` → `CFG` | `pipeline.py:68-82` | `clip-auto\.env`의 `KEY=VALUE` 줄만 읽음. 따옴표를 벗기지 않고 변수 확장도 하지 않음 |
| 기본 봇 토큰 `TOKEN` | `pipeline.py:83` | `TELEGRAM_BOT_TOKEN` |
| LLM 키 풀 `POOL` | `pipeline.py:85` | clip-auto `gemini_keys.KeyPool`(**미확인**, 저장소 밖) |
| 상태 `load_state`/`save_state` | `pipeline.py:90-103` | `work\state.json`(`chat_id` 등) |
| 텔레그램 `tg`·`send`·`send_video`·`send_doc` | `pipeline.py:108-191` | `send`는 항상 HTML 모드. 50MB가 넘는 영상은 ffmpeg로 압축 후 전송(`:134-165`) |
| 로컬 서버 자동 기동 `ensure_server` | `pipeline.py:200-216` | 고정된 bat 파일을 `cmd /c start`로 실행 |
| 업무 파이프라인 `push`/`serve`/`produce` | `pipeline.py:389`, `:790`, `:669` | 트렌드 주제 → 카드뉴스 → 영상 → 업로드 |

## youtube_upload.py — 채널별 OAuth와 업로드

- **채널 프로필** `CHANNELS`(`youtube_upload.py:42-58`)
  - `default`(핫이슈·카드뉴스): 업로드 권한만
  - `stock`(상따도감): 업로드 + 읽기 + 관리(`youtube.force-ssl`) 권한
  - 토큰은 `work\youtube_token*.json`에 저장되며 git에서 제외된다.
- **업로드 채널은 "로그인한 구글 계정이 소유한 채널"로 정해진다.** 토큰 파일을 서로 바꿔 쓰면 다른 채널에 올라간다(`youtube_upload.py:9-11`). 확인은 `--whoami`(`:112-123`)로 한다.
- **예약 공개**(`upload_short`·`upload_long`, `:125`, `:172`): `publish_at`이 있으면 `privacyStatus`를 `private`로 강제하고 `publishAt`을 설정한다(`:154-161`, `:187-192`).
- 인증·권한 위험은 [`../SECURITY_REVIEW.md`](../SECURITY_REVIEW.md) S-2 참고.

## typecast_tts.py — 타입캐스트 음성

- **API 키·목소리**: `clip-auto\.env`의 `TYPECAST_API_KEY`, `TYPECAST_VOICE_ID`(`typecast_tts.py:10-12`, `:43-56`)
- **배속**: 서버가 처리한다(`output.audio_tempo`, `:6-8`).
- **상따도감 사용 방식**: 이 모듈이 아니라 `stock_dialog._typecast_tts`(`stock_dialog.py:352`)로 부른다. 월 한도 관리는 `tts_budget.py`가 한다.
- **실패 시**: OpenAI → 슈퍼토닉 순으로 대체한다(`stock_dialog.py:338-341`, `:385-410`).

## remote_bot.py — 폰에서 PC 조종

- **셸을 열지 않는다.** 미리 적은 작업(`JOBS`, `remote_bot.py:53-67`)만, 리스트 인자로 실행한다(`:137`).
- 사용자가 넣을 수 있는 값은 소재 번호(정수) 하나이고, 대장에 있는 번호인지 검사한다(`:237-250`). 버튼 경로는 이 검사를 건너뛴다. 보안 점검 S-3 참고.
- 주인 채팅이 아닌 메시지는 답장 없이 버린다(`:313-318`).
- 한 번에 한 작업만 돈다. 크롬 프로필 충돌을 피하기 위해서다(`:112-117`). `/중지`는 `taskkill /T /F`로 자식 프로세스까지 끝낸다(`:150-156`).
- 전용 토큰 `TELEGRAM_BOT_TOKEN_REMOTE`가 필요하다. 다른 봇과 토큰을 같이 쓰면 메시지를 빼앗긴다(`:16-19`).

## hotissue_video.py 중 상따도감이 재사용하는 부분

`stock_video`·`stock_ticker`가 `hv.`로 부르는 이름(grep으로 확인):

| 이름 | 위치 | 상따도감 사용처 | 역할 |
|---|---|---|---|
| `FONT_BOLD` | `hotissue_video.py:63` | `stock_video.py:40` | 말풍선·자막 폰트 경로(저장소 옆 `font\Gumi Romance.ttf`) |
| `synth_all` | `hotissue_video.py:692` | `stock_video.py:798`, `:901`, `stock_ticker.py:928` | 문장별 음성 합성 → (wav 목록, 길이 목록) |
| `build_subtitle_steps` | `hotissue_video.py:543` | `stock_video.py:815`, `stock_ticker.py:979` | 문장 길이에 맞춘 자막 단계 나누기(자막 타이밍) |
| `_fit_line`, `_draw_outlined` | `hotissue_video.py:521`, `:516` | `stock_video.py` | 자막 글자 크기 맞추기·외곽선 그리기 |
| (참고) `qa_check` | `hotissue_video.py:725` | 상따도감은 `hv.qa_check`를 직접 부르지 않는다. 같은 이름의 자체 함수가 `stock_video.py:726`·`stock_dialog.py:874`에 있다(완성 영상 6초 지점 프레임을 LLM으로 검사, `stock_dialog.py:874-880`) | 쇼츠 품질 검사. 롱폼 경로에서는 쓰이지 않음 |

롱폼(`stock_lf_daily`·`stock_lf_week_auto`)은 `hotissue_video`의 음성·자막을 쓰지 않는다. 음성은 `stock_dialog.synth_lines`로 만들고, 말풍선은 `stock_lf_case.bubble`이 그린다.
