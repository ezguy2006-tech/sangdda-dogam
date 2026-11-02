# -*- coding: utf-8 -*-
"""상따도감 — 상한가 티커 지정 소재 파이프라인 (2026-09-16 전면 개편).

기존 stock_video.py는 펨코 주식 게시판 인기글을 재료로 썼는데, 조회수가 90일 평균 723회에
갇혀 있었다. 사용자가 가져온 외부 분석(실제 채널 데이터 기반)의 핵심 진단은 "뉴스 요약이지
주식 판단이 아니다" — 종목·티커·근거·판단 1줄이 없어서 "그래서 사? 말아?"가 안 나온다는 것.

그래서 소재 자체를 3층으로 새로 짠다:
  1층 — 오늘 상한가 종목 중 거래대금 상위 (네이버 랭킹 API, 화면 스크래핑 아님)
  2층 — DART 공시로 급등 사유 검증 (opendart.fss.or.kr, 무료 공식 API)
  3층 — 종목 뉴스로 맥락 보강 (네이버 종목뉴스 API)

★2층이 핵심이자 유일한 진짜 리스크 지점이다. "공시 없음"은 사실이어야지 "못 찾아서 없다고
잘못 말하는 것"이면 안 된다 — 그래서 DART_API_KEY가 없으면 조용히 넘어가지 않고 그 종목을
아예 후보에서 뺀다(fetch_material의 raise 참고). 화면 스크래핑으로 억지로 때우지 않는다.

렌더링·TTS·업로드·텔레그램 인프라는 stock_video.py(sv) 것을 그대로 재사용한다 — 카드
시스템·켄번즈 배경·2단 배속 TTS 등은 이미 실측으로 튜닝된 값이라 건드리지 않는다.
"""
import datetime
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
for p in (BASE,):
    if p not in sys.path:
        sys.path.insert(0, p)

import stock_video as sv  # noqa: E402  (렌더링·TTS·업로드·텔레그램 재사용)
import hotissue_video as hv  # noqa: E402
import clip_auto  # noqa: E402
import pipeline  # noqa: E402

log = sv.log

WORK = sv.WORK
OUT = sv.OUT
CORP_CODE_CACHE = os.path.join(WORK, "dart_corp_codes.json")
CORP_CODE_MAX_AGE_DAYS = 30      # 상장폐지·신규상장 반영을 위해 주기적으로 갱신

NAVER_RANK_API = "https://stock.naver.com/api/domestic/market/stock/default"
NAVER_NEWS_API = "https://stock.naver.com/api/domestic/detail/news"
NAVER_CHART_API = "https://api.finance.naver.com/siseJson.naver"   # 공개 일별시세, 키 불필요
DART_API = "https://opendart.fss.or.kr/api"
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://stock.naver.com/"}

UPPER_LIMIT_RATE = 29.5   # 이론상 +30%, 반올림·집계 오차 감안해 살짝 낮게 잡는다


# ─────────────────────────────────────────────────────────
# 1층 — 상한가 랭킹 (네이버 내부 API, 화면 스크래핑 아님)
# ─────────────────────────────────────────────────────────
def fetch_upper_limit_stocks(top=3, pool=100):
    """오늘 상한가(+29.5% 이상) 종목 중 거래대금 상위 top개를 뽑는다."""
    import requests

    r = requests.get(NAVER_RANK_API, params={"tradeType": "KRX", "marketType": "ALL",
                                              "orderType": "up", "startIdx": 0, "pageSize": pool},
                     headers=_HEADERS, timeout=15)
    r.raise_for_status()
    items = r.json()
    upper = [it for it in items if float(it.get("prevChangeRate") or 0) >= UPPER_LIMIT_RATE]
    upper.sort(key=lambda it: int(it.get("tradeAmount") or 0), reverse=True)
    out = []
    for it in upper[:top]:
        out.append({
            "code": it["itemcode"], "name": it["itemname"],
            "rate": float(it.get("prevChangeRate") or 0),
            "price": int(it.get("nowPrice") or 0),
            "trade_amount": int(it.get("tradeAmount") or 0),      # 원 단위
            "continual_upper": int(it.get("continualUpperLimit") or 0),
            "accum_upper": int(it.get("accumUpper") or 0),
            "sales_growth": it.get("salesIncreasingRate"),
            "op_growth": it.get("operatingProfitIncreasingRate"),
            "debt_total": it.get("debtTotal"), "asset_total": it.get("propertyTotal"),
        })
    return out


