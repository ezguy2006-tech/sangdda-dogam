# -*- coding: utf-8 -*-
"""「상따도감 이번 주 일정표」 일요일 16:9 롱폼 — 주간 자동 제작 (2026-11-01 신설).

  python stock_lf_week_auto.py                    # 이번 일요일 기준 제작 → 텔레그램 승인 대기 (예약 작업이 이걸 돈다)
  python stock_lf_week_auto.py --date 2026-11-01 --facts-only   # 수집·종목선정·대본만 (음성·렌더 없음)
  python stock_lf_week_auto.py --date 2026-11-01 --stills       # 화면 검수 시트 (음성·크레딧 없음)
  python stock_lf_week_auto.py --no-send          # 제작만, 텔레그램 안 보냄

설계 원칙
  - 대본은 템플릿 조립이다. LLM이 숫자·날짜를 만들 여지가 없다(과거 LLM 판정문이 사실과 모순된 적 있음).
    사실은 전부 코드가 가져온다: 거래소 지수, DART 공시 원문, 나스닥 실적 캘린더, 38커뮤니케이션 공모주, 언론 RSS.
  - 퍼센트·종가는 15:40 쇼츠 기록(verdicts.json, 기사와 교차확인됨)과 거래소 지수만 쓴다.
    네이버 시세 API 는 넥스트레이드 통합가라 기사와 다르다 → 차트는 '모양'만 쓴다.
  - 예측·매수매도·목표가·낙인어 금지, 언론 보도는 언론사 표기. 위반 문장이 있으면 제작을 멈추고 텔레그램으로 알린다.
  - yt-package/yt-seo/yt-chapters/yt-script 스킬 규칙을 코드로 강제한다(후크는 채널 소개로 시작 금지, 제목 40/60자,
    썸네일 3단어 이하·제목과 단어 겹침 금지, 설명 첫 두 줄=검색어, 챕터 00:00·3개 이상·10초 이상, 요청은 1개).
"""
import argparse
import datetime
import itertools
import json
import os
import re
import sys
import urllib.parse
import warnings
import xml.etree.ElementTree as ET

import requests

import stock_video as sv
import stock_ticker as T
import stock_longform as LF
import stock_weekly as WK
import stock_preview as SP
import market_calendar as MC
import stock_dialog as D
import stock_lf_case as C

warnings.filterwarnings("ignore")
log = sv.log
OUT_DIR = os.path.join(sv.WORK, "lf_case")
os.makedirs(OUT_DIR, exist_ok=True)
EXTRA_FILE = os.path.join(sv.WORK, "weekly_extra_events.json")     # 달력 모듈에 없는 비정기 대형 일정(선거 등)을 사람이 적는다
CACHE_FILE = os.path.join(OUT_DIR, "dart_cache.json")
WD = "월화수목금토일"
HEAD = "상따도감 이번 주 일정표"
MAX_SEC = 300                      # 5분 이하
MIN_SEC = 120                      # 이보다 짧으면 재료 부족 — 올리지 않는다
US_SEMI = {"AMD", "ARM", "QCOM", "NVDA", "MU", "AVGO", "TSM", "ASML", "INTC", "AMAT", "LRCX"}
SEMI_KR = {"000660", "005930", "042700"}
BIGTECH = ["애플", "엔비디아", "마이크로소프트", "알파벳", "아마존", "메타", "테슬라", "브로드컴", "AMD", "마이크론", "퀄컴", "팔란티어", "ARM"]
BANNED = re.compile(r"사세요|담으세요|추격|목표가|손절|관망|세력|작전|가짜|주가조작|확실히|무조건|100%|폭등|떡상|미쳤|역대급|충격|대박|급등주 추천|오릅니다|내립니다|오를 것|내릴 것")
NEWS_BAD_SRC = SP.BAD_SRC
NEWS_BAD_TITLE = re.compile(SP.BAD_TITLE.pattern + r"|목표주가|목표가|추천|세력|작전|폭등|떡상|대박|충격|펀드|ETF|수익률|마켓노트|포토")
PHRASES = [  # (공시 제목 패턴, 대사용 문구, 메모용 짧은 말)
    (r"잠정실적|영업실적|영업\(잠정\)", "영업 잠정실적을 공시했습니다", "영업(잠정)실적"),
    (r"단일판매|공급계약", "단일판매·공급계약을 공시했습니다", "공급계약"),
    (r"유상증자결정", "유상증자 결정을 공시했습니다", "유상증자 결정"),
    (r"자기주식취득|자기주식처분", "자기주식 관련 결정을 공시했습니다", "자기주식"),
    (r"배당결정", "배당 결정을 공시했습니다", "배당 결정"),
    (r"합병|분할", "합병·분할 관련 공시를 냈습니다", "합병·분할"),
    (r"최대주주변경", "최대주주 변경을 공시했습니다", "최대주주 변경"),
]


# ── 한국어 도우미 ─────────────────────────────────────────
def has_batchim(w):
    ch = re.sub(r"[^0-9A-Za-z가-힣]", "", w)[-1:]
    if not ch:
        return False
    if "가" <= ch <= "힣":
        return (ord(ch) - 0xAC00) % 28 != 0
    if ch.isdigit():
        return ch in "013678"                 # 영(0, 끝자리 0=십·백·천·만도 받침)·일·삼·육·칠·팔
    return ch.upper() in "LMNR"               # 엘·엠·엔·알


def josa(w, with_b, without_b):
    return w + (with_b if has_batchim(w) else without_b)


def won(n):
    """1,480,899,838,000 → '1조 4,809억 원' (억 단위 사사오입, 음수는 '-' 부호, 0<|n|<0.5억은 '1억 원 미만')"""
    sign = "-" if n < 0 else ""
    eok = (abs(int(n)) + 50_000_000) // 100_000_000      # round()는 짝수 반올림이라 2.5억→2억이 된다
    if eok == 0 and n:
        return f"{sign}1억 원 미만"                       # '0억 원'은 사실과 다르게 들린다
    jo, rest = divmod(eok, 10000)                         # 음수를 divmod 하면 '-1조 5,191억'처럼 틀린다 → 절댓값으로
    if jo and rest:
        return f"{sign}{jo}조 {rest:,}억 원"
    return f"{sign}{jo}조 원" if jo else f"{sign}{rest:,}억 원"


def and_join(names):
    """['A','B'] → 'A와/과 B' (받침에 맞게), 3개 이상은 '·'"""
    if len(names) == 2:
        return names[0] + ("과" if has_batchim(names[0]) else "와") + " " + names[1]
    return "·".join(names)


def md(d):
    return f"{d.month}월 {d.day}일"


def mdw(d):
    return f"{d.month}/{d.day}({WD[d.weekday()]})"


def clean_title(s):
    """폰트에 없는 한자·따옴표를 화면에 나오기 전에 고친다(Gumi Romance 에는 美 글리프가 없어 빈칸이 됐다)."""
    for a, b in {"美": "미국", "韓": "한국", "中": "중국", "日": "일본", "英": "영국", "獨": "독일", "佛": "프랑스"}.items():
        s = s.replace(a, b)
    s = re.sub(r"[一-鿿]", "", s)
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


