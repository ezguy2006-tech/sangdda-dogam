# -*- coding: utf-8 -*-
"""합성 입력 — 코스피 7일·종목 3개(차트·공시·보도)·상한가 3개·내일 일정 5개(장마감), 주간 일정표 F.
seed 로 숫자를 흔들어 같은 불변식을 여러 입력에서 검사한다(속성 테스트)."""
import datetime
import random

D = datetime.date

EARN_DOC = ("연결재무제표 기준 영업(잠정)실적(공정공시) (단위 : 백만원, %) 당기실적 2026-07-01 ~ 2026-09-30 "
            "매출액 당해실적 31,597,447 33,037,055 -4.4 - 28,686,037 10.1 - "
            "영업이익 당해실적 2,433,618 2,467,000 -1.4 - 1,830,000 33.0 - ")


def chart(rnd, d, start):
    rows, c = [], start
    day = d - datetime.timedelta(days=30)
    while day <= d:
        if day.weekday() < 5:
            o = c
            c = int(c * (1 + rnd.uniform(-0.03, 0.03)))
            rows.append([day.strftime("%Y%m%d"), o, max(o, c), min(o, c), c, 1000])
        day += datetime.timedelta(days=1)
    return rows[-20:]


def kospi_rows(rnd, d, n=7):
    rows, c, day = [], 4000.0, d - datetime.timedelta(days=12)
    while day <= d:
        if day.weekday() < 5:
            r = round(rnd.uniform(-2.5, 2.5), 2)
            c = round(c * (1 + r / 100), 2)
            rows.append((day.isoformat(), c, r))
        day += datetime.timedelta(days=1)
    return rows[-n:]


def daily_X(seed=0, d=D(2026, 11, 3)):
    rnd = random.Random(seed)
    nxt = d + datetime.timedelta(days=1)
    movers = []
    names = [("000660", "SK하이닉스", 210_000), ("123450", "가나바이오", 8_000), ("654320", "다라전자", 15_000)]
    discs = [(["영업(잠정)실적(공정공시)"], ("영업 잠정실적을 공시했습니다", "영업(잠정)실적"), 1),
             ([], None, 0),
             (["단일판매ㆍ공급계약체결", "기타"], ("단일판매·공급계약을 공시했습니다", "공급계약"), 2)]
    for i, (code, name, px) in enumerate(names):
        rate = round(rnd.choice([1, -1]) * rnd.uniform(3, 25), 2)
        price = int(px * (1 + rate / 100))
        ev = []
        if i == 0:
            ev.append({"kind": "ir", "date": nxt, "time": "16:00"})
        if i == 1:
            ev.append({"kind": "pay", "date": nxt, "size": rnd.choice([12_500_000_000, 8_250_000_000]), "pay": nxt})
        movers.append({"code": code, "name": name, "rate": rate, "price": price,
                       "trade_amount": rnd.randint(30, 3000) * 100_000_000, "high52": price * rnd.choice([1.02, 1.3]),
                       "info": {"events": ev, "semi": []}, "co": {"sector": "반도체"},
                       "disc": discs[i], "rows": chart(rnd, d, px),
                       "news": [{"office": "연합뉴스", "title": f"{name} 실적 발표"}] if i != 1 else []})
    uppers = [{"code": f"9{i}0000", "name": nm, "rate": 29.9 + i * 0.05, "trade_amount": rnd.randint(50, 900) * 100_000_000,
               "phrase": ph, "n": n}
              for i, (nm, ph, n) in enumerate([("마바로봇", ("최대주주 변경을 공시했습니다", "최대주주 변경"), 1),
                                               ("사아소재", None, 0), ("자차테크", None, 3)])]
    items = [{"p": 0, "when": "오늘 밤", "text": "미국 10월 고용보고서", "say": "미국 10월 고용보고서 발표"},
             {"p": 1, "when": "오늘 밤", "text": "엔비디아 실적 (미국 장 마감 후)", "say": "엔비디아 실적 발표"},
             {"p": 2, "when": "내일", "text": "가나바이오 신주 납입일", "say": "가나바이오 신주 납입일"},
             {"p": 3, "when": "내일", "text": "SK하이닉스 기업설명회 16:00", "say": "SK하이닉스 기업설명회"},
             {"p": 4, "when": "내일", "text": "공모주 청약 시작 카타로보", "say": "카타로보 청약 시작"}]
    kp = kospi_rows(rnd, d)
    return {"d": d, "next": nxt, "kospi": kp, "kosdaq": (d.isoformat(), 900.12, round(rnd.uniform(-3, 3), 2)),
            "movers": movers, "trade_ok": True, "infos": {}, "upper_n": 3 + seed % 20, "uppers": uppers, "items": items}


def week_F(seed=0, sun=D(2026, 11, 8)):
    import market_calendar as MC
    rnd = random.Random(seed)
    mon, fri = sun + datetime.timedelta(days=1), sun + datetime.timedelta(days=5)
    days = [mon + datetime.timedelta(days=i) for i in range(5)]
    us = [{"date": days[2], "name": "엔비디아", "sym": "NVDA", "when": "장 마감 후"},
          {"date": days[2], "name": "AMD", "sym": "AMD", "when": "장 마감 후"}]
    mv_rate = round(rnd.choice([1, -1]) * rnd.uniform(5, 20), 2)
    hynix = {"code": "000660", "name": "SK하이닉스", "score": 5, "rows": chart(rnd, sun - datetime.timedelta(days=2), 200_000),
             "news": [{"office": "한국경제", "title": "하이닉스 HBM 공급 확대"}],
             "move": {"date": sun - datetime.timedelta(days=4), "rate": mv_rate, "close": None, "phrase": None},
             "events": [{"kind": "ir", "date": days[3], "time": "16:00"}], "semi": us}
    pay = {"kind": "pay", "date": days[1], "disc_date": sun - datetime.timedelta(days=30), "fix": False, "pay": days[1],
           "list": days[1] + datetime.timedelta(days=14), "method": "제3자배정", "shares": 2_500_000, "price": 5_000,
           "size": 12_500_000_000}
    abc = {"code": "123450", "name": "가나바이오", "score": 4, "rows": [], "news": [], "move": None, "semi": [], "events": [pay]}
    k = kospi_rows(rnd, sun - datetime.timedelta(days=2), 7)
    return {"sun": sun, "mon": mon, "fri": fri, "lmon": sun - datetime.timedelta(days=6), "lfri": sun - datetime.timedelta(days=2),
            "days": days, "kospi": {"rows": k, "base_idx": 1, "week_pct": (k[-1][1] / k[1][1] - 1) * 100},
            "macro": [e for e in MC.events_between(mon, fri) if e["kind"] != "warn"], "us": us,
            "ipo": [{"name": "카타로보", "start": days[1], "win": f"{days[1].month}/{days[1].day}~{days[2].month}/{days[2].day}",
                     "price": "12,000", "fixed": True, "broker": "OO증권"}],
            "infos": [hynix, abc], "focus": [hynix, abc], "outlook": [{"office": "한국경제", "title": "美 CPI 앞둔 증시"}]}
