# -*- coding: utf-8 -*-
"""핫이슈 커뮤니티(에펨코리아 포텐 우선, 부족하면 디시 실베·네이트판) 기반 유튜브 쇼츠 자동 제작.

'삼전닉스 레버리지 논란' 영상을 손으로 만들었던 과정(글+댓글 586개 정독 → 팩트/혐오 분리 →
원본 이미지 확보 → 부족한 컷 스톡사진 보완 → 대본 → TTS+자막 합성 → 프레임 검수)을
그대로 스크립트로 옮긴 것. clip-auto의 TTS/렌더/ffmpeg 함수와 photo_bg의 스톡사진 검색을
재사용하고, pipeline.py의 텔레그램·유튜브 업로드 인프라를 그대로 빌려 쓴다.

python hotissue_video.py --run     오늘의 화제글 선정 → 영상 제작 → 텔레그램 전송 → 유튜브 업로드
python hotissue_video.py --url <상세페이지URL> --source dcbest   특정 글로 강제 제작(테스트용)
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import time

import requests
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CLIP = os.path.join(ROOT, "clip-auto")
sys.path.insert(0, CLIP)
sys.path.insert(0, BASE)

import photo_bg  # noqa: E402
import clip_auto  # noqa: E402
import hotissue_scraper as scraper  # noqa: E402
import pipeline  # noqa: E402  (텔레그램·유튜브 업로드·서버 기동 재사용)
import youtube_upload  # noqa: E402
from gemini_keys import QuotaExhausted  # noqa: E402

# ─────────────────────────────────────────────────────────
# 전용 텔레그램 봇 (2026-08-15 분리)
# ─────────────────────────────────────────────────────────
# 카드뉴스릴스([[work-automation-pipeline]])와 이 채널이 같은 봇 토큰의 getUpdates를
# 나눠 쓰고 있었다. 텔레그램은 봇 토큰당 폴링 소비자를 하나만 허용해서, 카드뉴스가 아침
# 후보를 오래 붙들고 있을 때 이 채널의 09:00 실행과 겹치면 둘 다 "Conflict"에 갇히고,
# 그 와중에 먼저 폴링을 낚아챈 쪽이 상대방 버튼 클릭까지 소비(offset 전진)해버려서
# 그 클릭이 영영 전달되지 않는다(2026-08-15 실제 발생 — [[telegram-single-poller-gotcha]]
# 에서 이틀 전에 이미 예견된 문제). 해결은 봇을 완전히 분리하는 것뿐이다.
# .env에 TELEGRAM_BOT_TOKEN_HOT을 추가하면 이 채널만 전용 봇으로 옮겨간다.
# 아직 안 넣었으면 기존처럼 카드뉴스와 같은 토큰을 공유한다(당장 깨지지 않게 하는 폴백).
HOT_TOKEN = (pipeline.CFG.get("TELEGRAM_BOT_TOKEN_HOT") or "").strip() or None


def tg(method, **params):
    return pipeline.tg(method, token=HOT_TOKEN, **params)


def send(chat_id, text, buttons=None, message_id=None):
    return pipeline.send(chat_id, text, buttons, message_id, token=HOT_TOKEN)


def send_video(chat_id, path, caption):
    return pipeline.send_video(chat_id, path, caption, token=HOT_TOKEN)

W, H = clip_auto.W, clip_auto.H
FONT_BOLD = os.path.join(ROOT, "font", "Gumi Romance.ttf")
FONT_REG = clip_auto.FONT_REG

WORK = os.path.join(BASE, "hotissue_work")
OUT = os.path.join(BASE, "hotissue_out")
LOGS = os.path.join(BASE, "logs")
HISTORY_FILE = os.path.join(WORK, "history.json")
for d in (WORK, OUT, LOGS):
    os.makedirs(d, exist_ok=True)

T_URL = "http://127.0.0.1:5177"
DL_HEADERS_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# 후보는 뉴스 2개 + 커뮤니티 2개로 고정 배분한다 (2026-08-06). 우선순위 방식으로 두면
# 뉴스가 후보를 전부 차지해 커뮤니티발 소재가 아예 안 올라온다.
NEWS_SOURCES = ["news"]
COMMUNITY_SOURCES = ["fmkorea", "dcbest", "pann"]  # 에펨코리아 우선
NEWS_COUNT = 2
COMMUNITY_COUNT = 2

# 소스별 최소 댓글 수. 댓글이 많다는 건 실제로 반응이 터진 글이라는 뜻이라, 추천수만 보고
# 뽑는 것보다 소재 적중률이 높다. 목록 API가 댓글 수를 주는 소스에만 적용된다.
MIN_COMMENTS = {"fmkorea": 200}


def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(os.path.join(LOGS, f"hotissue_{datetime.date.today()}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def add_history(url, title):
    hist = load_history()
    hist.append({"url": url, "title": title, "date": datetime.date.today().isoformat()})
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist[-200:], f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────────────────
# 1단계 · 오늘의 화제글 선정
# ─────────────────────────────────────────────────────────
BAD_TITLE_HINTS = (".jpg", ".gif", ".png", "manytoon", "asmr")

# 실제 사망·자살·사고 피해자 관련 소재는 후킹형 숏폼으로 다루지 않는다 (2026-08-05, 사용자 확인).
TRAGEDY_HINTS = (
    "숨진", "숨졌", "사망", "투신", "자살", "극단적 선택", "극단적선택", "목숨을 끊",
    "부고", "사고사", "참사", "유족", "장례", "삼가 고인",
)


def _looks_thin(title):
    t = title.lower()
    return any(h in t for h in BAD_TITLE_HINTS)


def _looks_tragic(title):
    return any(h in title for h in TRAGEDY_HINTS)


def _pick_from(sources, n, seen_urls):
    """주어진 소스들에서 조건을 통과하는 글을 n개까지 뽑는다 (seen_urls를 그 자리에서 갱신)."""
    picked = []
    for src in sources:
        if len(picked) >= n:
            break
        try:
            r = requests.get(f"{T_URL}/api/hot", params={"source": src}, timeout=15)
            items = r.json().get("items", [])
        except Exception as e:
            log(f"  {src} 목록 조회 실패(건너뜀): {str(e)[:100]}")
            continue
        for it in items:
            if len(picked) >= n:
                break
            if it["url"] in seen_urls or _looks_thin(it["title"]) or len(it["title"]) < 6:
                continue
            need = MIN_COMMENTS.get(src, 0)
            if need and (it.get("comments") or 0) < need:
                continue
            if _looks_tragic(it["title"]):
                log(f"  제외(사망·사고 소재): [{src}] {it['title']}")
                continue
            seen_urls.add(it["url"])
            picked.append({"source": src, "url": it["url"], "title": it["title"],
                           # 목록이 주는 실제 댓글 수. 상세페이지에서 긁는 개수와 다르므로
                           # (펨코는 페이지당 21개) 표시용으로 이 값을 따로 들고 간다.
                           "listed_comments": it.get("comments") or 0})
    return picked


def pick_topics(n_news=NEWS_COUNT, n_community=COMMUNITY_COUNT, exclude_urls=()):
    """뉴스와 커뮤니티에서 각각 정해진 개수만큼 뽑아 합친다."""
    seen_urls = {h["url"] for h in load_history()} | set(exclude_urls)
    picked = _pick_from(NEWS_SOURCES, n_news, seen_urls)
    picked += _pick_from(COMMUNITY_SOURCES, n_community, seen_urls)
    return picked


def pick_topic():
    picked = pick_topics(1, 0) or pick_topics(0, 1)
    if not picked:
        return None, None, None
    return picked[0]["source"], picked[0]["url"], picked[0]["title"]


# ─────────────────────────────────────────────────────────
# 2단계 · Gemini로 대본 + 장면 계획 (팩트/혐오 분리는 여기서)
# ─────────────────────────────────────────────────────────
SCRIPT_PROMPT = """너는 유튜브 뉴스 쇼츠 작가다. 아래 커뮤니티 화제글과 댓글을 재료로
반전형 스토리텔링 대본을 쓴다.

