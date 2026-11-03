# -*- coding: utf-8 -*-
"""증시 달력 — 휴장일 + 거시 일정 (상따도감 Shorts 휴장 스킵, 일요일 예고 롱폼용).

★여기 날짜는 전부 공식 출처에서 확인한 것만 넣는다(2026-09-23 확인). 추측 날짜 금지.
  - KRX 휴장일: 한국거래소 2026 휴장 공지(정리 출처 jangjeon.kr/events/holidays). 추석 연휴 9/24~26 중
    9/26이 토요일이지만 설·추석은 '일요일' 겹침만 대체공휴일 → 9/28(월)은 정상 개장.
  - FOMC: federalreserve.gov/monetarypolicy/fomccalendars.htm (* = 경제전망 SEP 발표 회의)
  - 미국 CPI: bls.gov/schedule/news_release/cpi.htm (08:30 ET)
  - 미국 고용보고서: bls.gov/schedule/news_release/empsit.htm (08:30 ET)
  - 미국 PCE 물가(개인소득·지출): bea.gov/news/schedule (08:30 ET)
  - 한국 금통위(통화정책방향 결정회의): bok.or.kr 통화정책방향 결정회의 목록(2026)
  - 코스피200 옵션 만기: 매월 둘째 목요일(휴장이면 직전 거래일) — 규칙으로 계산
  - 한국 수출입동향: 산업통상부, 매월 1일 11:00 전월분 발표(2026-09-01 보도자료로 확인). 1일이 주말·휴일이면
    발표일이 불확실해서 넣지 않는다.
새 해가 되면 이 표를 다시 채워야 한다(없는 해는 events_between이 빈 목록 + 경고).

2027년분(2026-11-03 추가). 출처와 확인 수준:
  - KRX 휴장일 2027: ★잠정. 거래소 공지(보통 12월)가 아직 없어 관공서 공휴일·대체공휴일(우주항공청 2027 월력요항 보도)
    + 노동절 + 연말 휴장(12/31)으로 넣었다. 거래소 공지가 나오면 반드시 대조할 것.
    설 2/7(일) → 연휴 2/6~2/8 + 대체 2/9 / 노동절 5/1(토) → 대체 5/3 / 부처님오신날 5/13 / 제헌절 7/17(토) → 대체 7/19 /
    광복절 8/15(일) → 대체 8/16 / 추석 9/14~16 / 개천절 10/3(일) → 대체 10/4 / 한글날 10/9(토) → 대체 10/11 /
    성탄절 12/25(토) → 대체 12/27. 현충일 6/6(일)은 대체공휴일 대상 아님.
  - 미국 휴장 2027: NYSE 2026·2027·2028 휴장 공지(2025-12-23). 성금요일 3/26, 노예해방기념일 6/19(토) → 6/18(금),
    독립기념일 7/4(일) → 7/5(월), 성탄절 12/25(토) → 12/24(금). 메모리얼데이 5/31·6/18 은 규칙상 날짜(검색 결과로 직접 확인 못 함).
  - FOMC 2027: federalreserve.gov 2025-09-05 발표 잠정 일정(직전 회의에서 확정).
  - 미국 CPI·고용 2027: bls.gov 발표 일정표.
  - 미국 PCE 2027: bea.gov 발표 일정 중 확인된 달만(1·2·10월 발표분은 확인 못 해 뺐다).
  - 한국 금통위 2027: 한국은행 2026-10-29 금통위 의결(SBS Biz 보도로 확인, bok.or.kr 원문은 미확인).
"""
import datetime

D = datetime.date

KRX_HOLIDAYS = {
    D(2026, 1, 1), D(2026, 2, 16), D(2026, 2, 17), D(2026, 2, 18), D(2026, 3, 2), D(2026, 5, 1),
    D(2026, 5, 5), D(2026, 5, 25), D(2026, 6, 3), D(2026, 7, 17), D(2026, 8, 17), D(2026, 9, 24),
    D(2026, 9, 25), D(2026, 10, 5), D(2026, 10, 9), D(2026, 12, 25), D(2026, 12, 31),
    # 2027 — ★잠정(거래소 공지 전, 관공서 공휴일 기준)
    D(2027, 1, 1), D(2027, 2, 8), D(2027, 2, 9), D(2027, 3, 1), D(2027, 5, 3), D(2027, 5, 5), D(2027, 5, 13),
    D(2027, 7, 19), D(2027, 8, 16), D(2027, 9, 14), D(2027, 9, 15), D(2027, 9, 16), D(2027, 10, 4), D(2027, 10, 11),
    D(2027, 12, 27), D(2027, 12, 31),
}
KRX_PROVISIONAL_YEARS = {2027}        # 거래소 공지와 대조 전인 해
US_HOLIDAYS = {
    D(2026, 1, 1), D(2026, 1, 19), D(2026, 2, 16), D(2026, 4, 3), D(2026, 5, 25), D(2026, 6, 19),
    D(2026, 7, 3), D(2026, 9, 7), D(2026, 11, 26), D(2026, 12, 25),
    D(2027, 1, 1), D(2027, 1, 18), D(2027, 2, 15), D(2027, 3, 26), D(2027, 5, 31), D(2027, 6, 18),
    D(2027, 7, 5), D(2027, 9, 6), D(2027, 11, 25), D(2027, 12, 24),
}
COVERED_YEARS = {2026, 2027}
# 표가 없는 해에도 확실한 '양력 고정' 휴장일(신정·삼일절·근로자의날·어린이날·현충일·광복절·개천절·한글날·성탄절·연말휴장).
# 설·추석(음력)·대체공휴일·임시공휴일은 규칙으로 못 정하니 그 해 표를 채워야 한다(events_between 경고 유지).
FIXED_KRX_HOLIDAYS_MD = {(1, 1), (3, 1), (5, 1), (5, 5), (6, 6), (8, 15), (10, 3), (10, 9), (12, 25), (12, 31)}

