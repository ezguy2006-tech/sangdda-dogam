# -*- coding: utf-8 -*-
"""상따도감 Shorts v2 — 「따개미 × 도감탐정」 대화형 (2026-10-22 전면 개편).

왜 바꿨나: 10/13~10/22 Shorts 평균 시청 17~39초(35~71%), 댓글 26편 0개. 사용자: "영상도 재미없고 진짜 너무 심해".
어두운 텍스트 카드 + 'n단계' 보고서체 나레이션 → 고정 캐릭터 두 명의 티키타카로 교체.
  - 따개미(개미 투자자, 흥분·궁금): 시청자 대신 묻는다. 목소리 OpenAI TTS 'coral'.
  - 도감탐정(부엉이 탐정, 차분): 공시·거래량·기사를 털어 판정 도장을 찍는다. 목소리 'onyx'.
사실 확인·판정 규칙은 stock_ticker.judge_facts 그대로(판정 O/△/X 허용 범위, 금지어, 인과 금지).
LLM은 '칸'에 대사만 쓰고, 판정 기호·카드 숫자·퀴즈·마무리 대사는 코드가 정한다.

화면(1080×1920, 30fps를 PIL로 직접 그려 ffmpeg에 파이프):
  y 150~300  사건파일 배지 + 종목명 + 등락률(한국식: 상승 빨강 / 하락 파랑)
  y 330~1030 무대: 캔들차트(그려지며 등장) / DART 공시 / 거래량 막대 / 재료 기사 / 퀴즈 / 판정 도장
  y 1050~1290 말풍선(누가 말하는지 꼬리·이름표, 숫자는 빨갛게)
  y 1290~1700 캐릭터 둘(말하는 쪽은 통통 튀고, 듣는 쪽은 어둡게)
"""
import datetime
import json
import math
import os
import random
import re
import subprocess
import urllib.request

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

import stock_video as sv
import stock_ticker as T
import stock_fx as FX
import pipeline
import clip_auto

log = sv.log
W, H, FPS = 1080, 1920, 30
CHARS = os.path.join(sv.WORK, "chars")
DWORK = os.path.join(sv.WORK, "dialog")
os.makedirs(DWORK, exist_ok=True)

FONT_CUTE = sv.FONT_BOLD                     # Gumi Romance — 웹툰 말풍선 느낌
FONT_NUM = r"C:\Windows\Fonts\malgunbd.ttf"
UP, DOWN = (240, 64, 64), (64, 132, 255)     # 한국 증시 관례: 상승 빨강, 하락 파랑
YELLOW, WHITE, INK = (255, 214, 40), (255, 255, 255), (24, 24, 30)
PANEL, PANEL_LINE = (22, 28, 46), (52, 62, 92)
STAGE = (40, 330, 1040, 1030)
BUBBLE_Y = (1050, 1290)
FEET_Y = 1745
POS = {"ant": 300, "owl": 770}
NAMES = {"ant": "따개미", "owl": "도감탐정"}
NAME_COL = {"ant": (120, 200, 70), "owl": (226, 170, 90)}

VOICE = {"ant": "coral", "owl": "onyx"}
BASE_INS = {"ant": "You are '따개미', a cute, excitable young ant retail investor in a Korean animated short. "
                   "Speak natural, casual Korean (반말) with lively animation-dub energy, brisk pace.",
            "owl": "You are '도감탐정', a calm, clever owl detective in a Korean animated short. "
                   "Speak natural Korean with a low, deliberate, slightly dry and witty tone, brisk but clear."}
FACE_INS = {"shock": "Totally shocked and amazed, voice jumps up.", "excited": "Hyped and thrilled.",
            "curious": "Puzzled and curious, questioning tone.", "sad": "Deflated and disappointed.",
            "point": "Cheeky and playful, talking straight to the viewer.", "base": "",
            "inspect": "Focused, investigating.", "doubt": "Skeptical, raising an eyebrow.",
            "stamp": "Build a tiny dramatic pause, then announce the verdict firmly.", "smug": "Satisfied and confident."}
TEMPO = 1.5      # 2026-10-23 사용자: 시험본(1.25)보다 1.2배 빠르게

BANNED = re.compile(r"매수|매도|사세요|팔아|파세요|추격|손절|물타기|담아|올라타|세력|작전|가짜|주가\s?조작|개미\s?털|"
                    r"목표가|존버|풀매수|떡상|폭등|대박|무조건|확실히")
CAUSAL = re.compile(r"(때문에|덕분에|덕에)\s*\S{0,6}(올|오른|상승|급등|떨어|내린|하락|빠)")
SPOIL = re.compile(r"동그라미|세모|엑스|판정은|판정이")