# ─────────────────────────────────────────────────────────
# 2층 — DART 공시 (급등 사유 검증, 유일한 진짜 리스크 지점)
# ─────────────────────────────────────────────────────────
def _load_corp_map(force=False):
    if not force and os.path.exists(CORP_CODE_CACHE):
        age_days = (datetime.datetime.now().timestamp() - os.path.getmtime(CORP_CODE_CACHE)) / 86400
        if age_days < CORP_CODE_MAX_AGE_DAYS:
            return json.load(open(CORP_CODE_CACHE, encoding="utf-8"))

    key = pipeline.CFG.get("DART_API_KEY", "").strip()
    if not key:
        return {}
    import io
    import zipfile

    import requests
    log("  DART 회사코드 매핑표 갱신 중 (최초 1회 또는 30일 경과)...")
    r = requests.get(f"{DART_API}/corpCode.xml", params={"crtfc_key": key}, timeout=30)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    xml = z.read(z.namelist()[0]).decode("utf-8")
    mapping = {}
    for block in re.findall(r"<list>(.*?)</list>", xml, re.S):
        code_m = re.search(r"<stock_code>([^<]*)</stock_code>", block)
        corp_m = re.search(r"<corp_code>([^<]*)</corp_code>", block)
        name_m = re.search(r"<corp_name>([^<]*)</corp_name>", block)
        code = (code_m.group(1) if code_m else "").strip()
        if code:
            mapping[code] = {"corp_code": corp_m.group(1).strip(), "corp_name": name_m.group(1).strip()}
    os.makedirs(WORK, exist_ok=True)
    json.dump(mapping, open(CORP_CODE_CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    log(f"  상장사 {len(mapping)}개 매핑 저장")
    return mapping


def fetch_dart_disclosures(stock_code, days=7):
    """DART 공시를 확인한다.

    반환값 3가지를 반드시 구분해야 한다 (섞으면 '팩트가 생명' 원칙이 깨진다):
    - None: 확인 자체를 못 함(키 없음·매핑 실패·API 오류) — "공시 없음"이라고 말하면 안 된다.
    - []:   확인했고 실제로 공시가 없음 — 이게 진짜 "공시 없이 급등"이다.
    - [...]: 공시 목록.
    """
    key = pipeline.CFG.get("DART_API_KEY", "").strip()
    if not key:
        log("  ⚠ DART_API_KEY 없음 — 공시 확인 불가(공시없음과 다름)")
        return None

    corp_map = _load_corp_map()
    corp = corp_map.get(stock_code)
    if not corp:
        log(f"  ⚠ DART 회사코드 매핑 실패({stock_code}) — 공시 확인 불가")
        return None

    import requests

    end = datetime.date.today()
    begin = end - datetime.timedelta(days=days)
    try:
        r = requests.get(f"{DART_API}/list.json", params={
            "crtfc_key": key, "corp_code": corp["corp_code"],
            "bgn_de": begin.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
            "page_count": 20}, timeout=15)
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        log(f"  ⚠ DART 조회 오류({str(e)[:80]}) — 공시 확인 불가")
        return None

    status = d.get("status")
    if status == "013":       # "조회된 데이타가 없습니다" — 정상 응답, 진짜로 공시 없음
        return []
    if status != "000":
        log(f"  ⚠ DART 응답 이상(status={status} {d.get('message')}) — 공시 확인 불가")
        return None
    return [{"date": it.get("rcept_dt"), "title": it.get("report_nm"),
            "filer": it.get("flr_nm"), "rcept_no": it.get("rcept_no")}
           for it in (d.get("list") or [])]


# ─────────────────────────────────────────────────────────
# 3층 — 종목 뉴스 (맥락 보강)
# ─────────────────────────────────────────────────────────
def fetch_stock_news(stock_code, top=3):
    import requests

    try:
        r = requests.get(NAVER_NEWS_API, params={"itemCode": stock_code, "page": 1, "pageSize": 10},
                         headers=_HEADERS, timeout=15)
        r.raise_for_status()
        clusters = r.json().get("clusters", [])
    except Exception as e:
        log(f"  ⚠ 종목뉴스 조회 실패: {str(e)[:80]}")
        return []
    out = []
    for c in clusters:
        for it in c.get("items", []):
            out.append({"title": it.get("title", ""), "body": (it.get("body") or "")[:600],
                       "office": it.get("officeName", ""), "datetime": it.get("datetime", "")})
            if len(out) >= top:
                return out
    return out


# ─────────────────────────────────────────────────────────
# 차트 배경용 — 실제 일봉 데이터 (2026-09-17 추가)
# ─────────────────────────────────────────────────────────
# ★일반 스톡사진 대신 이 종목의 실제 주가 움직임을 우리가 직접 그린다. 저작권 문제가
# 없고(공개 데이터를 우리가 그린 것) 종목마다 실제로 다른 그림이 나온다. 렌더링은
# stock_video.render_chart_card()가 한다.
def fetch_price_history(code, days=21):
    # ★2026-10-27: 21일치를 받는다. 오늘을 뺀 '직전 20거래일 평균'을 정확히 20개로 계산하려면 하루 더 필요하다.
    #   (예전 20일치는 오늘을 빼면 19개라 라벨의 "20일"이 1일 어긋났다.) 차트는 아래 호출부에서 최근 20일만 그린다.
    import ast

    import requests

    end = datetime.date.today()
    begin = end - datetime.timedelta(days=days * 2)   # 주말·휴장일 감안해 여유있게
    r = requests.get(NAVER_CHART_API, params={
        "symbol": code, "requestType": "1",
        "startTime": begin.strftime("%Y%m%d"), "endTime": end.strftime("%Y%m%d"),
        "timeframe": "day"}, headers=_HEADERS, timeout=15)
    r.raise_for_status()
    rows = ast.literal_eval(r.text.strip())
    return rows[1:][-days:]    # 헤더 제거 후 최근 days개만


# ─────────────────────────────────────────────────────────
# 대형주 혼합 (2026-09-17 추가)
# ─────────────────────────────────────────────────────────
# 실측 진단: 최근 4편이 전부 마이너 종목(뷰티스킨·기가레인·한국첨단소재·미투온)이라 평균
# 20회에 그쳤다. 반대로 과거 1K대 조회수가 나온 건 전부 삼성전자·반도체·트럼프처럼 누구나
# 아는 이름이었다 — "작은 채널은 작은 종목으로 못 큰다". 그래서 상한가(마이너가 대부분)만
# 보지 않고, 검색량이 확실한 대형주 워치리스트도 매일 같이 확인해 후보 풀에 섞는다.
# 이 종목들은 상한가(+30%)를 칠 일이 거의 없으므로 SCRIPT_PROMPT의 event_label이
# "오늘 상한가를 기록한"이 아니라 "오늘 N% 움직인 대형주"로 자동 전환된다(make_ticker_script).
MAJOR_TICKERS = {
    "005930": "삼성전자", "000660": "SK하이닉스", "035420": "네이버", "035720": "카카오",
    "373220": "LG에너지솔루션", "005380": "현대차", "000270": "기아", "005490": "POSCO홀딩스",
    "207940": "삼성바이오로직스", "068270": "셀트리온", "051910": "LG화학", "006400": "삼성SDI",
    "042700": "한미반도체", "003670": "포스코퓨처엠", "096770": "SK이노베이션",
}


def _fetch_snapshot(code):
    import requests

    r = requests.get(f"https://stock.naver.com/api/stockSecurity/items/v2/domestic/{code}/price-snapshot",
                     headers=_HEADERS, timeout=15)
    r.raise_for_status()
    k = r.json().get("krx") or {}
    # ★2026-11-01: 장 마감 뒤엔 krx 블록이 넥스트레이드까지 합친 통합가로 바뀐다(기아 10/30: 통합 -12.47% vs 기사·정규장 -11.73%).
    #   regularMarket* 필드가 거래소 정규장 기준이라 있으면 그걸 쓴다(15:40 실행에선 둘이 같다).
    rate = k.get("regularMarketChangeRate")
    price = k.get("regularMarketClosingPrice")
    return {
        "rate": float(rate if rate is not None else (k.get("changeRate") or 0)),
        "price": int(float(price if price is not None else (k.get("currentPrice") or 0))),
        "trade_amount": int(float(k.get("tradingValue") or 0)),
        "high52": float(k.get("highPriceOf52Weeks") or 0),
    }


def fetch_major_ticker_candidates(top=2, watchlist=None):
    """워치리스트 중 오늘 등락폭이 큰 순으로 top개를 뽑는다(상한가가 아니어도 된다)."""
    watchlist = watchlist or MAJOR_TICKERS
    used = {h["url"] for h in sv.load_history()}
    scored = []
    for code, name in watchlist.items():
        try:
            snap = _fetch_snapshot(code)
        except Exception as e:
            log(f"  ⚠ {name} 시세 조회 실패: {str(e)[:60]}")
            continue
        scored.append({"code": code, "name": name, **snap,
                       "continual_upper": 0, "accum_upper": 0,
                       "sales_growth": None, "op_growth": None,
                       "debt_total": None, "asset_total": None})
    scored.sort(key=lambda s: abs(s["rate"]), reverse=True)

    out = []
    for s in scored:
        url = f"https://finance.naver.com/item/main.naver?code={s['code']}"
        if url in used:
            continue
        try:
            mat = build_material(s)
        except RuntimeError as e:
            log(f"  대형주 제외({e}): {s['name']}")
            continue
        mat["is_major"] = True
        out.append(mat)
        tag = "공시O" if mat["has_disclosure"] else "공시無"
        log(f"  [대형주/{tag}] {s['name']} 등락{s['rate']}% 거래대금{s['trade_amount']//100_000_000}억")
        if len(out) >= top:
            break
    return out


# ─────────────────────────────────────────────────────────
# 소재 조립
# ─────────────────────────────────────────────────────────
def build_material(stock):
    """한 종목의 1·2·3층을 합쳐 대본 재료로 만든다.

    ★DART 확인이 안 된 종목(disclosures is None)은 여기서 예외를 던져 후보에서 뺀다.
    "공시 없이 급등"이라고 말하려면 진짜로 없다는 걸 확인했어야 한다 — 확인을 못 한 것과
    확인했는데 없는 것을 섞으면 이 채널의 핵심 신뢰(팩트 기반)가 깨진다.
    """
    disclosures = fetch_dart_disclosures(stock["code"])
    if disclosures is None:
        raise RuntimeError("DART 공시 확인 불가 — 이 채널 원칙상 후보에서 제외")
    news = fetch_stock_news(stock["code"])
    return {**stock, "disclosures": disclosures, "news": news,
           "has_disclosure": len(disclosures) > 0}


def pick_ticker_candidates(top=3, pool=100):
    """1층에서 뽑고 2층(DART)이 확인 가능한 것만 남긴다."""
    stocks = fetch_upper_limit_stocks(top=pool, pool=pool)
    log(f"  오늘 상한가 {len(stocks)}종목 (거래대금 순)")
    out = []
    for s in stocks:
        try:
            mat = build_material(s)
        except RuntimeError as e:
            log(f"  제외({e}): {s['name']}")
            continue
        out.append(mat)
        tag = "공시O" if mat["has_disclosure"] else "공시無"
        log(f"  [{tag}] {s['name']} 거래대금{s['trade_amount']//100000000}억 등락{s['rate']}%")
        if len(out) >= top:
            break
    return out


def find_day_disclosure_candidate(exclude_codes, scan=15, pool=100):
    """상한가 중 당일 공시가 있는 종목 하나를 찾는다(판정 X만 반복되면 지겹다 — 2026-09-23 피드백)."""
    for s in fetch_upper_limit_stocks(top=pool, pool=pool)[:scan]:
        if s["code"] in exclude_codes:
            continue
        try:
            mat = build_material(s)
        except RuntimeError:
            continue
        if _day_disclosure(mat):
            log(f"  [당일공시 후보] {s['name']} 추가")
            return mat
    return None


def pick_mixed_candidates(n_upper=2, n_major=1, upper_pool=100):
    """상한가(마이너 위주)와 대형주를 섞어서 후보를 만든다 (2026-09-17, 조회수 진단 반영).
    상한가만 4연속으로 가면 아무도 모르는 이름만 나온다 — 대형주를 섞어 검색 유입을 만든다."""
    upper = pick_ticker_candidates(top=n_upper, pool=upper_pool)
    if not any(_day_disclosure(m) for m in upper):
        extra = find_day_disclosure_candidate({m["code"] for m in upper}, pool=upper_pool)
        if extra:
            upper.append(extra)
    major = fetch_major_ticker_candidates(top=n_major)
    return upper + major


# ─────────────────────────────────────────────────────────
# 대본 (45초, 종목 하나만 다루는 압축형)
# ─────────────────────────────────────────────────────────
# 사용자가 가져온 외부 분석의 공식(0-3초 선고→3-15초 사건→15-30초 증거→30-40초 판단→
# 40-45초 댓글질문)을 따르되, "관망해라/추격해라/지금 사라" 같은 행동 지시형 문구는 그대로
# 못 쓴다 — 기존 stock_video.py의 '매수·매도 권유 금지' 규칙과 정면 충돌한다(자본시장법상
# 미등록 유사투자자문 소지). 그래서 같은 정보 밀도(종목명·공시 근거·수치·판단 1줄)는 유지하되
# "~라는 평가가 있다/~라는 지적이 나온다"처럼 출처를 붙인 서술로 바꿨다. 구체성은 그대로다.
SCRIPT_PROMPT = """너는 주식 유튜브 쇼츠 작가다. {event_label} 종목 하나를 재료로 압축
대본을 만든다. 이 채널은 종목명·수치·공시 여부를 구체적으로 짚는 게 핵심이다 —
뭉뚱그린 뉴스 요약이 되면 안 된다.

# 가장 중요한 원칙 — 팩트 기반 (어기면 대본 전체 폐기)
1. 원문(공시·뉴스)에 없는 숫자·인과관계를 절대 만들어내지 마라.
2. **공시 목록에 있는 내용만 "이유"로 서술해라.** 공시 제목(report title)이 곧 사실이다 —
   예를 들어 "최대주주변경을수반하는주식양수도계약체결"이 있으면 "최대주주가 바뀌는
   계약을 공시했다"처럼 제목을 있는 그대로 풀어써라. 공시에 없는 금액·이유를 지어내지 마라.
3. **공시가 없으면(disclosures가 비어있으면) "공시 없이 급등했다"는 사실 자체가 핵심 소재다.**
   이걸 숨기거나 어물쩍 넘기지 말고 정확히 그렇게 말해라 — 이게 이 채널의 신뢰를 만든다.
4. 뉴스는 맥락 보강용이다. 뉴스 내용을 사실처럼 쓰되 출처를 흐리지 마라("~라는 보도가 있었다").

# 금지 (법적 위험 — 이 채널은 유사투자자문업 등록이 안 되어 있다)
- **매수·매도·관망·추격 등 투자 행동을 직접 지시하는 문구 절대 금지.**
  "사라/버려라/들어가라/관망해라/추격해라/지금이 기회다" 전부 금지.
- 목표주가·미래 주가 단정 금지. 판단은 항상 "~라는 평가가 있다", "~라는 우려가 나온다",
  "~라는 지적이 있다"처럼 **출처를 붙인 서술**로만 해라. 네 의견처럼 들리면 안 된다.
- 실존 인물·기업 인신공격, 확인 안 된 의혹 제기 금지.

# 분량 · 구조 — ★2026-09-23 개편: 「상따도감 판정법 3단계」 (1.3배속 TTS 기준 45~60초)
# 매 영상 같은 3단계를 같은 순서로 적용한다 — 뉴스 요약이 아니라 '판정법'이 채널의 상품이다.
# 문장 10~12개, 문장당 공백 포함 30~42자, 전체 390~540자. 순서와 카드를 반드시 지켜라.
1. [선고 · 칸 hook] 가장 강한 사실 한 방 + 궁금증. 화면엔 "판정은 O·△·X?" 퀴즈 배너가 함께 뜬다 —
   ★verdict 칸 전에는 판정(동그라미·세모·엑스)을 절대 미리 말하지 마라. 판정은 도장과 함께 처음 공개된다. 화면에 오늘 캔들을 가리키는 화살표가 뜬다.
   "~가 화제임" 같은 브리핑체 금지. 예: "거래량이 평소의 40배인데, 공시는 0건입니다."
2. [사건 1문장 · 칸 event] 등락률과 거래대금을 말한다 —
   코드가 차트를 확대하고 거래대금 숫자를 크게 띄운다. 연속/누적 상한가 횟수는 값이 0이면 언급하지 마라.
3. [1단계 공시 확인 · 2문장 · 칸 step1] 첫 문장은 "1단계, 공시부터 봅니다."처럼 단계 이름으로
   시작. 아래 [판정 재료]의 '당일 공시'와 '그 전 공시'를 구분해서 말해라. 공시가 있으면 제목을
   풀어서, 없으면 "최근 7일 공시 0건" 자체를 강조. 아래 [판정 재료]의 '용어 1줄 정의'가 있으면 그
   정의를 한 문장으로 반드시 넣어라(초보가 멈추지 않게). 그래서 1단계는 2~3문장이 된다.
4. [2단계 거래 규모 · 1~2문장 · 칸 step2] "2단계, 거래 규모입니다."로 시작. 거래량 배수(직전
   20거래일 평균 대비)와 거래대금. 배수가 크다는 건 '관심이 쏠렸다'는 사실까지만 말한다.
5. [3단계 뉴스 확인 · 1~2문장 · 칸 step3] "3단계, 뉴스입니다."로 시작. 세는 건 '재료 기사'뿐이다 —
   종목명을 직접 다루면서 수주·계약·실적·증자·최대주주변경 중 하나를 보도한 기사. 시세·전망·테마 기사는
   재료가 아니라 세지 않는다. 재료 기사가 있으면 출처와 내용을, 없으면 "재료 기사 0건"이라고.
6. [판정 · 1문장 · 칸 verdict + verdict_mark] "판정은 O/세모/X입니다"처럼 말하고 이유를 짧게. mark는 아래
   [판정 재료]의 '허용 판정' 중에서만 골라라. 판정 기준은 딱 하나 — "이 움직임, 그날 공시로
   설명되는가". 좋은 종목/나쁜 종목 평가가 아니다. △는 말로 "세모"라고 읽는다.
7. [다음 거래일 확인 · 1문장 · 칸 next] 매매 신호가 아니라 '확인할 것' 하나 + 토요일 주간 판정에서 다시
   본다는 예고(시리즈 연결 — ★2026-10-13). 예: "새 공시가 나오는지, 토요일 주간 판정에서 결과를 다시 봅니다."
8. [마지막 = 댓글 질문 1문장 · 칸 question + question_big] ★2026-09-23 개편: 단순 O/X는 주제가 없어 댓글이 안 달린다.
   이 종목의 오늘 상황에서 **해석이 갈리는 구체적 질문**을 두 선택지로 던져라. 선택지는 오늘 사실에서
   나와야 한다. 문장은 물음표로 끝난다. question_big에 "A vs B" 형태로 두 선택지를 짧게.
   예: "정정 공시뿐인데 5% 하락, 과한 반응일까요 아니면 이유가 따로 있을까요?" (big: "과민반응 vs 숨은 이유")
   예: "공시 0건 상한가, 테마 기대일까요 곧 재료가 나올까요?" (big: "테마 vs 재료 대기")
   금지: 살지/팔지·존버/손절·들어갈지 같은 매매 행동을 묻는 질문(유사투자자문 소지, 채널 원칙).
- "세력", "작전", "가짜/진짜 급등", "개미" 같은 낙인 표현 금지. 특정 주체에 대한 의혹 제기 금지.

# 화면 카드 — ★2026-10-09: 카드는 코드가 칸(slot)에 맞춰 자동으로 배치한다. 너는 칸별로 문장만 써라.
#   hook·event → 실제 캔들차트(오늘 캔들 원·화살표, 거래대금 숫자), step1/2/3 첫 문장 → 단계 카드,
#   verdict → 판정 카드, question → "A vs B" 카드. 숫자는 코드가 실데이터로 채운다.

# 유튜브 제목 — ★2026-09-17 재수정. 실측 결과 "이유를 다 말해주는 제목"은 조회수가 죽었다.
# ("미투온, 카카오게임즈가 980억에 인수하자 상한가" 식으로 결론까지 다 말한 제목들이
# 평균 20회에 그침. 반대로 실제 대박난 상한가 채널 제목은 "전일 상한가였던 종목으로
# 주식투자 하는 법"(19만 회), "상한가 17방 역대급 작전주"(28만 회)처럼 결론을 안 준다.)
# 그래서 원칙을 바꾼다: **제목은 '무슨 일이 있었다'는 긴장/모순만 보여주고, '왜'는 절대
# 답을 주지 마라.** 왜는 영상 안에서만 나온다. 이게 진짜 클릭을 만든다.
- 종목명은 넣되(검색 유입용), **공시 내용·인수 주체·금액·테마명 등 '이유'에 해당하는 정보는
  제목에서 전부 빼라.** 그건 영상에서만 밝혀져야 한다.
- 공시가 있는 경우: 이유를 숨기고 상태만 던져라.
  나쁜 예(❌ 스포일러): "미투온, 카카오게임즈가 980억에 인수하자 상한가"
  좋은 예(✅ 긴장만): "미투온 상한가, 근데 이유가 좀 이상하다" / "미투온 상한가 뒤에 대기업이 있었다"
- 공시가 없는 경우: "공시 0건"이라는 사실 자체가 이미 좋은 긴장이다 — 그 이상 설명하지 마라.
  나쁜 예(❌): "한국첨단소재, 공시 없이 '양자테마'로 상한가"  (테마명까지 스포함)
  좋은 예(✅): "한국첨단소재 거래대금 1위인데 공시가 없다" / "한국첨단소재, 이유를 아무도 모른다"
- 물음표·말줄임표로 여운을 남겨라. "~하는 이유", "~했다는데", "~인 걸까" 같은 열린 어미를 써라.
- **해시태그를 제목 문자열에 붙이지 마라.** "#종목명 #상한가" 같은 걸 title에 넣으면 모바일에서
  뒷부분이 잘리고 CTR이 떨어진다. hashtags 필드에 따로 담아라 — 설명란에만 쓰인다.
전체 18~28자. 매수·매도 권유 문구 금지는 제목에도 적용(긴장을 만들되 거짓말은 하지 마라).

# 출력 (반드시 JSON만)
{{
 "headline_top": "종목명 (12자 이내)",
 "headline_bottom": "상한가 등 강조어 (12자 이내, 노란색)",
 "yt_title": "이유는 숨기고 긴장만 (예: '미투온 상한가, 근데 이유가 좀 이상하다')",
 "hashtags": ["종목명", "상한가", "주식", "..."],
 "excluded_note": "제외한 내용과 이유",
 "bg_queries": ["...", "...", "...", "..."],
 "script": {{
   "hook": "선고 1문장 (30~42자)",
   "event": "등락률·거래대금 1문장",
   "step1": ["1단계, 공시부터 봅니다. ...", "공시 내용 또는 '최근 7일 공시 0건'", "(용어 정의가 있으면 1문장)"],
   "step2": ["2단계, 거래 규모입니다. ...", "(선택) 1문장 더"],
   "step3": ["3단계, 뉴스입니다. ...", "(선택) 1문장 더"],
   "verdict": "판정은 ○○입니다. 이유 짧게",
   "verdict_mark": "O 또는 △ 또는 X (허용 판정 중에서)",
   "next": "다음 거래일 확인할 것 1문장",
   "question": "해석이 갈리는 질문 1문장?",
   "question_big": "A vs B (짧게)",
   "quiz_q": "첫 화면 퀴즈 배너(12자 이내, 답은 1단계에서 나온다). 예: '공시 몇 건?' / '이유가 공시에?'"
 }}
}}
칸별 문장 수: step1 2~3개, step2 1~2개, step3 1~2개, 나머지는 정확히 1문장. 전체 10~12문장, 390~540자.

# 재료
종목명: {name} ({code})
오늘 등락률: {rate}%  |  거래대금: {trade_amount_eok}억  |  연속상한: {continual_upper}회  |  누적상한(최근): {accum_upper}회

DART 공시 (최근 7일, {n_disclosures}건 — 0건이면 진짜로 없는 것):
{disclosures_text}

종목 뉴스 (맥락 참고용):
{news_text}

# 판정 재료 (코드가 계산한 값 — 이 숫자만 써라)
오늘(사건일): {today}
당일 공시(오늘·전 거래일 접수): {day_disc}
그 전 공시(최근 7일 중 나머지): {earlier_disc}
거래량 배수: {vol_text}
재료 기사(수주·계약·실적·증자·최대주주변경): {material_news}
세지 않은 기사(시세·전망·테마·기타): {other_news}건
용어 1줄 정의: {glossary}
허용 판정: {allowed} ← 이 중에서만 mark를 골라라. {allowed_note}
"""


def _fmt_disclosures(disclosures):
    if not disclosures:
        return "(없음 — 최근 7일간 공시가 없었다)"
    return "\n".join(f"- [{d['date']}] {d['title']} (제출인: {d['filer']})" for d in disclosures)


def _fmt_news(news):
    if not news:
        return "(없음)"
    return "\n".join(f"- ({n['office']}) {n['title']}: {n['body'][:200]}" for n in news)


# ─────────────────────────────────────────────────────────
# 판정법 3단계 재료 (2026-09-23) — 판정·단계 카드 숫자는 코드가 정한다(LLM은 문장만)
# ─────────────────────────────────────────────────────────
STEP_BANNED = re.compile(r"매수|매도|사세요|파세요|추격|손절|물타기|담아|올라타|세력|작전|가짜|진짜 급등|개미")


NEWS_CATS = {
    "수주": r"수주|납품",
    "계약": r"공급계약|계약 체결|계약체결|계약을 체결|MOU|업무협약",
    "실적": r"실적|영업이익|매출액|순이익|흑자|적자|어닝",
    "증자": r"유상증자|무상증자|증자|전환사채|신주인수권|CB 발행",
    "최대주주변경": r"최대주주|경영권|인수합병|M&A|지분 인수|지분 양수",
}

GLOSSARY = {
    "기재정정": "기재정정은 이미 낸 공시에서 잘못 적힌 내용을 고친 것이고, 새 사건을 알리는 공시가 아닙니다.",
    "조회공시": "조회공시는 보도나 풍문이 사실인지 거래소가 회사에 묻고, 회사가 답하는 제도입니다.",
    "전환사채": "전환사채는 정해진 가격에 주식으로 바꿀 수 있는 채권입니다.",
    "전환가액": "전환가액은 전환사채를 주식으로 바꿀 때의 기준 가격입니다.",
    "유상증자": "유상증자는 회사가 새 주식을 팔아 돈을 모으는 것입니다.",
    "무상증자": "무상증자는 돈을 받지 않고 기존 주주에게 새 주식을 나눠주는 것입니다.",
    "대량보유": "대량보유 보고는 지분 5% 이상 주주가 보유 변동을 알리는 공시입니다.",
    "소유상황보고": "소유상황보고는 임원·주요주주가 자기 주식 변동을 알리는 공시입니다.",
    "단일판매": "단일판매·공급계약 공시는 회사가 큰 계약을 맺었을 때 알리는 공시입니다.",
    "자기주식": "자기주식 취득은 회사가 자기 회사 주식을 사들이는 것입니다.",
    "최대주주변경": "최대주주변경 공시는 가장 많은 지분을 가진 주주가 바뀌었다는 뜻입니다.",
    "투자주의": "투자주의 종목 지정은 거래소가 단기 과열을 알리는 표시이고, 제재가 아닙니다.",
}


def classify_news(name, news):
    mat, other = [], 0
    for n in news or []:
        blob = (n.get("title") or "") + " " + (n.get("body") or "")[:300]
        if name not in blob:
            other += 1
            continue
        cats = [c for c, pat in NEWS_CATS.items() if re.search(pat, blob)]
        if cats:
            mat.append({**n, "cats": cats})
        else:
            other += 1
    return mat, other


def glossary_for(disclosures):
    titles = " ".join((x.get("title") or "").replace(" ", "") for x in disclosures or [])
    return [v for k, v in GLOSSARY.items() if k in titles][:2]


def judge_facts(material, history):
    """history: siseJson 일봉 [[YYYYMMDD,시,고,저,종,거래량,...], ...] 오래된→최신."""
    rows = [r for r in history if float(r[5] or 0) > 0]
    today = str(rows[-1][0]) if rows else datetime.date.today().strftime("%Y%m%d")
    prev = str(rows[-2][0]) if len(rows) >= 2 else today
    prior = [float(r[5]) for r in rows[:-1]][-20:]
    # ★2026-10-27: 직전 거래일이 20일 미만인 신규상장 종목은 "직전 20일 평균 대비"를 말할 수 없다 (멜콘: 상장 8거래일 차에
    #   "평소의 0.3배"로 나갔다). 이 경우 None → 카드는 거래대금 쪽으로, 대사 프롬프트는 "계산 불가 — 언급하지 마라"로 이미 처리된다.
    vol_mult = round(float(rows[-1][5]) / (sum(prior) / len(prior)), 1) if len(prior) >= 20 else None
    disc = material.get("disclosures") or []
    day = [x for x in disc if str(x.get("date")) in (today, prev)]
    earlier = [x for x in disc if x not in day]
    name = material["name"]
    mat_news, other_news = classify_news(name, material.get("news"))
    if day:
        allowed, note = ["O", "△"], ("당일 공시가 오늘 움직임과 직접 관련된 내용(계약·실적·인수 등)이면 O, "
                                     "지분 보고·조회공시 미확정 답변처럼 움직임을 설명하지 못하면 △.")
    elif earlier:
        allowed, note = ["△"], "당일 공시는 없고 그 전 공시만 있다 — 인과는 확인되지 않으니 △."
    else:
        allowed, note = ["X"], "최근 7일 공시 0건 — X."
    return {"today": today, "prev": prev, "vol_mult": vol_mult, "day": day, "earlier": earlier,
            "direct_news": len(mat_news), "material_news": mat_news, "other_news": other_news,
            "glossary": glossary_for(disc), "allowed": allowed, "allowed_note": note,
            "close": float(rows[-1][4]) if rows else None}


def step_card(n, material, jf):
    if n == 1:
        if jf["day"]:
            return {"kind": "step", "n": 1, "big": f"당일 {len(jf['day'])}건", "label": "DART · 오늘·전 거래일 접수"}
        if jf["earlier"]:
            return {"kind": "step", "n": 1, "big": "당일 0건", "label": f"최근 7일엔 {len(jf['earlier'])}건 있음"}
        return {"kind": "step", "n": 1, "big": "0건", "label": "DART 최근 7일"}
    if n == 2:
        amt = f"거래대금 {material['trade_amount'] // 100_000_000:,}억"
        if jf["vol_mult"]:
            hi = (80, 210, 140) if jf["vol_mult"] >= 1 else (235, 100, 100)
            return {"kind": "step", "n": 2, "big": f"{jf['vol_mult']}배",
                    "label": f"거래량 · {amt}",
                    "bars": [("직전 20일 평균", 1.0, (96, 102, 118)), ("오늘", jf["vol_mult"], hi)]}
        return {"kind": "step", "n": 2, "big": amt.replace("거래대금 ", ""), "label": "오늘 거래대금"}
    return {"kind": "step", "n": 3, "big": f"{jf['direct_news']}건",
            "label": "재료 기사 (수주·계약·실적·증자·최대주주)"}


VERDICT_LABEL = {"O": "당일 공시로 설명됨", "X": "공시 0건 · 이유 미확인"}


def verdict_label(mark, jf):
    if mark == "△":
        return "당일 공시 있음 · 움직임 설명엔 부족" if jf["day"] else "당일 공시 없음 · 직전 공시 있음"
    return VERDICT_LABEL.get(mark, "")


def validate_ticker_plan(plan, jf):
    probs = []
    ss = plan.get("sentences") or []
    kinds = [(s.get("card") or {}).get("kind") for s in ss]
    if not (10 <= len(ss) <= 12):
        probs.append(f"문장 수 {len(ss)}개 — 10~12개여야 한다")
    if not ss or kinds[0] != "chart":
        probs.append("1번 문장 카드는 chart여야 한다")
    if kinds[:2] != ["chart", "chart"] or kinds.count("chart") != 2:
        probs.append("chart 카드는 1번·2번 문장에만, 정확히 두 번")
    steps = [int((s.get("card") or {}).get("n") or 0) for s in ss if (s.get("card") or {}).get("kind") == "step"]
    if steps != [1, 2, 3]:
        probs.append(f"step 카드는 n=1,2,3 순서로 한 번씩이어야 한다 (지금 {steps})")
    marks = [str((s.get("card") or {}).get("mark")) for s in ss if (s.get("card") or {}).get("kind") == "verdict"]
    if len(marks) != 1 or marks[0] not in jf["allowed"]:
        probs.append(f"verdict 카드는 한 번, mark는 {jf['allowed']} 중 하나여야 한다 (지금 {marks})")
    if ss and not ss[-1].get("text", "").rstrip().endswith("?"):
        probs.append("마지막 문장은 해석이 갈리는 질문(물음표로 끝)이어야 한다")
    if ss and re.search(r"존버|손절|살까|팔까|사야|팔아야|들어갈|매수|매도", ss[-1].get("text", "") +
                        str((ss[-1].get("card") or {}).get("big", ""))):
        probs.append("마지막 질문이 매매 행동을 묻는다 — 해석(이유·반응)을 묻는 질문으로 바꿔라")
    total = sum(len(s.get("text", "")) for s in ss)
    if not (390 <= total <= 540):
        probs.append(f"전체 글자 수 {total}자 — 390~540자여야 한다(45~60초). 문장을 30~42자로 채워라")
    for s in ss:
        tx = s.get("text", "")
        if len(tx) > 46:
            probs.append(f"너무 길다({len(tx)}자, 42자 안팎으로 끊어라): {tx}")
        m = STEP_BANNED.search(tx)
        if m:
            probs.append(f"금지 표현 '{m.group(0)}': {tx}")
    return probs


def slots_to_sentences(cand, material, jf):
    """칸(slot)별 대본 → 문장+카드 목록. 카드 배치를 코드가 정하므로 '1단계 카드 3번' 같은 구조 오류가 안 생긴다."""
    sc = cand.get("script")
    if not isinstance(sc, dict):
        return cand.get("sentences") or []

    def L(v):
        return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x or "").strip()]

    disc = (jf["day"] + jf["earlier"])[:3]
    out = []
    for tx in L(sc.get("hook"))[:1]:
        out.append({"text": tx, "card": {"kind": "chart"}})
    for tx in L(sc.get("event"))[:1]:
        out.append({"text": tx, "card": {"kind": "chart"}})
    s1 = L(sc.get("step1"))[:3]
    for i, tx in enumerate(s1):
        if i == 0:
            card = {"kind": "step", "n": 1}
        elif i == 1:
            card = ({"kind": "bullets", "lines": [x["title"].strip()[:22] for x in disc]} if disc
                    else {"kind": "keyword", "big": "공시 0건", "label": "DART 최근 7일"})
        else:
            term = next((k for k in GLOSSARY if k in tx), None)
            card = {"kind": "keyword", "big": term or "용어 정리", "label": "공시 용어 한 줄"}
        out.append({"text": tx, "card": card})
    for i, tx in enumerate(L(sc.get("step2"))[:2]):
        card = {"kind": "step", "n": 2} if i == 0 else (
            {"kind": "number", "big": f"{jf['vol_mult']}배", "label": "직전 20일 평균 대비 거래량"} if jf["vol_mult"]
            else {"kind": "number", "big": f"{material['trade_amount'] // 100_000_000:,}억", "label": "오늘 거래대금"})
        out.append({"text": tx, "card": card})
    mn = jf.get("material_news") or []
    for i, tx in enumerate(L(sc.get("step3"))[:2]):
        card = {"kind": "step", "n": 3} if i == 0 else (
            {"kind": "quote", "text": mn[0]["title"][:40], "label": mn[0]["office"]} if mn
            else {"kind": "keyword", "big": "재료 기사 0건", "label": "시세·전망 기사는 세지 않음"})
        out.append({"text": tx, "card": card})
    for tx in L(sc.get("verdict"))[:1]:
        out.append({"text": tx, "card": {"kind": "verdict", "mark": str(sc.get("verdict_mark", "")).strip()}})
    for tx in L(sc.get("next"))[:1]:
        out.append({"text": tx, "card": {"kind": "keyword", "big": "다음 거래일", "label": "확인할 것"}})
    for tx in L(sc.get("question"))[:1]:
        out.append({"text": tx, "card": {"kind": "keyword", "big": str(sc.get("question_big") or "여러분 생각은?")[:20],
                                         "label": "댓글로 알려주세요"}})
    if sc.get("quiz_q"):
        cand["quiz_q"] = str(sc["quiz_q"]).strip()
    return out