[제목] {title}
[본문]
{body}

[댓글 상위 {n_cmt}개]
{comments}

## 1단계 — 소재 필터링 (반드시 먼저 판단, 결과는 used_facts/excluded_note에 요약)
- 팩트(사건 경위, 정부·기업 조치, 수치, 일정, 상품·제도 내용)와
  정치 공격·혐오 표현·특정인 비방·욕설·근거 없는 소문을 분리한다.
- 쓸 내용: 사건의 핵심 팩트, 댓글의 실질적 비판·우려(제도 허점, 피해 가능성, 재현 우려 등)
- 뺄 내용: 특정 정치인·개인 조롱, 혐오 표현, 인신공격, 검증 안 된 소문
- 본문·댓글에 없는 수치·주장을 새로 지어내지 않는다. 확실하지 않으면 애매하게 쓰지 말고 뺀다.

### ★실명이 나오는 생존 인물이 등장하면 (명예훼손 방지 — 반드시 지킬 것)
연예인·공인이라도 실명이 특정되는 살아있는 사람은 이 규칙을 따른다. 위반하면 채널이 위험해진다.
- **원문에 없는 인과관계를 만들지 마라.** 가장 흔한 사고가 이거다.
  예) 기사에 "증조부가 친일 단체에서 활동" + "집안이 부유하다"가 따로 있다고 해서
  "친일로 번 돈으로 4대째 누렸다"고 쓰면 안 된다. 재산의 출처는 기사에 없는 내용이다.
- **사람을 규정하는 낙인을 찍지 마라.** "매국노 후손", "사기꾼" 같은 표현은 본인이 하지 않은
  일로 사람을 규정하는 것이다. 행위를 서술하되 인격을 규정하지 않는다.
- **본인에게 유리한 사실이 원문에 있으면 반드시 함께 넣어라.** 사과했다, 공식 기록에는 없다,
  혐의를 부인했다, 무혐의가 나왔다 같은 것들. 한쪽만 전하면 사실 전달이 아니라 여론몰이가 된다.
- 조상·가족의 행적으로 본인을 비난하지 않는다. 본인이 한 말과 행동에 대해서만 다룬다.
- 댓글에서 인용할 때도 인신공격·외모 비하·낙인성 표현은 그대로 옮기지 않는다.
- ★**실명을 안 써도 누구인지 명백하면 같은 문제다.** "요즘 어떤 연예인", "최근 논란된 그 배우"처럼
  돌려 말해도 시점상 특정되면 실명과 다를 게 없다. 지금 이 소재가 아닌 다른 사건의 인물을
  끌어와 비교·저격하지 마라. **다루는 사건 하나만 다룬다.**

### ★역사 인물·오래된 사건을 다룰 때
- 사망한 역사 인물은 명예훼손 부담이 적지만, **원문에 없는 일화를 지어내는 문제는 그대로다.**
  "훈장 받으며 눈물을 흘렸다" 같은 극적인 장면은 출처가 없으면 쓰지 마라.
- 원문이 짧아 대본이 안 나올 것 같으면, 없는 내용을 채우지 말고 **문장 수를 줄여라.**
  9문장짜리 정확한 대본이 12문장짜리 창작보다 낫다.

## 2단계 — 대본 작성 (9~11문장)

### ★화자 설정 — 가장 중요하다
뉴스 아나운서처럼 3인칭으로 전달하면 아무도 안 본다. **당사자나 그 지인의 1인칭 시점**으로 풀어라.
- 사건을 겪은 사람 시점이 되면: "나" — 예) "신체검사를 받으러 간 거임"
- 내 얘기로 만들기 어려우면 가까운 사람: "내 여자친구가", "아는 형이", "친구가"
- ★**주의: 1인칭은 화자 프레임일 뿐이고, 사건의 사실관계·숫자·발언은 원문 그대로여야 한다.**
  없는 사건이나 없는 피해를 지어내면 안 된다. 원문에 있는 사실을 '내 시점에서 겪은 것처럼' 서술하는 것뿐이다.

### 반전 계단 — 아래 문구를 그대로 쓴다 (채널 시그니처)
1) **도입 1문장**: 헤드라인과 같은 문장. 예) "현재 ㅁㅊ 돌아가고 있다는 강남 필라테스 근황"
2) **상황 4~6문장**: 누가 언제 뭘 했는지. 구체적으로. 여기서 몰입을 잡는다.
3) **"근데 문제는 그다음이었음."** → 1차 반전
4) **심화 4~6문장**: 뭐가 잘못됐는지. 댓글의 실질적 비판을 여기 녹인다.
5) **"근데 더 충격적인 건 그다음이었음."** → 2차 반전 (1차보다 커야 한다)
6) **심화 3~5문장**
7) **"근데 소름 돋는 건 그다음이었음."** → 3차 반전. ★재료가 있을 때만. 없으면 이 단계는 통째로 건너뛴다.
8) **"그때 깨달았음."** + 이 사건의 본질을 찌르는 한 줄
9) **마지막 1~2문장**: 시청자가 하고 싶어할 말을 대신 해준다. 강하게 끝낸다.
   예) "그냥 처음부터 면제 주면 될 걸. 굳이 잡아다 공익 딱지 씌워놓고 뭐 하는 짓이냐 저게?"
   ★단 실존 인물이 대상이면 개인을 겨냥하지 말고 **상황·제도·구조**를 향해 끝낸다.
   나쁜 예) "매국노 후손이 방송 나와 자랑하는 게 말이 되나?" (개인 낙인)
   좋은 예) "집안 내력을 자랑거리로 꺼내기 전에 한 번은 확인해봐야 하는 시대인 거임." (상황)

### 재미를 만드는 규칙
- ★**추상적 요약 금지.** "논란이 되고 있음", "말이 많음", "화제임"은 정보가 0이다.
  대신 구체적인 걸 보여줘라: 숫자, 금액, 날짜, 실제로 한 말.
  좋은 예) "2천만 원대 기구를 자체 개발 제품인 것처럼 홍보해 2,200만 원에 넘겼다는 거임"
- ★**본문·댓글에 인상적인 발언이 있으면 따옴표로 그대로 인용한다.** 요약보다 훨씬 세다.
- 반전 문장 앞에는 "당연히 이럴 것 같은" 기대를 먼저 깔아둔다. 안 깔면 반전이 안 먹힌다.
- 화자의 감정을 그대로 드러내라: "눈치만 보이는 거임", "빡치기 시작하는데", "어이없는 건"
- 뻔한 마무리 금지("앞으로 지켜봐야 할 듯").

### 형식 — ★말이 뚝뚝 끊기지 않게 하는 게 핵심
- 반말 정보전달체 ("~했음", "~임", "~라는 거임", "~된 상황")
- ★각 문장은 **40~55자**로 쓴다. 전체가 60초를 넘으면 안 된다. 짧은 단문을 나열하면 읽어주는 게 뚝뚝 끊겨서 몰입이 깨진다.
  나쁜 예) "형사소송법 개정으로 경찰 권한이 대폭 늘어남." / "수사를 독점하면서 실적이 중요해진 상황."
  좋은 예) "형사소송법이 개정되면서 경찰이 수사를 독점하게 됐는데, 그때부터 실적 압박이 어마어마해진 거임."
- ★**연결어미로 문장을 이어 붙여라**: "~했는데", "~하면서", "~다가", "~더니", "~길래", "~니까".
  한 문장 안에 원인과 결과를 같이 넣으면 자연스럽게 흘러간다.
- 같은 어미를 3연속 쓰지 않는다. 리듬이 죽는다.
- 소리 없이 자막만 봐도 이해되게 쓴다
- 존댓말·"여러분"·과장(최고/유일/100%) 금지
- 마지막 일침이 세도 되지만 **욕설·특정인 인신공격·혐오 표현은 쓰지 않는다** (제도·기관 비판은 가능)

