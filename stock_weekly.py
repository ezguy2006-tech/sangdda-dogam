# -*- coding: utf-8 -*-
"""상따도감 토요일 롱폼 — 한 주 정리 (판정법 3단계 적용 + 지난주 판정 후속).

  python stock_weekly.py                 # 이번 토요일 기준 제작(대본→TTS→영상) 후 텔레그램 승인 대기
  python stock_weekly.py --date 2026-09-26 --no-send
  python stock_weekly.py --facts-only    # 팩트만 모아 보기

소재: 그 주(월~금)에 '실제로 유튜브에 올라간' 상따도감 Shorts (업로드 목록 ↔ plan.json 제목 대조).
새 취재는 하지 않는다 — Shorts 소재에 공식 시세·DART 일주일치 재조회·공시 원문 요약만 더한다.
판정 기준은 Shorts와 똑같다: "이 움직임, 그날 공시로 설명되는가" (O/△/X). 매매 권유·낙인·인과 단정 금지.
"""
import argparse
import datetime
import glob
import io
import json
import os
import re
import sys
import zipfile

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
import pipeline  # noqa: E402

log = sv.log
GREEN, RED, ACCENT, WHITE, GREY = R.GREEN, R.RED, R.ACCENT, R.WHITE, R.GREY
ud, pct = R.up_down_color, R.pct
WEEKS_DIR = os.path.join(L.LF_WORK, "weeks")
os.makedirs(WEEKS_DIR, exist_ok=True)
WDN = "월화수목금토일"

O_TITLE = re.compile(r"공급계약|판매.?공급|수주|영업\(잠정\)|잠정실적|양수|양도|합병|인수|최대주주변경|무상증자|자기주식취득|유상증자|신규시설"
                     # ★2026-10-09: 악재성 거래소 조치도 '그날 움직임을 설명하는 공시'다(빅텐츠 -14%: 매매거래정지·실질심사)
                     r"|매매거래정지|상장적격성|불성실공시|관리종목|감사의견|횡령|배임|회생절차|부도|상장폐지")
O_EXCLUDE = re.compile(r"예고|안내공시\)|정정|소유상황|소유주식변동|대량보유")   # 실적 '예고'·정정·지분 보고는 설명 공시 아님


def md(d):
    d = d if isinstance(d, datetime.date) else datetime.date.fromisoformat(d)
    return f"{d.month}/{d.day}"


def mdw(d):
    d = d if isinstance(d, datetime.date) else datetime.date.fromisoformat(d)
    return f"{d.month}/{d.day}({WDN[d.weekday()]})"


def eok(n):
    return f"약 {n / 10000:.1f}조 원" if n >= 10000 else f"약 {n:,}억 원"


# ─────────────────────────────────────────────────────────
# 1) 이번 주 업로드된 Shorts 찾기
# ─────────────────────────────────────────────────────────
def _norm(s):
    return re.sub(r"[\s#]", "", (s or "")).split("#")[0]


def uploaded_videos(since, until):
    """상따도감 채널 업로드 목록 [(videoId, title, publishedAt KST date)]. 실패하면 None."""
    try:
        import youtube_upload as Y
        from googleapiclient.discovery import build
        yt = build("youtube", "v3", credentials=Y._get_credentials(interactive=False, channel=sv.CHANNEL))
        up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0][
            "contentDetails"]["relatedPlaylists"]["uploads"]
        r = yt.playlistItems().list(part="snippet,contentDetails", playlistId=up, maxResults=50).execute()
        out = []
        for it in r["items"]:
            ts = datetime.datetime.fromisoformat(it["snippet"]["publishedAt"].replace("Z", "+00:00"))
            kst = (ts + datetime.timedelta(hours=9)).date()
            if since <= kst <= until:
                out.append((it["contentDetails"]["videoId"], it["snippet"]["title"], kst))
        return out
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 업로드 목록 조회 실패({str(e)[:80]}) — 제작된 plan.json 전부 사용")
        return None


def week_shorts(mon, fri):
    vids = uploaded_videos(mon, fri + datetime.timedelta(days=1))
    specs = []
    for day in MC.trading_days(mon, fri):
        for p in sorted(glob.glob(os.path.join(sv.OUT, day.isoformat(), "*.plan.json"))):
            d = json.load(open(p, encoding="utf-8"))
            plan, mat = d.get("plan") or {}, d.get("material") or {}
            if not mat.get("code"):
                continue
            title = sv.build_title(plan)[0]
            vid = None
            if vids is not None:
                hit = [v for v in vids if _norm(v[1]).startswith(_norm(title)[:14]) or _norm(title) in _norm(v[1])]
                if not hit:
                    log(f"  - 업로드 안 된 Shorts 제외: {title}")
                    continue
                vid = hit[0][0]
            specs.append({"code": mat["code"], "name": mat["name"], "event": day.isoformat(), "plan_path": p,
                          "short_id": vid, "short_title": title, "is_major": bool(mat.get("is_major")),
                          "trade_amount": int(mat.get("trade_amount") or 0), "news": mat.get("news") or [],
                          "accum_upper": mat.get("accum_upper"), "verdict_short": plan.get("verdict")})
    # 같은 종목이 두 번이면 먼저 다룬 날 하나만
    seen, out = set(), []
    for s in specs:
        if s["code"] in seen:
            continue
        seen.add(s["code"])
        out.append(s)
    return out


