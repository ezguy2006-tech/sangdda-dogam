# -*- coding: utf-8 -*-
"""상따도감 일요일 롱폼 — 다음 주 특징 뉴스·준비사항 예고.

  python stock_preview.py                     # 이번 일요일 기준 제작 후 텔레그램 승인 대기
  python stock_preview.py --date 2026-09-27 --no-send
  python stock_preview.py --facts-only

구성 (2026-09-23 사용자 확정):
  1. 다음 주 거시 일정 — market_calendar.py (공식 출처에서 확인한 날짜만) + 휴장일 + 한국 증시 반영일
  2. 기업 이벤트 — DART 공시 원문에 적힌 '다음 주 날짜'가 있는 IR·주총·배당·증자 일정
     (대상: 이번 주 다룬 종목 + 대형주 워치리스트)
  3. 이번 주 판정 종목에서 다음 주에 확인할 것
  + 증권가 주간 전망 기사 제목(구글 뉴스 RSS) — 매체명을 밝혀 "~에 주목한다고 보도"로만 전한다.
전망·매매 권유 금지. "확인할 일정" 목록이다.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import requests  # noqa: E402

import market_calendar as MC  # noqa: E402
import lf_engine as E  # noqa: E402
import stock_longform as L  # noqa: E402
import stock_lf_render as R  # noqa: E402
import stock_ticker as T  # noqa: E402
import stock_video as sv  # noqa: E402
import stock_weekly as WK  # noqa: E402

log = sv.log
GREEN, RED, ACCENT, WHITE, GREY = R.GREEN, R.RED, R.ACCENT, R.WHITE, R.GREY
md, mdw = WK.md, WK.mdw

EVENT_TYPES = [  # (공시 제목 패턴, 이벤트 이름)
    (r"기업설명회\(IR\)개최\(안내공시\)", "기업설명회(IR)"),
    (r"주주총회소집", "주주총회"),
    (r"현금ㆍ현물배당결정|현금·현물배당결정|배당결정", "배당 기준일"),
    (r"유상증자결정", "유상증자 일정"),
    (r"무상증자결정", "무상증자 일정"),
]
KIND_EXPLAIN = {
    "미국 고용보고서": "미국 고용보고서는 미국의 일자리 수와 실업률을 담은 월간 통계입니다.",
    "미국 소비자물가": "소비자물가(CPI)는 물가가 얼마나 올랐는지 보여주는 미국의 월간 지표입니다.",
    "미국 FOMC": "FOMC는 미국 연준이 기준금리를 정하는 회의입니다.",
    "한국은행 금통위": "금통위는 한국은행이 기준금리를 정하는 회의입니다.",
    "코스피200 옵션 만기일": "옵션 만기일은 코스피200 옵션 계약이 끝나는 날로, 매월 둘째 목요일입니다.",
    "수출입동향": "수출입동향은 산업통상부가 매달 1일 발표하는 전월 수출·수입 통계입니다.",
    "실적 발표": "실적 발표는 회사가 지난 분기의 매출과 이익을 공개하는 것입니다.",
}


def _dates_in(text, start, end):
    """원문에서 [start, end] 안의 날짜를 찾는다(여러 표기)."""
    found = set()
    for y, m, d in re.findall(r"(20\d\d)\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", text):
        try:
            dt = datetime.date(int(y), int(m), int(d))
        except ValueError:
            continue
        if start <= dt <= end:
            found.add(dt)
    return sorted(found)


def company_events(codes_names, mon, fri, cache_dir):
    today = datetime.date.today()
    out = []
    for code, name in codes_names:
        try:
            disc = WK.dart_range(code, mon - datetime.timedelta(days=35), min(today, fri)) or []
        except Exception:  # noqa: BLE001
            continue
        for x in disc:
            kind = next((k for pat, k in EVENT_TYPES if re.search(pat, x["title"])), None)
            if not kind or "결과" in x["title"]:
                continue
            cp = os.path.join(cache_dir, f"dates_{x['rcept_no']}.json")
            if os.path.exists(cp):
                dates = [datetime.date.fromisoformat(s) for s in json.load(open(cp, encoding="utf-8"))]
            else:
                try:
                    dates = _dates_in(L.fetch_dart_text(x["rcept_no"]), mon, fri)
                except Exception:  # noqa: BLE001
                    dates = []
                json.dump([d.isoformat() for d in dates], open(cp, "w", encoding="utf-8"))
            for dt in dates[:1]:
                out.append({"date": dt, "name": name, "code": code, "kind": kind, "title": x["title"],
                            "rcept": x["date"]})
    uniq = {(e["date"], e["name"], e["kind"]): e for e in out}
    return sorted(uniq.values(), key=lambda e: e["date"])


BAD_SRC = re.compile(r"naver\.com|daum\.net|youtube|blog|tistory|Roughnecks", re.I)
BAD_TITLE = re.compile(r"사라\??|팔아|매수|매도|급등주 추천|200만원 가")


def outlook_news(sun, limit=4):
    seen, out = set(), []
    for q in ["주간증시전망", "다음주 증시 전망 코스피"]:
        try:
            u = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:3d")
                 + "&hl=ko&gl=KR&ceid=KR:ko")
            root = ET.fromstring(requests.get(u, timeout=20, headers={"User-Agent": "Mozilla/5.0"}).content)
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ 전망 기사 조회 실패: {str(e)[:60]}")
            continue
        for it in root.findall(".//item"):
            src = it.findtext("source") or ""
            title = re.sub(r"\s+-\s+[^-]+$", "", it.findtext("title") or "").strip()
            try:
                pub = datetime.datetime.strptime(it.findtext("pubDate")[:16], "%a, %d %b %Y").date()
            except Exception:  # noqa: BLE001
                continue
            if (sun - pub).days > 2 or BAD_SRC.search(src) or BAD_TITLE.search(title):
                continue
            if not re.search(r"증시|코스피", title) or not re.search(r"전망|주목|변수|주간", title):
                continue
            key = re.sub(r"\W", "", title)[:20]
            if key in seen:
                continue
            seen.add(key)
            out.append({"office": src, "date": pub, "title": title})
    return out[:limit]


KR_RELEVANT = {"MU": "마이크론", "NVDA": "엔비디아", "AMD": "AMD", "AVGO": "브로드컴", "TSM": "TSMC",
               "ASML": "ASML", "INTC": "인텔", "QCOM": "퀄컴", "AMAT": "어플라이드머티어리얼즈",
               "LRCX": "램리서치", "TSLA": "테슬라", "AAPL": "애플", "MSFT": "마이크로소프트",
               "GOOGL": "알파벳", "AMZN": "아마존", "META": "메타"}


# ★2026-10-27: 영문 회사명을 20자로 그냥 자르면 "…Coca-Cola Company (T 실적" 같은 제목이 그대로 공개된다 (10/25 일요예고).
#   표시용 한글명이 있으면 그걸 쓰고, 없으면 티커 괄호·Inc./Company 같은 꼬리를 떼고 어절 단위로만 자른다.
#   (실적 일정에 넣을 종목을 정하는 KR_RELEVANT 와 별개 — 여기 추가해도 포함 대상이 바뀌지 않는다.)
KR_NAMES = {"KO": "코카콜라", "JPM": "JP모건", "WMT": "월마트", "V": "비자", "MA": "마스터카드", "NFLX": "넷플릭스",
            "ORCL": "오라클", "DIS": "디즈니", "BAC": "뱅크오브아메리카", "XOM": "엑슨모빌", "PEP": "펩시코",
            "MCD": "맥도날드", "NKE": "나이키", "PFE": "화이자", "JNJ": "존슨앤드존슨", "CSCO": "시스코", "ADBE": "어도비"}


def short_us_name(name, limit=20):
    n = re.sub(r"\s*\([^)]*\)?\s*$", "", name or "")          # 끝의 (티커) — 괄호가 닫히지 않은 것도 제거
    n = re.sub(r"^The\s+", "", n)
    n = re.sub(r"[,.]", "", n)
    n = re.sub(r"\b(Incorporated|Inc|Corporation|Corp|Company|Co|Ltd|Limited|Holdings|Holding|PLC|NV|SA|AG|LLC|"
               r"Ordinary Shares|Ordinary|Ord|Shares|ADR|ADS|Class [A-C])\b", "", n, flags=re.I)
    n = re.sub(r"\s+", " ", n).strip()
    if len(n) <= limit:
        return n
    cut = n[:limit]
    if n[limit] == " ":   # 정확히 어절 끝에서 잘렸으면 마지막 어절을 버리지 않는다
        return cut
    return cut.rsplit(" ", 1)[0] or cut


def us_earnings(mon, fri):
    """나스닥 공식 실적 캘린더(api.nasdaq.com, 키 불필요). 한국 증시와 연관 큰 종목 + 시총 2천억 달러 이상."""
    out = []
    d = mon
    while d <= fri:
        try:
            r = requests.get(f"https://api.nasdaq.com/api/calendar/earnings?date={d.isoformat()}",
                             headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=20).json()
            rows = (r.get("data") or {}).get("rows") or []
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ 미국 실적 일정 조회 실패({d}): {str(e)[:60]}")
            rows = []
        for x in rows:
            try:
                cap = float(str(x.get("marketCap") or "0").replace("$", "").replace(",", "") or 0)
            except ValueError:
                cap = 0
            sym = x.get("symbol")
            if sym in KR_RELEVANT or cap >= 2e11:
                when = {"time-pre-market": "장 시작 전", "time-after-hours": "장 마감 후"}.get(x.get("time"), "시간 미정")
                disp = KR_RELEVANT.get(sym) or KR_NAMES.get(sym) or short_us_name(x.get("name") or sym)
                if any(o["date"] == d and o["title"] == f"미국 {disp} 실적 발표" for o in out):
                    continue   # 같은 회사의 A·B 주식 등 중복 (버크셔 해서웨이가 두 번 나왔다)
                out.append({"date": d, "title": f"미국 {disp} 실적 발표",
                            "detail": f"{sym} · 미국 {when}", "kind": "earnings", "src": "nasdaq.com",
                            "eps": x.get("eps"), "eps_fc": x.get("epsForecast"), "surprise": x.get("surprise")})
        d += datetime.timedelta(days=1)
    return out


def reflect_day(ev):
    """미국 발표(한국 시간 밤·새벽)가 한국 증시에 처음 반영되는 거래일."""
    d = ev["date"]
    if ev["title"].startswith("미국 FOMC"):
        d += datetime.timedelta(days=1)          # 결과가 한국 시간 다음날 새벽 → 그날 장이 첫 반영
        while not MC.is_krx_trading_day(d):
            d += datetime.timedelta(days=1)
        return d
    nxt = d + datetime.timedelta(days=1)
    while not MC.is_krx_trading_day(nxt):
        nxt += datetime.timedelta(days=1)
    return nxt


def collect(sun):
    mon, fri = sun + datetime.timedelta(days=1), sun + datetime.timedelta(days=5)
    work = os.path.join(L.LF_WORK, "preview_" + sun.isoformat())
    os.makedirs(work, exist_ok=True)
    days = [mon + datetime.timedelta(days=i) for i in range(5)]
    macro = [e for e in MC.events_between(mon, fri) if e["kind"] != "holiday"] + us_earnings(mon, fri)
    macro.sort(key=lambda e: e["date"])
    for e in macro:
        if e["title"].startswith("미국"):
            e["reflect"] = reflect_day(e)
    holidays = [d for d in days if not MC.is_krx_trading_day(d)]
    wk_path = os.path.join(WK.WEEKS_DIR, (sun - datetime.timedelta(days=1)).isoformat() + ".json")
    this_week = json.load(open(wk_path, encoding="utf-8"))["stocks"] if os.path.exists(wk_path) else []
    focus = [(s["code"], s["name"]) for s in this_week] + [
        (c, n) for c, n in T.MAJOR_TICKERS.items() if c not in {s["code"] for s in this_week}]
    log(f"다음 주 {mon}~{fri} 예고 — 거시 {len(macro)}건, 기업 일정 확인 {len(focus)}종목...")
    comp = company_events(focus, mon, fri, work)
    news = outlook_news(sun)
    log(f"  기업 일정 {len(comp)}건, 전망 기사 {len(news)}건, 휴장 {len(holidays)}일")
    kospi = L.fetch_index("KOSPI", 5)[-1]
    return {"sunday": sun, "mon": mon, "fri": fri, "days": days, "holidays": holidays, "macro": macro,
            "company": comp, "news": news, "this_week": this_week, "kospi": kospi, "work": work}


def _ev_color(e):
    return {"macro": ACCENT, "market": WHITE, "earnings": (120, 190, 255)}.get(e.get("kind"), GREY)


def build_sections(P):
    days, macro, comp = P["days"], P["macro"], P["company"]
    span = f"{md(P['mon'])}~{md(P['fri'])}"
    n_trade = len(days) - len(P["holidays"])
    cal = []
    for d in days:
        evs = [(e["title"].replace("미국 ", "美 ").replace("한국은행 ", ""), _ev_color(e)) for e in macro if e["date"] == d]
        evs += [(f"{c['name']} {c['kind']}", GREEN) for c in comp if c["date"] == d]
        cal.append({"label": mdw(d), "holiday": d in P["holidays"], "events": evs})
    k = P["kospi"]
    secs = [{"id": "hook", "header": "다음 주 증시 일정", "badge": (f"거래일 {n_trade}일", ACCENT), "chapter": "다음 주 한눈에",
             "facts": [f"다음 주 {span}, 한국 증시 거래일 {n_trade}일"
                       + (", 휴장 " + ", ".join(mdw(d) for d in P["holidays"]) if P["holidays"] else "") + ".",
                       f"주요 거시 일정 {len(macro)}건: " + ("; ".join(f"{mdw(e['date'])} {e['title']}" for e in macro) or "없음") + ".",
                       f"상따도감이 확인한 기업 일정 {len(comp)}건"
                       + (": " + "; ".join(f"{mdw(c['date'])} {c['name']} {c['kind']}" for c in comp[:6]) if comp else "") + ".",
                       f"참고: 코스피 {mdw(k['date'])} 종가 {k['close']:,.2f}, 등락률 {R.pct(k['ratio'])}.",
                       "이 영상은 전망이 아니라 '확인할 일정' 정리이며 투자 조언이 아니다."],
             "beats": [
                 {"id": "num", "visual": {"kind": "bignum", "data": {
                     "big": f"일정 {len(macro) + len(comp)}개", "label": f"다음 주({span}) 확인할 것",
                     "sub": f"거래일 {n_trade}일" + (" · 휴장 " + ", ".join(mdw(d) for d in P["holidays"]) if P["holidays"] else "")}},
                  "brief": "결론부터: 다음 주 거래일 수와 가장 굵직한 일정 하나를 먼저 말한다.", "min": 2, "max": 3},
                 {"id": "cal", "visual": {"kind": "calendar", "data": {"title": f"다음 주 달력 · {span}", "days": cal}},
                  "brief": "달력을 월요일부터 금요일까지 한 칸씩. 일정이 없는 날은 짧게 넘어간다.", "min": 5, "max": 7}]}]
    if macro:
        items = [{"date": mdw(e["date"]), "title": e["title"],
                  "detail": e["detail"] + (f" → 한국 증시 반영 {mdw(e['reflect'])}" if e.get("reflect") else ""),
                  "tag": e["src"], "tag_color": GREY} for e in macro]
        facts = []
        for e in macro:
            facts.append(f"{mdw(e['date'])} {e['title']} — {e['detail']} (출처 {e['src']})"
                         + (f". 한국 시간으로 밤·새벽 발표라 한국 증시에 처음 반영되는 거래일은 {mdw(e['reflect'])}." if e.get("reflect") else "."))
            for key, expl in KIND_EXPLAIN.items():
                if key in e["title"]:
                    facts.append(f"용어: {expl}")
        secs.append({"id": "macro", "header": "다음 주 주요 일정", "badge": (f"{len(macro)}건", ACCENT), "chapter": "주요 일정",
                     "facts": facts, "beats": [{"id": "list", "visual": {"kind": "events", "data": {
                         "title": "주요 일정 · 공식 발표 기관 기준", "items": items}},
                         "brief": "항목마다: 날짜·무엇·어디서 발표. 용어는 한 문장 정의. 미국 발표는 한국 증시 반영일을 꼭 짚는다.",
                         "min": 2 * len(items) + 1, "max": 3 * len(items) + 1}]})
    if comp:
        items = [{"date": mdw(c["date"]), "title": f"{c['name']} · {c['kind']}",
                  "detail": f"DART '{c['title']}' ({c['rcept'][4:6]}/{c['rcept'][6:]} 접수)", "tag": "DART",
                  "tag_color": GREEN} for c in comp[:5]]
        secs.append({"id": "company", "header": "다음 주 기업 일정", "badge": (f"{len(comp)}건", GREEN),
                     "chapter": "기업 일정", "facts": [
                         *[f"{mdw(c['date'])} {c['name']} {c['kind']} — DART '{c['title']}' 공시({c['rcept'][4:6]}/{c['rcept'][6:]} 접수) 원문에 적힌 날짜."
                           for c in comp],
                         "대상: 이번 주 상따도감이 다룬 종목과 대형주 워치리스트. 모든 상장사를 본 것은 아니다."],
                     "beats": [{"id": "list", "visual": {"kind": "events", "data": {
                         "title": "기업 일정 · DART 공시 원문 기준", "items": items}},
                         "brief": "항목마다 날짜·회사·일정 종류·출처. 대상 범위가 제한적이라는 점을 마지막에 한 문장.",
                         "min": len(items) + 1, "max": 2 * len(items) + 1}]})
    if P["news"]:
        secs.append({"id": "news", "header": "증권가가 보는 변수", "badge": ("주간 전망 기사", GREY), "chapter": "전망 기사 속 변수",
                     "facts": [f"({n['office']}, {mdw(n['date'])}) 기사 제목: {n['title']}" for n in P["news"]]
                     + ["기사는 제목만 확인했다 — 제목에 있는 변수(키워드)만 전하고, 전망 수치를 우리 말로 옮기지 않는다."],
                     "beats": [{"id": "list", "visual": {"kind": "news", "data": {"title": "주간 증시 전망 기사", "items": [
                         {"office": n["office"], "time": mdw(n["date"]), "title": n["title"]} for n in P["news"][:3]]}},
                         "brief": "기사마다 '매체명은 ~에 주목한다고 보도했다' 형식으로 제목 속 변수만. 전망치 인용 금지.",
                         "min": len(P["news"][:3]) + 1, "max": 2 * len(P["news"][:3]) + 1}]})
    tw = P["this_week"]
    if tw:
        secs.append({"id": "check", "header": "이번 주 판정 종목 체크", "badge": ("다음 주 확인", ACCENT), "chapter": "판정 종목 체크",
                     "facts": [f"{s['name']}: 사건일 {mdw(s['event'])} {R.pct(s['ratio'])}, 판정 {s['verdict']}. 다음 주 새 공시가 나오는지 확인."
                               for s in tw] + ["판정은 '그날 공시로 설명되는가'이며, 후속 흐름은 다음 주 토요일 영상에서 기록으로 확인한다."],
                     "beats": [{"id": "list", "visual": {"kind": "bullets", "data": {"title": "이번 주 판정 종목 · 다음 주 확인", "items": [
                         f"{s['name']} (판정 {s['verdict']}): 새 공시 여부" for s in tw[:4]] + ["후속 흐름: 다음 주 토요일 영상"]}},
                         "brief": "종목마다 한 문장. 매매 신호가 아니라 확인 목록이라는 점을 분명히.", "min": len(tw[:4]) + 1,
                         "max": len(tw[:4]) + 3}]})
    prep = []
    if P["holidays"]:
        prep.append("휴장일: " + ", ".join(mdw(d) for d in P["holidays"]))
    us = [e for e in macro if e.get("reflect")]
    if us:
        prep.append("미국 발표 → 한국 반영일: " + ", ".join(f"{e['title'].replace('미국 ', '')} {mdw(e['reflect'])}" for e in us))
    prep.append("기업 일정은 DART 공시 원문 날짜로 재확인")
    prep.append("토요일: 이번 주 판정 종목 후속 기록")
    secs.append({"id": "prep", "header": "다음 주 준비 체크리스트", "badge": ("요약", ACCENT), "chapter": "준비 체크리스트",
                 "facts": prep + ["매매 판단은 각자 책임이며 이 목록은 확인용이다."],
                 "beats": [{"id": "list", "visual": {"kind": "bullets", "data": {"title": "다음 주 준비 체크리스트", "items": prep}},
                            "brief": "체크리스트를 한 항목씩 짧게 정리.", "min": len(prep) + 1, "max": len(prep) + 2}]})
    secs.append({"id": "close", "header": "", "badge": None, "chapter": "", "facts": ["마지막 고정 멘트: '투자 조언이 아니라 공시 기반 정리입니다.'"],
                 "beats": [{"id": "cl", "visual": {"kind": "closing", "data": {"line1": "투자 조언 아님, 공시 기반 정리", "line2": "상따도감"}},
                            "brief": "다음 주 평일 Shorts와 토요일 정리 안내 한 문장 + 마지막 문장은 반드시 '투자 조언이 아니라 공시 기반 정리입니다.'",
                            "min": 2, "max": 3}]})
    return secs


def make_title(P):
    top = next((e for e in P["macro"] if e["kind"] == "earnings" and "마이크론" in e["title"]), None) or         next((e for e in P["macro"] if e["kind"] in ("macro", "earnings")), None)
    comp = P["company"][0] if P["company"] else None
    span = f"{md(P['mon'])}~{md(P['fri'])}"
    bits = []
    if top:
        bits.append(f"{top['title'].replace('미국 ', '美 ')} {mdw(top['date'])}")
    if comp:
        bits.append(f"{comp['name']} {comp['kind']}")
    head = " · ".join(bits) or "다음 주 증시 일정"
    t1 = f"다음 주 증시 일정 {span} | {head}"
    t2 = f"{head}, 다음 주 주식 체크리스트 ({span})"
    return [t[:95] for t in (t1, t2)]


def make_thumb(P, path):
    from PIL import Image, ImageDraw
    Wd, Hd = 1280, 720
    im = Image.new("RGB", (Wd, Hd), R.BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, Wd, 12), fill=ACCENT)
    R._t(d, (Wd / 2, 130), f"다음 주 {md(P['mon'])}~{md(P['fri'])}", 88, WHITE, anchor="mm", path=R.F_BRAND)
    top = [e for e in P["macro"] if e["kind"] in ("macro", "earnings")][:2]
    lines = [f"{mdw(e['date'])} {e['title'].replace('미국 ', '美 ')}" for e in top] or ["증시 일정 체크"]
    y = 300
    for ln in lines:
        R._t(d, (Wd / 2, y), ln, R._fit(ln, R.F_BRAND, 1180, 110, 60), ACCENT, anchor="mm", path=R.F_BRAND)
        y += 150
    if P["holidays"]:
        R._t(d, (Wd / 2, 590), "휴장 " + ", ".join(mdw(x) for x in P["holidays"]), 56, RED, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 670), "상따도감 · 다음 주 체크리스트", 34, GREY, anchor="mm")
    im.save(path)


def make_description(P, meta):
    lines = [f"다음 주({md(P['mon'])}~{md(P['fri'])}) 확인할 거시 일정·기업 일정·판정 종목 체크리스트.",
             "전망이 아니라 공식 일정 정리입니다. 투자 조언 아님.", "", "📌 챕터", *meta["chapters"], "",
             "📅 일정 출처: 연준(federalreserve.gov), 미 노동통계국(bls.gov), 한국은행, 산업통상부, 한국거래소, DART"]
    if P["news"]:
        lines.append("📰 참고 기사: " + ", ".join(dict.fromkeys(n["office"] for n in P["news"])))
    lines += ["특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "", "#주식 #코스피 #증시일정"]
    return "\n".join(lines)


def run(sun, send=True, facts_only=False):
    P = collect(sun)
    if facts_only:
        return P
    # ★2026-09-27 사용자 확정 포맷: 일정 → 연결 종목 → 유형 판정 → 첫 거래일 확인 (stock_preview_fmt.py)
    import stock_preview_fmt as FMT
    secs = FMT.build_sections(P)
    out_mp4 = os.path.join(sv.OUT, sun.isoformat(), f"상따도감_다음주증시대비_{sun.isoformat()}.mp4")
    job = E.Job(P["work"], out_mp4, kind="일요일 다음 주 증시 대비", length="10~12분")
    meta = job.build(secs)
    thumb = os.path.splitext(out_mp4)[0] + "_thumb.png"
    FMT.make_thumb(P, thumb)
    pkg = {"kind": "preview", "mp4": out_mp4, "thumb": thumb, "titles": FMT.make_title(P),
           "description": FMT.make_description(P, meta), "total_sec": meta["total_sec"], "chapters": meta["chapters"]}
    if meta["total_sec"] < 540:
        log(f"  ⚠ 길이 {meta['total_sec']:.0f}초 — 일정이 적은 주. extra_events.json에 확인된 일정을 더 넣으면 늘어난다")
    json.dump(pkg, open(os.path.splitext(out_mp4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if send:
        import stock_lf_publish as PB
        PB.offer(pkg)
    return pkg


if __name__ == "__main__":
    for s_ in (sys.stdout, sys.stderr):
        try:
            s_.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="일요일 날짜 YYYY-MM-DD (기본: 오늘)")
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--facts-only", action="store_true")
    a = ap.parse_args()
    sun = datetime.date.fromisoformat(a.date) if a.date else datetime.date.today()
    if sun.weekday() != 6:
        sun = sun + datetime.timedelta(days=(6 - sun.weekday()) % 7)
    try:
        res = run(sun, send=not a.no_send, facts_only=a.facts_only)
    except Exception as e:  # noqa: BLE001  ★2026-10-22 10/17·10/18 롱폼이 조용히 죽어 아무도 몰랐다
        import traceback
        traceback.print_exc()
        if not a.no_send:
            sv.send(f"⚠️ 일요일 다음 주 증시 대비 롱폼 제작 실패: {sv.esc(str(e)[:300])}")
        raise
    if a.facts_only:
        for e in res["macro"]:
            print(e["date"], e["title"], e.get("reflect"))
        for c in res["company"]:
            print(c)
        for n in res["news"]:
            print(n)