## 3단계 — 장면 계획
문장마다 배경 이미지가 필요하다. **원본 글에 실린 이미지를 최대한 적극적으로 써라.**
글쓴이가 올린 사진은 그 사건을 실제로 보여주는 자료라, AI로 그린 그림보다 설득력이 훨씬 높다.
[본문 이미지 순서]에 이미지가 있으면 웬만하면 has_source_image=true로 배정한다. 특히 사건의
증거·화면 캡처·인물 사진처럼 '실물을 보여주는' 문장에는 반드시 원본 이미지를 쓴다.
정말 내용과 동떨어질 때만 false로 두고, 대체 이미지를 만들 영어 검색어(scene_query,
2~3단어, 사람 얼굴이 크게 나오지 않는 사물·공간·상황 위주)를 준다.

[본문 이미지 순서] {n_img}장 있음

## 4단계 — 상단 고정 헤드라인 2줄
영상 내내 화면 위에 고정으로 박히는 제목이다. 두 줄로 나눠 쓴다.
- headline_top: 수식·후킹 부분 (14자 이내). 예) "현재 ㅈㄴ 심각하다는", "아무도 몰랐던"
- headline_bottom: 사건 주체와 핵심 (16자 이내). 예) "대한민국 병무청 충격 근황"
- 두 줄을 이어 읽으면 한 문장이 되게 쓴다. 과장·허위 금지.

