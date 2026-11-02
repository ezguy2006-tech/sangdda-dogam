# -*- coding: utf-8 -*-
"""일요일 '다음 주 증시 대비' 롱폼 포맷 (2026-09-27 사용자 확정 — https://youtu.be/4ycL5xrxmJQ 기준).

구조:  결론(일정 N개 중 숫자로 확인되는 건 M개) → 지난 거래일 이후 미국 → 일정별 [연결 종목 + 유형 판정]
       → 등급표 + 판정 기준 예시(이번 주 O 종목 DART) → 다음 주 첫 거래일 아침 확인 3가지.
유형(상따도감 판정):
  실적형   숫자가 공표돼 발표 뒤 검증 가능 (미국 실적, 한국 수출입동향)        → O
  지표형   거시 숫자 → 금리·환율로 이어지는 간접 경로 (FOMC·CPI·PCE·고용·금통위) → △
  수급형   공시·제도로 수급 변화 확인 (옵션 만기, 배당 기준일, 증자 일정, 자사주)  → △
  정책형   합의·결의 문서의 세부 내용 (주총 등)                                 → △
  기대감형 날짜만 있고 숫자가 없다 (IR, 발사·출시 같은 이벤트)                  → X
연결 종목은 '사실 관계'가 있는 것만(같은 업종의 해외 비교 대상, 해당 기업 자신, 체계종합기업 등).
공식 일정에 없는 뉴스성 일정(누리호 발사, 자사주 종료 등)은 사람이 웹으로 확인한 뒤
stock_work/longform/extra_events.json 에 넣는다 — 여기 없는 건 영상에 안 나온다(추측 금지).
"""
import datetime
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import requests  # noqa: E402

import market_calendar as MC  # noqa: E402
import stock_longform as L  # noqa: E402
import stock_lf_render as R  # noqa: E402
import stock_video as sv  # noqa: E402
import stock_weekly as WK  # noqa: E402

log = sv.log
GREEN, RED, ACCENT, WHITE, GREY = R.GREEN, R.RED, R.ACCENT, R.WHITE, R.GREY
BLUE = (120, 190, 255)
pct, ud, md, mdw = R.pct, R.up_down_color, WK.md, WK.mdw
EXTRA = os.path.join(L.LF_WORK, "extra_events.json")
NUMS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"   # ★2026-10-22 8개뿐이라 일정 9개 넘는 주(10/18)에 IndexError로 죽었다
EARN_SOLO = 4   # 실적형은 앞 4개만 개별 구간(차트 포함), 나머지는 '실적형 일정' 묶음으로 — 영상이 끝없이 길어지지 않게
TYPE_COLOR = {"실적형": GREEN, "지표형": BLUE, "수급형": ACCENT, "정책형": WHITE, "기대감형": RED}
TYPE_MARK = {"실적형": "O", "지표형": "△", "수급형": "△", "정책형": "△", "기대감형": "X"}
TYPE_DEF = {
    "실적형": "숫자가 공표된다 — 발표 뒤 검증 가능", "지표형": "거시 숫자 → 금리·환율로 이어지는 경로",
    "수급형": "공시·제도로 수급 변화를 확인한다", "정책형": "합의·결의 문서의 세부 내용이 핵심",
    "기대감형": "날짜만 있고 숫자는 없다"}
# 해외 실적 → 연결 종목 (같은 업종이라는 사실 관계만)
EARN_LINKS = {
    "MU": ([("005930", "삼성전자"), ("000660", "SK하이닉스")], "마이크론과 같은 메모리 반도체 업종"),
    "TSM": ([("005930", "삼성전자")], "TSMC와 같은 파운드리(반도체 위탁생산) 업종"),
}
EXPORT_LINKS = ([("005930", "삼성전자"), ("000660", "SK하이닉스")], "반도체 수출 숫자는 반도체 업황 지표로 자주 인용된다")


def classify(e):
    t = e["title"]
    if e.get("type"):
        return e["type"]
    if e.get("kind") == "earnings" or "수출입동향" in t:
        return "실적형"
    if re.search(r"FOMC|소비자물가|CPI|PCE|고용보고서|금통위", t):
        return "지표형"
    if re.search(r"옵션 만기|배당|증자", t):
        return "수급형"
    if "주주총회" in t:
        return "정책형"
    return "기대감형"


