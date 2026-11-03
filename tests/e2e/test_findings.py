# -*- coding: utf-8 -*-
"""FINDINGS.md 회귀 테스트 — F-1~F-3 은 cloud/fix-findings 에서 수정됨(처음엔 xfail 재현 테스트였다)."""
import pytest

import stock_lf_daily as DL
import stock_lf_week_auto as A
import synth


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(A, "google_news", lambda *a, **k: [])
    monkeypatch.setattr(A, "day_earnings", lambda code, d: None)


# 회귀(F-1 보합(0.00%) 종목을 '내렸다'고 말함 — stock_lf_daily.py build_script) — 수정됨
def test_flat_mover_is_not_called_down():
    X = synth.daily_X(0)
    X["movers"][1]["rate"] = 0.0
    text = "\n".join(x["text"] for x in DL.build_script(X)[0])
    assert "0.00% 내려" not in text and "0.0% 내렸네요" not in text
    assert "오늘은 보합이네요." in text and "보합인 " in text


# 회귀(F-2 코스피 보합(0.00%)을 '올랐다'·'상승'으로 말함 — stock_lf_daily.py build_script·make_titles) — 수정됨
def test_flat_kospi_is_not_called_up():
    X = synth.daily_X(0)
    d, c, _ = X["kospi"][-1]
    X["kospi"][-1] = (d, c, 0.0)
    text = "\n".join(x["text"] for x in DL.build_script(X)[0]) + "\n".join(DL.make_titles(X, DL.thumb_words(X)))
    assert "0.00% 올랐습니다" not in text and "0.00% 상승" not in text
    assert "오늘 코스피가 보합으로 마감했습니다." in text


# 회귀(F-3 뉴스 제목에 '구독'이 들어가면 요청 1개로 세어 대본 검사가 실패 — stock_lf_week_auto.py lint_script) — 수정됨
def test_news_title_with_subscription_word_is_not_an_ask():
    lines = [{"text": "한국경제는 '구독경제 기업 실적 개선'이라고 보도했습니다."}, {"text": "궁금한 종목은 댓글로 알려 주세요."}]
    A.lint_script(lines)