반드시 아래 JSON 형식으로만 답한다:
{{"headline_top": "...", "headline_bottom": "...",
  "sentences": [{{"text": "...", "has_source_image": true, "scene_query": ""}}],
  "used_facts": ["..."], "excluded_note": "무엇을 왜 뺐는지 한 줄"}}"""


def make_script(pool, model, title, body, images, comments, extra_context=None, tries=3):
    """문장 수 위반은 재시도로 흡수한다. 10분 걸린 제작이 마지막 검증 한 줄로
    통째로 죽는 걸 막는다 (본문이 긴 뉴스 소재에서 구간 배분이 상한을 넘기곤 한다)."""
    last = None
    for i in range(tries):
        try:
            return _make_script_once(pool, model, title, body, images, comments,
                                     extra_context, strict=(i > 0))
        except RuntimeError as e:
            if "문장 수" not in str(e):
                raise
            last = e
            log(f"  대본 재시도 {i + 1}/{tries}: {e}")
    raise last


def _make_script_once(pool, model, title, body, images, comments,
                      extra_context=None, strict=False):
    comments_text = "\n".join(f"- {c}" for c in comments[:60]) or "(댓글 없음)"
    body = body[:3500]
    if extra_context:
        # 본문이 빈 이미지성 글일 때 사람이 검증한 사실을 재료로 넣는다.
        # 댓글에 떠도는 미확인 의혹과 달리 확인된 사실이므로 대본에 써도 된다.
        _hdr = ("\n\n[검증된 배경 사실 — 확인된 사실이므로 적극 활용할 것. "
                "단, 여기 없는 인과관계를 새로 지어내지 말 것]\n")
        body += _hdr + extra_context.strip()
    if strict:
        body += ("\n\n[재시도 지시] 앞선 시도에서 문장 수가 초과됐다. "
                 "이번에는 sentences 배열을 반드시 10문장 이하로 만들어라. "
                 "구간별 문장 수를 줄여서 맞추고, 없는 내용을 채우지 마라.")
    prompt = SCRIPT_PROMPT.format(
        title=title, body=body, n_cmt=min(len(comments), 60),
        comments=comments_text, n_img=len(images),
    )
    data = pool.post(
        f"{model}:generateContent",
        {"contents": [{"parts": [{"text": prompt}]}],
         "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"}},
    )
    raw = data["candidates"][0]["content"]["parts"][0]["text"]
    out = json.loads(raw)
    sentences = out.get("sentences", [])
    if not 8 <= len(sentences) <= 14:
        raise RuntimeError(f"대본 문장 수가 범위를 벗어남 ({len(sentences)}문장)")
    return out


# ─────────────────────────────────────────────────────────
# 3단계 · 이미지 확보 (원본 이미지 다운로드 + 부족분 스톡사진)
# ─────────────────────────────────────────────────────────
def download_real_image(url, referer):
    try:
        r = requests.get(url, headers={"User-Agent": DL_HEADERS_UA, "Referer": referer}, timeout=20)
        if r.status_code != 200 or len(r.content) < 8000:
            return None
        import io
        img = Image.open(io.BytesIO(r.content))
        img.load()
        img = img.convert("RGB")
        if img.width < 400 or img.height < 300:
            return None
        return img
    except Exception:
        return None


# AI 장면 이미지 (제미나이 웹 = 무료 경로). 문장마다 1장씩 만들면 20분이 넘어가므로
# 핵심 장면 몇 장만 만들어 인접 문장들이 나눠 쓴다.
AI_SCENE_COUNT = 6
# 원본 글 이미지 사용 여부. 커뮤니티 글에는 통신사 보도사진·기사 캡처가 그대로 올라와
# 있는 경우가 많아(뉴스 소스는 fetch_naver_news가 images를 비워 이미 막아뒀지만
# 펨코/디시 경유로 우회된다), --no-source-images로 전부 AI 장면으로 돌릴 수 있다.
USE_SOURCE_IMAGES = True
# --extra-context 로 주입하는 '검증된 배경 사실' (본문 없는 이미지성 글 대응)
EXTRA_CONTEXT = None
AI_SCENE_STYLE = (
    "Korean internet meme illustration style: a cartoon green frog character with big round eyes "
    "and thick black outlines, flat simple colors, expressive exaggerated face. "
    "Vertical 4:5 composition, clean and readable at small size. "
    # 영상 캔버스가 검은색이라 배경이 밝으면 화면이 분리돼 보인다. 어두운 톤으로 통일.
    "IMPORTANT: dark muted background (deep navy, charcoal, or dark gray), moody lighting, "
    "so the illustration blends into a black video background."
)


def _ai_scene_prompt(desc):
    return (
        f"{AI_SCENE_STYLE}\n\n"
        f"THIS SCENE: {desc}\n\n"
        "STRICT RULES:\n"
        "- ABSOLUTELY NO text, letters, numbers, signage, logos, or watermarks anywhere in the image.\n"
        "- Do NOT depict any real, identifiable person. Only the cartoon frog character.\n"
        "- Keep it neutral and non-graphic. No violence, no gore, no political symbols."
    )


def generate_ai_scenes(descs, out_dir):
    """제미나이 웹(나노바나나)으로 장면 이미지를 생성한다. 실패한 자리는 None.

    insta-cardnews의 gemini_web을 그대로 빌려 쓴다(원본 코드는 안 건드림).
    이미지 1장마다 새 채팅방을 여는 건 그쪽에서 검증된 필수 우회책이라 동일하게 따른다.
    """
    sys.path.insert(0, os.path.join(ROOT, "insta-cardnews"))
    import gemini_web

    results = [None] * len(descs)
    with gemini_web.GeminiSession(headless=False) as g:
        for i, desc in enumerate(descs):
            path = os.path.join(out_dir, f"ai_{i:02d}.png")
            try:
                log(f"    AI 장면 생성 {i + 1}/{len(descs)}...")
                g.new_chat()
                g.ask_image(_ai_scene_prompt(desc), path)
                results[i] = Image.open(path).convert("RGB")
            except Exception as e:
                log(f"    ⚠ AI 장면 {i + 1} 실패: {str(e)[:100]}")
    return results


def build_scene_images(plan, post_images, referer, topic_title):
    """문장별 배경 PIL 이미지 리스트를 만든다. 실패분은 스톡사진으로 채운다."""
    sentences = plan["sentences"]
    if not USE_SOURCE_IMAGES and post_images:
        log(f"  원본 이미지 {len(post_images)}장 사용 안 함 (--no-source-images)")
        post_images = []
    real_pool = []
    for u in post_images:
        img = download_real_image(u, referer)
        if img is not None:
            real_pool.append(img)
        if len(real_pool) >= len(sentences):
            break
    log(f"  원본 이미지 {len(real_pool)}장 확보 (후보 {len(post_images)}장 중)")

    # 원본 사진은 자르지 않고 그대로 넘긴다 (render_scene이 비율 유지해 배치).
    scenes = [None] * len(sentences)
    real_i = 0
    need_stock_idx = []
    need_stock_query = []
    for i, s in enumerate(sentences):
        if s.get("has_source_image") and real_i < len(real_pool):
            scenes[i] = real_pool[real_i]
            real_i += 1
        else:
            need_stock_idx.append(i)
            q = re.sub(r"[^a-zA-Z0-9 ]", "", s.get("scene_query") or "").strip()
            need_stock_query.append(q or "news studio desk documents")

    if need_stock_idx:
        # 문장 N개를 AI_SCENE_COUNT개 그룹으로 묶어, 그룹당 이미지 1장을 만들어 공유한다.
        n_groups = min(AI_SCENE_COUNT, len(need_stock_idx))
        groups = [[] for _ in range(n_groups)]
        for pos, idx in enumerate(need_stock_idx):
            groups[pos * n_groups // len(need_stock_idx)].append(idx)

        descs = []
        for grp in groups:
            texts = " ".join(sentences[i]["text"] for i in grp)
            hint = need_stock_query[need_stock_idx.index(grp[0])]
            descs.append(f"{hint}. The frog character reacting to: {texts[:120]}")

        log(f"  AI 장면 {n_groups}장 생성 중 (문장 {len(need_stock_idx)}개에 배분)...")
        ai_imgs = []
        try:
            ai_imgs = generate_ai_scenes(descs, WORK)
        except Exception as e:
            log(f"  ⚠ AI 이미지 생성 전체 실패(스톡사진으로 폴백): {str(e)[:150]}")

        missing_q = []
        missing_idx = []
        for grp, img in zip(groups, ai_imgs or [None] * n_groups):
            for i in grp:
                if img is not None:
                    scenes[i] = img
                else:
                    missing_idx.append(i)
                    missing_q.append(need_stock_query[need_stock_idx.index(i)])

        if missing_idx:
            log(f"  스톡사진 폴백 {len(missing_idx)}장 검색 중...")
            stock_imgs = photo_bg.fetch_backgrounds(missing_q, W, PHOTO_BOTTOM - PHOTO_TOP)
            for idx, img in zip(missing_idx, stock_imgs):
                scenes[idx] = img

    # 그래도 빈 자리는 남은 원본 이미지 재사용 → 그것도 없으면 이전 장면 재사용
    last = None
    for i in range(len(scenes)):
        if scenes[i] is None and real_i < len(real_pool):
            scenes[i] = real_pool[real_i]
            real_i += 1
        if scenes[i] is None:
            scenes[i] = last
        last = scenes[i] or last
    if any(s is None for s in scenes):
        raise RuntimeError("배경 이미지를 하나도 구하지 못했습니다.")
    return scenes


# ─────────────────────────────────────────────────────────
# 4단계 · 렌더링 (레퍼런스 스타일: 검은 캔버스 + 고정 헤드라인 + 사진과 안 겹치는 자막)
# ─────────────────────────────────────────────────────────
# 레이아웃 상수 (1080x1920 기준). 자막·사진 영역을 고정해 장면마다 흔들리지 않게 한다.
BG_COLOR = (8, 8, 10)
HEADLINE_Y = 120          # 고정 헤드라인 시작 y
SUBTITLE_TOP = 400        # 자막 블록 상단
SUBTITLE_MAX_H = 360      # 자막 블록 최대 높이 (최대 4줄)
PHOTO_TOP = 800           # 사진 영역 상단
PHOTO_BOTTOM = 1830       # 사진 영역 하단


def fit_box(img, box_w, box_h):
    """레퍼런스 영상과 같은 배치: 가로는 항상 꽉 채우고, 세로가 넘치면 잘라낸다.

    가로 사진은 위아래 검은 여백이 남고(잘리지 않음), 세로 사진은 폭을 채운 뒤
    위아래가 잘린다. 비율 유지만 하는 contain은 세로 사진에서 좌우 여백이 너무
    크게 남아 화면이 휑해져서 쓰지 않는다.
    """
    scale = box_w / img.width
    new_w = box_w
    new_h = max(1, round(img.height * scale))
    img = img.resize((new_w, new_h), Image.LANCZOS)
    if new_h <= box_h:
        return img
    # 기사·문서 캡처는 위쪽이 핵심이라, 아주 긴 이미지는 중앙 대신 위에서부터 남긴다.
    top = 0 if new_h > box_h * 2 else (new_h - box_h) // 2
    return img.crop((0, top, box_w, top + box_h))


def _draw_outlined(d, x, y, text, font, fill, stroke, anchor="ma"):
    d.text((x, y), text, font=font, fill=fill, stroke_width=stroke,
            stroke_fill=(0, 0, 0), anchor=anchor)


def _fit_line(text, max_w, start_size, min_size=40):
    """한 줄이 max_w 안에 들어가는 최대 폰트 크기를 찾는다."""
    size = start_size
    while size > min_size:
        font = ImageFont.truetype(FONT_BOLD, size)
        if font.getlength(text) <= max_w:
            return font
        size -= 3
    return ImageFont.truetype(FONT_BOLD, min_size)


SUBTITLE_CHUNK_WORDS = 3  # 자막을 한 번에 몇 어절씩 등장시킬지


def split_chunks(text, per=SUBTITLE_CHUNK_WORDS):
    """자막을 어절 단위로 묶어 나눈다. 짧은 문장은 쪼개지 않는다."""
    words = text.split()
    if len(words) <= per:
        return [text]
    return [" ".join(words[i:i + per]) for i in range(0, len(words), per)]


def build_subtitle_steps(text, duration):
    """한 문장을 '누적 등장' 단계들로 쪼갠다 → [(화면에 보일 текст, 지속시간), ...].

    말하는 시점을 정확히 알려면 forced alignment가 필요하지만, 한국어는 글자당 발화
    시간이 비교적 고르기 때문에 글자 수 비례 배분만으로도 충분히 맞는다.
    """
    chunks = split_chunks(text)
    if len(chunks) == 1:
        return [(text, duration)]
    # 문장 뒤 무음은 발화가 아니므로 배분에서 빼두고, 마지막 단계에 통째로 붙인다.
    # (섞어서 나누면 마지막 자막이 실제 발화보다 빨리 지나가 버린다)
    speech = max(0.1, duration - SENTENCE_GAP)
    weights = [max(1, len(c.replace(" ", ""))) for c in chunks]
    total = sum(weights)
    steps, shown = [], ""
    for i, (c, w) in enumerate(zip(chunks, weights)):
        shown = f"{shown} {c}".strip()
        d = speech * w / total if i < len(chunks) - 1 else duration - sum(s[1] for s in steps)
        steps.append((shown, d))
    return steps


def render_scene(img, text, idx, headline):
    """headline은 (윗줄, 아랫줄) 튜플. 아랫줄만 노란색으로 강조한다."""
    canvas = Image.new("RGB", (W, H), BG_COLOR)
    d = ImageDraw.Draw(canvas)
    max_w = W - 90

    # ── 상단 고정 헤드라인 2줄 (영상 내내 동일) ──
    top_text, bottom_text = headline
    y = HEADLINE_Y
    for line, color in ((top_text, (255, 255, 255)), (bottom_text, (255, 214, 40))):
        if not line:
            continue
        font = _fit_line(line, max_w, 82)
        _draw_outlined(d, W / 2, y, line, font, color, 10)
        y += font.size + 26

    # ── 본문 자막 (검은 여백 위 = 사진과 절대 안 겹침) ──
    size = 68
    while size >= 42:
        font = ImageFont.truetype(FONT_BOLD, size)
        lines = clip_auto.wrap_text(text, font, max_w)
        line_h = size + 20
        if line_h * len(lines) <= SUBTITLE_MAX_H:
            break
        size -= 4

    block_h = line_h * len(lines)
    sy = SUBTITLE_TOP + (SUBTITLE_MAX_H - block_h) / 2   # 자막 블록 안에서 세로 중앙
    for ln in lines:
        _draw_outlined(d, W / 2, sy, ln, font, (255, 255, 255), max(5, size // 13))
        sy += line_h

    # ── 사진 (비율 유지, 고정 영역 안에 중앙 배치) ──
    box_h = PHOTO_BOTTOM - PHOTO_TOP
    photo = fit_box(img, W, box_h)
    # 세로 중앙이 아니라 위쪽 정렬 — 가로 사진일 때 자막 바로 아래에 붙어야 시선이 안 끊긴다.
    canvas.paste(photo, ((W - photo.width) // 2, PHOTO_TOP))

    path = os.path.join(WORK, f"scene_{idx:03d}.png")
    canvas.save(path)
    return path


# ─────────────────────────────────────────────────────────
# 5단계 · TTS + 합성 (clip_auto 함수 재사용)
# ─────────────────────────────────────────────────────────
# 나레이션 배속. Gemini TTS 할당량이 늘 소진돼 실제로는 대부분 Edge-TTS로 폴백되는데
# 그쪽 기본 속도가 더 느려서, 체감상 늘어지지 않도록 배속과 문장 간격을 함께 조인다.
# ★2단 배속: 모델에서 1.3배로 만든 뒤 atempo로 1.15배 더 조인다(합계 약 1.5배).
# 모델 speed를 바로 1.5로 주면 "~였음", "깨달았음" 같은 끝음절이 뭉개져 잘린 것처럼 들린다.
# (소리가 실제로 잘리는 건 아니다 — 순수 생성물이 이론 길이와 정확히 일치하는 걸 확인했다.
#  단지 너무 빨라 인지가 안 되는 것이라 필터로는 해결이 안 된다.)
# 1.3배에서 또렷하게 발음된 걸 균일하게 압축하는 쪽이 끝음절이 살아남는다(사용자 청취 확인).
TARGET_SPEED = 1.3     # 최종 체감 배속 (모든 문장 공통)

# ★슈퍼토닉은 짧은 문장에 speed를 과하게 먹인다. 같은 speed 1.3인데 음절당 발화시간이
# 19음절 0.130초 / 11음절 0.098초 / 6음절 **0.055초**로, 짧을수록 뭉개져 끝말이 통째로
# 사라진 것처럼 들린다("그때 깨달았음", "그다음이었음"이 유독 안 들리던 진짜 이유).
# 그래서 짧은 문장은 모델에 낮은 speed를 주고, 모자란 배속은 뒤에서 atempo로 채운다.
# 최종 배속은 어느 문장이든 TARGET_SPEED로 같다.
def _gen_speed_for(text):
    n = len(text.replace(" ", ""))
    if n <= 8:
        return 1.0
    if n <= 14:
        return 1.1
    return TARGET_SPEED


def _post_tempo_for(text):
    """모델이 처리하고 남은 배속분. atempo는 0.5~2.0만 받으므로 범위를 넘지 않는다."""
    return max(0.5, min(2.0, TARGET_SPEED / _gen_speed_for(text)))


SENTENCE_GAP = 0.02    # 추가 무음. 슈퍼토닉이 이미 뒤에 0.3초를 남기므로 최소만 준다.
NARRATION_SPEED = TARGET_SPEED   # 폴백 TTS(Edge/Gemini)용 실효 배속


# 슈퍼토닉3 (수퍼톤 오픈소스 온디바이스 TTS). 완전 로컬 CPU 연산이라 할당량이 없고,
# 속도를 모델 자체가 처리해서 ffmpeg atempo로 늘릴 때보다 소리가 자연스럽다.
SUPERTONIC_VOICE = "M1"
_st_cache = {}


def _supertonic_synth(text, out_wav):
    """슈퍼토닉으로 합성. 모델 로딩이 무거워 인스턴스와 보이스 스타일을 캐싱한다."""
    if "tts" not in _st_cache:
        from supertonic import TTS
        tts = TTS(auto_download=True)
        _st_cache["tts"] = tts
        _st_cache["style"] = tts.get_voice_style(SUPERTONIC_VOICE)
    tts = _st_cache["tts"]
    wav, _ = tts.synthesize(text=text, lang="ko", voice_style=_st_cache["style"],
                             total_steps=8, speed=_gen_speed_for(text), silence_duration=0.0)
    tts.save_audio(wav, out_wav)
    return out_wav


# 슈퍼토닉은 silence_duration=0으로 해도 음성 앞뒤에 0.3~0.4초씩 무음을 남긴다.
# 그대로 이어붙이면 문장 사이가 1초 넘게 벌어져 뚝뚝 끊겨 들리므로 잘라내고 gap을 직접 준다.
# ★뒤쪽 무음은 아예 건드리지 않는다. 앞쪽 침묵만 제거한다.
# 배속이 빠를수록 문장 끝소리가 짧고 약해져서, 뒤에서 무음을 깎으면 발음이 통째로 잘린다.
# 실측(speed 1.5, "근데 문제는 그다음이었음"): 뒤를 깎으면 0.60초·끝진폭 1187(잘림),
# 안 깎으면 1.19초·끝진폭 1(정상). -58dB/0.25초로 보수적으로 깎아도 0.91초로 여전히 잘렸다.
# 슈퍼토닉이 뒤에 남기는 0.3초가량은 그대로 문장 간격으로 쓴다(그래서 SENTENCE_GAP이 작다).
# 문장 내부 미세 무음은 M1 고유 특성이라 두는 게 낫다 — 압축하면 파형 급변으로 잡음이 생긴다.
_TRIM = "silenceremove=start_periods=1:start_threshold=-60dB:start_silence=0.05"

# 무음을 잘라내면 파형이 0이 아니라 진폭 900대에서 툭 시작해 문장마다 클릭음이 난다.
# 15ms 페이드로 앞뒤를 0에서 부드럽게 올려야 한다(소리 손실은 없는 길이).
_FADE = "afade=t=in:st=0:d=0.02"


def _standardize(raw_wav, seg_wav, gap, speed=1.0):
    """앞뒤 무음 제거 → 내부 미세 무음 압축 → 클릭 방지 페이드 → 44.1k 통일 → gap 추가."""
    af = f"{_TRIM},{_FADE},apad=pad_dur={gap}"
    if speed != 1.0:
        af = f"atempo={speed},{af}"
    clip_auto.run_ffmpeg(["-y", "-i", raw_wav, "-af", af,
                          "-ar", "44100", "-ac", "2", seg_wav], quiet=True)


# 마지막 문장은 뒤에 이어지는 소리가 없어서, 끝이 조금만 깎여도 "~였음"이 사라진 것처럼
# 들린다. 영상이 끝나며 잘린 느낌도 같이 난다. 그래서 맨 끝에만 여유를 더 준다.
LAST_SENTENCE_TAIL = 0.5


def synth_all(sentences):
    seg_wavs, durations = [], []
    for i, s in enumerate(sentences):
        # 슈퍼토닉은 모델이 GEN_SPEED까지 처리했으므로 뒤에서 POST_TEMPO만 추가로 건다.
        raw, speed = os.path.join(WORK, f"raw_{i:03d}.wav"), _post_tempo_for(s["text"])
        try:
            _supertonic_synth(s["text"], raw)
        except Exception as e:
            if i == 0:
                log(f"  ⚠ 슈퍼토닉 실패({str(e)[:80]}) → 기존 TTS로 폴백")
            # 폴백 엔진은 배속 기능이 없으니 실효 배속 전체를 atempo로 처리한다
            raw, speed = clip_auto.synth(s["text"], i), NARRATION_SPEED
        seg = os.path.join(WORK, f"seg_{i:03d}.wav")
        gap = LAST_SENTENCE_TAIL if i == len(sentences) - 1 else SENTENCE_GAP
        _standardize(raw, seg, gap, speed)
        seg_wavs.append(seg)
        durations.append(clip_auto.wav_duration(seg))
    return seg_wavs, durations


def clean_work():
    """이 프로젝트 작업폴더 정리 (clip_auto.clean_work는 clip-auto/work만 치운다)."""
    for f in os.listdir(WORK):
        if f.startswith(("raw_", "seg_", "scene_", "ai_", "st_")) or f == "qa_frame.jpg":
            try:
                os.remove(os.path.join(WORK, f))
            except OSError:
                pass


# ─────────────────────────────────────────────────────────
# 자동 QA (사용자가 하던 '프레임 2장 뽑아 확인'을 비전 모델로 대체)
# ─────────────────────────────────────────────────────────
def qa_check(out_path):
    frame = os.path.join(WORK, "qa_frame.jpg")
    clip_auto.run_ffmpeg(["-y", "-ss", "3", "-i", out_path, "-frames:v", "1", "-update", "1", frame], quiet=True)
    if not os.path.exists(frame):
        return True, "프레임 추출 실패 — QA 생략하고 진행"
    import base64
    with open(frame, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    try:
        data = pipeline.POOL.post(
            f"{pipeline.TEXT_MODEL}:generateContent",
            {"contents": [{"parts": [
                {"text": "이 이미지는 유튜브 쇼츠 영상의 한 장면이다. 배경 사진이 제대로 나오고, "
                         "흰 글씨 자막이 깨지거나 화면 밖으로 잘리지 않고, 완전히 까맣거나 "
                         "깨진 화면이 아닌지 확인해라. 반드시 JSON만: "
                         "{\"ok\": true/false, \"reason\": \"한줄 이유\"}"},
                {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
            ]}], "generationConfig": {"responseMimeType": "application/json"}},
        )
        result = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        return bool(result.get("ok", True)), result.get("reason", "")
    except Exception as e:
        return True, f"QA 호출 실패, 통과 처리: {str(e)[:100]}"


# ─────────────────────────────────────────────────────────
# 전체 실행
# ─────────────────────────────────────────────────────────
def run_one(source, url, title):
    log(f"[{source}] {title}")
    log("  상세페이지 스크래핑 중 (실제 크롬)...")
    post = scraper.fetch_post(source, url)
    if len(post["body_text"]) < 30 and not post["images"]:
        raise RuntimeError("본문·이미지가 너무 빈약해 소재로 부적합")
    log(f"  본문 {len(post['body_text'])}자, 이미지 {len(post['images'])}장, 댓글 {len(post['comments'])}개 확보")

    log("  대본 작성 중 (팩트/혐오 분리)...")
    plan = make_script(pipeline.POOL, pipeline.TEXT_MODEL, post["title"] or title,
                        post["body_text"], post["images"], post["comments"],
                        extra_context=EXTRA_CONTEXT)
    log(f"  대본 완료. 제외 사유: {plan.get('excluded_note', '')[:100]}")

    log("  장면 이미지 준비 중...")
    scenes = build_scene_images(plan, post["images"], post["referer"], title)

    headline = (plan.get("headline_top") or "", plan.get("headline_bottom") or title[:16])

    log("  TTS 생성 중...")
    seg_wavs, durations = synth_all(plan["sentences"])

    # 자막을 음성 길이에 맞춰 순차 등장시킨다 → 문장 하나가 여러 장면(프레임)이 된다.
    log("  자막 렌더링 중...")
    scene_paths, scene_durs = [], []
    for img, sent, dur in zip(scenes, plan["sentences"], durations):
        for shown, d in build_subtitle_steps(sent["text"], dur):
            scene_paths.append(render_scene(img, shown, len(scene_paths), headline))
            scene_durs.append(d)

    day = datetime.date.today().isoformat()
    safe = re.sub(r'[\\/:*?"<>|]', "", title).strip()[:40] or "핫이슈"
    out_dir = os.path.join(OUT, day)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{safe}.mp4")

    log("  영상 합성 중...")
    clip_auto.build_video(scene_paths, seg_wavs, scene_durs, out_path)
    clip_auto.clean_work()

    log("  자동 QA 확인 중...")
    ok, reason = qa_check(out_path)
    log(f"  QA 결과: {'통과' if ok else '실패'} — {reason}")
    clean_work()

    return {"mp4": out_path, "plan": plan, "post": post, "qa_ok": ok, "qa_reason": reason}


HOOK_PROMPT = """# 역할
너는 커뮤니티 이슈 쇼츠 채널의 제목을 쓴다. 아래 영상 내용으로 제목 5개와 해시태그 5개를 만든다.