# ── 수집 ─────────────────────────────────────────────────
def _cache():
    try:
        return json.load(open(CACHE_FILE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _doc(rcept, cache):
    if rcept not in cache:
        cache[rcept] = re.sub(r"\s+", " ", LF.fetch_dart_text(rcept))
    return cache[rcept]


def _dates(seg):
    return [datetime.date(int(y), int(m), int(d)) for y, m, d in re.findall(r"(20\d\d)\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", seg)]


_DATE_ONLY_WORDS = {"정정전", "정정후", "변경전", "변경후", "예정"}


def _label_dates(seg):
    """항목 이름 바로 뒤의 날짜들만. 다음 항목 이름(한글 단어)이 나오면 거기서 자른다
    — 번호 없는 정정표에서 '납입일 … 신주의 배당기산일 2026년 1월 1일'의 배당기산일을 납입일로 읽지 않게."""
    for w in re.finditer(r"[가-힣]{2,}", seg):
        if w.group(0) not in _DATE_ONLY_WORDS:
            seg = seg[:w.start()]
            break
    return _dates(seg)


def parse_rights(t):
    """유상증자결정 공시 원문 → 납입일·상장예정일(정정이면 '변경 후' = 마지막 날짜)·규모. 못 읽으면 None."""
    out = {}
    m = re.search(r"납입일(.{0,170}?)(?=\s\d{1,2}\.\s|$)", t)
    ds = _label_dates(m.group(1)) if m else []
    out["pay"] = ds[-1] if ds else None
    m = re.search(r"상장\s*예정일(.{0,170}?)(?=\s\d{1,2}\.\s|$)", t)
    ds = _label_dates(m.group(1)) if m else []
    out["list"] = ds[-1] if ds else None
    m = re.search(r"증자방식\s*(제3자배정증자|주주배정후 실권주 일반공모|주주우선공모증자|주주배정증자|일반공모증자)", t)
    out["method"] = {"제3자배정증자": "제3자배정", "주주배정후 실권주 일반공모": "주주배정", "주주우선공모증자": "주주우선공모",
                     "주주배정증자": "주주배정", "일반공모증자": "일반공모"}.get(m.group(1)) if m else None
    # 정정 공시는 앞의 정정표에 '정정전' 값이 먼저 나오고 본문(변경 후)이 뒤에 온다 → 마지막 값을 쓴다
    sh = ([None] + list(re.finditer(r"신주의 종류와 수\s*보통주식\s*\(주\)\s*([\d,]+)", t)))[-1]
    pr = ([None] + list(re.finditer(r"신주 발행가액\s*보통주식\s*\(원\)\s*([\d,]+)", t)))[-1]
    out["shares"] = int(sh.group(1).replace(",", "")) if sh else None
    out["price"] = int(pr.group(1).replace(",", "")) if pr else None
    out["size"] = None
    seg = ([None] + list(re.finditer(r"자금조달의 목적(.{0,400}?)5\.\s*증자방식", t)))[-1]
    if seg and out["shares"] and out["price"]:
        total = sum(int(x.replace(",", "")) for x in re.findall(r"\(원\)\s*([\d,]{7,})", seg.group(1)))
        calc = out["shares"] * out["price"]
        if total and abs(total - calc) / calc < 0.01:        # 주식수×발행가 와 자금조달 합계가 맞을 때만 규모를 말한다
            out["size"] = calc
    return out


def parse_earnings(doc):
    """영업(잠정)실적 공시 원문 → 분기 매출·영업이익(전년동기·직전분기 대비). 못 읽거나 숫자가 안 맞으면 None.
    표 형식: '매출액 당해실적 31,597,447 33,037,055 -4.4 - 28,686,037 10.1 -' (단위 백만원)."""
    if not re.search(r"단위\s*:\s*백만원", doc):
        return None
    q = re.search(r"당기실적\s*(\d{4})-(\d{2})-\d{2}\s*~\s*(\d{4})-(\d{2})-\d{2}", doc)
    out = {"q": f"{(int(q.group(4)) - 1) // 3 + 1}분기" if q else None}
    for key, label in (("rev", "매출액"), ("op", "영업이익")):
        # 증감률 칸은 숫자·'-' 외에 적자전환·흑자전환·적자지속 같은 글자도 온다(적자 표) → 글자면 증감률 없음(None)
        m = re.search(label + r"(?:\(손실\))? 당해실적 (-?[\d,]+) (-?[\d,]+|-) (-?[\d.]+|-|[가-힣]+) \S+ (-?[\d,]+|-) (-?[\d.]+|-|[가-힣]+)", doc)
        if not m:
            return None
        num = lambda x: int(x.replace(",", "")) * 1_000_000 if re.fullmatch(r"-?[\d,]+", x) else None  # noqa: E731
        pct = lambda x: float(x) if re.fullmatch(r"-?[\d.]+", x) else None  # noqa: E731
        cur, prev, yoy_base = num(m.group(1)), num(m.group(2)), num(m.group(4))
        qoq, yoy = pct(m.group(3)), pct(m.group(5))
        if yoy is not None and (yoy_base is None or yoy_base <= 0):
            yoy = None                          # 기준이 적자·0이면 증감률을 검증할 수 없다 → 말하지 않는다
        if qoq is not None and (prev is None or prev <= 0):
            qoq = None
        if yoy is not None and yoy_base and yoy_base > 0 and cur is not None and abs((cur / yoy_base - 1) * 100 - yoy) > 0.6:
            return None                         # 공시의 증감률과 직접 계산이 어긋나면 파싱을 믿지 않는다
        if qoq is not None and prev and prev > 0 and abs((cur / prev - 1) * 100 - qoq) > 0.6:
            return None
        out[key] = {"cur": cur, "qoq": qoq, "yoy": yoy}
    return out if out["q"] and out["rev"]["cur"] is not None and out["op"]["cur"] is not None else None


def day_earnings(code, d):
    """그날 올라온 영업(잠정)실적(최초 공시) 원문을 파싱."""
    try:
        for x in WK.dart_range(code, d, d) or []:
            if re.search(r"영업\(?잠정\)?실적|잠정실적", x["title"]) and "기재정정" not in x["title"]:
                return parse_earnings(re.sub(r"\s+", " ", LF.fetch_dart_text(x["rcept_no"])))
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 잠정실적 해석 실패({code}): {str(e)[:60]}")
    return None


def kospi_block(F):
    rows = [(r["date"], float(r["close"]), float(r["ratio"])) for r in LF.fetch_index("KOSPI", 14)]
    lm, lf_ = F["lmon"].isoformat(), F["lfri"].isoformat()
    wk = [r for r in rows if lm <= r[0] <= lf_]
    base = [r for r in rows if r[0] < lm]
    assert wk and len(base) >= 2, "코스피 지난주 데이터 부족"
    seq = base[-2:] + wk
    return {"rows": seq, "base_idx": 1, "week_pct": (wk[-1][1] / base[-1][1] - 1) * 100, "last": wk[-1]}


def ipo_week(mon, fri):
    """38커뮤니케이션 공모주 청약일정(http). 이번 주에 청약이 '시작'하는 곳."""
    try:
        r = requests.get("http://www.38.co.kr/html/fund/index.htm?o=k", headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        r.encoding = "euc-kr"
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 공모주 일정 조회 실패: {str(e)[:60]}")
        return []
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S):
        c = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x).replace("&nbsp;", " ")).strip()
             for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
        m = len(c) >= 6 and re.match(r"(20\d\d)\.(\d\d)\.(\d\d)~(\d\d)\.(\d\d)", c[1])
        if not m:
            continue
        st = datetime.date(int(m[1]), int(m[2]), int(m[3]))
        if not (mon <= st <= fri):
            continue
        fixed = c[2].replace(",", "").isdigit()
        price = f"{int(c[2].replace(',', '')):,}" if fixed else c[3]
        out.append({"start": st, "name": re.sub(r"\s*\(.*?\)", "", c[0]), "win": f"{int(m[2])}/{int(m[3])}~{int(m[4])}/{int(m[5])}",
                    "price": price, "fixed": fixed, "broker": c[5].split(",")[0]})
    out.sort(key=lambda x: (x["start"], x["name"]))
    return out