# ─────────────────────────────────────────────────────────
# 2) 종목 팩트 (공식 시세 + DART 일주일치 + 공시 원문 요약)
# ─────────────────────────────────────────────────────────
def dart_range(code, bgn, end):
    key = pipeline.CFG.get("DART_API_KEY", "").strip()
    corp = T._load_corp_map().get(code)
    if not key or not corp:
        return None
    r = requests.get(f"{T.DART_API}/list.json", params={
        "crtfc_key": key, "corp_code": corp["corp_code"], "bgn_de": bgn.strftime("%Y%m%d"),
        "end_de": end.strftime("%Y%m%d"), "page_count": 50}, timeout=20)
    d = r.json()
    if d.get("status") == "013":
        return []
    if d.get("status") != "000":
        return None
    return [{"date": it["rcept_dt"], "title": " ".join(it["report_nm"].split()), "filer": it["flr_nm"],
             "rcept_no": it["rcept_no"]} for it in d.get("list") or []]


EXTRACT_PROMPT = """아래는 DART 공시 원문을 평문으로 바꾼 것이다. 투자자가 알아야 할 핵심 사실을 3~5줄로 뽑아라.
규칙: 원문에 있는 숫자·이름·날짜만 쓴다. 원문 표기 그대로 옮긴다. 해석·전망·평가 금지. 각 줄 60자 이내.
출력 JSON: {{"facts": ["...", "..."]}}

공시 제목: {title}
원문:
{text}"""