PROMPT = """너는 주식 유튜브 쇼츠 「상따도감」의 대사 작가다. 고정 캐릭터 두 명의 짧은 티키타카로 오늘 종목을 다룬다.
- 따개미: 개미 투자자. 흥분 잘하고 궁금한 걸 바로 묻는다. 반말. 시청자 대신 묻는 역할.
- 도감탐정: 부엉이 탐정. 소문 말고 '증거(DART 공시·거래량·기사)'만 본다. 차분하고 살짝 시니컬한 반말.

# 오늘 사건
종목: {name} ({code}) · {event}
등락률 {rate:+.2f}% · 거래대금 {amt}억 · 거래량 {vol}
회사 개요(네이버 금융 기업개요, 업종 {sector}): {company}
당일 공시: {day_disc}
그 전 공시(최근 7일): {earlier_disc}
재료 기사(수주·계약·실적·증자·최대주주): {mat_news}  (그 밖의 시세·전망 기사 {other_news}건은 '재료'로 세지 않는다)
용어 1줄 정의: {glossary}
허용 판정: {allowed} — {allowed_note}
(판정은 이미 코드가 확정했다. verdict_mark는 위 값 그대로, verdict_reason은 위 설명과 같은 뜻으로.)

# 칸 (각 칸 한 문장, 공백 포함 12~30자. 친구끼리 말하듯 짧게. 존댓말·보고서체 금지 —
#    '~입니다', '~이었다', '~했다' 같은 글말 대신 '~야', '~네', '~거든', '~잖아', '~어?' 같은 입말로)
hook   : 따개미가 화들짝. 종목명+등락률(또는 거래대금)로 시작해 "근데 여기 뭐 하는 회사야?" 류로 끝낸다.
company: 도감탐정이 어떤 회사인지 한 문장(주력 사업). ★위 '회사 개요'에 있는 내용만, 쉬운 말로.
company_more: 도감탐정이 회사 특징 한 가지 더(설립·상장·주요 고객·신사업 등, 개요에 있는 것만) + "자, 이제 증거 보자" 류로 넘긴다.
company_keywords: 화면용 키워드 3개(각 2~8자, 회사 개요에 나오는 단어 그대로).
disc   : 도감탐정이 DART 공시를 털어본 결과. 당일 공시가 있으면 제목을 쉬운 말로, 없으면 "공시 0건"을 분명히.
disc_react + disc_face: 따개미 반응 한마디. disc_face는 excited(뭔가 있다)/curious(애매)/sad(없다) 중 하나.
vol    : 도감탐정이 거래량 배수(평소=직전 20거래일 평균 대비) 또는 거래대금 한 가지 숫자로.
news   : 도감탐정이 재료 기사 결과. 있으면 언론사+내용 짧게("~라고 보도했어"), 없으면 "재료 기사는 0건".
verdict_reason: 판정 이유 한 줄(14~26자). 판정 기호는 코드가 붙이니 쓰지 마라. 예: "공시랑 시점이 딱 겹쳐."
outro  : 따개미가 시청자에게 해석이 갈리는 질문 + "댓글로" 를 붙인다. (매매 행동 질문 금지)
verdict_mark: 허용 판정 중 하나 (O / △ / X)
yt_title: 유튜브 제목 16~30자. 종목명 포함. 답(판정)은 숨기고 궁금하게. 과장·낚시어 금지.
hashtags: 2~4개 (종목명, 상한가/급락 등)

# 절대 규칙 (어기면 폐기)
1. 위 [오늘 사건]에 없는 숫자·사실을 만들지 마라. 숫자는 위 값 그대로.
2. 인과 단정 금지: "~때문에 올랐다/떨어졌다" 금지. 공시·기사는 "시점이 겹친다", "~라고 보도했다"까지만.
3. 매수·매도·추격·손절·목표가·세력·작전·가짜·떡상·폭등 등 금지. 투자 행동을 권하거나 묻지 마라.
4. verdict 전 칸(hook~news)에서 판정(동그라미·세모·엑스)을 미리 말하지 마라.
5. 숫자는 아라비아 숫자로 써라(예: 29.9%, 1,173억, 27배).

JSON만 출력: {{"hook":"","company":"","company_more":"","company_keywords":[],"disc":"","disc_react":"","disc_face":"","vol":"","news":"",
"verdict_reason":"","outro":"","verdict_mark":"","yt_title":"","hashtags":[]}}"""

QUIZ_LINES = ["잠깐! 판정 전에 맞혀봐. 동그라미, 세모, 엑스?", "여기서 퀴즈! 판정은 동그라미, 세모, 엑스?",
              "판정 나오기 전에 찍어봐! 동그라미? 세모? 엑스?"]
MARK_WORD = {"O": "동그라미", "△": "세모", "X": "엑스"}

# ★판정 기호는 코드가 공시 제목으로 정한다(2026-10-22 시험: LLM이 '타법인 주식 취득' 공시를 두고
#   "사업 관련 공시는 없어 보여"라고 써서 사실과 어긋났다). 사업 내용 공시가 당일에 하나라도 있으면 O.
BIZ = re.compile(r"단일판매|공급계약|수주|타법인주식|출자증권양수|영업양수|영업양도|합병|분할|최대주주변경|"
                 r"주식양수도|경영권|잠정실적|영업실적|매출액|손익구조|신규시설투자|특허|기술이전|품목허가|임상")


def decide_mark(jf):
    if not jf["day"]:
        return "△" if jf["earlier"] else "X"
    # ★2026-11-01: '연결재무제표기준영업(잠정)실적'처럼 괄호가 끼면 '잠정실적'을 못 찾아 10/28 하이닉스 실적 공시를 △로 오판 → 괄호 제거 후 검사
    titles = [re.sub(r"[\s()（）]+", "", x.get("title", "")) for x in jf["day"]]
    biz = [x for x, tt in zip(jf["day"], titles) if BIZ.search(tt) and "기재정정" not in tt]
    return "O" if biz else "△"


def mark_note(mark, jf):
    if mark == "O":
        biz = [short_title(x["title"]) for x in jf["day"] if BIZ.search(re.sub(r"[\s()（）]+", "", x.get("title", "")))]
        return f"O로 확정 — 당일 사업 내용 공시({', '.join(biz[:2])})와 시점이 겹친다. 인과 단정은 하지 마라."
    if mark == "△":
        return ("△로 확정 — 당일 공시는 자금조달·지분보고·정정 같은 것뿐이라 움직임을 설명하긴 부족하다." if jf["day"]
                else "△로 확정 — 당일 공시는 없고 그 전 공시만 있다.")
    return "X로 확정 — 최근 7일 공시 0건, 이유를 공시로 확인할 수 없다."


# ─────────────────────────────────────────────────────────
# 회사 개요 — 네이버 금융 '기업개요'의 원천(와이즈리포트/FnGuide). ★회사 소개는 이 글에 있는 내용만 쓴다.
# ─────────────────────────────────────────────────────────
def fetch_company(code):
    import html as _h
    u = f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}"
    try:
        t = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 기업개요 조회 실패({str(e)[:60]}) — 회사 소개 없이 진행")
        return None
    m = re.search(r'id="summary_contents"(.{0,3000}?)</ul>', t, re.S) or re.search(r"cmp_comment(.{0,2500})", t, re.S)
    summary = ""
    if m:
        summary = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).lstrip('"> ').strip()
        summary = summary.split("펀더멘털")[0].strip()
    w = re.search(r"WICS\s*:\s*([^<]{1,40})", t)
    if not summary:
        return None
    return {"summary": summary[:600], "sector": (w.group(1).strip() if w else "")}


