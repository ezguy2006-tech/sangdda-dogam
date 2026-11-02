# -*- coding: utf-8 -*-
"""골든 테스트: 개선 전 구현(reference_render.py) 대비 샘플 시각 12개에서 최대 픽셀 차 ≤ 2/255."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "bench"))
import render_bench as RB  # noqa: E402
import reference_render as REF  # noqa: E402
import stock_lf_case as C  # noqa: E402

TOL = 2


def _times(durs):
    starts = [sum(durs[:i]) for i in range(len(durs))]
    total = sum(durs)
    # 장면 전환 직후(카드·말풍선 등장 애니메이션), 애니메이션이 끝난 뒤, 메모가 쌓이는 순간, 사건 글로우, 마지막 프레임
    picks = [0.0, 0.05, starts[3] + 0.1, starts[3] + 1.5, starts[7] + 0.5, starts[8] + 0.45, starts[9] + 0.9,
             starts[10] + 0.3, starts[12] + 0.12, starts[14] + 1.0, starts[16] + 0.2, total - 1 / 30]
    return picks


def _shots(mod, times):
    scenes, lines, durs = RB.make_input(mod)
    return mod.render(scenes, lines, durs, None, "2026.11.09 ~ 11.13", only_times=times)


@pytest.fixture(scope="module")
def pair():
    _, _, durs = RB.make_input(REF)
    times = _times(durs)
    assert len(times) == 12
    return times, _shots(REF, times), _shots(C, times)


def test_golden_12_times(pair):
    times, ref, new = pair
    worst = []
    for t, a, b in zip(times, ref, new):
        assert a.size == b.size and a.mode == b.mode
        diff = int(np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16)).max())
        worst.append((round(t, 2), diff))
    print("\n시각별 최대 픽셀 차:", worst)
    assert max(d for _, d in worst) <= TOL, worst


def test_golden_repeat_calls_identical(pair):
    """캐시가 붙은 뒤 두 번째 호출도 같은 그림(캐시 오염 없음)."""
    times, _, new = pair
    again = _shots(C, times)
    for a, b in zip(new, again):
        assert a.tobytes() == b.tobytes()


def test_render_signature_and_return(tmp_path, monkeypatch):
    """공개 시그니처·반환값 (events, total) 유지. ffmpeg 는 가짜 프로세스로 대체."""
    import inspect

    assert list(inspect.signature(C.render).parameters) == ["scenes", "lines", "durs", "out_path", "period", "head", "only_times"]

    class FakeProc:
        def __init__(self, *a, **k):
            self.n = 0
            self.stdin = self

        def write(self, b):
            self.n += 1

        def close(self):
            pass

        def wait(self):
            return 0

    monkeypatch.setattr(C.subprocess, "Popen", FakeProc)
    scenes, lines, durs = RB.make_input(C)
    durs = [0.2] * len(durs)
    ev, total = C.render(scenes, lines, durs, str(tmp_path / "x.mp4"), "p")
    ev2, total2 = REF.render(*RB.make_input(REF)[:2], durs, str(tmp_path / "y.mp4"), "p")   # 같은 subprocess 모듈이라 이미 가짜
    assert (ev, total) == (ev2, total2)


EXPORTED = ["W", "H", "FPS", "STAGE", "MEMO", "BUB", "POSX", "FEET", "UP", "DOWN", "YEL", "WHITE", "INK", "PANEL", "LINE", "F",
            "GREEN", "PINK", "BLUE", "ORANGE", "KIND_COL", "render", "memo", "bubble", "card_title", "card_tally", "card_chart",
            "card_disc", "card_stamp", "card_index", "card_calendar", "card_ipo", "card_timeline", "card_news"]


def test_public_names_kept():
    for n in EXPORTED:
        assert hasattr(C, n), n
