# -*- coding: utf-8 -*-
"""상따도감 — 토요일 주간 롱폼 (12분, 16:9) 제작기.

이번 주 이미 올린 Shorts 5개(포스코퓨처엠·뷰티스킨·한국첨단소재·SK하이닉스·선도전기)를 묶어
"공시로 이유가 확인된 건 몇 개였나"를 검증하는 영상. 새로 취재하지 않는다(사용자 지시) —
각 종목의 plan.json에 저장된 소재(공시·뉴스)에 시세·공시 원문만 더해서 쓴다.

설계 원칙 (Shorts 파이프라인 stock_ticker.py와 같은 원칙 + 롱폼 고유 사항):
- 시각 자료(차트·표·공시 카드)는 전부 코드가 실제 데이터로 직접 그린다. LLM은 숫자를 못 만진다.
  → 나레이션은 비트(beat)마다 팩트시트를 받아 쓰고, 화면은 그 비트의 고정 시각 자료가 나온다.
- 등락률은 네이버 모바일 API(m.stock.naver.com)의 '공식 등락률' 필드를 쓴다. 일봉(siseJson)의
  종가는 넥스트레이드 애프터마켓 가격이 섞여 있어서 직접 계산하면 화면 표시값과 1% 안팎 어긋난다
  (SK하이닉스 공식 +5.96% vs 직접계산 +4.7% — 2026-09-19 실측).
- 매수·매도 권유·목표가·"진짜/가짜" 낙인 금지. "공시로 설명되는가"라는 사실만 O/X로 판정한다.
"""
import ast
import datetime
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

import stock_video as sv  # noqa: E402
import pipeline  # noqa: E402

log = sv.log
OUT = sv.OUT
LF_WORK = os.path.join(sv.WORK, "longform")
os.makedirs(LF_WORK, exist_ok=True)

_M = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}

# 이번 주 이미 올린 Shorts (지시서 순서 그대로: 대형주 케이스 → 공시 있는 상한가 → 공시 없는 테마 …)
WEEK_SET = [
    {"code": "003670", "name": "포스코퓨처엠", "plan": "2026-09-17/포스코퓨처엠_003670", "event": "2026-09-17",
     "short_id": "Kadk-tmE4qE"},
    {"code": "406820", "name": "뷰티스킨", "plan": "2026-09-16/뷰티스킨_406820", "event": "2026-09-16",
     "short_id": "VuxLSxW-vBE"},
    {"code": "062970", "name": "한국첨단소재", "plan": "2026-09-16/한국첨단소재_062970", "event": "2026-09-15",
     "short_id": "NqRtIqh5WJY"},
    {"code": "000660", "name": "SK하이닉스", "plan": "2026-09-18/SK하이닉스_000660", "event": "2026-09-18",
     "short_id": "CCPA3n-Z_Rk"},
    {"code": "007610", "name": "선도전기", "plan": "2026-09-18/선도전기_007610", "event": "2026-09-18",
     "short_id": "NuyMbHo0DyY"},
]
WEEK_LABEL = "9/14~9/18"


def _num(s):
    return float(str(s).replace(",", "")) if s not in (None, "") else 0.0


def fetch_official_prices(code, n=30):
    """오래된 → 최신 순. 등락률(ratio)은 공식 값."""
    r = requests.get(f"https://m.stock.naver.com/api/stock/{code}/price",
                     params={"pageSize": n, "page": 1}, headers=_M, timeout=20)
    r.raise_for_status()
    rows = []
    for it in r.json():
        rows.append({
            "date": it["localTradedAt"], "close": _num(it["closePrice"]),
            "chg": _num(it["compareToPreviousClosePrice"]), "ratio": _num(it["fluctuationsRatio"]),
            "open": _num(it["openPrice"]), "high": _num(it["highPrice"]), "low": _num(it["lowPrice"]),
            "vol": int(it["accumulatedTradingVolume"]),
        })
    return sorted(rows, key=lambda x: x["date"])


