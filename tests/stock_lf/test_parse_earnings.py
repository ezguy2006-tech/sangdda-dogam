# -*- coding: utf-8 -*-
"""parse_earnings: 영업(잠정)실적 공시 표(단위 백만원) → 분기 매출·영업이익.
열 순서: 당기 / 전기 / 전기대비% / (누계 칸) / 전년동기 / 전년동기대비% / (누계 칸). 합성 fixture."""
import pytest

import stock_lf_week_auto as A

HEAD = "연결재무제표 기준 영업(잠정)실적(공정공시) ※ 동 정보는 잠정치로서 (단위 : 백만원, %) 당기실적 2026-07-01 ~ 2026-09-30 "
REV = "매출액 당해실적 31,597,447 33,037,055 -4.4 - 28,686,037 10.1 - 누계실적 90,000,000 - - - 80,000,000 12.5 - "
OP = "영업이익 당해실적 2,433,618 2,467,000 -1.4 - 1,830,000 33.0 - 누계실적 7,000,000 - - - 5,000,000 40.0 - "
TAIL = "법인세비용차감전계속사업이익 당해실적 2,600,000 2,500,000 4.0 - 2,000,000 30.0 - 당기순이익 당해실적 2,000,000 - - - - - -"


def test_profit_table():
    r = A.parse_earnings(HEAD + REV + OP + TAIL)
    assert r["q"] == "3분기"
    assert r["rev"] == {"cur": 31_597_447_000_000, "qoq": -4.4, "yoy": 10.1}
    assert r["op"] == {"cur": 2_433_618_000_000, "qoq": -1.4, "yoy": 33.0}
    assert A.won(r["rev"]["cur"]) == "31조 5,974억 원"


def test_mismatch_between_disclosed_and_computed_rate_returns_none():
    assert A.parse_earnings(HEAD + REV.replace("10.1", "15.1") + OP) is None
    assert A.parse_earnings(HEAD + REV + OP.replace("-1.4", "3.0")) is None


def test_loss_table_with_text_rates():
    # 회귀: 증감률 칸이 '적자전환'·'적자지속' 같은 글자면 정규식이 안 맞아 실적 전체가 None 이었다
    op = "영업이익 당해실적 -123,456 52,300 적자전환 - -98,000 적자지속 - "
    r = A.parse_earnings(HEAD + REV + op + TAIL)
    assert r is not None
    assert r["op"] == {"cur": -123_456_000_000, "qoq": None, "yoy": None}
    assert A.won(r["op"]["cur"]) == "-1,235억 원"


def test_turnaround_from_loss_numeric_rate_is_dropped():
    # 전년동기가 적자인데 숫자 증감률이 오면 검증할 수 없다 → 말하지 않는다(None), 나머지는 유지
    op = "영업이익 당해실적 50,000 -20,000 흑자전환 - -10,000 600.0 - "
    r = A.parse_earnings(HEAD + REV + op)
    assert r["op"] == {"cur": 50_000_000_000, "qoq": None, "yoy": None}


def test_loss_label_with_suffix():
    op = "영업이익(손실) 당해실적 -5,000 -4,000 적자확대 - -3,000 적자확대 - "
    assert A.parse_earnings(HEAD + REV + op)["op"]["cur"] == -5_000_000_000


def test_dash_previous_period():
    rev = "매출액 당해실적 1,000,000 - - - 800,000 25.0 - "
    r = A.parse_earnings(HEAD + rev + OP.replace("2,467,000 -1.4", "- -"))
    assert r["rev"] == {"cur": 1_000_000_000_000, "qoq": None, "yoy": 25.0}
    assert r["op"]["qoq"] is None


@pytest.mark.parametrize("doc", [
    REV + OP,                                                        # 단위 없음
    HEAD.replace("백만원", "억원") + REV + OP,                       # 다른 단위
    HEAD + OP,                                                       # 매출 행 없음
    HEAD.replace("당기실적 2026-07-01 ~ 2026-09-30 ", "") + REV + OP,  # 분기 모름
    "",
])
def test_unreadable_returns_none(doc):
    assert A.parse_earnings(doc) is None


@pytest.mark.parametrize("period, q", [("2026-01-01 ~ 2026-03-31", "1분기"), ("2026-04-01 ~ 2026-06-30", "2분기"),
                                       ("2025-10-01 ~ 2025-12-31", "4분기")])
def test_quarter_label(period, q):
    assert A.parse_earnings(HEAD.replace("2026-07-01 ~ 2026-09-30", period) + REV + OP)["q"] == q


def test_unit_without_space():
    assert A.parse_earnings(HEAD.replace("단위 : 백만원", "단위:백만원") + REV + OP) is not None
