# -*- coding: utf-8 -*-
"""2026-10-10(토) 주간 정리 — 10/6~10/8 (1회용 드라이버).

이번 주엔 Shorts가 하나도 업로드되지 않아(10/6·7 대본 검증 실패, 10/8 미제작) stock_weekly의 기본 소재
(업로드된 Shorts)가 없다. 대신 매일 15:40 텔레그램 후보로 올라왔던 종목(logs/stock_2026-10-0X.log)을 쓴다.
거래대금은 그날 후보 기록 값, 빅텐츠만 기록이 없어 공식 종가×거래량으로 어림(약).

  python weekly_1010.py --facts     # 후보 9종목 판정만 보기
  python weekly_1010.py             # 고른 종목으로 영상 제작(텔레그램 전송 안 함)
"""
import datetime
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import lf_engine as E  # noqa: E402
import market_calendar as MC  # noqa: E402
import stock_longform as L  # noqa: E402
import stock_ticker as T  # noqa: E402
import stock_video as sv  # noqa: E402
import stock_weekly as WK  # noqa: E402

log = sv.log
SAT = datetime.date(2026, 10, 10)
CANDS = [  # (사건일, 코드, 이름, 거래대금(억, 후보 기록), 대형주)
    ("2026-10-06", "042510", "라온시큐어", 782, False),
    ("2026-10-06", "047920", "HLB제약", 529, False),
    ("2026-10-06", "003670", "포스코퓨처엠", 1038, True),
    ("2026-10-07", "278650", "HLB바이오스텝", 300, False),
    ("2026-10-07", "002720", "국제약품", 264, False),
    ("2026-10-08", "419050", "삼기에너지솔루션즈", 539, False),
    ("2026-10-08", "084670", "동양고속", 508, False),
    ("2026-10-08", "210120", "빅텐츠", None, False),
    ("2026-10-08", "207940", "삼성바이오로직스", 988, True),
]
PICK = None   # --facts 결과를 보고 채운다


def spec(ev, code, name, eok, major):
    if eok is None:
        r = next(x for x in L.fetch_official_prices(code, 10) if x["date"] == ev)
        eok = int(r["close"] * r["vol"] / 1e8)
    news = [n for n in T.fetch_stock_news(code, top=8)]
    return {"code": code, "name": name, "event": ev, "plan_path": None, "short_id": None, "short_title": None,
            "is_major": major, "trade_amount": eok * 100_000_000, "news": news, "accum_upper": None, "verdict_short": None}


def collect(names=None):
    mon, fri = SAT - datetime.timedelta(days=5), SAT - datetime.timedelta(days=1)
    days = MC.trading_days(mon, fri)
    fri_eff = days[-1]
    work = os.path.join(L.LF_WORK, "weekly_" + SAT.isoformat())
    os.makedirs(work, exist_ok=True)
    stocks = []
    for c in CANDS:
        if names and c[2] not in names:
            continue
        s = WK.stock_facts(spec(*c), fri_eff, work)
        log(f"  {s['name']} {s['event']} {WK.pct(s['ratio'])} 거래량 {s['vol_mult']}배 공시 {len(s['disc'])}(당일 {len(s['day_disc'])}) "
            f"재료기사 {len(s['mat_news'])} → 판정 {s['verdict']} ({s['why']})")
        stocks.append(s)
    W = {"saturday": SAT.isoformat(), "mon": mon, "fri": fri, "trading_days": days, "stocks": stocks,
         "market": WK.market_facts(mon, fri_eff), "followup": WK.prev_week_followup(SAT, fri_eff), "work": work,
         "source_label": "매일 장 마감 후 상따도감이 확인한 상한가·대형주 후보 종목"}
    return W


if __name__ == "__main__":
    for s_ in (sys.stdout, sys.stderr):
        try:
            s_.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    if "--facts" in sys.argv:
        W = collect()
        print(json.dumps(W["followup"], ensure_ascii=False, default=str)[:500])
        sys.exit()
    names = [x for x in sys.argv[1:] if not x.startswith("--")] or PICK
    W = collect(names)
    json.dump({"saturday": SAT.isoformat(), "stocks": [
        {"name": s["name"], "code": s["code"], "event": s["event"], "close": s["close"], "ratio": s["ratio"],
         "verdict": s["verdict"]} for s in W["stocks"]]},
        open(os.path.join(WK.WEEKS_DIR, SAT.isoformat() + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    secs = WK.build_sections(W)
    out_mp4 = os.path.join(sv.OUT, SAT.isoformat(), f"상따도감_주간정리_{SAT.isoformat()}.mp4")
    job = E.Job(W["work"], out_mp4, kind="토요일 한 주 정리", length="10~12분")
    meta = job.build(secs)
    titles, star = WK.make_title(W)
    thumb = os.path.splitext(out_mp4)[0] + "_thumb.png"
    WK.make_thumb(W, star, thumb)
    pkg = {"kind": "weekly", "mp4": out_mp4, "thumb": thumb, "titles": titles, "description": WK.make_description(W, meta),
           "total_sec": meta["total_sec"], "chapters": meta["chapters"]}
    json.dump(pkg, open(os.path.splitext(out_mp4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"완성 {meta['total_sec']:.0f}초 · 제목 후보 {titles}")