def fetch_index(sym, n=10):
    r = requests.get(f"https://m.stock.naver.com/api/index/{sym}/price",
                     params={"pageSize": n, "page": 1}, headers=_M, timeout=20)
    r.raise_for_status()
    rows = [{"date": it["localTradedAt"], "close": _num(it["closePrice"]),
             "ratio": _num(it["fluctuationsRatio"])} for it in r.json()]
    return sorted(rows, key=lambda x: x["date"])


def fetch_dart_text(rcept_no):
    """공시 원문(XML)을 평문으로. DART 키는 .env의 DART_API_KEY."""
    key = pipeline.CFG.get("DART_API_KEY", "").strip()
    r = requests.get("https://opendart.fss.or.kr/api/document.xml",
                     params={"crtfc_key": key, "rcept_no": rcept_no}, timeout=30)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    xml = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml)).strip()


def parse_supply_contract(text):
    """단일판매ㆍ공급계약체결 공시에서 핵심 필드를 뽑는다(없으면 None)."""
    def g(pat, flags=0):
        m = re.search(pat, text, flags)
        return m.group(1).strip() if m else None
    amount = g(r"계약금액 총액\(원\)\s*([\d,]+)")
    sales = g(r"최근 매출액\(원\)\s*([\d,]+)")
    ratio = g(r"매출액 대비\(%\)\s*([\d.]+)")
    if not (amount and ratio):
        return None
    return {
        "계약금액(억원)": round(_num(amount) / 1e8, 1),
        "최근 매출액(억원)": round(_num(sales) / 1e8, 1) if sales else None,
        "매출액 대비(%)": _num(ratio),
        "계약상대방": g(r"계약상대방\s*(.+?)\s*-\s*최근 매출액"),
        "공급지역": g(r"판매ㆍ공급지역\s*(.+?)\s*5\. 계약기간"),
        "계약기간": g(r"시작일\s*([\d-]+)\s*종료일\s*([\d-]+)") and
                    "%s ~ %s" % re.search(r"시작일\s*([\d-]+)\s*종료일\s*([\d-]+)", text).groups(),
        "대금지급조건": g(r"대금지급 조건 등\s*(.+?)\s*7\. 판매ㆍ공급방식"),
        "유의사항": g(r"10\. 기타 투자판단에 참고할 사항\s*(.+?)\s*※ 관련공시") or
                    g(r"10\. 기타 투자판단에 참고할 사항\s*(.+)"),
    }


def _ma(rows, key, end, n):
    seg = [r[key] for r in rows[max(0, end - n):end] if r["vol"] > 0]     # 거래정지일(거래량 0)은 평균에서 제외
    return sum(seg) / len(seg) if seg else 0.0


