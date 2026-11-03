# -*- coding: utf-8 -*-
"""
업무 자동화 파이프라인
  trend-dashboard(5177) → 텔레그램 승인 → insta-cardnews(5178) → cardnews-video(5179)

  python pipeline.py --push    주제 5개를 텔레그램으로 전송
  python pipeline.py --serve   버튼 입력을 기다렸다가 선택된 주제들을 제작
  python pipeline.py --run     위 둘을 연달아 실행 (아침 자동실행용)

기존 clip-auto의 검증된 자산(.env, gemini_keys.KeyPool)을 그대로 빌려 쓴다.
세 앱은 전부 HTTP로만 조종하고 원본 코드는 건드리지 않는다.
"""
import argparse
import datetime
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

import requests

# 윈도우 기본 콘솔 코드페이지(cp949)에서 이모지·한글이 깨지거나 죽는 것을 막는다.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CLIP = os.path.join(ROOT, "clip-auto")
INSTA = os.path.join(ROOT, "insta-cardnews")
VIDEO = os.path.join(ROOT, "cardnews-video")
TREND = os.path.join(ROOT, "trend-dashboard")

WORK = os.path.join(BASE, "work")
RESULT = os.path.join(BASE, "결과")
LOGS = os.path.join(BASE, "logs")
for d in (WORK, RESULT, LOGS):
    os.makedirs(d, exist_ok=True)

STATE_FILE = os.path.join(WORK, "state.json")
HISTORY_FILE = os.path.join(WORK, "history.json")
BGM_PATH = os.path.join(VIDEO, "Soft Piano Moment.mp3")

T_URL = "http://127.0.0.1:5177"
I_URL = "http://127.0.0.1:5178"
V_URL = "http://127.0.0.1:5179"

# clip-auto의 KeyPool 재사용 (멀티 키 자동 전환)
sys.path.insert(0, CLIP)
from gemini_keys import KeyPool, QuotaExhausted  # noqa: E402
import youtube_upload  # noqa: E402