def disclosure_facts(item, cache_dir):
    path = os.path.join(cache_dir, f"disc_{item['rcept_no']}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    try:
        text = L.fetch_dart_text(item["rcept_no"])
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 공시 원문 실패({item['rcept_no']}): {str(e)[:60]}")
        return []
    digits = re.sub(r"[,\s]", "", text)
    facts = []
    for _ in range(2):
        data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent",
                                  {"contents": [{"parts": [{"text": EXTRACT_PROMPT.format(
                                      title=item["title"], text=text[:6000])}]}],
                                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1}})
        try:
            cand = json.loads(data["candidates"][0]["content"]["parts"][0]["text"]).get("facts", [])
        except Exception:  # noqa: BLE001
            continue
        # 원문에 없는 숫자가 든 줄은 버린다
        facts = [f for f in cand if all(n.replace(",", "") in digits for n in re.findall(r"\d[\d,.]*\d|\d", f))]
        if facts:
            break
    json.dump(facts, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return facts


def _humanize(facts):
    return [human_won(f) for f in facts]


def human_won(text):
    """'1,074,219,374,798원' → '1조 742억 원(1,074,219,374,798원)' — 큰 금액은 코드가 읽기 쉬운 단위로 바꾼다
    (LLM이 직접 환산하면 '숫자를 만든' 셈이라 검증이 안 된다)."""
    def conv(m):
        n = int(m.group(1).replace(",", ""))
        if n < 100_000_000:
            return m.group(0)
        jo, rest = divmod(n, 10 ** 12)
        eok_ = rest // 10 ** 8
        s = (f"{jo}조 " if jo else "") + (f"{eok_:,}억 " if eok_ else "")
        return f"약 {s.strip()} 원({m.group(1)}원)"
    return re.sub(r"(\d{1,3}(?:,\d{3}){2,})\s?원", conv, text)


def judge(disc, event, ledger_mark=None):
    ev = datetime.date.fromisoformat(event)
    day_keys = {ev.strftime("%Y%m%d"), MC.prev_trading_day(ev).strftime("%Y%m%d")}
    day = [x for x in disc if x["date"] in day_keys]
    before = [x for x in disc if x["date"] < min(day_keys)]
    after = [x for x in disc if x["date"] > ev.strftime("%Y%m%d")]
    if ledger_mark in ("O", "△", "X"):
        mark = ledger_mark
    elif day:
        mark = "O" if any(O_TITLE.search(x["title"]) and not O_EXCLUDE.search(x["title"]) for x in day) else "△"
    elif before:
        mark = "△"
    else:
        mark = "X"
    why_override = None
    if mark == "△" and day and all(re.search(r"소유상황보고|소유주식변동|대량보유", x["title"]) for x in day):
        why_override = "당일 공시는 지분 변동 보고뿐 — 움직임을 설명하지 않음"
    if why_override:
        why = why_override
    elif mark == "O":
        why = "사건 당일 DART 공시로 움직임이 설명됨"
    elif mark == "△":
        why = ("당일 공시는 있으나 움직임 설명엔 부족" if day else "당일 공시 없음 · 직전 공시만 있음 — 인과 미확인")
    else:
        why = "사건 전후 7일 공시 0건 — 이유 미확인"
    return mark, why, day, before, after


def stock_facts(spec, fri, cache_dir):
    rows = L.fetch_official_prices(spec["code"], 40)
    ev_i = next((i for i, r in enumerate(rows) if r["date"] == spec["event"]), None)
    if ev_i is None:
        raise RuntimeError(f"{spec['name']} {spec['event']} 시세 없음")
    er = rows[ev_i]
    prev_close = er["close"] - er["chg"]
    trading = [r for r in rows if r["vol"] > 0]
    t_ev = next(i for i, r in enumerate(trading) if r["date"] == spec["event"])
    prior = [r["vol"] for r in trading[max(0, t_ev - 20):t_ev]]
    ce = min(14, t_ev)
    after = [r for r in rows[ev_i + 1:] if r["date"] <= fri.isoformat()]
    ev = datetime.date.fromisoformat(spec["event"])
    disc = dart_range(spec["code"], ev - datetime.timedelta(days=7), fri) or []
    led = {(x["code"], x["date"]): x for x in _ledger()}.get((spec["code"], spec["event"]))
    mark, why, day, before, aft = judge(disc, spec["event"], (led or {}).get("verdict") or spec.get("verdict_short"))
    # 임원·주요주주 지분 보고, 대량보유 보고 같은 정기성 공시는 요약하지 않는다(제목만 언급)
    routine = re.compile(r"소유상황보고|소유주식변동|대량보유|기업설명회|정정신고|기재정정")
    key_disc = [x for x in (day or before) if not routine.search(x["title"])][:2]
    details = [{"title": x["title"], "date": x["date"], "facts": _humanize(disclosure_facts(x, cache_dir))}
               for x in key_disc]
    # ★2026-10-09: 사건일 이후에 나온 기사는 그날의 재료로 세지 않는다(포스코퓨처엠 10/6 급등 ↔ 10/9 기사 사례)
    ev_key = spec["event"].replace("-", "")
    news_before = [n for n in spec["news"] if str(n.get("datetime", ""))[:8] <= ev_key]
    later_news = [n for n in spec["news"] if str(n.get("datetime", ""))[:8] > ev_key]
    mat_news, other_news = T.classify_news(spec["name"], news_before)
    return {
        **{k: spec[k] for k in ("code", "name", "event", "short_id", "short_title", "is_major")},
        "ratio": er["ratio"], "close": er["close"],
        "high_ratio": round((er["high"] - prev_close) / prev_close * 100, 2),
        "low_ratio": round((er["low"] - prev_close) / prev_close * 100, 2),
        "vol": er["vol"], "vol_mult": round(er["vol"] / (sum(prior) / len(prior)), 1) if prior else None,
        "trade_eok": spec["trade_amount"] // 100_000_000,
        "chart_rows": trading[t_ev - ce:], "chart_ev": ce,
        "after": [{"date": r["date"], "ratio": r["ratio"], "close": r["close"]} for r in after],
        "after_cum": round((after[-1]["close"] - er["close"]) / er["close"] * 100, 1) if after else None,
        "disc": disc, "day_disc": day, "before_disc": before, "after_disc": aft, "details": details,
        "mat_news": mat_news, "other_news": other_news,
        "later_mat": T.classify_news(spec["name"], later_news)[0][:2], "verdict": mark, "why": why,
        "glossary": T.glossary_for(disc),
    }


def _ledger():
    try:
        return json.load(open(T.VERDICT_LEDGER, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


# ─────────────────────────────────────────────────────────
# 3) 지난주 판정 후속
# ─────────────────────────────────────────────────────────
def seed_prev_week():
    """첫 주(2026-09-19 롱폼)는 판정표가 코드 밖(stock_lf_story.VERDICT)에 있었다 — 한 번만 옮겨 둔다."""
    p = os.path.join(WEEKS_DIR, "2026-09-19.json")
    if os.path.exists(p):
        return
    try:
        import stock_lf_story as S
        F = json.load(open(os.path.join(L.LF_WORK, "facts.json"), encoding="utf-8"))
        stocks = [{"name": s["name"], "code": s["code"], "event": s["event_date"], "close": s["event"]["close"],
                   "ratio": s["event"]["ratio"], "verdict": S.VERDICT[s["name"]][0]} for s in F["stocks"]]
        json.dump({"saturday": "2026-09-19", "stocks": stocks}, open(p, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 첫 주 판정표 이관 실패: {str(e)[:80]}")


def prev_week_followup(sat, fri):
    seed_prev_week()
    p = os.path.join(WEEKS_DIR, (sat - datetime.timedelta(days=7)).isoformat() + ".json")
    if not os.path.exists(p):
        return None
    prev = json.load(open(p, encoding="utf-8"))
    out = []
    for s in prev["stocks"]:
        try:
            rows = [r for r in L.fetch_official_prices(s["code"], 20) if r["date"] <= fri.isoformat()]
        except Exception:  # noqa: BLE001
            continue
        now = rows[-1]
        out.append({**s, "now_close": now["close"], "now_date": now["date"],
                    "chg": round((now["close"] - s["close"]) / s["close"] * 100, 1)})
    return {"saturday": prev["saturday"], "stocks": out}


# ─────────────────────────────────────────────────────────
# 4) 시장
# ─────────────────────────────────────────────────────────
def market_facts(mon, fri):
    def one(sym):
        rows = L.fetch_index(sym, 15)
        wk = [r for r in rows if mon.isoformat() <= r["date"] <= fri.isoformat()]
        prev = [r for r in rows if r["date"] < mon.isoformat()][-1]
        return {"days": wk, "prev_close": prev["close"], "prev_date": prev["date"],
                "week_pct": round((wk[-1]["close"] / prev["close"] - 1) * 100, 2)}
    return {"kospi": one("KOSPI"), "kosdaq": one("KOSDAQ")}


# ─────────────────────────────────────────────────────────
# 5) 스토리보드
# ─────────────────────────────────────────────────────────
VC = {"O": GREEN, "△": ACCENT, "X": RED}


def vis_table(stocks, title):
    rows, colors = [], []
    for s in stocks:
        key_d = [x for x in s["day_disc"] if O_TITLE.search(x["title"]) and not O_EXCLUDE.search(x["title"])] or s["day_disc"]
        key_d = sorted(key_d, key=lambda x: 0 if re.search(r"매매거래정지|관리종목|상장폐지|최대주주변경|공급계약|잠정", x["title"]) else 1)
        day = re.sub(r"\s*\(.*$", "", key_d[0]["title"])[:10] if key_d else "없음"
        rows.append([s["name"], md(s["event"]), pct(s["ratio"]), day, f"{len(s['disc'])}건", s["verdict"]])
        colors.append([WHITE, GREY, ud(s["ratio"]), WHITE, GREY, VC[s["verdict"]]])
    return {"kind": "table", "data": {"title": title, "cols": ["종목", "사건일", "등락률", "당일 공시", "7일 공시", "판정"],
                                      "xs": [50, 400, 590, 830, 1230, 1500], "rows": rows, "colors": colors, "hl": None}}


def stock_section(s):
    e = s
    beats = []
    B_ = lambda id_, vis, brief, mn, mx: beats.append({"id": id_, "visual": vis, "brief": brief, "min": mn, "max": mx})  # noqa: E731
    B_("r", {"kind": "chart", "data": {
        "rows": s["chart_rows"], "event_idx": s["chart_ev"],
        "title": f"{s['name']} 일봉 · 최근 {len(s['chart_rows'])}거래일 (공식 시세)",
        "callout": f"{mdw(s['event'])} {pct(s['ratio'])}",
        "side": [("당일 등락률(공식)", pct(s["ratio"]), ud(s["ratio"])), ("거래대금", eok(s["trade_eok"]), WHITE),
                 ("거래량 (20일 평균 대비)", f"{s['vol_mult']}배" if s["vol_mult"] else "-", ACCENT)]}},
       "결과 한 줄로 시작: 사건일과 공식 등락률, 종가. " + ("이 종목을 이번 주 Shorts에서 다뤘다는 것. " if s.get("short_id") else "")
       + "차트에서 사건일 앞 흐름도 한 문장.", 2, 3)
    B_("n", {"kind": "stats", "data": {"title": f"{s['name']} · {mdw(s['event'])} 하루", "tiles": [
        {"label": "등락률", "value": pct(s["ratio"]), "color": ud(s["ratio"]), "sub": f"종가 {s['close']:,.0f}원"},
        {"label": "장중 범위", "value": f"{s['low_ratio']:+.1f}~{s['high_ratio']:+.1f}%", "color": WHITE,
         "sub": "전일 종가 대비"},
        {"label": "거래량", "value": f"{s['vol_mult']}배" if s["vol_mult"] else "-", "color": ACCENT,
         "sub": "직전 20일 평균 대비"},
        {"label": "거래대금", "value": eok(s["trade_eok"]).replace("약 ", ""), "color": WHITE, "sub": "당일"}]}},
       "등락률은 앞에서 말했으니 반복하지 말고 장중 범위·거래량 배수·거래대금만. 배수가 크다는 건 관심이 쏠렸다는 사실까지만.", 3, 4)
    items = [{"date": md(datetime.date(int(x["date"][:4]), int(x["date"][4:6]), int(x["date"][6:]))),
              "title": x["title"]} for x in (s["day_disc"] + s["before_disc"])[:5]]
    B_("d", {"kind": "disclosure", "data": {
        "query": f"{s['name']} · 사건일 7일 전 ~ 금요일", "items": items, "empty_label": "공시 0건",
        "footer": (f"사건 당일·전 거래일 접수 {len(s['day_disc'])}건 · 그 전 {len(s['before_disc'])}건"
                   + (f" · 사건 뒤 {len(s['after_disc'])}건" if s["after_disc"] else ""))}},
       "1단계 공시: 당일(사건일·전 거래일) 공시와 그 전 공시를 구분해서. 없으면 '0건' 자체를 분명히."
       + (" 공시 제목에 나온 용어가 어려우면 팩트시트의 용어 정의를 한 문장으로." if s["glossary"] else ""), 2, 4)
    for i, dt in enumerate(s["details"][:2]):
        if dt["facts"]:
            B_(f"k{i}", {"kind": "bullets", "data": {"title": f"{dt['title']} (DART 원문)", "numbered": False,
                                                    "items": dt["facts"][:5]}},
               "공시 원문에서 뽑은 사실을 화면 순서대로 한 줄씩. 원문 표현 그대로, 해석·전망 금지.", 4, 6)
    if s["mat_news"]:
        B_("c", {"kind": "news", "data": {"title": f"{s['name']} · 재료 기사", "items": [
            {"office": n["office"], "time": (n.get("datetime") or "")[:10], "title": n["title"],
             "tag": "/".join(n["cats"]), "tag_color": GREEN} for n in s["mat_news"][:3]]}},
           "3단계 뉴스: 재료 기사(수주·계약·실적·증자·최대주주변경)만. 출처를 밝히고 보도 내용만.", 2, 3)
    else:
        B_("c", {"kind": "bullets", "data": {"title": "3단계 · 재료 기사 확인", "numbered": False, "items": [
            "수주·계약·실적·증자·최대주주변경 기사: 0건",
            f"그 밖의 시세·전망·테마 기사: {s['other_news']}건 (세지 않음)"]}},
           "3단계 뉴스: 재료 기사 0건. 시세·전망 기사는 재료로 세지 않는다는 기준을 한 번.", 2, 3)
    if s["after"]:
        pts = [(f"{md(s['event'])} 사건일", s["close"], None)] + [
            (mdw(a["date"]), a["close"], a["ratio"]) for a in s["after"]]
        B_("a", {"kind": "followup", "data": {"title": f"{s['name']} · 사건일 이후 종가 흐름", "points": pts,
                                              "summary": f"사건일 종가 대비 {pct(s['after_cum'], 1)}",
                                              "summary_color": ud(s["after_cum"]), "sub": "종가 기준 · 공식 등락률"}},
           "사건일 이후 흐름을 점 순서대로 한 점씩. 이유는 말하지 말고 숫자만.", 2, 3)
    B_("v", {"kind": "stamp", "data": {"mark": s["verdict"], "question": "이 움직임, 그날 공시로 설명되나?",
                                       "answer": s["why"]}},
       f"판정 {s['verdict']}(말로는 O=동그라미, △=세모, X=엑스). 판정 + 이유 한 문장씩. 판정 기호는 말로(동그라미·세모·엑스).", 2, 2)
    facts = [
        f"종목 {s['name']}({s['code']}), 사건일 {mdw(s['event'])}, 공식 등락률 {pct(s['ratio'])}, 종가 {s['close']:,.0f}원.",
        f"장중 범위: 전일 종가 대비 {s['low_ratio']:+.2f}% ~ {s['high_ratio']:+.2f}%.",
        (f"거래량 {s['vol']:,}주 = 직전 20거래일 평균의 {s['vol_mult']}배." if s["vol_mult"] else "거래량 배수 계산 불가."),
        f"거래대금 {eok(s['trade_eok'])}.",
        f"DART(사건일 7일 전~금요일) 공시 {len(s['disc'])}건: " + ("; ".join(
            f"[{x['date'][4:6]}/{x['date'][6:]}] {x['title']}" for x in s["disc"][:8]) or "없음"),
        f"사건 당일·전 거래일 공시 {len(s['day_disc'])}건, 그 전 {len(s['before_disc'])}건, 사건 뒤 {len(s['after_disc'])}건.",
    ]
    for dt in s["details"]:
        facts += [f"[{dt['title']} 원문] {f}" for f in dt["facts"]]
    facts += [f"재료 기사: ({n['office']}) {n['title']} — {n['body'][:150]}" for n in s["mat_news"][:3]]
    facts.append(f"재료가 아닌 기사 {s['other_news']}건은 세지 않음.")
    for n in s.get("later_mat") or []:
        d8 = str(n.get("datetime", ""))[:8]
        facts.append(f"참고 — 사건일 이후({d8[4:6]}/{d8[6:8]})에 나온 보도라 그날의 재료로 세지 않음: ({n['office']}) {n['title']}")
    if any("기재정정" in x["title"] for x in s["day_disc"]):
        facts.append("당일 공시 중 기재정정은 기존 공시의 내용을 고친 것이다. 정정 내용(무엇을 고쳤는지)은 이 영상에서 확인하지 못했다 — 추측하지 말 것.")
    facts += [f"용어: {g}" for g in s["glossary"]]
    if s["after"]:
        facts.append("사건일 이후 공식 등락률: " + ", ".join(f"{mdw(a['date'])} {pct(a['ratio'])}" for a in s["after"])
                     + f". 사건일 종가 대비 {pct(s['after_cum'], 1)}(종가 기준 약).")
    facts.append(f"판정 {s['verdict']}: {s['why']}. 판정 기준은 '그날 공시로 설명되는가' 하나뿐이며 종목의 좋고 나쁨이 아니다.")
    if s["is_major"]:
        facts.append("대형주는 공시 없이 시장과 함께 움직이는 경우가 흔하다(일반적 사실).")
    return {"id": f"s_{s['code']}", "header": s["name"], "badge": (f"판정 {s['verdict']} · {pct(s['ratio'])}", VC[s["verdict"]]),
            "chapter": f"{s['name']} — 판정 {s['verdict']}", "facts": facts, "beats": beats}


def build_sections(W):
    stocks, mk, fu = W["stocks"], W["market"], W["followup"]
    n, o = len(stocks), sum(1 for s in stocks if s["verdict"] == "O")
    tri = sum(1 for s in stocks if s["verdict"] == "△")
    x = n - o - tri
    days = W["trading_days"]
    span = f"{md(days[0])}~{md(days[-1])}"
    holi = [d for d in MC.KRX_HOLIDAYS if W["mon"] <= d <= W["fri"]]
    secs = []
    secs.append({"id": "hook", "header": f"이번 주 급등주 {n}개 판정", "badge": (f"O {o} · △ {tri} · X {x}", ACCENT),
                 "chapter": "결론", "facts": [
                     f"이번 주({span}, 거래일 {len(days)}일) {W.get('source_label', '상따도감 Shorts로 다룬 종목')} {n}개: " + ", ".join(s["name"] for s in stocks) + ".",
                     f"판정법 3단계(공시·거래 규모·뉴스)로 다시 확인한 결과: O {o}개, △ {tri}개, X {x}개.",
                     "O = 그날 공시로 움직임이 설명됨, △ = 공시는 있지만 설명엔 부족하거나 직전 공시만 있음, X = 공시 0건.",
                     *(["이번 주 휴장일: " + ", ".join(mdw(d) for d in sorted(holi)) + "."] if holi else []),
                     "채널 원칙: 투자 조언이 아니라 공시 기반 정리."],
                 "beats": [
                     {"id": "num", "visual": {"kind": "bignum", "data": {
                         "big": f"{n}개 중 O {o}개", "label": "그날 공시로 움직임이 설명된 종목",
                         "sub": f"이번 주 {span} · 판정법 3단계 재확인"}},
                      "brief": "결론부터. 몇 개 중 몇 개가 공시로 설명됐는지 한 방에. 변명·인사 없이. O·△·X 뜻을 한 문장.", "min": 3, "max": 4},
                     {"id": "table", "visual": vis_table(stocks, f"이번 주 다룬 {n}종목 · 판정표"),
                      "brief": "표를 위에서 아래로 한 종목씩: 이름, 등락률, 판정. 마지막에 첫 종목부터 본다고 연결.",
                      "min": n + 1, "max": n + 2}]})
    k = mk["kospi"]
    secs.append({"id": "market", "header": "이번 주 코스피", "badge": (f"주간 {pct(k['week_pct'])}", ud(k["week_pct"])),
                 "chapter": "이번 주 코스피 1분", "facts": [
                     "코스피 일별(공식): " + ", ".join(f"{mdw(r['date'])} {pct(r['ratio'])} 종가 {r['close']:,.2f}" for r in k["days"]) + ".",
                     f"직전 거래일({mdw(k['prev_date'])}) 종가 {k['prev_close']:,.2f} 대비 주간 {pct(k['week_pct'])}.",
                     "코스닥 일별(공식): " + ", ".join(f"{mdw(r['date'])} {pct(r['ratio'])}" for r in mk["kosdaq"]["days"])
                     + f". 주간 {pct(mk['kosdaq']['week_pct'])}.",
                     *(["휴장: " + ", ".join(mdw(d) for d in sorted(holi))] if holi else [])],
                 "beats": [{"id": "bars", "visual": {"kind": "market", "data": {
                     "title": f"코스피 일별 등락률 (공식) · {span}",
                     "days": [(mdw(r["date"]), r["ratio"], r["close"]) for r in k["days"]], "week": k["week_pct"]}},
                     "brief": "막대를 따라 요일별로 한 막대씩, 등락률과 종가. 휴장일이 있으면 언급.",
                     "min": len(k["days"]) + 1, "max": len(k["days"]) + 3},
                     {"id": "sum", "visual": {"kind": "stats", "data": {"title": "이번 주 지수 요약 (공식)", "tiles": [
                         {"label": "코스피 주간", "value": pct(k["week_pct"]), "color": ud(k["week_pct"]),
                          "sub": f"종가 {k['days'][-1]['close']:,.0f}"},
                         {"label": "코스닥 주간", "value": pct(mk["kosdaq"]["week_pct"]), "color": ud(mk["kosdaq"]["week_pct"]),
                          "sub": f"종가 {mk['kosdaq']['days'][-1]['close']:,.0f}"},
                         {"label": "코스피 최대 상승일" if max(r["ratio"] for r in k["days"]) > 0 else "하락폭 가장 작은 날", "value": pct(max(r["ratio"] for r in k["days"])), "color": GREEN,
                          "sub": mdw(max(k["days"], key=lambda r: r["ratio"])["date"])},
                         {"label": "코스피 최대 하락일" if min(r["ratio"] for r in k["days"]) < 0 else "상승폭 가장 작은 날", "value": pct(min(r["ratio"] for r in k["days"])), "color": RED,
                          "sub": mdw(min(k["days"], key=lambda r: r["ratio"])["date"])}]}},
                      "brief": "타일을 왼쪽부터 하나씩. 이런 장에서 개별 종목 급등락이 눈에 띄었다는 연결 한 문장.",
                      "min": 4, "max": 6}]})
    order = sorted(stocks, key=lambda s: ({"O": 0, "△": 1, "X": 2}[s["verdict"]], -abs(s["ratio"])))
    scale = min(1.6, max(1.0, 5 / max(1, len(stocks))))     # 종목이 적은 주(휴장 등)는 종목당 분량을 늘린다
    for s in order:
        sec = stock_section(s)
        for bt in sec["beats"]:
            if bt["id"] in ("r", "n", "a") or bt["id"].startswith("k"):
                bt["min"], bt["max"] = round(bt["min"] * scale), round(bt["max"] * scale)
        secs.append(sec)
    if fu and fu["stocks"]:
        rows, colors = [], []
        for s in fu["stocks"]:
            rows.append([s["name"], md(s["event"]), s["verdict"], f"{s['close']:,.0f}", f"{s['now_close']:,.0f}", pct(s["chg"], 1)])
            colors.append([WHITE, GREY, VC.get(s["verdict"], GREY), GREY, WHITE, ud(s["chg"])])
        secs.append({"id": "follow", "header": "지난주 판정, 그 뒤", "badge": ("후속 검증", ACCENT),
                     "chapter": "지난주 판정 후속", "facts": [
                         f"지난주({fu['saturday']} 영상) 판정 종목의 사건일 종가와 {mdw(fu['stocks'][0]['now_date'])} 종가 비교(종가 기준 약):",
                         *[f"{s['name']}: 사건일 {mdw(s['event'])} 판정 {s['verdict']}, 종가 {s['close']:,.0f}원 → {s['now_close']:,.0f}원, {pct(s['chg'], 1)}."
                           for s in fu["stocks"]],
                         "판정은 '그날 공시로 설명되는가'였지 이후 주가 예측이 아니다 — 후속 흐름은 기록으로만 본다."],
                     "beats": [{"id": "tbl", "visual": {"kind": "table", "data": {
                         "title": f"지난주 판정 종목 · 사건일 종가 → {mdw(fu['stocks'][0]['now_date'])} 종가",
                         "cols": ["종목", "사건일", "판정", "사건일 종가", "현재 종가", "변화"],
                         "xs": [50, 420, 620, 820, 1150, 1480], "rows": rows, "colors": colors, "hl": None}},
                         "brief": "표를 위에서 아래로 한 종목씩 숫자만. 판정이 예측이 아니었다는 점을 마지막에 한 문장.",
                         "min": len(rows) + 1, "max": len(rows) + 2}]})
    vols = [(s["name"], s["vol_mult"]) for s in stocks if s["vol_mult"]]
    secs.append({"id": "pattern", "header": f"{n}종목 공통 패턴", "badge": (f"O {o} · △ {tri} · X {x}", ACCENT),
                 "chapter": "공통 패턴", "facts": [
                     "판정 요약: " + ", ".join(f"{s['name']} {s['verdict']}" for s in stocks) + ".",
                     "사건일 거래량 배수: " + ", ".join(f"{a} {b}배" for a, b in vols) + ".",
                     "판정법 3단계: ① 공시는 사건일 7일 전부터 본다(당일만 보면 놓친다) ② 거래 규모는 20일 평균 대비 배수로 본다 ③ 뉴스는 재료 기사(수주·계약·실적·증자·최대주주변경)만 센다.",
                     "공시가 있다고 원인이 확정되는 것도, 공시가 없다고 이유가 없는 것도 아니다."],
                 "beats": [
                     {"id": "tbl", "visual": vis_table(stocks, "이번 주 판정 다시 보기"),
                      "brief": "표를 위에서 아래로 종목당 정확히 한 문장(이름·판정·이유 한마디). 마지막에 좋은/나쁜 종목 구분이 아니라는 점 한 문장.",
                      "min": n + 1, "max": n + 2},
                     {"id": "rule", "visual": {"kind": "bullets", "data": {"title": "상따도감 판정법 3단계", "items": [
                         "공시: 사건일 7일 전부터 DART 확인", "거래 규모: 직전 20일 평균 대비 배수",
                         "뉴스: 재료 기사(수주·계약·실적·증자·최대주주)만 센다"]}},
                      "brief": "3단계를 한 항목씩, 이번 주 사례를 하나씩 붙여서(각 단계 2문장).", "min": 6, "max": 8}]})
    secs.append({"id": "next", "header": "다음 주에 확인할 것", "badge": ("내일 일요일 영상", ACCENT),
                 "chapter": "다음 주 확인", "facts": [
                     *[f"{s['name']}: 금요일까지 사건 뒤 공시 {len(s['after_disc'])}건. 다음 주 새 공시가 나오는지 확인." for s in stocks],
                     "다음 주 거시 일정·기업 일정은 내일(일요일) 영상에서 따로 정리한다.",
                     "이건 매매 신호가 아니라 확인 목록이다."],
                 "beats": [{"id": "list", "visual": {"kind": "bullets", "data": {"title": "다음 주 확인 목록", "items": [
                     f"{s['name']}: 새 공시가 나오는지" for s in order[:4]] + ["다음 주 일정: 내일 일요일 영상에서"]}},
                     "brief": "확인 목록을 한 항목씩. 매매 신호가 아니라고 분명히. 마지막 항목에서 내일 일요일 예고 영상을 안내.",
                     # ★2026-10-24: 4~6 고정이면 종목 4개×2문장+안내 1문장(9문장)이 구조적으로 통과 못 해 주간 롱폼이 멈췄다.
                     #   항목 수(종목 최대 4 + 안내 1)에 맞춰 종목당 1~2문장 + 안내·면책 몇 문장까지 허용한다.
                     "min": len(order[:4]) + 1, "max": 2 * len(order[:4]) + 2}]})
    secs.append({"id": "close", "header": "", "badge": None, "chapter": "", "facts": ["마지막 고정 멘트: '투자 조언이 아니라 공시 기반 정리입니다.'"],
                 "beats": [{"id": "cl", "visual": {"kind": "closing", "data": {"line1": "투자 조언 아님, 공시 기반 정리", "line2": "상따도감"}},
                            "brief": "구독 권유 한 문장(다음 주에도 판정한다는 취지) + 마지막 문장은 반드시 '투자 조언이 아니라 공시 기반 정리입니다.'",
                            "min": 2, "max": 3}]})
    return secs


# ─────────────────────────────────────────────────────────
# 6) 제목·설명·썸네일
# ─────────────────────────────────────────────────────────
TITLE_PROMPT = """유튜브 주간 롱폼 제목 후보 5개를 JSON으로. {{"titles": ["...", ...]}}
규칙: 30~45자. 구체 종목명 + 그 종목에 일어난 사건(숫자 하나)으로 긴장을 만든다. 뒤에 "| 주간 급등주 판정"을 붙인다.
해시태그 금지. "이번주 상한가", "주간 급등주 정리", "주식 주간브리핑" 같은 정리형 표현 금지(검색량 0).
매수·매도 권유, 전망, "진짜/가짜", 과장 금지. 아래 사실에 있는 숫자만.
예시 형식: "뷰티스킨 300억 계약 상한가 다음날 벌어진 일 | 주간 급등주 판정"
사실:
{facts}"""


def make_title(W):
    stocks = W["stocks"]
    star = sorted(stocks, key=lambda s: ({"O": 0, "△": 1, "X": 2}[s["verdict"]], -abs(s["ratio"])))[0]
    facts = [f"{s['name']}: 사건일 {md(s['event'])} {pct(s['ratio'])}, 판정 {s['verdict']}"
             + (f", 이후 {', '.join(pct(a['ratio']) for a in s['after'])}" if s["after"] else "")
             + (f", 당일 공시 '{s['day_disc'][0]['title']}'" if s["day_disc"] else ", 공시 0건" if not s["disc"] else "")
             for s in stocks]
    try:
        data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent",
                                  {"contents": [{"parts": [{"text": TITLE_PROMPT.format(facts="\n".join(facts))}]}],
                                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8}})
        cands = json.loads(data["candidates"][0]["content"]["parts"][0]["text"]).get("titles", [])
    except Exception:  # noqa: BLE001
        cands = []
    bad = re.compile(r"#|이번\s?주\s?상한가|주간 급등주 정리|주간\s?브리핑|매수|매도|진짜|가짜")
    ok = [t for t in cands if 20 <= len(t) <= 60 and not bad.search(t) and any(s["name"] in t for s in stocks)]
    fallback = f"{star['name']} {pct(star['ratio'])} 그 뒤 벌어진 일 | 주간 급등주 판정"
    ok.sort(key=lambda s_: star["name"] not in s_)       # 대표 종목(O 우선) 제목을 앞으로
    return (ok or [fallback])[:3], star


def make_thumb(W, star, path):
    from PIL import Image, ImageDraw
    Wd, Hd = 1280, 720
    im = Image.new("RGB", (Wd, Hd), R.BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, Wd, 12), fill=ACCENT)
    n = len(W["stocks"])
    o = sum(1 for s in W["stocks"] if s["verdict"] == "O")
    R._t(d, (Wd / 2, 140), f"{star['name']} {pct(star['ratio'])}", R._fit(f"{star['name']} {pct(star['ratio'])}", R.F_BRAND, 1180, 96, 50),
         WHITE, anchor="mm", path=R.F_BRAND)
    big = f"그다음 {pct(star['after_cum'], 1)}" if star["after"] else f"판정 {star['verdict']}"
    R._t(d, (Wd / 2, 360), big, R._fit(big, R.F_BRAND, 1200, 190, 90), ud(star["after_cum"] or 0) if star["after"] else ACCENT,
         anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 570), f"이번 주 급등주 {n}개 중 공시로 설명된 건 {o}개", 54, WHITE, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 665), "상따도감 · 주간 급등주 판정", 34, GREY, anchor="mm")
    im.save(path)