def _soft_problem(p):
    """★2026-10-09: 이걸로 영상이 통째로 안 나오는 일이 잦았다(10/6 348자, 10/7 47자 문장).
    분량·문장 길이는 '살짝' 벗어나도 쓸 만하다 — 화면 구성·판정·금지어 같은 규칙만 엄격하게."""
    m = re.match(r"너무 길다\((\d+)자", p)
    if m:
        return int(m.group(1)) <= 56
    m = re.match(r"전체 글자 수 (\d+)자", p)
    if m:
        return 320 <= int(m.group(1)) <= 620
    m = re.match(r"문장 수 (\d+)개", p)
    if m:
        return 9 <= int(m.group(1)) <= 13
    return False


def _fmt_disc_short(lst):
    return "; ".join(f"[{x['date']}] {x['title'].strip()}" for x in lst) or "없음"


def make_ticker_script(pool, model, material, jf=None):
    jf = jf or judge_facts(material, [])
    is_upper = material["rate"] >= UPPER_LIMIT_RATE
    event_label = "오늘 상한가를 기록한" if is_upper else f"오늘 {material['rate']}% 움직인 대형주"
    prompt = SCRIPT_PROMPT.format(
        event_label=event_label,
        name=material["name"], code=material["code"], rate=material["rate"],
        trade_amount_eok=material["trade_amount"] // 100_000_000,
        continual_upper=material["continual_upper"], accum_upper=material["accum_upper"],
        n_disclosures=len(material["disclosures"]),
        disclosures_text=_fmt_disclosures(material["disclosures"]),
        news_text=_fmt_news(material["news"]),
        today=jf["today"], day_disc=_fmt_disc_short(jf["day"]), earlier_disc=_fmt_disc_short(jf["earlier"]),
        vol_text=(f"{jf['vol_mult']}배 (직전 20거래일 평균 대비)" if jf["vol_mult"] else "계산 불가 — 언급하지 마라"),
        material_news=("; ".join(f"({n['office']}) {n['title']} [{'/'.join(n['cats'])}]"
                                 for n in jf["material_news"]) or "0건"),
        other_news=jf["other_news"], glossary=(" / ".join(jf["glossary"]) or "없음"), allowed=" / ".join(jf["allowed"]), allowed_note=jf["allowed_note"],
    )
    last_err, feedback, plan, best = None, "", None, None
    for attempt in range(4):
        data = pool.post(f"{model}:generateContent",
                         {"contents": [{"parts": [{"text": prompt + feedback}]}],
                          "generationConfig": {"responseMimeType": "application/json",
                                                "temperature": 0.7}})
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        try:
            cand = json.loads(raw)
        except json.JSONDecodeError as e:
            last_err = f"JSON 파싱 실패: {e}"
            feedback = "\n\n# 직전 출력은 JSON 파싱에 실패했다. 유효한 JSON만 출력하라."
            continue
        cand["sentences"] = [s for s in slots_to_sentences(cand, material, jf) if (s.get("text") or "").strip()]
        for s in cand["sentences"]:
            if not isinstance(s.get("card"), dict):
                s["card"] = {"kind": "none"}
            c = s["card"]
            if c.get("kind") == "quote" and not c.get("text"):
                c["text"] = c.get("quote") or c.get("big") or ""
        probs = validate_ticker_plan(cand, jf)
        hard = [p for p in probs if not _soft_problem(p)]
        if not probs:
            plan = cand
            break
        if not hard and (best is None or len(probs) < best[1]):
            best = (cand, len(probs))          # 길이·문장 수만 살짝 어긋난 대본은 예비로 보관
        last_err = "; ".join(probs[:3])
        log(f"  ↻ 대본 {attempt + 1}회차 규칙 위반 {len(probs)}건: {probs[0][:70]}")
        feedback = ("\n\n# 직전 출력의 문제 (전부 고쳐서 JSON 전체를 다시 출력하라)\n"
                    + "\n".join(f"- {p}" for p in probs[:10]))
    if plan is None and best is not None:
        plan = best[0]
        log(f"  ✓ 규칙은 지켰고 길이·문장 수만 조금 벗어난 대본을 사용({last_err[:60]})")
    if plan is None:
        raise RuntimeError(f"대본 규칙 검증 4회 실패: {last_err}")

    # 단계·판정 카드의 숫자와 문구는 코드가 실데이터로 덮어쓴다(LLM이 숫자를 못 만지게)
    rate = float(material["rate"])
    plan["sentences"][1]["card"] = {"kind": "chart", "big": f"{material['trade_amount'] // 100_000_000:,}억",
                                    "label": f"거래대금 · 등락률 {rate:+.2f}%"}
    plan["sentences"][0]["card"] = {"kind": "chart"}
    for s in plan["sentences"]:
        c = s["card"]
        if c.get("kind") == "step":
            s["card"] = step_card(int(c.get("n")), material, jf)
        elif c.get("kind") == "verdict":
            s["card"] = {"kind": "verdict", "mark": c.get("mark"), "label": verdict_label(c.get("mark"), jf)}
    vcard = next(s["card"] for s in plan["sentences"] if s["card"].get("kind") == "verdict")
    plan["verdict"], plan["verdict_label"] = vcard["mark"], vcard["label"]
    return plan


