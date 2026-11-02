# -*- coding: utf-8 -*-
"""「주간 사건파일」 시험본(약 1분 30초) — 10/26~10/30 실데이터, 대본은 검증된 사실로 손으로 씀.
업로드하지 않는다. 텔레그램으로만 보낸다."""
import json
import os
import sys

import requests

import stock_dialog as D
import stock_lf_case as C
import stock_video as sv

OUT = os.path.join(sv.WORK, "lf_case")
os.makedirs(OUT, exist_ok=True)
PERIOD = "2026.10.26 ~ 10.30"

# 차트: 네이버 일별 시세(최근 20거래일). 등락률은 같은 API의 공식 fluctuationsRatio를 쓴다.
r = requests.get("https://m.stock.naver.com/api/stock/000660/price?pageSize=20&page=1",
                 headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()
num = lambda v: float(str(v).replace(",", ""))  # noqa: E731
rows = [[x["localTradedAt"].replace("-", ""), num(x["openPrice"]), num(x["highPrice"]), num(x["lowPrice"]),
         num(x["closePrice"]), 0] for x in reversed(r)]
ratio = {x["localTradedAt"]: float(x["fluctuationsRatio"]) for x in r}
EV = [i for i, x in enumerate(rows) if x[0] == "20261028"][0]
PCT = ratio["2026-10-28"]
A1, A2 = ratio["2026-10-29"], ratio["2026-10-30"]

DISC = ["[기재정정]기업설명회(IR)개최", "자기주식취득결정", "현금·현물배당 주주명부폐쇄(기준일)", "현금·현물배당결정",
        "연결 영업(잠정)실적(공정공시)", "수시공시의무관련사항(공정공시)"]
HOT = {"연결 영업(잠정)실적(공정공시)"}
NAMES7 = ["빅웨이브로보틱스", "아이씨에이치", "멜콘", "빛과전자", "SK하이닉스", "상지건설", "기아"]
TALLY = {"O": 2, "△": 5, "X": 0}

L = lambda who, face, text: {"who": who, "face": face, "text": text, "show": "x"}  # noqa: E731
lines = [
    L("owl", "base", "상따도감 주간 사건파일. 10월 마지막 주, 사건 일곱 건을 다시 엽니다."),
    L("ant", "excited", "일곱 건이나요? 상한가만 다섯 번 나온 주였잖아요!"),
    L("owl", "inspect", "성적표부터 봅니다. 동그라미 2건, 세모 5건, 엑스는 0건입니다."),
    L("ant", "curious", "세모가 다섯이면, 대부분은 그날 공시로 설명이 안 됐다는 거죠?"),
    L("owl", "base", "맞습니다. 오늘은 그중 가장 큰 사건 하나를 깊게 봅니다."),
    L("owl", "inspect", "10월 28일, 반도체 대형주 SK하이닉스입니다."),
    L("ant", "shock", f"이 빨간 봉 좀 보세요! 하루에 {PCT:.2f}% 올랐어요!"),
    L("owl", "base", "종가 기준 상승률이고, 거래대금은 5조 원을 넘었습니다."),
    L("owl", "inspect", "그날 나온 DART 공시는 모두 6건입니다."),
    L("ant", "curious", "이 중에 진짜 사업 얘기는 뭐예요?"),
    L("owl", "inspect", "영업 잠정실적 공시입니다. 자기주식 취득과 현금배당 결정도 같은 날 나왔습니다."),
    L("owl", "stamp", "판정, 동그라미! 급등 시점과 실적 공시 시점이 겹칩니다."),
    L("ant", "sad", "어? 그날 쇼츠에서는 세모라고 했잖아요."),
    L("owl", "doubt", "판정 코드가 괄호 들어간 공시 제목을 놓쳤습니다. 이 자리에서 정정합니다."),
    L("ant", "curious", "그럼 그 뒤엔 어떻게 됐어요?"),
    L("owl", "inspect", f"다음 날은 {A1:.2f}% 상승, 그다음 날은 {abs(A2):.2f}% 하락으로 마감했습니다."),
    L("owl", "base", "공시는 시점이 겹친다는 것까지만 말해 줍니다. 다음 주가는 말해 주지 않습니다."),
    L("ant", "excited", "여러분이 뽑은 이번 주 사건은 뭐였나요? 댓글로 알려주세요!"),
]

SEC = "① SK하이닉스"
MEMO = [("종목", "SK하이닉스", C.WHITE, 5), ("10/28 등락률", f"{PCT:+.2f}%", C.UP, 6),
        ("거래대금", "5조 원 이상", C.YEL, 7), ("당일 공시", "6건", C.WHITE, 8),
        ("핵심 공시", "영업(잠정)실적", C.UP, 10)]
S_title = {"key": "title", "section": None, "stage": lambda t: C.card_title(PERIOD, NAMES7, t)}
S_tally = {"key": "tally", "section": "성적표", "stage": lambda t: C.card_tally(TALLY, t)}
S_draw = {"key": "chart_draw", "section": SEC, "memo": MEMO, "stage": lambda t: C.card_chart(rows, EV, t, "draw", PCT)}
S_ev = {"key": "chart_ev", "section": SEC, "memo": MEMO, "stage": lambda t: C.card_chart(rows, EV, t, "event", PCT)}
S_disc = {"key": "disc", "section": SEC, "memo": MEMO, "stage": lambda t: C.card_disc(DISC, HOT, t)}
S_stamp = {"key": "stamp", "section": SEC, "memo": MEMO, "stage": lambda t: C.card_stamp("O", "실적 공시와 시점이 겹침", t)}
S_after = {"key": "chart_after", "section": SEC, "memo": MEMO, "stage": lambda t: C.card_chart(rows, EV, t, "after", PCT)}
scenes = [S_title, S_title, S_tally, S_tally, S_tally, S_draw, S_ev, S_ev, S_disc, S_disc, S_disc,
          S_stamp, S_stamp, S_stamp, S_after, S_after, S_after, S_after]
assert len(scenes) == len(lines)

if __name__ == "__main__":
    segs, durs = D.synth_lines(lines)
    print("TTS 엔진:", "openai(폴백)" if D._tc.get("dead") else D.TTS_ENGINE, "총", round(sum(durs), 1), "초")
    vid = os.path.join(OUT, "pilot_video.mp4")
    ev, total = C.render(scenes, lines, durs, vid, PERIOD)
    out = os.path.join(OUT, "pilot_SKhynix.mp4")
    D.mux(vid, segs, ev, total, out)
    json.dump({"lines": lines, "durs": durs}, open(os.path.join(OUT, "pilot.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(out)
    if "--send" in sys.argv:
        print(sv.tg_send_video(out, "🧪 [시험본·업로드 안 함] 상따도감 주간 사건파일 16:9 파일럿 (SK하이닉스 1건)"))
