# -*- coding: utf-8 -*-
"""2026-09-27(일) 다음 주 증시 대비 롱폼 — '일정 → 연결 종목 → 이벤트 유형 판정' 구조 (수동 큐레이션 1회차).

자동 예고(stock_preview.py)가 일정만 나열해 2분 51초로 끝나서, 사용자 지시로 다시 만든다.
모든 사실은 2026-09-27에 웹·공식 API로 확인했다(출처는 FACTS 줄마다). 확인 못 한 항목은 넣지 않았다:
  - CME GPU 선물은 '10/1 출시'가 아니라 '10/5 상장 목표, 심사 중'(한국경제·SBS Biz) → 다다음 주 미리보기로만.
  - 누리호 관련 종목은 체계종합기업(한화에어로스페이스)만 — KAI·한화시스템·쎄트렉아이 역할은 근거 미확인이라 제외.
  - 삼성전자 3분기 잠정실적 날짜는 회사 공시 전이라 '미정'.
이벤트 유형(채널 판정): 실적형(숫자가 공표돼 발표 뒤 검증 가능) / 지표형(거시 숫자 → 금리·환율 경로) /
  수급형(공시로 진행률 확인) / 정책형(합의 세부 공개) / 기대감형(날짜만 있고 숫자 없음).
"""
import datetime
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import requests  # noqa: E402

import lf_engine as E  # noqa: E402
import stock_longform as L  # noqa: E402
import stock_lf_render as R  # noqa: E402
import stock_video as sv  # noqa: E402

log = sv.log
GREEN, RED, ACCENT, WHITE, GREY = R.GREEN, R.RED, R.ACCENT, R.WHITE, R.GREY
BLUE = (120, 190, 255)
pct, ud = R.pct, R.up_down_color
SUN = "2026-09-27"
WORK = os.path.join(L.LF_WORK, "preview_" + SUN + "_v2")
OUT_MP4 = os.path.join(sv.OUT, SUN, f"상따도감_다음주증시대비_{SUN}.mp4")
TYPE_COLOR = {"실적형": GREEN, "지표형": BLUE, "수급형": ACCENT, "정책형": WHITE, "기대감형": RED}