# ─────────────────────────────────────────────────────────
# 제작 (stock_video.py의 렌더링·TTS·합성 파이프라인 재사용)
# ─────────────────────────────────────────────────────────
def build_description(material, plan):
    """★2026-09-23: 설명란은 3~4줄 — 첫 2줄 훅(선고+판정), DART 링크 1개, 면책 1줄, 해시태그.
    (외부 채널 비교 분석: 긴 설명란은 안 읽힌다. 판정 결과가 첫 줄에 보여야 한다.)"""
    first = (plan["sentences"][0]["text"] if plan.get("sentences") else "").strip()
    mark = plan.get("verdict")
    lines = [first]
    if mark:
        lines.append(f"상따도감 판정법 3단계(공시·거래 규모·뉴스) 결과: {mark} — {plan.get('verdict_label', '')}".strip(" —"))
    lines.append(f"📋 DART 공시: https://dart.fss.or.kr/dsab007/main.do (종목코드 {material['code']})")
    # ★2026-10-13: Shorts → 주말 롱폼 연결(2027년부터 신규 수익화는 롱폼 시청 시간 8,000시간 — 쇼츠는 입구)
    try:
        import stock_lf_publish as LP
        w, p_ = LP.latest_lf("weekly"), LP.latest_lf("preview")
        if w:
            lines.append(f"📊 지난 주 급등주 판정 모아보기: {w['url']}")
        if p_:
            lines.append(f"📅 다음 주 증시 대비: {p_['url']}")
    except Exception:  # noqa: BLE001
        pass
    lines.append(f"{sv.DISCLAIMER}. 특정 종목의 매수·매도를 권유하지 않습니다.")
    tags = [re.sub(r"[^0-9A-Za-z가-힣]", "", str(t_)) for t_ in (plan.get("hashtags") or [])]
    tags = [t_ for t_ in dict.fromkeys(tags) if t_][:4]
    if tags:
        lines.append("")
        lines.append(" ".join(f"#{t_}" for t_ in tags))
    return "\n".join(lines)


