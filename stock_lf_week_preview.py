# -*- coding: utf-8 -*-
"""「상따도감 이번 주 일정표」 일요일 16:9 롱폼 (2026-11-01 시험 제작).

사용자 요청: 일요일엔 "다음 주 주목할 종목" — 지난주 차트 흐름, 이번 주 왜 주목해야 하는지, 어떤 뉴스가 있는지,
실적발표·공모주 일정까지 여러 종목을 5분 이하로.
원칙(채널 규칙): 오를지/내릴지 예측·매수매도·목표가 없음. '일정이 걸린 종목'과 공시·기사(언론사 표기)만 말한다.

숫자 출처 규칙 (2026-11-01 실측으로 확인):
  - 네이버 시세 API 종가는 넥스트레이드 시간외까지 합친 통합 가격이라 기사·거래소 정규장 숫자와 다르다
    (하이닉스 10/28: 기사 +10.89%·148만7천원 vs API +12.45%·150만8천원). 차트는 '모양'만 쓰고,
    화면·대사에 나오는 % 와 종가는 기사·공시로 교차 확인한 값만 쓴다. 코스피 지수는 fetch_index(공식) 값이다.
  - company_events() 의 날짜는 공시 본문에서 처음 나온 날짜를 집은 것이라 틀릴 수 있다(네이버 유상증자 '11/3'은
    실제 납입일 11/6). 영상에 쓰는 기업 일정은 공시 원문으로 직접 확인한 것만 FACTS 에 넣는다.
"""
import datetime
import os
import re
import sys
import warnings

import requests

import stock_video as sv
import stock_ticker as T
import stock_longform as LF
import stock_dialog as D
import stock_lf_case as C

warnings.filterwarnings("ignore")
OUT = os.path.join(sv.WORK, "lf_case")
os.makedirs(OUT, exist_ok=True)
PERIOD = "2026.11.02 ~ 11.06"
HEAD = "상따도감 이번 주 일정표"
MON, FRI = datetime.date(2026, 11, 2), datetime.date(2026, 11, 6)
EXPECT_IPO = ["바로팜", "동원파츠", "넥스아이", "영광와이케이엠씨", "옵토닉스", "에이엘로봇"]


# ── 데이터 ──────────────────────────────────────────────
def kospi_rows():
    rows = LF.fetch_index("KOSPI", 7)
    return [(r["date"], float(r["close"]), float(r["ratio"])) for r in rows]


def chart(code):
    rows = T.fetch_price_history(code, 21)
    return [[str(r[0])] + [float(v) for v in r[1:6]] for r in rows]


def idx_of(rows, ymd):
    return [i for i, r in enumerate(rows) if r[0] == ymd][0]


def ipo_week():
    """38커뮤니케이션 공모주 청약일정(http). 이번 주에 청약이 시작하는 곳."""
    r = requests.get("http://www.38.co.kr/html/fund/index.htm?o=k", headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.encoding = "euc-kr"
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S):
        c = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x).replace("&nbsp;", " ")).strip()
             for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
        m = len(c) >= 6 and re.match(r"(20\d\d)\.(\d\d)\.(\d\d)~(\d\d)\.(\d\d)", c[1])
        if not m:
            continue
        st = datetime.date(int(m[1]), int(m[2]), int(m[3]))
        if not (MON <= st <= FRI):
            continue
        fixed = c[2].replace(",", "").isdigit()
        price = f"{int(c[2].replace(',', '')):,}" if fixed else c[3]
        name = re.sub(r"\s*\(.*?\)", "", c[0])
        out.append((st, name, f"{int(m[2])}/{int(m[3])}~{int(m[4])}/{int(m[5])}", price, fixed, c[5].split(",")[0]))
    out.sort(key=lambda x: (x[0], EXPECT_IPO.index(x[1]) if x[1] in EXPECT_IPO else 99))
    return [(n, d_, pr, fx, br) for _, n, d_, pr, fx, br in out]


# ── 공시·기사로 직접 확인한 사실 (2026-11-01) ───────────────
NEWS_SEMI = [("시사저널e", "호실적에도 주가 흔들···미국 중간선거·AI 투자 변수"),
             ("이데일리", "AI 우려에 다시 흔들린 증시…미국 중간선거에 쏠리는 눈[주간증시전망]")]
