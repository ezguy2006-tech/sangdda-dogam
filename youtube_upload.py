# -*- coding: utf-8 -*-
"""
유튜브 쇼츠 자동 업로드 (YouTube Data API v3 공식 API 사용 — 계정정지 위험 없음)

최초 1회만 브라우저로 구글 로그인·동의가 필요하다. 이후에는 work\\youtube_token*.json에
저장된 리프레시 토큰으로 사람 개입 없이 계속 업로드된다 (pipeline.py가 자동 호출).

★채널이 여러 개다 (2026-08-12). 채널마다 OAuth 클라이언트와 토큰이 따로 있어야 한다.
업로드 대상은 client_secret이 아니라 "인증할 때 로그인한 구글 계정이 소유한 채널"로
정해지므로, 토큰 파일을 공유하면 엉뚱한 채널에 올라간다. CHANNELS에 프로필로 분리해 뒀고
호출부는 upload_short(..., channel="stock") 처럼 이름만 넘기면 된다.

사전 준비 (채널마다 1회, 사용자가 직접 해야 함):
  1. https://console.cloud.google.com 에서 프로젝트 생성
  2. "API 및 서비스 > 라이브러리"에서 YouTube Data API v3 사용 설정
  3. "API 및 서비스 > OAuth 동의 화면"을 외부(External)로 만들고 ★"게시"(프로덕션)까지 누른다
     — 테스트 모드로 두면 리프레시 토큰이 7일 만에 만료돼 자동 업로드가 멈춘다
  4. "API 및 서비스 > 사용자 인증 정보"에서 OAuth 클라이언트 ID 생성
     (애플리케이션 유형: 데스크톱 앱)
  5. 다운로드한 JSON을 CHANNELS에 적힌 파일명으로 저장
  6. 아래 명령을 한 번 실행해 브라우저 동의를 완료한다:
       python youtube_upload.py --auth --channel stock

주의: 별도의 "API 키"는 필요 없다. 업로드는 OAuth 클라이언트로만 가능하고, 단순 API 키는
공개 데이터 읽기 전용이라 videos.insert 에 쓸 수 없다.
"""
import argparse
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))

UPLOAD_SCOPE = ["https://www.googleapis.com/auth/youtube.upload"]
# 업로드 스코프만으로는 channels().list(mine=True)를 못 불러서 "어느 채널에 붙었는지" 확인이
# 안 된다. 계정을 잘못 골라 엉뚱한 채널에 올리는 사고가 실제로 있었으므로 신규 채널은
# readonly를 같이 받아 --whoami로 검증한다. (기존 채널 토큰은 upload 스코프뿐이라
# 여기에 readonly를 추가하면 재인증을 강요당하므로 건드리지 않는다.)
VERIFY_SCOPE = UPLOAD_SCOPE + ["https://www.googleapis.com/auth/youtube.readonly"]
# ★2026-10-13: 상따도감은 재생목록 추가·채널 설명 변경·영상 공개 상태 변경까지 코드로 한다(사용자 승인) — 관리 권한 추가.
MANAGE_SCOPE = VERIFY_SCOPE + ["https://www.googleapis.com/auth/youtube.force-ssl"]

CHANNELS = {
    # 기존 채널 — 이미 발급된 토큰을 그대로 쓰기 위해 스코프·경로를 절대 바꾸지 않는다.
    "default": {
        "label": "핫이슈·카드뉴스(기존)",
        "secret": "client_secret.json",
        "token": os.path.join("work", "youtube_token.json"),
        "scopes": UPLOAD_SCOPE,
        "account": os.environ.get("YT_DEFAULT_ACCOUNT"),   # 채널 소유 계정 이메일 (환경변수로 지정, 코드에 직접 쓰지 않는다)
    },
    # 주식 쇼츠 채널 (상따도감)
    "stock": {
        "label": "상따도감(주식)",
        "secret": "client_secret_stock.json",
        "token": os.path.join("work", "youtube_token_stock.json"),
        "scopes": MANAGE_SCOPE,
        "account": None,                    # --account 로 지정 (없으면 계정 선택 화면이 뜬다)
    },
}


def _profile(channel="default", account=None):
    if channel not in CHANNELS:
        raise RuntimeError(f"모르는 채널 '{channel}' (가능: {', '.join(CHANNELS)})")
    p = dict(CHANNELS[channel])
    p["secret"] = os.path.join(BASE, p["secret"])
    p["token"] = os.path.join(BASE, p["token"])
    if account:
        p["account"] = account
    return p


def _get_credentials(interactive=False, channel="default", account=None):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    prof = _profile(channel, account)
    creds = None
    if os.path.exists(prof["token"]):
        creds = Credentials.from_authorized_user_file(prof["token"], prof["scopes"])

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        elif interactive:
            if not os.path.exists(prof["secret"]):
                raise RuntimeError(
                    f"{prof['secret']} 이(가) 없습니다. 구글 클라우드 콘솔에서 OAuth 클라이언트"
                    "(데스크톱 앱)를 만들어 그 파일명으로 저장한 뒤 다시 실행하세요."
                )
            flow = InstalledAppFlow.from_client_secrets_file(prof["secret"], prof["scopes"])
            # ★run_local_server는 내부에서 state를 새로 만든다. authorization_url()로 URL을
            # 미리 뽑아 쓰면 반드시 MismatchingStateError가 난다. 반드시 이쪽이 출력하는
            # URL을 써야 한다.
            kw = {"port": 0, "authorization_prompt_message": "다음 주소를 브라우저에서 여세요:\n{url}\n"}
            if prof.get("account"):
                kw["login_hint"] = prof["account"]
            creds = flow.run_local_server(**kw)
        else:
            raise RuntimeError(
                f"[{prof['label']}] 유튜브 인증이 안 돼 있습니다. 최초 1회 "
                f"'python youtube_upload.py --auth --channel {channel}' 를 직접 실행해 "
                "구글 로그인을 완료하세요 (자동 실행 중에는 브라우저를 띄울 수 없습니다)."
            )
        os.makedirs(os.path.dirname(prof["token"]), exist_ok=True)
        with open(prof["token"], "w", encoding="utf-8") as f:
            f.write(creds.to_json())
    return creds