def make_community_post(result):
    """유튜브 커뮤니티용 초안: 판정 카드 이미지 1장 + 본문 3~4줄 + 질문.
    YouTube Data API에는 커뮤니티 게시 기능이 없어서, 텔레그램으로 보내 사람이 올린다."""
    from PIL import Image, ImageDraw, ImageFont

    m, plan, jf = result["material"], result["plan"], result["judge"]
    steps = {s["card"]["n"]: s["card"] for s in plan["sentences"] if s["card"].get("kind") == "step"}
    mark = plan.get("verdict", "X")
    S = 1080
    img = Image.new("RGB", (S, S), sv.BG)
    d = ImageDraw.Draw(img)
    fb = lambda n: ImageFont.truetype(sv.FONT_BOLD, n)  # noqa: E731
    d.rectangle((0, 0, S, 10), fill=sv.ACCENT)
    d.text((S / 2, 80), "상따도감 판정법 3단계", font=fb(44), fill=(170, 176, 192), anchor="mm")
    d.text((S / 2, 160), f"{m['name']}  {float(m['rate']):+.2f}%", font=fb(78), fill=(255, 255, 255), anchor="mm")
    y = 250
    for n in (1, 2, 3):
        c = steps.get(n) or {}
        d.rounded_rectangle((70, y, S - 70, y + 118), radius=26, fill=(24, 26, 32), outline=(58, 64, 78), width=3)
        d.text((110, y + 59), f"{n}단계 · {sv.STEP_TITLES[n]}", font=fb(42), fill=sv.ACCENT, anchor="lm")
        d.text((S - 110, y + 59), str(c.get("big", "")), font=fb(56), fill=(255, 255, 255), anchor="rm")
        y += 138
    sv._draw_mark(d, S / 2 - 250, 640, mark, sv.VERDICT_COLORS.get(mark, sv.ACCENT))
    d.text((S / 2 - 60, 745), "판정", font=fb(44), fill=(170, 176, 192), anchor="lm")
    lab = plan.get("verdict_label", "")
    parts = [x.strip() for x in lab.split("·")] if "·" in lab else [lab]
    for j, part in enumerate(parts[:2]):
        sz = 46
        while sz > 28 and fb(sz).getlength(part) > S - 70 - (S / 2 - 60):
            sz -= 2
        d.text((S / 2 - 60, 810 + j * 62), part, font=fb(sz), fill=(235, 238, 246), anchor="lm")
    d.text((S / 2, 990), "여러분 판정은?  O / △ / X", font=fb(56), fill=sv.ACCENT, anchor="mm")
    path = os.path.splitext(result["mp4"])[0] + "_community.png"
    img.save(path)
    s1 = steps.get(1, {}).get("big", "")
    s2 = steps.get(2, {}).get("big", "")
    s3 = steps.get(3, {}).get("big", "")
    text = (f"오늘 {float(m['rate']):+.2f}% {m['name']}, 판정법 3단계로 확인했습니다.\n"
            f"① 공시 {s1}  ② 거래량 {s2}  ③ 직접 다룬 기사 {s3}\n"
            f"판정은 {mark} — {plan.get('verdict_label', '')}.\n"
            f"여러분 판정은? O / △ / X 로 남겨주세요. (투자 조언 아님)")
    return path, text


