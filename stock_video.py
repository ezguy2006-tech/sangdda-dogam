# -*- coding: utf-8 -*-
"""상따도감(주식) 쇼츠 자동 제작.

핫이슈 채널(hotissue_video.py)과 결정적으로 다른 점 두 가지:

1. **대본이 1인칭 썰이 아니라 정보·해설형이다.** 주식 시청자는 정보를 보러 오고, 실명
   기업·경영진이 계속 등장하므로 지어낸 화자 프레임은 명예훼손 위험이 크다. 그래서
   "사실(본문) / 반론(댓글) / 아직 안 정해진 것"을 분리해 서술한다.
2. **배경에 사진을 쓰지 않고 전부 자체 렌더한다.** 주식글 이미지는 대부분 증권사·월가
   리포트 캡처라 그대로 깔면 저작권 문제가 생긴다. 게다가 주식은 숫자가 핵심이라
   AI로 그린 그림보다 수치 카드가 정보 전달에 낫다.

TTS·자막 타이밍·영상 합성은 hotissue_video의 튜닝된 함수를 그대로 재사용한다
(2단 배속·문장 길이별 speed 차등·뒤 무음 미제거 등 실측으로 잡은 값이라 건드리지 않는다).
"""
import argparse
import datetime
import html
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CLIP = os.path.join(ROOT, "clip-auto")
for p in (BASE, CLIP):
    if p not in sys.path:
        sys.path.insert(0, p)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import clip_auto  # noqa: E402
import pipeline  # noqa: E402
import hotissue_video as hv  # noqa: E402  (TTS·자막 타이밍·QA 재사용)
import stock_scraper as sc  # noqa: E402
import youtube_upload  # noqa: E402

W, H = clip_auto.W, clip_auto.H
FONT_BOLD = hv.FONT_BOLD

WORK = os.path.join(BASE, "stock_work")
OUT = os.path.join(BASE, "stock_out")
LOGS = os.path.join(BASE, "logs")
HISTORY_FILE = os.path.join(WORK, "history.json")
for d in (WORK, OUT, LOGS):
    os.makedirs(d, exist_ok=True)

CHANNEL = "stock"                      # youtube_upload.CHANNELS 프로필 (상따도감)

# ★2026-10-09 사용자 지시: 상따도감은 대본·QA·제목 등 모든 LLM 호출을 OpenAI 우선으로(Gemini는 실패 시 예비).
# Gemini 과부하로 호출 한 번에 2~6분씩 걸리다 대본이 실패하는 일이 잦았다. 이 모듈을 import하는
# 상따도감 프로세스(stock_ticker·stock_weekly·stock_preview·lf_engine)에만 적용된다 — 다른 채널은 그대로.
# .env: STOCK_LLM=gemini 로 되돌릴 수 있고, 모델은 STOCK_OPENAI_MODEL(기본 gpt-4.1-mini).
if pipeline.CFG.get("STOCK_LLM", "openai").strip().lower() == "openai" and pipeline.POOL.openai_key:
    pipeline.POOL.openai_first = True
    pipeline.POOL.openai_primary_model = pipeline.CFG.get("STOCK_OPENAI_MODEL", "gpt-4.1-mini").strip()
DISCLAIMER = "※ 투자 판단의 책임은 본인에게 있습니다"


def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(os.path.join(LOGS, f"stock_{datetime.date.today()}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ─────────────────────────────────────────────────────────
# 텔레그램 (상따도감 전용 봇)
# ─────────────────────────────────────────────────────────
# ★토큰을 파이프라인마다 나눠 쓴다. 텔레그램은 봇 토큰당 getUpdates 소비자가 하나뿐이라,
# 같은 토큰으로 여러 파이프라인이 롱폴링하면 서로의 버튼 입력을 먹어치운다
# (콜백 프리픽스 분리로는 못 막는다 — 무시하더라도 offset을 이미 밀어버리기 때문).
TG_TOKEN = pipeline.CFG.get("TELEGRAM_BOT_TOKEN_STOCK", "") or pipeline.TOKEN
STATE_FILE = os.path.join(WORK, "state.json")


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def tg_chat_id(chat_id=None):
    return chat_id or load_state().get("chat_id")


def tg_send(text, chat_id=None):
    import urllib.parse
    import urllib.request

    data = urllib.parse.urlencode({"chat_id": tg_chat_id(chat_id), "text": text,
                                    "parse_mode": "HTML"}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                                data=data, timeout=30) as r:
        return json.load(r).get("ok")


def _tg_send_file(method, field_name, path, caption="", chat_id=None, extra=None):
    """multipart/form-data를 직접 조립한다 (외부 의존성 없이)."""
    import mimetypes
    import urllib.request
    import uuid

    boundary = uuid.uuid4().hex
    body = bytearray()

    def field(name, value):
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                    f"{value}\r\n".encode())

    field("chat_id", tg_chat_id(chat_id))
    field("caption", caption[:1000])
    for k, v in (extra or {}).items():
        field(k, v)
    fn = os.path.basename(path)
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; "
                f"filename=\"{fn}\"\r\nContent-Type: {ctype}\r\n\r\n".encode())
    with open(path, "rb") as f:
        body.extend(f.read())
    body.extend(f"\r\n--{boundary}--\r\n".encode())

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TG_TOKEN}/{method}", data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r).get("ok")


def tg_send_video(path, caption="", chat_id=None):
    return _tg_send_file("sendVideo", "video", path, caption, chat_id, {"supports_streaming": "true"})


def tg_send_photo(path, caption="", chat_id=None):
    return _tg_send_file("sendPhoto", "photo", path, caption, chat_id)


def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def add_history(url, title):
    hist = load_history()
    hist.append({"url": url, "title": title, "at": datetime.datetime.now().isoformat(timespec="seconds")})
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist[-400:], f, ensure_ascii=False, indent=1)