def us_hist(sym, kind="stock"):
    j = requests.get(f"https://api.stock.naver.com/{kind}/{sym}/price?page=1&pageSize=6",
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json()
    return {x["localTradedAt"][:10]: float(x["closePrice"].replace(",", "")) for x in j}


def holiday_move(sym, kind):
    h = us_hist(sym, kind)
    a, b = h["2026-09-22"], h["2026-09-25"]
    return a, b, round((b / a - 1) * 100, 2)


def chart_vis(code, name, callout_note):
    rows = [r for r in L.fetch_official_prices(code, 25) if r["vol"] > 0][-16:]
    last = rows[-1]
    return {"kind": "chart", "data": {
        "rows": rows, "event_idx": len(rows) - 1, "title": f"{name} 일봉 · 최근 {len(rows)}거래일 (공식 시세)",
        "callout": f"9/23(수) 종가 {last['close']:,.0f}",
        "side": [("9/23 등락률(공식)", pct(last["ratio"]), ud(last["ratio"])),
                 ("16거래일 전 대비", pct((last["close"] / rows[0]["close"] - 1) * 100, 1),
                  ud(last["close"] - rows[0]["close"])),
                 ("다음 주 볼 것", callout_note, ACCENT)]}}, last


def build():
    ks = L.fetch_index("KOSPI", 5)
    k23 = next(r for r in ks if r["date"] == "2026-09-23")
    mu = holiday_move("MU.O", "stock")
    sox = holiday_move(".SOX", "index")
    ndq = holiday_move(".IXIC", "index")
    sam_vis, sam = chart_vis("005930", "삼성전자", "10/1 새벽 마이크론")
    hy_vis, hy = chart_vis("000660", "SK하이닉스", "자사주 58.79%")
    hwa_vis, hwa = chart_vis("012450", "한화에어로스페이스", "10/7 누리호")
    secs = []

    # ── 0. 결론
    events = [
        ("9/28(월)", "추석 연휴 뒤 재개장 · 미중 합의 세부 공개", "정책형"),
        ("9/30(수) 밤", "미국 8월 PCE 물가", "지표형"),
        ("10/1(목) 새벽", "마이크론 FY26 4분기 실적", "실적형"),
        ("10/1(목) 11시", "한국 9월 수출입동향", "실적형"),
        ("10/2(금) 밤", "미국 9월 고용보고서", "지표형"),
        ("10월 중순 전망", "삼성전자·SK하이닉스 자사주 매입 종료", "수급형"),
        ("10/7(수)", "누리호 5차 발사", "기대감형"),
    ]
    rows, colors = [], []
    for d, t, ty in events:
        rows.append([d, t, ty])
        colors.append([ACCENT, WHITE, TYPE_COLOR[ty]])
    tbl = {"kind": "table", "data": {"title": "다음 주 일정 7개 · 상따도감 유형 판정", "cols": ["언제", "일정", "유형"],
                                     "xs": [50, 400, 1450], "rows": rows, "colors": colors, "hl": None}}
    secs.append({"id": "hook", "header": "다음 주 증시 대비", "badge": ("일정 7개 판정", ACCENT), "chapter": "결론: 숫자로 확인되는 건 몇 개",
                 "facts": [
                     "다음 주(9/28~10/2)와 그 다음 주 초까지 확인할 일정 7개를 골랐다.",
                     "상따도감 유형 판정: 실적형 2개(마이크론 실적, 한국 9월 수출), 지표형 2개(미국 PCE, 미국 고용), 수급형 1개(자사주 매입 종료), 정책형 1개(미중 합의 세부 공개), 기대감형 1개(누리호 5차 발사).",
                     "유형 기준: 실적형은 숫자가 공표돼 발표 뒤 검증 가능, 지표형은 거시 숫자가 금리·환율로 이어지는 경로, 수급형은 공시로 진행률 확인 가능, 정책형은 합의 문서의 세부 내용, 기대감형은 날짜만 있고 숫자는 없는 일정.",
                     "숫자로 결과가 나오는 일정은 7개 중 4개(실적형 2 + 지표형 2).",
                     "이 영상은 전망이나 매매 권유가 아니라 '무엇을 숫자로 확인할지' 정리다."],
                 "beats": [
                     {"id": "num", "visual": {"kind": "bignum", "data": {"big": "7개 중 4개", "label": "발표되는 순간 숫자로 확인되는 일정",
                                                                          "sub": "다음 주 증시 일정 · 상따도감 유형 판정"}},
                      "brief": "결론부터: 일정 7개 중 숫자로 결과가 나오는 건 4개. 나머지는 왜 다른지 영상에서 본다고 예고. 인사 없이.", "min": 3, "max": 4},
                     {"id": "tbl", "visual": tbl,
                      "brief": "표를 위에서 아래로 한 줄씩: 날짜·일정·유형. 유형 이름만 말하고 자세한 건 뒤에서.", "min": 7, "max": 9},
                     {"id": "types", "visual": {"kind": "bullets", "data": {"title": "상따도감 이벤트 유형 5가지", "numbered": False, "items": [
                         "실적형: 숫자가 공표된다 — 발표 뒤 검증 가능", "지표형: 거시 숫자 → 금리·환율로 이어지는 경로",
                         "수급형: 공시로 진행률을 확인할 수 있다", "정책형: 합의 문서의 세부 내용이 핵심",
                         "기대감형: 날짜만 있고 숫자는 없다"]}},
                      "brief": "유형 5가지를 한 항목씩 한 문장으로 정의.", "min": 5, "max": 6}]})

    # ── 1. 재개장
    secs.append({"id": "reopen", "header": "9/28(월) 재개장", "badge": ("추석 뒤 첫 거래일", ACCENT), "chapter": "월요일 재개장 전에 본 것",
                 "facts": [
                     f"한국 증시 마지막 거래일은 9/23(수), 코스피 종가 {k23['close']:,.2f}(공식 등락률 {pct(k23['ratio'])}). 9/24·9/25 추석 휴장, 9/28(월) 재개장.",
                     "파이낸셜뉴스(9/27): 지난주(21~23일) 코스피는 2.71% 상승해 7,080.92로 마감.",
                     f"연휴 동안 미국 증시(9/22 종가 → 9/25 종가, 네이버 해외지수 기준 우리가 계산): 나스닥 {pct(ndq[2])}, 필라델피아 반도체지수 {pct(sox[2])}, 마이크론 {pct(mu[2])}.",
                     "미중 정상회담(9/24, 백악관): 관세 휴전 연장 합의(재경일보·서울신문), 양국 발표 내용에 온도차(서울경제·SBS Biz).",
                     "파이낸셜뉴스(9/27): 28일 미중 합의 세부 내용 공개 예정 — 무역 불확실성 평가가 달라질 수 있다는 보도.",
                     "파이낸셜뉴스(9/27): 미국 10년물 국채금리는 5.16%까지 상승, 국제유가 하락은 부담을 덜고 있다는 보도."],
                 "beats": [
                     {"id": "st", "visual": {"kind": "stats", "data": {"title": "연휴 동안 미국 증시 (9/22 → 9/25 종가)", "tiles": [
                         {"label": "코스피 9/23 종가", "value": f"{k23['close']:,.0f}", "color": WHITE, "sub": f"공식 {pct(k23['ratio'])}"},
                         {"label": "나스닥", "value": pct(ndq[2]), "color": ud(ndq[2]), "sub": "연휴 3거래일"},
                         {"label": "美 반도체지수", "value": pct(sox[2]), "color": ud(sox[2]), "sub": "필라델피아 SOX"},
                         {"label": "마이크론", "value": pct(mu[2]), "color": ud(mu[2]), "sub": f"종가 {mu[1]:,.2f}달러"}]}},
                      "brief": "타일을 왼쪽부터: 한국이 쉰 사이 미국이 얼마나 움직였는지 숫자만. '연휴 중 큰 변화는 없었다' 같은 해석은 숫자로만.", "min": 4, "max": 5},
                     {"id": "news", "visual": {"kind": "news", "data": {"title": "연휴 중 나온 소식", "items": [
                         {"office": "재경일보·서울신문", "time": "9/24~27", "title": "미중 정상회담: 관세 휴전 연장 합의, 양국 발표엔 온도차", "tag": "정책형", "tag_color": WHITE},
                         {"office": "파이낸셜뉴스", "time": "9/27", "title": "28일 미중 합의 세부 내용 공개 예정", "tag": "월요일 확인", "tag_color": ACCENT},
                         {"office": "파이낸셜뉴스", "time": "9/27", "title": "미 10년물 국채금리 5.16%까지 상승, 유가 하락은 부담 완화", "tag": "금리", "tag_color": BLUE}]}},
                      "brief": "기사 세 건을 출처와 함께. 월요일에 합의 세부가 공개된다는 점이 핵심. 전망 수치 인용 금지.", "min": 4, "max": 5}]})

    # ── 2. 마이크론
    secs.append({"id": "micron", "header": "① 마이크론 실적", "badge": ("실적형 · 10/1 새벽", GREEN), "chapter": "① 마이크론 실적 → 삼성전자·SK하이닉스",
                 "facts": [
                     "마이크론 FY26 4분기 실적 발표: 미국 9/30 장 마감 후, 콘퍼런스콜 미국 산악시간 9/30 오후 2시30분 = 한국 10/1 오전 5시30분(글로벌이코노믹·ZDNet 등, 나스닥 실적 캘린더에도 9/30 장 마감 후).",
                     "마이크론이 제시했던 이번 분기 매출 가이던스: 500억 달러(±10억 달러) — 글로벌이코노믹 보도.",
                     "한국 증시 첫 반영: 10/1(목).",
                     "연결 종목(사실 관계): 마이크론은 삼성전자·SK하이닉스와 같은 메모리 반도체 기업이다(같은 업종의 해외 비교 대상).",
                     f"삼성전자 9/23 종가 {sam['close']:,.0f}원(공식 {pct(sam['ratio'])}), SK하이닉스 9/23 종가 {hy['close']:,.0f}원(공식 {pct(hy['ratio'])}).",
                     f"마이크론 주가: 9/25 종가 {mu[1]:,.2f}달러, 연휴 중(9/22→9/25) {pct(mu[2])}.",
                     "실적형 판정: 발표되는 숫자(매출·다음 분기 전망)가 가이던스 500억 달러와 비교 가능하다 — 발표 뒤 검증할 수 있는 일정.",
                     "대신증권(파이낸셜뉴스 인용): PCE와 마이크론 실적은 기대 또는 우려와 현실 간의 간극을 확인하는 것."],
                 "beats": [
                     {"id": "ev", "visual": {"kind": "events", "data": {"title": "마이크론 실적 · 시간표", "items": [
                         {"date": "9/30(수)", "title": "마이크론 FY26 4분기 실적 발표", "detail": "미국 장 마감 후 · 나스닥 실적 캘린더", "tag": "실적형", "tag_color": GREEN},
                         {"date": "10/1(목)", "title": "한국 시간 새벽 5시 30분 콘퍼런스콜", "detail": "미국 산악시간 9/30 오후 2시 30분", "tag": "한국 반영", "tag_color": ACCENT},
                         {"date": "가이던스", "title": "회사가 제시한 이번 분기 매출 500억 달러(±10억)", "detail": "글로벌이코노믹 보도", "tag": "비교 기준", "tag_color": WHITE}]}},
                      "brief": "시간표를 위에서 아래로. 한국 시간 새벽이라 10월 1일 장에 처음 반영된다는 점.", "min": 4, "max": 5},
                     {"id": "sam", "visual": sam_vis, "brief": "삼성전자 차트: 9/23 종가·등락률. 마이크론과 같은 메모리 업종이라는 사실 관계만(주가 연동을 단정하지 말 것).", "min": 3, "max": 4},
                     {"id": "hy", "visual": hy_vis, "brief": "SK하이닉스 차트: 9/23 종가·등락률. 같은 메모리 업종이라는 사실만.", "min": 2, "max": 3},
                     {"id": "v", "visual": {"kind": "stamp", "data": {"mark": "O", "question": "발표 뒤 숫자로 검증되나?", "answer": "실적형 — 매출·전망이 가이던스 500억 달러와 비교된다"}},
                      "brief": "판정 동그라미: 실적형. 무엇과 비교하면 되는지(가이던스) 한 문장, 대신증권 코멘트는 출처 밝혀 한 문장.", "min": 2, "max": 3}]})

    # ── 3. 수출
    secs.append({"id": "export", "header": "② 9월 수출입동향", "badge": ("실적형 · 10/1 11시", GREEN), "chapter": "② 9월 수출 → 반도체주",
                 "facts": [
                     "한국 9월 수출입동향: 10/1(목) 11시, 산업통상부 발표(매월 1일 전월분).",
                     "관세청(9/21 발표, 머니투데이·데일리안 등): 9월 1~20일 수출 714억 달러, 전년 동기 대비 78.3% 증가 — 역대 최대.",
                     "같은 발표: 반도체 수출 341억 달러, 전년 동기 대비 259.4% 증가, 전체 수출 중 반도체 비중 47.8%.",
                     "같은 발표: 수입 484억 달러(26.7% 증가), 무역수지 230억 달러 흑자.",
                     "참고: 8월 수출 982.5억 달러(+68.7%), 반도체 467억 달러(+209%) — 산업통상부 9/1 발표.",
                     "연결: 반도체 수출 숫자는 삼성전자·SK하이닉스 같은 반도체 기업의 업황 지표로 자주 인용된다(일반적 사실).",
                     "실적형 판정: 10/1 발표될 9월 전체 숫자를 1~20일 잠정치와 비교할 수 있다."],
                 "beats": [
                     {"id": "st", "visual": {"kind": "stats", "data": {"title": "9월 1~20일 수출 (관세청 잠정)", "tiles": [
                         {"label": "수출", "value": "714억$", "color": WHITE, "sub": "전년 대비 +78.3%"},
                         {"label": "반도체 수출", "value": "341억$", "color": GREEN, "sub": "전년 대비 +259.4%"},
                         {"label": "반도체 비중", "value": "47.8%", "color": ACCENT, "sub": "전체 수출 중"},
                         {"label": "무역수지", "value": "+230억$", "color": GREEN, "sub": "흑자"}]}},
                      "brief": "타일을 왼쪽부터 숫자 그대로. 출처 관세청 9월 21일 발표.", "min": 4, "max": 5},
                     {"id": "cmp", "visual": {"kind": "bullets", "data": {"title": "10/1 발표 때 비교할 숫자", "numbered": True, "items": [
                         "9월 1~20일 잠정치: 수출 714억 달러, 반도체 341억 달러",
                         "8월 확정치: 수출 982.5억 달러, 반도체 467억 달러",
                         "반도체 비중 47.8%가 월 전체에서도 유지되는지"]}},
                      "brief": "무엇과 비교하면 되는지 한 항목씩. 전망은 하지 말고 비교 기준만.", "min": 4, "max": 5},
                     {"id": "v", "visual": {"kind": "stamp", "data": {"mark": "O", "question": "발표 뒤 숫자로 검증되나?", "answer": "실적형 — 월 전체 수출을 1~20일 잠정치와 비교할 수 있다"}},
                      "brief": "판정 동그라미. 반도체 업황 지표로 자주 인용된다는 연결 한 문장.", "min": 2, "max": 3}]})

    # ── 4. 자사주
    secs.append({"id": "buyback", "header": "③ 삼성전자·SK하이닉스 자사주", "badge": ("수급형", ACCENT), "chapter": "③ 자사주 매입 종료 → 삼성전자·SK하이닉스",
                 "facts": [
                     "한국일보·뉴데일리(9/20~21) 등: 삼성전자는 20거래일간 자사주 3,980만 주를 매입해 전체 5,328만 5,968주의 74.69%, 누적 매입액 10조 3,078억 원.",
                     "같은 보도: SK하이닉스는 22거래일간 1,415만 주를 매입해 전체 2,407만 주의 58.79%, 누적 매입액 24조 3,900억 원.",
                     "같은 보도: 당초 종료 예정은 삼성전자 11월 21일, SK하이닉스 11월 19일 — 이르면 10월 중순 종료될 것으로 보인다는 보도.",
                     "이투데이·파이낸셜투데이: 두 회사 자사주 매입 합계 약 35조 원 규모(34조 7천억 원).",
                     "수급형 판정: 진행률은 DART 자기주식 관련 공시로 확인할 수 있다. 종료 시점은 회사 공시로 확정된다.",
                     "보도들은 매입 종료 뒤 '수급 공백' 가능성을 언급했다(한국일보·뉴데일리 제목) — 이는 보도 내용이며 우리 전망이 아니다."],
                 "beats": [
                     {"id": "st", "visual": {"kind": "stats", "data": {"title": "자사주 매입 진행률 (보도 기준)", "tiles": [
                         {"label": "삼성전자 진행률", "value": "74.69%", "color": ACCENT, "sub": "20거래일 · 3,980만 주"},
                         {"label": "삼성전자 매입액", "value": "10.3조", "color": WHITE, "sub": "10조 3,078억 원"},
                         {"label": "SK하이닉스 진행률", "value": "58.79%", "color": ACCENT, "sub": "22거래일 · 1,415만 주"},
                         {"label": "SK하이닉스 매입액", "value": "24.4조", "color": WHITE, "sub": "24조 3,900억 원"}]}},
                      "brief": "타일을 왼쪽부터 숫자 그대로, 출처(한국일보 등) 한 번. 합계 약 35조 원 규모.", "min": 4, "max": 5},
                     {"id": "sch", "visual": {"kind": "events", "data": {"title": "종료 일정 · 확인 방법", "items": [
                         {"date": "당초", "title": "삼성전자 11/21 · SK하이닉스 11/19 종료 예정", "detail": "매입 결정 공시 기준(보도)", "tag": "예정", "tag_color": GREY},
                         {"date": "전망", "title": "이르면 10월 중순 종료 가능성", "detail": "한국일보·뉴데일리 보도", "tag": "보도", "tag_color": ACCENT},
                         {"date": "확인", "title": "DART 자기주식 취득 관련 공시", "detail": "진행률·종료는 회사 공시로 확정", "tag": "수급형", "tag_color": ACCENT}]}},
                      "brief": "위에서 아래로. '수급 공백' 이야기는 보도 제목이라는 점을 밝혀서 한 문장만, 우리 전망처럼 말하지 말 것.", "min": 4, "max": 5},
                     {"id": "v", "visual": {"kind": "stamp", "data": {"mark": "△", "question": "발표 뒤 숫자로 검증되나?", "answer": "수급형 — 진행률은 공시로 확인, 종료 시점은 아직 공시 전"}},
                      "brief": "판정 세모: 공시로 확인 가능하지만 종료 날짜는 아직 확정 공시가 없다.", "min": 2, "max": 3}]})

    # ── 5. 지표 2개
    secs.append({"id": "macro", "header": "④ 미국 PCE · 고용", "badge": ("지표형", BLUE), "chapter": "④ 미국 PCE·고용 → 금리·환율",
                 "facts": [
                     "미국 8월 개인소득·지출(PCE 물가 포함): 9/30(수) 미국 동부 8시30분, 미 상무부 경제분석국(BEA) 일정. 같은 시각 2분기 GDP 확정치도 발표.",
                     "미국 9월 고용보고서: 10/2(금) 미국 동부 8시30분, 미 노동통계국(BLS) 일정. 한국 시간 밤 발표라 한국 증시 첫 반영은 10/6(화) — 10/5(월)은 개천절 대체휴일로 휴장.",
                     "용어: PCE는 미국 개인소비지출 물가지수로, 연준이 참고하는 물가 지표다.",
                     "용어: 고용보고서는 미국의 일자리 수와 실업률을 담은 월간 통계다.",
                     "지표형 판정: 숫자는 나오지만 종목과 직접 연결되지 않고 금리·환율을 거쳐 영향을 주는 경로다.",
                     "파이낸셜뉴스(9/27): 30일 8월 PCE 물가지수, 2일 9월 고용보고서 발표 예정."],
                 "beats": [
                     {"id": "ev", "visual": {"kind": "events", "data": {"title": "미국 지표 · 공식 일정", "items": [
                         {"date": "9/30(수)", "title": "미국 8월 PCE 물가 · 2분기 GDP 확정치", "detail": "미 동부 08:30 (한국 밤) · BEA → 한국 반영 10/1(목)", "tag": "bea.gov", "tag_color": BLUE},
                         {"date": "10/2(금)", "title": "미국 9월 고용보고서", "detail": "미 동부 08:30 (한국 밤) · BLS → 한국 반영 10/6(화)", "tag": "bls.gov", "tag_color": BLUE},
                         {"date": "10/5(월)", "title": "한국 증시 휴장 (개천절 대체휴일)", "detail": "그래서 고용보고서는 화요일에 처음 반영", "tag": "휴장", "tag_color": RED}]}},
                      "brief": "위에서 아래로. 용어는 한 문장 정의. 고용보고서가 휴장 때문에 화요일에야 반영된다는 점을 짚기.", "min": 5, "max": 6},
                     {"id": "v", "visual": {"kind": "stamp", "data": {"mark": "△", "question": "종목과 직접 연결되나?", "answer": "지표형 — 숫자는 나오지만 금리·환율을 거쳐 간접 영향"}},
                      "brief": "판정 세모: 숫자는 확인되지만 개별 종목과는 금리·환율을 거치는 간접 경로라는 점.", "min": 2, "max": 3}]})

    # ── 6. 다다음 주 미리보기: 누리호 + 휴장
    secs.append({"id": "nuri", "header": "⑤ 누리호 5차 · 10/7", "badge": ("기대감형", RED), "chapter": "⑤ 누리호 5차 → 한화에어로스페이스",
                 "facts": [
                     "누리호 5차 발사: 10/7(수) 낮 12시23분~오후 1시23분, 예비 기간 10/8~10/14 — 8/27 발사관리위원회 결정(뉴스핌·서울경제 등).",
                     "탑재 위성 15기(초소형군집위성 5기 + 큐브위성 10기), 군집위성 순차 투입에 처음 도전(아주경제 등).",
                     "한화에어로스페이스는 누리호 제작을 주관하는 민간 체계종합기업. 5차 발사에서 인력 23명이 발사통제센터 22개 콘솔 중 20개에 참여(네이트뉴스·머니투데이 보도).",
                     f"한화에어로스페이스 9/23 종가 {hwa['close']:,.0f}원(공식 {pct(hwa['ratio'])}).",
                     "그다음 주(10/5~10/9)는 10/5(월) 개천절 대체휴일, 10/9(금) 한글날 휴장으로 거래일이 3일(10/6·7·8).",
                     "기대감형 판정: 발사일이라는 날짜는 있지만 매출·계약 같은 숫자는 없다. 발사 전과 후에 확인할 것이 다르다.",
                     "기타 예정: CME가 엔비디아 GPU 임대료 기반 선물 2종을 10/5 상장 목표로 심사 중(한국경제·SBS Biz 보도) — 날짜는 확정 전.",
                     "삼성전자 3분기 잠정실적 발표일은 회사 공시 전이라 아직 미정."],
                 "beats": [
                     {"id": "ev", "visual": {"kind": "events", "data": {"title": "누리호 5차 발사 · 확인된 사실", "items": [
                         {"date": "10/7(수)", "title": "발사 예정 12:23~13:23", "detail": "예비 10/8~10/14 · 발사관리위원회(8/27)", "tag": "우주항공청", "tag_color": GREY},
                         {"date": "탑재", "title": "위성 15기 · 군집위성 첫 도전", "detail": "초소형군집위성 5기 + 큐브위성 10기", "tag": "사실", "tag_color": WHITE},
                         {"date": "제작", "title": "체계종합기업 한화에어로스페이스", "detail": "발사통제 콘솔 22개 중 20개 참여(보도)", "tag": "연결 근거", "tag_color": ACCENT}]}},
                      "brief": "위에서 아래로 사실만. 한화에어로스페이스가 연결되는 근거(체계종합기업)를 분명히.", "min": 4, "max": 5},
                     {"id": "hwa", "visual": hwa_vis, "brief": "한화에어로스페이스 차트: 9/23 종가·등락률 숫자만. 발사와 주가를 연결 짓지 말 것.", "min": 2, "max": 3},
                     {"id": "v", "visual": {"kind": "stamp", "data": {"mark": "X", "question": "발표 뒤 숫자로 검증되나?", "answer": "기대감형 — 날짜만 있고 매출·계약 숫자는 없다"}},
                      "brief": "판정 엑스(숫자로 검증되는 일정이 아님). 발사 전후로 확인할 것이 다르다는 점 한 문장. 그다음 주는 휴장 두 번으로 거래일 3일, CME 선물·삼성전자 잠정실적은 날짜 미확정이라는 점을 한 문장씩.", "min": 4, "max": 5}]})

    # ── 7. 판정 예시 + 요약 등급표
    secs.append({"id": "grade", "header": "다음 주 등급표", "badge": ("실적형 2 · 지표형 2", GREEN), "chapter": "등급표 · 판정 기준 예시",
                 "facts": [
                     "등급표: 마이크론 실적 O(실적형), 9월 수출 O(실적형), 자사주 △(수급형), PCE·고용 △(지표형), 미중 합의 세부 △(정책형), 누리호 X(기대감형).",
                     "판정 기준 예시(지난주 실제 사례): 포스코퓨처엠은 9/22 DART '단일판매ㆍ공급계약체결' 공시 — 계약상대 에스케이온, 계약금액 1,074,219,374,798원(약 1조 742억 원), 최근매출액 대비 36.6%, 계약기간 2027-01-01~2029-12-31. 공시 당일 공식 등락률 +4.49%.",
                     "이 예시가 '숫자가 공시로 나온 재료'의 모습이다 — 금액·상대방·기간이 문서로 확인된다.",
                     "상따도감 판정법 3단계: 공시(DART 7일치) → 거래 규모(20일 평균 대비) → 재료 기사(수주·계약·실적·증자·최대주주변경)."],
                 "beats": [
                     {"id": "tbl", "visual": {"kind": "table", "data": {"title": "다음 주 일정 등급표", "cols": ["일정", "유형", "숫자로 검증?"],
                                                                         "xs": [50, 900, 1400], "rows": [
                         ["마이크론 FY26 4분기 실적", "실적형", "O"], ["한국 9월 수출입동향", "실적형", "O"],
                         ["삼성전자·SK하이닉스 자사주 종료", "수급형", "△"], ["미국 PCE · 고용보고서", "지표형", "△"],
                         ["미중 합의 세부 공개", "정책형", "△"], ["누리호 5차 발사", "기대감형", "X"]],
                         "colors": [[WHITE, GREEN, GREEN], [WHITE, GREEN, GREEN], [WHITE, ACCENT, ACCENT], [WHITE, BLUE, ACCENT],
                                    [WHITE, WHITE, ACCENT], [WHITE, RED, RED]], "hl": None}},
                      "brief": "표를 위에서 아래로 한 줄씩 유형과 판정. 좋고 나쁨이 아니라 '숫자로 검증되는가'의 분류라는 점.", "min": 6, "max": 8},
                     {"id": "ex", "visual": {"kind": "contract", "data": {"title": "판정 기준 예시 · 포스코퓨처엠 (DART 9/22)", "rows": [
                         ("공시", "단일판매ㆍ공급계약체결", False), ("계약금액", "약 1조 742억 원", True),
                         ("최근매출액 대비", "36.6%", True), ("계약상대 · 기간", "에스케이온 · 2027-01-01 ~ 2029-12-31", False)],
                         "note": "금액·상대방·기간이 문서로 확인되는 재료 — 공시 당일 공식 등락률 +4.49%"}},
                      "brief": "지난주 실제 사례로 '숫자가 문서로 나온 재료'가 어떤 모습인지. 금액은 '약 1조 742억 원'으로. 숫자 그대로.", "min": 4, "max": 5}]})

    # ── 8. 월요일에 확인할 3가지
    secs.append({"id": "monday", "header": "월요일 아침에 확인할 3가지", "badge": ("9/28 재개장", ACCENT), "chapter": "월요일 아침 확인 3가지",
                 "facts": [
                     f"1) 코스피 9/23 종가 {k23['close']:,.2f} — 재개장 첫날 시가가 이 숫자와 얼마나 떨어져 출발하는지.",
                     f"2) 연휴 동안 미국 반도체: 필라델피아 반도체지수 {pct(sox[2])}, 마이크론 {pct(mu[2])}(9/22→9/25 종가) — 반도체 대형주 시가와 비교.",
                     "3) 28일 공개될 미중 합의 세부 내용 — 관세 인하 품목에 한국 수출 품목이 들어 있는지.",
                     "이 세 가지는 매매 신호가 아니라 확인 목록이다.",
                     "평일에는 Shorts로 상한가·급등주 판정, 토요일에는 한 주 정리를 올린다."],
                 "beats": [
                     {"id": "list", "visual": {"kind": "bullets", "data": {"title": "월요일(9/28) 아침 확인 목록", "items": [
                         f"코스피 9/23 종가 {k23['close']:,.0f} 대비 시가 출발",
                         f"美 반도체지수 {pct(sox[2])} · 마이크론 {pct(mu[2])} (연휴 중) vs 반도체 대형주 시가",
                         "미중 합의 세부 공개 — 관세 인하 품목 확인"]}},
                      "brief": "세 가지를 한 항목씩, 기준 숫자를 붙여서. 매매 신호가 아니라 확인 목록이라고 분명히.", "min": 5, "max": 6}]})
    secs.append({"id": "close", "header": "", "badge": None, "chapter": "", "facts": ["마지막 고정 멘트: '투자 조언이 아니라 공시 기반 정리입니다.'"],
                 "beats": [{"id": "cl", "visual": {"kind": "closing", "data": {"line1": "투자 조언 아님, 공시 기반 정리", "line2": "상따도감"}},
                            "brief": "다음 주에도 일정마다 숫자로 판정한다는 한 문장 + 마지막 문장은 반드시 '투자 조언이 아니라 공시 기반 정리입니다.'",
                            "min": 2, "max": 3}]})
    for s in secs:      # 11~12분 분량 — 판정 도장·엔딩을 뺀 비트는 문장 수를 1.3배로
        for b in s["beats"]:
            if b["id"] not in ("v", "cl"):
                b["min"], b["max"] = round(b["min"] * 1.3), round(b["max"] * 1.35)
    ctx = {"k23": k23, "mu": mu, "sox": sox, "ndq": ndq}
    return secs, ctx


def thumb(path):
    from PIL import Image, ImageDraw
    Wd, Hd = 1280, 720
    im = Image.new("RGB", (Wd, Hd), R.BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, Wd, 12), fill=ACCENT)
    R._t(d, (Wd / 2, 130), "추석 끝, 다음 주 증시", 92, WHITE, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 330), "일정 7개 중 4개", 170, ACCENT, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 510), "숫자로 확인된다", 80, WHITE, anchor="mm", path=R.F_BRAND)
    R._t(d, (Wd / 2, 630), "마이크론 · 9월 수출 · 자사주 · 누리호", 44, GREY, anchor="mm", path=R.F_BRAND)
    im.save(path)