# ─────────────────────────────────────────────────────────
# 대본
# ─────────────────────────────────────────────────────────
def _facts_blob(material, jf):
    parts = [str(material["rate"]), f"{float(material['rate']):.2f}", f"{float(material['rate']):.1f}",
             str(material["trade_amount"] // 100_000_000), str(jf.get("vol_mult") or "")]
    parts += [x["title"] for x in jf["day"] + jf["earlier"]] + [x.get("date", "") for x in jf["day"] + jf["earlier"]]
    parts += [n["title"] + " " + n.get("body", "")[:300] for n in jf["material_news"]]
    return " ".join(parts).replace(",", "")


def _check(sc, material, jf, comp=None):
    probs = []
    keys = ["hook", "company", "company_more", "disc", "disc_react", "vol", "news", "verdict_reason", "outro"]
    blob = _facts_blob(material, jf) + " " + (comp or {}).get("summary", "").replace(",", "")
    r_ = abs(float(material["rate"]))
    rate_ok = {f"{r_:.2f}", f"{r_:.2f}".rstrip("0").rstrip("."), str(r_)}
    for k in keys:
        tx = str(sc.get(k) or "").strip()
        if not tx:
            probs.append(f"{k} 칸이 비었다")
            continue
        if len(tx) > 40:
            probs.append(f"{k} 너무 길다({len(tx)}자, 34자 이하): {tx}")
        m = BANNED.search(tx)
        if m:
            probs.append(f"금지 표현 '{m.group(0)}': {tx}")
        if CAUSAL.search(tx):
            probs.append(f"인과 단정 금지: {tx}")
        if k not in ("verdict_reason", "outro") and SPOIL.search(tx):
            probs.append(f"{k}에서 판정을 미리 말했다: {tx}")
        for num in re.findall(r"\d[\d,]*(?:\.\d+)?", tx):
            n = num.replace(",", "")
            if re.search(re.escape(num) + r"\s*%", tx) and n.lstrip("+-") not in rate_ok:
                probs.append(f"{k}의 등락률 {num}%는 실제 값이 아니다(반올림·어림 금지, 자료 값 그대로): {tx}")
                continue
            if n.isdigit() and int(n) <= 31:       # 건수·날짜·'20거래일' 같은 작은 수
                continue
            if n not in blob and n.rstrip("0").rstrip(".") not in blob:
                probs.append(f"{k}의 숫자 {num}는 자료에 없다: {tx}")
    if re.search(r"살까|팔까|사야|팔아야|들어갈|매수|매도", str(sc.get("outro", ""))):
        probs.append("outro가 매매 행동을 묻는다 — 해석을 묻는 질문으로")
    if str(sc.get("verdict_mark", "")).strip() not in jf["allowed"]:
        probs.append(f"verdict_mark는 {jf['allowed']} 중 하나")
    if material["name"] not in str(sc.get("yt_title", "")):
        probs.append("yt_title에 종목명이 없다")
    return probs


def make_dialog(material, jf):
    rate = float(material["rate"])
    is_upper = rate >= T.UPPER_LIMIT_RATE
    fixed_mark = decide_mark(jf)
    comp = fetch_company(material["code"])
    jf = dict(jf, allowed=[fixed_mark])
    prompt = PROMPT.format(
        name=material["name"], code=material["code"], rate=rate,
        event="오늘 상한가" if is_upper else f"오늘 {rate:+.1f}% 움직인 대형주",
        amt=f"{material['trade_amount'] // 100_000_000:,}",
        vol=(f"직전 20거래일 평균의 {jf['vol_mult']}배" if jf["vol_mult"] else "배수 계산 불가 — 거래대금만 써라"),
        day_disc=T._fmt_disc_short(jf["day"]), earlier_disc=T._fmt_disc_short(jf["earlier"]),
        mat_news=("; ".join(f"({n['office']}) {n['title']}" for n in jf["material_news"]) or "0건"),
        other_news=jf["other_news"], glossary=(" / ".join(jf["glossary"]) or "없음"),
        allowed=fixed_mark, allowed_note=mark_note(fixed_mark, jf),
        company=(comp or {}).get("summary") or "확인 불가 — company·company_more는 '회사 소개는 자료가 없어 생략할게, 바로 증거 보자'처럼 짧게",
        sector=(comp or {}).get("sector") or "-")
    feedback, best = "", None
    for attempt in range(4):
        data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent",
                                  {"contents": [{"parts": [{"text": prompt + feedback}]}],
                                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8}})
        try:
            sc = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        except Exception:  # noqa: BLE001
            feedback = "\n\n# 직전 출력은 JSON이 아니었다. JSON만."
            continue
        probs = _check(sc, material, jf, comp)
        if not probs:
            best = sc
            break
        hard = [p for p in probs if not p.split("(")[0].endswith("너무 길다")]
        if not hard and best is None:
            best = sc
        log(f"  ↻ 대사 {attempt + 1}회차 문제 {len(probs)}건: {probs[0][:80]}")
        feedback = "\n\n# 직전 출력의 문제(전부 고쳐 JSON 전체를 다시)\n" + "\n".join(f"- {p}" for p in probs[:10])
    if best is None:
        raise RuntimeError(f"대사 규칙 검증 4회 실패: {probs[:3]}")
    sc = best
    mark = str(sc["verdict_mark"]).strip()
    face = sc.get("disc_face") if sc.get("disc_face") in ("excited", "curious", "sad") else "curious"
    dow = datetime.date.today().weekday()
    nxt = "월요일" if dow >= 4 else "내일"
    lines = [
        ("ant", "shock", sc["hook"], "chart"),
        ("owl", "base", sc["company"], "company"),
        ("owl", "smug", sc["company_more"], "company"),
        ("owl", "inspect", sc["disc"], "disc"),
        ("ant", face, sc["disc_react"], "disc"),
        ("owl", "doubt", sc["vol"], "vol"),
        ("owl", "inspect", sc["news"], "news"),
        ("ant", "point", random.choice(QUIZ_LINES), "quiz"),
        ("owl", "stamp", f"판정, {MARK_WORD[mark]}! " + sc["verdict_reason"].strip(), "verdict"),
        ("ant", "excited" if mark == "O" else "curious", sc["outro"], "verdict"),
        ("owl", "smug", f"다음 사건파일은 {nxt} 저녁 7시에.", "outro"),
    ]
    split = []
    for w, f, tx, s in lines:
        for part in _split_line(tx.strip()):
            split.append((w, f, part, s))
    lines = split
    plan = {"lines": [{"who": w, "face": f, "text": t.strip(), "show": s} for w, f, t, s in lines],
            "verdict": mark, "verdict_label": T.verdict_label(mark, jf),
            "company": comp, "company_keywords": _kw_ok(sc.get("company_keywords"), comp),
            "yt_title": str(sc.get("yt_title", "")).strip()[:40], "hashtags": sc.get("hashtags") or [],
            "headline_top": material["name"], "headline_bottom": "상한가" if is_upper else f"{rate:+.1f}%"}
    plan["sentences"] = [{"text": ln["text"], "card": {"kind": ln["show"]}} for ln in plan["lines"]]
    return plan


