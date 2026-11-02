# -*- coding: utf-8 -*-
"""stock_lf_case.render 벤치마크 — 합성 입력(대사 20줄 · 장면 6종 + 사건 메모).

  python bench/render_bench.py                  # 현재 stock_lf_case, 샘플 프레임으로 프레임당 시간
  python bench/render_bench.py --ref            # 개선 전 사본(tests/render/reference_render.py)
  python bench/render_bench.py --profile        # cProfile 상위 함수
  python bench/render_bench.py --full out.mp4   # 실제 ffmpeg 인코딩까지(전체 프레임)

네트워크·API 키 없이 돈다(tests/render/render_stubs.py 가 외부 모듈을 가짜로 넣는다).
"""
import argparse
import cProfile
import math
import importlib
import os
import pstats
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tests", "render"))
sys.path.insert(0, ROOT)

import render_stubs  # noqa: E402

render_stubs.install()


def chart_rows(n=20, start=50_000):
    rows, c = [], start
    for i in range(n):
        o = c
        c = int(c * (1.12 if i == 12 else 1.004 - 0.008 * (i % 3 == 0)))
        rows.append([f"202610{i + 1:02d}", o, max(o, c) * 1.01, min(o, c) * 0.99, c, 1000])
    return rows


def make_input(C):
    """(scenes, lines, durs) — 장면 6종: title / index / calendar / chart(draw·event·after) / disc / timeline·news·ipo."""
    rows = chart_rows()
    k_rows = [("2026-10-29", 4000.0, 0.5), ("2026-10-30", 4010.0, 0.25), ("2026-11-02", 4030.0, 0.5),
              ("2026-11-03", 3940.0, -2.23), ("2026-11-04", 4050.0, 2.79), ("2026-11-05", 4060.0, 0.25), ("2026-11-06", 4070.0, 0.25)]
    cal = [("월", "11/9", [("macro", "미국 10월 소비자물가 (한국 시간 밤)")]), ("화", "11/10", [("pay", "가나바이오 신주 납입일"), ("ipo", "청약 시작 마바로봇")]),
           ("수", "11/11", [("us", "AMD·엔비디아 실적 (미국 장 마감 후)")]), ("목", "11/12", [("macro", "코스피200 옵션 만기일"), ("ir", "SK하이닉스 IR 16:00")]),
           ("금", "11/13", [("pay", "다라전자 신주 상장")])]
    mem1, mem2 = [], []

    def S(key, section, stage, mem=None):
        return {"key": key, "section": section, "stage": stage, "memo": mem}

    sc_title = S("title", None, lambda t: C.card_title("2026.11.09 ~ 11.13", ["CPI", "엔비디아 실적", "가나바이오 납입일", "SK하이닉스", "공모주 2곳"], t, head="이번 주 일정표", sub="11월 9일 ~ 13일"))
    sc_idx = S("idx", "지난주 시장", lambda t: C.card_index(k_rows, t, "코스피 종가 · 10월 29일~6일", 1))
    sc_cal = S("cal", "이번 주 일정", lambda t: C.card_calendar(cal, None, t))
    sc_cal2 = S("cal", "이번 주 일정", lambda t: C.card_calendar(cal, 1, t))
    sc_draw = S("s0_draw", "① SK하이닉스", lambda t: C.card_chart(rows, 0, t, "draw", tag=False, label="SK하이닉스 일봉 · 최근 20거래일"), mem1)
    sc_ev = S("s0_ev", "① SK하이닉스", lambda t: C.card_chart(rows, 12, t, "event", tag=("+12.00%", C.UP), label="SK하이닉스 일봉 · 최근 20거래일"), mem1)
    sc_af = S("s0_af", "① SK하이닉스", lambda t: C.card_chart(rows, 12, t, "after", tag=False, label="SK하이닉스 일봉 · 최근 20거래일"), mem1)
    sc_disc = S("s0_ir", "① SK하이닉스", lambda t: C.card_disc(["11월 4일(수) 영업(잠정)실적 공시", "11월 12일(목) 기업설명회(IR) 개최 16:00"], {"11월 12일(목) 기업설명회(IR) 개최 16:00"}, t, title="SK하이닉스 공시 일정", hot_tag="이번 주"), mem1)
    sc_news = S("s0_news", "① SK하이닉스", lambda t: C.card_news("이번 주 관련 보도", [("연합뉴스", "하이닉스 HBM 공급 확대"), ("한국경제", "반도체 실적 시즌 개막")], t), mem1)
    nodes = [("10/2(금)", "발행 일정 정정 공시", C.WHITE), ("11/10(화)", "납입일", C.ORANGE), ("11/27(금)", "신주 상장예정일", C.GREEN)]
    sc_tl = S("s1_tl", "② 가나바이오", lambda t: C.card_timeline("가나바이오 제3자배정 유상증자", "125억 원", "신주 2,500,000주 · 발행가 5,000원", nodes, t), mem2)
    ipo_rows = [("마바로봇", "11/10~11/11", "12,000", True, "OO증권"), ("사아소재", "11/12~11/13", "9,000~11,000", False, "OO증권")]
    sc_ipo = S("ipo", "공모주 청약", lambda t: C.card_ipo(ipo_rows, t))

    spec = [
        ("owl", "inspect", "이번 주 월요일부터 금요일까지, 시장이 지켜볼 일정이 9개 있습니다.", sc_title),
        ("owl", "base", "미국 소비자물가부터 공모주 청약 2곳까지, 한 번에 정리합니다.", sc_title),
        ("ant", "excited", "저는 이번 주에 뭐가 오르는지가 제일 궁금해요!", sc_title),
        ("owl", "inspect", "먼저 지난주입니다. 코스피는 11월 6일 4,070.00으로 마감했습니다.", sc_idx),
        ("owl", "base", "수요일 2.79% 올라 4,050.00으로 마감했습니다.", sc_idx),
        ("owl", "inspect", "이번 주 일정을 요일별로 한 장에 담았습니다.", sc_cal),
        ("owl", "base", "화요일엔 가나바이오 신주 납입일이 있습니다.", sc_cal2),
        ("owl", "inspect", "첫 번째 종목은 SK하이닉스입니다. 지난주 차트부터 보겠습니다.", sc_draw),
        ("ant", "shock", "수요일에 이렇게 크게 올랐어요!", sc_ev),
        ("owl", "base", "11월 4일 12.00% 올라 마감했습니다. 같은 날 영업 잠정실적을 공시했습니다.", sc_ev),
        ("owl", "inspect", "그 뒤 마지막 거래일 마감은 그날보다 높았습니다.", sc_af),
        ("ant", "curious", "이번 주엔 뭐가 걸려 있어요?", sc_disc),
        ("owl", "inspect", "11월 12일 목요일에 기업설명회가 열린다고 공시했습니다.", sc_disc),
        ("owl", "inspect", "연합뉴스는 '하이닉스 HBM 공급 확대'라고 보도했습니다.", sc_news),
        ("owl", "inspect", "10월 2일 가나바이오가 제3자배정 유상증자를 정정 공시했습니다. 규모는 125억 원입니다.", sc_tl),
        ("owl", "base", "납입일은 11월 10일입니다. 발행가는 5,000원입니다.", sc_tl),
        ("owl", "inspect", "다음은 공모주입니다. 이번 주 청약을 시작하는 곳은 2곳입니다.", sc_ipo),
        ("ant", "curious", "공모가는 얼마예요?", sc_ipo),
        ("owl", "inspect", "확정된 곳은 마바로봇 12,000원입니다.", sc_ipo),
        ("owl", "stamp", "공모가와 상장 예정일은 청약 전에 증권신고서에서 직접 확인하세요.", sc_ipo),
    ]
    lines, scenes = [], []
    for who, face, text, sc in spec:
        k = len(lines)
        lines.append({"who": who, "face": face, "text": text, "show": "x"})
        scenes.append(sc)
        if sc["memo"] is mem1 and k in (7, 9, 12):
            mem1.append({7: ("종목", "SK하이닉스", C.WHITE), 9: ("11/4 등락률", "+12.00%", C.UP), 12: ("기업설명회", "11/12(목)", C.YEL)}[k] + (k,))
        if sc["memo"] is mem2 and k in (14, 15):
            mem2.append({14: ("유상증자 규모", "125억 원", C.WHITE), 15: ("납입일", "11/10(화)", C.ORANGE)}[k] + (k,))
    durs = [0.6 + 0.075 * len(x["text"]) for x in lines]
    return scenes, lines, durs


