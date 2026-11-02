# -*- coding: utf-8 -*-
"""stock_lf_daily: next_trading_day / make_titles / make_chapters (합성 입력, 네트워크 없음)."""
import datetime

import pytest

import stock_lf_daily as DL

D = datetime.date


@pytest.mark.parametrize("d, want", [
    (D(2026, 11, 2), D(2026, 11, 3)),
    (D(2026, 11, 6), D(2026, 11, 9)),       # 금 → 월
    (D(2026, 9, 23), D(2026, 9, 28)),       # 추석 연휴 건너뜀
    (D(2026, 10, 8), D(2026, 10, 12)),      # 한글날(금)
    (D(2026, 12, 30), D(2027, 1, 4)),       # 회귀: 2027 표가 없어 1/1(신정)을 다음 거래일로 봤다
])
def test_next_trading_day(d, want):
    assert DL.next_trading_day(d) == want


def X_(**kw):
    X = {"d": D(2026, 11, 2), "kospi": [("2026-10-30", 4010.0, 0.25), ("2026-11-02", 3950.5, -1.49)],
         "movers": [{"name": "가나바이오", "rate": 29.9, "disc": (None, ("유상증자 결정을 공시했습니다", "유상증자 결정")), "news": []},
                    {"name": "SK하이닉스", "rate": 5.2, "disc": (None, None), "news": []},
                    {"name": "다라전자", "rate": -8.4, "disc": (None, ("공급계약을 공시했습니다", "공급계약")), "news": []}],
         "items": [1, 2, 3, 4, 5], "upper_n": 3}
    X.update(kw)
    return X


def test_make_titles():
    X = X_()
    thumb = DL.thumb_words(X)
    assert thumb == ["가나바이오", "+29.9%"]
    ts = DL.make_titles(X, thumb)
    assert 1 <= len(ts) <= 3
    for t in ts:
        assert len(t) <= 60
        assert t.startswith("11/2 장마감｜") or t.startswith("11/2 증시 마감｜")
        assert not any(w in t for w in thumb)
        assert not DL.A.BANNED.search(t)
    assert any("코스피 1.49% 하락" in t for t in ts)


def test_make_titles_fallback():
    X = X_(movers=[{"name": "코스피", "rate": 1.0, "disc": (None, None), "news": []}], items=[], upper_n=0)
    assert DL.make_titles(X, ["코스피", "11/2"]) == ["11/2 장마감 사건파일"]


def test_make_chapters():
    X = {"secs": [(None, 0), ("오늘 시장", 3), ("① 가나바이오", 6), ("내일 일정", 9), ("한 줄 정리", 11)]}
    durs = [5] * 12
    assert DL.make_chapters(X, durs) == ["0:00 오늘 한눈에", "0:15 오늘 코스피·코스닥", "0:30 ① 가나바이오 차트와 공시", "0:45 내일 체크할 일정"]


def test_make_chapters_short_first_merges():
    X = {"secs": [(None, 0), ("오늘 시장", 1), ("① 가나바이오", 4), ("내일 일정", 7)]}
    assert DL.make_chapters(X, [4] + [6] * 9)[0:2] == ["0:00 오늘 한눈에", "0:22 ① 가나바이오 차트와 공시"]