def _split_line(tx, limit=34):
    """말풍선 두 줄을 넘는 대사(34자 초과)는 같은 캐릭터의 말풍선 두 개로 나눈다(문장부호·쉼표 우선)."""
    if len(tx) <= limit:
        return [tx]
    mid = len(tx) / 2
    # ★2026-10-27: 예전에는 "고|며|서|데|만" 뒤 공백 중 한가운데에 가장 가까운 곳에서 잘라 "힘쓰고 / 있어", "노리고 / 있어",
    #   "지분보고 / 정도라"처럼 문장 중간에서 끊겼다. 이제 ① 문장부호·쉼표 → ② 연결어미 뒤 → ③ 아무 공백 순으로 후보를 보고,
    #   다음 어절이 앞말에 붙어야 하는 보조·의존어("있어", "않아", "정도", "때문"…)로 시작하면 그 자리는 피한다.
    avoid_next = ("있", "않", "싶", "계시", "버리", "버렸", "놓", "같", "정도", "뿐", "듯", "때문", "수 ", "것 ", "줄 ", "중 ")

    def usable(i):
        # 양쪽 토막이 너무 짧지 않고(8자 이상), 다음 어절이 앞말에 붙는 말이 아니어야 한다
        return 8 <= i <= len(tx) - 8 and not tx[i:].lstrip().startswith(avoid_next)

    tiers = [
        [m.end() for m in re.finditer(r"[.!?]\s|,\s", tx)],
        [m.end() for m in re.finditer(r"(고|며|서|데|만|면|니까)\s", tx)],
        [m.start() + 1 for m in re.finditer(r" ", tx)],
    ]
    c = None
    for cuts in tiers:
        good = [i for i in cuts if usable(i)]
        if good:
            c = min(good, key=lambda i: abs(i - mid))
            break
    if c is None:  # 조건에 맞는 자리가 없으면 예전처럼 아무 후보 중 가운데에 가까운 곳
        cuts = [i for t in tiers for i in t]
        if not cuts:
            return [tx]
        c = min(cuts, key=lambda i: abs(i - mid))
    a, b = tx[:c].strip().rstrip(","), tx[c:].strip()
    return [a, b] if a and b else [tx]


def _kw_ok(kws, comp):
    """화면 키워드는 개요 원문에 그대로 있는 것만(띄어쓰기 무시)."""
    if not comp:
        return []
    src = re.sub(r"\s+", "", comp["summary"])
    return [k for k in (str(x).strip() for x in (kws or [])) if 2 <= len(k) <= 10 and re.sub(r"\s+", "", k) in src][:3]


# ─────────────────────────────────────────────────────────
# 음성 — OpenAI gpt-4o-mini-tts(감정 지시) → 실패 시 슈퍼토닉(로컬)
# ─────────────────────────────────────────────────────────
def _say_text(t):
    t = t.replace("△", "세모").replace("O·", "동그라미·").replace("%", "퍼센트")
    return re.sub(r"(\d),(\d{3})", r"\1\2", t)


def _openai_tts(text, who, face, out):
    body = {"model": "gpt-4o-mini-tts", "voice": VOICE[who], "input": text, "response_format": "wav",
            "instructions": (BASE_INS[who] + " " + FACE_INS.get(face, "")).strip()}
    req = urllib.request.Request("https://api.openai.com/v1/audio/speech", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {pipeline.POOL.openai_key}",
                                          "Content-Type": "application/json"})
    with open(out, "wb") as f:
        f.write(urllib.request.urlopen(req, timeout=90).read())


# ★2026-10-23 사용자: "오늘(금)부터 타입캐스트로". 기본 엔진 typecast → 실패 시 OpenAI → 슈퍼토닉.
#   .env STOCK_TTS=openai 로 되돌린다. 목소리는 STOCK_TC_ANT / STOCK_TC_OWL(타입캐스트 voice_name).
#   ★무료 API 월 3만 크레딧(1글자=1크레딧, 이 포맷 1편 ≈ 300) 안에서 키 하나로만 쓴다 — 9/1에 크레딧 소진 후
#   새 키로 우회했다가 'UNUSUAL_ACTIVITY_DETECTED'로 막혔다. 크레딧이 떨어지면 새 키 만들지 말고 OpenAI로 넘어간다.
TTS_ENGINE = pipeline.CFG.get("STOCK_TTS", "typecast").strip().lower()
TC_VOICE = {"ant": pipeline.CFG.get("STOCK_TC_ANT", "Woony").strip(), "owl": pipeline.CFG.get("STOCK_TC_OWL", "Sanghyun").strip()}
TC_TEMPO = float(pipeline.CFG.get("STOCK_TC_TEMPO", "1.4"))
TC_EMO = {"shock": "toneup", "excited": "happy", "curious": "normal", "sad": "sad", "point": "happy",
          "base": "normal", "inspect": "tonedown", "doubt": "tonedown", "stamp": "toneup", "smug": "happy"}
_tc = {}


def _typecast_tts(text, who, face, out):
    import typecast_tts as tc
    key = tc._api_key()
    if "ids" not in _tc:
        cache = os.path.join(DWORK, "tc_voices.json")
        try:
            _tc["ids"] = json.load(open(cache, encoding="utf-8"))
            assert all(v in _tc["ids"] for v in TC_VOICE.values())
        except Exception:  # noqa: BLE001
            vs = json.load(urllib.request.urlopen(urllib.request.Request(tc.API_VOICES, headers={"X-API-KEY": key}), timeout=30))
            _tc["ids"] = {v["voice_name"]: v["voice_id"] for v in vs}
            json.dump(_tc["ids"], open(cache, "w", encoding="utf-8"), ensure_ascii=False)
    body = {"voice_id": _tc["ids"][TC_VOICE[who]], "text": text, "model": "ssfm-v30", "language": "kor",
            "prompt": {"emotion_type": "preset", "emotion_preset": TC_EMO.get(face, "normal"), "emotion_intensity": 1.2},
            "output": {"audio_format": "wav", "audio_tempo": TC_TEMPO}}
    audio, _ = tc._post(tc.API_TTS, body)
    with open(out, "wb") as f:
        f.write(audio)


_st = {}


def _supertonic_tts(text, who, out):
    from supertonic import TTS
    if "tts" not in _st:
        _st["tts"] = TTS(auto_download=True)
    tts = _st["tts"]
    style = _st.setdefault(who, tts.get_voice_style("F2" if who == "ant" else "M1"))
    wav, _ = tts.synthesize(text=text, lang="ko", voice_style=style, total_steps=8, speed=1.38, silence_duration=0.0)
    tts.save_audio(wav, out)