NEWS_KIA = [("조선일보", "기아, 3분기 매출 역대 최대에도 영업익 기대 이하…주가 11%대 급락"),
            ("한국경제", "기아, 3분기 최대 매출에도 영업이익 '쇼크'")]
NEWS_NAVER = [("조선일보", "엔비디아, 네이버 3대 주주 된다...10억 달러 투자"),
              ("서울파이낸스", "엔비디아, 네이버 3대 주주된다···10억 달러 유상증자")]
CAL = [
    ("월", "11/2", [("us", "애플·팔란티어 실적 (미국 장 마감 후)"), ("ir", "POSCO홀딩스 IR 15:00"),
                   ("ipo", "청약 시작 바로팜·동원파츠")]),
    ("화", "11/3", [("macro", "미국 중간선거"), ("us", "AMD 실적 (미국 장 마감 후)"), ("ir", "LG에너지솔루션 IR 10:00"),
                   ("ipo", "청약 시작 넥스아이")]),
    ("수", "11/4", [("us", "ARM·퀄컴 실적 (미국 장 마감 후)"), ("ir", "기아 IR"), ("ipo", "청약 시작 영광와이케이엠씨")]),
    ("목", "11/5", [("ir", "카카오 IR 09:00"), ("ir", "LG화학 IR 14:00"), ("ipo", "청약 시작 옵토닉스")]),
    ("금", "11/6", [("macro", "미국 10월 고용보고서 (한국 시간 밤)"), ("pay", "네이버 신주 납입일"), ("ipo", "청약 시작 에이엘로봇")]),
]