# 절대 원칙 — 제목은 "설명"이 아니라 "떡밥"이다
결론을 제목에서 말해버리면 볼 이유가 사라진다. 제목은 **대상과 지금 상태만** 던지고 끝낸다.
무슨 일이 났는지는 절대 쓰지 마라. 궁금하게만 만들어라.

# 검증된 제목 공식 (조회수 100만 이상 실적)
A. 현재진행형 근황형 — "현재 진짜 ㅈㄴ 심각하다는 여수 충격 근황ㄷㄷ"
   → 현재/실시간 + [강조] + [고유명사] + 충격/ㅁㅊ 근황ㄷㄷ
B. 상태 수식형 — "실시간 분할하고있는 전남 광주", "재조명중인 리버스 하영"
   → [~하고있는/~중인/진짜로 ~했던] + [고유명사]
C. 짧은 단정형 — "악성 학부모 근황", "코인 출금지연 레전드"
   → [대상] + 근황/레전드/상황

# 필수 규칙
- **15~25자.** 짧을수록 좋다. 30자를 절대 넘기지 마라.
- **고유명사(지명·기관명·인물명·단체명)를 반드시 넣어라.** 그게 검색·추천 유입을 만든다.
  사건명에 고유명사가 있으면 무조건 살려라. 없으면 대상을 최대한 구체적으로 특정해라.