def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(os.path.join(LOGS, f"{datetime.date.today()}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_env():
    """clip-auto\\.env 를 그대로 읽는다 (토큰·API 키 공유)."""
    cfg = {}
    path = os.path.join(CLIP, ".env")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
    return cfg


CFG = load_env()
TOKEN = CFG.get("TELEGRAM_BOT_TOKEN", "")
TEXT_MODEL = CFG.get("GEMINI_TEXT_MODEL", "gemini-flash-latest")
POOL = KeyPool(CFG)
YT_PRIVACY = CFG.get("YOUTUBE_PRIVACY", "public")
YT_CATEGORY = CFG.get("YOUTUBE_CATEGORY", "26")  # 26=Howto & Style, 꿀팁/비교/순위/총정리에 적합


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(st):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────────────────
# 텔레그램
# ─────────────────────────────────────────────────────────
def _tg_post(url, **kw):
    """requests 의 연결 오류 메시지에는 URL(= /bot<토큰>/…)이 그대로 들어간다 → 토큰을 지운 오류로 바꿔 던진다."""
    try:
        return requests.post(url, **kw)
    except requests.RequestException as e:
        raise RuntimeError(f"telegram 연결 오류: {type(e).__name__}") from None


def tg(method, token=None, **params):
    r = _tg_post(f"https://api.telegram.org/bot{token or TOKEN}/{method}", json=params, timeout=60)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram {method}: {data.get('description')}")
    return data["result"]


def send(chat_id, text, buttons=None, message_id=None, token=None):
    params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if buttons:
        params["reply_markup"] = {
            "inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]
        }
    if message_id:
        params["message_id"] = message_id
        try:
            return tg("editMessageText", token=token, **params)
        except RuntimeError as e:
            # 내용이 같으면 텔레그램이 거부한다 — 무시해도 되는 상황.
            if "not modified" in str(e):
                return {"message_id": message_id}
            raise
    return tg("sendMessage", token=token, **params)


TG_SIZE_LIMIT = 50 * 1024 * 1024      # 텔레그램 Bot API 업로드 상한


def _shrink_for_telegram(path):
    """50MB를 넘으면 재인코딩해서 압축본 경로를 돌려준다.

    ★상한을 넘기면 텔레그램은 깔끔한 에러를 안 준다 — 연결이 그냥 끊긴다
    (`ConnectionResetError(10054)`). 네트워크 장애처럼 보여서 원인을 오해하기 쉽다.
    실측: 2분 7초 1080x1920 = 87MB → crf 28로 36MB. 해양 쇼츠가 길어지면서 상시로 닿는다.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return path
    if size <= TG_SIZE_LIMIT:
        return path

    sys.path.insert(0, os.path.join(ROOT, "clip-auto"))
    import clip_auto
    small = os.path.splitext(path)[0] + "_tg.mp4"
    log(f"  {size/1048576:.0f}MB — 텔레그램 한계(50MB) 초과, 압축 중...")
    for crf in (28, 32, 36):
        subprocess.run([clip_auto.FFMPEG, "-y", "-i", path,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                        "-c:a", "aac", "-b:a", "128k", small, "-loglevel", "error"],
                       check=True)
        if os.path.getsize(small) <= TG_SIZE_LIMIT:
            log(f"  압축 완료: {os.path.getsize(small)/1048576:.0f}MB (crf {crf})")
            return small
    # 세 번 깎아도 안 되면 원본을 보내고 실패 로그를 남긴다(조용히 삼키지 않는다).
    log("  ⚠ 압축해도 50MB 미만이 안 됩니다 — 전송이 실패할 수 있습니다")
    return small


def send_video(chat_id, path, caption, token=None):
    path = _shrink_for_telegram(path)
    with open(path, "rb") as f:
        r = _tg_post(
            f"https://api.telegram.org/bot{token or TOKEN}/sendVideo",
            data={"chat_id": chat_id, "caption": caption[:1000], "supports_streaming": "true"},
            files={"video": (os.path.basename(path), f, "video/mp4")},
            timeout=600,
        )
    if not r.json().get("ok"):
        log(f"  영상 전송 실패: {r.text[:200]}")


def send_doc(chat_id, path, caption="", token=None):
    with open(path, "rb") as f:
        _tg_post(
            f"https://api.telegram.org/bot{token or TOKEN}/sendDocument",
            data={"chat_id": chat_id, "caption": caption[:1000]},
            files={"document": (os.path.basename(path), f)},
            timeout=300,
        )


# ─────────────────────────────────────────────────────────
# 서버 자동 기동
# ─────────────────────────────────────────────────────────
def port_open(port):
    with socket.socket() as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_server(port, cwd, bat, name):
    if port_open(port):
        return True
    log(f"  {name} 기동 중... (포트 {port})")
    subprocess.Popen(
        ["cmd", "/c", "start", "", "/min", bat],
        cwd=cwd,
        shell=False,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    for _ in range(60):
        time.sleep(1)
        if port_open(port):
            log(f"  {name} 준비 완료")
            return True
    log(f"  ⚠ {name} 기동 실패 (포트 {port} 안 열림)")
    return False


def ensure_all():
    ok = True
    ok &= ensure_server(5177, TREND, "시작.bat", "트렌드 대시보드")
    ok &= ensure_server(5178, INSTA, "run.bat", "카드뉴스 생성기")
    ok &= ensure_server(5179, VIDEO, "시작.bat", "영상 제작기")
    return ok


# ─────────────────────────────────────────────────────────
# 1단계 · 주제 선정
# ─────────────────────────────────────────────────────────
def fetch_hot():
    """trend-dashboard에서 실시간 인기 키워드·헤드라인을 모은다."""
    seeds = []
    try:
        groups = requests.get(f"{T_URL}/api/hot?source=all", timeout=15).json().get("groups", {})
        for src in ("signal", "news", "pann", "dcbest", "fmkorea"):
            for it in (groups.get(src) or [])[:12]:
                t = (it.get("title") or "").strip()
                if 3 <= len(t) <= 45:
                    seeds.append(t)
    except Exception as e:
        log(f"  트렌드 수집 실패(무시하고 진행): {str(e)[:80]}")
    seen, uniq = set(), []
    for s in seeds:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq[:40]


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                return [h.get("topic", "") for h in json.load(f)][-40:]
        except Exception:
            pass
    return []


DAILY_BLOG = os.path.join(ROOT, "daily-blog")


def fetch_blog_recent(days=14):
    """kkachilkeconomy·medisnap 블로그가 최근 다룬 주제.

    카드뉴스(승진)와 블로그가 같은 날 같은 소재를 다루면 콘텐츠가 겹쳐 보인다.
    blogs.json에 등록된 각 블로그의 history_*.json을 읽어 최근 것만 모은다.
    daily-blog가 없거나 파일을 못 읽어도 조용히 빈 리스트로 폴백한다 — 이 기능
    없이도 카드뉴스 파이프라인은 그대로 동작해야 한다."""
    try:
        with open(os.path.join(DAILY_BLOG, "blogs.json"), encoding="utf-8") as f:
            blogs = json.load(f)
    except Exception:
        return []
    cutoff = str(datetime.date.today() - datetime.timedelta(days=days))
    out = []
    for blog in blogs:
        path = os.path.join(DAILY_BLOG, blog.get("history_file", ""))
        try:
            with open(path, encoding="utf-8") as f:
                hist = json.load(f)
            for h in hist:
                if h.get("date", "") >= cutoff:
                    t = h.get("topic") or h.get("focus_keyword")
                    if t:
                        out.append(t)
        except Exception:
            continue
    return out


def add_history(topic):
    hist = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                hist = json.load(f)
        except Exception:
            hist = []
    hist.append({"topic": topic, "date": datetime.date.today().isoformat()})
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist[-200:], f, ensure_ascii=False, indent=2)


def make_topics(n=5):
    """'저장하고 싶은' 실용 주제 위주로 n개를 뽑는다.

    경쟁 계정 분석(2026-07-31) 결과, 반응이 오는 건 시사 해설이 아니라
    꿀팁·비교·순위·총정리처럼 **저장/공유할 이유가 분명한** 콘텐츠였다.
    """
    trends = fetch_hot()
    recent_list = load_history() + fetch_blog_recent()
    recent = ", ".join(recent_list) or "(없음)"
    seed_line = ""
    if trends:
        seed_line = (
            "참고용 실시간 인기 키워드·헤드라인이다:\n"
            f"[{' / '.join(trends)}]\n"
            "단, 이걸 그대로 뉴스 해설로 만들지 말고 **독자가 써먹을 수 있는 실용 주제**로 바꿔라.\n"
            "예) '반도체주 급락' → '주가 급락장에서 손실 줄이는 3가지 원칙'\n"
        )

    prompt = f"""너는 인스타 카드뉴스 기획자다. 오늘 만들 주제 후보 {n}개를 제안한다.

★목표: '좋아요'가 아니라 **저장(북마크)과 친구에게 공유**를 부르는 주제.
읽고 끝나는 시사 해설은 반응이 없다. **나중에 다시 꺼내볼 이유**가 있어야 한다.

{seed_line}
아래 4가지 형식 중 하나에 반드시 해당해야 한다 (kind에 형식명을 넣어라):
- "꿀팁": 오늘 바로 따라 할 수 있는 구체적 방법 (예: 전기요금 줄이는 에어컨 설정법)
- "비교": A vs B를 표처럼 갈라 보여주는 것 (예: 전세보증보험 3개 상품 비교)
- "순위": TOP N / 3가지 / 5가지 형태의 리스트 (예: 다이소 가성비 주방템 5)
- "총정리": 흩어진 정보를 한 장에 모은 것 (예: 올해 바뀐 청년 지원금 총정리)

반드시 지킬 것:
- **'몰라서 못 챙기는 돈·제도·혜택'** 주제를 최소 2개 포함한다. 저장률이 가장 높다.
- 제목에 **숫자**를 넣을 수 있으면 넣는다 (3가지, TOP5, 10만원).
- 너무 큰 주제 금지. '건강관리법'(X) → '아침 공복에 물 마실 때 흔한 실수 3가지'(O)
- 정치 편향, 범죄·사건사고 선정적 묘사, 재난 피해자 자극, 특정인 비방, 연예 가십은 제외한다.
- 최근 다룬 주제는 피한다: {recent}

각 후보 형식:
- title: 20자 내외, 카드뉴스 제목으로 바로 쓸 수 있게 구체적으로
- hook: 왜 저장할지 한 줄 (25자 내)
- kind: "꿀팁" | "비교" | "순위" | "총정리" 중 하나

반드시 아래 JSON 형식으로만 답한다:
{{"topics":[{{"title":"주제","hook":"한 줄 설명","kind":"꿀팁"}}]}}"""

    data = POOL.post(
        f"{TEXT_MODEL}:generateContent",
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 1.0, "responseMimeType": "application/json"},
        },
    )
    raw = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(raw)["topics"][:n]


# ─────────────────────────────────────────────────────────
# 2단계 · 텔레그램 복수 선택
# ─────────────────────────────────────────────────────────
def build_message(topics, selected):
    lines = ["📋 <b>오늘의 카드뉴스 주제</b>", "", "만들 주제를 <b>모두</b> 눌러 선택한 뒤 ▶️ 제작 시작을 누르세요."]
    for i, t in enumerate(topics):
        mark = "✅" if i in selected else "▫️"
        badge = {"꿀팁": "💡꿀팁", "비교": "⚖️비교", "순위": "🏆순위",
                 "총정리": "📋총정리"}.get(t.get("kind"), f"🟦{t.get('kind') or '정보'}")
        lines.append(f"\n{mark} <b>{i + 1}. {t['title']}</b>  {badge}\n    <i>{t.get('hook', '')}</i>")
    if selected:
        lines.append(f"\n\n선택됨: <b>{len(selected)}개</b>")

    buttons = []
    row = []
    for i, t in enumerate(topics):
        mark = "✅" if i in selected else str(i + 1)
        row.append((f"{mark}", f"t:{i}"))
        if len(row) == 5:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([("▶️ 제작 시작", "go")])
    buttons.append([("🔄 다시 뽑기", "again"), ("❌ 오늘 쉬기", "skip")])
    return "\n".join(lines), buttons


def push(chat_id=None):
    st = load_state()
    chat_id = chat_id or st.get("chat_id")
    if not chat_id:
        raise RuntimeError("chat_id가 없습니다. clip-auto의 telegram_bot.py --setup 을 먼저 실행하세요.")

    log("주제 후보 생성 중...")
    try:
        topics = make_topics()
    except QuotaExhausted as e:
        send(chat_id, f"⚠️ 오늘 주제를 뽑지 못했어요.\n\n{e}")
        log(f"주제 생성 실패: {e}")
        return
    text, buttons = build_message(topics, [])
    msg = send(chat_id, text, buttons)
    st.update({"chat_id": chat_id, "topics": topics, "selected": [], "message_id": msg["message_id"]})
    save_state(st)
    log(f"주제 {len(topics)}개 전송 완료")


# ─────────────────────────────────────────────────────────
# 3단계 · 카드뉴스 생성 (insta-cardnews)
# ─────────────────────────────────────────────────────────
def make_cardnews(topic, out_dir):
    """제미나이 웹앱으로 이미지를 만드는 photo 모드로 생성하고, 결과를 즉시 회수한다.

    insta-cardnews는 전역 단일 작업 슬롯을 쓰고 output/card_N.jpg 를 매번 덮어쓰므로
    반드시 한 건씩 처리하고 곧바로 결과 폴더로 복사해야 한다.
    """
    r = requests.post(
        f"{I_URL}/api/generate",
        json={"topic": topic, "theme": "navy", "mode": "photo", "style": "hook"},
        timeout=60,
    )
    if r.status_code == 409:
        raise RuntimeError("카드뉴스 생성기가 이미 다른 작업 중입니다.")
    if not r.ok:
        raise RuntimeError(f"생성 요청 실패: {r.text[:200]}")

    last_step = ""
    for _ in range(360):  # 최대 30분 (제미나이 웹앱 이미지 생성이 오래 걸림)
        time.sleep(5)
        j = requests.get(f"{I_URL}/api/job", timeout=30).json()
        if j.get("step") and j["step"] != last_step:
            last_step = j["step"]
            log(f"    {last_step}")
        if j.get("error"):
            raise RuntimeError(f"카드뉴스 생성 실패: {j['error']}")
        if not j.get("running") and j.get("result"):
            result = j["result"]
            break
    else:
        raise RuntimeError("카드뉴스 생성 시간 초과")

    # /output/card_1.jpg?v=... → 실제 파일 경로
    def collect(key, sub=None):
        out = []
        for url in result.get(key, []):
            name = os.path.basename(url.split("?")[0])
            src = os.path.join(INSTA, "output", name)
            if os.path.exists(src):
                dst_dir = os.path.join(out_dir, sub) if sub else out_dir
                os.makedirs(dst_dir, exist_ok=True)
                dst = os.path.join(dst_dir, name)
                shutil.copy2(src, dst)
                out.append(dst)
        return out

    saved = collect("images")
    if not saved:
        raise RuntimeError("생성된 카드 이미지를 찾지 못했습니다.")
    # 릴스용(안내문·점 없는) 세트. 없으면 카드용으로 폴백.
    reel = collect("video_images", sub="릴스용") or saved

    return {
        "images": saved,
        "video_images": reel,
        "caption": result.get("caption", ""),
        "hashtags": result.get("hashtags", []),
        "cards": result.get("cards", []),
        "warning": result.get("warning"),
    }


# ─────────────────────────────────────────────────────────
# 4단계 · 나래이션 영상 (cardnews-video)
# ─────────────────────────────────────────────────────────
def compress_narrations(narrations, max_chars=55):
    """릴스용으로 나레이션을 다듬는다.

    너무 길면(카드당 9~10초) 유지율이 무너지고, 너무 짧으면(28자) 내용이 빈약해진다.
    카드당 5~6초 = 전체 25~32초를 목표로 '핵심 사실은 남기되 군더더기만' 걷어낸다.
    실패하면 첫 문장만 쓰는 폴백.
    """
    src = [(n or "").strip() for n in narrations]
    prompt = f"""아래는 숏폼 영상 카드별 나레이션이다. 각각을 {max_chars}자 이내로 압축하라.

규칙:
- ★핵심 사실·숫자·조건은 반드시 살린다. 이것들을 버리고 분위기만 남기면 실패다.
- 없는 내용을 지어내지 않는다. 원문에 없는 수치·출처를 추가하지 마라.
- 군더더기 수식어·반복·감상만 걷어낸다. 정보량은 유지한다.
- 듣는 사람이 이 문장만 듣고도 '무슨 얘긴지' 알 수 있어야 한다.
- 구어체 존댓말. 1번은 후킹, 마지막은 저장을 유도하는 짧은 마무리.
- 입력과 **같은 개수**로 출력한다.

입력({len(src)}개):
{json.dumps(src, ensure_ascii=False, indent=1)}

반드시 아래 JSON만 출력한다:
{{"narrations":["...","..."]}}"""
    try:
        data = POOL.post(
            f"{TEXT_MODEL}:generateContent",
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
            },
        )
        out = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])["narrations"]
        if len(out) == len(src) and all((s or "").strip() for s in out):
            log(f"    나레이션 압축: {sum(map(len, src))}자 → {sum(map(len, out))}자")
            return [s.strip() for s in out]
        log("    나레이션 압축 결과 개수 불일치 — 폴백 사용")
    except Exception as e:
        log(f"    나레이션 압축 실패(폴백 사용): {str(e)[:80]}")
    # 폴백: 첫 문장만 잘라 쓴다.
    out = []
    for n in src:
        first = re.split(r"(?<=[.!?])\s+", n)[0] if n else ""
        out.append((first or n)[:max_chars + 12] or "내용 없음")
    return out


def make_video(images, out_dir):
    """업로드 → 나레이션 추출 → TTS+BGM 합성. BGM은 Soft Piano Moment.mp3 고정."""
    files = []
    handles = []
    try:
        for p in images:
            f = open(p, "rb")
            handles.append(f)
            files.append(("images", (os.path.basename(p), f, "image/jpeg")))
        if os.path.exists(BGM_PATH):
            f = open(BGM_PATH, "rb")
            handles.append(f)
            files.append(("bgm", (os.path.basename(BGM_PATH), f, "audio/mpeg")))
        else:
            log(f"  ⚠ BGM 파일 없음: {BGM_PATH}")
        r = requests.post(f"{V_URL}/api/upload", files=files, timeout=300)
    finally:
        for f in handles:
            f.close()
    if not r.ok:
        raise RuntimeError(f"영상 업로드 실패: {r.text[:200]}")
    job_id = r.json()["jobId"]

    # 카드에서 나레이션 텍스트 추출
    r = requests.post(f"{V_URL}/api/extract", json={"jobId": job_id}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"나레이션 추출 실패: {r.text[:200]}")
    narrations = None
    for _ in range(180):
        time.sleep(5)
        s = requests.get(f"{V_URL}/api/status/{job_id}", timeout=30).json()
        if s.get("status") == "ready_review":
            narrations = s.get("narrations") or []
            break
        if s.get("status") == "error":
            raise RuntimeError(f"나레이션 추출 오류: {s.get('error')}")
    if not narrations:
        raise RuntimeError("나레이션 추출 시간 초과")

    full_narrations = list(narrations)

    # 게시글은 압축 전 원본으로 먼저 뽑는다. /api/render가 job.narrations를 압축본으로
    # 덮어쓰기 때문에, 순서를 바꾸면 게시글 품질이 같이 떨어진다.
    captions = {}
    try:
        c = requests.post(f"{V_URL}/api/caption", json={"jobId": job_id}, timeout=300)
        if c.ok:
            captions = c.json().get("captions") or {}
    except Exception as e:
        log(f"  게시글 생성 건너뜀: {str(e)[:80]}")

    # 릴스 유지율을 위해 짧게 압축 (전체 15~20초 목표)
    narrations = compress_narrations(narrations)

    # 검수 없이 그대로 합성 (자동화이므로)
    r = requests.post(
        f"{V_URL}/api/render",
        json={
            "jobId": job_id,
            "narrations": narrations,
            "ratio": "9:16",
            "effect": "zoom",
            "speed": 1.2,
            "useBgm": True,
        },
        timeout=60,
    )
    if not r.ok:
        raise RuntimeError(f"영상 합성 요청 실패: {r.text[:200]}")

    for _ in range(240):  # 최대 20분
        time.sleep(5)
        s = requests.get(f"{V_URL}/api/status/{job_id}", timeout=30).json()
        if s.get("status") == "done":
            break
        if s.get("status") == "error":
            raise RuntimeError(f"영상 합성 오류: {s.get('error')}")
    else:
        raise RuntimeError("영상 합성 시간 초과")

    mp4 = os.path.join(out_dir, "영상.mp4")
    with requests.get(f"{V_URL}/api/download/{job_id}", stream=True, timeout=600) as resp:
        resp.raise_for_status()
        with open(mp4, "wb") as f:
            for chunk in resp.iter_content(1 << 16):
                f.write(chunk)

    return {"mp4": mp4, "narrations": full_narrations,
            "reel_narrations": narrations, "captions": captions}


# ─────────────────────────────────────────────────────────
# 게시글 저장
# ─────────────────────────────────────────────────────────
def save_post(out_dir, topic, card, vid):
    path = os.path.join(out_dir, "게시글.txt")
    lines = [f"[주제] {topic}", "", "=" * 40, "■ 인스타 카드뉴스 게시글", "=" * 40, ""]
    lines.append(card.get("caption", "").strip())
    tags = card.get("hashtags") or []
    if tags:
        lines += ["", " ".join(f"#{t.lstrip('#')}" for t in tags)]

    # /api/caption 은 플랫폼별 딕셔너리를 준다:
    #   {instagram:{caption,hashtags}, tiktok:{caption,hashtags},
    #    youtube:{title,description,hashtags}, naver:{title,body,hashtags}}
    caps = (vid or {}).get("captions") or {}
    if isinstance(caps, dict) and caps:
        label = {"instagram": "인스타그램", "tiktok": "틱톡", "youtube": "유튜브 쇼츠", "naver": "네이버 클립"}
        lines += ["", "", "=" * 40, "■ 클립/릴스 게시글", "=" * 40]
        for key in ("instagram", "tiktok", "youtube", "naver"):
            c = caps.get(key)
            if not isinstance(c, dict):
                continue
            lines += ["", f"── {label[key]} ──"]
            if c.get("title"):
                lines.append(f"[제목] {c['title']}")
            body = c.get("caption") or c.get("description") or c.get("body") or ""
            if body:
                lines.append(body)
            tags = c.get("hashtags") or []
            if tags:
                lines.append(" ".join(f"#{t.lstrip('#')}" for t in tags))

    reel = (vid or {}).get("reel_narrations") or []
    if reel:
        lines += ["", "", "=" * 40, "■ 릴스 나래이션 (영상에 들어간 압축본)", "=" * 40, ""]
        for i, n in enumerate(reel, 1):
            lines.append(f"{i}. {n}")

    narr = (vid or {}).get("narrations") or []
    if narr:
        lines += ["", "", "=" * 40, "■ 나래이션 원본 (카드 전문)", "=" * 40, ""]
        for i, n in enumerate(narr, 1):
            lines.append(f"{i}. {n}")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|]', "", s).strip()[:40] or "무제"


# ─────────────────────────────────────────────────────────
# 제작 실행
# ─────────────────────────────────────────────────────────
def produce(chat_id, topics):
    day = datetime.date.today().isoformat()
    day_dir = os.path.join(RESULT, day)
    os.makedirs(day_dir, exist_ok=True)

    done, failed = [], []
    for idx, t in enumerate(topics, 1):
        topic = t["title"] if isinstance(t, dict) else str(t)
        out_dir = os.path.join(day_dir, f"{idx}_{safe_name(topic)}")
        os.makedirs(out_dir, exist_ok=True)
        log(f"[{idx}/{len(topics)}] {topic}")
        send(chat_id, f"🎨 <b>{topic}</b>\n\n카드뉴스 만드는 중... ({idx}/{len(topics)})")

        try:
            card = make_cardnews(topic, out_dir)
            log(f"  카드 {len(card['images'])}장 완료")
            send(chat_id, f"🎬 <b>{topic}</b>\n\n카드 {len(card['images'])}장 완료. 나래이션 영상 만드는 중...")

            vid = None
            try:
                vid = make_video(card.get("video_images") or card["images"], out_dir)
                log("  영상 완료")
            except Exception as e:
                log(f"  ⚠ 영상 실패(카드는 유지): {str(e)[:150]}")
                send(chat_id, f"⚠️ <b>{topic}</b>\n영상 단계 실패 — 카드뉴스는 저장했습니다.\n{str(e)[:200]}")

            post = save_post(out_dir, topic, card, vid)
            add_history(topic)

            if vid and os.path.exists(vid["mp4"]):
                send_video(chat_id, vid["mp4"], f"✅ {topic}")
                yt = ((vid.get("captions") or {}).get("youtube")) or {}
                try:
                    url = youtube_upload.upload_short(
                        vid["mp4"],
                        title=yt.get("title") or topic,
                        description=yt.get("description") or card.get("caption", ""),
                        hashtags=yt.get("hashtags") or card.get("hashtags"),
                        category_id=YT_CATEGORY,
                        privacy=YT_PRIVACY,
                    )
                    log(f"  유튜브 업로드 완료: {url}")
                    send(chat_id, f"📺 <b>{topic}</b>\n유튜브에 올렸습니다\n{url}")
                except Exception as e:
                    log(f"  ⚠ 유튜브 업로드 실패: {str(e)[:200]}")
                    send(chat_id, f"⚠️ <b>{topic}</b>\n유튜브 업로드 실패 — 영상은 저장돼 있습니다.\n{str(e)[:250]}")
            send_doc(chat_id, post, f"📝 {topic} 게시글")
            done.append(topic)
        except Exception as e:
            log(f"  ❌ 실패: {str(e)[:200]}")
            send(chat_id, f"❌ <b>{topic}</b>\n제작 실패\n\n{str(e)[:300]}")
            failed.append(topic)

    summary = [f"🏁 <b>완료</b> ({len(done)}/{len(topics)})", ""]
    if done:
        summary.append("✅ " + ", ".join(done))
    if failed:
        summary.append("❌ " + ", ".join(failed))
    summary += ["", f"📁 저장 위치:\n<code>{day_dir}</code>"]
    send(chat_id, "\n".join(summary))
    log(f"완료 {len(done)} / 실패 {len(failed)}")


# ─────────────────────────────────────────────────────────
# 버튼 대기
# ─────────────────────────────────────────────────────────
def handle(cb):
    st = load_state()
    data = cb["data"]
    chat_id = cb["message"]["chat"]["id"]
    msg_id = cb["message"]["message_id"]
    topics = st.get("topics", [])
    selected = set(st.get("selected", []))

    if data == "skip":
        send(chat_id, "알겠습니다. 오늘은 쉬어갈게요 🙌", message_id=msg_id)
        return True

    if data == "again":
        send(chat_id, "🔄 다른 주제를 뽑는 중...", message_id=msg_id)
        try:
            topics = make_topics()
        except QuotaExhausted as e:
            send(chat_id, f"⚠️ 주제를 다시 뽑지 못했어요.\n\n{e}", message_id=msg_id)
            return False
        st.update({"topics": topics, "selected": []})
        save_state(st)
        text, buttons = build_message(topics, [])
        send(chat_id, text, buttons, message_id=msg_id)
        return False

    if data.startswith("t:"):
        i = int(data.split(":")[1])
        if i in selected:
            selected.discard(i)
        else:
            selected.add(i)
        st["selected"] = sorted(selected)
        save_state(st)
        text, buttons = build_message(topics, selected)
        send(chat_id, text, buttons, message_id=msg_id)
        return False

    if data == "go":
        if not selected:
            send(chat_id, "주제를 먼저 선택해주세요. 번호 버튼을 누르면 ✅ 표시됩니다.",
                 *build_message(topics, selected)[1:], message_id=msg_id)
            return False
        picked = [topics[i] for i in sorted(selected)]
        names = "\n".join(f"  • {t['title']}" for t in picked)
        send(chat_id, f"▶️ <b>제작을 시작합니다</b> ({len(picked)}건)\n\n{names}\n\n건당 10~20분 정도 걸려요.",
             message_id=msg_id)
        if not ensure_all():
            send(chat_id, "⚠️ 일부 서버가 안 떠서 중단합니다. PC를 확인해주세요.")
            return True
        produce(chat_id, picked)
        return True

    return False


def serve(timeout=21600):
    st = load_state()
    if not st.get("chat_id"):
        raise RuntimeError("chat_id가 없습니다.")
    log(f"버튼 입력 대기 중... (최대 {timeout // 3600}시간)")
    offset = None
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            updates = tg("getUpdates", offset=offset, timeout=30, allowed_updates=["callback_query"])
        except Exception as e:
            log(f"  폴링 오류(재시도): {str(e)[:80]}")
            time.sleep(5)
            continue
        for up in updates:
            offset = up["update_id"] + 1
            cb = up.get("callback_query")
            if not cb:
                continue
            if str(cb["message"]["chat"]["id"]) != str(st["chat_id"]):      # 주인 채팅의 버튼만 처리
                log("  ⚠ 외부 채팅 버튼 무시")
                continue
            try:
                tg("answerCallbackQuery", callback_query_id=cb["id"])
            except Exception:
                pass
            try:
                if handle(cb):
                    log("처리 완료 — 대기 종료")
                    return
            except Exception as e:
                log(f"  처리 오류: {str(e)[:200]}")
                send(cb["message"]["chat"]["id"], f"⚠️ 오류가 났어요.\n{str(e)[:300]}")
    log("대기 시간 종료")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true", help="주제 후보 전송")
    ap.add_argument("--serve", action="store_true", help="버튼 입력 대기")
    ap.add_argument("--run", action="store_true", help="전송 후 바로 대기 (아침 자동실행)")
    ap.add_argument("--test", action="store_true", help="연결 테스트")
    ap.add_argument("--timeout", type=int, default=21600)
    args = ap.parse_args()

    if not TOKEN:
        print("❌ clip-auto\\.env 의 TELEGRAM_BOT_TOKEN이 비어 있습니다.")
        return 1

    if args.test:
        log("--test 실행됨 (스케줄러 경로 검증용)")
        st = load_state()
        send(st["chat_id"], "🔔 업무 자동화 연결 테스트입니다.")
        print("✅ 전송했습니다.")
        return 0
    if args.push:
        push()
        return 0
    if args.serve:
        serve(args.timeout)
        return 0
    if args.run:
        ensure_server(5177, TREND, "시작.bat", "트렌드 대시보드")
        push()
        serve(args.timeout)
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