def load_extra(start, end):
    try:
        items = json.load(open(EXTRA, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for x in items:
        d = datetime.date.fromisoformat(x["date"])
        if start <= d <= end:
            out.append({**x, "date": d, "kind": "extra"})
    return out


def us_series(sym, kind):
    j = requests.get(f"https://api.stock.naver.com/{kind}/{sym}/price?page=1&pageSize=8",
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json()
    return sorted((x["localTradedAt"][:10], float(x["closePrice"].replace(",", ""))) for x in j)


def us_move_since(last_krx, sym, kind):
    """한국 마지막 거래일 장 마감 이후 미국 움직임: (last_krx 이전 마지막 미국 종가 → 최신 미국 종가)."""
    s = us_series(sym, kind)
    base = [v for d, v in s if d < last_krx.isoformat()]
    if not base:
        return None
    if s[-1][0] < last_krx.isoformat():
        return None           # 한국 마지막 거래일 이후 미국 거래가 아직 없다 → 칸을 뺀다
    a, b = base[-1], s[-1][1]
    return {"from": [d for d, v in s if d < last_krx.isoformat()][-1], "to": s[-1][0], "a": a, "b": b,
            "pct": round((b / a - 1) * 100, 2)}


def chart_vis(code, name, note):
    rows = [r for r in L.fetch_official_prices(code, 25) if r["vol"] > 0][-16:]
    last = rows[-1]
    return {"kind": "chart", "data": {
        "rows": rows, "event_idx": len(rows) - 1, "title": f"{name} 일봉 · 최근 {len(rows)}거래일 (공식 시세)",
        "callout": f"{mdw(last['date'])} 종가 {last['close']:,.0f}",
        "side": [("마지막 거래일 등락률", pct(last["ratio"]), ud(last["ratio"])),
                 (f"{len(rows)}거래일 전 대비", pct((last["close"] / rows[0]["close"] - 1) * 100, 1),
                  ud(last["close"] - rows[0]["close"])), ("다음 주 볼 것", note, ACCENT)]}}, last


def when_label(e):
    d = mdw(e["date"])
    det = e.get("detail", "")
    if "장 마감 후" in det or "새벽" in det:
        return d + " 밤~새벽"
    if "08:30" in det:
        return d + " 밤"
    return d


def enrich(P):
    """collect() 결과에 이번 포맷용 재료를 더한다."""
    mon, fri, sun = P["mon"], P["fri"], P["sunday"]
    last_krx = MC.prev_trading_day(mon)
    P["last_krx"] = last_krx
    ks = L.fetch_index("KOSPI", 8)
    P["kospi_last"] = next((r for r in reversed(ks) if r["date"] <= last_krx.isoformat()), ks[-1])
    P["us"] = {}
    for key, sym, kind in (("나스닥", ".IXIC", "index"), ("美 반도체지수", ".SOX", "index"), ("마이크론", "MU.O", "stock")):
        try:
            P["us"][key] = us_move_since(last_krx, sym, kind)
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ 해외 시세 실패 {sym}: {str(e)[:60]}")
    nxt_mon = mon + datetime.timedelta(days=7)
    P["extra"] = load_extra(mon, fri)
    P["later"] = load_extra(fri + datetime.timedelta(days=1), nxt_mon + datetime.timedelta(days=4))
    P["later_holidays"] = [d for d in (nxt_mon + datetime.timedelta(days=i) for i in range(5)) if not MC.is_krx_trading_day(d)]
    # 지난주 미국 실적 결과 (나스닥 캘린더: 발표 뒤 EPS·예상치·서프라이즈가 채워진다)
    import stock_preview as SP
    try:
        last = SP.us_earnings(mon - datetime.timedelta(days=7), fri - datetime.timedelta(days=7))
        P["last_results"] = [x for x in last if x.get("eps") and x.get("eps_fc")]
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 지난주 실적 결과 실패: {str(e)[:60]}")
        P["last_results"] = []
    # 이번 주 O 종목 → 판정 기준 예시
    P["example"] = None
    for s in P["this_week"]:
        if s.get("verdict") != "O":
            continue
        ev = datetime.date.fromisoformat(s["event"])
        disc = WK.dart_range(s["code"], MC.prev_trading_day(ev), ev) or []
        key = [x for x in disc if WK.O_TITLE.search(x["title"]) and "정정" not in x["title"]]
        if key:
            facts = WK._humanize(WK.disclosure_facts(key[0], P["work"]))
            P["example"] = {**s, "disc": key[0], "facts": facts[:4]}
            break
    return P


def events_all(P):
    evs = [e for e in P["macro"]] + P["company"] + P["extra"]
    for e in evs:
        if "title" not in e:
            e["title"] = f"{e['name']} {e['kind']}"
        e["type"] = classify(e)
    return sorted(evs, key=lambda e: e["date"])


def _company_as_events(P):
    out = []
    for c in P["company"]:
        out.append({"date": c["date"], "title": f"{c['name']} {c['kind']}", "detail": f"DART '{c['title']}'",
                    "src": "DART", "kind": "company", "links": [[c["code"], c["name"], "해당 기업"]]})
    P["company"] = out


def build_sections(P):
    enrich(P)
    _company_as_events(P)
    evs = events_all(P)
    span = f"{md(P['mon'])}~{md(P['fri'])}"
    n = len(evs)
    m = sum(1 for e in evs if e["type"] in ("실적형", "지표형"))
    n_trade = len(P["days"]) - len(P["holidays"])
    k = P["kospi_last"]
    secs = []
    SC = 1.3

    def beat(id_, vis, brief, mn, mx, scale=True):
        return {"id": id_, "visual": vis, "brief": brief,
                "min": round(mn * SC) if scale else mn, "max": round(mx * 1.35) if scale else mx}

    # 0. 결론
    rows, colors = [], []
    for e in evs[:7]:
        rows.append([when_label(e), e["title"][:26], e["type"]])
        colors.append([ACCENT, WHITE, TYPE_COLOR[e["type"]]])
    used = sorted({e["type"] for e in evs}, key=list(TYPE_DEF).index)
    secs.append({"id": "hook", "header": "다음 주 증시 대비", "badge": (f"일정 {n}개 판정", ACCENT),
                 "chapter": "결론: 숫자로 확인되는 건 몇 개", "facts": [
                     f"다음 주({span}) 한국 증시 거래일 {n_trade}일" + (", 휴장 " + ", ".join(mdw(d) for d in P["holidays"]) if P["holidays"] else "") + ".",
                     f"확인할 일정 {n}개 — 발표 즉시 숫자로 결과가 나오는 일정(실적형+지표형) {m}개.",
                     "일정: " + "; ".join(f"{mdw(e['date'])} {e['title']}({e['type']}, 출처 {e.get('src', '')})" for e in evs) + ".",
                     *[f"유형 {t}: {TYPE_DEF[t]}" for t in used],
                     "이 영상은 전망이나 매매 권유가 아니라 무엇을 숫자로 확인할지 정리다."],
                 "beats": [
                     beat("num", {"kind": "bignum", "data": {"big": f"{n}개 중 {m}개", "label": "발표되는 순간 숫자로 확인되는 일정",
                                                             "sub": f"다음 주({span}) · 상따도감 유형 판정"}},
                          "결론부터: 일정 중 숫자로 결과가 나오는 개수. 나머지는 왜 다른지 영상에서 본다고. 인사 없이.", 3, 4, False),
                     beat("tbl", {"kind": "table", "data": {"title": f"다음 주 일정 {min(n, 7)}개 · 상따도감 유형 판정",
                                                            "cols": ["언제", "일정", "유형"], "xs": [50, 420, 1450],
                                                            "rows": rows, "colors": colors, "hl": None}},
                          "표를 위에서 아래로 한 줄씩: 날짜·일정·유형.", len(rows) + 1, len(rows) + 2, False),
                     beat("types", {"kind": "bullets", "data": {"title": f"상따도감 이벤트 유형 {len(used)}가지", "numbered": False,
                                                                "items": [f"{t}: {TYPE_DEF[t]}" for t in used]}},
                          "유형을 한 항목씩 한 문장으로 정의.", len(used), len(used) + 1, False)]})
    # 1. 지난 거래일 이후
    tiles = [{"label": f"코스피 {mdw(k['date'])} 종가", "value": f"{k['close']:,.0f}", "color": WHITE, "sub": f"공식 {pct(k['ratio'])}"}]
    us_facts = []
    for key, mv in P["us"].items():
        if mv:
            tiles.append({"label": key, "value": pct(mv["pct"]), "color": ud(mv["pct"]), "sub": f"{md(mv['from'])}→{md(mv['to'])} 종가"})
            us_facts.append(f"{key}: {mv['from']} 종가 {mv['a']:,.2f} → {mv['to']} 종가 {mv['b']:,.2f}, {pct(mv['pct'])}(네이버 해외증시, 우리가 계산).")
    beats = [beat("st", {"kind": "stats", "data": {"title": f"한국 마지막 거래일({mdw(P['last_krx'])}) 이후 미국", "tiles": tiles[:4]}},
                  "타일을 왼쪽부터 숫자만. 해석은 하지 말 것.", len(tiles[:4]), len(tiles[:4]) + 1)]
    if P["news"]:
        beats.append(beat("news", {"kind": "news", "data": {"title": "주간 증시 전망 기사", "items": [
            {"office": x["office"], "time": mdw(x["date"]), "title": x["title"]} for x in P["news"][:3]]}},
            "기사마다 '매체명은 ~에 주목한다고 보도했다'. 제목 속 변수만, 전망치 인용 금지.", len(P["news"][:3]), len(P["news"][:3]) + 1))
    secs.append({"id": "recap", "header": f"{mdw(P['mon'])} 개장 전", "badge": ("지난 거래일 이후", ACCENT), "chapter": "개장 전에 본 것",
                 "facts": [f"한국 마지막 거래일 {mdw(P['last_krx'])} 코스피 종가 {k['close']:,.2f}(공식 {pct(k['ratio'])})."] + us_facts
                 + [f"({x['office']}, {mdw(x['date'])}) 기사 제목: {x['title']}" for x in P["news"][:3]], "beats": beats})
    # 1-2. 지난주 실적 결과 (지난 일요일 영상에서 예고한 실적형 일정의 검증)
    if P.get("last_results"):
        lr = P["last_results"][:4]
        items = [{"date": mdw(x["date"]), "title": f"{x['title'].replace(' 발표', '')}: EPS {x['eps']} (예상 {x['eps_fc']})",
                  "detail": f"서프라이즈 {x['surprise']}% · 나스닥 실적 캘린더", "tag": "실적형 결과", "tag_color": GREEN} for x in lr]
        secs.append({"id": "results", "header": "지난주 일정, 결과는?", "badge": ("예고 → 검증", GREEN), "chapter": "지난주 실적형 일정 결과",
                     "facts": [f"{mdw(x['date'])} {x['title']}: 주당순이익(EPS) {x['eps']}, 시장 예상 {x['eps_fc']}, 서프라이즈 {x['surprise']}% (나스닥 실적 캘린더)."
                               for x in lr] + ["용어: EPS는 주당순이익, 서프라이즈는 실제 EPS가 예상치와 얼마나 다른지를 나타낸 비율이다.",
                                               "지난 일요일 영상에서 실적형으로 분류한 일정의 결과 확인이다 — 주가 움직임의 원인을 말하는 것은 아니다."],
                     "beats": [beat("ev", {"kind": "events", "data": {"title": "지난주 실적형 일정 · 발표 결과", "items": items}},
                                    "항목마다 실제 EPS와 예상치, 서프라이즈를 숫자 그대로. EPS 정의 한 문장. 원인·주가 전망 금지.",
                                    # ★2026-10-27: 최대를 2배→3배로. 항목마다 모델이 3문장씩 써서 10/25에 18문장(한도 6~12)으로 3회 실패했다.
                                    len(items) + 1, 3 * len(items) + 1)]})
    # 1-3. 이번 주 판정 종목 체크
    if P["this_week"]:
        tw = P["this_week"][:5]
        secs.append({"id": "check", "header": "이번 주 판정 종목 체크", "badge": ("다음 주 확인", ACCENT), "chapter": "이번 주 판정 종목 체크",
                     "facts": [f"{s['name']}: 사건일 {mdw(s['event'])} 공식 등락률 {pct(s['ratio'])}, 판정 {s['verdict']} (어제 토요일 영상)." for s in tw]
                     + ["다음 주엔 각 종목에 새 공시가 나오는지 확인한다. 후속 흐름은 다음 토요일 영상에서 기록으로 본다."],
                     "beats": [beat("list", {"kind": "bullets", "data": {"title": "이번 주 판정 종목 · 다음 주 확인", "numbered": False,
                                                                         "items": [f"{s['name']} (판정 {s['verdict']}): 새 공시 여부" for s in tw]}},
                                    "종목마다 한 문장(판정과 확인할 것). 매매 신호가 아니라 확인 목록이라고.", len(tw) + 1, len(tw) + 2)]})
    # 2. 일정별 구간 — 실적형은 하나씩(연결 종목 차트), 지표형은 묶음, 나머지 유형별 묶음
    no = 1
    charted = set()
    earn = [x for x in evs if x["type"] == "실적형"]
    for e in earn[:EARN_SOLO]:
        sym = (e.get("detail") or "").split(" ")[0]
        links, why = EARN_LINKS.get(sym, (None, None))
        if "수출입동향" in e["title"]:
            links, why = EXPORT_LINKS
        if e.get("links"):
            links, why = [(c, n_) for c, n_, _ in e["links"]], e["links"][0][2]
        ev_items = [{"date": mdw(e["date"]), "title": e["title"], "detail": e.get("detail", ""), "tag": "실적형", "tag_color": GREEN}]
        if e.get("reflect"):
            ev_items.append({"date": mdw(e["reflect"]), "title": "한국 증시 첫 반영", "detail": "미국 발표가 한국 시간 밤·새벽", "tag": "반영일", "tag_color": ACCENT})
        facts = [f"{mdw(e['date'])} {e['title']} — {e.get('detail', '')} (출처 {e.get('src', '')})."
                 + (f" 한국 증시 첫 반영 {mdw(e['reflect'])}." if e.get("reflect") else ""),
                 "실적형 판정: 발표되는 숫자로 결과를 검증할 수 있는 일정."]
        bts = [beat("ev", {"kind": "events", "data": {"title": f"{e['title']} · 시간표", "items": ev_items}},
                    "시간표를 위에서 아래로. 무엇이 언제 나오고 한국에 언제 반영되는지.", 3, 4)]
        for code, name in (links or [])[:2]:
            if code in charted:
                continue
            charted.add(code)
            vis, last = chart_vis(code, name, e["title"][-10:])
            facts.append(f"연결 종목 {name}: {why}. {mdw(last['date'])} 종가 {last['close']:,.0f}원(공식 {pct(last['ratio'])}).")
            bts.append(beat(f"c{code}", vis, f"{name} 차트: 마지막 거래일 종가·등락률, 그리고 연결 근거({why}) 한 문장. 주가 연동을 단정하지 말 것.", 2, 3))
        bts.append(beat("v", {"kind": "stamp", "data": {"mark": "O", "question": "발표 뒤 숫자로 검증되나?", "answer": "실적형 — 발표 숫자로 결과를 확인할 수 있다"}},
                        "판정 동그라미: 실적형. 무엇과 비교하면 되는지 한 문장.", 2, 3, False))
        link_txt = " → " + "·".join(n_ for _, n_ in (links or [])[:2]) if links else ""
        secs.append({"id": f"e{no}", "header": f"{NUMS[no - 1]} {e['title'][:18]}", "badge": (f"실적형 · {mdw(e['date'])}", GREEN),
                     "chapter": f"{NUMS[no - 1]} {e['title'][:20]}{link_txt}", "facts": facts, "beats": bts})
        no += 1
    for typ in ("실적형", "지표형", "수급형", "정책형", "기대감형"):
        grp = earn[EARN_SOLO:] if typ == "실적형" else [x for x in evs if x["type"] == typ]
        if not grp:
            continue
        items = [{"date": when_label(x), "title": x["title"], "detail": (x.get("detail", "") + (f" → 한국 반영 {mdw(x['reflect'])}" if x.get("reflect") else ""))[:60],
                  "tag": x.get("src", ""), "tag_color": TYPE_COLOR[typ]} for x in grp[:5]]
        facts = [f"{mdw(x['date'])} {x['title']} — {x.get('detail', '')} (출처 {x.get('src', '')})."
                 + (f" 한국 증시 첫 반영 {mdw(x['reflect'])}." if x.get("reflect") else "") + (f" 참고: {x['note']}" if x.get("note") else "")
                 for x in grp]
        facts.append(f"{typ} 판정: {TYPE_DEF[typ]}.")
        bts = [beat("ev", {"kind": "events", "data": {"title": f"{typ} 일정", "items": items}},
                    "항목마다 날짜·무엇·출처. 용어는 한 문장 정의. 미국 발표는 한국 반영일을 짚는다.", len(items) + 1, 2 * len(items) + 1)]
        for x in grp:
            for code, name, why in (x.get("links") or [])[:1]:
                if code in charted:
                    continue
                charted.add(code)
                vis, last = chart_vis(code, name, x["title"][-10:])
                facts.append(f"연결 종목 {name}: {why}. {mdw(last['date'])} 종가 {last['close']:,.0f}원(공식 {pct(last['ratio'])}).")
                bts.append(beat(f"c{code}", vis, f"{name} 차트: 종가·등락률과 연결 근거({why}) 한 문장. 주가와 일정을 연결 짓지 말 것.", 2, 3))
        bts.append(beat("v", {"kind": "stamp", "data": {"mark": TYPE_MARK[typ], "question": "발표 뒤 숫자로 검증되나?", "answer": f"{typ} — {TYPE_DEF[typ]}"}},
                        f"판정 {TYPE_MARK[typ]}(말로는 O=동그라미, △=세모, X=엑스): {typ}인 이유 한 문장.", 2, 3, False))
        secs.append({"id": f"t_{typ}", "header": f"{NUMS[no - 1]} {typ} 일정", "badge": (typ, TYPE_COLOR[typ]),
                     "chapter": f"{NUMS[no - 1]} {typ} 일정 {len(grp)}개", "facts": facts, "beats": bts})
        no += 1
    # 3. 다다음 주 미리보기
    if P["later"] or P["later_holidays"]:
        items = [{"date": mdw(d), "title": "한국 증시 휴장", "detail": "", "tag": "휴장", "tag_color": RED} for d in P["later_holidays"]]
        items += [{"date": mdw(x["date"]), "title": x["title"], "detail": x.get("detail", "")[:60], "tag": x.get("type", ""), "tag_color": TYPE_COLOR.get(x.get("type"), GREY)} for x in P["later"]]
        secs.append({"id": "later", "header": "그다음 주 미리보기", "badge": ("예고", GREY), "chapter": "그다음 주 미리보기",
                     "facts": [f"그다음 주 휴장: {', '.join(mdw(d) for d in P['later_holidays']) or '없음'}."]
                     + [f"{mdw(x['date'])} {x['title']} — {x.get('detail', '')} (출처 {x.get('src', '')}, 유형 {x.get('type', '')})." for x in P["later"]],
                     "beats": [beat("ev", {"kind": "events", "data": {"title": "그다음 주 · 확인된 일정", "items": items[:5]}},
                                    "항목마다 한두 문장. 확정 안 된 건 확정 전이라고.", len(items[:5]) + 1, 2 * len(items[:5]))]})
    # 4. 등급표 + 판정 기준 예시
    g_rows = [[e["title"][:24], e["type"], TYPE_MARK[e["type"]]] for e in evs[:7]]
    g_col = [[WHITE, TYPE_COLOR[e["type"]], TYPE_COLOR[e["type"]] if TYPE_MARK[e["type"]] != "△" else ACCENT] for e in evs[:7]]
    gb = [beat("tbl", {"kind": "table", "data": {"title": "다음 주 일정 등급표", "cols": ["일정", "유형", "숫자로 검증?"],
                                                 "xs": [50, 900, 1400], "rows": g_rows, "colors": g_col, "hl": None}},
               "표를 위에서 아래로 한 줄씩 유형과 판정. 좋고 나쁨이 아니라 '숫자로 검증되는가' 분류라는 점.", len(g_rows) + 1, len(g_rows) + 2, False)]
    gf = ["등급표: " + ", ".join(f"{e['title']} {TYPE_MARK[e['type']]}({e['type']})" for e in evs) + "."]
    ex = P["example"]
    if ex:
        gf += [f"판정 기준 예시(이번 주 실제 O 판정): {ex['name']} {mdw(ex['event'])} 공식 등락률 {pct(ex['ratio'])}, DART '{ex['disc']['title']}'."]
        gf += [f"[{ex['disc']['title']} 원문] {f}" for f in ex["facts"]]
        gb.append(beat("ex", {"kind": "bullets", "data": {"title": f"판정 기준 예시 · {ex['name']} (DART)", "numbered": False, "items": ex["facts"][:4]}},
                       "이번 주 실제 사례로 '숫자가 문서로 나온 재료'의 모습. 원문 표현 그대로.", 3, 5))
    secs.append({"id": "grade", "header": "다음 주 등급표", "badge": (f"숫자로 확인 {m}개", GREEN), "chapter": "등급표 · 판정 기준 예시",
                 "facts": gf, "beats": gb})
    # 5. 첫 거래일 아침 확인 3가지
    first = MC.trading_days(P["mon"], P["fri"])
    fd = mdw(first[0]) if first else mdw(P["mon"])
    sox = P["us"].get("美 반도체지수")
    nxt = next((e for e in evs if e["type"] in ("실적형", "지표형")), None)
    checks = [f"코스피 {mdw(k['date'])} 종가 {k['close']:,.0f} 대비 시가 출발",
              (f"美 반도체지수 {pct(sox['pct'])} (지난 거래일 이후) vs 반도체 대형주 시가" if sox else "미국 반도체 흐름 vs 반도체 대형주 시가"),
              (f"이번 주 첫 숫자: {mdw(nxt['date'])} {nxt['title']}" if nxt else "이번 주 첫 공식 일정 확인")]
    secs.append({"id": "monday", "header": f"{fd} 아침에 확인할 3가지", "badge": ("첫 거래일", ACCENT), "chapter": "첫 거래일 아침 확인 3가지",
                 "facts": [f"{i + 1}) {c}" for i, c in enumerate(checks)] + ["이 세 가지는 매매 신호가 아니라 확인 목록이다.",
                                                                              "평일에는 Shorts로 상한가·급등주 판정, 토요일에는 한 주 정리를 올린다."],
                 "beats": [beat("list", {"kind": "bullets", "data": {"title": f"{fd} 아침 확인 목록", "items": checks}},
                                "세 가지를 한 항목씩, 기준 숫자를 붙여서. 매매 신호가 아니라 확인 목록이라고 분명히.", 4, 5)]})
    secs.append({"id": "close", "header": "", "badge": None, "chapter": "", "facts": ["마지막 고정 멘트: '투자 조언이 아니라 공시 기반 정리입니다.'"],
                 "beats": [{"id": "cl", "visual": {"kind": "closing", "data": {"line1": "투자 조언 아님, 공시 기반 정리", "line2": "상따도감"}},
                            "brief": "다음 주에도 일정마다 숫자로 판정한다는 한 문장 + 마지막 문장은 반드시 '투자 조언이 아니라 공시 기반 정리입니다.'",
                            "min": 2, "max": 3}]})
    P["_evs"], P["_n"], P["_m"] = evs, n, m
    return secs


def make_title(P):
    evs, n, m = P["_evs"], P["_n"], P["_m"]
    top = [e["title"].replace("미국 ", "").replace(" 실적 발표", " 실적") for e in evs if e["type"] == "실적형"][:2]
    tail = "·".join(top) or (evs[0]["title"] if evs else "증시 일정")
    return [f"다음주 증시, 일정 {n}개 중 숫자로 확인되는 건 {m}개 | {tail}"[:95],
            f"다음주 증시 대비 | {tail}, 숫자로 판정했다"[:95],
            f"다음주 증시 일정 {n}개 판정 ({md(P['mon'])}~{md(P['fri'])}) | {tail}"[:95]]


def make_thumb(P, path):
    from PIL import Image, ImageDraw
    Wd, Hd = 1280, 720
    im = Image.new("RGB", (Wd, Hd), R.BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, Wd, 12), fill=ACCENT)
    R._t(d, (Wd / 2, 130), f"다음 주 증시 {md(P['mon'])}~{md(P['fri'])}", 88, WHITE, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 330), f"일정 {P['_n']}개 중 {P['_m']}개", 170, ACCENT, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 510), "숫자로 확인된다", 80, WHITE, anchor="mm", path=R.F_BRAND)
    sub = " · ".join(e["title"].replace("미국 ", "")[:10] for e in P["_evs"][:4])
    R._t(d, (Wd / 2, 630), sub, R._fit(sub, R.F_BRAND, 1200, 44, 28), GREY, anchor="mm", path=R.F_BRAND)
    im.save(path)


def make_description(P, meta):
    srcs = sorted({e.get("src", "") for e in P["_evs"] if e.get("src")})
    return "\n".join([
        f"다음 주({md(P['mon'])}~{md(P['fri'])}) 증시 일정 {P['_n']}개를 '숫자로 확인되는가'로 판정했습니다. 일정마다 연결 종목과 유형(실적형·지표형·수급형·정책형·기대감형)을 붙였습니다.",
        "투자 조언 아님, 공시 기반 정리입니다.", "", "📌 챕터", *meta["chapters"], "",
        "📅 일정 출처: " + ", ".join(srcs),
        "해외 지수·주가는 네이버 해외증시 종가 기준으로 계산했습니다.",
        "특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "", "#주식 #코스피 #다음주증시"])