def description(meta, ctx):
    return "\n".join([
        "추석 끝 재개장, 다음 주 증시 일정 7개를 '숫자로 확인되는가'로 판정했습니다. 마이크론 실적·9월 수출·자사주 매입·미국 지표·누리호까지.",
        "투자 조언 아님, 공시 기반 정리입니다.", "", "📌 챕터", *meta["chapters"], "",
        "📅 출처: 나스닥 실적 캘린더, 미 경제분석국(BEA), 미 노동통계국(BLS), 관세청·산업통상부, DART, 한국거래소",
        "📰 보도: 파이낸셜뉴스, 글로벌이코노믹, 한국일보, 뉴데일리, 이투데이, 재경일보, 서울신문, 서울경제, 뉴스핌, 아주경제, 머니투데이",
        "해외 지수·주가는 네이버 해외증시 종가 기준, 연휴 중 등락률은 9/22→9/25 종가로 계산했습니다.",
        "특정 종목의 매수·매도를 권유하지 않으며 투자 판단의 책임은 본인에게 있습니다.", "", "#주식 #코스피 #다음주증시"])


def main(send=True):
    secs, ctx = build()
    job = E.Job(WORK, OUT_MP4, kind="일요일 다음 주 증시 대비", length="11~12분")
    meta = job.build(secs)
    th = os.path.splitext(OUT_MP4)[0] + "_thumb.png"
    thumb(th)
    titles = ["추석 끝 다음주 증시, 일정 7개 중 숫자로 확인되는 건 4개 | 마이크론·9월 수출",
              "다음주 증시 대비 | 마이크론 실적·삼전닉스 자사주·누리호, 숫자로 판정했다",
              "삼전닉스 자사주 74% 소진, 다음주 증시 일정 7개 판정 | 추석 후 재개장"]
    pkg = {"kind": "preview", "mp4": OUT_MP4, "thumb": th, "titles": titles,
           "description": description(meta, ctx), "total_sec": meta["total_sec"], "chapters": meta["chapters"]}
    json.dump(pkg, open(os.path.splitext(OUT_MP4)[0] + ".publish.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"완성 {meta['total_sec']:.0f}초")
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
    main(send="--send" in sys.argv)