OFFICE_OK = re.compile(r"^(연합뉴스|연합인포맥스|뉴시스|뉴스1|조선일보|중앙일보|동아일보|한국경제|매일경제|서울경제|머니투데이|이데일리|파이낸셜뉴스|"
                       r"헤럴드경제|아시아경제|이투데이|한국일보|한겨레|경향신문|전자신문|전기신문|시사저널e|서울파이낸스|자본시장뉴스|"
                       r"비즈니스포스트|브릿지경제|뉴스토마토|글로벌이코노믹|SBS Biz|SBS|KBS|MBC|YTN|JTBC|이코노미스트|더벨|조선비즈|디일렉)")
ALIAS = {"네이버": ["네이버", "NAVER"], "SK하이닉스": ["SK하이닉스", "하이닉스"], "삼성전자": ["삼성전자", "삼전"], "현대차": ["현대차", "현대자동차"],
         "LG에너지솔루션": ["LG에너지솔루션", "LG엔솔", "엔솔"], "POSCO홀딩스": ["POSCO홀딩스", "포스코홀딩스"], "삼성바이오로직스": ["삼성바이오로직스", "삼바"]}
LOW_OFFICE = re.compile(r"Investing|네이버|다음|Yahoo|MSN|블로그|티스토리|유튜브", re.I)


def good_headline(office, title):
    """낚시·질문형·따옴표 중첩·'By 매체' 꼬리가 있는 제목은 말로 읽기에 부적합 — 쓰지 않는다."""
    return not (LOW_OFFICE.search(office) or re.search(r"[?'\"‘’“”]|By [A-Z]", title) or re.search(r"(까|나|가)$", title)
                or NEWS_BAD_TITLE.search(title) or BANNED.search(title))


def google_news(q, today, days=4, limit=2, must=None):
    seen, out = set(), []
    try:
        u = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + f" when:{days}d") + "&hl=ko&gl=KR&ceid=KR:ko"
        root = ET.fromstring(requests.get(u, timeout=20, headers={"User-Agent": "Mozilla/5.0"}).content)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 뉴스 조회 실패({q}): {str(e)[:60]}")
        return []
    for it in root.findall(".//item"):
        office = (it.findtext("source") or "").strip()
        title = clean_title(re.sub(r"\s+-\s+[^-]+$", "", it.findtext("title") or ""))
        try:
            pub = datetime.datetime.strptime(it.findtext("pubDate")[:16], "%a, %d %b %Y").date()
        except Exception:  # noqa: BLE001
            continue
        raw = re.sub(r"\s+-\s+[^-]+$", "", it.findtext("title") or "")
        if (today - pub).days > days or NEWS_BAD_SRC.search(office) or not good_headline(office, raw):
            continue
        if not OFFICE_OK.search(office) or len(title) > 50 or len(title) < 8 or office in seen:
            continue
        if must and not any(w in title for w in must):          # 종목과 무관한 시황 기사는 쓰지 않는다
            continue
        seen.add(office)
        out.append({"office": office, "title": title})
        if len(out) >= limit:
            break
    return out


def classify_day(code, d):
    """그날 공시 중 사업 내용 공시 → (대사 문구, 메모 짧은 말). 없으면 None."""
    try:
        titles = [x["title"] for x in (WK.dart_range(code, d, d) or [])]
    except Exception:  # noqa: BLE001
        return None
    flat = [re.sub(r"[\s()（）]+", "", t) for t in titles]
    for pat, say, short in PHRASES:
        if any(re.search(pat, t) and "기재정정" not in t for t in flat):
            return say, short
    return None


def stock_info(code, name, F, verdicts, us, cache):
    mon, fri = F["mon"], F["fri"]
    info = {"code": code, "name": name, "score": 0.0, "events": [], "move": None, "semi": []}
    try:
        disc = WK.dart_range(code, mon - datetime.timedelta(days=35), min(F["sun"], fri)) or []
    except Exception:  # noqa: BLE001
        disc = []
    for x in disc:
        t_ = x["title"]
        try:
            if "기업설명회" in t_ and "결과" not in t_:
                doc = _doc(x["rcept_no"], cache)
                m = re.search(r"일\s*시\s*및\s*장\s*소\s*일\s*시\s*(\d{4}-\d{2}-\d{2})\s*(\d{2}:\d{2}|--:--)", doc)
                if m:
                    d = datetime.date.fromisoformat(m.group(1))
                    if mon <= d <= fri:
                        info["events"].append({"kind": "ir", "date": d, "time": None if m.group(2) == "--:--" else m.group(2),
                                               "rcept": x["rcept_no"]})
            elif "유상증자결정" in t_ and not re.search(r"결과|종료", t_):
                rt = parse_rights(_doc(x["rcept_no"], cache))
                disc_date = datetime.date(int(x["date"][:4]), int(x["date"][4:6]), int(x["date"][6:]))
                if rt["pay"] and mon <= rt["pay"] <= fri:
                    info["events"].append({"kind": "pay", "date": rt["pay"], "disc_date": disc_date, "fix": "정정" in t_, **rt})
                elif rt["list"] and mon <= rt["list"] <= fri:
                    info["events"].append({"kind": "list", "date": rt["list"], "disc_date": disc_date, "fix": "정정" in t_, **rt})
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ {name} 공시 해석 실패({t_[:20]}): {str(e)[:60]}")
    # 같은 종류 중복(정정 여러 번) 제거 — 같은 날짜·종류는 하나만
    uniq = {}
    for e in info["events"]:
        uniq[(e["kind"], e["date"])] = e
    info["events"] = sorted(uniq.values(), key=lambda e: e["date"])
    # 지난주 15:40 쇼츠에서 확인된 움직임
    mv = [v for v in verdicts if v.get("code") == code and F["lmon"].isoformat() <= v["date"] <= F["lfri"].isoformat()
          and v.get("rate") is not None]
    if mv:
        best = max(mv, key=lambda v: abs(float(v["rate"])))
        if abs(float(best["rate"])) >= 5:
            d = datetime.date.fromisoformat(best["date"])
            info["move"] = {"date": d, "rate": float(best["rate"]), "close": best.get("close"), "phrase": classify_day(code, d)}
    if code in SEMI_KR:
        info["semi"] = [e for e in us if e["sym"] in US_SEMI]
    ev_kinds = {e["kind"] for e in info["events"]}
    info["score"] = (4 * bool(ev_kinds & {"pay", "list"}) + 2 * ("ir" in ev_kinds) + 2 * bool(info["semi"]) + (code in T.MAJOR_TICKERS)
                     + (3 if info["move"] and abs(info["move"]["rate"]) >= 7 else 2 if info["move"] else 0))
    return info