def build():
    kos = kospi_rows()
    assert kos[-1][0] == "2026-10-30" and kos[1][0] == "2026-10-23", kos
    wk = (kos[-1][1] / kos[1][1] - 1) * 100
    assert f"{wk:.2f}" == "3.25", wk                       # 대사의 3.25% 와 일치해야 한다
    assert [x[1] for x in kos if x[0] == "2026-10-28"] == [6012.44], kos
    ipo = ipo_week()
    assert [r[0] for r in ipo] == EXPECT_IPO, [r[0] for r in ipo]   # 대사의 청약 종목이 표와 어긋나면 멈춘다
    rh, rk, rn = chart("000660"), chart("000270"), chart("035420")
    eh, ek, en = idx_of(rh, "20261028"), idx_of(rk, "20261030"), idx_of(rn, "20261030")

    lines, scenes = [], []

    def add(who, face, text, sc, mem=None, item=None):
        k = len(lines)
        lines.append({"who": who, "face": face, "text": text, "show": "x"})
        scenes.append(sc)
        if mem is not None and item:
            mem.append((*item, k))

    def S(key, section, stage, mem=None):
        return {"key": key, "section": section, "stage": stage, "memo": mem}

    # ── 0. 도입 ──
    chips = ["애플·팔란티어", "AMD·ARM·퀄컴", "미국 중간선거", "고용보고서", "SK하이닉스", "기아", "네이버", "공모주 6곳"]
    sc = S("title", None, lambda t: C.card_title(PERIOD, chips, t, head="이번 주 일정표", sub="11월 2일 ~ 6일"))
    add("owl", "base", "상따도감 이번 주 일정표입니다. 11월 첫째 주, 시장이 지켜볼 일정을 모았습니다.", sc)
    add("ant", "excited", "저는 이번 주에 뭐가 오르는지가 제일 궁금해요!", sc)
    add("owl", "smug", "오를지 내릴지는 아무도 모릅니다. 대신 일정은 확실하게 알 수 있죠.", sc)
    add("ant", "curious", "일정이요?", sc)
    add("owl", "base", "미국 빅테크 실적, 중간선거, 고용보고서, 공모주 청약까지. 이번 주에 이미 정해진 일정입니다.", sc)

    # ── 1. 지난주 시장 ──
    sc = S("idx", "지난주 시장", lambda t: C.card_index(kos, t, "코스피 종가 · 10월 22일~30일"))
    add("owl", "inspect", "먼저 지난주입니다. 코스피는 10월 30일 5,730.74로 마감했습니다.", sc)
    add("ant", "shock", "수요일엔 6천 선을 넘었잖아요!", sc)
    add("owl", "base", "맞습니다. 28일 수요일 6.63% 올라 6,012.44로 마감했고, 언론은 매수 사이드카 발동을 전했습니다.", sc)
    add("owl", "inspect", "하지만 금요일에 3.48% 내렸습니다. 한 주 전체로는 전주 금요일보다 3.25% 높게 마감했습니다.", sc)
    add("ant", "sad", "올랐다가 내렸다가, 롤러코스터네요.", sc)
    add("owl", "base", "이데일리는 지난 한 주를 AI 우려에 다시 흔들린 증시라고 정리했습니다.", sc)

    # ── 2. 이번 주 캘린더 ──
    cal_days = ["이번 주 일정표"]

    def cal(focus):
        return lambda t, f=focus: C.card_calendar(CAL, f, t)
    add("owl", "inspect", "이번 주 일정을 요일별로 한 장에 담았습니다.", S("cal", "이번 주 일정", cal(None)))
    add("owl", "base", "월요일엔 애플과 팔란티어가 미국 장 마감 후 실적을 발표하고, POSCO홀딩스 설명회가 오후 3시에 열립니다.",
        S("cal", "이번 주 일정", cal(0)))
    add("owl", "point" if False else "inspect", "화요일은 미국 중간선거날입니다. AMD 실적 발표와 LG에너지솔루션 설명회도 있습니다.",
        S("cal", "이번 주 일정", cal(1)))
    add("ant", "shock", "하루에 큰 게 다 몰렸네요!", S("cal", "이번 주 일정", cal(1)))
    add("owl", "base", "수요일엔 ARM과 퀄컴이 실적을 내놓고, 기아가 기업설명회를 엽니다.", S("cal", "이번 주 일정", cal(2)))
    add("owl", "base", "목요일은 카카오와 LG화학 설명회가 있습니다.", S("cal", "이번 주 일정", cal(3)))
    add("owl", "inspect", "금요일엔 미국 10월 고용보고서가 한국 시간 밤에 나오고, 네이버 신주 납입일이 겹칩니다.",
        S("cal", "이번 주 일정", cal(4)))
    add("ant", "curious", "공모주도 매일 하나씩 시작하네요?", S("cal", "이번 주 일정", cal(None)))

    # ── 3. 주목 ① SK하이닉스 ──
    m1 = []
    sec = "① SK하이닉스"
    add("owl", "inspect", "첫 번째 종목은 SK하이닉스입니다. 지난주 차트부터 보겠습니다.",
        S("h_draw", sec, lambda t: C.card_chart(rh, eh, t, "draw", tag=False, label="SK하이닉스 일봉 · 최근 20거래일"), m1),
        m1, ("종목", "SK하이닉스", C.WHITE))
    sc = S("h_ev", sec, lambda t: C.card_chart(rh, eh, t, "event", tag=("+10.89%", C.UP), label="SK하이닉스 일봉 · 최근 20거래일"), m1)
    add("ant", "shock", "수요일에 이렇게 크게 올랐어요!", sc)
    add("owl", "base", "10월 28일 10.89% 올라 148만 7천 원에 마감했습니다. 같은 날 영업 잠정실적을 공시했습니다.", sc,
        m1, ("10/28 등락률", "+10.89%", C.UP))
    sc = S("h_af", sec, lambda t: C.card_chart(rh, eh, t, "after", tag=False, label="SK하이닉스 일봉 · 최근 20거래일"), m1)
    add("owl", "inspect", "그 뒤 금요일에는 내리면서 한 주를 마쳤습니다.", sc, m1, ("같은 날 공시", "영업(잠정)실적", C.YEL))
    add("ant", "curious", "그럼 이번 주엔 왜 주목해요?", sc)
    sc = S("h_ev2", sec, lambda t: C.card_disc(["11월 3일(화) AMD 실적 · 미국 장 마감 후",
                                               "11월 4일(수) ARM 실적 · 미국 장 마감 후",
                                               "11월 4일(수) 퀄컴 실적 · 미국 장 마감 후"], set(), t,
                                              title="이번 주 반도체 기업 실적 일정", hot_tag=""), m1)
    add("owl", "base", "같은 반도체 업종인 AMD가 화요일, ARM과 퀄컴이 수요일 실적을 발표합니다.", sc,
        m1, ("이번 주 일정", "AMD 11/3 · ARM·퀄컴 11/4", C.YEL))
    sc = S("h_news", sec, lambda t: C.card_news("이번 주 관련 보도", NEWS_SEMI, t), m1)
    add("owl", "inspect", "시사저널e는 호실적에도 주가가 흔들린 배경으로 미국 중간선거와 AI 투자를 변수로 짚었습니다.", sc)
    add("ant", "excited", "그럼 오르는 거예요?", sc)
    add("owl", "smug", "그건 저도 모릅니다. 확인할 수 있는 건 일정뿐입니다. 발표 뒤 주가는 사건파일에서 그대로 확인하겠습니다.", sc)

    # ── 4. 주목 ② 기아 ──
    m2 = []
    sec = "② 기아"
    add("owl", "base", "두 번째는 기아입니다. 금요일 차트가 눈에 띕니다.",
        S("k_draw", sec, lambda t: C.card_chart(rk, ek, t, "draw", tag=False, label="기아 일봉 · 최근 20거래일"), m2),
        m2, ("종목", "기아", C.WHITE))
    sc = S("k_ev", sec, lambda t: C.card_chart(rk, ek, t, "event", tag=("-11.73%", C.DOWN), label="기아 일봉 · 최근 20거래일"), m2)
    add("ant", "shock", "으악, 금요일에 확 떨어졌어요!", sc)
    add("owl", "inspect", "10월 30일 11.73% 하락했습니다. 3분기 잠정실적을 공시한 날입니다.", sc,
        m2, ("10/30 등락률", "-11.73%", C.DOWN))
    sc = S("k_news", sec, lambda t: C.card_news("실적 발표 날 보도", NEWS_KIA, t), m2)
    add("owl", "base", "조선일보는 분기 매출은 역대 최대였지만 영업이익은 기대에 못 미쳤다고 보도했습니다.", sc,
        m2, ("같은 날 공시", "3분기 잠정실적", C.YEL))
    sc = S("k_ir", sec, lambda t: C.card_disc(["10월 30일(금) 3분기 잠정실적 공시", "11월 4일(수) 기업설명회(IR) 개최"],
                                             {"11월 4일(수) 기업설명회(IR) 개최"}, t, title="기아 공시 일정", hot_tag="이번 주"), m2)
    add("ant", "curious", "이번 주엔 뭐가 있어요?", sc)
    add("owl", "inspect", "수요일 11월 4일에 기업설명회가 열린다고 공시했습니다.", sc, m2, ("이번 주 일정", "11/4(수) 기업설명회", C.YEL))

    # ── 5. 주목 ③ 네이버 ──
    m3 = []
    sec = "③ 네이버"
    sc = S("n_tl", sec, lambda t: C.card_timeline(
        "네이버 제3자배정 유상증자", "1조 4,809억 원", "신주 7,241,564주 · 발행가 204,500원",
        [("10/30(금)", "발행 일정 정정 공시", C.WHITE), ("11/6(금)", "납입일 확정", C.ORANGE),
         ("11/27(금)", "신주 상장예정일 (11/20에서 변경)", C.GREEN)], t), m3)
    add("owl", "base", "세 번째는 네이버입니다. 이번 주 금요일이 정해진 날입니다.", sc, m3, ("종목", "네이버", C.WHITE))
    add("owl", "inspect", "10월 30일 네이버가 제3자배정 유상증자 일정을 정정 공시했습니다. 규모는 1조 4,809억 원입니다.", sc,
        m3, ("유상증자 규모", "1조 4,809억 원", C.WHITE))
    add("owl", "base", "발행가는 20만 4,500원이고, 납입일은 11월 6일로 확정됐습니다.", sc, m3, ("납입일", "11/6(금)", C.ORANGE))
    add("ant", "curious", "누가 돈을 내는 거예요?", sc)
    sc = S("n_news", sec, lambda t: C.card_news("유상증자 관련 보도", NEWS_NAVER, t), m3)
    add("owl", "inspect", "조선일보와 서울파이낸스는 엔비디아가 10억 달러를 투자한다고 보도했습니다.", sc)
    sc = S("n_ch", sec, lambda t: C.card_chart(rn, en, t, "event", tag=("10/30 공시", C.YEL), label="네이버 일봉 · 최근 20거래일"), m3)
    add("owl", "base", "차트의 노란 표시가 공시가 나온 날입니다. 신주 상장예정일은 11월 27일입니다.", sc,
        m3, ("신주 상장예정", "11/27(금)", C.GREEN))

    # ── 6. 공모주 ──
    ipo_rows = [(n, d_, pr, fx, br) for n, d_, pr, fx, br in ipo]
    sc = S("ipo", "공모주 청약", lambda t: C.card_ipo(ipo_rows, t))
    add("owl", "inspect", "다음은 공모주입니다. 이번 주 청약을 시작하는 곳은 여섯 곳입니다.", sc)
    add("owl", "base", "월요일 바로팜과 동원파츠, 화요일 넥스아이, 수요일 영광와이케이엠씨, 목요일 옵토닉스, 금요일 에이엘로봇입니다.", sc)
    add("ant", "curious", "공모가는 얼마예요?", sc)
    add("owl", "inspect", "확정된 곳은 바로팜 1만 6,400원, 동원파츠 2만 6,500원, 넥스아이 8,000원, 옵토닉스 1만 2,000원입니다.", sc)
    add("owl", "base", "영광와이케이엠씨와 에이엘로봇은 아직 희망 공모가 범위만 나와 있습니다.", sc)
    add("ant", "point", "청약 전에 꼭 확인할 게 있죠?", sc)
    add("owl", "stamp", "공모가와 상장 예정일은 청약 전에 증권신고서에서 직접 확인하세요.", sc)

    # ── 7. 마무리 ──
    sc = S("end", "이번 주 체크", lambda t: C.card_disc(
        ["11월 3일(화) 미국 중간선거 · AMD 실적", "11월 4일(수) ARM·퀄컴 실적 · 기아 설명회",
         "11월 6일(금) 미국 고용보고서 · 네이버 납입일"], set(), t, title="이번 주 꼭 체크할 날", hot_tag=""))
    add("owl", "base", "정리합니다. 화요일 중간선거, 수요일 ARM·퀄컴 실적, 금요일 고용보고서와 네이버 납입일을 체크하세요.", sc)
    add("ant", "excited", "달력에 다 적어 놨어요!", sc)
    add("owl", "smug", "이 영상은 종목 추천이 아닙니다. 일정과 공시, 언론 보도를 정리한 것입니다.", sc)
    add("ant", "excited", "여러분이 이번 주 가장 기다리는 일정은 뭐예요? 댓글로 알려 주세요!", sc)
    add("owl", "base", "다음 사건파일은 내일 저녁 7시에 돌아옵니다.", sc)
    return lines, scenes


