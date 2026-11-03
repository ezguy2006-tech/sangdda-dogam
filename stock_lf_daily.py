# -*- coding: utf-8 -*-
"""「상따도감 장마감 사건파일」 평일 16:9 롱폼 (2026-11-01 신설 — 사용자 결정: 평일은 쇼츠 대신 롱폼).

  python stock_lf_daily.py                         # 오늘 장 마감 기준 제작 → 19시 예약 공개 업로드 → 텔레그램 [취소][지금 공개]
  python stock_lf_daily.py --date 2026-10-30 --facts-only    # 수집·대본만
  python stock_lf_daily.py --date 2026-10-30 --stills        # 화면 검수 시트(음성·크레딧 0)
  python stock_lf_daily.py --date 2026-10-30 --no-upload     # 영상까지만 만들고 올리지 않음

왜 롱폼인가(2026-11-01 레퍼런스 분석): @코스닥은 롱폼만 하루 1.5편, 3~4분 브리핑도 1.5만~3만 회. 우리 쇼츠는 한 달째
조회 1천 안팎·댓글 0. 소재도 "아무도 안 들고 있는 상한가 소형주"가 아니라 사람들이 들고 있는 종목 + 내일 일정으로 바꾼다.

구성(3~4분): 후크 → 오늘 시장(코스피·코스닥) → 오늘 많이 움직인 대형주 2~3개(차트·공시·보도·이번 주 일정) →
오늘 상한가 공시 점검 → 내일 일정 → 질문 1개.
숫자 규칙: 등락률·종가·거래대금은 거래소 정규장 기준 스냅샷(15:40, 기사와 일치 확인됨)과 거래소 지수만. 차트는 모양만.
템플릿 대본(LLM 없음)·금지어 검사·제목 40/60자·썸네일 3단어·챕터 규칙은 주간 일정표(stock_lf_week_auto)와 같은 코드를 쓴다.
음성: 타입캐스트 무료 월 한도까지 → 넘으면 OpenAI 유료(tts_budget.py).
"""
import argparse
import datetime
import itertools
import json
import os
import re
import sys
import time

import stock_video as sv
import stock_ticker as T
import stock_longform as LF
import stock_weekly as WK
import stock_preview as SP
import market_calendar as MC
import stock_dialog as D
import stock_lf_case as C
import stock_lf_week_auto as A
import tts_budget as TB
import youtube_upload as YU

log = sv.log
HEAD = "상따도감 장마감 사건파일"
OUT_DIR = os.path.join(sv.WORK, "lf_case")
LEDGER = os.path.join(sv.WORK, "daily_ledger.json")
MAX_SEC, MIN_SEC = 300, 90
WD = A.WD


# ── 수집 ─────────────────────────────────────────────────
def next_trading_day(d):
    n = d + datetime.timedelta(days=1)
    while not MC.is_krx_trading_day(n):
        n += datetime.timedelta(days=1)
    return n