# ─────────────────────────────────────────────────────────
# 1단계 · 대본 (팩트 기반 해설형)
# ─────────────────────────────────────────────────────────
SCRIPT_PROMPT = """너는 주식·경제 유튜브 쇼츠 작가다. 아래 주식 커뮤니티 화제글과 댓글을 재료로
시청자가 끝까지 보고 댓글을 남기게 만드는 '압축형 정보 해설 쇼츠' 대본을 만든다.

# 가장 중요한 원칙 — 팩트 기반
이 채널은 팩트가 생명이다. 아래를 어기면 대본 전체가 폐기된다.
1. **원문에 없는 숫자·날짜·인과관계를 절대 만들어내지 마라.** 수치는 원문에 적힌 것만 쓰고,
   원문에 없으면 그냥 쓰지 마라. "그래서 주가가 올랐다" 같은 인과는 원문이 그렇게 말할 때만.
2. **사실과 의견을 반드시 구분해서 서술하라.**
   - 본문·기사 내용 → "~라고 한다", "~로 알려졌다"
   - 일반 댓글 반응 → "~라는 반응이 나왔다", "현업이라는 사람은 ~라고 했다"
   댓글을 사실처럼 단정하지 마라. 익명 커뮤니티 글이라는 한계를 숨기지 마라.
3. **반대 의견이 원문에 있으면 반드시 함께 넣어라.** 한쪽 주장만 담으면 안 된다.
4. **확정되지 않은 것은 확정된 것처럼 말하지 마라.** 계획·전망·추진 중인 사안은 그렇게 표현하라.
5. **★댓글 중 '글쓴이 본인이 남긴 정정·보완 답글'을 놓치지 마라.** 펨코는 글쓴이가 댓글로
   지적을 받고 "말씀 듣고 다시보니 ~더군요", "좋은 지적 감사합니다. ~놓쳤습니다",
   "~변질되었네요, 유의하겠습니다"처럼 원문을 스스로 정정하는 경우가 흔하다. 이런 답글은
   말투(1인칭으로 자기 글을 가리킴, 지적에 감사·인정하는 톤)로 알아볼 수 있다.
   **이건 '댓글 반응'이 아니라 본문과 동급인 확정 사실로 취급해라** — 특히 수치 정정이나
   본문이 놓친 반대 근거(경쟁사 존재, 재무 위험 등)가 여기 나오면 **반드시 대본에 넣어라.**
   본문만 보고 이 정정을 빠뜨리면 원문 작성자도 인정한 위험을 숨긴 채 낙관적으로만
   포장하는 꼴이 되어 가장 위험한 실수다.

# 금지 (법적 위험)
- **특정 종목 매수·매도 권유 금지.** "지금 사라", "들어가라", "익절해라", 목표주가 단정 금지.
  주가가 오른다/내린다는 단정도 금지. 전망은 "~라는 시각이 있다"처럼 출처를 붙여라.
- 실존 인물·기업에 대한 인신공격, 확인 안 된 의혹 제기, 조롱성 낙인 금지.
  경영 판단이나 정책에 대한 비판은 되지만 인격 규정은 안 된다.
- 정치인 지지·비난, 지역 비하, 혐오 표현 금지. 원문 댓글에 있어도 반드시 걷어내라.
- 욕설·비속어 금지 (원문에 있어도 순화).

# 톤 / 분량 (★2026-08-22 압축 — 조회수가 1,000회 벽에 갇혀서 완시청률 확보 쪽으로 전면 수정)
이전 버전(12~15문장, 55~65초)은 정보량은 많았지만 쇼츠치고 길어서 끝까지 안 보고 이탈했다.
1.3배속 TTS 기준 **35~45초**에 들어오도록 아래를 지켜라.
- **문장 수: 6~8개만.** 10개 넘기지 마라. 재료가 아무리 많아도 가장 중요한 것만 추려라.
- 문장당 30~45자. 45~65자짜리 긴 문장을 쓰지 마라(짧아야 빠르게 읽혀서 시간이 남는다).
- 3인칭 해설. "~임", "~음" 체로 간결하게.
- **[문장 1 = 오프닝 훅]**: "~가 화제임", "~라는 글이 올라왔음", "~에 따르면", "~라는 주장이
  나왔음", "~로 알려졌음" 처럼 **"이런 게시물/소식이 있었다"는 것 자체를 알리는 문장으로
  시작하지 마라.** 남 얘기 브리핑처럼 들려서 3초 안에 이탈한다.
  ★자가 점검: 문장 1을 쓴 뒤 "~올라왔음/~나왔음/~라고 함/~알려졌음"으로 끝나면 잘못 쓴
  것이다 — 결론이나 수치나 질문으로 끝나야 한다.
  - 나쁜 예: "절약으로 1억 모은 사람이 4년 만에 4억을 만들었다는 글이 올라왔음." (❌ 소식 전달)
  - 좋은 예: "4년 만에 1억을 4억으로 불렸다는데, 진짜 비결은 투자가 아니었다." (✅ 결론/반전)
  - 좋은 예: "부채비율이 1년 만에 240%로 뛰었다는데 이 회사, 정말 괜찮은 걸까?" (✅ 수치+질문)
- 문장 2~5: 핵심 팩트와 반론을 교차로 빠르게 서술. "그런데" 전환은 1번이면 충분하다.
- **[마지막 문장 = 엔딩]**: "관건은 ~다", "지켜봐야 한다" 같은 밋밋한 요약으로 끝내지 마라.
  ★단, 아래 '금지' 항목(매수·매도 권유 금지)은 엔딩에도 그대로 적용된다 — "지금 얼마 넣을
  거냐"처럼 투자 행동을 묻지 마라. 대신 **사실에 대한 해석·판단을 묻는 질문**으로 끝내
  댓글을 유도해라. (예: "당신이라면 이 수치를 보고도 기대를 걸겠습니까?",
  "이게 기회로 보이나요, 위험 신호로 보이나요?")

# 화면 카드
문장마다 화면에 띄울 카드를 정한다. 사진은 쓰지 않고 전부 글자로 렌더한다.
- "number": 원문에 나온 핵심 수치 하나를 크게. big에 수치(예: "연 15%", "5,180억"), label에 그게 뭔지.
  ★원문에 없는 수치는 절대 만들지 마라. 없으면 다른 kind를 써라.
- "bullets": 핵심 사실 2~3개를 짧게(각 18자 이내). lines 배열.
- "quote": 커뮤니티 반응을 인용. text에 인용문(30자 이내, 순화해서), label에 "커뮤니티 반응".
- "keyword": 그 문장의 핵심 키워드를 크게. big에 1~3단어(예: "인력 병목", "용수·전력"),
  label에 짧은 보조 설명(12자 이내). 강조할 수치가 없을 때 쓰는 기본값이다.
- "none": 정말 아무것도 띄울 게 없을 때만. **최대 2문장까지만** 허용한다.
★카드는 문장마다 반드시 지정해라. 화면 아래가 비면 영상이 휑해 보인다.
수치가 원문에 없다고 none으로 도망가지 말고 keyword를 써라. 다만 number를 쓰겠다고
원문에 없는 숫자를 지어내는 건 절대 금지다.

# 배경 사진 검색어
영상이 검은 화면만 이어지면 볼거리가 없어서, 어둡게 깐 분위기용 배경 사진을 쓴다.
bg_queries에 **영어 명사구 4개**를 순서대로 준다(도입부 → 본론 → 반론 → 마무리 느낌).
- **소재 업종에 맞는 구체적인 명사를 써라.** 반도체 얘기면 semiconductor chip macro,
  gpu circuit board 처럼. 바이오면 laboratory vial, dna research 처럼. 원자재/금리 얘기면
  gold bars stack, federal reserve building, currency exchange 처럼. 매번 "공장 내부"로
  퉁치지 말고 이번 소재에 맞는 단어를 골라라.
- ★단, **회사명·인물명·상표명 자체를 검색어에 넣지 마라** (예: "nvidia chip"이 아니라
  "graphics processing chip", "삼성"이 아니라 "semiconductor factory"). 스톡사진은 회사명으로
  검색해도 실제 그 회사 로고가 찍힌 사진이 나오는 게 아니라 무관한 사진이 섞여 나오거나,
  운 나쁘면 경쟁사 로고가 찍힌 사진이 나온다 — 어느 쪽이든 사실을 왜곡하는 장면이 된다.
  브랜드 없는 일반 사물/장소 명사로 업종만 드러내라.
- 형용사·문장 금지. 2~4단어 명사구로.

# 유튜브 제목 (실제 인기 주식 쇼츠 105개를 긁어 분석한 결과다 — 2026-08-12)
영상 화면의 헤드라인과 별개로, 유튜브 업로드용 제목을 따로 만든다.
**훅 문장(18~30자) + 해시태그 3~4개** 구성. 실측 평균 제목 길이는 41자다.
훅은 아래 4가지 중 소재에 맞는 것을 골라라 (실제 인기 제목에서 뽑은 유형이다):
 ① 질문형 — "지금 들어가도 될까?", "삼성전자 어떻게 될까?"  (실측 18%가 물음표 사용)
 ② 인용형 — "반도체 끝났다고요?" 처럼 발언·반응을 따옴표로 앞세운다  (20%)
 ③ 반전 예고 — "미국의 경고… 한국 코스피 위험하다"처럼 말줄임표로 긴장을 만든다
 ④ 단정+긴장 — "완전히 사망해 버린 코스닥"
숫자를 넣으면 더 좋다(실측 40%가 숫자 포함).
해시태그는 **종목명·테마 위주**로 3~4개: #삼성전자 #SK하이닉스 #반도체 #주식 처럼.
소재와 무관한 태그는 넣지 마라.
★**단, 본문과 똑같은 규칙이 제목에도 적용된다.** "지금 사라", "무조건 오른다", "○○원 간다"
같은 매수·매도 권유나 주가 예측 단정은 금지다. 긴장은 지어낸 예측이 아니라 **원문에 있는
사실**로 만들어라. 낚시 제목을 만들되 거짓말은 하지 마라.

# 출력 (반드시 JSON만)
{{
 "headline_top": "상단 고정 헤드라인 윗줄 (12자 이내)",
 "headline_bottom": "아랫줄, 노란색 강조 (12자 이내)",
 "yt_title": "훅 문장만 (해시태그는 아래에 따로)",
 "hashtags": ["삼성전자", "SK하이닉스", "반도체"],
 "excluded_note": "재료에서 제외한 것과 이유 한 줄",
 "bg_queries": ["gpu circuit board macro", "server room data center", "stock market ticker board", "city skyline night"],
 "sentences": [
   {{"text": "(1=오프닝 훅) 부채비율이 1년 만에 240%로 뛰었는데 이 회사 정말 괜찮을까?",
     "card": {{"kind": "number", "big": "240%", "label": "1년 만에 오른 부채비율"}}}},
   {{"text": "문장", "card": {{"kind": "bullets", "lines": ["항목1", "항목2"]}}}},
   {{"text": "문장", "card": {{"kind": "quote", "text": "인용문", "label": "커뮤니티 반응"}}}},
   {{"text": "(마지막=댓글 유도 질문) 당신이라면 이 수치를 보고도 기대를 걸겠습니까?",
     "card": {{"kind": "keyword", "big": "당신의 생각은?", "label": "댓글로 남겨주세요"}}}}
 ]
}}

# 재료
제목: {title}

본문:
{body}

댓글 (익명 커뮤니티 반응이다. 사실 확인이 안 된 내용이며 욕설·정치공격은 걸러서 써라):
{comments}
"""


def make_script(pool, model, title, body, comments):
    # 댓글 페이지를 넘기며 모으는 과정에서 중복이 섞인다(실측 27개 중 5개 중복). 중복이
    # 앞자리를 차지하면 뒤쪽의 정정 답글이 4000자 제한 밖으로 밀릴 수 있어 먼저 제거한다.
    uniq_comments = list(dict.fromkeys(c.strip() for c in (comments or []) if c and c.strip()))
    prompt = SCRIPT_PROMPT.format(
        title=title,
        body=(body or "(본문 없음)")[:3500],
        comments="\n".join(f"- {c}" for c in uniq_comments[:120])[:4000],
    )
    # 키가 전부 소진돼 예비 모델(gemini-flash-lite-latest)로 넘어가면 JSON을 도중에 끊어
    # 보내는 경우가 실측으로 있었다(2026-08-21, "Expecting ',' delimiter"로 파싱 실패).
    # responseMimeType=json이어도 100% 보장은 아니므로 한 번은 그대로 재시도한다.
    last_err = None
    for attempt in range(2):
        data = pool.post(f"{model}:generateContent",
                         {"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": {"responseMimeType": "application/json",
                                                "temperature": 0.7}})
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        try:
            plan = json.loads(raw)
            break
        except json.JSONDecodeError as e:
            last_err = e
            log(f"  ⚠ 대본 JSON 파싱 실패({str(e)[:60]}) — {'재시도' if attempt == 0 else '포기'}")
    else:
        raise RuntimeError(f"대본 JSON 파싱 2회 실패: {last_err}")
    sents = [s for s in plan.get("sentences", []) if (s.get("text") or "").strip()]
    if len(sents) < 6:
        raise RuntimeError(f"대본 문장이 너무 적다({len(sents)}개) — 소재가 빈약한 듯")
    for s in sents:
        if not isinstance(s.get("card"), dict):
            s["card"] = {"kind": "none"}
    plan["sentences"] = sents
    return plan


# ─────────────────────────────────────────────────────────
# 2단계 · 화면 렌더 (사진 없음, 전부 자체 렌더)
# ─────────────────────────────────────────────────────────
BG = (8, 8, 10)
# ★배경 사진은 '분위기'용이지 '증거'용이 아니다. 핫이슈 채널에서 스톡사진을 사실 장면처럼
# 쓰다가 "지자체 지원금" 문장에 바티칸 추기경 사진이 붙은 사고가 있었다. 그래서 여기서는
# 크게 블러 + 어둡게 깔아 배경으로만 쓰고, 정보는 전부 글자 카드로 전달한다.
BG_COUNT = 4          # 영상 한 편에 쓰는 배경 장수 (문장들이 나눠 쓴다)
BG_BLUR = 22          # Openverse는 글자 박힌 포스터가 섞여 나와서 세게 뭉갠다
BG_DIM = 0.68         # 검게 덮는 정도 (0=원본, 1=완전 검정)
# ★정지 사진만 이어지면 화면이 재미없다는 지적(2026-08-23)으로 켄번즈(천천히 확대) 추가.
# AI로 영상 클립을 생성하는 방식(Flow/Veo)도 검토했으나 카드뉴스·핫이슈와 크롬 프로필을 공유해
# 동시 실행이 안 되고 월간 생성 한도도 이미 해양 채널이 쓰고 있어서, 기존 PNG 프레임 구조를
# 그대로 두고 사진을 조금씩 확대해 굽는 방식으로 갔다(사용자 선택). 완전히 매끄러운 30fps
# 애니메이션은 아니고 자막 전환(1~3초)마다 한 단계씩 확대되는 계단식이지만 정지 화면보다는
# 확실히 나아진다. 사진을 목표 해상도보다 크게 받아둬야 확대해도 화질이 안 깨진다.
BG_OVERSCAN = 1.32    # 목표 해상도 대비 여유 배율 (줌인 여유분)
KEN_BURNS_ZOOM_END = 1.16   # 배경 하나가 완전히 노출되는 동안 도달하는 최종 확대 배율
CARD_BG = (22, 24, 30)
CARD_LINE = (60, 66, 80)
ACCENT = (255, 214, 40)
HEADLINE_Y = 120
SUB_TOP = 400
SUB_MAX_H = 360
CARD_TOP = 830
CARD_BOTTOM = 1760
CARD_PAD = 60


def _wrap(text, font, max_w):
    return clip_auto.wrap_text(text, font, max_w)


def _panel(d, box, radius=36):
    d.rounded_rectangle(box, radius=radius, fill=CARD_BG, outline=CARD_LINE, width=3)