def make_description(W, meta):
    stocks = W["stocks"]
    n, o = len(stocks), sum(1 for s in stocks if s["verdict"] == "O")
    lines = [f"이번 주 급등주 {n}개 중 그날 공시로 이유가 확인된 건 {o}개. 나머지는 왜 △·X인지 공시로 정리했습니다.",
             "투자 조언 아님, 공시 기반 정리입니다.", "", "📌 챕터", *meta["chapters"]] + (["", "📺 이번 주 Shorts"] if any(s.get("short_id") for s in stocks) else [])
    lines += [f"{s['name']}: https://youtube.com/shorts/{s['short_id']}" for s in stocks if s.get("short_id")]
    lines += ["", "📋 DART 전자공시: https://dart.fss.or.kr",
              "등락률은 네이버 증권 공식 등락률 기준, 사건 이후 누적 변화는 종가 기준 '약'입니다.",
              "특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "", "#주식 #코스피 #급등주"]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────
def collect(sat):
    mon, fri = sat - datetime.timedelta(days=5), sat - datetime.timedelta(days=1)
    days = MC.trading_days(mon, fri)
    if not days:
        raise RuntimeError("이번 주 거래일이 없습니다")
    fri_eff = days[-1]
    work = os.path.join(L.LF_WORK, "weekly_" + sat.isoformat())
    os.makedirs(work, exist_ok=True)
    log(f"주간 정리 {mon}~{fri} (거래일 {len(days)}일) — 업로드된 Shorts 찾는 중...")
    specs = week_shorts(mon, fri)
    if not specs:
        raise RuntimeError("이번 주 업로드된 Shorts가 없습니다")
    log(f"  종목 {len(specs)}개: " + ", ".join(s["name"] for s in specs))
    stocks = []
    for sp in specs:
        try:
            stocks.append(stock_facts(sp, fri_eff, work))
            s = stocks[-1]
            log(f"  {s['name']} {s['event']} {pct(s['ratio'])} 공시 {len(s['disc'])}(당일 {len(s['day_disc'])}) 판정 {s['verdict']}")
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ {sp['name']} 제외: {str(e)[:100]}")
    W = {"saturday": sat.isoformat(), "mon": mon, "fri": fri, "trading_days": days, "stocks": stocks,
         "market": market_facts(mon, fri_eff), "followup": prev_week_followup(sat, fri_eff), "work": work}
    json.dump({"saturday": sat.isoformat(), "stocks": [
        {"name": s["name"], "code": s["code"], "event": s["event"], "close": s["close"], "ratio": s["ratio"],
         "verdict": s["verdict"]} for s in stocks]},
        open(os.path.join(WEEKS_DIR, sat.isoformat() + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return W


def run(sat, send=True, facts_only=False):
    W = collect(sat)
    if facts_only:
        return W
    secs = build_sections(W)
    out_dir = os.path.join(sv.OUT, sat.isoformat())
    out_mp4 = os.path.join(out_dir, f"상따도감_주간정리_{sat.isoformat()}.mp4")
    job = E.Job(W["work"], out_mp4, kind="토요일 한 주 정리", length="10~12분")
    meta = job.build(secs)
    titles, star = make_title(W)
    thumb = os.path.splitext(out_mp4)[0] + "_thumb.png"
    make_thumb(W, star, thumb)
    desc = make_description(W, meta)
    pkg = {"kind": "weekly", "mp4": out_mp4, "thumb": thumb, "titles": titles, "description": desc,
           "total_sec": meta["total_sec"], "chapters": meta["chapters"]}
    json.dump(pkg, open(os.path.splitext(out_mp4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if meta["total_sec"] < 600:
        log(f"  ⚠ 길이 {meta['total_sec']:.0f}초 — 10분 미만")
    if send:
        import stock_lf_publish as P
        P.offer(pkg)
    return pkg


if __name__ == "__main__":
    for s_ in (sys.stdout, sys.stderr):
        try:
            s_.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="토요일 날짜 YYYY-MM-DD (기본: 오늘)")
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--facts-only", action="store_true")
    a = ap.parse_args()
    sat = datetime.date.fromisoformat(a.date) if a.date else datetime.date.today()
    if sat.weekday() != 5:
        sat = sat + datetime.timedelta(days=(5 - sat.weekday()) % 7)
    try:
        res = run(sat, send=not a.no_send, facts_only=a.facts_only)
    except Exception as e:  # noqa: BLE001  ★2026-10-22 10/17·10/18 롱폼이 조용히 죽어 아무도 몰랐다
        import traceback
        traceback.print_exc()
        if not a.no_send:
            sv.send(f"⚠️ 토요일 주간 판정 롱폼 제작 실패: {sv.esc(str(e)[:300])}")
        raise
    if a.facts_only:
        for s in res["stocks"]:
            print(s["name"], s["event"], s["ratio"], s["verdict"], s["why"], [x["title"] for x in s["disc"]][:4])
            for dt in s["details"]:
                print("   ", dt["title"], dt["facts"])
        print(json.dumps(res["followup"], ensure_ascii=False, default=str)[:600])