def _recent_codes(n=2):
    try:
        led = json.load(open(LEDGER, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    return {c for x in led[-n:] for c in x.get("codes", [])}


def us_list(start, end):
    out = []
    for e in SP.us_earnings(start, end):
        sym = (e.get("detail") or "").split(" · ")[0]
        when = "장 마감 후" if "장 마감 후" in e["detail"] else "장 시작 전" if "장 시작 전" in e["detail"] else "시간 미정"
        nm = e["title"].replace("미국 ", "").replace(" 실적 발표", "")
        out.append({"date": e["date"], "name": A.KRUS.get(nm, nm), "sym": sym, "when": when})
    return out


def day_disc(code, d):
    """(상태, 문구, 건수) — 건수 None 이면 DART 조회 실패(말하지 않는다)."""
    try:
        r = WK.dart_range(code, d, d)
    except Exception:  # noqa: BLE001
        r = None
    if r is None:
        return None, None, None
    return True, A.classify_day(code, d), len(r)


def collect(d):
    X = {"d": d, "next": next_trading_day(d)}
    nxt = X["next"]

    def idx(sym):
        rows = [(r["date"], float(r["close"]), float(r["ratio"])) for r in LF.fetch_index(sym, 9)]
        rows = [r for r in rows if r[0] <= d.isoformat()]
        assert rows and rows[-1][0] == d.isoformat(), f"{sym} {d} 지수가 아직 없음(장 마감 전?)"
        return rows
    X["kospi"] = idx("KOSPI")[-7:]
    X["kosdaq"] = idx("KOSDAQ")[-1]
    log(f"[{d}] 코스피 {X['kospi'][-1][1]:,.2f} ({X['kospi'][-1][2]:+.2f}%) · 다음 거래일 {nxt}")

    snaps = []
    for code, name in T.MAJOR_TICKERS.items():
        try:
            snaps.append({"code": code, "name": name, **T._fetch_snapshot(code)})
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ {name} 시세 실패: {str(e)[:50]}")
    recent = _recent_codes(2)
    snaps.sort(key=lambda s: -abs(s["rate"]))
    movers = [s for s in snaps if abs(s["rate"]) >= 7 or (abs(s["rate"]) >= 3 and s["code"] not in recent)][:3]
    for s in sorted(snaps, key=lambda s: -s["trade_amount"]):          # 움직임이 작은 날은 거래대금 큰 종목으로 채운다
        if len(movers) >= 2:
            break
        if s not in movers and s["code"] not in recent:
            movers.append(s)
    assert movers, "오늘 다룰 종목이 없음"
    live = d == datetime.date.today() and datetime.datetime.now().time() <= datetime.time(16, 5)
    X["trade_ok"] = live
    if not live:
        log("  ⚠ 15:40 스냅샷이 아님 — 거래대금은 말하지 않는다(넥스트레이드 거래가 섞임)")

    us = us_list(d, d + datetime.timedelta(days=6))
    cache = A._cache()
    Fwin = {"mon": nxt, "fri": nxt + datetime.timedelta(days=6), "sun": d, "lmon": d, "lfri": d}
    infos = {c: A.stock_info(c, n, Fwin, [], us, cache) for c, n in T.MAJOR_TICKERS.items()}
    json.dump(cache, open(A.CACHE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    X["infos"] = infos

    for m in movers:
        m["info"] = infos[m["code"]]
        try:
            m["co"] = D.fetch_company(m["code"])
        except Exception:  # noqa: BLE001
            m["co"] = None
        m["disc"] = day_disc(m["code"], d)
        m["rows"] = A.chart_rows(m["code"])
        must = A.ALIAS.get(m["name"], [m["name"]])
        news = []
        for q in (f"{m['name']} 주가", f"{m['name']} 실적"):
            for n in A.google_news(q, d, days=2, must=must):
                if n["office"] not in {x["office"] for x in news} and len(news) < 2:
                    news.append(n)
        m["news"] = news
    X["movers"] = movers

    try:
        ups = T.fetch_upper_limit_stocks(top=100)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 상한가 조회 실패: {str(e)[:60]}")
        ups = []
    X["upper_n"] = len(ups)
    X["uppers"] = []
    for u in ups[:3]:
        st, ph, n = day_disc(u["code"], d)
        if n is not None:
            X["uppers"].append({**u, "phrase": ph, "n": n})

    # 내일 일정
    items = []
    for e in MC.events_between(d, nxt):
        if e["kind"] in ("warn", "holiday"):
            continue
        tonight = e["date"] == d and ("한국 시간 밤" in e.get("detail", "") or "다음날 새벽" in e.get("detail", "") or e["title"].startswith("미국"))
        if e["date"] == nxt or tonight:
            t = e["title"]
            mm = re.match(r"미국 (고용보고서|소비자물가\(CPI\)|PCE 물가) (\d+)월분", t)
            say = f"미국 {mm.group(2)}월 {mm.group(1).replace('소비자물가(CPI)', '소비자물가')}" if mm else t
            items.append({"p": 0, "when": "오늘 밤" if tonight else "내일", "text": say, "say": say + (" 발표" if mm else "")})
    if os.path.exists(A.EXTRA_FILE):
        for x in json.load(open(A.EXTRA_FILE, encoding="utf-8")):
            dd = datetime.date.fromisoformat(x["date"])
            if dd in (d, nxt):
                items.append({"p": 0, "when": "오늘 밤" if dd == d else "내일", "text": x["text"], "say": x["text"]})
    known = set(A.BIGTECH) | set(A.KRUS.values())
    tn = sorted([e for e in us if e["date"] == d and e["name"] in known], key=lambda e: (e["name"] not in A.BIGTECH, e["name"]))
    if tn:
        nm = "·".join(e["name"] for e in tn[:3])
        items.append({"p": 1, "when": "오늘 밤", "text": f"{nm} 실적 (미국 장 마감 후)", "say": f"{nm} 실적 발표"})
    for i in infos.values():
        for e in i["events"]:
            if e["date"] != nxt:
                continue
            if e["kind"] == "ir":
                items.append({"p": 3, "when": "내일", "text": f"{i['name']} 기업설명회" + (f" {e['time']}" if e["time"] else ""), "say": f"{i['name']} 기업설명회"})
            elif e["kind"] == "pay":
                items.append({"p": 2, "when": "내일", "text": f"{i['name']} 신주 납입일", "say": f"{i['name']} 신주 납입일"})
            elif e["kind"] == "list":
                items.append({"p": 2, "when": "내일", "text": f"{i['name']} 신주 상장", "say": f"{i['name']} 신주 상장"})
    for x in A.ipo_week(nxt - datetime.timedelta(days=3), nxt):
        m_ = re.match(r"(\d+)/(\d+)~(\d+)/(\d+)", x["win"])
        end = datetime.date(nxt.year, int(m_[3]), int(m_[4]))
        if x["start"] == nxt:
            items.append({"p": 4, "when": "내일", "text": f"공모주 청약 시작 {x['name']}", "say": f"{x['name']} 청약 시작"})
        elif end == nxt:
            items.append({"p": 4, "when": "내일", "text": f"공모주 청약 마감 {x['name']}", "say": f"{x['name']} 청약 마감"})
    items.sort(key=lambda x: x["p"])
    X["items"] = items
    return X


# ── 대본 ─────────────────────────────────────────────────
def build_script(X):
    d, nxt = X["d"], X["next"]
    lines, scenes, secs = [], [], []

    def add(who, face, text, sc, mem=None, item=None):
        k = len(lines)
        lines.append({"who": who, "face": face, "text": text, "show": "x"})
        scenes.append(sc)
        if mem is not None and item:
            mem.append((*item, k))
        if not secs or secs[-1][0] != sc["section"]:
            secs.append((sc["section"], k))

    def S(key, section, stage, mem=None):
        return {"key": key, "section": section, "stage": stage, "memo": mem}

    mv = X["movers"]
    kp = X["kospi"][-1]
    kd = X["kosdaq"]
    period = f"{d.year}.{d.month:02d}.{d.day:02d} 장 마감"
    X["period"] = period
    up = kp[2] >= 0
    flat = round(kp[2], 2) == 0                    # 보합(표시 0.00%)은 올랐다·내렸다고 하지 않는다
    ords = ["첫 번째", "두 번째", "세 번째"]
    seed = d.toordinal()

    # 후크 — 채널 소개 없이 사실 → 열린 질문 (yt-script)
    names = [m["name"] for m in mv[:2]]
    who = names[0] if len(names) == 1 else f"{names[0]}{'과' if A.has_batchim(names[0]) else '와'} {names[1]}"
    chips = [f"코스피 {kp[2]:+.2f}%"] + [f"{m['name']} {m['rate']:+.1f}%" for m in mv] + ([f"상한가 {X['upper_n']}종목"] if X["upper_n"] else []) + ([f"내일 일정 {len(X['items'])}개"] if X["items"] else [])
    sc = S("title", None, lambda t: C.card_title(period, chips[:8], t, head="오늘 장 마감", sub=f"{d.month}월 {d.day}일 ({WD[d.weekday()]})"))
    add("owl", "inspect", f"오늘 코스피가 {'보합으로 마감했습니다' if flat else f'{abs(kp[2]):.2f}% ' + ('올랐습니다' if up else '내렸습니다')}. 같은 날 {who}에는 어떤 일이 있었을까요?", sc)
    add("owl", "base", "오늘 시장부터 내일 일정까지, 짧게 정리합니다.", sc)
    ant_q = ["저는 내일 뭐가 오르는지가 제일 궁금해요!", "오늘 장 어땠어요? 빨리 알려 주세요!", "제 종목은 괜찮았나요?"][seed % 3]
    add("ant", "excited", ant_q, sc)
    add("owl", "smug", ["예측은 못 합니다. 대신 오늘 있었던 일과 내일 일정은 확실하게 알려 드리죠.",
                        "오를지 내릴지는 아무도 모릅니다. 확인된 사실만 보겠습니다.",
                        "내일 일은 모릅니다. 오늘 확인된 사실과 정해진 일정만 말씀드립니다."][seed % 3], sc)

    # 오늘 시장
    rows = X["kospi"]
    sc = S("idx", "오늘 시장", lambda t: C.card_index(rows, t, f"코스피 종가 · 최근 {len(rows)}거래일", base_idx=0, base_label=None))
    add("owl", "inspect", f"먼저 시장입니다. 코스피는 {kp[1]:,.2f}로 마감했습니다.", sc)
    add("owl", "base", f"코스닥은 {kd[1]:,.2f}, " + ("보합입니다." if round(kd[2], 2) == 0 else f"{abs(kd[2]):.2f}% {'올랐습니다' if kd[2] >= 0 else '내렸습니다'}."), sc)
    dn = sum(1 for r in rows if round(r[2], 2) < 0)
    un = sum(1 for r in rows if round(r[2], 2) > 0)
    add("owl", "inspect", f"최근 {len(rows)}거래일 중 코스피가 내린 날은 {dn}일, 오른 날은 {un}일입니다."
        + (f" 보합은 {len(rows) - dn - un}일입니다." if len(rows) - dn - un else ""), sc)
    if abs(kp[2]) >= 2:
        add("ant", "shock" if not up else "excited", f"하루에 {abs(kp[2]):.2f}%나요?!", sc)
    heads = A.google_news("코스피 마감", d, days=1, must=["코스피"])
    if heads:
        add("owl", "base", f"{A.josa(heads[0]['office'], '은', '는')} '{heads[0]['title']}'라는 제목으로 오늘 시장을 전했습니다.", sc)

    # 종목
    for si, m in enumerate(mv):
        sec = f"{'①②③'[si]} {m['name']}"
        mem = []
        name, rows_ = m["name"], m["rows"]
        label = f"{name} 일봉 · 최근 20거래일"
        info = m["info"]
        upm = m["rate"] > 0
        flat_m = round(m["rate"], 2) == 0              # 보합 종목을 '내렸다'고 말하던 문제(F-1)
        tag = (f"{m['rate']:+.2f}%", C.UP if upm else C.DOWN)
        ev_i = next((i for i, r in enumerate(rows_) if r[0] == d.strftime("%Y%m%d")), len(rows_) - 1) if rows_ else None
        add("owl", "inspect", f"{ords[si]} 종목은 {name}입니다." + (" 오늘 차트부터 보겠습니다." if rows_ else ""),
            S(f"m{si}_draw", sec, (lambda t, r=rows_, l=label: C.card_chart(r, 0, t, "draw", tag=False, label=l)) if rows_ else
              (lambda t, nm=name: C.card_disc([nm], set(), t, title=nm, hot_tag="")), mem), mem, ("종목", name, C.WHITE))
        sc = S(f"m{si}_ev", sec, (lambda t, r=rows_, e=ev_i, tg=tag, l=label: C.card_chart(r, e, t, "event", tag=tg, label=l)) if rows_ else
               (lambda t, nm=name: C.card_disc([nm], set(), t, title=nm, hot_tag="")), mem)
        add("ant", "shock" if abs(m["rate"]) >= 5 else "curious", f"오늘 {'크게 올랐어요' if upm else '많이 떨어졌어요'}!" if abs(m["rate"]) >= 5 else ("오늘은 보합이네요." if flat_m else f"오늘 {abs(m['rate']):.1f}% {'올랐네요' if upm else '내렸네요'}."), sc)
        add("owl", "base" if upm else "inspect",
("보합인 " if flat_m else f"{abs(m['rate']):.2f}% {'올라' if upm else '내려'} ") + f"{m['price']:,}원에 마감했습니다." + (f" 거래대금은 {A.won(m['trade_amount'])}입니다." if X["trade_ok"] else ""), sc,
            mem, ("오늘 등락률", tag[0], tag[1]))
        mem.append(("종가", f"{m['price']:,}원", C.WHITE, len(lines) - 1))
        if X["trade_ok"]:
            mem.append(("거래대금", A.won(m["trade_amount"]), C.YEL, len(lines) - 1))
        if m.get("high52") and m["price"] < m["high52"]:
            gap = (1 - m["price"] / m["high52"]) * 100
            if gap >= 5:
                add("owl", "inspect", f"52주 최고가 {int(m['high52']):,}원과 비교하면 {gap:.0f}% 낮은 가격입니다.", sc, mem, ("52주 고점 대비", f"-{gap:.0f}%", C.DOWN))
            else:
                add("owl", "base", "52주 최고가에 가까운 가격입니다.", sc, mem, ("52주 고점 대비", f"-{gap:.0f}%", C.WHITE))
        if m.get("co") and m["co"].get("sector"):
            mem.append(("업종", m["co"]["sector"][:14], C.WHITE, len(lines) - 1))
        st, ph, n = m["disc"]
        if n is not None:
            if ph:
                add("owl", "inspect", f"오늘 {ph[0]}.", sc, mem, ("오늘 공시", ph[1], C.YEL))
                er = A.day_earnings(m["code"], d) if ph[1] == "영업(잠정)실적" else None
                if er:
                    def _chg(v, up_="늘었고", dn_="줄었고"):
                        return f"{abs(v):.1f}% {up_ if v >= 0 else dn_}"
                    ev_ = S(f"m{si}_er", sec, lambda t, er=er, nm=name: C.card_disc(
                        [f"{er['q']} 매출액 {A.won(er['rev']['cur'])}" + (f" ({er['rev']['yoy']:+.1f}%)" if er["rev"]["yoy"] is not None else ""),
                         f"{er['q']} 영업이익 {A.won(er['op']['cur'])}" + (f" ({er['op']['yoy']:+.1f}%)" if er["op"]["yoy"] is not None else ""),
                         "( ) 안은 전년 같은 분기 대비 · 연결 · 잠정치"], set(), t, title=f"{nm} {er['q']} 잠정실적", hot_tag=""), mem)
                    add("owl", "base", f"{er['q']} 연결 매출액은 {A.won(er['rev']['cur'])}, 영업이익은 {A.won(er['op']['cur'])}입니다. 잠정치입니다.", ev_,
                        mem, ("영업이익", A.won(er["op"]["cur"]), C.WHITE))
                    if er["rev"]["yoy"] is not None and er["op"]["yoy"] is not None:
                        add("owl", "inspect", f"전년 같은 분기와 비교하면 매출은 {_chg(er['rev']['yoy'])}, 영업이익은 {_chg(er['op']['yoy'], '늘었습니다', '줄었습니다')}.", ev_,
                            mem, ("영업이익 전년비", f"{er['op']['yoy']:+.1f}%", C.UP if er["op"]["yoy"] >= 0 else C.DOWN))
                    if er["op"]["qoq"] is not None:
                        add("owl", "inspect", f"직전 분기보다는 영업이익이 {abs(er['op']['qoq']):.1f}% {'늘었습니다' if er['op']['qoq'] >= 0 else '줄었습니다'}.", ev_)
            elif n == 0:
                add("owl", "inspect", "오늘 DART 공시는 없었습니다.", sc, mem, ("오늘 공시", "없음", C.WHITE))
            else:
                add("owl", "inspect", f"오늘 공시는 {n}건이었습니다.", sc, mem, ("오늘 공시", f"{n}건", C.WHITE))
        if m["news"]:
            sc = S(f"m{si}_news", sec, lambda t, nw=m["news"]: C.card_news("오늘 관련 보도", [(n["office"], n["title"]) for n in nw], t), mem)
            add("owl", "inspect", f"{A.josa(m['news'][0]['office'], '은', '는')} '{m['news'][0]['title']}'라고 보도했습니다.", sc)
        for e in info["events"]:
            if e["kind"] == "ir":
                it = [f"{A.md(e['date'])}({WD[e['date'].weekday()]}) 기업설명회(IR) 개최" + (f" {e['time']}" if e["time"] else "")]
                sc = S(f"m{si}_ir", sec, lambda t, it=it, nm=name: C.card_disc(it, set(it), t, title=f"{nm} 앞으로 일정", hot_tag="일정"), mem)
                add("owl", "base", f"{A.md(e['date'])} {WD[e['date'].weekday()]}요일에 기업설명회가 열립니다.", sc, mem, ("기업설명회", A.mdw(e["date"]), C.YEL))
                break
        for e in info["events"]:
            if e["kind"] in ("pay", "list"):
                it = [f"{A.md(e['date'])}({WD[e['date'].weekday()]}) 유상증자 {'납입일' if e['kind'] == 'pay' else '신주 상장'}"]
                sc = S(f"m{si}_rt", sec, lambda t, it=it, nm=name: C.card_disc(it, set(it), t, title=f"{nm} 앞으로 일정", hot_tag="일정"), mem)
                add("owl", "base", f"{A.md(e['date'])}은 {name} 유상증자 {'납입일' if e['kind'] == 'pay' else '신주 상장일'}입니다." +
                    (f" 규모는 {A.won(e['size'])}입니다." if e.get("size") else ""), sc, mem, ("유상증자", A.mdw(e["date"]), C.ORANGE))
                break
        if info["semi"] and not X.get("semi_said"):
            X["semi_said"] = True
            byd = {}
            for e in info["semi"]:
                byd.setdefault(e["date"], []).append(e["name"])
            parts = [f"{WD[dd.weekday()]}요일 {'·'.join(nn)}" for dd, nn in sorted(byd.items())][:3]
            its = [f"{A.md(e['date'])}({WD[e['date'].weekday()]}) {e['name']} 실적 · 미국 {e['when']}" for e in sorted(info["semi"], key=lambda e: e["date"])][:4]
            sc = S(f"m{si}_semi", sec, lambda t, it=its: C.card_disc(it, set(), t, title="반도체 기업 실적 일정", hot_tag=""), mem)
            add("owl", "base", f"같은 반도체 업종에서는 {', '.join(parts)} 순서로 실적을 발표합니다.", sc)

    # 오늘 상한가 공시 점검 — 채널 본래의 '공시로 설명되나'를 한 코너로
    if X["uppers"]:
        its, hot = [], set()
        for u in X["uppers"]:
            s_ = f"{u['name']} +{u['rate']:.1f}% · {A.won(u['trade_amount'])} · " + (u["phrase"][1] if u["phrase"] else ("공시 없음" if u["n"] == 0 else f"공시 {u['n']}건"))
            its.append(s_)
            if u["phrase"]:
                hot.add(s_)
        sc = S("upper", "상한가 공시 점검", lambda t, its=its, hot=hot: C.card_disc(its, hot, t, title=f"오늘 상한가 {X['upper_n']}종목 · 거래대금 상위", hot_tag="사업 공시"))
        add("owl", "inspect", f"오늘 상한가는 {X['upper_n']}종목이었습니다. 거래대금이 큰 순서로 공시를 확인했습니다.", sc)
        ph_ = [u for u in X["uppers"] if u["phrase"]]
        no_ = [u["name"] for u in X["uppers"] if not u["phrase"]]
        if ph_:
            add("owl", "base", ", ".join(f"{A.josa(u['name'], '은', '는')} {u['phrase'][1]} 공시를 냈고" for u in ph_)[:-1] + "습니다." if False else
                " ".join(f"{A.josa(u['name'], '은', '는')} {u['phrase'][1]} 공시를 냈습니다." for u in ph_), sc)
        if no_:
            add("owl", "base", f"{A.josa(A.and_join(no_), '은', '는')} 같은 날 사업 내용 공시가 확인되지 않았습니다.", sc)
        add("ant", "curious", "공시가 있으면 오른 이유가 되는 거예요?", sc)
        add("owl", "doubt", "시점이 겹친다는 것까지만 말할 수 있습니다. 이유라고 단정하진 않습니다.", sc)

    # 내일 일정
    if X["items"]:
        its = [f"{x['when']} {x['text']}" for x in X["items"]][:6]
        sc = S("tmr", "내일 일정", lambda t, its=its: C.card_disc(its, set(), t, title=f"내일({A.md(nxt)} {WD[nxt.weekday()]}) 체크할 일정", hot_tag=""))
        add("owl", "inspect", f"이제 내일 일정입니다. {len(X['items'])}개가 있습니다.", sc)
        sy = [x["say"] for x in X["items"]][:4]
        add("owl", "base", ", ".join(sy[:-1] + [A.josa(sy[-1], "이", "가")]) + " 있습니다.", sc)
        if len(X["items"]) >= 4:
            add("ant", "shock", "내일도 바쁘겠네요!", sc)
    sc = S("end", "한 줄 정리", lambda t: C.card_disc([f"코스피 {kp[1]:,.2f} ({kp[2]:+.2f}%)"] + [f"{m['name']} {m['rate']:+.2f}%" for m in mv] +
                                                        ([f"내일 일정 {len(X['items'])}개"] if X["items"] else []), set(), t, title="오늘 한 줄 정리", hot_tag=""))
    add("owl", "smug", "이 영상은 종목 추천이 아닙니다. 오늘의 시세와 공시, 언론 보도를 정리한 것입니다.", sc)
    add("ant", "excited", ["오늘 가장 눈에 띈 종목은 뭐였나요? 댓글로 알려 주세요!", "내일 가장 기다리는 일정은 뭐예요? 댓글로 알려 주세요!",
                           "여러분이 들고 있는 종목은 오늘 어땠나요? 댓글로 알려 주세요!"][seed % 3], sc)
    add("owl", "base", "내일 장 마감 뒤에 다시 만납니다.", sc)
    X["secs"] = secs
    return lines, scenes


# ── 패키징 ───────────────────────────────────────────────
def thumb_words(X):
    m = X["movers"][0]
    return [m["name"], f"{m['rate']:+.1f}%"]


def make_titles(X, thumb):
    d = X["d"]
    kp = X["kospi"][-1]
    head = f"{d.month}/{d.day} 장마감"
    tails = ["코스피 보합" if round(kp[2], 2) == 0 else f"코스피 {abs(kp[2]):.2f}% {'상승' if kp[2] >= 0 else '하락'}"]
    for m in X["movers"][1:]:
        ph = m["disc"][1]
        tails.append(f"{m['name']} {m['rate']:+.1f}%" + (f", {ph[1]} 공시" if ph else ""))
    m0 = X["movers"][0]
    ph0 = m0["disc"][1]
    tails.append(f"{m0['name']} {m0['rate']:+.1f}%" + (f", {ph0[1]} 공시" if ph0 else ""))
    if X["items"]:
        tails.append(f"내일 일정 {len(X['items'])}개")
    if X["upper_n"]:
        tails.append(f"상한가 {X['upper_n']}종목 공시 점검")
    tails = [t for t in dict.fromkeys(tails) if not any(w in t for w in thumb)]
    cands = []
    for h in (head, f"{d.month}/{d.day} 증시 마감"):
        for k in (1, 2, 3):
            for combo in itertools.combinations(tails, k):
                cands.append(f"{h}｜" + ", ".join(combo))
    scored = []
    for t in dict.fromkeys(cands):
        if len(t) > 60 or A.BANNED.search(t) or any(w in t for w in thumb):
            continue
        sc = (4 if 28 <= len(t) <= 40 else 1 if len(t) < 28 else 2) + 2 * bool(re.search(r"\d", t)) + min(3, t.count(",") + t.count("%"))
        if len(t) > 40:
            sc -= 0 if t[39] in " ｜·," or t[40] in " ｜·," else 2
        scored.append((sc, -len(t), t))
    scored.sort(reverse=True)
    out = [t for _, _, t in scored[:3]] or [f"{head} 사건파일"]
    return out


def make_chapters(X, durs):
    starts = [sum(durs[:i]) for i in range(len(durs))]
    nm = {None: "오늘 한눈에", "오늘 시장": "오늘 코스피·코스닥", "상한가 공시 점검": "오늘 상한가 공시 점검", "내일 일정": "내일 체크할 일정", "한 줄 정리": "한 줄 정리"}
    ch = [(int(starts[k]) if i else 0, nm.get(s) or f"{s} 차트와 공시") for i, (s, k) in enumerate(X["secs"])]
    ok = []
    for i, (s, n) in enumerate(ch):
        end = ch[i + 1][0] if i + 1 < len(ch) else int(sum(durs))
        if ok and end - s < 10:
            continue
        ok.append((s, n))
    while len(ok) > 1 and ok[1][0] < 10:              # 첫 챕터(00:00)도 10초 이상 — 짧으면 다음 챕터를 첫 챕터에 합친다
        del ok[1]
    assert ok[0][0] == 0 and len(ok) >= 3, f"챕터 규칙 위반 {ok}"
    return [f"{s // 60}:{s % 60:02d} {n}" for s, n in ok]


def make_description(X, chapters):
    d = X["d"]
    kp = X["kospi"][-1]
    names = "·".join(m["name"] for m in X["movers"])
    l1 = f"{d.month}월 {d.day}일 장 마감 정리: 코스피 {kp[1]:,.2f}({kp[2]:+.2f}%), {names}의 차트·공시·보도, 내일 일정."
    l2 = "오늘 시장과 많이 움직인 종목, 상한가 공시 점검, 내일 체크할 일정을 정리했습니다. 전망이 아니라 사실 정리입니다."
    try:
        import stock_lf_publish as PB
        other = PB.latest_lf("preview")
    except Exception:  # noqa: BLE001
        other = None
    offices = list(dict.fromkeys(n["office"] for m in X["movers"] for n in m["news"]))
    out = [l1, l2, ""] + ([f"📅 이번 주 일정표: {other['url']}", ""] if other else []) + ["📌 챕터", *chapters, "",
          "📅 출처: 한국거래소(지수·시세, 정규장 기준), DART 전자공시, 나스닥 실적 캘린더, 38커뮤니케이션 공모주 일정"]
    if offices:
        out.append("📰 인용 보도: " + ", ".join(offices))
    out += ["※ 차트는 모양만 보여주는 용도입니다.", "특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "",
            "#주식 #코스피 #장마감 " + " ".join("#" + m["name"].replace(" ", "") for m in X["movers"])]
    return "\n".join(out)


def make_tags(X):
    return list(dict.fromkeys(["장마감", "코스피", "코스닥", "주식", "증시일정", "오늘증시", *[m["name"] for m in X["movers"]]]))[:15]


def make_thumb(X, scenes, lines, durs, words, path):
    from PIL import ImageDraw
    i = next(i for i, s in enumerate(scenes) if s["key"] == "m0_ev")
    starts = [sum(durs[:j]) for j in range(len(durs))]
    fr = C.render(scenes, lines, durs, None, X["period"], HEAD, only_times=[starts[i] + 2.6])[0].convert("RGBA")
    dr = ImageDraw.Draw(fr)
    dr.rounded_rectangle((40, 810, 1880, 1050), radius=40, fill=(255, 214, 40, 255))
    txt = " ".join(words)
    size = 190
    while C.F(size).getlength(txt) > 1700 and size > 90:
        size -= 10
    dr.text((960, 930), txt, font=C.F(size), fill=(24, 24, 30), anchor="mm")
    fr.convert("RGB").resize((1280, 720)).save(path)


# ── 업로드(19시 예약) + 텔레그램 취소/지금공개 ─────────────────
def upload_scheduled(pkg):
    when = T.publish_time()
    url, terr = YU.upload_long(pkg["mp4"], pkg["titles"][0], pkg["description"], tags=pkg["tags"], category_id="25", privacy="private",
                               publish_at=when, channel=sv.CHANNEL, thumbnail=pkg["thumb"])
    try:
        sv.add_to_playlist(url, "daily")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 재생목록 추가 실패: {str(e)[:80]}")
    return url, terr, when


def notify_and_wait(pkg, url, terr, when):
    vid = url.rsplit("/", 1)[-1]
    try:
        import stock_lf_publish as PB
        sv.tg_send_video(PB._preview_copy(pkg["mp4"]), f"🎬 장마감 사건파일 ({int(pkg['total_sec'] // 60)}분 {int(pkg['total_sec'] % 60)}초)")
        sv.tg_send_photo(pkg["thumb"], "썸네일")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 텔레그램 영상 전송 실패: {str(e)[:100]}")
    alt = "\n".join(f"· {sv.esc(t)}" for t in pkg["titles"][1:])
    sv.send(f"✅ <b>{sv.esc(pkg['titles'][0])}</b>\n{url}\n⏰ {when.strftime('%H:%M')} 자동 공개 예정" + (f"\n⚠️ 썸네일 설정 실패: {sv.esc(terr[:100])}" if terr else "")
            + (f"\n\n다른 제목 후보\n{alt}" if alt else "") + f"\n\n숫자·공시가 틀렸으면 아래 [취소]를 눌러 주세요.\n🔊 {sv.esc(TB.status())}",
            [[("❌ 취소(비공개로)", f"dlc:{vid}"), ("▶️ 지금 공개", f"dln:{vid}")]])
    deadline = when.timestamp() + 600
    offset = None
    while time.time() < deadline:
        try:
            r = sv.tg("getUpdates", offset=offset, timeout=30, allowed_updates=["callback_query"])
        except Exception as e:  # noqa: BLE001
            time.sleep(5)
            continue
        for up in r.get("result", []):
            offset = up["update_id"] + 1
            cb = up.get("callback_query")
            if not cb:
                continue
            data = cb.get("data", "")
            if not data.startswith(("dlc:", "dln:")):
                continue
            # 주인 채팅에서, 방금 올린 이 영상의 버튼만 — callback_data 는 클라이언트가 임의로 만들 수 있다
            if str(cb["message"]["chat"]["id"]) != str(sv.tg_chat_id()) or data[4:] != vid:
                continue
            try:
                sv.tg("answerCallbackQuery", callback_query_id=cb["id"])
            except Exception:  # noqa: BLE001
                pass
            if data.startswith("dlc:"):
                sv.set_privacy(data[4:], "private")
                sv.send("🗑 예약을 취소하고 비공개로 두었습니다. (스튜디오에서 삭제하거나 고쳐서 올리세요)")
                return
            sv.set_privacy(data[4:], "public")
            sv.send("▶️ 지금 공개했습니다.")
            return


# ── 실행 ─────────────────────────────────────────────────
def run(d, facts_only=False, stills=False, upload=True):
    X = collect(d)
    lines, scenes = build_script(X)
    A.lint_script(lines)
    log(f"  종목 {[m['name'] for m in X['movers']]} · 상한가 {X['upper_n']} · 내일 일정 {len(X['items'])}개 · 대사 {len(lines)}줄 {sum(len(x['text']) for x in lines)}자")
    if facts_only:
        for ln in lines:
            print(f"[{ln['who']}/{ln['face']}] {ln['text']}")
        return X
    if stills:
        from PIL import Image
        durs = [3.0] * len(lines)
        pick, seen = [], set()
        for i, sc in enumerate(scenes):
            if sc["key"] not in seen:
                pick.append(i)
                seen.add(sc["key"])
        shots = C.render(scenes, lines, durs, None, X["period"], HEAD, only_times=[3.0 * i + 2.6 for i in pick])
        for n in range(0, len(shots), 6):
            sheet = Image.new("RGB", (1920, 1620))
            for j, im in enumerate(shots[n:n + 6]):
                sheet.paste(im.resize((960, 540)), ((j % 2) * 960, (j // 2) * 540))
            p = os.path.join(OUT_DIR, f"daily_sheet_{d.isoformat()}_{n // 6}.jpg")
            sheet.save(p, quality=88)
            print(p)
        return X
    TB.prepare(lines)
    segs, durs = D.synth_lines(lines)
    TB.record(lines)
    total = sum(durs)
    log(f"  TTS {'OpenAI' if D._tc.get('dead') else D.TTS_ENGINE} · 총 {total:.0f}초")
    if total > MAX_SEC:
        raise RuntimeError(f"길이 {total:.0f}초 — 5분 초과")
    if total < MIN_SEC:
        raise RuntimeError(f"길이 {total:.0f}초 — 재료 부족")
    out_dir = os.path.join(sv.OUT, d.isoformat())
    os.makedirs(out_dir, exist_ok=True)
    mp4 = os.path.join(out_dir, f"상따도감_장마감사건파일_{d.isoformat()}.mp4")
    vid = os.path.join(OUT_DIR, f"daily_video_{d.isoformat()}.mp4")
    ev, tot = C.render(scenes, lines, durs, vid, X["period"], HEAD)
    D.mux(vid, segs, ev, tot, mp4)
    words = thumb_words(X)
    titles = make_titles(X, words)
    chapters = make_chapters(X, durs)
    thumb = os.path.splitext(mp4)[0] + "_thumb.png"
    make_thumb(X, scenes, lines, durs, words, thumb)
    pkg = {"kind": "daily", "mp4": mp4, "thumb": thumb, "titles": titles, "description": make_description(X, chapters), "tags": make_tags(X),
           "total_sec": total, "chapters": chapters}
    json.dump(pkg, open(os.path.splitext(mp4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"  제목 후보 {titles} · 썸네일 '{' '.join(words)}'")
    if upload:
        url, terr, when = upload_scheduled(pkg)
        try:
            led = json.load(open(LEDGER, encoding="utf-8")) if os.path.exists(LEDGER) else []
            led.append({"date": d.isoformat(), "codes": [m["code"] for m in X["movers"]], "url": url, "title": titles[0]})
            json.dump(led, open(LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            import stock_lf_publish as PB
            lg = PB.lf_ledger()
            lg.append({"date": d.isoformat(), "kind": "daily", "title": titles[0], "url": url})
            json.dump(lg, open(PB.LF_LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ 장부 기록 실패: {str(e)[:80]}")
        notify_and_wait(pkg, url, terr, when)
    return pkg


if __name__ == "__main__":
    for s_ in (sys.stdout, sys.stderr):
        try:
            s_.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="장 마감 날짜 YYYY-MM-DD (기본: 오늘)")
    ap.add_argument("--facts-only", action="store_true")
    ap.add_argument("--stills", action="store_true")
    ap.add_argument("--no-upload", action="store_true")
    a = ap.parse_args()
    d = datetime.date.fromisoformat(a.date) if a.date else datetime.date.today()
    if not MC.is_krx_trading_day(d):
        print(f"{d} 은 거래일이 아님 — 건너뜀")
        sys.exit(0)
    try:
        run(d, a.facts_only, a.stills, not a.no_upload)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        if not (a.facts_only or a.stills or a.no_upload):
            sv.send(f"⚠️ 오늘 「장마감 사건파일」 제작 실패: {sv.esc(str(e)[:300])}")
        raise
