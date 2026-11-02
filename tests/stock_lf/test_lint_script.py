# -*- coding: utf-8 -*-
"""lint_script: 금지어·채널 소개로 시작·과한 길이·요청(댓글/구독) 2개 이상이면 예외."""
import pytest

import stock_lf_week_auto as A


def L(*texts):
    return [{"who": "owl", "face": "base", "text": t} for t in texts]


OK = L("이번 주 가장 먼저 볼 날짜는 수요일입니다.", "코스피는 지난주 2.1% 올랐습니다.", "궁금한 종목은 댓글로 알려 주세요.")


def test_ok_script_passes():
    A.lint_script(OK)


def test_no_ask_is_allowed():
    A.lint_script(OK[:2])


def test_channel_intro_first():
    with pytest.raises(RuntimeError, match="채널 소개"):
        A.lint_script(L("상따도감입니다. 이번 주 일정입니다.") + OK)


def test_channel_name_later_is_fine():
    A.lint_script(OK[:1] + L("상따도감 이번 주 일정표입니다."))


@pytest.mark.parametrize("word", ["사세요", "목표가", "손절", "세력", "폭등", "떡상", "무조건", "100%", "충격", "오릅니다", "내릴 것"])
def test_banned_words(word):
    with pytest.raises(RuntimeError, match="금지어"):
        A.lint_script(OK[:1] + L(f"이 종목은 {word} 이야기가 나옵니다."))


def test_too_long_line():
    with pytest.raises(RuntimeError, match="너무 김"):
        A.lint_script(L("가" * 96))
    A.lint_script(L("가" * 95))


def test_two_asks():
    with pytest.raises(RuntimeError, match="요청이 2개"):
        A.lint_script(OK + L("구독과 좋아요도 부탁드립니다."))


def test_multiple_problems_reported_together():
    with pytest.raises(RuntimeError) as e:
        A.lint_script(L("상따도감 떡상 종목", "댓글", "구독"))
    msg = str(e.value)
    assert "채널 소개" in msg and "금지어" in msg and "요청이 2개" in msg