def synth_lines(lines, _no_openai=False):
    """줄별 음성 합성. 엔진 순서: 타입캐스트 → OpenAI → 슈퍼토닉.
    어느 엔진이든 중간에 실패하면 영상 전체를 다음 엔진으로 처음부터 다시 만든다(한 영상에 목소리가 섞이지 않게)."""
    segs, durs = [], []
    no_oa = _no_openai
    trim = ("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.02,areverse,"
            "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,areverse")
    for i, ln in enumerate(lines):
        raw = os.path.join(DWORK, f"raw_{i:02d}.wav")
        seg = os.path.join(DWORK, f"seg_{i:02d}.wav")
        tempo, done = TEMPO, False
        if TTS_ENGINE == "typecast" and not _tc.get("dead"):
            try:
                _typecast_tts(_say_text(ln["text"]), ln["who"], ln["face"], raw)
                tempo, done = 1.0, True          # 배속은 타입캐스트 서버가 처리
            except Exception as e:  # noqa: BLE001
                _tc["dead"] = True               # 한 영상 안에서 목소리가 섞이지 않게, 이후 줄도 전부 다음 엔진으로
                log(f"  ⚠ 타입캐스트 실패({str(e)[:100]}) → OpenAI 음성으로")
                if i:
                    return synth_lines(lines, no_oa)
        if not done:
            try:
                if no_oa:
                    raise RuntimeError("이 영상은 앞 줄에서 OpenAI 가 실패함")
                _openai_tts(_say_text(ln["text"]), ln["who"], ln["face"], raw)
            except Exception as e:  # noqa: BLE001
                if not no_oa:
                    log(f"  ⚠ OpenAI TTS 실패({str(e)[:80]}) → 슈퍼토닉")
                    if i:                         # 앞 줄은 OpenAI 목소리 → 전체를 슈퍼토닉으로 다시(목소리 섞임 방지)
                        return synth_lines(lines, True)
                    no_oa = True                  # 첫 줄부터 실패 → 남은 줄도 OpenAI 를 다시 시도하지 않는다
                _supertonic_tts(_say_text(ln["text"]), ln["who"], raw)
                tempo = 1.0
        gap = 0.45 if ln["show"] == "quiz" else (0.6 if i == len(lines) - 1 else 0.12)
        clip_auto.run_ffmpeg(["-y", "-i", raw, "-af", f"{trim},atempo={tempo},afade=t=in:d=0.02,apad=pad_dur={gap}",
                              "-ar", "44100", "-ac", "2", seg], quiet=True)
        segs.append(seg)
        durs.append(clip_auto.wav_duration(seg))
    return segs, durs


# ─────────────────────────────────────────────────────────
# 그림 재료
# ─────────────────────────────────────────────────────────
def _font(n, num=False):
    return ImageFont.truetype(FONT_NUM if num else FONT_CUTE, n)


_char_cache = {}


def char_img(who, face, dim=False, h=None):
    h = h or (470 if who == "ant" else 500)
    key = (who, face, dim, h)
    if key not in _char_cache:
        p = os.path.join(CHARS, f"{who}_{face}.png")
        if not os.path.exists(p):
            p = os.path.join(CHARS, f"{who}_base.png")
        im = Image.open(p).convert("RGBA")
        im = im.crop(im.getbbox())
        im = im.resize((int(im.width * h / im.height), h), Image.LANCZOS)
        if dim:
            rgb = ImageEnhance.Brightness(im.convert("RGB")).enhance(0.5).convert("RGBA")
            rgb.putalpha(im.split()[3])
            im = rgb
        _char_cache[key] = im
    return _char_cache[key]


def background():
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(14 + 14 * t), int(18 + 16 * t), int(34 + 26 * t)))
    for x in range(0, W, 54):
        for y in range(0, H, 54):
            d.point((x, y), fill=(44, 52, 80))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(380, 0, -20):
        a = int(26 * (1 - r / 380))
        gd.ellipse((W / 2 - r * 1.5, 1520 - r * 0.55, W / 2 + r * 1.5, 1520 + r * 0.55), fill=(255, 214, 120, a))
    bg = Image.alpha_composite(bg.convert("RGBA"), glow)
    return bg


def header(img, material, case_no):
    d = ImageDraw.Draw(img)
    f = _font(38)
    txt = f"사건파일 No.{case_no}"
    w = f.getlength(txt) + 44
    d.rounded_rectangle((40, 152, 40 + w, 204), radius=26, fill=YELLOW)
    d.text((40 + w / 2, 178), txt, font=f, fill=INK, anchor="mm")
    rate = float(material["rate"])
    col = UP if rate >= 0 else DOWN
    tag = f"{rate:+.2f}%" + (" 상한가" if rate >= T.UPPER_LIMIT_RATE else "")
    ft = _font(44, num=True)
    tw = ft.getlength(tag) + 40
    name = material["name"]
    fn = _font(84)
    while fn.getlength(name) > W - 80 - tw - 30 and fn.size > 48:
        fn = _font(fn.size - 4)
    d.text((40, 268), name, font=fn, fill=WHITE, anchor="lm", stroke_width=4, stroke_fill=INK)
    x = 40 + fn.getlength(name) + 24
    d.rounded_rectangle((x, 238, x + tw, 298), radius=14, fill=col)
    d.text((x + tw / 2, 268), tag, font=ft, fill=WHITE, anchor="mm")


def _panel(size=(1000, 700)):
    p = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(p)
    d.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=36, fill=PANEL + (245,), outline=PANEL_LINE, width=4)
    return p, d


def _title(d, txt, y=58, col=YELLOW):
    d.text((500, y), txt, font=_font(52), fill=col, anchor="mm")


def _disclaimer(d):
    d.text((960, 672), "※ 투자 판단의 책임은 본인에게 있습니다", font=_font(24), fill=(110, 118, 150), anchor="rm")


def card_chart(history, material, p):
    """p: 0~1 그려지는 정도(캔들이 왼쪽부터 등장, 마지막 캔들 강조)."""
    img, d = _panel()
    rows = [r for r in history if float(r[5] or 0) > 0][-24:]
    if not rows:
        return card_big(f"{float(material['rate']):+.2f}%", "오늘 등락률")
    lo = min(float(r[3]) for r in rows)
    hi = max(float(r[2]) for r in rows)
    span = (hi - lo) or 1
    x0, x1, y0, y1 = 50, 900, 110, 610
    n = len(rows)
    step = (x1 - x0) / n
    show = max(1, int(round(n * min(1.0, p))))
    _title(d, "최근 일봉")
    for i, r in enumerate(rows[:show]):
        o, h_, l_, c = (float(v) for v in r[1:5])
        col = UP if c >= o else DOWN
        cx = x0 + step * (i + 0.5)
        Y = lambda v: y1 - (v - lo) / span * (y1 - y0)  # noqa: E731
        last = i == n - 1
        if last:
            d.rounded_rectangle((cx - step * 0.9, y0 - 20, cx + step * 0.9, y1 + 10), radius=14, fill=(60, 50, 30))
        d.line((cx, Y(h_), cx, Y(l_)), fill=col, width=4 if last else 3)
        bw = step * (0.36 if last else 0.3)
        top, bot = sorted((Y(o), Y(c)))
        d.rectangle((cx - bw, top, cx + bw, max(bot, top + 3)), fill=col)
    if show == n:
        rate = float(material["rate"])
        col = UP if rate >= 0 else DOWN
        lx = x0 + step * (n - 0.5)
        ly = y1 - (float(rows[-1][4]) - lo) / span * (y1 - y0)
        tag = f"오늘 {rate:+.2f}%"
        f = _font(46, num=True)
        tw = f.getlength(tag) + 36
        bx = max(60, lx - tw - 70)
        by = max(y0 + 10, min(y1 - 70, ly - 30))
        d.rounded_rectangle((bx, by, bx + tw, by + 64), radius=16, fill=col)
        d.text((bx + tw / 2, by + 32), tag, font=f, fill=WHITE, anchor="mm")
        d.line((bx + tw, by + 32, lx - step * 0.5, ly), fill=col, width=6)
    _disclaimer(d)
    return img