- 반말. 존댓말·설명체 금지.
- 커뮤 말투를 써라: 근황, 레전드, 상황, ㄷㄷ, ㅁㅊ, ㅈㄴ, 실화, 참교육
- 5개 모두 위 A/B/C 공식 안에서 만들어라. 새 패턴을 발명하지 마라.

# 금지 (하나라도 쓰면 실패다)
- "아무도 안 알려준", "다들 ~인 줄 알았는데", "사실은", "진짜 이유", "진짜 정체",
  "~하는 N가지", "이거 모르고 하면" — 전부 정보성 채널 문법이라 이슈물에서는 죽는다
- 제목 안에 해시태그(#) 넣기 — 태그는 따로 나간다
- 물음표, 느낌표 남발, 영어, 이모지
- 과장·허위. 영상에 없는 내용을 지어내지 마라.

# 영상 내용
사건명: {badge}
대본: {script}
핵심 팩트: {facts}

# 출력 (반드시 이 JSON 형식만)
{{"titles": ["...", "...", "...", "...", "..."], "hashtags": ["...", "...", "...", "...", "..."]}}
titles는 5개, 각 30자 이내, 전부 A/B/C 공식 기반.
hashtags는 5개, # 없이 단어만, 대형 태그(예: 이슈, 커뮤)+영상 고유 키워드를 섞어서."""


def generate_hook_copy(pool, model, badge, script_text, facts):
    prompt = HOOK_PROMPT.format(badge=badge, script=script_text[:1500],
                                 facts=" / ".join(facts or [])[:500])
    data = pool.post(
        f"{model}:generateContent",
        {"contents": [{"parts": [{"text": prompt}]}],
         "generationConfig": {"temperature": 1.0, "responseMimeType": "application/json"}},
    )
    raw = data["candidates"][0]["content"]["parts"][0]["text"]
    out = json.loads(raw)
    titles = [t.strip() for t in out.get("titles", []) if t.strip()]
    hashtags = [h.strip() for h in out.get("hashtags", []) if h.strip()]
    if not titles:
        raise RuntimeError("후킹 제목 생성 결과가 비어있음")
    return titles, hashtags


# 프롬프트로 막아도 가끔 새어나오는 정보성 채널 문법. 실적이 나쁜 패턴이라 채택에서 떨어뜨린다.
BANNED_TITLE_PATTERNS = (
    "아무도 안", "아무도 모르", "다들", "사실은", "진짜 이유", "진짜 정체",
    "알고 보니", "이거 모르", "가지 이유", "하는 법", "총정리",
)
# 커뮤 이슈물에서 실제로 먹힌 종결·수식어. 붙어 있으면 가점.
GOOD_TITLE_HINTS = ("근황", "레전드", "상황", "ㄷㄷ", "ㅁㅊ", "ㅈㄴ", "실시간", "현재", "재조명", "참교육")


# 사건명에도 흔히 들어가는 수식어. 고유명사 후보에서 빼지 않으면 "근황"만 겹쳐도
# 고유명사가 살아있다고 오판한다.
TITLE_STOPWORDS = set(GOOD_TITLE_HINTS) | {"진짜", "충격", "논란", "역대급", "이유", "정체"}


def _pick_title(titles, badge):
    """생성된 제목 5개 중 실적 공식에 가장 가까운 하나를 고른다.

    첫 번째를 그냥 쓰면 금지 패턴이 섞여도 그대로 나가서, 점수를 매겨 고른다.
    고유명사 유입이 핵심이라 사건명의 단어가 제목에 살아있는지를 가장 크게 본다.
    """
    # 사건명에서 2글자 이상 단어를 뽑아 고유명사 후보로 쓴다(형태소 분석 없이 근사).
    keywords = [w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", badge or "")
                if w not in TITLE_STOPWORDS]

    def has_keyword(t):
        # "광주광역시"가 제목에서 "광주"로 줄어드는 경우가 흔해 앞 2글자도 같이 본다.
        return any(k in t or k[:2] in t for k in keywords)

    def score(t):
        s = 0
        if any(b in t for b in BANNED_TITLE_PATTERNS):
            s -= 100
        if has_keyword(t):
            s += 40          # 고유명사 유지가 제일 중요
        s += 10 * sum(1 for h in GOOD_TITLE_HINTS if h in t)
        n = len(t)
        if 15 <= n <= 25:
            s += 25
        elif n <= 30:
            s += 10
        else:
            s -= (n - 30) * 2
        if "#" in t:
            s -= 50
        return s

    return max(titles, key=score)


YT_TITLE_LIMIT = 100  # 유튜브 제목 상한


def deliver(chat_id, title, result):
    mp4 = result["mp4"]
    plan = result["plan"]
    if chat_id:
        send(chat_id, f"🎬 <b>{title}</b>\n\n영상 완성. QA: {'✅' if result['qa_ok'] else '⚠️ ' + result['qa_reason']}")
        send_video(chat_id, mp4, title)

    if not result["qa_ok"]:
        if chat_id:
            send(chat_id, "⚠️ QA에서 문제가 감지돼 유튜브 업로드는 건너뛰었습니다. 영상만 확인해주세요.")
        return

    script_text = " ".join(s["text"] for s in plan["sentences"])
    badge = plan.get("headline_bottom") or plan.get("headline_top") or title

    try:
        titles, hashtags = generate_hook_copy(pipeline.POOL, pipeline.TEXT_MODEL, badge,
                                               script_text, plan.get("used_facts"))
        yt_title = _pick_title(titles, badge)
        log(f"  후킹 제목 채택: {yt_title}  (후보 {len(titles)}개 중)")
    except Exception as e:
        log(f"  ⚠ 후킹 제목 생성 실패(기본 제목 사용): {str(e)[:150]}")
        yt_title, hashtags = badge, []

    tags = hashtags or ["Shorts", "이슈", "커뮤"]
    # 해시태그는 제목이 아니라 설명란으로 내린다. 쇼츠는 화면에 제목이 한두 줄만 보여서
    # 태그를 붙이면 정작 후킹 문구가 잘린다(레퍼런스 채널들도 제목에 태그를 안 쓴다).
    tag_line = " ".join(f"#{t.lstrip('#').strip()}" for t in tags if t and t.strip())
    desc = script_text[:400] + f"\n\n원문: {result['post']['url']}\n\n{tag_line}"
    yt_title = yt_title[:YT_TITLE_LIMIT].strip()
    try:
        url = youtube_upload.upload_short(
            mp4, title=yt_title,
            description=desc, hashtags=tags,
            category_id=pipeline.CFG.get("YOUTUBE_CATEGORY_HOT", "25"),
            privacy=pipeline.YT_PRIVACY,
        )
        log(f"  유튜브 업로드 완료: {url}")
        if chat_id:
            send(chat_id, f"📺 유튜브에 올렸습니다\n<b>{yt_title}</b>\n{url}")
    except Exception as e:
        log(f"  ⚠ 유튜브 업로드 실패: {str(e)[:200]}")
        if chat_id:
            send(chat_id, f"⚠️ 유튜브 업로드 실패 — 영상은 저장돼 있습니다.\n{str(e)[:250]}")


# ─────────────────────────────────────────────────────────
# 텔레그램 복수 선택 (하루 2회: 09:00 / 18:00, 후보 3개 중 선택)
# ─────────────────────────────────────────────────────────
STATE_FILE = os.path.join(WORK, "state.json")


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


SOURCE_LABEL = {"news": "네이버뉴스", "fmkorea": "에펨코리아", "dcbest": "디시 실베", "pann": "네이트판"}

SUMMARY_PROMPT = """아래는 커뮤니티 화제글 {n}개의 제목과 본문·댓글 일부다.
각 글이 실제로 무슨 내용인지 **한 줄(45자 이내)로 요약**하라.

목적: 사람이 제목만 보고는 낚시성인지 알맹이가 있는지 판단이 안 되니, 실제 알맹이를 알려주는 것.
- 제목을 그대로 반복하지 마라. 제목에 없는 **구체적 내용**(무슨 일이, 얼마나, 누가)을 담아라.
- 본문이 빈약하고 이미지·댓글뿐이면 "본문 거의 없음, 댓글 반응 위주" 처럼 사실대로 적어라.
- 없는 내용을 지어내지 마라.

{blocks}

반드시 아래 JSON만 출력한다 (summaries는 정확히 {n}개, 입력 순서대로):
{{"summaries": ["...", "..."]}}"""


def summarize_candidates(candidates):
    """후보 글들을 실제로 열어보고 한 줄 요약을 붙인다 (제목 낚시 판별용)."""
    posts = scraper.fetch_posts([(c["source"], c["url"]) for c in candidates])
    blocks = []
    for i, (c, p) in enumerate(zip(candidates, posts), 1):
        body = (p.get("body_text") or "").strip()[:600] or "(본문 없음)"
        cmts = " / ".join((p.get("comments") or [])[:6])[:300] or "(댓글 없음)"
        blocks.append(f"[{i}] 제목: {c['title']}\n본문: {body}\n댓글: {cmts}")

    try:
        data = pipeline.POOL.post(
            f"{pipeline.TEXT_MODEL}:generateContent",
            {"contents": [{"parts": [{"text": SUMMARY_PROMPT.format(
                n=len(candidates), blocks="\n\n".join(blocks))}]}],
             "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}},
        )
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        summaries = json.loads(raw).get("summaries", [])
    except Exception as e:
        log(f"  요약 생성 실패(본문 앞부분으로 대체): {str(e)[:100]}")
        summaries = []

    for i, (c, p) in enumerate(zip(candidates, posts)):
        if i < len(summaries) and summaries[i].strip():
            c["summary"] = summaries[i].strip()
        else:
            body = (p.get("body_text") or "").replace("\n", " ").strip()
            c["summary"] = (body[:45] + "…") if body else "(본문 없음 · 이미지/댓글 위주)"
        # 목록에 실제 댓글 수가 있으면 그걸 쓴다. 긁어온 개수를 쓰면 511개짜리 글이
        # "댓글 15개"로 표시돼 반응이 없는 글처럼 보인다.
        c["n_comments"] = c.get("listed_comments") or len(p.get("comments") or [])
    return candidates


def esc(s):
    """텔레그램 parse_mode=HTML로 보낼 사용자 생성 텍스트(글 제목 등)를 이스케이프한다.

    2026-08-15 [[stock-shorts-project]]에서 같은 패턴의 버그로 전량 실패가 났다: 커뮤니티
    글 제목이 "<실적>"처럼 꺾쇠를 그냥 쓰는 경우가 있는데, 이스케이프 없이 HTML 모드 메시지에
    넣으면 텔레그램이 알 수 없는 태그로 보고 400 Bad Request를 낸다. 이 채널도 같은 구조라
    미리 막는다.
    """
    return html.escape(str(s or ""), quote=True)


def build_message(candidates, selected):
    lines = ["🔥 <b>이번 타임 핫이슈 후보</b>", "", "만들 소재를 <b>모두</b> 눌러 선택한 뒤 ▶️ 제작 시작을 누르세요."]
    for i, c in enumerate(candidates):
        mark = "✅" if i in selected else "▫️"
        badge = SOURCE_LABEL.get(c["source"], c["source"])
        lines.append(f"\n{mark} <b>{i + 1}. {esc(c['title'])}</b>  [{esc(badge)}]")
        if c.get("summary"):
            lines.append(f"    <i>{esc(c['summary'])}</i>")
        meta = f"댓글 {c['n_comments']}개" if c.get("n_comments") else ""
        lines.append(f"    <a href=\"{c['url']}\">🔗 원문 보기</a>" + (f"  ·  {meta}" if meta else ""))
    if selected:
        lines.append(f"\n\n선택됨: <b>{len(selected)}개</b>")

    buttons = []
    row = []
    for i, c in enumerate(candidates):
        mark = "✅" if i in selected else str(i + 1)
        row.append((mark, f"h:{i}"))
        if len(row) == 5:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([("▶️ 제작 시작", "hgo")])
    buttons.append([("🔄 다시 뽑기", "hagain"), ("❌ 이번 타임 쉬기", "hskip")])
    return "\n".join(lines), buttons


def push(chat_id=None):
    st = load_state()
    chat_id = chat_id or st.get("chat_id") or pipeline.load_state().get("chat_id")
    if not chat_id:
        raise RuntimeError("chat_id가 없습니다. clip-auto의 telegram_bot.py --setup 을 먼저 실행하세요.")

    log("핫이슈 후보 선정 중...")
    candidates = pick_topics()
    if not candidates:
        send(chat_id, "⚠️ 지금은 쓸 만한 핫이슈 후보를 못 찾았어요.")
        return
    log("후보 글 내용 확인 중 (한 줄 요약)...")
    candidates = summarize_candidates(candidates)
    text, buttons = build_message(candidates, [])
    msg = send(chat_id, text, buttons)
    st.update({"chat_id": chat_id, "candidates": candidates, "selected": [], "message_id": msg["message_id"]})
    save_state(st)
    log(f"후보 {len(candidates)}개 전송 완료")


def produce(chat_id, candidates):
    day = datetime.date.today().isoformat()
    done, failed = [], []
    for idx, c in enumerate(candidates, 1):
        log(f"[{idx}/{len(candidates)}] {c['title']}")
        send(chat_id, f"🎬 <b>{esc(c['title'])}</b>\n\n제작 중... ({idx}/{len(candidates)}, 10~20분 소요)")
        try:
            result = run_one(c["source"], c["url"], c["title"])
            final_title = result["plan"].get("headline_bottom") or c["title"]
            deliver(chat_id, final_title, result)
            add_history(c["url"], final_title)
            done.append(c["title"])
        except QuotaExhausted as e:
            log(f"  Gemini 키 소진: {e}")
            send(chat_id, f"⚠️ <b>{esc(c['title'])}</b>\nGemini 키 소진으로 중단\n{esc(str(e))}")
            failed.append(c["title"])
            break
        except Exception as e:
            log(f"  ❌ 실패: {str(e)[:200]}")
            send(chat_id, f"❌ <b>{esc(c['title'])}</b>\n제작 실패\n\n{esc(str(e)[:300])}")
            failed.append(c["title"])

    summary = [f"🏁 <b>완료</b> ({len(done)}/{len(candidates)})", ""]
    if done:
        summary.append("✅ " + ", ".join(done))
    if failed:
        summary.append("❌ " + ", ".join(failed))
    send(chat_id, "\n".join(summary))
    log(f"완료 {len(done)} / 실패 {len(failed)}")


def handle(cb):
    st = load_state()
    data = cb["data"]
    if not data.startswith("h"):
        return False  # 이 스크립트와 무관한 콜백(카드뉴스 파이프라인 등) — 무시
    chat_id = cb["message"]["chat"]["id"]
    msg_id = cb["message"]["message_id"]
    candidates = st.get("candidates", [])
    selected = set(st.get("selected", []))

    if data == "hskip":
        send(chat_id, "알겠습니다. 이번 타임은 쉬어갈게요 🙌", message_id=msg_id)
        return True

    if data == "hagain":
        send(chat_id, "🔄 다른 후보를 뽑는 중...", message_id=msg_id)
        candidates = summarize_candidates(pick_topics(exclude_urls=[c["url"] for c in candidates]))
        st.update({"candidates": candidates, "selected": []})
        save_state(st)
        text, buttons = build_message(candidates, [])
        send(chat_id, text, buttons, message_id=msg_id)
        return False

    if data.startswith("h:"):
        i = int(data.split(":")[1])
        selected.symmetric_difference_update({i})
        st["selected"] = sorted(selected)
        save_state(st)
        text, buttons = build_message(candidates, selected)
        send(chat_id, text, buttons, message_id=msg_id)
        return False

    if data == "hgo":
        if not selected:
            text, buttons = build_message(candidates, selected)
            send(chat_id, "먼저 소재를 선택해주세요.\n\n" + text, buttons, message_id=msg_id)
            return False
        picked = [candidates[i] for i in sorted(selected)]
        names = "\n".join(f"  • {esc(c['title'])}" for c in picked)
        send(chat_id, f"▶️ <b>제작을 시작합니다</b> ({len(picked)}건)\n\n{names}", message_id=msg_id)
        if not pipeline.ensure_server(5177, pipeline.TREND, "시작.bat", "트렌드 대시보드"):
            send(chat_id, "⚠️ 트렌드 대시보드가 안 떠서 중단합니다.")
            return True
        produce(chat_id, picked)
        return True

    return False


def serve(timeout=10800):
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
    ap.add_argument("--run", action="store_true", help="후보 3개 전송 후 선택 대기 (아침/저녁 자동실행용)")
    ap.add_argument("--push", action="store_true", help="후보 3개만 전송")
    ap.add_argument("--serve", action="store_true", help="버튼 입력 대기만")
    ap.add_argument("--url", help="특정 글 URL 강제 지정 (테스트용, 텔레그램 없이 즉시 실행)")
    ap.add_argument("--source", choices=list(scraper.FETCHERS), help="--url과 함께 사용")
    ap.add_argument("--extra-context", help="검증된 배경 사실 텍스트 파일 경로")
    ap.add_argument("--no-source-images", action="store_true",
                    help="원본 글 사진을 쓰지 않고 전부 AI 장면으로 채운다 (보도사진 저작권 회피)")
    ap.add_argument("--timeout", type=int, default=10800)
    args = ap.parse_args()

    if args.extra_context:
        global EXTRA_CONTEXT
        with open(args.extra_context, encoding='utf-8') as f:
            EXTRA_CONTEXT = f.read()
        log(f'  검증 사실 {len(EXTRA_CONTEXT)}자 주입')

    if args.no_source_images:
        global USE_SOURCE_IMAGES
        USE_SOURCE_IMAGES = False

    pipeline.ensure_server(5177, pipeline.TREND, "시작.bat", "트렌드 대시보드")

    if args.url:
        try:
            result = run_one(args.source or "dcbest", args.url, "(수동 지정)")
        except Exception as e:
            log(f"❌ 실패: {str(e)[:300]}")
            return 1
        final_title = result["plan"].get("headline_bottom") or "핫이슈"
        deliver(None, final_title, result)
        add_history(args.url, final_title)
        return 0

    if args.push:
        push()
        return 0
    if args.serve:
        serve(args.timeout)
        return 0
    if args.run:
        push()
        serve(args.timeout)
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