def has_card(card):
    """실제로 그릴 내용이 있는 카드인지. 없으면 자막을 화면 중앙으로 올린다."""
    c = card or {}
    kind = c.get("kind", "none")
    if kind in ("number", "keyword"):
        return bool(str(c.get("big") or "").strip())
    if kind == "bullets":
        return any(str(x).strip() for x in (c.get("lines") or []))
    if kind == "quote":
        return bool(str(c.get("text") or "").strip())
    if kind in ("step", "verdict"):
        return True
    if kind == "chart":
        # ★chart는 패널을 render_card()가 그리지 않는다 — 배경 자체가 이미
        # render_chart_card()로 구운 패널이기 때문(상따도감 티커 파이프라인, stock_ticker.py).
        # 여기서는 "자막을 위쪽 작은 칸에만 그려라"는 신호로만 쓰인다.
        return True
    return False


VPAD = 70          # 패널 안쪽 위아래 여백
MIN_PANEL_H = 300


def _card_content(card, inner_w):
    """카드에 그릴 것들을 (그리기함수, 높이) 목록으로 만든다.

    패널을 CARD_TOP~CARD_BOTTOM에 꽉 채우면 3줄짜리 불릿에도 900px 판이 깔려
    속이 텅 빈 것처럼 보인다. 그래서 내용 높이를 먼저 재고 패널을 거기에 맞춘다.
    """
    kind = card.get("kind", "none")
    ops = []

    if kind in ("number", "keyword"):
        big = str(card.get("big") or "").strip()
        label = str(card.get("label") or "").strip()
        # 수치는 최대한 크게, 키워드는 글자 수가 많으므로 조금 작게 시작한다.
        f_big = hv._fit_line(big, inner_w, 260 if kind == "number" else 170, min_size=80)
        ops.append(("center", big, f_big, ACCENT, f_big.size + 40))
        f_lab = ImageFont.truetype(FONT_BOLD, 58)
        for ln in (_wrap(label, f_lab, inner_w) if label else []):
            ops.append(("center", ln, f_lab, (215, 220, 232), f_lab.size + 16))

    elif kind == "bullets":
        lines = [str(x).strip() for x in (card.get("lines") or []) if str(x).strip()][:3]
        f = ImageFont.truetype(FONT_BOLD, 66)
        for ln in lines:
            for i, w in enumerate(_wrap(ln, f, inner_w - 60)):
                ops.append(("bullet" if i == 0 else "left", w, f, (235, 238, 246), f.size + 26))

    elif kind == "quote":
        text = str(card.get("text") or "").strip()
        label = str(card.get("label") or "커뮤니티 반응").strip()
        f_q = ImageFont.truetype(FONT_BOLD, 72)
        for ln in _wrap(f'"{text}"', f_q, inner_w):
            ops.append(("center", ln, f_q, (235, 238, 246), f_q.size + 20))
        f_lab = ImageFont.truetype(FONT_BOLD, 46)
        ops.append(("center", f"— {label}", f_lab, (150, 158, 176), f_lab.size + 24))

    elif kind == "step":
        # 판정법 3단계 카드 (2026-09-23) — 매 영상 같은 모양으로 반복돼 채널 시그니처가 된다.
        n = int(card.get("n") or 1)
        title = str(card.get("title") or STEP_TITLES.get(n, "")).strip()
        big = str(card.get("big") or "").strip()
        label = str(card.get("label") or "").strip()
        f_t = ImageFont.truetype(FONT_BOLD, 56)
        ops.append(("step_badge", f"{n}단계 · {title}", f_t, ACCENT, f_t.size + 60))
        if big:
            f_big = hv._fit_line(big, inner_w, 190 if not card.get("bars") else 150, min_size=80)
            ops.append(("center", big, f_big, (255, 255, 255), f_big.size + 36))
        if card.get("bars"):
            ops.append(("bars", card["bars"], ImageFont.truetype(FONT_BOLD, 40), None, 330))
        f_lab = ImageFont.truetype(FONT_BOLD, 52)
        for ln in (_wrap(label, f_lab, inner_w) if label else []):
            ops.append(("center", ln, f_lab, (190, 196, 210), f_lab.size + 14))

    elif kind == "verdict":
        mark = str(card.get("mark") or "X").strip()
        label = str(card.get("label") or "").strip()
        f_q = ImageFont.truetype(FONT_BOLD, 50)
        ops.append(("center", "판정 · 공시로 설명되나?", f_q, (170, 176, 192), f_q.size + 30))
        ops.append(("mark", mark, None, VERDICT_COLORS.get(mark, ACCENT), 300))
        f_lab = ImageFont.truetype(FONT_BOLD, 58)
        for ln in (_wrap(label, f_lab, inner_w) if label else []):
            ops.append(("center", ln, f_lab, (235, 238, 246), f_lab.size + 16))

    return ops


STEP_TITLES = {1: "공시 확인", 2: "거래 규모", 3: "뉴스 확인"}
VERDICT_COLORS = {"O": (80, 210, 140), "△": ACCENT, "X": (235, 100, 100)}


def _draw_mark(d, cx, y, mark, color):
    """O/△/X를 도형으로 그린다(폰트에 △ 글리프가 없을 수 있다)."""
    if mark not in ("O", "△", "X"):
        return                           # 도장 애니메이션이 기호 자리를 대신 채운다(stock_fx)
    r, w = 120, 26
    cy = y + 150
    if mark == "O":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=w)
    elif mark == "△":
        d.polygon([(cx, cy - r), (cx + r * 1.1, cy + r * 0.85), (cx - r * 1.1, cy + r * 0.85)], outline=color, width=w)
    else:
        d.line([(cx - r * 0.8, cy - r * 0.8), (cx + r * 0.8, cy + r * 0.8)], fill=color, width=w + 8)
        d.line([(cx - r * 0.8, cy + r * 0.8), (cx + r * 0.8, cy - r * 0.8)], fill=color, width=w + 8)


def _draw_vol_bars(d, cx, y, bars, font):
    """[(라벨, 값, 색), ...] 막대 — '1.6배'를 눈으로 보이게."""
    vmax = max(v for _, v, _ in bars) or 1
    bw, gap, hmax = 170, 150, 230
    x = cx - (bw * len(bars) + gap * (len(bars) - 1)) / 2
    base = y + hmax + 10
    for lab, v, col in bars:
        h = max(8, hmax * v / vmax)
        d.rectangle((x, base - h, x + bw, base), fill=col)
        d.text((x + bw / 2, base + 16), lab, font=font, fill=(190, 196, 210), anchor="ma")
        x += bw + gap


def render_card(d, card):
    """CARD_TOP~CARD_BOTTOM 영역 안에, 내용 높이에 맞춘 패널로 정보 카드를 그린다."""
    if not has_card(card):
        return
    if (card or {}).get("kind") == "chart":
        # 배경 자체가 이미 차트 패널이다. big이 있으면 그 위에 숫자만 크게 띄운다(말하는 숫자를 눈으로).
        big = str(card.get("big") or "").strip()
        if big:
            f_big = ImageFont.truetype(FONT_BOLD, 150)
            f_lab = ImageFont.truetype(FONT_BOLD, 50)
            label = str(card.get("label") or "").strip()
            bw = max(f_big.getlength(big), f_lab.getlength(label)) + 90
            bx0, by0 = 110, CARD_TOP + 150
            d.rounded_rectangle((bx0, by0, bx0 + bw, by0 + 270), radius=30, fill=(14, 14, 18),
                                outline=ACCENT, width=5)
            d.text((bx0 + bw / 2, by0 + 105), big, font=f_big, fill=ACCENT, anchor="mm")
            if label:
                d.text((bx0 + bw / 2, by0 + 222), label, font=f_lab, fill=(220, 224, 234), anchor="mm")
        return
    x0, x1 = 70, W - 70
    inner_w = (x1 - x0) - CARD_PAD * 2
    ops = _card_content(card, inner_w)
    if not ops:
        return

    region_top, region_bot = CARD_TOP, CARD_BOTTOM
    content_h = sum(h for *_, h in ops)
    panel_h = max(MIN_PANEL_H, min(region_bot - region_top, content_h + VPAD * 2))
    py0 = region_top + ((region_bot - region_top) - panel_h) / 2
    _panel(d, (x0, py0, x1, py0 + panel_h))

    cx = (x0 + x1) / 2
    y = py0 + (panel_h - content_h) / 2
    for how, text, font, fill, h in ops:
        if how == "center":
            d.text((cx, y), text, font=font, fill=fill, anchor="ma")
        elif how == "mark":
            _draw_mark(d, cx, y, text, fill)
        elif how == "bars":
            _draw_vol_bars(d, cx, y, text, font)
        elif how == "step_badge":
            bw = font.getlength(text) + 70
            d.rounded_rectangle((cx - bw / 2, y - 6, cx + bw / 2, y + font.size + 22), radius=40,
                                fill=(52, 44, 10), outline=ACCENT, width=4)
            d.text((cx, y + 8), text, font=font, fill=fill, anchor="ma")
        else:
            if how == "bullet":
                d.ellipse((x0 + CARD_PAD, y + font.size / 2 - 9,
                           x0 + CARD_PAD + 18, y + font.size / 2 + 9), fill=ACCENT)
            d.text((x0 + CARD_PAD + 46, y), text, font=font, fill=fill, anchor="la")
        y += h


CHART_FOCUS = {"xy": None}      # 마지막으로 그린 차트의 '오늘 캔들' 좌표 — 줌인 중심


def zoom_chart(img, z, focus=None):
    """차트 패널 안쪽만 z배로 확대(오늘 캔들 쪽으로). 헤드라인·자막 자리는 건드리지 않는다."""
    if z <= 1.001:
        return img
    x0, y0, x1, y1 = 76, CARD_TOP + 6, W - 76, CARD_BOTTOM - 6
    pw, ph = x1 - x0, y1 - y0
    cw, ch = pw / z, ph / z
    fx, fy = focus or CHART_FOCUS["xy"] or ((x0 + x1) / 2, (y0 + y1) / 2)
    # 초점을 크롭 창의 오른쪽 2/3 지점에 두어 왼쪽 흐름도 조금 남긴다
    cx0 = min(max(fx - cw * 0.68, x0), x1 - cw)
    cy0 = min(max(fy - ch * 0.5, y0), y1 - ch)
    out = img.copy()
    crop = img.crop((int(cx0), int(cy0), int(cx0 + cw), int(cy0 + ch))).resize((pw, ph), Image.LANCZOS)
    out.paste(crop, (x0, y0))
    ImageDraw.Draw(out).rounded_rectangle((70, CARD_TOP, W - 70, CARD_BOTTOM), radius=36,
                                          outline=(58, 64, 78), width=3)
    return out