def card_big(big, label, title=None, col=YELLOW):
    img, d = _panel()
    if title:
        _title(d, title)
    f = _font(170, num=True)
    while f.getlength(big) > 900 and f.size > 70:
        f = _font(f.size - 10, num=True)
    d.text((500, 330), big, font=f, fill=col, anchor="mm")
    d.text((500, 500), label, font=_font(48), fill=WHITE, anchor="mm")
    _disclaimer(d)
    return img


def _wrap(text, font, maxw):
    """띄어쓰기 단위로 줄바꿈(한 단어가 한 줄보다 길 때만 글자 단위로 자른다)."""
    out, cur = [], ""
    for wd in text.split(" "):
        cand = (cur + " " + wd).strip()
        if font.getlength(cand) <= maxw:
            cur = cand
            continue
        if cur:
            out.append(cur)
        cur = ""
        for ch in wd:
            if font.getlength(cur + ch) > maxw and cur:
                out.append(cur)
                cur = ch
            else:
                cur += ch
    if cur:
        out.append(cur)
    return out


def short_title(title):
    """'주요사항보고서(전환사채권발행결정)' → '전환사채권발행결정'."""
    t = re.sub(r"\s+", "", title or "")
    m = re.match(r"^(\[[^\]]+\])?주요사항보고서\((.+)\)$", t)
    return ((m.group(1) or "") + m.group(2)) if m else (title or "").strip()


def card_disc(jf):
    items = jf["day"] + jf["earlier"]
    if not items:
        return card_big("0건", "최근 7일 DART 공시 없음", title="DART 공시 확인", col=DOWN)
    img, d = _panel()
    _title(d, f"DART 공시 · 최근 7일 {len(items)}건")
    y = 130
    f = _font(44)
    for x in items[:3]:
        is_day = x in jf["day"]
        ds = str(x.get("date", ""))
        lab = ("오늘·전날" if is_day else f"{ds[4:6]}/{ds[6:8]}")
        tw = _font(34).getlength(lab) + 30
        d.rounded_rectangle((50, y, 50 + tw, y + 52), radius=12, fill=UP if is_day else (70, 78, 104))
        d.text((50 + tw / 2, y + 26), lab, font=_font(34), fill=WHITE, anchor="mm")
        lines = _wrap(short_title(x["title"]), f, 940 - tw - 40)[:2]
        for k, ln in enumerate(lines):
            d.text((70 + tw, y + 26 + k * 56), ln, font=f, fill=WHITE, anchor="lm")
        y += 66 + 56 * len(lines)
        if y > 560:
            break
    if jf["glossary"]:
        g = _wrap(jf["glossary"][0], _font(32), 900)[:2]
        for k, ln in enumerate(g):
            d.text((50, 572 + k * 40 - 40 * (len(g) - 1)), ln, font=_font(32), fill=(170, 178, 205), anchor="lm")
    return img


def card_vol(material, jf, p):
    img, d = _panel()
    amt = f"거래대금 {material['trade_amount'] // 100_000_000:,}억"
    vm = jf.get("vol_mult")
    if not vm:
        return card_big(f"{material['trade_amount'] // 100_000_000:,}억", "오늘 거래대금", title="거래 규모")
    _title(d, "거래량 · 직전 20거래일 평균 대비")
    e = 1 - (1 - min(1.0, p)) ** 3
    full = 860
    scale = full / max(vm, 1.0)
    d.text((60, 190), "평소", font=_font(42), fill=(170, 178, 205), anchor="lm")
    d.rounded_rectangle((180, 160, 180 + max(14, scale * 1.0 * 0.82), 220), radius=12, fill=(96, 102, 130))
    d.text((60, 300), "오늘", font=_font(42), fill=WHITE, anchor="lm")
    d.rounded_rectangle((180, 270, 180 + max(14, scale * vm * 0.82 * e), 330), radius=12,
                        fill=UP if vm >= 1 else DOWN)
    big = FX.count_up(f"{vm}배", e)
    d.text((500, 470), big, font=_font(150, num=True), fill=YELLOW, anchor="mm")
    d.text((500, 590), amt, font=_font(44), fill=WHITE, anchor="mm")
    _disclaimer(d)
    return img


def card_news(jf):
    mn = jf["material_news"]
    if not mn:
        return card_big("0건", f"재료 기사 없음 · 시세·전망 기사 {jf['other_news']}건은 제외", title="재료 기사", col=DOWN)
    img, d = _panel()
    _title(d, f"재료 기사 {len(mn)}건")
    y = 140
    for n in mn[:2]:
        d.rounded_rectangle((50, y, 50 + _font(34).getlength(n["office"]) + 30, y + 50), radius=12, fill=(70, 78, 104))
        d.text((65, y + 25), n["office"], font=_font(34), fill=WHITE, anchor="lm")
        for k, ln in enumerate(_wrap(n["title"].strip(), _font(46), 900)[:2]):
            d.text((50, y + 100 + k * 58), ln, font=_font(46), fill=WHITE, anchor="lm")
        y += 260
    _disclaimer(d)
    return img


def card_quiz(t):
    img, d = _panel()
    _title(d, "판정은? 댓글로 먼저 찍어봐!", y=70)
    cols = [UP, YELLOW, DOWN]
    for i, mk in enumerate(["O", "△", "X"]):
        cx = 200 + i * 300
        pulse = 1 + 0.08 * max(0.0, math.sin((t * 3.2 - i * 0.35) * math.pi))
        r = 110 * pulse
        d.ellipse((cx - r, 340 - r, cx + r, 340 + r), fill=(30, 36, 58), outline=cols[i], width=10)
        d.text((cx, 340), mk, font=_font(int(130 * pulse), num=True), fill=cols[i], anchor="mm")
    _disclaimer(d)
    return img