def collect(sun):
    mon, fri = sun + datetime.timedelta(days=1), sun + datetime.timedelta(days=5)
    F = {"sun": sun, "mon": mon, "fri": fri, "lmon": sun - datetime.timedelta(days=6), "lfri": sun - datetime.timedelta(days=2),
         "days": [mon + datetime.timedelta(days=i) for i in range(5)]}
    log(f"[{sun}] 이번 주 {mon}~{fri} 수집...")
    F["kospi"] = kospi_block(F)
    macro = [e for e in MC.events_between(mon, fri) if e["kind"] not in ("warn",)]
    if os.path.exists(EXTRA_FILE):
        for x in json.load(open(EXTRA_FILE, encoding="utf-8")):
            d = datetime.date.fromisoformat(x["date"])
            if mon <= d <= fri:
                macro.append({"date": d, "title": x["text"], "kind": x.get("kind", "macro"), "detail": x.get("detail", ""), "src": "수동"})
    F["macro"] = sorted(macro, key=lambda e: e["date"])
    us = []
    for e in SP.us_earnings(mon, fri):
        sym = (e.get("detail") or "").split(" · ")[0]
        when = "장 마감 후" if "장 마감 후" in e["detail"] else "장 시작 전" if "장 시작 전" in e["detail"] else "시간 미정"
        nm = e["title"].replace("미국 ", "").replace(" 실적 발표", "")
        us.append({"date": e["date"], "name": KRUS.get(nm, nm), "sym": sym, "when": when})
    F["us"] = us
    F["ipo"] = ipo_week(mon, fri)
    try:
        verdicts = json.load(open(os.path.join(sv.WORK, "verdicts.json"), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        verdicts = []
    pool = dict(T.MAJOR_TICKERS)
    for v in verdicts:
        if F["lmon"].isoformat() <= v["date"] <= F["lfri"].isoformat() and v.get("code"):
            pool.setdefault(v["code"], v["name"])
    cache = _cache()
    infos = [stock_info(c, n, F, verdicts, us, cache) for c, n in pool.items()]
    json.dump(cache, open(CACHE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    F["infos"] = infos
    cand = [i for i in infos if (i["events"] or i["move"] or i["semi"]) and i["score"] >= 3]
    cand.sort(key=lambda i: (-i["score"], i["name"]))
    F["focus"] = cand[:3]
    for f in F["focus"]:
        f["rows"] = chart_rows(f["code"])
        must = ALIAS.get(f["name"], [f["name"]])
        qs = ([f"{f['name']} 유상증자"] if any(e["kind"] in ("pay", "list") for e in f["events"]) else []) + [f"{f['name']} 주가", f"{f['name']} 실적"]
        news = []
        for q in qs:
            for n in google_news(q, sun, must=must):
                if n["office"] not in {x["office"] for x in news} and len(news) < 2:
                    news.append(n)
        f["news"] = news
    F["outlook"] = [n for n in SP.outlook_news(sun, limit=8) if len(clean_title(n["title"])) <= 52 and good_headline(n["office"], n["title"])][:1]
    return F


def chart_rows(code):
    try:
        return [[str(r[0])] + [float(v) for v in r[1:6]] for r in T.fetch_price_history(code, 21)]
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 차트 조회 실패({code}): {str(e)[:60]}")
        return []


# ── 캘린더 ───────────────────────────────────────────────
KRUS = {"Palantir": "팔란티어", "Amgen": "암젠", "Arista Networks": "아리스타", "Shopify": "쇼피파이", "Toyota Motor": "도요타",
        "Arm": "ARM", "Berkshire Hathaway": "버크셔 해서웨이", "Alphabet": "알파벳", "Walmart": "월마트", "Eli Lilly": "일라이 릴리",
        "Uber": "우버", "AbbVie": "애브비", "AstraZeneca": "아스트라제네카", "Chevron": "셰브론", "Exxon Mobil": "엑슨모빌", "Pfizer": "화이자",
        "McDonald's": "맥도날드", "Caterpillar": "캐터필러", "Starbucks": "스타벅스", "Palantir Technologies": "팔란티어", "Airbnb": "에어비앤비", "Disney": "디즈니", "Coca-Cola": "코카콜라", "Visa": "비자", "Mastercard": "마스터카드"}


def calendar_items(F):
    by = {d: [] for d in F["days"]}
    pr = {"macro": 0, "pay": 1, "list": 2, "irf": 3, "us": 4, "ir": 5, "ipo": 6}

    def put(d, kind, chip, say, short, name=None):
        if d in by:
            by[d].append({"kind": kind, "chip": chip, "say": say, "short": short, "name": name, "p": pr[kind if kind in pr else "macro"]})
    for e in F["macro"]:
        t = e["title"]
        m = re.match(r"미국 (고용보고서|소비자물가\(CPI\)|PCE 물가) (\d+)월분", t)
        say = f"미국 {m.group(2)}월 {m.group(1).replace('소비자물가(CPI)', '소비자물가')}" if m else t
        chip = t if e["kind"] == "holiday" else (say + (" (한국 시간 밤)" if "한국 시간 밤" in e.get("detail", "") else ""))
        put(e["date"], "macro", chip, say + (" 발표" if m else ""), say)
    groups = {}
    for e in F["us"]:
        groups.setdefault(e["date"], []).append(e)
    for d, es in groups.items():
        names = [x["name"] for x in sorted(es, key=lambda x: (x["name"] not in BIGTECH, x["name"]))]    # 아는 이름부터
        whens = {x["when"] for x in es}
        show = "·".join(names[:3]) + (f" 외 {len(names) - 3}" if len(names) > 3 else "")
        chip = f"{show} 실적" + (f" (미국 {next(iter(whens))})" if len(whens) == 1 else "")
        put(d, "us", chip, f"{'·'.join(names[:3])} 실적 발표", f"{'·'.join(names[:2])} 실적")
    focus_codes = {f["code"] for f in F["focus"]}
    for i in F["infos"]:
        for e in i["events"]:
            if e["kind"] == "ir":
                put(e["date"], "irf" if i["code"] in focus_codes else "ir", f"{i['name']} IR" + (f" {e['time']}" if e["time"] else ""),
                    f"{i['name']} 기업설명회", f"{i['name']} 설명회", i["name"])
            elif e["kind"] == "pay":
                put(e["date"], "pay", f"{i['name']} 신주 납입일", f"{i['name']} 신주 납입일", f"{i['name']} 납입일")
            elif e["kind"] == "list":
                put(e["date"], "list", f"{i['name']} 신주 상장", f"{i['name']} 신주 상장", f"{i['name']} 신주 상장")
    ig = {}
    for x in F["ipo"]:
        ig.setdefault(x["start"], []).append(x["name"])
    for d, ns in ig.items():
        show = "·".join(ns[:2]) + (f" 외 {len(ns) - 2}" if len(ns) > 2 else "")
        put(d, "ipo", f"청약 시작 {show}", f"{and_join(ns[:3])} 청약 시작", f"공모주 {show}")
    for d in by:                                   # 같은 날 기업설명회는 한 칸으로 합친다(칸이 모자라서 밀리지 않게)
        irs = [x for x in by[d] if x["kind"] in ("ir", "irf")]
        if len(irs) > 1:
            names = [x["name"] for x in irs]
            merged = {"kind": "irf" if any(x["kind"] == "irf" for x in irs) else "ir", "chip": "·".join(names[:3]) + " IR",
                      "say": and_join(names[:3]) + " 기업설명회", "short": "·".join(names[:2]) + " 설명회", "name": None,
                      "names": names, "p": 5}
            by[d] = [x for x in by[d] if x not in irs] + [merged]
        by[d].sort(key=lambda x: x["p"])
    return by


CHIP_KIND = {"macro": "macro", "pay": "pay", "list": "pay", "irf": "ir", "us": "us", "ir": "ir", "ipo": "ipo"}


# ── 대본 ─────────────────────────────────────────────────
def build_script(F):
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

    mon, fri, days = F["mon"], F["fri"], F["days"]
    by = calendar_items(F)
    total_items = sum(len(v) for v in by.values())
    period = f"{mon.year}.{mon.month:02d}.{mon.day:02d} ~ {fri.month:02d}.{fri.day:02d}"
    focus = F["focus"]
    big = [e["name"] for e in F["us"] if e["name"] in BIGTECH]
    macro_main = next((e for e in F["macro"] if e["kind"] == "macro"), None)
    F["period"] = period

    # 0. 도입 — 후크: 채널 소개 없이 바로 약속 → 열린 질문 → 증거 (yt-script)
    chips = []
    for d in days:
        for it in by[d][:1]:
            chips.append(it["short"])
    chips = (chips + [f["name"] for f in focus] + ([f"공모주 {len(F['ipo'])}곳"] if F["ipo"] else []))[:8]
    sub = f"{mon.month}월 {mon.day}일 ~ {fri.day}일" if mon.month == fri.month else f"{mon.month}월 {mon.day}일 ~ {fri.month}월 {fri.day}일"
    sc = S("title", None, lambda t: C.card_title(period, chips, t, head="이번 주 일정표", sub=sub))
    add("owl", "inspect", f"이번 주 월요일부터 금요일까지, 시장이 지켜볼 일정이 {total_items}개 있습니다.", sc)
    top = (macro_main["title"] if macro_main else (big[0] + " 실적" if big else None))
    tail = f"공모주 청약 {len(F['ipo'])}곳" if F["ipo"] else (focus[0]["name"] if focus else "기업 일정")
    add("owl", "base", f"{top + '부터 ' if top else ''}{tail}까지, 한 번에 정리합니다.", sc)
    if focus:
        names = [f["name"] for f in focus[:2]]
        who = names[0] if len(names) == 1 else f"{names[0]}{'과' if has_batchim(names[0]) else '와'} {names[1]}"
        moved = all(f["move"] for f in focus[:2])
        add("owl", "inspect", f"{'지난주 크게 움직인 ' if moved else '이번 주 일정이 걸린 '}{who}에는 어떤 일정이 있을까요?", sc)
    add("ant", "excited", "저는 이번 주에 뭐가 오르는지가 제일 궁금해요!", sc)
    add("owl", "smug", "오를지 내릴지는 아무도 모릅니다. 대신 일정은 확실하게 알 수 있죠.", sc)

    # 1. 지난주 시장
    k = F["kospi"]
    rows, bi = k["rows"], k["base_idx"]
    inweek = rows[bi + 1:]
    sc = S("idx", "지난주 시장", lambda t: C.card_index(rows, t, f"코스피 종가 · {rows[0][0][5:7].lstrip('0')}월 {rows[0][0][8:].lstrip('0')}일~{rows[-1][0][8:].lstrip('0')}일", bi))
    lastd = datetime.date.fromisoformat(rows[-1][0])
    add("owl", "inspect", f"먼저 지난주입니다. 코스피는 {md(lastd)} {rows[-1][1]:,.2f}로 마감했습니다.", sc)
    pk = max(inweek[:-1], key=lambda r: abs(r[2]), default=None)
    if pk and abs(pk[2]) >= 2:
        pd_ = datetime.date.fromisoformat(pk[0])
        add("ant", "shock", f"{WD[pd_.weekday()]}요일에 크게 움직였네요!", sc)
        add("owl", "base", f"{WD[pd_.weekday()]}요일 {abs(pk[2]):.2f}% {'올라' if pk[2] > 0 else '내려'} {pk[1]:,.2f}로 마감했습니다.", sc)
    lr = rows[-1]
    add("owl", "inspect", f"{WD[lastd.weekday()]}요일엔 {abs(lr[2]):.2f}% {'올랐고' if lr[2] >= 0 else '내렸고'}, 한 주 전체로는 전주 금요일보다 "
                          f"{abs(k['week_pct']):.2f}% {'높게' if k['week_pct'] >= 0 else '낮게'} 마감했습니다.", sc)
    if pk and pk[2] * lr[2] < 0 and abs(pk[2]) >= 2:
        add("ant", "sad", "올랐다가 내렸다가, 롤러코스터네요.", sc)
    if F["outlook"]:
        o = F["outlook"][0]
        add("owl", "base", f"{josa(o['office'], '은', '는')} '{clean_title(o['title'])}'라는 제목으로 이번 주 증시를 내다봤습니다.", sc)

    # 2. 요일별 캘린더
    cal_rows = []
    for d in days:
        cal_rows.append((WD[d.weekday()], f"{d.month}/{d.day}", [(CHIP_KIND[i["kind"]], i["chip"]) for i in by[d]]))

    def cal(focus_i):
        return lambda t, f=focus_i: C.card_calendar(cal_rows, f, t)
    busiest = max(range(5), key=lambda i: len(by[days[i]]))
    add("owl", "inspect", "이번 주 일정을 요일별로 한 장에 담았습니다.", S("cal", "이번 주 일정", cal(None)))
    for i, d in enumerate(days):
        items, irn = [], []
        for x in by[d]:
            if x["kind"] == "ipo":
                continue
            if x["kind"] in ("ir", "irf"):
                irn += x.get("names") or [x["name"]]
            else:
                items.append(x["say"])
        if irn:
            items.append(f"{and_join(irn[:3])} 기업설명회")
        items = items[:3]
        if not items:
            continue
        sent = f"{WD[d.weekday()]}요일엔 " + ", ".join(items[:-1] + [josa(items[-1], "이", "가")]) + " 있습니다."
        add("owl", "base", sent, S("cal", "이번 주 일정", cal(i)))
        if i == busiest and len(by[d]) >= 4:
            add("ant", "shock", "하루에 큰 게 다 몰렸네요!", S("cal", "이번 주 일정", cal(i)))

    # 3. 종목 섹션
    ords = ["첫 번째", "두 번째", "세 번째"]
    for si, f in enumerate(focus):
        sec = f"{'①②③'[si]} {f['name']}"
        mem = []
        name, rows_ = f["name"], f["rows"]
        mv = f["move"]
        label = f"{name} 일봉 · 최근 20거래일"
        ev_i = None
        if rows_:
            if mv:
                ev_i = next((i for i, r in enumerate(rows_) if r[0] == mv["date"].strftime("%Y%m%d")), None)
            else:
                pe = next((e for e in f["events"] if e["kind"] in ("pay", "list")), None)
                if pe:
                    ev_i = next((i for i, r in enumerate(rows_) if r[0] == pe["disc_date"].strftime("%Y%m%d")), None)
        first = f"{ords[si]} 종목은 {name}입니다."
        if rows_:
            add("owl", "inspect", first + " 지난주 차트부터 보겠습니다.", S(f"s{si}_draw", sec, lambda t, r=rows_, l=label: C.card_chart(r, 0, t, "draw", tag=False, label=l), mem),
                mem, ("종목", name, C.WHITE))
        else:
            add("owl", "inspect", first, S(f"s{si}_head", sec, lambda t: C.card_disc([name], set(), t, title=f"{name}", hot_tag=""), mem), mem, ("종목", name, C.WHITE))
        if rows_ and ev_i is not None and mv:
            up = mv["rate"] > 0
            tag = (f"{mv['rate']:+.2f}%", C.UP if up else C.DOWN)
            sc = S(f"s{si}_ev", sec, lambda t, r=rows_, e=ev_i, tg=tag, l=label: C.card_chart(r, e, t, "event", tag=tg, label=l), mem)
            add("ant", "shock", f"{WD[mv['date'].weekday()]}요일에 이렇게 {'크게 올랐어요' if up else '확 떨어졌어요'}!", sc)
            close = ""          # verdicts 의 close 는 기사 종가와 다를 수 있어(하이닉스 1,493,000 vs 기사 1,487,000) 말하지 않는다
            same = f" 같은 날 {mv['phrase'][0]}." if mv.get("phrase") else ""
            add("owl", "base" if up else "inspect", f"{md(mv['date'])} {abs(mv['rate']):.2f}% {'올라' if up else '내려'}{close or ''} 마감했습니다.{same}", sc,
                mem, (f"{mv['date'].month}/{mv['date'].day} 등락률", tag[0], tag[1]))
            if mv.get("phrase"):
                mem.append(("같은 날 공시", mv["phrase"][1], C.YEL, len(lines) - 1))
            if ev_i < len(rows_) - 1:
                net = rows_[-1][4] / rows_[ev_i][4] - 1
                if abs(net) >= 0.03:
                    sc2 = S(f"s{si}_af", sec, lambda t, r=rows_, e=ev_i, l=label: C.card_chart(r, e, t, "after", tag=False, label=l), mem)
                    add("owl", "inspect", f"그 뒤 마지막 거래일 마감은 그날보다 {'높았습니다' if net > 0 else '낮았습니다'}.", sc2)
        elif rows_ and ev_i is not None:
            pe = next(e for e in f["events"] if e["kind"] in ("pay", "list"))
            d_ = pe["disc_date"]
            sc = S(f"s{si}_ev", sec, lambda t, r=rows_, e=ev_i, d=d_, l=label: C.card_chart(r, e, t, "event", tag=(f"{d.month}/{d.day} 공시", C.YEL), label=l), mem)
            add("owl", "base", f"차트의 노란 표시가 {md(d_)}, 공시가 나온 날입니다.", sc)
        # 유상증자 블록
        for e in f["events"]:
            if e["kind"] not in ("pay", "list"):
                continue
            method = f"{e['method']} " if e.get("method") else ""
            fix = "정정 " if e.get("fix") else ""
            size = f" 규모는 {won(e['size'])}입니다." if e.get("size") else ""
            nodes = [(mdw(e["disc_date"]), f"{'발행 일정 정정 ' if e.get('fix') else ''}공시", C.WHITE)]
            if e["kind"] == "pay":
                nodes.append((mdw(e["date"]), "납입일", C.ORANGE))
            if e.get("list"):
                nodes.append((mdw(e["list"]), "신주 상장예정일", C.GREEN))
            if len(nodes) >= 3 and e.get("size"):
                sub_ = f"신주 {e['shares']:,}주 · 발행가 {e['price']:,}원"
                sc = S(f"s{si}_tl", sec, lambda t, nd=nodes, nm=name, md_=method, big_=won(e["size"]), sb=sub_: C.card_timeline(f"{nm} {md_}유상증자", big_, sb, nd, t), mem)
            else:
                items = [f"{x[0]} {x[1]}" for x in nodes]
                sc = S(f"s{si}_tl", sec, lambda t, it=items, nm=name: C.card_disc(it, {it[-1]}, t, title=f"{nm} 유상증자 일정", hot_tag="이번 주"), mem)
            add("owl", "inspect", f"{md(e['disc_date'])} {josa(name, '이', '가')} {method}유상증자를 {fix}공시했습니다.{size}", sc,
                mem, ("유상증자 규모", won(e["size"]), C.WHITE) if e.get("size") else None)
            # kind=list 이면 e["date"]는 상장예정일이다(납입일은 e["pay"]) — 상장일을 '납입일'이라 말하던 문제
            when = (f"납입일은 {md(e['date'])}입니다." if e["kind"] == "pay" else
                    (f"납입일은 {md(e['pay'])}, " if e.get("pay") else "") + f"신주 상장 예정일은 {md(e['date'])}입니다.")
            add("owl", "base", when + (f" 발행가는 {e['price']:,}원입니다." if e.get("price") else ""), sc,
                mem, ("납입일", mdw(e["date"]), C.ORANGE) if e["kind"] == "pay" else None)
            if e.get("list"):
                mem.append(("신주 상장예정", mdw(e["list"]), C.GREEN, len(lines) - 1))
        # 기업설명회 블록
        irs = [e for e in f["events"] if e["kind"] == "ir"]
        if irs:
            items, hot = [], set()
            if mv and mv.get("phrase"):
                items.append(f"{md(mv['date'])}({WD[mv['date'].weekday()]}) {mv['phrase'][1]} 공시")
            for e in irs:
                s_ = f"{md(e['date'])}({WD[e['date'].weekday()]}) 기업설명회(IR) 개최" + (f" {e['time']}" if e["time"] else "")
                items.append(s_)
                hot.add(s_)
            sc = S(f"s{si}_ir", sec, lambda t, it=items, h=hot, nm=name: C.card_disc(it, h, t, title=f"{nm} 공시 일정", hot_tag="이번 주"), mem)
            add("ant", "curious", "이번 주엔 뭐가 걸려 있어요?", sc)
            e0 = irs[0]
            add("owl", "inspect", f"{md(e0['date'])} {WD[e0['date'].weekday()]}요일에 기업설명회가 열린다고 공시했습니다.", sc, mem, ("기업설명회", mdw(e0["date"]), C.YEL))
        # 반도체 연관 블록
        if f["semi"]:
            items = [f"{md(e['date'])}({WD[e['date'].weekday()]}) {e['name']} 실적 · 미국 {e['when']}" for e in sorted(f["semi"], key=lambda e: e["date"])][:5]
            sc = S(f"s{si}_semi", sec, lambda t, it=items: C.card_disc(it, set(), t, title="이번 주 반도체 기업 실적 일정", hot_tag=""), mem)
            byd = {}
            for e in f["semi"]:
                byd.setdefault(e["date"], []).append(e["name"])
            parts = [f"{WD[d.weekday()]}요일 {'·'.join(n)}" for d, n in sorted(byd.items())]
            add("owl", "base", f"같은 반도체 업종에서는 {', '.join(parts)} 순서로 실적을 발표합니다.", sc, mem,
                ("이번 주 일정", " · ".join(f"{'·'.join(n)} {d.month}/{d.day}" for d, n in sorted(byd.items()))[:30], C.YEL))
        # 보도 블록
        if f["news"]:
            sc = S(f"s{si}_news", sec, lambda t, nw=f["news"]: C.card_news("이번 주 관련 보도", [(n["office"], n["title"]) for n in nw], t), mem)
            n0 = f["news"][0]
            add("owl", "inspect", f"{josa(n0['office'], '은', '는')} '{n0['title']}'라고 보도했습니다.", sc)
        if si == 0:
            add("ant", "excited", "그럼 오르는 거예요?", lines and scenes[-1])
            add("owl", "smug", "그건 저도 모릅니다. 확인할 수 있는 건 일정뿐입니다.", scenes[-1])

    # 4. 공모주
    if F["ipo"]:
        ipo = F["ipo"][:6]
        ipo_rows = [(x["name"], x["win"], x["price"], x["fixed"], x["broker"]) for x in ipo]
        sc = S("ipo", "공모주 청약", lambda t: C.card_ipo(ipo_rows, t))
        add("owl", "inspect", f"다음은 공모주입니다. 이번 주 청약을 시작하는 곳은 {len(F['ipo'])}곳입니다.", sc)
        byd = {}
        for x in F["ipo"]:
            byd.setdefault(x["start"], []).append(x["name"])
        add("owl", "base", ", ".join(f"{WD[d.weekday()]}요일 {and_join(n)}" for d, n in sorted(byd.items())) + " 순서입니다.", sc)
        fx = [x for x in F["ipo"] if x["fixed"]]
        if fx:
            add("ant", "curious", "공모가는 얼마예요?", sc)
            add("owl", "inspect", "확정된 곳은 " + ", ".join(f"{x['name']} {x['price']}원" for x in fx[:5]) + "입니다.", sc)
        nf = [x for x in F["ipo"] if not x["fixed"]]
        if nf:
            add("owl", "base", f"{josa(and_join([x['name'] for x in nf[:2]]), '은', '는')} 아직 희망 공모가 범위만 나와 있습니다.", sc)
        add("owl", "stamp", "공모가와 상장 예정일은 청약 전에 증권신고서에서 직접 확인하세요.", sc)

    # 5. 마무리 — 요청은 하나
    scored = []
    for i, d in enumerate(days):
        sc_ = sum({"macro": 10, "pay": 5, "list": 4, "irf": 4, "us": 3, "ir": 1, "ipo": 1}[x["kind"]] for x in by[d])
        if sc_:
            scored.append((sc_, d))
    keyd = sorted([d for _, d in sorted(scored, key=lambda x: -x[0])[:3]])
    ck = []
    for d in keyd:
        its = [x["short"] for x in by[d] if x["kind"] != "ipo"][:2]
        ck.append(f"{md(d)}({WD[d.weekday()]}) " + " · ".join(its))
    sc = S("end", "이번 주 체크", lambda t: C.card_disc(ck, set(), t, title="이번 주 꼭 체크할 날", hot_tag=""))
    add("owl", "base", "정리합니다. 꼭 확인할 날은 " + ", ".join(f"{WD[d.weekday()]}요일 {([x['short'] for x in by[d] if x['kind'] != 'ipo'] or ['공모주'])[0]}" for d in keyd) + "입니다.", sc)
    add("owl", "smug", "이 영상은 종목 추천이 아닙니다. 일정과 공시, 언론 보도를 정리한 것입니다.", sc)
    add("ant", "excited", "여러분이 이번 주 가장 기다리는 일정은 뭐예요? 댓글로 알려 주세요!", sc)
    add("owl", "base", "사건파일은 내일 저녁 7시에 이어집니다.", sc)
    F["secs"] = secs
    F["by"] = by
    return lines, scenes


def lint_script(lines):
    """스킬 규칙·채널 규칙 위반이면 예외 — 잘못된 영상이 올라가는 것보다 멈추는 게 낫다."""
    probs = []
    if lines[0]["text"].startswith("상따도감"):
        probs.append("첫 문장이 채널 소개(yt-script: 후크는 약속·질문·증거로 시작)")
    for i, ln in enumerate(lines):
        m = BANNED.search(ln["text"])
        if m:
            probs.append(f"{i}번 줄 금지어 '{m.group(0)}': {ln['text'][:40]}")
        if len(ln["text"]) > 95:
            probs.append(f"{i}번 줄이 너무 김({len(ln['text'])}자)")
    # 따옴표로 인용한 뉴스 제목('구독경제 …') 안의 단어는 요청이 아니다(F-3) — 금지어 검사는 인용까지 그대로 한다
    asks = sum(bool(re.search(r"댓글|구독|좋아요|알려 주세요", re.sub(r"'[^']*'", "", ln["text"]))) for ln in lines)
    if asks > 1:
        probs.append(f"요청이 {asks}개(마무리 요청은 1개)")
    if probs:
        raise RuntimeError("대본 검사 실패: " + " / ".join(probs[:5]))


# ── 패키징 (yt-package / yt-seo / yt-chapters) ──────────────
def thumb_words(F):
    macro = next((e for e in F["macro"] if e["kind"] == "macro"), None)
    big = [e["name"] for e in F["us"] if e["name"] in BIGTECH]
    ws = []
    if macro:
        short = re.sub(r"^미국 ", "", macro["title"])
        short = re.sub(r"\s*(금리 결정|\d+월분)$", "", short).replace("소비자물가(CPI)", "물가").replace("한국 ", "")
        ws.append(short.split(" ")[0] if len(short.split(" ")[0]) >= 3 else short[:6])
    if len(big) >= 2:
        ws.append("빅테크")
    elif big:
        ws.append(big[0])
    if big:
        ws.append("실적")
    return (ws or ["주간", "체크리스트"])[:3]


def make_titles(F, thumb):
    mon, fri = F["mon"], F["fri"]
    wk = f"{mon.month}/{mon.day}~{fri.day}" if mon.month == fri.month else f"{mon.month}/{mon.day}~{fri.month}/{fri.day}"
    tails = []
    for f in F["focus"]:
        if any(e["kind"] == "pay" for e in f["events"]):
            tails.append(f"{f['name']} 납입일")
    tails += [f"{f['name']} 설명회" for f in F["focus"] if any(e["kind"] == "ir" for e in f["events"])]
    if F["ipo"]:
        tails.append(f"공모주 {len(F['ipo'])}곳")
    tails += [f"{f['name']}·{F['focus'][(i + 1) % len(F['focus'])]['name']}" for i, f in enumerate(F["focus"][:2])] if len(F["focus"]) >= 2 else []
    big = [e["name"] for e in F["us"] if e["name"] in BIGTECH and e["name"] not in thumb]
    if big:
        tails.append("·".join(big[:2]))
    tails = [t for t in dict.fromkeys(tails) if not any(w in t for w in thumb)]
    heads = [f"{wk} 증시 일정", f"이번 주 증시 일정 {wk}", f"{mon.month}월 {(mon.day - 1) // 7 + 1}주차 증시 일정"]
    cands = []
    for h in heads:
        for a, b in itertools.combinations(tails, 2):
            cands.append(f"{h}｜{a}, {b}")
        for a, b, c in itertools.combinations(tails, 3):
            cands.append(f"{h}｜{a}·{b}·{c}")
        cands += [f"{h}｜{t}" for t in tails]
    scored = []
    for t in dict.fromkeys(cands):
        if len(t) > 60 or any(w in t for w in thumb) or any(t.count(f["name"]) > 1 for f in F["focus"]):
            continue
        # 모바일 40자 안에서 정보를 최대한 담은 제목이 이긴다(너무 짧은 제목은 클릭 이유가 없다)
        sc = (4 if 28 <= len(t) <= 40 else 1 if len(t) < 28 else 2) + 2 * bool(re.search(r"\d", t)) + 2 * ("증시 일정" in t)             + min(3, t.count("·") + t.count(",") + t.count("곳"))
        if len(t) > 40:                                 # 모바일 40자에서 단어 중간이 잘리면 감점
            sc -= 0 if t[39] in " ｜·," or t[40] in " ｜·," else 2
        scored.append((sc, -len(t), t))
    scored.sort(reverse=True)
    out, heads_used = [], set()
    for sc, _, t in scored:
        h = t.split("｜")[0]
        if h in heads_used and len(out) < 2:
            continue
        out.append(t)
        heads_used.add(h)
        if len(out) == 3:
            break
    if not out:
        out = [f"{wk} 증시 일정 총정리"]
    return out, wk


def make_chapters(F, durs):
    starts = [sum(durs[:i]) for i in range(len(durs))]
    names = {None: "이번 주 한눈에", "지난주 시장": "지난주 코스피 흐름", "이번 주 일정": "요일별 일정표", "공모주 청약": "공모주 청약 일정", "이번 주 체크": "한 줄 정리"}
    ch = []
    for sec, k in F["secs"]:
        nm = names.get(sec) or f"{sec} 차트와 일정"
        s = int(starts[k]) if ch else 0
        ch.append((s, nm))
    # 10초 미만 구간은 앞 챕터에 합친다 (yt-chapters 규칙)
    ok = []
    for i, (s, nm) in enumerate(ch):
        end = ch[i + 1][0] if i + 1 < len(ch) else int(sum(durs))
        if ok and end - s < 10:
            continue
        ok.append((s, nm))
    while len(ok) > 1 and ok[1][0] < 10:              # 첫 챕터(00:00)도 10초 이상 — 짧으면 다음 챕터를 첫 챕터에 합친다
        del ok[1]
    assert ok[0][0] == 0 and len(ok) >= 3, f"챕터 규칙 위반 {ok}"
    return [f"{s // 60}:{s % 60:02d} {nm}" for s, nm in ok]


def make_description(F, wk, chapters, thumb):
    big = [e["name"] for e in F["us"] if e["name"] in BIGTECH][:3]
    macro = [e["title"] for e in F["macro"] if e["kind"] == "macro"][:1]
    bits = [*(["·".join(big) + " 실적"] if big else []), *macro]
    bits += [f"{f['name']} {'납입일' if any(e['kind'] == 'pay' for e in f['events']) else '일정'}" for f in F["focus"][:1]]
    if F["ipo"]:
        bits.append(f"공모주 청약 {len(F['ipo'])}곳")
    l1 = f"{wk} 이번 주 증시 일정 총정리: " + ", ".join(bits) + "."
    names = "·".join(f["name"] for f in F["focus"])
    l2 = f"지난주 코스피 흐름과 {names}의 차트·공시·보도, 공모주 청약 일정을 정리했습니다. 전망이 아니라 일정 정리입니다."
    src = ["📅 출처: 한국거래소(코스피 지수), DART 전자공시", "나스닥 실적 캘린더", "38커뮤니케이션 공모주 일정"]
    offices = list(dict.fromkeys(n["office"] for f in F["focus"] for n in f["news"]))
    lines = [l1, l2, "", "📌 챕터", *chapters, "", " · ".join(src)]
    if offices:
        lines.append("📰 인용 보도: " + ", ".join(offices))
    lines += ["※ 차트는 모양만 보여주는 용도이며, 표시한 등락률은 거래소 정규장 기준(기사·공시로 확인)입니다.",
              "특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "",
              "#주식 #코스피 #증시일정 #공모주 " + " ".join("#" + f["name"].replace(" ", "") for f in F["focus"])]
    # 쿼리 테스트(yt-seo): 사람이 칠 검색어가 제목·첫 두 줄에 들어 있어야 한다
    return "\n".join(lines)


def make_tags(F):
    tags = ["증시일정", "이번주증시", "코스피", "주식", "공모주", "공모주청약", "실적발표"]
    tags += [f["name"] for f in F["focus"]] + [e["name"] for e in F["us"] if e["name"] in BIGTECH][:3]
    return list(dict.fromkeys(tags))[:15]


def make_thumb(F, scenes, lines, durs, words, path):
    i = next(i for i, s in enumerate(scenes) if s["key"] == "cal")
    starts = [sum(durs[:j]) for j in range(len(durs))]
    from PIL import ImageDraw
    fr = C.render(scenes, lines, durs, None, F["period"], HEAD, only_times=[starts[i] + 2.6])[0].convert("RGBA")
    d = ImageDraw.Draw(fr)
    d.rounded_rectangle((40, 810, 1880, 1050), radius=40, fill=(255, 214, 40, 255))
    txt = " ".join(words)
    size = 190
    while C.F(size).getlength(txt) > 1700 and size > 90:
        size -= 10
    d.text((960, 930), txt, font=C.F(size), fill=(24, 24, 30), anchor="mm")
    fr.convert("RGB").resize((1280, 720)).save(path)


# ── 실행 ─────────────────────────────────────────────────
def run(sun, send=True, facts_only=False, stills=False):
    F = collect(sun)
    lines, scenes = build_script(F)
    lint_script(lines)
    chars = sum(len(x["text"]) for x in lines)
    log(f"  종목 {[f['name'] for f in F['focus']]} · 대사 {len(lines)}줄 {chars}자 · 공모주 {len(F['ipo'])}곳")
    if facts_only:
        for f in F["focus"]:
            print(f["name"], f["score"], [e["kind"] + ":" + str(e["date"]) for e in f["events"]], f["move"], [n["office"] for n in f["news"]])
        for ln in lines:
            print(f"[{ln['who']}/{ln['face']}] {ln['text']}")
        return F
    if stills:
        from PIL import Image
        durs = [3.0] * len(lines)
        pick, seen = [], set()
        for i, sc in enumerate(scenes):
            if sc["key"] not in seen or sc["key"] == "cal":
                pick.append(i)
                seen.add(sc["key"])
        shots = C.render(scenes, lines, durs, None, F["period"], HEAD, only_times=[3.0 * i + 2.6 for i in pick])
        paths = []
        for n in range(0, len(shots), 6):
            sheet = Image.new("RGB", (1920, 1620))
            for j, im in enumerate(shots[n:n + 6]):
                sheet.paste(im.resize((960, 540)), ((j % 2) * 960, (j // 2) * 540))
            p = os.path.join(OUT_DIR, f"auto_sheet_{sun.isoformat()}_{n // 6}.jpg")
            sheet.save(p, quality=88)
            paths.append(p)
        print("\n".join(paths))
        return F
    import tts_budget as TB          # 장마감(stock_lf_daily.run)과 같은 타입캐스트 월 한도 장부를 거친다
    TB.prepare(lines)
    segs, durs = D.synth_lines(lines)
    TB.record(lines)
    total = sum(durs)
    log(f"  TTS {'OpenAI 폴백' if D._tc.get('dead') else D.TTS_ENGINE} · 총 {total:.0f}초")
    if total > MAX_SEC:
        raise RuntimeError(f"길이 {total:.0f}초 — 5분을 넘음")
    if total < MIN_SEC:
        raise RuntimeError(f"길이 {total:.0f}초 — 재료가 너무 적은 주(올리지 않음)")
    out_dir = os.path.join(sv.OUT, sun.isoformat())
    os.makedirs(out_dir, exist_ok=True)
    mp4 = os.path.join(out_dir, f"상따도감_이번주일정표_{sun.isoformat()}.mp4")
    vid = os.path.join(OUT_DIR, f"auto_video_{sun.isoformat()}.mp4")
    ev, tot = C.render(scenes, lines, durs, vid, F["period"], HEAD)
    D.mux(vid, segs, ev, tot, mp4)
    words = thumb_words(F)
    titles, wk = make_titles(F, words)
    chapters = make_chapters(F, durs)
    thumb = os.path.splitext(mp4)[0] + "_thumb.png"
    make_thumb(F, scenes, lines, durs, words, thumb)
    desc = make_description(F, wk, chapters, words)
    # yt-seo 쿼리 테스트: 이 검색어가 제목 또는 첫 두 줄에 있어야 한다
    head2 = " ".join(desc.split("\n")[:2]) + " " + titles[0]
    miss = [q for q in ("증시 일정", "공모주") if q not in head2 and (q != "공모주" or F["ipo"])]
    if miss:
        log(f"  ⚠ 검색어 누락(yt-seo 쿼리 테스트): {miss}")
    pkg = {"kind": "preview", "mp4": mp4, "thumb": thumb, "titles": titles, "description": desc, "tags": make_tags(F),
           "total_sec": total, "chapters": chapters}
    json.dump(pkg, open(os.path.splitext(mp4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"  제목 후보: {titles} · 썸네일 '{' '.join(words)}'")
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
    ap.add_argument("--stills", action="store_true")
    a = ap.parse_args()
    sun = datetime.date.fromisoformat(a.date) if a.date else datetime.date.today()
    if sun.weekday() != 6:
        sun = sun + datetime.timedelta(days=(6 - sun.weekday()) % 7)
    try:
        run(sun, send=not a.no_send, facts_only=a.facts_only, stills=a.stills)
    except Exception as e:  # noqa: BLE001  조용히 죽어 아무도 모르는 일이 없게
        import traceback
        traceback.print_exc()
        if not (a.no_send or a.facts_only or a.stills):
            sv.send(f"⚠️ 일요일 「이번 주 일정표」 제작 실패: {sv.esc(str(e)[:300])}")
        raise