# (시작일, 결과 발표일, SEP 여부) — 결과는 미국 동부 14:00 = 한국 다음날 새벽 3시(서머타임 기준)
FOMC = [
    (D(2026, 1, 27), D(2026, 1, 28), False), (D(2026, 3, 17), D(2026, 3, 18), True),
    (D(2026, 4, 28), D(2026, 4, 29), False), (D(2026, 6, 16), D(2026, 6, 17), True),
    (D(2026, 7, 28), D(2026, 7, 29), False), (D(2026, 9, 15), D(2026, 9, 16), True),
    (D(2026, 10, 27), D(2026, 10, 28), False), (D(2026, 12, 8), D(2026, 12, 9), True),
    (D(2027, 1, 26), D(2027, 1, 27), False), (D(2027, 3, 16), D(2027, 3, 17), True),
    (D(2027, 4, 27), D(2027, 4, 28), False), (D(2027, 6, 8), D(2027, 6, 9), True),
    (D(2027, 7, 27), D(2027, 7, 28), False), (D(2027, 9, 14), D(2027, 9, 15), True),
    (D(2027, 10, 26), D(2027, 10, 27), False), (D(2027, 12, 7), D(2027, 12, 8), True),
]
US_CPI = {  # 발표일(미국 날짜): 기준월
    D(2026, 1, 13): "2025년 12월", D(2026, 2, 13): "1월", D(2026, 3, 11): "2월", D(2026, 4, 10): "3월",
    D(2026, 5, 12): "4월", D(2026, 6, 10): "5월", D(2026, 7, 14): "6월", D(2026, 8, 12): "7월",
    D(2026, 9, 11): "8월", D(2026, 10, 14): "9월", D(2026, 11, 10): "10월", D(2026, 12, 10): "11월",
    D(2027, 1, 13): "2026년 12월", D(2027, 2, 11): "1월", D(2027, 3, 10): "2월", D(2027, 4, 13): "3월",
    D(2027, 5, 12): "4월", D(2027, 6, 10): "5월", D(2027, 7, 14): "6월", D(2027, 8, 11): "7월",
    D(2027, 9, 14): "8월", D(2027, 10, 14): "9월", D(2027, 11, 10): "10월", D(2027, 12, 10): "11월",
}
US_JOBS = {
    D(2026, 1, 9): "2025년 12월", D(2026, 2, 11): "1월", D(2026, 3, 6): "2월", D(2026, 4, 3): "3월",
    D(2026, 5, 8): "4월", D(2026, 6, 5): "5월", D(2026, 7, 2): "6월", D(2026, 8, 7): "7월",
    D(2026, 9, 4): "8월", D(2026, 10, 2): "9월", D(2026, 11, 6): "10월", D(2026, 12, 4): "11월",
    D(2027, 1, 8): "2026년 12월", D(2027, 2, 5): "1월", D(2027, 3, 5): "2월", D(2027, 4, 2): "3월",
    D(2027, 5, 7): "4월", D(2027, 6, 4): "5월", D(2027, 7, 2): "6월", D(2027, 8, 6): "7월",
    D(2027, 9, 3): "8월", D(2027, 10, 8): "9월", D(2027, 11, 5): "10월", D(2027, 12, 3): "11월",
}
US_PCE = {  # 미 경제분석국(BEA) 개인소득·지출(PCE 물가) 발표일(미국 날짜): 기준월 — bea.gov/news/schedule 확인 2026-09-27
    D(2026, 9, 30): "8월", D(2026, 10, 29): "9월", D(2026, 11, 25): "10월", D(2026, 12, 23): "11월",
    # 2027 — 1·2·10월 발표분(2026년 12월·2027년 1월·10월분)은 확인 못 해 비워 둠
    D(2027, 4, 29): "3월", D(2027, 5, 27): "4월", D(2027, 6, 25): "5월", D(2027, 7, 29): "6월",
    D(2027, 8, 25): "7월", D(2027, 9, 30): "8월", D(2027, 10, 28): "9월", D(2027, 12, 22): "11월",
}
BOK_RATE = [D(2026, 1, 15), D(2026, 2, 26), D(2026, 4, 10), D(2026, 5, 28), D(2026, 7, 16),
            D(2026, 8, 27), D(2026, 10, 22), D(2026, 11, 26),
            D(2027, 1, 14), D(2027, 2, 25), D(2027, 4, 9), D(2027, 5, 27), D(2027, 7, 15),
            D(2027, 8, 26), D(2027, 10, 15), D(2027, 11, 25)]