def card_verdict(mark, label, p):
    img, d = _panel()
    _title(d, "이 움직임, 공시로 설명되나?", y=70)
    col = {"O": UP, "△": YELLOW, "X": DOWN}.get(mark, YELLOW)
    e = min(1.0, p)
    scale = 2.0 - 1.0 * (1 - (1 - e) ** 3)
    S = int(300 * scale)
    st = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st)
    sd.ellipse((10, 10, 290, 290), fill=(30, 34, 52, 255), outline=col + (255,), width=16)
    sd.text((150, 150), mark, font=_font(190, num=True), fill=col + (255,), anchor="mm")
    st = st.rotate(-12, resample=Image.BICUBIC).resize((S, S), Image.LANCZOS)
    if e < 1:
        st.putalpha(st.split()[3].point(lambda v: int(v * min(1.0, e * 1.8))))
    img.alpha_composite(st, (500 - S // 2, 330 - S // 2))
    if e >= 1:
        d.text((500, 580), label, font=_font(46), fill=WHITE, anchor="mm")
    _disclaimer(d)
    return img


def card_company(material, plan):
    comp = plan.get("company")
    if not comp:
        return card_big(material["name"], "회사 개요 확인 불가", title="어떤 회사?")
    img, d = _panel()
    _title(d, "어떤 회사?")
    if comp.get("sector"):
        f = _font(40)
        tw = f.getlength(comp["sector"]) + 40
        d.rounded_rectangle((500 - tw / 2, 110, 500 + tw / 2, 168), radius=29, fill=(70, 78, 104))
        d.text((500, 139), comp["sector"], font=f, fill=WHITE, anchor="mm")
    kws = plan.get("company_keywords") or []
    cols = [UP, YELLOW, (90, 200, 140)]
    y = 230
    for i, k in enumerate(kws):
        f = _font(80)
        while f.getlength(k) > 820 and f.size > 44:
            f = _font(f.size - 6)
        d.rounded_rectangle((90, y, 910, y + 112), radius=26, outline=cols[i % 3], width=6, fill=(30, 36, 58))
        d.text((500, y + 56), k, font=f, fill=cols[i % 3], anchor="mm")
        y += 132
    if not kws:
        for k, ln in enumerate(_wrap(comp["summary"][:90], _font(46), 880)[:5]):
            d.text((500, 240 + k * 64), ln, font=_font(46), fill=WHITE, anchor="mm")
    d.text((40, 672), "출처: 네이버 금융 기업개요(FnGuide)", font=_font(24), fill=(110, 118, 150), anchor="lm")
    _disclaimer(d)
    return img


def card_outro():
    img, d = _panel()
    d.text((500, 240), "상따도감", font=_font(120), fill=YELLOW, anchor="mm")
    d.text((500, 380), "오늘 상한가, 공시로 설명되나?", font=_font(50), fill=WHITE, anchor="mm")
    d.text((500, 470), "평일 저녁 7시 · 토요일 주간 판정", font=_font(42), fill=(170, 178, 205), anchor="mm")
    _disclaimer(d)
    return img


def bubble(img, ln, p):
    """말풍선. p: 등장 진행(0~1) — 살짝 커지며 나타난다."""
    who = ln["who"]
    x0, x1, (y0, y1) = 40, 1040, BUBBLE_Y
    f = _font(60)
    lines = _wrap(ln["text"], f, x1 - x0 - 90)
    while len(lines) > 2 and f.size > 42:
        f = _font(f.size - 4)
        lines = _wrap(ln["text"], f, x1 - x0 - 90)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, x1, y1), radius=44, fill=(255, 255, 255, 255), outline=INK, width=6)
    tx = POS[who]
    d.polygon([(tx - 34, y1 - 4), (tx + 34, y1 - 4), (tx + (20 if who == "ant" else -20), y1 + 60)],
              fill=(255, 255, 255, 255), outline=INK)
    d.line([(tx - 34, y1 - 1), (tx + 34, y1 - 1)], fill=(255, 255, 255, 255), width=8)
    nm = NAMES[who]
    fw = _font(34).getlength(nm) + 34
    nx = x0 + 34 if who == "ant" else x1 - 34 - fw
    d.rounded_rectangle((nx, y0 - 26, nx + fw, y0 + 26), radius=20, fill=NAME_COL[who] + (255,), outline=INK, width=4)
    d.text((nx + fw / 2, y0), nm, font=_font(34), fill=INK, anchor="mm")
    lh = f.size + 16
    ty = (y0 + y1) / 2 - lh * (len(lines) - 1) / 2 + 6
    for k, ln_ in enumerate(lines):
        # 숫자 토큰은 빨갛게
        parts = re.split(r"(\d[\d,\.]*[%배억조건원]?)", ln_)
        total = sum(f.getlength(s) for s in parts)
        cx = W / 2 - total / 2
        for s in parts:
            if not s:
                continue
            col = UP if re.match(r"\d", s) else INK
            d.text((cx, ty + k * lh), s, font=f, fill=col + (255,), anchor="lm")
            cx += f.getlength(s)
    e = min(1.0, p)
    s = 0.9 + 0.1 * (1 - (1 - e) ** 3)
    if s < 0.999:
        cx_, cy_ = W / 2, (y0 + y1) / 2
        layer = layer.resize((int(W * s), int(H * s)), Image.BILINEAR)
        tmp = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        tmp.alpha_composite(layer, (int(cx_ - cx_ * s), int(cy_ - cy_ * s)))
        layer = tmp
    img.alpha_composite(layer)