def build_stock_facts(spec):
    d = json.load(open(os.path.join(sv.OUT, spec["plan"] + ".plan.json"), encoding="utf-8"))
    mat = d["material"]
    rows = fetch_official_prices(spec["code"], 30)
    ev = next(i for i, r in enumerate(rows) if r["date"] == spec["event"])
    er = rows[ev]
    prev_close = er["close"] - er["chg"]                    # 공식 전일 종가
    avg20 = _ma(rows, "vol", ev, 20)
    after = rows[ev + 1:]
    trading = [r for r in rows if r["vol"] > 0]               # 거래정지일(시가·고가·저가 0)은 차트에서 뺀다
    t_ev = next(i for i, r in enumerate(trading) if r["date"] == spec["event"])
    chart_ev = min(14, t_ev)
    chart_rows = trading[t_ev - chart_ev:]
    facts = {
        "name": spec["name"], "code": spec["code"], "short_id": spec["short_id"],
        "is_major": bool(mat.get("is_major")), "event_date": spec["event"],
        "event": {
            "ratio": er["ratio"], "close": er["close"], "open": er["open"], "high": er["high"], "low": er["low"],
            "high_ratio": round((er["high"] - prev_close) / prev_close * 100, 2),
            "low_ratio": round((er["low"] - prev_close) / prev_close * 100, 2),
            "vol": er["vol"], "vol_multiple": round(er["vol"] / avg20, 1) if avg20 else None,
            "trade_amount_eok": mat["trade_amount"] // 100_000_000,
        },
        "week": [r for r in rows if "2026-09-14" <= r["date"] <= "2026-09-18"],
        "chart_rows": chart_rows,                              # 이벤트일 앞 14거래일 + 이후 전부(거래정지일 제외)
        "event_idx_in_chart": chart_ev,
        "after": [{"date": r["date"], "ratio": r["ratio"], "close": r["close"]} for r in after],
        "after_cum_pct": round((after[-1]["close"] - er["close"]) / er["close"] * 100, 1) if after else None,
        "accum_upper": mat.get("accum_upper"), "continual_upper": mat.get("continual_upper"),
        "disclosures": [], "has_disclosure": bool(mat.get("has_disclosure")),
        "news": [{"office": n["office"], "title": n["title"], "body": n["body"][:300],
                  "datetime": n["datetime"]} for n in mat.get("news", [])],
        "short_title": d["plan"].get("yt_title"),
    }
    for x in mat.get("disclosures", []):
        item = {"date": x["date"], "title": x["title"].strip(), "filer": x["filer"], "rcept_no": x["rcept_no"]}
        try:
            txt = fetch_dart_text(x["rcept_no"])
            item["contract"] = parse_supply_contract(txt)
            item["doc_excerpt"] = txt[:1200]
        except Exception as e:
            log(f"  ⚠ 공시 원문 조회 실패({x['rcept_no']}): {str(e)[:60]}")
        facts["disclosures"].append(item)
    return facts


def build_week_facts():
    log("팩트 수집 중 (공식 시세·공시 원문·지수)...")
    stocks = [build_stock_facts(s) for s in WEEK_SET]
    kospi, kosdaq = fetch_index("KOSPI", 10), fetch_index("KOSDAQ", 10)
    wk = lambda rows: [r for r in rows if "2026-09-14" <= r["date"] <= "2026-09-18"]
    prev_fri = lambda rows: next(r for r in rows if r["date"] == "2026-09-11")
    facts = {
        "kospi": {"days": wk(kospi), "week_pct": round((wk(kospi)[-1]["close"] / prev_fri(kospi)["close"] - 1) * 100, 2),
                  "prev_close": prev_fri(kospi)["close"]},
        "kosdaq": {"days": wk(kosdaq), "week_pct": round((wk(kosdaq)[-1]["close"] / prev_fri(kosdaq)["close"] - 1) * 100, 2)},
        "stocks": stocks,
    }
    n_disc = sum(1 for s in stocks if s["has_disclosure"])
    facts["n_disclosure"] = n_disc
    json.dump(facts, open(os.path.join(LF_WORK, "facts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return facts


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    f = build_week_facts()
    print("KOSPI 주간", f["kospi"]["week_pct"], "% / KOSDAQ 주간", f["kosdaq"]["week_pct"], "%")
    for s in f["stocks"]:
        e = s["event"]
        print(f"- {s['name']} {s['event_date']} 공식{e['ratio']}% 종가{e['close']:.0f} 장중{e['low_ratio']}~{e['high_ratio']}% "
              f"거래량배수{e['vol_multiple']} 거래대금{e['trade_amount_eok']}억 공시{len(s['disclosures'])}건 "
              f"이후{[a['ratio'] for a in s['after']]} 누적{s['after_cum_pct']}")
        for dd in s["disclosures"]:
            print("   공시:", dd["date"], dd["title"], "| 계약:", dd.get("contract") and {k: v for k, v in dd["contract"].items() if k != "유의사항"})