SHORTS_SENTENCE_GAP = 0.22
CHART_ZOOM = 1.35
_KEYNUM = re.compile(r"(마이너스\s?|플러스\s?|[-+])?\d[\d,]*(?:\.\d+)?\s?(%|퍼센트|배|억|조|원|건)")


def spoken_text(text):
    """자막은 그대로, 읽기만: 문장 첫 핵심 숫자 앞에 쉼표를 넣어 살짝 끊어 읽게 한다."""
    m = _KEYNUM.search(text)
    if not m or m.start() < 4 or text[m.start() - 2:m.start()].strip() in (",", "은", "는"):
        return text
    return text[:m.start()].rstrip() + ", " + text[m.start():]


CASE_FILE = os.path.join(sv.WORK, "case_counter.json")


def next_case_no():
    """사건파일 번호 — 업로드된 판정 Shorts 수 + 1 (업로드 때 bump_case_no로 올린다)."""
    try:
        return int(json.load(open(CASE_FILE, encoding="utf-8"))["next"])
    except Exception:  # noqa: BLE001
        return 17          # 2026-10-13 기준 판정 포맷 Shorts 16편 업로드됨


def bump_case_no():
    json.dump({"next": next_case_no() + 1}, open(CASE_FILE, "w", encoding="utf-8"))


FORMAT = pipeline.CFG.get("STOCK_FORMAT", "dialog").strip().lower()


def run_one(material):
    """★2026-10-23 기본 포맷을 「따개미×도감탐정」 대화형(stock_dialog.py)으로 교체.
    .env STOCK_FORMAT=classic 이면 예전 카드+나레이션 포맷(run_one_classic)."""
    if FORMAT != "classic":
        import stock_dialog
        return stock_dialog.run_one(material)
    return run_one_classic(material)


