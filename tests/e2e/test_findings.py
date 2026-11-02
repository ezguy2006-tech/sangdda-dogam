# -*- coding: utf-8 -*-
"""FINDINGS.md 재현 테스트 — 다른 세션 담당 파일의 문제라 여기서 고치지 않고 xfail 로 남긴다.
고쳐지면 XPASS(strict) 로 실패하니 그때 xfail 을 지우면 된다."""
import pytest

import stock_lf_daily as DL
import stock_lf_week_auto as A
import synth


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(A, "google_news", lambda *a, **k: [])
    monkeypatch.setattr(A, "day_earnings", lambda code, d: None)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="F-1 보합(0.00%) 종목을 '내렸다'고 말함 — stock_lf_daily.py build_script")
def test_flat_mover_is_not_called_down():
    X = synth.daily_X(0)
    X["movers"][1]["rate"] = 0.0
    text = "\n".join(x["text"] for x in DL.build_script(X)[0])
    assert "0.00% 내려" not in text and "0.0% 내렸네요" not in text


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="F-2 코스피 보합(0.00%)을 '올랐다'·'상승'으로 말함 — stock_lf_daily.py build_script·make_titles")
def test_flat_kospi_is_not_called_up():
    X = synth.daily_X(0)
    d, c, _ = X["kospi"][-1]
    X["kospi"][-1] = (d, c, 0.0)
    text = "\n".join(x["text"] for x in DL.build_script(X)[0]) + "\n".join(DL.make_titles(X, DL.thumb_words(X)))
    assert "0.00% 올랐습니다" not in text and "0.00% 상승" not in text


@pytest.mark.xfail(strict=True, raises=RuntimeError, reason="F-3 뉴스 제목에 '구독'이 들어가면 요청 1개로 세어 대본 검사가 실패 — stock_lf_week_auto.py lint_script")
def test_news_title_with_subscription_word_is_not_an_ask():
    lines = [{"text": "한국경제는 '구독경제 기업 실적 개선'이라고 보도했습니다."}, {"text": "궁금한 종목은 댓글로 알려 주세요."}]
    A.lint_script(lines)