WD = "월화수목금토일"


def is_krx_trading_day(d=None):
    d = d or datetime.date.today()
    if d.year not in COVERED_YEARS and (d.month, d.day) in FIXED_KRX_HOLIDAYS_MD:
        return False                      # 미등록 연도 1/1 을 거래일로 보던 문제(12/30 영상이 '내일=1/1'이 됨)
    return d.weekday() < 5 and d not in KRX_HOLIDAYS


def prev_trading_day(d):
    d -= datetime.timedelta(days=1)
    while not is_krx_trading_day(d):
        d -= datetime.timedelta(days=1)
    return d


def trading_days(start, end):
    out, d = [], start
    while d <= end:
        if is_krx_trading_day(d):
            out.append(d)
        d += datetime.timedelta(days=1)
    return out


def option_expiry(year, month):
    d = D(year, month, 1)
    first_thu = d + datetime.timedelta(days=(3 - d.weekday()) % 7)
    exp = first_thu + datetime.timedelta(days=7)
    while not is_krx_trading_day(exp):
        exp -= datetime.timedelta(days=1)
    return exp


def events_between(start, end):
    """[start, end] 날짜의 거시 일정. 각 항목: {date(한국 기준 체감일), title, detail, kind, src}.
    미국 발표는 한국 시간으로 같은 날 밤(21:30 KST 서머타임 기준)이라 날짜는 미국 날짜 그대로 둔다."""
    ev = []
    for s, e, sep in FOMC:
        if start <= e <= end:
            ev.append({"date": e, "title": "미국 FOMC 금리 결정", "kind": "macro",
                       "detail": f"{s.month}/{s.day}~{e.month}/{e.day} 회의, 결과는 한국 시간 다음날 새벽"
                                 + (" · 경제전망(점도표) 발표 회의" if sep else ""),
                       "src": "federalreserve.gov"})
    for d, m in US_CPI.items():
        if start <= d <= end:
            ev.append({"date": d, "title": f"미국 소비자물가(CPI) {m}분", "kind": "macro",
                       "detail": "미국 동부 08:30 발표 (한국 시간 밤)", "src": "bls.gov"})
    for d, m in US_JOBS.items():
        if start <= d <= end:
            ev.append({"date": d, "title": f"미국 고용보고서 {m}분", "kind": "macro",
                       "detail": "미국 동부 08:30 발표 (한국 시간 밤)", "src": "bls.gov"})
    for d, m in US_PCE.items():
        if start <= d <= end:
            ev.append({"date": d, "title": f"미국 PCE 물가 {m}분", "kind": "macro",
                       "detail": "미국 동부 08:30 발표 (한국 시간 밤) · 미 경제분석국", "src": "bea.gov"})
    for d in BOK_RATE:
        if start <= d <= end:
            ev.append({"date": d, "title": "한국은행 금통위 기준금리 결정", "kind": "macro",
                       "detail": "통화정책방향 결정회의", "src": "bok.or.kr"})
    for y in range(start.year, end.year + 1):
        for mth in range(1, 13):
            try:
                ex = option_expiry(y, mth)
            except ValueError:
                continue
            if start <= ex <= end:
                ev.append({"date": ex, "title": "코스피200 옵션 만기일", "kind": "market",
                           "detail": "매월 둘째 목요일" + (" · 3·6·9·12월은 선물 동시 만기" if mth % 3 == 0 else ""),
                           "src": "한국거래소 규정"})
    d = start
    while d <= end:
        if d.day == 1 and is_krx_trading_day(d):
            pm = 12 if d.month == 1 else d.month - 1
            ev.append({"date": d, "title": f"한국 {pm}월 수출입동향", "kind": "macro",
                       "detail": "산업통상부 11:00 발표", "src": "motir.go.kr"})
        if d.weekday() < 5 and d in KRX_HOLIDAYS:
            ev.append({"date": d, "title": "한국 증시 휴장", "kind": "holiday", "detail": "", "src": "한국거래소"})
        if d.weekday() < 5 and d in US_HOLIDAYS:
            ev.append({"date": d, "title": "미국 증시 휴장", "kind": "holiday", "detail": "", "src": "NYSE"})
        d += datetime.timedelta(days=1)
    if not ({start.year, end.year} <= COVERED_YEARS):
        ev.append({"date": start, "title": "⚠ 달력 미등록 연도", "kind": "warn",
                   "detail": "market_calendar.py에 해당 연도 일정을 채워야 함", "src": ""})
    return sorted(ev, key=lambda x: x["date"])


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    today = datetime.date.today()
    print("오늘 거래일?", is_krx_trading_day(today))
    for e in events_between(D(2026, 9, 21), D(2026, 10, 30)):
        print(e["date"], WD[e["date"].weekday()], e["title"], "|", e["detail"])