def run_one_classic(material):
    name = material["name"]
    log(f"[상한가] {name} ({material['code']})  등락{material['rate']}% "
       f"거래대금{material['trade_amount']//100000000}억  {'공시있음' if material['has_disclosure'] else '공시없음'}")

    history = []
    try:
        history = fetch_price_history(material["code"])
    except Exception as e:
        log(f"  ⚠ 일봉 조회 실패({str(e)[:80]}) — 거래량 배수·차트 없이 진행")
    jf = judge_facts(material, history)
    log(f"  판정 재료: 당일공시 {len(jf['day'])} · 이전공시 {len(jf['earlier'])} · 거래량 {jf['vol_mult']}배 "
        f"· 직접기사 {jf['direct_news']} · 허용 {jf['allowed']}")

    log("  대본 작성 중...")
    plan = make_ticker_script(pipeline.POOL, pipeline.TEXT_MODEL, material, jf)
    log(f"  대본 {len(plan['sentences'])}문장. 제외: {plan.get('excluded_note', '')[:90]}")

    headline = (plan.get("headline_top") or name[:12], plan.get("headline_bottom") or "상한가")

    # ★차트 카드가 배정된 문장은 켄번즈 스톡사진 대신 이 종목의 실제 캔들차트를 쓴다
    # (2026-09-17 추가 — "종목마다 다른 이미지였으면" 요청 반영). 이 문장들은 아래
    # 켄번즈 배경 그룹 계산에서 빼서, 사진 노출 시간 배분이 안 흔들리게 한다.
    chart_img = None
    chart_sentences = {i for i, s in enumerate(plan["sentences"]) if (s.get("card") or {}).get("kind") == "chart"}
    if chart_sentences:
        try:
            if not history:
                raise RuntimeError("일봉 없음")
            disc_tag = (f"당일 공시 {len(jf['day'])}건" if jf["day"] else
                        ("당일 공시 0건" if jf["earlier"] else "공시 0건"))
            rate = float(material["rate"])
            chart_img = sv.render_chart_card(history[-20:], name, callout=f"{rate:+.2f}% · {disc_tag}",
                                             callout_color=(80, 210, 140) if rate >= 0 else (235, 100, 100))
            log(f"  실제 캔들차트 렌더 완료 ({min(len(history), 20)}일치)")
        except Exception as e:
            log(f"  ⚠ 차트 렌더 실패({str(e)[:80]}) — 해당 문장은 일반 배경으로 대체")
            chart_sentences = set()

    log("  배경 사진 수집 중...")
    queries = [q for q in (plan.get("bg_queries") or []) if str(q).strip()]
    backgrounds = sv.fetch_backgrounds(queries or ["stock market ticker board", "financial chart screen",
                                                   "trading floor monitor", "city skyline night"])

    log("  TTS 생성 중...")
    # ★2026-09-23: 문장 사이 0.5초 안팎의 숨(슈퍼토닉 꼬리 0.3초 + 0.22초), 핵심 숫자 앞 짧은 쉼.
    # 슈퍼토닉은 음 높이 강세(SSML)를 지원하지 않아서, 쉼표로 숫자 앞에 틈을 만드는 게 한계다.
    gap0 = hv.SENTENCE_GAP
    hv.SENTENCE_GAP = SHORTS_SENTENCE_GAP
    try:
        seg_wavs, durations = hv.synth_all([{"text": spoken_text(s["text"])} for s in plan["sentences"]])
    finally:
        hv.SENTENCE_GAP = gap0

    log("  자막 렌더링 중...")
    n_sent = len(plan["sentences"])
    photo_idx = [i for i in range(n_sent) if i not in chart_sentences]
    bg_of = {}
    for rank, si in enumerate(photo_idx):
        bg_of[si] = min(rank * len(backgrounds) // max(1, len(photo_idx)), len(backgrounds) - 1)
    bg_total = {}
    for si in photo_idx:
        bg_total[bg_of[si]] = bg_total.get(bg_of[si], 0.0) + durations[si]
    bg_elapsed = {}

    scene_paths, scene_durs = [], []
    # ★2026-10-13 '재미' 레이어(stock_fx): 사건파일 배지, 퀴즈 배너, 단계 숫자 카운트업, 판정 도장, 효과음
    import stock_fx as FX
    case_no = next_case_no()
    # 퀴즈는 '판정 맞히기'로 고정한다 — 답(판정)은 끝부분 도장에서 공개돼 끝까지 보게 만든다.
    # (LLM에 '공시 몇 건?' 퀴즈를 맡겼더니 첫 문장에서 답을 먼저 말해 버렸다 — 2026-10-13 시험)
    quiz = "판정은 O·△·X?"
    events, t_now = [], 0.0

    def emit(shown, card, bg, d, quiz_on=False, stamp=None):
        nonlocal t_now
        pth = sv.render_scene(shown, len(scene_paths), headline, card, bg)
        FX.apply_overlays(pth, case_no=case_no, quiz=quiz if quiz_on else None, stamp=stamp)
        scene_paths.append(pth)
        scene_durs.append(d)
        t_now += d

    for si, (sent, dur) in enumerate(zip(plan["sentences"], durations)):
        is_chart = si in chart_sentences
        card = sent.get("card") or {}
        kind = card.get("kind")
        if not is_chart:
            bidx = bg_of[si]
            base_bg, total = backgrounds[bidx], bg_total.get(bidx, dur) or dur
        chart_rank = sorted(chart_sentences).index(si) if is_chart else -1
        quiz_on = si <= 1
        # 효과음 이벤트(문장 시작 시각 기준)
        if si == 0:
            events.append((t_now, "whoosh"))
        elif kind == "step":
            events.append((t_now, "ding" if card.get("n") == 1 else "whoosh"))
        elif kind == "verdict":
            events.append((t_now + 0.28, "thud"))
        elif si == len(plan["sentences"]) - 1:
            events.append((t_now, "tick"))
        sent_elapsed = 0.0
        for k_step, (shown, d) in enumerate(hv.build_subtitle_steps(sent["text"], dur)):
            if is_chart:
                if chart_rank == 0:
                    k = max(1, round(d * 10))
                    for j in range(k):
                        p = (sent_elapsed + d * (j + 0.5) / k) / max(dur, 0.1)
                        z = 1.0 + (CHART_ZOOM - 1.0) * min(1.0, p) ** 0.8
                        emit(shown, card, sv.zoom_chart(chart_img, z), d / k, quiz_on)
                    sent_elapsed += d
                    continue
                frame_bg = sv.zoom_chart(chart_img, CHART_ZOOM)
            else:
                progress = bg_elapsed.get(bidx, 0.0) / total
                frame_bg = sv.ken_burns_frame(base_bg, progress)
                bg_elapsed[bidx] = bg_elapsed.get(bidx, 0.0) + d
            if k_step == 0 and kind == "step" and d > 0.8:
                # 단계 카드: 큰 숫자가 0부터 0.6초 동안 올라간다
                for j in range(6):
                    c2 = dict(card, big=FX.count_up(card.get("big", ""), (j + 1) / 6))
                    emit(shown, c2, frame_bg, 0.1, quiz_on)
                emit(shown, card, frame_bg, d - 0.6, quiz_on)
            elif kind == "verdict":
                mark = card.get("mark", "X")
                if k_step == 0 and d > 0.6:
                    blank = dict(card, mark="")          # 기호는 도장이 대신 그린다
                    for j in range(6):
                        emit(shown, blank, frame_bg, 0.07, quiz_on, stamp=(mark, (j + 1) / 6))
                    emit(shown, blank, frame_bg, d - 0.42, quiz_on, stamp=(mark, 1.0))
                else:
                    emit(shown, dict(card, mark=""), frame_bg, d, quiz_on, stamp=(mark, 1.0))
            else:
                emit(shown, card, frame_bg, d, quiz_on)

    day = datetime.date.today().isoformat()
    safe = re.sub(r'[\\/:*?"<>|]', "", name).strip()[:40] or "상한가"
    out_dir = os.path.join(OUT, day)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{safe}_{material['code']}.mp4")

    log("  영상 합성 중...")
    clip_auto.build_video(scene_paths, seg_wavs, scene_durs, out_path)
    clip_auto.clean_work()
    try:
        FX.mix_sfx(out_path, FX.sfx_track(events, sum(scene_durs), os.path.join(sv.WORK, "sfx_track.wav")))
        log(f"  효과음 {len(events)}개 · 사건파일 No.{case_no}" + (f" · 퀴즈 '{quiz}'" if quiz else ""))
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 효과음 합성 실패(영상은 그대로): {str(e)[:100]}")
    plan["case_no"] = case_no

    with open(os.path.splitext(out_path)[0] + ".plan.json", "w", encoding="utf-8") as f:
        json.dump({"material": material, "plan": plan}, f, ensure_ascii=False, indent=1)

    log("  자동 QA 확인 중...")
    ok, reason = sv.qa_check(out_path)
    log(f"  QA 결과: {'통과' if ok else '실패'} — {reason}")
    kinds = {}
    for s in plan["sentences"]:
        k = (s.get("card") or {}).get("kind", "none")
        kinds[k] = kinds.get(k, 0) + 1
    log(f"  카드 구성: {kinds}")
    sv.clean_work()

    return {"mp4": out_path, "plan": plan, "material": material, "qa_ok": ok, "qa_reason": reason,
            "judge": jf, "history": history}


# ─────────────────────────────────────────────────────────
# 텔레그램 승인 흐름 (stock_video.py와 같은 봇·같은 state.json 재사용 — 완전 교체이므로
# 두 파이프라인이 동시에 돌 일이 없다. tg/send/esc/load_state/save_state/build_title/upload/
# tg_send_video 등 통신·업로드 인프라는 그대로 sv 것을 쓴다.)
# ─────────────────────────────────────────────────────────
VERDICT_LEDGER = os.path.join(sv.WORK, "verdicts.json")

# ★2026-10-13 자동 모드: 사람이 매일 두 번 눌러야 굴러가던 구조라 9/28~10/12 거래일 9일 중 3일만 올라갔다.
#   후보 전송 → AUTO_WAIT_MIN분 안에 안 고르면 자동 선택 → 제작 즉시 PUBLISH_HOUR시 예약 공개 업로드 →
#   텔레그램엔 [공개 취소]/[지금 공개]만(거부권). PC가 꺼져도 유튜브가 예약 시각에 공개한다.
#   .env STOCK_AUTO=0 이면 예전처럼 사람이 고르고 업로드 버튼을 누른다.
AUTO = pipeline.CFG.get("STOCK_AUTO", "1").strip() != "0"
AUTO_WAIT_MIN = int(pipeline.CFG.get("STOCK_AUTO_WAIT_MIN", "20"))
PUBLISH_HOUR = int(pipeline.CFG.get("STOCK_PUBLISH_HOUR", "19"))


def _recent_codes(days=14):
    try:
        led = json.load(open(VERDICT_LEDGER, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    cut = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    return {x.get("code") for x in led if str(x.get("date", "")) >= cut}


def auto_pick(cands):
    """★2026-10-22 개편. 예전 식(거래대금×가산점)은 대형주 거래대금(조 단위)을 못 이겨서 10/13~10/22 자동 선택 8번이
    전부 대형주 '거래대금 큰데 공시 없다'였고, 같은 종목이 며칠 만에 거의 같은 제목으로 다시 나간 날(10/16 한미반도체,
    10/21 SK하이닉스)은 조회수 16·26으로 죽었다. 사람이 고른 두 날(에스엠벡셀·플리토)은 상한가+당일 공시 소형주였다.
    순서: ① 최근 14일에 다룬 종목 제외 ② 상한가+당일 공시(거래대금 50억↑) ③ 상한가(50억↑) ④ 대형주. 같은 층 안에서는 거래대금 순."""
    if not cands:
        return None
    recent = _recent_codes()
    pool = [c for c in cands if c.get("code") not in recent] or cands

    def tier(c):
        if not c.get("is_major") and c["trade_amount"] >= 50e8:
            return 0 if _day_disclosure(c) else 1
        return 2 if c.get("is_major") else 3
    return min(pool, key=lambda c: (tier(c), -c["trade_amount"]))


def publish_time():
    now = datetime.datetime.now()
    t = now.replace(hour=PUBLISH_HOUR, minute=0, second=0, microsecond=0)
    return max(t, now + datetime.timedelta(minutes=60))


def record_verdict(item, url):
    """판정 원장 — 토요일 롱폼 '지난 판정 후속'과 O 종목 후속 Shorts의 재료."""
    try:
        led = json.load(open(VERDICT_LEDGER, encoding="utf-8")) if os.path.exists(VERDICT_LEDGER) else []
        m, p = item.get("material") or {}, item.get("plan") or {}
        led.append({"date": datetime.date.today().isoformat(), "name": m.get("name"), "code": m.get("code"),
                    "rate": m.get("rate"), "verdict": p.get("verdict"), "verdict_label": p.get("verdict_label"),
                    "close": p.get("close"), "url": url, "title": p.get("yt_title")})
        json.dump(led, open(VERDICT_LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception as e:
        log(f"  ⚠ 판정 원장 기록 실패: {str(e)[:100]}")


def _day_disclosure(mat):
    """후보 단계용 간이 판정 — 오늘·직전 평일 접수 공시가 있나."""
    today = datetime.date.today()
    prev = today - datetime.timedelta(days=3 if today.weekday() == 0 else 1)
    keys = {today.strftime("%Y%m%d"), prev.strftime("%Y%m%d")}
    return [x for x in mat.get("disclosures") or [] if str(x.get("date")) in keys]


def build_message(cands, selected):
    lines = ["📈 <b>상따도감 오늘의 후보</b>", "",
             "만들 종목을 <b>모두</b> 눌러 선택한 뒤 ▶️ 제작 시작을 누르세요.",
             "<i>(대형주 1개는 꼭 섞어서 골라주세요 — 검색 유입용)</i>"]
    for i, c in enumerate(cands):
        mark = "✅" if i in selected else "▫️"
        tag = ("🟢당일공시(O/△ 후보)" if _day_disclosure(c) else
               ("🟡이전공시만(△ 후보)" if c.get("has_disclosure") else "🔴공시無(X 후보)"))
        kind = "🏢 대형주" if c.get("is_major") else "🚀 상한가"
        lines.append(f"\n{mark} <b>{i + 1}. {sv.esc(c['name'])}</b>  [{kind} · {tag}]")
        acc = f"  ·  누적상한 {c.get('accum_upper', 0)}회" if c.get("accum_upper") else ""
        lines.append(f"    등락 {c['rate']}%  ·  거래대금 {c['trade_amount']//100_000_000}억{acc}")
        lines.append(f"    <a href=\"https://finance.naver.com/item/main.naver?code={c['code']}\">"
                     f"🔗 네이버 금융에서 보기</a>")
    if selected:
        lines.append(f"\n\n선택됨: <b>{len(selected)}개</b>")
    elif AUTO and cands:
        ap = auto_pick(cands)
        lines.append(f"\n⏱ {AUTO_WAIT_MIN}분 안에 안 고르면 <b>{sv.esc(ap['name'])}</b>로 자동 제작 → "
                     f"{PUBLISH_HOUR}:00 예약 공개(취소 가능)")

    row = [("✅" if i in selected else str(i + 1), f"s:{i}") for i in range(len(cands))]
    buttons = [row[i:i + 5] for i in range(0, len(row), 5)]
    buttons.append([("▶️ 제작 시작", "sgo")])
    buttons.append([("🔄 다시 뽑기", "sagain"), ("❌ 이번 타임 쉬기", "sskip")])
    return "\n".join(lines), buttons


def push(n_upper=2, n_major=1, edit_message_id=None):
    st = sv.load_state()
    if not sv.tg_chat_id():
        raise RuntimeError("chat_id가 없습니다. stock_work/state.json 을 확인하세요.")
    log("소재 선정 중 (상한가 1층→2층 DART + 대형주 워치리스트 혼합)...")
    try:
        cands = pick_mixed_candidates(n_upper=n_upper, n_major=n_major)
    except Exception as e:
        log(f"  후보 선정 실패: {str(e)[:150]}")
        cands = []
    if not cands:
        sv.send("⚠️ 오늘은 확인 가능한 종목을 못 찾았어요.\n"
               "🔄 다시 뽑기를 누르거나 다음 타임을 기다려주세요.",
               [[("🔄 다시 뽑기", "sagain")]], message_id=edit_message_id)
        return
    text, buttons = build_message(cands, [])
    msg = sv.send(text, buttons, message_id=edit_message_id)
    st.update({"candidates": cands, "selected": [], "pushed_at": __import__("time").time(), "started": False,
              "message_id": msg.get("message_id") or edit_message_id,
              "pending": st.get("pending", [])})
    sv.save_state(st)
    log(f"후보 {len(cands)}개 전송 완료")


def produce(picked):
    st = sv.load_state()
    pending = st.get("pending", [])
    for i, c in enumerate(picked, 1):
        sv.send(f"🎬 <b>{sv.esc(c['name'])}</b>\n\n제작 중... ({i}/{len(picked)}, 약 7분 소요)")
        try:
            result = run_one(c)
        except Exception as e:
            log(f"  실패: {str(e)[:200]}")
            sv.send(f"❌ 제작 실패: {sv.esc(c['name'])}\n{sv.esc(str(e)[:200])}")
            continue
        plan = result["plan"]
        yt_title, _tags = sv.build_title(plan)
        qa = "✅ QA 통과" if result["qa_ok"] else f"⚠️ QA 실패: {sv.esc(result['qa_reason'][:60])}"
        sv.tg_send_video(result["mp4"], f"{sv.esc(yt_title)}\n{qa}")
        stock_url = f"https://finance.naver.com/item/main.naver?code={c['code']}"
        script = "\n".join(f"{j+1}. {s['text']}" for j, s in enumerate(plan["sentences"]))
        pending.append({"mp4": result["mp4"], "url": stock_url, "material": c,
                        "plan": {"yt_title": plan.get("yt_title"), "hashtags": plan.get("hashtags"),
                                  "headline_top": plan.get("headline_top"),
                                  "headline_bottom": plan.get("headline_bottom"),
                                  "verdict": plan.get("verdict"), "verdict_label": plan.get("verdict_label"),
                                  "close": (result.get("judge") or {}).get("close"),
                                  "sentences": [{"text": s["text"]} for s in plan["sentences"]]}})
        disc_note = (f"공시 {len(c['disclosures'])}건 확인됨" if c["has_disclosure"]
                    else "최근 7일 공시 없음 확인됨")
        if AUTO:
            item = pending[-1]
            try:
                when = publish_time()
                url = sv.upload({"mp4": item["mp4"], "plan": item["plan"], "post": {"url": stock_url}},
                                privacy="private", desc=build_description(c, item["plan"]), publish_at=when)
                record_verdict(item, url)
                bump_case_no()
                vid = re.search(r"(?:shorts/|youtu\.be/)([\w-]+)", url).group(1)
                pending[-1] = None
                sv.send(f"⏰ <b>{when:%H:%M} 자동 공개 예약</b> — {sv.esc(yt_title)}\n({disc_note})\n\n"
                        f"<code>{sv.esc(script[:2500])}</code>\n\n{url}\n"
                        f"공시·수치에 문제가 있으면 공개 취소를 누르세요. 아무것도 안 누르면 그대로 공개됩니다.",
                        [[("🚫 공개 취소", f"sx:{vid}"), ("▶️ 지금 공개", f"sn:{vid}")]])
            except Exception as e:
                log(f"  ⚠ 예약 업로드 실패 → 수동 업로드 버튼으로 전환: {str(e)[:120]}")
                sv.send(f"⚠️ 예약 업로드 실패: {sv.esc(str(e)[:150])}\n수동으로 올려주세요.",
                        [[("⬆️ 업로드(공개)", f"sup:{len(pending)-1}"), ("🗑 폐기", f"sdel:{len(pending)-1}")]])
        else:
            sv.send(f"📝 <b>대본 검수</b>\n\n제목: <b>{sv.esc(yt_title)}</b>\n({disc_note})\n\n"
                   f"<code>{sv.esc(script[:3000])}</code>\n\n"
                   f"{sv.esc(stock_url)}\n공시·수치가 맞는지 확인 후 업로드하세요.",
                   [[("⬆️ 업로드(공개)", f"sup:{len(pending)-1}"),
                     ("🗑 폐기", f"sdel:{len(pending)-1}")]])
        try:
            cpath, ctext = make_community_post(result)
            sv.tg_send_photo(cpath, "📣 커뮤니티 게시글 초안 (업로드 후 유튜브 스튜디오 → 커뮤니티에 직접 올려주세요)\n\n"
                             + ctext)
        except Exception as e:
            log(f"  ⚠ 커뮤니티 초안 실패: {str(e)[:100]}")
    st["pending"] = pending
    sv.save_state(st)


def handle(cb):
    data = cb.get("data", "")
    st = sv.load_state()
    cands = st.get("candidates", [])
    selected = set(st.get("selected", []))
    msg_id = st.get("message_id")

    if data.startswith("s:"):
        i = int(data[2:])
        selected.symmetric_difference_update({i})
        st["selected"] = sorted(selected)
        sv.save_state(st)
        text, buttons = build_message(cands, selected)
        sv.send(text, buttons, message_id=msg_id)
        return False

    if data == "sagain":
        sv.send("🔄 상한가 후보를 다시 확인하는 중입니다... (1분 정도 걸려요)", message_id=msg_id)
        push(edit_message_id=msg_id)
        return False

    if data == "sskip":
        sv.send("이번 타임은 쉽니다.", message_id=msg_id)
        return True

    if data == "sgo":
        if not selected:
            text, buttons = build_message(cands, selected)
            sv.send("먼저 종목을 선택해주세요.\n\n" + text, buttons, message_id=msg_id)
            return False
        st["started"] = True
        sv.save_state(st)
        picked = [cands[i] for i in sorted(selected)]
        names = "\n".join(f"  • {sv.esc(c['name'])}" for c in picked)
        sv.send(f"▶️ <b>제작을 시작합니다</b> ({len(picked)}건)\n\n{names}", message_id=msg_id)
        produce(picked)
        return False

    if data.startswith(("sx:", "sn:")):
        vid = data.split(":", 1)[1]
        try:
            if data.startswith("sx:"):
                sv.set_privacy(vid, "private")
                led = json.load(open(VERDICT_LEDGER, encoding="utf-8")) if os.path.exists(VERDICT_LEDGER) else []
                json.dump([x for x in led if vid not in str(x.get("url"))], open(VERDICT_LEDGER, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=1)
                sv.send(f"🚫 공개 취소 — 비공개로 남겨 뒀습니다.\nhttps://youtu.be/{vid}")
            else:
                sv.set_privacy(vid, "public")
                sv.send(f"▶️ 지금 공개했습니다.\nhttps://youtube.com/shorts/{vid}")
        except Exception as e:
            sv.send(f"❌ 처리 실패: {sv.esc(str(e)[:200])}")
        return False

    if data.startswith(("sup:", "sdel:")):
        i = int(data.split(":")[1])
        pend = st.get("pending", [])
        if i >= len(pend) or not pend[i]:
            sv.send("이미 처리된 항목입니다.")
            return False
        item = pend[i]
        if data.startswith("sdel:"):
            pend[i] = None
            st["pending"] = pend
            sv.save_state(st)
            sv.send("🗑 폐기했습니다.")
            return False
        try:
            desc = (build_description(item["material"], item["plan"])
                    if item.get("material") else None)
            url = sv.upload({"mp4": item["mp4"], "plan": item["plan"],
                            "post": {"url": item["url"]}}, privacy="public", desc=desc)
            sv.send(f"⬆️ 업로드 완료(전체공개)\n{url}")
            record_verdict(item, url)
        except Exception as e:
            sv.send(f"❌ 업로드 실패: {sv.esc(str(e)[:200])}")
        pend[i] = None
        st["pending"] = pend
        sv.save_state(st)
        return False

    return False


SERVE_TIMEOUT = sv.SERVE_TIMEOUT


def serve(timeout=SERVE_TIMEOUT):
    import time

    started, offset = time.time(), None
    log("텔레그램 버튼 대기 중...")
    while time.time() - started < timeout:
        if AUTO:
            st = sv.load_state()
            if (not st.get("started") and st.get("candidates") and st.get("pushed_at")
                    and time.time() - st["pushed_at"] >= AUTO_WAIT_MIN * 60):
                st["started"] = True
                sv.save_state(st)
                pick = auto_pick(st["candidates"])
                log(f"{AUTO_WAIT_MIN}분 동안 선택 없음 → 자동 선택: {pick['name']}")
                sv.send(f"🤖 {AUTO_WAIT_MIN}분 동안 선택이 없어 <b>{sv.esc(pick['name'])}</b>로 자동 제작합니다.")
                produce([pick])
        try:
            r = sv.tg("getUpdates", offset=offset, timeout=30, allowed_updates=["callback_query"])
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
                sv.tg("answerCallbackQuery", callback_query_id=cb["id"])
            except Exception:
                pass
            try:
                if handle(cb):
                    return
            except Exception as e:
                log(f"  처리 오류: {str(e)[:200]}")
                sv.send(f"⚠️ 오류: {sv.esc(str(e)[:200])}")
    log("대기 시간 초과 — 종료")


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="오늘 후보만 보여준다")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--make", type=int, metavar="N", help="N번째(1-based) 후보로 제작(텔레그램 없이)")
    ap.add_argument("--run", action="store_true", help="후보 전송 후 버튼 대기 (스케줄러용)")
    ap.add_argument("--push", action="store_true", help="후보만 전송")
    ap.add_argument("--serve", action="store_true", help="버튼 대기만")
    ap.add_argument("--major", action="store_true", help="대형주 워치리스트만 확인")
    ap.add_argument("--timeout", type=int, default=SERVE_TIMEOUT)
    a = ap.parse_args()

    # ★2026-09-17: 스케줄러가 매일(주말 포함) 15:40에 돈다. 주말엔 증시가 안 열려서
    # 상한가·거래대금이 금요일 데이터 그대로거나 의미가 없다 — 조용히 건너뛴다.
    # "주 5개, 1일 1개"로 줄이자는 사용자 지시와도 맞는다(평일만 자연스럽게 5일).
    if (a.push or a.run) and datetime.date.today().weekday() >= 5:
        log("주말이라 건너뜁니다 (증시 휴장)")
        sys.exit(0)
    # ★2026-09-23: 평일 공휴일(추석 9/24·25 등)도 건너뛴다 — 안 그러면 직전 거래일 데이터로 중복 영상이 나온다.
    import market_calendar
    if (a.push or a.run) and not market_calendar.is_krx_trading_day():
        log("한국 증시 휴장일이라 건너뜁니다")
        sys.exit(0)

    if a.push or a.run:
        push()
        if not a.run:
            sys.exit(0)
    if a.run or a.serve:
        serve(a.timeout)
        sys.exit(0)

    cands = fetch_major_ticker_candidates(top=a.top) if a.major else pick_ticker_candidates(top=a.top)
    if not cands:
        log("후보 없음")
        sys.exit(1)
    for i, c in enumerate(cands, 1):
        print(f"  {i}. {c['name']}({c['code']}) 등락{c['rate']}% 거래대금{c['trade_amount']//100000000}억 "
             f"{'공시'+str(len(c['disclosures']))+'건' if c['has_disclosure'] else '공시없음'}")
    if a.make:
        result = run_one(cands[a.make - 1])
        log(f"✅ 완료: {result['mp4']}")