def render_chart_card(history, name, callout=None, callout_color=None):
    """종목의 실제 일봉 데이터로 캔들차트 패널을 그린다 (상따도감 티커 파이프라인 전용).

    ★일반 스톡사진 대신 이 카드를 쓰는 이유: 스톡사진은 모든 종목에 똑같이 보이고
    브랜드명을 검색어에 못 넣게 막아뒀다(로고·경쟁사 오인 리스크). 반면 이 차트는
    공개 시세 데이터를 우리가 직접 그린 것이라 종목마다 실제로 다르고 저작권 문제가
    아예 없다. history는 [[날짜,시가,고가,저가,종가,거래량,...], ...] 형태(오래된→최신순),
    마지막 항목(오늘)만 ACCENT 색으로 강조한다.

    CARD_TOP~CARD_BOTTOM 자리에 통째로 그려서 render_scene에 bg로 통째로 넘긴다 —
    render_card()는 kind="chart"일 때 이 패널을 또 그리지 않고 건너뛴다(중복 방지).
    """
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = 70, CARD_TOP, W - 70, CARD_BOTTOM
    _panel(d, (x0, y0, x1, y1))

    pad_x, top, bottom = x0 + 40, y0 + 130, y1 - 60
    plot_x1 = x1 - 40
    n = len(history)
    if n == 0:
        return img
    highs = [float(r[2]) for r in history]
    lows = [float(r[3]) for r in history]
    hi, lo = max(highs), min(lows)
    span = (hi - lo) or 1

    def y(v):
        return bottom - (v - lo) / span * (bottom - top)

    for i in range(4):
        gy = top + (bottom - top) * i / 3
        d.line([(pad_x, gy), (plot_x1, gy)], fill=(45, 48, 58), width=1)

    slot = (plot_x1 - pad_x) / n
    body_w = slot * 0.55
    for i, row in enumerate(history):
        o, hi_, lo_, c = float(row[1]), float(row[2]), float(row[3]), float(row[4])
        cx = pad_x + slot * i + slot / 2
        is_last = i == n - 1
        color = ACCENT if is_last else ((80, 210, 140) if c >= o else (225, 95, 95))
        d.line([(cx, y(hi_)), (cx, y(lo_))], fill=color, width=3)
        top_b, bot_b = sorted([y(o), y(c)])
        d.rectangle([cx - body_w / 2, top_b, cx + body_w / 2, max(bot_b, top_b + 3)], fill=color)

    # ★첫 5초에 '무언가를 가리키는' 화면 (2026-09-23): 오늘 캔들에 화살표 + 사실 한 줄 말풍선,
    # 전일 종가 점선. 매수·손절 같은 행동 레벨은 긋지 않는다 — 가리키는 건 '오늘 일어난 일'뿐.
    if n >= 2:
        prev_c = float(history[-2][4])
        py_ = y(prev_c)
        xx = pad_x
        while xx < plot_x1 - 150:
            d.line([(xx, py_), (min(xx + 18, plot_x1 - 150), py_)], fill=(150, 158, 176), width=3)
            xx += 30
        f_ref = ImageFont.truetype(FONT_BOLD, 30)
        d.text((pad_x + 6, py_ - 8), f"전일 종가 {int(prev_c):,}", font=f_ref, fill=(150, 158, 176), anchor="ld")
    cx_last = pad_x + slot * (n - 1) + slot / 2
    ring_t, ring_b = y(float(history[-1][2])), y(float(history[-1][3]))
    rr = max(46, (ring_b - ring_t) / 2 + 26)
    ring_cy = (ring_t + ring_b) / 2
    d.ellipse((cx_last - rr * 0.8, ring_cy - rr, cx_last + rr * 0.8, ring_cy + rr),
              outline=callout_color or ACCENT, width=6)
    CHART_FOCUS["xy"] = (cx_last, ring_cy)
    if callout:
        col = callout_color or ACCENT
        tip_y = y(float(history[-1][2])) - 14
        f_c = ImageFont.truetype(FONT_BOLD, 50)
        tw = f_c.getlength(callout) + 60
        bx1 = cx_last - 40
        bx0 = max(pad_x, bx1 - tw)
        by0 = max(top - 40, tip_y - 250)
        by1 = by0 + 84
        # 화살표: 말풍선 오른쪽 아래 → 오늘 캔들 꼭대기
        sx, sy_ = bx1 - 30, by1
        d.line([(sx, sy_), (cx_last, tip_y)], fill=col, width=9)
        import math
        ang = math.atan2(tip_y - sy_, cx_last - sx)
        for da in (2.6, -2.6):
            d.line([(cx_last, tip_y), (cx_last + 42 * math.cos(ang + da), tip_y + 42 * math.sin(ang + da))],
                   fill=col, width=9)
        d.rounded_rectangle((bx0, by0, bx0 + tw, by1), radius=24, fill=(28, 26, 12), outline=col, width=5)
        d.text((bx0 + tw / 2, (by0 + by1) / 2), callout, font=f_c, fill=col, anchor="mm")

    f_name = ImageFont.truetype(FONT_BOLD, 52)
    d.text((pad_x, y0 + 60), name, font=f_name, fill=(235, 238, 246), anchor="lm")
    f_price = ImageFont.truetype(FONT_BOLD, 60)
    d.text((plot_x1, y0 + 60), f"{int(float(history[-1][4])):,}원", font=f_price, fill=ACCENT, anchor="rm")

    return img


def fetch_backgrounds(queries):
    """분위기용 배경 사진을 구해온다. 실패하면 None이 들어가고 검은 배경으로 나간다.

    ★켄번즈 줌인을 위해 목표 해상도(W,H)보다 BG_OVERSCAN배 크게 받아둔다 — 그래야
    노출 시간 동안 확대해도 원본 해상도 안에서 크롭돼 화질이 안 깨진다.
    """
    ow, oh = round(W * BG_OVERSCAN), round(H * BG_OVERSCAN)
    try:
        import photo_bg
        photo_bg.set_pexels_key(pipeline.CFG.get("PEXELS_API_KEY", ""))
        imgs = photo_bg.fetch_backgrounds(queries[:BG_COUNT], ow, oh, blur=BG_BLUR)
    except Exception as e:
        log(f"  배경 사진 실패(검은 배경으로 진행): {str(e)[:100]}")
        return [None] * BG_COUNT
    out = []
    for im in imgs:
        if im is None:
            out.append(None)
            continue
        # 글자가 묻히지 않게 충분히 어둡게 덮는다.
        dark = Image.new("RGBA", (ow, oh), (0, 0, 0, int(255 * BG_DIM)))
        out.append(Image.alpha_composite(im.convert("RGBA"), dark).convert("RGB"))
    got = sum(1 for i in out if i is not None)
    log(f"  배경 사진 {got}/{len(out)}장 확보 (켄번즈용 {ow}x{oh} 원본)")
    return out


def ken_burns_frame(base_img, progress):
    """base_img(오버스캔 크기, 이미 블러+어둡게 합성됨)에서 progress(0~1)만큼 확대된
    (W,H) 프레임을 잘라낸다. progress가 배경 하나의 노출 시간 동안 0→1로 흐르면
    화면이 조금씩 확대되는 것처럼 보인다(자막 전환 단위 계단식 — 완전한 30fps
    연속 애니메이션은 아니다)."""
    if base_img is None:
        return None
    zoom = 1.0 + (KEN_BURNS_ZOOM_END - 1.0) * max(0.0, min(1.0, progress))
    ow, oh = base_img.size
    cw, ch = ow / zoom, oh / zoom
    x0, y0 = (ow - cw) / 2, (oh - ch) / 2
    return base_img.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.LANCZOS)