def whoami(channel="default"):
    """토큰이 실제로 어느 채널에 붙었는지 확인한다 (readonly 스코프가 있는 채널만 가능)."""
    from googleapiclient.discovery import build

    prof = _profile(channel)
    if "https://www.googleapis.com/auth/youtube.readonly" not in prof["scopes"]:
        return None
    creds = _get_credentials(interactive=False, channel=channel)
    r = build("youtube", "v3", credentials=creds).channels().list(part="snippet", mine=True).execute()
    items = r.get("items") or []
    return items[0]["snippet"]["title"] if items else None


def upload_short(mp4_path, title, description, hashtags=None, category_id="26",
                 privacy="public", publish_at=None, channel="default"):
    """유튜브 쇼츠로 업로드하고 영상 URL을 돌려준다. 예약 실행 중에는 인증이 안 돼 있으면 바로 예외를 던진다.

    publish_at에 datetime을 주면 그 시각에 자동 공개되는 예약 발행이 된다. 유튜브 API는
    예약 발행일 때 privacyStatus가 반드시 private여야 하므로 여기서 강제로 바꾼다.
    (naive datetime은 이 PC의 로컬 시간으로 보고 UTC로 변환해 보낸다.)
    """
    import datetime

    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = _get_credentials(interactive=False, channel=channel)
    youtube = build("youtube", "v3", credentials=creds)

    tags = [h.lstrip("#").strip() for h in (hashtags or []) if h and h.strip()]
    desc = (description or "").strip()
    if "#shorts" not in desc.lower():
        desc = (desc + "\n\n#Shorts").strip()

    body = {
        "snippet": {
            "title": (title or "제목 없음")[:100],
            "description": desc[:5000],
            "tags": tags[:15],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": "private" if publish_at else privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
    if publish_at:
        if publish_at.tzinfo is None:
            publish_at = publish_at.astimezone()
        body["status"]["publishAt"] = (
            publish_at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    media = MediaFileUpload(mp4_path, mimetype="video/mp4", resumable=True, chunksize=4 * 1024 * 1024)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()
    return f"https://youtube.com/shorts/{response['id']}"


def upload_long(mp4_path, title, description, tags=None, category_id="25", privacy="public",
                publish_at=None, channel="default", thumbnail=None):
    """롱폼(가로) 영상 업로드. upload_short와 달리 #Shorts를 붙이지 않고, 커스텀 썸네일을 지원한다.
    썸네일 설정은 실패해도 업로드 자체는 성공으로 친다(채널 인증 안 된 경우 등). (영상URL, 썸네일오류|None)"""
    import datetime

    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = _get_credentials(interactive=False, channel=channel)
    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {"title": (title or "제목 없음")[:100], "description": (description or "").strip()[:5000],
                    "tags": [h.lstrip("#").strip() for h in (tags or []) if h and h.strip()][:15],
                    "categoryId": category_id},
        "status": {"privacyStatus": "private" if publish_at else privacy, "selfDeclaredMadeForKids": False},
    }
    if publish_at:
        if publish_at.tzinfo is None:
            publish_at = publish_at.astimezone()
        body["status"]["publishAt"] = publish_at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    media = MediaFileUpload(mp4_path, mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    vid = response["id"]
    thumb_err = None
    if thumbnail:
        try:
            youtube.thumbnails().set(videoId=vid, media_body=MediaFileUpload(thumbnail, mimetype="image/png")).execute()
        except Exception as e:  # noqa: BLE001
            thumb_err = str(e)[:200]
    return f"https://youtu.be/{vid}", thumb_err


def main():
    # 출력을 파일로 리다이렉트하면 윈도우는 cp949로 쓰려 들어 이모지에서 UnicodeEncodeError가
    # 난다. 인증은 끝났는데 마지막 print에서 죽어 실패로 보이므로 여기서 utf-8로 고정한다.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--auth", action="store_true", help="최초 1회 브라우저 인증")
    ap.add_argument("--test", metavar="MP4", help="지정한 mp4를 비공개(private)로 테스트 업로드")
    ap.add_argument("--whoami", action="store_true", help="토큰이 붙은 채널 이름 확인")
    ap.add_argument("--channel", default="default", choices=list(CHANNELS),
                    help="업로드 대상 채널 프로필")
    ap.add_argument("--account", help="로그인할 구글 계정(채널 소유 계정). 브라우저 기본 로그인이 "
                                       "다른 계정이면 반드시 지정할 것")
    args = ap.parse_args()

    prof = _profile(args.channel, args.account)
    if args.auth:
        _get_credentials(interactive=True, channel=args.channel, account=args.account)
        print(f"✅ [{prof['label']}] 인증 완료 → {prof['token']}")
        try:
            name = whoami(args.channel)
            if name:
                print(f"   붙은 채널: {name}  ← 의도한 채널이 맞는지 확인하세요")
        except Exception as e:
            print(f"   (채널 확인 실패: {str(e)[:120]})")
        return 0
    if args.whoami:
        name = whoami(args.channel)
        print(f"{prof['label']}: {name or '(확인 불가 — readonly 스코프 없음)'}")
        return 0
    if args.test:
        url = upload_short(args.test, "테스트 업로드", "자동화 테스트입니다.",
                           privacy="private", channel=args.channel)
        print(f"✅ 업로드 완료(비공개): {url}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