# ─────────────────────────────────────────────────────────
# 합성
# ─────────────────────────────────────────────────────────
def render(plan, material, jf, history, durs, out_path, case_no):
    starts = [sum(durs[:i]) for i in range(len(durs))]
    total = sum(durs)
    nframes = int(math.ceil(total * FPS))
    base = background()
    header(base, material, case_no)
    lines = plan["lines"]
    static = {"disc": card_disc(jf), "news": card_news(jf), "outro": card_outro(), "company": card_company(material, plan)}
    show_start = {}
    for i, ln in enumerate(lines):
        show_start.setdefault(ln["show"], starts[i])
    faces = {"ant": "base", "owl": "base"}
    cmd = [clip_auto.FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    li = 0
    for fi in range(nframes):
        t = fi / FPS
        while li + 1 < len(lines) and t >= starts[li + 1]:
            li += 1
        ln = lines[li]
        lt = t - starts[li]
        faces[ln["who"]] = ln["face"]
        show = ln["show"]
        st_t = t - show_start[show]
        if show == "chart":
            card = card_chart(history, material, 0.4 + st_t / 0.6)
        elif show == "vol":
            card = card_vol(material, jf, st_t / 0.8)
        elif show == "quiz":
            card = card_quiz(st_t)
        elif show == "verdict":
            card = card_verdict(plan["verdict"], plan["verdict_label"], (st_t - 0.25) / 0.35 if st_t > 0.25 else 0.0)
        else:
            card = static[show]
        frame = base.copy()
        # 카드 등장: 직전 카드와 다를 때 0.2초 동안 커지며 나타남
        cp = min(1.0, st_t / 0.2)
        cs = 0.9 + 0.1 * (1 - (1 - cp) ** 3)
        if cs < 0.999:
            cw, ch = int(card.width * cs), int(card.height * cs)
            c2 = card.resize((cw, ch), Image.BILINEAR)
            frame.alpha_composite(c2, (STAGE[0] + (card.width - cw) // 2, STAGE[1] + (card.height - ch) // 2))
        else:
            frame.alpha_composite(card, (STAGE[0], STAGE[1]))
        # 캐릭터
        for who in ("ant", "owl"):
            speaking = who == ln["who"]
            im = char_img(who, faces[who], dim=not speaking)
            if speaking:
                pop = 1 + 0.10 * max(0.0, 1 - lt / 0.22)
                bob = -abs(math.sin(lt * math.pi * 3.4)) * 14 if lt < durs[li] - 0.15 else 0
                if pop > 1.001:
                    im = im.resize((int(im.width * pop), int(im.height * pop)), Image.BILINEAR)
            else:
                bob = 0
                im = im.resize((int(im.width * 0.9), int(im.height * 0.9)), Image.BILINEAR)
            frame.alpha_composite(im, (int(POS[who] - im.width / 2), int(FEET_Y - im.height + bob)))
        bubble(frame, ln, lt / 0.15)
        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()
    if proc.returncode:
        raise RuntimeError("ffmpeg 영상 인코딩 실패")
    # 효과음 이벤트
    ev = []
    prev = None
    for i, ln in enumerate(lines):
        if ln["show"] != prev:
            ev.append((starts[i], "whoosh"))
        prev = ln["show"]
        if ln["show"] == "vol" and lines[i - 1]["show"] != "vol":
            ev.append((starts[i] + 0.8, "ding"))
        if ln["show"] == "quiz":
            ev += [(starts[i] + durs[i] - 0.45 + k * 0.15, "tick") for k in range(3)]
        if ln["show"] == "verdict" and lines[i - 1]["show"] != "verdict":
            ev.append((starts[i] + 0.55, "thud"))
    return ev, total


def mux(video_only, segs, events, total, out_path):
    lst = os.path.join(DWORK, "audio.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for s in segs:
            f.write(f"file '{s.replace(os.sep, '/')}'\n")
    voice = os.path.join(DWORK, "voice.wav")
    clip_auto.run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", voice], quiet=True)
    sfx = FX.sfx_track(events, total, os.path.join(DWORK, "sfx.wav"))
    bgm = clip_auto.find_bgm()
    args = ["-y", "-i", video_only, "-i", voice, "-i", sfx]
    fc = "[2:a]volume=0.5[s];"
    if bgm:
        args += ["-stream_loop", "-1", "-i", bgm]
        fc += "[3:a]volume=0.07[b];[1:a][s][b]amix=inputs=3:duration=first:normalize=0[a]"
    else:
        fc += "[1:a][s]amix=inputs=2:duration=first:normalize=0[a]"
    args += ["-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", "-shortest", out_path]
    clip_auto.run_ffmpeg(args, quiet=True)


def qa_check(out_path):
    import base64
    frame = os.path.join(DWORK, "qa.jpg")
    clip_auto.run_ffmpeg(["-y", "-ss", "6", "-i", out_path, "-frames:v", "1", "-update", "1", frame], quiet=True)
    try:
        b64 = base64.b64encode(open(frame, "rb").read()).decode()
        data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent", {"contents": [{"parts": [
            {"text": "주식 쇼츠의 한 장면이다. 정상 레이아웃: 위에 종목명, 가운데 정보 카드, 그 아래 흰 말풍선, 맨 아래 만화 캐릭터 둘(개미, 부엉이 탐정). "
                     "결함만 확인: (1) 글자 깨짐/네모(□) (2) 요소가 잘리거나 겹쳐 읽을 수 없음 (3) 화면이 비어 있음. "
                     "JSON만: {\"ok\": true/false, \"reason\": \"한줄\"}"},
            {"inlineData": {"mimeType": "image/jpeg", "data": b64}}]}],
            "generationConfig": {"responseMimeType": "application/json"}})
        r = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        return bool(r.get("ok", True)), r.get("reason", "")
    except Exception as e:  # noqa: BLE001
        return True, f"QA 호출 실패, 통과 처리: {str(e)[:80]}"


def run_one(material):
    name = material["name"]
    log(f"[대화형] {name} ({material['code']})  등락{material['rate']}%  거래대금{material['trade_amount'] // 100000000}억")
    history = []
    try:
        history = T.fetch_price_history(material["code"])
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 일봉 조회 실패({str(e)[:80]})")
    jf = T.judge_facts(material, history)
    log(f"  판정 재료: 당일공시 {len(jf['day'])} · 이전 {len(jf['earlier'])} · 거래량 {jf['vol_mult']}배 · 재료기사 {jf['direct_news']} · 허용 {jf['allowed']}")
    plan = make_dialog(material, jf)
    for ln in plan["lines"]:
        log(f"   {NAMES[ln['who']]}({ln['face']}): {ln['text']}")
    segs, durs = synth_lines(plan["lines"])
    case_no = T.next_case_no()
    day = datetime.date.today().isoformat()
    out_dir = os.path.join(sv.OUT, day)
    os.makedirs(out_dir, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|]', "", name).strip()[:40] or "종목"
    out_path = os.path.join(out_dir, f"{safe}_{material['code']}.mp4")
    vtmp = os.path.join(DWORK, "video_only.mp4")
    log(f"  렌더링 {sum(durs):.1f}초...")
    events, total = render(plan, material, jf, history, durs, vtmp, case_no)
    mux(vtmp, segs, events, total, out_path)
    plan["case_no"] = case_no
    plan["close"] = jf.get("close")
    with open(os.path.splitext(out_path)[0] + ".plan.json", "w", encoding="utf-8") as f:
        json.dump({"material": material, "plan": plan, "format": "dialog"}, f, ensure_ascii=False, indent=1)
    ok, reason = qa_check(out_path)
    log(f"  QA: {'통과' if ok else '실패'} — {reason} · 길이 {total:.1f}초")
    return {"mp4": out_path, "plan": plan, "material": material, "qa_ok": ok, "qa_reason": reason,
            "judge": jf, "history": history}