def render_scene(text, idx, headline, card, bg=None):
    canvas = bg.copy() if bg is not None else Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(canvas)
    max_w = W - 90

    # 상단 고정 헤드라인 2줄 (영상 내내 동일)
    y = HEADLINE_Y
    for line, color in ((headline[0], (255, 255, 255)), (headline[1], ACCENT)):
        if not line:
            continue
        f = hv._fit_line(line, max_w, 82)
        hv._draw_outlined(d, W / 2, y, line, f, color, 10)
        y += f.size + 26

    # 본문 자막. 카드가 없는 문장은 아래 2/3가 통째로 비어 휑해 보이므로, 자막을
    # 화면 중앙으로 내리고 글씨도 키운다 (첫 영상에서 실제로 문제가 됐던 부분).
    card_on = has_card(card)
    box_top, box_h = (SUB_TOP, SUB_MAX_H) if card_on else (SUB_TOP, CARD_BOTTOM - SUB_TOP)
    start_size = 68 if card_on else 92
    size = start_size
    while size >= 42:
        f = ImageFont.truetype(FONT_BOLD, size)
        lines = _wrap(text, f, max_w)
        line_h = size + 20
        if line_h * len(lines) <= box_h:
            break
        size -= 4
    sy = box_top + (box_h - line_h * len(lines)) / 2
    for ln in lines:
        hv._draw_outlined(d, W / 2, sy, ln, f, (255, 255, 255), max(5, size // 13))
        sy += line_h

    render_card(d, card)

    # 면책 문구 (주식 채널이라 항상 노출한다)
    f_disc = ImageFont.truetype(FONT_BOLD, 34)
    d.text((W / 2, H - 70), DISCLAIMER, font=f_disc, fill=(120, 126, 142), anchor="ma")

    path = os.path.join(WORK, f"scene_{idx:03d}.png")
    canvas.save(path)
    return path


def qa_check(out_path):
    """핫이슈용 QA를 그대로 쓰면 '배경 사진이 없다'고 오진한다 — 이 채널은 사진을 안 쓴다."""
    import base64

    frame = os.path.join(WORK, "qa_frame.jpg")
    clip_auto.run_ffmpeg(["-y", "-ss", "3", "-i", out_path, "-frames:v", "1", "-update", "1", frame],
                         quiet=True)
    if not os.path.exists(frame):
        return True, "프레임 추출 실패 — QA 생략하고 진행"
    with open(frame, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    try:
        data = pipeline.POOL.post(
            f"{pipeline.TEXT_MODEL}:generateContent",
            {"contents": [{"parts": [
                {"text": "이 이미지는 주식 정보 쇼츠의 한 장면이다. 어둡게 깐 배경 사진 위에 "
                         "자막과 정보 카드(글자 위주)가 겹쳐 있는 것이 정상 레이아웃이다. "
                         "다음 결함만 확인해라: "
                         "(1) 글자가 깨지거나 네모(□)나 이상한 문자로 나오지 않는지 "
                         "(2) 자막이나 카드가 화면 밖으로 잘리거나 서로 겹쳐 읽을 수 없는지 "
                         "(3) 배경 사진이 너무 밝거나 선명해서 흰 글씨가 안 읽히는지 "
                         "(4) 화면이 완전히 비어 아무 글자도 없지는 않은지. "
                         "반드시 JSON만: {\"ok\": true/false, \"reason\": \"한줄 이유\"}"},
                {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
            ]}], "generationConfig": {"responseMimeType": "application/json"}},
        )
        r = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        return bool(r.get("ok", True)), r.get("reason", "")
    except Exception as e:
        return True, f"QA 호출 실패, 통과 처리: {str(e)[:100]}"


def clean_work():
    for f in os.listdir(WORK):
        if f.startswith(("scene_", "raw_", "seg_")) or f == "qa_frame.jpg":
            try:
                os.remove(os.path.join(WORK, f))
            except OSError:
                pass


# ─────────────────────────────────────────────────────────
# 3단계 · 전체 실행
# ─────────────────────────────────────────────────────────
def run_one(item):
    log(f"[주식] {item['title']}  (댓{item.get('comments', 0)} 추{item.get('votes', 0)})")

    if item.get("_body_text"):
        # 뉴스 폴백 후보 — 선정 단계에서 이미 본문·댓글을 확인해뒀다(fetch_news_candidates).
        log("  뉴스 소재 — 저장된 본문 재사용...")
        post = {"title": item["title"], "body_text": item["_body_text"],
               "comments": item.get("_comments") or [], "url": item["url"], "images": []}
    else:
        log("  상세페이지 스크래핑 중 (실제 크롬)...")
        post = sc.fetch_posts([item])[0]
    if len(post["body_text"]) < 30 and len(post["comments"]) < 10:
        raise RuntimeError("본문·댓글이 너무 빈약해 소재로 부적합")
    log(f"  본문 {len(post['body_text'])}자, 댓글 {len(post['comments'])}개 확보")

    log("  대본 작성 중 (팩트/의견 분리)...")
    plan = make_script(pipeline.POOL, pipeline.TEXT_MODEL, post["title"] or item["title"],
                       post["body_text"], post["comments"])
    log(f"  대본 {len(plan['sentences'])}문장. 제외: {plan.get('excluded_note', '')[:90]}")

    headline = (plan.get("headline_top") or "", plan.get("headline_bottom") or item["title"][:14])

    log("  배경 사진 수집 중...")
    queries = [q for q in (plan.get("bg_queries") or []) if str(q).strip()]
    backgrounds = fetch_backgrounds(queries or ["stock market chart", "factory interior",
                                                 "city skyline night", "abstract texture background"])

    log("  TTS 생성 중...")
    seg_wavs, durations = hv.synth_all(plan["sentences"])

    log("  자막 렌더링 중...")
    n_sent = len(plan["sentences"])
    # 문장들이 배경 4장을 순서대로 나눠 쓴다 (도입 → 본론 → 반론 → 마무리). 켄번즈 확대는
    # '배경 하나가 노출되는 전체 시간' 동안 0→1로 흘러야 하므로, 그 배경을 쓰는 문장들의
    # 총 노출 시간을 먼저 구해둔다.
    bg_of = [min(si * len(backgrounds) // max(1, n_sent), len(backgrounds) - 1) for si in range(n_sent)]
    bg_total = {}
    for si, dur in enumerate(durations):
        bg_total[bg_of[si]] = bg_total.get(bg_of[si], 0.0) + dur
    bg_elapsed = {}

    scene_paths, scene_durs = [], []
    for si, (sent, dur) in enumerate(zip(plan["sentences"], durations)):
        bidx = bg_of[si]
        base_bg, total = backgrounds[bidx], bg_total.get(bidx, dur) or dur
        for shown, d in hv.build_subtitle_steps(sent["text"], dur):
            progress = bg_elapsed.get(bidx, 0.0) / total
            frame_bg = ken_burns_frame(base_bg, progress)
            scene_paths.append(render_scene(shown, len(scene_paths), headline, sent.get("card"), frame_bg))
            scene_durs.append(d)
            bg_elapsed[bidx] = bg_elapsed.get(bidx, 0.0) + d

    day = datetime.date.today().isoformat()
    safe = re.sub(r'[\\/:*?"<>|]', "", item["title"]).strip()[:40] or "주식"
    out_dir = os.path.join(OUT, day)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{safe}.mp4")

    log("  영상 합성 중...")
    clip_auto.build_video(scene_paths, seg_wavs, scene_durs, out_path)
    clip_auto.clean_work()

    # 대본은 사람이 팩트를 검수해야 하므로 영상 옆에 그대로 남긴다.
    with open(os.path.splitext(out_path)[0] + ".plan.json", "w", encoding="utf-8") as f:
        json.dump({"item": item, "plan": plan, "body": post["body_text"][:2000]},
                  f, ensure_ascii=False, indent=1)

    log("  자동 QA 확인 중...")
    ok, reason = qa_check(out_path)
    log(f"  QA 결과: {'통과' if ok else '실패'} — {reason}")
    kinds = {}
    for s in plan["sentences"]:
        k = (s.get("card") or {}).get("kind", "none")
        kinds[k] = kinds.get(k, 0) + 1
    log(f"  카드 구성: {kinds}")
    clean_work()

    return {"mp4": out_path, "plan": plan, "post": post, "qa_ok": ok, "qa_reason": reason}


# ★주식 게시판 인기글 1위는 거의 매일 정치글이다(실측: 댓글 157개짜리 대통령 발언글).
# 대본 프롬프트로 정치 표현을 막아도 소재 자체가 정치면 영상이 정치 영상이 된다.
# 수익화·명예훼손 양쪽으로 불리하므로 소재 선정 단계에서 잘라낸다.
POLITICS_HINTS = (
    "이재명", "윤석열", "문재인", "박근혜", "대통령", "민주당", "국민의힘", "조국",
    "노란봉투", "탄핵", "정치", "좌파", "우파", "빨갱이", "친일", "매국",
)
# 수익 인증·감정 배설 글. 반응은 터지지만 본문이 한 줄이라 대본이 안 나온다.
THIN_HINTS = (
    "수익률", "익절", "존버", "가즈아", "탈출각", "인증", "ㅋㅋㅋ", "ㅠㅠ",
    "물렸", "손절", "떡락", "떡상", "오늘의 pick",
    # 펨코 커뮤니티 내부 이야기 (포인트·이모티콘·등급). 주식과 무관한데 반응은 크게 터진다.
    "이미지콘", "댓글티콘", "개추", "비추", "알등이", "ㄹㅇㅋㅋ", "눈팅", "닉네임",
)


def _reject(title):
    t = title.lower()
    for h in POLITICS_HINTS:
        if h in title:
            return f"정치 소재({h})"
    for h in THIN_HINTS:
        if h in t:
            return f"인증·잡담({h})"
    if len(title) < 8:
        return "제목이 너무 짧음"
    return None


def run_multi(title, url, sources, comments=None):
    """여러 출처(뉴스 팩트 + 커뮤니티 댓글 등)를 합쳐 한 편을 만든다.

    sources: [{"label": "SBS Biz", "url": "...", "body": "..."}, ...] 순서대로 이어붙인다.
    comments: 커뮤니티 댓글 리스트(선택). run_one과 뒷부분(배경·TTS·렌더·합성)은 완전히 동일하다.
    fetch_post를 안 쓰므로 여기서 조합한 본문이 사실 그대로인지는 호출부가 이미 확인해야 한다.
    """
    body = "\n\n".join(f"[{s.get('label', s.get('url', ''))}]\n{s['body']}" for s in sources if s.get("body"))
    log(f"[주식/복수소스] {title}  (출처 {len(sources)}개, 댓글 {len(comments or [])}개)")

    log("  대본 작성 중 (팩트/의견 분리)...")
    plan = make_script(pipeline.POOL, pipeline.TEXT_MODEL, title, body, comments or [])
    log(f"  대본 {len(plan['sentences'])}문장. 제외: {plan.get('excluded_note', '')[:90]}")

    headline = (plan.get("headline_top") or "", plan.get("headline_bottom") or title[:14])

    log("  배경 사진 수집 중...")
    queries = [q for q in (plan.get("bg_queries") or []) if str(q).strip()]
    backgrounds = fetch_backgrounds(queries or ["stock market chart", "factory interior",
                                                 "city skyline night", "abstract texture background"])

    log("  TTS 생성 중...")
    seg_wavs, durations = hv.synth_all(plan["sentences"])

    log("  자막 렌더링 중...")
    n_sent = len(plan["sentences"])
    bg_of = [min(si * len(backgrounds) // max(1, n_sent), len(backgrounds) - 1) for si in range(n_sent)]
    bg_total = {}
    for si, dur in enumerate(durations):
        bg_total[bg_of[si]] = bg_total.get(bg_of[si], 0.0) + dur
    bg_elapsed = {}

    scene_paths, scene_durs = [], []
    for si, (sent, dur) in enumerate(zip(plan["sentences"], durations)):
        bidx = bg_of[si]
        base_bg, total = backgrounds[bidx], bg_total.get(bidx, dur) or dur
        for shown, d in hv.build_subtitle_steps(sent["text"], dur):
            progress = bg_elapsed.get(bidx, 0.0) / total
            frame_bg = ken_burns_frame(base_bg, progress)
            scene_paths.append(render_scene(shown, len(scene_paths), headline, sent.get("card"), frame_bg))
            scene_durs.append(d)
            bg_elapsed[bidx] = bg_elapsed.get(bidx, 0.0) + d

    day = datetime.date.today().isoformat()
    safe = re.sub(r'[\\/:*?"<>|]', "", title).strip()[:40] or "주식"
    out_dir = os.path.join(OUT, day)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{safe}.mp4")

    log("  영상 합성 중...")
    clip_auto.build_video(scene_paths, seg_wavs, scene_durs, out_path)
    clip_auto.clean_work()

    with open(os.path.splitext(out_path)[0] + ".plan.json", "w", encoding="utf-8") as f:
        json.dump({"item": {"title": title, "url": url, "sources": [s.get("url") for s in sources]},
                   "plan": plan, "body": body[:2500]}, f, ensure_ascii=False, indent=1)

    log("  자동 QA 확인 중...")
    ok, reason = qa_check(out_path)
    log(f"  QA 결과: {'통과' if ok else '실패'} — {reason}")
    kinds = {}
    for s in plan["sentences"]:
        k = (s.get("card") or {}).get("kind", "none")
        kinds[k] = kinds.get(k, 0) + 1
    log(f"  카드 구성: {kinds}")
    clean_work()

    return {"mp4": out_path, "plan": plan, "post": {"url": url}, "qa_ok": ok, "qa_reason": reason}


def pick(top=1, by="comments", min_comments=30, pages=6, verbose=True):
    """인기 탭에서 아직 안 쓴 소재를 뽑는다 (정치·인증글 제외)."""
    used = {h["url"] for h in load_history()}
    rows = sc.list_hot(pages)
    log(f"  인기 탭 {len(rows)}건 수집")
    ranked = sc.rank(rows, by=by, min_comments=min_comments, exclude_urls=used)
    out = []
    for r in ranked:
        why = _reject(r["title"])
        if why:
            if verbose:
                log(f"  제외({why}): {r['title'][:40]}")
            continue
        out.append(r)
        if len(out) >= top:
            break
    return out


# ─────────────────────────────────────────────────────────
# 뉴스 폴백 (2026-08-31 추가 — "커뮤니티 글이 없으면 속보기사를 보내라"는 사용자 지시)
# ─────────────────────────────────────────────────────────
# 실측(2026-08-20~30, 11일)으로는 커뮤니티 후보가 하루도 빠짐없이 채워졌다 — 진짜 문제는
# "후보가 없다"가 아니라 "뽑힌 후보가 대본이 안 나온다"였고 그건 위(MIN_BODY·정치 얽힘
# 판정)에서 따로 고쳤다. 그래도 주말·증시 휴장일처럼 커뮤니티가 조용한 날의 안전판으로
# 넣어둔다. push()가 커뮤니티만으로 n개를 못 채웠을 때 마지막 보충으로만 쓴다.
def fetch_news_candidates(top=4, want=8):
    """네이버 뉴스 랭킹([[hotissue-shorts-project]]와 같은 트렌드 대시보드 서버 재사용)에서
    주식·경제 관련 기사를 후보로 뽑는다. 본문·댓글을 미리 확인해 실을 만한 것만 돌려준다.
    """
    try:
        pipeline.ensure_server(5177, pipeline.TREND, "시작.bat", "트렌드 대시보드")
        import requests
        r = requests.get(f"{hv.T_URL}/api/hot", params={"source": "news"}, timeout=15)
        items = r.json().get("items", [])
    except Exception as e:
        log(f"  뉴스 목록 조회 실패: {str(e)[:100]}")
        return []

    used = {h["url"] for h in load_history()}
    cands = []
    for it in items:
        title, url = (it.get("title") or "").strip(), (it.get("url") or "").strip()
        if not title or not url or url in used:
            continue
        if _reject(title):                    # 정치·인증 필터 재사용
            continue
        if stock_signal(title) < 1:           # 제목만 봤을 때는 느슨하게 (본문 확인 전)
            continue
        cands.append({"source": "news", "title": title, "url": url, "srl": "",
                      "comments": 0, "votes": 0, "cat": "뉴스"})
        if len(cands) >= want:
            break
    if not cands:
        log("  뉴스 후보 없음(제목 단계에서 전부 걸러짐)")
        return []

    log(f"  뉴스 후보 {len(cands)}개 본문 확인 중...")
    out = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        page = b.new_page()
        for c in cands:
            try:
                post = hv.scraper.fetch_naver_news(page, c["url"])
            except Exception as e:
                log(f"  뉴스 본문 실패({str(e)[:60]}): {c['title'][:30]}")
                continue
            body = (post.get("body_text") or "").strip()
            if len(body) < MIN_BODY or stock_signal(f"{c['title']} {body}") < MIN_SIGNAL:
                continue
            c["_body_text"] = body[:4000]
            c["_comments"] = post.get("comments") or []
            out.append(c)
            if len(out) >= top:
                break
        b.close()
    log(f"  뉴스 후보 {len(out)}개 확보")
    return out


YT_TITLE_LIMIT = 100


def build_title(plan):
    """훅 문장만 돌려준다. 해시태그는 반환은 하되(백엔드 tags·설명란용) 제목 문자열에는
    안 붙인다 — ★2026-09-17: 실측으로 "#종목 #상한가" 붙은 제목이 모바일에서 잘리고
    CTR을 깎아먹는 게 확인됨(다른 대박난 상한가 채널 제목엔 해시태그가 없었다).
    해시태그는 upload()가 유튜브 tags 메타데이터로 넣고, 설명란에도 텍스트로 넣는다."""
    hook = (plan.get("yt_title") or "").strip()
    if not hook:   # 구버전 대본 호환 — 화면 헤드라인으로 대체
        hook = f"{plan.get('headline_top', '')} {plan.get('headline_bottom', '')}".strip()
    hook = hook.rstrip("#").strip() or "주식 이슈"
    tags = [re.sub(r"[^0-9A-Za-z가-힣]", "", str(t)) for t in (plan.get("hashtags") or [])]
    tags = [t for t in dict.fromkeys(tags) if t][:4]
    return hook[:YT_TITLE_LIMIT], tags


def upload(result, privacy=None, desc=None, publish_at=None):
    """desc를 안 주면 대본 문장을 이어붙여 기본 설명을 만든다(기존 커뮤니티 소재용).
    상한가 티커 소재(stock_ticker.py)는 공시·뉴스 출처가 있는 자체 설명을 만들어 넘긴다.

    publish_at에 datetime을 주면 예약 발행이 된다(youtube_upload.upload_short가 이때
    privacyStatus를 private로 강제 전환 — 유튜브 API 요구사항)."""
    plan = result["plan"]
    yt_title, tags = build_title(plan)
    if desc is None:
        body = " ".join(s["text"] for s in plan["sentences"])[:400]
        # 유튜브 설명에는 원문 링크를 넣지 않는다 (사용자 지시 2026-08-12).
        # 해시태그는 제목에서 뺀 대신(모바일 CTR 보호) 여기 텍스트로 넣는다.
        tag_line = (" ".join(f"#{t}" for t in tags)) if tags else ""
        desc = (f"{body}\n\n{DISCLAIMER}. 이 영상은 특정 종목의 매수·매도를 권유하지 않습니다."
                + (f"\n\n{tag_line}" if tag_line else ""))
    url = youtube_upload.upload_short(
        result["mp4"], title=yt_title, description=desc,
        hashtags=(tags + ["주식", "증시", "shorts"]),
        category_id=pipeline.CFG.get("YOUTUBE_CATEGORY_STOCK", "25"),
        privacy=privacy or pipeline.YT_PRIVACY,
        channel=CHANNEL,
        publish_at=publish_at,
    )
    add_to_playlist(url, "shorts")
    return url


def set_privacy(video_id, privacy):
    """예약 공개 취소(private) / 지금 공개(public). 관리 권한(youtube.force-ssl) 토큰 필요."""
    from googleapiclient.discovery import build
    yt = build("youtube", "v3", credentials=youtube_upload._get_credentials(interactive=False, channel=CHANNEL))
    st = yt.videos().list(part="status", id=video_id).execute()["items"][0]["status"]
    body = {"id": video_id, "status": {"privacyStatus": privacy, "embeddable": st.get("embeddable", True),
                                       "license": st.get("license", "youtube"),
                                       "publicStatsViewable": st.get("publicStatsViewable", True),
                                       "selfDeclaredMadeForKids": False}}
    yt.videos().update(part="status", body=body).execute()


PLAYLISTS_FILE = os.path.join(WORK, "playlists.json")


def add_to_playlist(url, key):
    """★2026-10-13: 업로드한 영상을 시리즈 재생목록 맨 위에 넣는다(shorts·weekly·preview).
    재생목록 ID는 stock_work/playlists.json. 실패해도 업로드는 성공으로 둔다(관리 권한 토큰 필요)."""
    try:
        import re as _re
        from googleapiclient.discovery import build
        vid = _re.search(r"(?:shorts/|youtu\.be/|v=)([\w-]{6,})", url).group(1)
        pid = json.load(open(PLAYLISTS_FILE, encoding="utf-8"))[key]
        yt = build("youtube", "v3", credentials=youtube_upload._get_credentials(interactive=False, channel=CHANNEL))
        yt.playlistItems().insert(part="snippet", body={"snippet": {"playlistId": pid, "position": 0,
                                  "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
        log(f"  재생목록({key})에 추가")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 재생목록 추가 실패({key}): {str(e)[:100]}")


# ─────────────────────────────────────────────────────────
# 텔레그램 승인 흐름
# ─────────────────────────────────────────────────────────
SUMMARY_PROMPT = """아래는 주식 커뮤니티 화제글 {n}개의 제목과 본문 일부다.
각 글에 대해 두 가지를 판단해라.

1. summary: 무슨 내용인지 45자 이내 요약. 본문에 실제 정보(수치·근거·주장)가 있는지가 드러나게.

2. useful: **이 글로 35~45초 분량(6~8문장)의 압축형 주식 정보 쇼츠 대본을 만들 수 있는가**를
   true/false로.
   ★이게 핵심이다. 이 게시판은 주식 카테고리에 잡담을 올리는 사람이 많아서,
   카테고리가 '국내주식'이어도 내용은 잡담인 경우가 흔하다. 댓글이 많다고 속지 마라.
   - false로 해야 하는 것: 연애·신변잡기, 커뮤니티 내부 이야기(이모티콘·포인트·등급),
     수익 인증, 감정 배설, 단순 반응 유도, 본문 없이 제목만 있는 글, 짤방,
     성적 농담·친목글, 자기소개·인사말
   - true로 해야 하는 것: 기업·산업·정책·거시경제에 대한 사실이나 분석이 있는 글,
     뉴스 인용, 실적·수급·업황 논의. 글쓴이가 댓글에서 지적을 받고 수치를 정정하거나
     반대 근거를 인정한 글도 true — 오히려 검증 과정이 남아 있어 재료로 더 좋다.

   ★판단 기준은 "글이 길다/댓글이 많다"가 아니라 **무엇에 대해 말하고 있는가**다.
     특정 종목·지수·정책·실적·업황을 다루고 있지 않으면 본문이 아무리 길어도 false다.
     잡담 중간에 종목명을 한두 번 흘리듯 언급하는 것은 주식 글이 아니다.
     (실제 사고: 본문 479자짜리 커뮤니티 농담글이 '반도체'·'엔비디아'를 한 번씩
      언급했다는 이유로 true 판정을 받아 영상까지 제작됐다. 이런 글은 false다.)

   ★★글은 길고 시장 용어도 많은데 실제로는 대본이 안 나오는 경우가 있다 — **특정
     정치인의 결정이 사건의 핵심 원인인 글**이다. 이 채널은 정치인 비난·지지를 대본에서
     전부 걷어내야 하는데, 그런 사건은 정치 부분을 걷어내면 남는 사실관계가 거의 없다.
     (실제 사고: "레고랜드 사태 정리"글 — 본문 789자, 시장 용어 다수, 하지만 사건 전체가
     "강원도지사의 보증 철회 결정"이 핵심이라 정치 언급을 빼고 나니 5문장밖에 안 남아
     제작이 실패했다.) 아래에 해당하면 false로 판단해라:
     - 사건의 원인이 특정 정치인·정당의 결정 하나로 설명되는 글
     - "~사태 정리", "~몰랐던 사람들을 위한 설명" 같은 **몇 년 지난 과거 사건을 통째로
       요약**하는 글 (새 소재가 아니라 이미 다 알려진 이야기라 정보 가치도 낮다)
     이런 글은 시장 용어가 많아도, 댓글이 많아도 false다.

반드시 JSON만: {{"items": [{{"summary": "...", "useful": true}}, ...]}}  ({n}개, 입력 순서대로)

{blocks}
"""


def save_state(st):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def tg(method, **params):
    import urllib.parse
    import urllib.request

    data = urllib.parse.urlencode({k: (json.dumps(v, ensure_ascii=False)
                                       if isinstance(v, (dict, list)) else v)
                                   for k, v in params.items() if v is not None}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TG_TOKEN}/{method}",
                                data=data, timeout=60) as r:
        return json.load(r)


def send(text, buttons=None, message_id=None, chat_id=None):
    kb = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]
                              for row in buttons]} if buttons else None
    method = "editMessageText" if message_id else "sendMessage"
    r = tg(method, chat_id=tg_chat_id(chat_id), message_id=message_id, text=text,
           parse_mode="HTML", disable_web_page_preview="true", reply_markup=kb)
    return r.get("result") or {}


MIN_BODY = 200       # 본문이 이보다 짧으면 대본 재료가 안 나온다
# 2026-08-14에는 80으로 잡았지만(파리바게뜨 빵값 기사, 본문 47자+수치 3개짜리를 살리려고
# 낮게 잡음), 2026-08-31 실측으로 본문 79자·119자짜리가 useful=true를 받고도 실제
# 대본에서 5문장으로 무너지는 게 3일 연속 나왔다. 6~8문장 압축 포맷 기준으로는 80자가
# 너무 낮아서 200으로 올린다 — 성공한 가장 짧은 실제 사례(380자, QLD 소재)보다는
# 낮게, 실패한 가장 긴 사례(119자)보다는 확실히 높게 잡은 값.
MIN_SIGNAL = 3       # 주식 글이라고 인정할 최소 근거 점수

# 잡담을 막으려고 금지어(THIN_HINTS)를 늘리는 건 끝이 없다 — 커뮤니티 유행어는 매주 바뀌고,
# 2026-08-14 아침엔 금지어에 하나도 안 걸리는 "나 완전 바쁘거등? 햐 형들의 음란한 상상에…"가
# 본문 479자라는 이유로 통과해 영상까지 만들어졌다.
# 그래서 반대로 간다: "주식 얘기라는 적극적 근거"를 요구한다.
MARKET_TERMS = (
    "코스피", "코스닥", "나스닥", "s&p", "다우", "환율", "금리", "연준", "fomc",
    "실적", "매출", "영업이익", "순이익", "적자", "흑자", "배당", "공매도",
    "수급", "외국인", "기관", "시가총액", "시총", "주가", "상한가", "하한가",
    "거래량", "차트", "증권", "애널리스트", "목표주가", "리포트", "공시",
    "유상증자", "무상증자", "상장", "ipo", "인수", "합병",
    "반도체", "hbm", "d램", "이차전지", "바이오", "조선", "방산", "원자재", "유가",
    "삼성전자", "삼전", "하이닉스", "하닉", "테슬라", "엔비디아", "애플", "현대차",
    "etf", "선물", "옵션", "레버리지", "인버스", "채권", "국채", "펀드",
    "관세", "수출", "수입", "점유율", "가격 인상", "물가", "cpi", "실업률",
)
NUM_PAT = re.compile(r"\d[\d,.]*\s*(%|퍼센트|원|달러|엔|위안|억|조|만원|포인트|bp)")


def stock_signal(text):
    """주식 콘텐츠라는 근거 점수. 시장 용어 1개당 1점, 수치 표현 1개당 1점(수치는 최대 3점)."""
    t = (text or "").lower()
    terms = sum(1 for w in MARKET_TERMS if w in t)
    nums = min(len(NUM_PAT.findall(t)), 3)
    return terms + nums


def summarize_candidates(cands):
    """본문을 열어 요약을 붙이고, 대본이 안 나올 글은 useful=False로 표시한다.

    ★카테고리 필터만으로는 부족하다. 주갤러들이 잡담을 '국내주식'·'해외주식'에 올려서,
    장 시작 전 시간대에는 인기글 상위가 통째로 잡담인 경우가 있다(2026-08-14 08:00 실측:
    "이미지콘 진짜 개병신같네"가 댓글 136개로 후보에 올랐다). 제목·카테고리로는 못 거른다.
    """
    # ★뉴스 후보(fetch_news_candidates)는 선정 단계에서 이미 본문·댓글을 확인해뒀다
    # (_body_text/_comments). fmkorea 전용 셀렉터인 sc.fetch_posts로 다시 긁으면 빈 본문만
    # 나오므로, 이미 들고 있는 후보는 재수집하지 않고 그대로 쓴다.
    fmkorea_cands = [c for c in cands if not c.get("_body_text")]
    fmkorea_posts = sc.fetch_posts(fmkorea_cands, max_comment_pages=1) if fmkorea_cands else []
    posts_by_url = {c["url"]: p for c, p in zip(fmkorea_cands, fmkorea_posts)}
    for c in cands:
        if c.get("_body_text"):
            posts_by_url[c["url"]] = {"title": c["title"], "body_text": c["_body_text"],
                                      "comments": c.get("_comments") or []}
    posts = [posts_by_url[c["url"]] for c in cands]
    # 본문을 400자만 보여주면 잡담글의 도입부만 읽고 판단하게 된다 — 넉넉히 준다.
    blocks = "\n\n".join(f"[{i+1}] 제목: {p['title']}\n본문: {(p.get('body_text') or '(없음)')[:1000]}"
                         for i, p in enumerate(posts))
    items = []
    try:
        data = pipeline.POOL.post(
            f"{pipeline.TEXT_MODEL}:generateContent",
            {"contents": [{"parts": [{"text": SUMMARY_PROMPT.format(n=len(cands), blocks=blocks)}]}],
             "generationConfig": {"responseMimeType": "application/json"}})
        items = json.loads(data["candidates"][0]["content"]["parts"][0]["text"]).get("items", [])
    except Exception as e:
        log(f"  요약 실패(본문 길이로만 판단): {str(e)[:80]}")

    for i, (c, p) in enumerate(zip(cands, posts)):
        it = items[i] if i < len(items) and isinstance(items[i], dict) else {}
        body = (p.get("body_text") or "").replace("\n", " ").strip()
        c["summary"] = (it.get("summary") or "").strip() or \
            ((body[:45] + "…") if body else "(본문 없음 · 반응 위주)")
        sig = stock_signal(f"{c['title']} {body}")
        c["signal"] = sig
        c["body_len"] = len(body)

        if "useful" in it:
            useful, why = bool(it["useful"]), "대본 재료 없음"
        else:
            # 요약 호출이 실패한 경우. 예전엔 길이만 봤는데(len >= 80) 그러면 긴 잡담이
            # 그대로 통과한다 — 모델 판단이 없을수록 주식 근거를 더 강하게 요구한다.
            useful = len(body) >= MIN_BODY and sig >= MIN_SIGNAL
            why = "요약 실패 + 주식 근거 부족"
        # 모델이 true라고 해도 주식 근거가 하나도 없으면 잡담으로 본다.
        # 모델은 "댓글이 많고 말이 길면 쓸모 있다"고 착각하는 경향이 있다.
        if useful and sig < MIN_SIGNAL:
            useful, why = False, f"주식 내용 근거 없음(신호 {sig})"
        # ★2026-08-31: Gemini가 useful=true라고 답하면 무조건 믿고 그냥 통과시키고 있었다
        # (길이 체크는 <20자 뿐이라 사실상 무의미). 실제로 본문 79자·119자짜리가 여기를
        # 통과해 후보로 올라갔고, 6~8문장 압축 포맷은 재료가 얇으면 5문장 아래로 떨어져서
        # 사용자가 선택해도 제작이 실패했다(최근 3일 연속). 모델 판단과 무관하게 최소
        # 분량을 항상 요구한다 — 성공한 가장 짧은 실제 사례가 380자였으므로 여유를 두고 잡는다.
        if useful and len(body) < MIN_BODY:
            useful, why = False, f"본문이 너무 짧음({len(body)}자, 대본 재료 부족)"
        c["useful"] = useful
        c["drop_why"] = None if useful else why
    return cands


def esc(s):
    """텔레그램 parse_mode=HTML로 보낼 텍스트에서 <b>/<i>/<a> 같은 우리 태그는 살리고
    사용자 생성 텍스트(글 제목·요약 등)만 이스케이프한다.

    2026-08-15 원인: 펨코 글 제목이 "<실적> 더본코리아"처럼 꺾쇠를 그냥 쓰는 경우가 흔한데,
    이걸 이스케이프 없이 HTML 모드 메시지에 넣으면 텔레그램이 <실적>을 알 수 없는 태그로
    보고 400 Bad Request("Unsupported start tag")를 낸다. push()가 이 예외로 죽어서
    후보가 아예 전송되지 않았다(모닝 배치 전량 실패).
    """
    return html.escape(str(s or ""), quote=True)


def build_message(cands, selected):
    lines = ["📈 <b>상따도감 소재 후보</b>", "",
             "만들 소재를 <b>모두</b> 눌러 선택한 뒤 ▶️ 제작 시작을 누르세요."]
    for i, c in enumerate(cands):
        mark = "✅" if i in selected else "▫️"
        lines.append(f"\n{mark} <b>{i + 1}. {esc(c['title'])}</b>  [{esc(c.get('cat', ''))}]")
        if c.get("summary"):
            lines.append(f"    <i>{esc(c['summary'])}</i>")
        lines.append(f"    <a href=\"{esc(c['url'])}\">🔗 원문 보기</a>  ·  "
                     f"댓글 {c.get('comments', 0)} · 추천 {c.get('votes', 0)}")
    if selected:
        lines.append(f"\n\n선택됨: <b>{len(selected)}개</b>")

    row = [("✅" if i in selected else str(i + 1), f"s:{i}") for i in range(len(cands))]
    buttons = [row[i:i + 5] for i in range(0, len(row), 5)]
    buttons.append([("▶️ 제작 시작", "sgo")])
    buttons.append([("🔄 다시 뽑기", "sagain"), ("❌ 이번 타임 쉬기", "sskip")])
    return "\n".join(lines), buttons


# 2026-08-17: 8개로는 useful 필터(+MIN_SIGNAL 안전망) 통과 후 4개를 못 채우는 날이 있었다
# (실측: 8개 중 1개만 통과). 잡담 비중이 높은 시간대를 버텨내려면 검사 대상 자체를 넓혀야 한다.
POOL_SIZE = 20       # 후보로 쓸 만한 게 몇 개 걸러질지 모르니 넉넉히 뽑아 검사한다
POOL_PAGES = 10      # 인기 탭 스캔 페이지 수(기존 기본값 6 → 더 깊이까지 훑는다)


def push(n=4, edit_message_id=None):
    """후보를 뽑아 전송한다. edit_message_id를 주면 새 메시지 대신 그 메시지를 갈아끼운다."""
    st = load_state()
    if not tg_chat_id():
        raise RuntimeError("chat_id가 없습니다. stock_work/state.json 을 확인하세요.")
    log("주식 소재 후보 선정 중...")
    pool = pick(top=POOL_SIZE, by="comments", min_comments=30, pages=POOL_PAGES)
    if not pool:
        log("  커뮤니티 후보가 아예 없음 — 뉴스로 바로 보충 시도")
        cands, dropped = fetch_news_candidates(top=n), []
    else:
        log(f"후보 {len(pool)}개 내용 확인 중 (잡담글 걸러내는 중)...")
        pool = summarize_candidates(pool)
        cands = [c for c in pool if c.get("useful")][:n]
        dropped = [c for c in pool if not c.get("useful")]
        for c in dropped:
            log(f"  제외({c.get('drop_why') or '대본 재료 없음'}, 본문 {c.get('body_len', 0)}자): "
                f"{c['title'][:36]}")

    if 0 < len(cands) < n:
        # 댓글 30개 이상만 봤는데도 모자라면, 문턱을 낮춰 더 아래쪽 글까지 마저 검사한다.
        # 잡담 필터(useful/MIN_SIGNAL)는 그대로 적용되므로 여기서 기준을 낮추는 건
        # "더 넓게 찾아본다"이지 "허들을 낮춘다"가 아니다 — 품질 기준은 안 건드린다.
        log(f"  후보 {len(cands)}/{n}개뿐 — 댓글 15개 이상까지 범위를 넓혀 재탐색")
        used_urls = {c["url"] for c in pool}
        # ★top을 그대로 두면 min_comments만 낮춰도 순위 상위 POOL_SIZE개는 똑같아서
        # (댓글 수 내림차순이라 1차와 동일한 글만 다시 나옴) 새 글이 하나도 안 걸린다.
        # 순위를 더 깊이 내려가야 하므로 top을 2배로 넓혀서 요청한다.
        more = pick(top=POOL_SIZE * 2, by="comments", min_comments=15,
                    pages=POOL_PAGES, verbose=False)
        more = [c for c in more if c["url"] not in used_urls][:POOL_SIZE]
        if more:
            more = summarize_candidates(more)
            extra = [c for c in more if c.get("useful")]
            for c in more:
                if not c.get("useful"):
                    log(f"  제외({c.get('drop_why') or '대본 재료 없음'}, 본문 {c.get('body_len', 0)}자): "
                        f"{c['title'][:36]}")
            cands += extra
            cands = cands[:n]
            dropped += [c for c in more if not c.get("useful")]

    if len(cands) < n:
        # ★커뮤니티만으로 못 채웠으면 마지막으로 뉴스 랭킹에서 보충한다(2026-08-31,
        # 사용자 지시: "커뮤니티 글이 없으면 속보기사나 정보성 주제를 보내도록해").
        # 위에서 이미 커뮤니티 쪽은 문턱을 낮춰가며 다 뒤져본 뒤라 진짜로 부족할 때만 온다.
        log(f"  커뮤니티만으로 {len(cands)}/{n}개 — 뉴스에서 보충 시도")
        used_urls = {c["url"] for c in pool} | {c["url"] for c in cands}
        news = fetch_news_candidates(top=n - len(cands))
        news = [c for c in news if c["url"] not in used_urls]
        if news:
            cands += news
            log(f"  뉴스 {len(news)}개로 보충 완료 ({len(cands)}/{n})")

    if len(cands) < n:
        log(f"  ⚠ 최종 {len(cands)}/{n}개만 확보됨 — 조건에 맞는 소재가 그만큼뿐이었음")

    if not cands:
        send("⚠️ 지금 인기글이 전부 잡담이고 뉴스에서도 소재를 못 찾았어요.\n"
             "🔄 다시 뽑기를 누르거나 다음 타임을 기다려주세요.",
             [[("🔄 다시 뽑기", "sagain")]], message_id=edit_message_id)
        return
    text, buttons = build_message(cands, [])
    if len(cands) < n:
        # 허들을 낮춰서 억지로 채운 게 아니라 진짜로 그만큼뿐이었다는 걸 알 수 있게 표시.
        text += f"\n\n<i>⚠️ 오늘은 조건에 맞는 소재가 {len(cands)}개뿐이었어요(목표 {n}개).</i>"
    msg = send(text, buttons, message_id=edit_message_id)
    st.update({"candidates": cands, "selected": [],
               "message_id": msg.get("message_id") or edit_message_id,
               "pending": st.get("pending", [])})
    save_state(st)
    log(f"후보 {len(cands)}개 전송 완료 (잡담 {len(dropped)}개 제외)")


def produce(picked):
    st = load_state()
    pending = st.get("pending", [])
    for i, c in enumerate(picked, 1):
        send(f"🎬 <b>{esc(c['title'])}</b>\n\n제작 중... ({i}/{len(picked)}, 약 7분 소요)")
        try:
            result = run_one(c)
        except Exception as e:
            log(f"  실패: {str(e)[:200]}")
            send(f"❌ 제작 실패: {esc(c['title'])}\n{esc(str(e)[:200])}")
            continue
        add_history(c["url"], c["title"])
        plan = result["plan"]
        yt_title, _tags = build_title(plan)
        qa = "✅ QA 통과" if result["qa_ok"] else f"⚠️ QA 실패: {esc(result['qa_reason'][:60])}"
        tg_send_video(result["mp4"], f"{esc(yt_title)}\n{qa}")
        # ★주식은 팩트가 생명이라 자동 업로드하지 않는다. 대본을 보고 사람이 승인한다.
        script = "\n".join(f"{j+1}. {s['text']}" for j, s in enumerate(plan["sentences"]))
        pending.append({"mp4": result["mp4"], "url": c["url"],
                        "plan": {"yt_title": plan.get("yt_title"),
                                  "hashtags": plan.get("hashtags"),
                                  "headline_top": plan.get("headline_top"),
                                  "headline_bottom": plan.get("headline_bottom"),
                                  "sentences": [{"text": s["text"]} for s in plan["sentences"]]}})
        # <code> 블록 안도 HTML 모드에서 파싱되므로 대본 문장에 <, & 가 있으면 역시 400이 난다.
        send(f"📝 <b>대본 검수</b>\n\n제목: <b>{esc(yt_title)}</b>\n\n<code>{esc(script[:3000])}</code>\n\n"
             f"원문: {esc(c['url'])}\n수치가 원문과 맞는지 확인 후 업로드하세요.",
             [[("⬆️ 업로드(공개)", f"sup:{len(pending)-1}"),
               ("🗑 폐기", f"sdel:{len(pending)-1}")]])
    st["pending"] = pending
    save_state(st)


def handle(cb):
    data = cb.get("data", "")
    st = load_state()
    cands = st.get("candidates", [])
    selected = set(st.get("selected", []))
    msg_id = st.get("message_id")

    if data.startswith("s:"):
        i = int(data[2:])
        selected.symmetric_difference_update({i})
        st["selected"] = sorted(selected)
        save_state(st)
        text, buttons = build_message(cands, selected)
        send(text, buttons, message_id=msg_id)
        return False

    if data == "sagain":
        # 후보를 다시 뽑는 데 1분 넘게 걸린다. 그동안 아무 반응이 없으면 고장난 줄 알고
        # 버튼을 계속 누르게 되므로(실제로 그랬다), 먼저 진행 상태로 갈아끼운다.
        send("🔄 후보를 다시 뽑는 중입니다... (1분 정도 걸려요)", message_id=msg_id)
        push(edit_message_id=msg_id)
        return False

    if data == "sskip":
        send("이번 타임은 쉽니다.", message_id=msg_id)
        return True

    if data == "sgo":
        if not selected:
            text, buttons = build_message(cands, selected)
            send("먼저 소재를 선택해주세요.\n\n" + text, buttons, message_id=msg_id)
            return False
        picked = [cands[i] for i in sorted(selected)]
        names = "\n".join(f"  • {esc(c['title'])}" for c in picked)
        send(f"▶️ <b>제작을 시작합니다</b> ({len(picked)}건)\n\n{names}", message_id=msg_id)
        produce(picked)
        return False        # 업로드 승인을 기다려야 하므로 종료하지 않는다

    if data.startswith(("sup:", "sdel:")):
        i = int(data.split(":")[1])
        pend = st.get("pending", [])
        if i >= len(pend) or not pend[i]:
            send("이미 처리된 항목입니다.")
            return False
        item = pend[i]
        if data.startswith("sdel:"):
            pend[i] = None
            st["pending"] = pend
            save_state(st)
            send(f"🗑 폐기했습니다: {esc(item['title'])}")
            return False
        try:
            url = upload({"mp4": item["mp4"], "plan": item["plan"],
                          "post": {"url": item["url"]}}, privacy="public")
            send(f"⬆️ 업로드 완료(전체공개)\n{url}")
        except Exception as e:
            send(f"❌ 업로드 실패: {esc(str(e)[:200])}")
        pend[i] = None
        st["pending"] = pend
        save_state(st)
        return False

    return False


# 08:00 세션이 15:00까지, 16:00 세션이 23:00까지 살아있게 잡았다. 이보다 길게 잡으면
# 다음 타임 프로세스와 동시에 같은 봇을 롱폴링하게 돼서 서로 버튼 입력을 먹는다.
SERVE_TIMEOUT = 25200      # 7시간


def serve(timeout=SERVE_TIMEOUT):
    import time

    started, offset = time.time(), None
    log("텔레그램 버튼 대기 중...")
    while time.time() - started < timeout:
        try:
            r = tg("getUpdates", offset=offset, timeout=30, allowed_updates=["callback_query"])
        except Exception as e:
            log(f"  폴링 오류(재시도): {str(e)[:80]}")
            time.sleep(5)
            continue
        for up in r.get("result", []):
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
                    return
            except Exception as e:
                log(f"  처리 오류: {str(e)[:200]}")
                send(f"⚠️ 오류: {esc(str(e)[:200])}")
    log("대기 시간 초과 — 종료")


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="후보만 보여준다")
    ap.add_argument("--make", action="store_true", help="1등 후보로 영상 제작 (업로드 안 함)")
    ap.add_argument("--url", help="특정 글 URL로 제작")
    ap.add_argument("--title", default="(수동 지정)")
    ap.add_argument("--by", choices=["comments", "votes"], default="comments")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--min-comments", type=int, default=30)
    ap.add_argument("--upload", metavar="PRIVACY", nargs="?", const="private",
                    help="제작 후 업로드 (기본 private)")
    ap.add_argument("--run", action="store_true", help="후보 전송 후 버튼 대기 (스케줄러용)")
    ap.add_argument("--push", action="store_true", help="후보만 전송")
    ap.add_argument("--serve", action="store_true", help="버튼 대기만")
    ap.add_argument("--timeout", type=int, default=SERVE_TIMEOUT)
    a = ap.parse_args()

    if a.push or a.run:
        push()
        if not a.run:
            return 0
    if a.run or a.serve:
        serve(a.timeout)
        return 0

    if a.url:
        srl = re.search(r"document_srl=(\d+)", a.url)
        item = {"source": "stock", "url": a.url, "title": a.title,
                "srl": srl.group(1) if srl else "", "comments": 0, "votes": 0, "cat": ""}
    else:
        cands = pick(a.top, a.by, a.min_comments)
        if not cands:
            log("후보 없음")
            return 1
        for i, c in enumerate(cands):
            print(f"  {i+1}. 댓{c['comments']:>4} 추{c['votes']:>4} ({c['cat']}) {c['title'][:46]}")
            print(f"      {c['url']}")
        if a.list or not (a.make or a.upload):
            return 0
        item = cands[0]

    result = run_one(item)
    log(f"✅ 완료: {result['mp4']}")
    add_history(item["url"], item["title"])

    if a.upload:
        if not result["qa_ok"]:
            log("QA 실패 → 업로드 건너뜀")
            return 1
        log(f"유튜브 업로드 중 ({a.upload})...")
        log(f"✅ 업로드: {upload(result, a.upload)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
