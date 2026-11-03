# 문서 지도

상따도감(주식 유튜브 채널) 자동화 스크립트 모음의 문서다. 모든 주장에는 `파일:줄` 근거를 달았고, 저장소만으로 확인할 수 없는 것은 **미확인**으로 표시했다. 줄 번호는 `main` @ `d281490` 기준이다.

## 읽는 순서

1. [`stock/README.md`](stock/README.md): 상따도감의 흐름(수집 → 대본 → 렌더 → 업로드), 모듈별 책임, 예약 작업, 텔레그램 승인·취소, 숫자 출처 규칙, 설정 키, 장애 대응
2. [`shared/README.md`](shared/README.md): 다른 채널과 같이 쓰는 공통 인프라(`pipeline`, `youtube_upload`, `typecast_tts`, `remote_bot`, `hotissue_video`의 일부)
3. [`SECURITY_REVIEW.md`](SECURITY_REVIEW.md): 보안 점검 결과와 수정 제안(`proposed_patches/`, 적용 안 됨)

## 저장소 밖에 있어야 돌아가는 것

저장소만으로는 파이프라인이 돌지 않는다. 아래는 형제 폴더나 PC에 있어야 한다.

| 필요한 것 | 위치(코드 기준) | 근거 |
|---|---|---|
| `clip_auto` 모듈, `.env`(모든 API 키·토큰) | 저장소 옆 `clip-auto\` | `stock_video.py:25-29`, `pipeline.py:68-79` |
| 말풍선 폰트 `Gumi Romance.ttf` | 저장소 옆 `font\` | `hotissue_video.py:63` |
| 숫자 폰트 `malgunbd.ttf` | `C:\Windows\Fonts\` | `stock_dialog.py:41` |
| YouTube OAuth 비밀·토큰 | 저장소 안 `client_secret*.json`, `work\youtube_token*.json`(git 제외) | `youtube_upload.py:42-58`, `.gitignore:27-28` |
| 예약 작업(Windows 작업 스케줄러) | PC 설정 | **미확인**(저장소에 설정 파일 없음) |

## 테스트

```bash
python -m pytest tests -q
```

| 폴더 | 내용 |
|---|---|
| `tests/stock_lf` | 공시·숫자 파서, 한국어 도우미, 달력, TTS 장부, 주간·장마감 조립 |
| `tests/render` | 렌더 골든 테스트(개선 전 구현과 픽셀 비교) |
| `tests/stock_core` | `stock_ticker`·`stock_video` 공개 이름 고정과 단위 테스트 |
| `tests/e2e` | 전체 흐름 모의 실행, 숫자 출처 검사. 발견 사항은 `FINDINGS.md` |

벤치마크는 `bench/render_bench.py`다.

`.gitignore`는 허용 목록 방식이다(`.gitignore:1-3`). 새 파일은 `git add -f`로 추가해야 커밋에 들어간다.