def sample_times(durs, every=6):
    total = sum(durs)
    return [i / 30 for i in range(0, int(total * 30), every)]


def load(ref=False):
    name = "reference_render" if ref else "stock_lf_case"
    return importlib.import_module(name)


def bench(C, every=6):
    scenes, lines, durs = make_input(C)
    ts = sample_times(durs, every)
    C.render(scenes, lines, durs, None, "2026.11.09 ~ 11.13", only_times=ts[:3])      # 워밍업(폰트·캐릭터 캐시)
    scenes, lines, durs = make_input(C)
    t0 = time.perf_counter()
    shots = C.render(scenes, lines, durs, None, "2026.11.09 ~ 11.13", only_times=ts)
    for s in shots:
        s.tobytes()
    dt = time.perf_counter() - t0
    return dt / len(ts), len(ts), sum(durs)


class NullFFmpeg:
    """ffmpeg 대신 프레임 바이트만 받아 버린다(인코딩 시간 제외, 렌더 경로는 실제와 같음)."""
    def __init__(self, *a, **k):
        self.stdin, self.frames = self, 0

    def write(self, b):
        self.frames += 1

    def close(self):
        pass

    def wait(self):
        return 0


def bench_pipe(C):
    """실제 영상 경로(render → ffmpeg stdin)로 전체 프레임을 돌린다. ffmpeg 는 NullFFmpeg."""
    import subprocess
    real = subprocess.Popen
    subprocess.Popen = NullFFmpeg
    try:
        scenes, lines, durs = make_input(C)
        t0 = time.perf_counter()
        _, total = C.render(scenes, lines, durs, "null.mp4", "2026.11.09 ~ 11.13")
        dt = time.perf_counter() - t0
    finally:
        subprocess.Popen = real
    n = int(math.ceil(total * 30))
    return dt / n, n, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", action="store_true")
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--every", type=int, default=6, help="몇 프레임마다 샘플할지(1=전 프레임)")
    ap.add_argument("--full", metavar="OUT_MP4")
    ap.add_argument("--pipe", action="store_true", help="전 프레임을 실제 영상 경로로(ffmpeg 대신 버림)")
    a = ap.parse_args()
    C = load(a.ref)
    if a.full:
        scenes, lines, durs = make_input(C)
        t0 = time.perf_counter()
        _, total = C.render(scenes, lines, durs, a.full, "2026.11.09 ~ 11.13")
        dt = time.perf_counter() - t0
        print(f"{C.__name__}: 전체 렌더 {dt:.1f}s · 영상 {total:.1f}s · 프레임당 {dt / (total * 30) * 1000:.1f}ms")
        return
    if a.pipe:
        per, n, total = bench_pipe(C)
        print(f"{C.__name__}: [전 프레임·영상 경로] 프레임당 {per * 1000:.1f}ms ({n}프레임, 영상 {total:.1f}s → 렌더 {per * n:.0f}s)")
        return
    if a.profile:
        pr = cProfile.Profile()
        pr.enable()
        per, n, total = bench(C, a.every)
        pr.disable()
        pstats.Stats(pr).sort_stats("tottime").print_stats(12)
    else:
        per, n, total = bench(C, a.every)
    print(f"{C.__name__}: 프레임당 {per * 1000:.1f}ms (샘플 {n}프레임, 영상 {total:.1f}s → 30fps 전체 추정 {per * total * 30:.0f}s)")


if __name__ == "__main__":
    main()