def stills(path_prefix):
    from PIL import Image
    lines, scenes = build()
    durs = [3.0] * len(lines)
    starts = [3.0 * i for i in range(len(lines))]
    pick, seen = [], set()
    for i, sc in enumerate(scenes):
        if sc["key"] not in seen or sc["key"] == "cal":
            pick.append(i)
            seen.add(sc["key"])
    times = [starts[i] + 2.6 for i in pick]
    shots = C.render(scenes, lines, durs, None, PERIOD, HEAD, only_times=times)
    paths = []
    for n in range(0, len(shots), 6):
        sheet = Image.new("RGB", (1920, 1620), (0, 0, 0))
        for j, im in enumerate(shots[n:n + 6]):
            sheet.paste(im.resize((960, 540)), ((j % 2) * 960, (j // 2) * 540))
        pth = f"{path_prefix}_{n // 6}.jpg"
        sheet.save(pth, quality=88)
        paths.append(pth)
    print("lines", len(lines), "chars", sum(len(x["text"]) for x in lines), "picks", pick)
    return paths


if __name__ == "__main__":
    if "--stills" in sys.argv:
        print("\n".join(stills(os.path.join(OUT, "wk_sheet"))))
    elif "--final" in sys.argv:
        import json
        lines, scenes = build()
        segs, durs = D.synth_lines(lines)
        print("TTS 엔진:", "openai(폴백)" if D._tc.get("dead") else D.TTS_ENGINE, "총", round(sum(durs), 1), "초")
        json.dump({"lines": lines, "durs": durs}, open(os.path.join(OUT, "wk.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        vid = os.path.join(OUT, "wk_video.mp4")
        ev, total = C.render(scenes, lines, durs, vid, PERIOD, HEAD)
        out = os.path.join(OUT, "wk_preview_1102.mp4")
        D.mux(vid, segs, ev, total, out)
        print(out)
        if "--send" in sys.argv:
            print(sv.tg_send_video(out, "🧪 [시험본·업로드 안 함] 상따도감 이번 주 일정표 16:9 (11/2~11/6)"))
