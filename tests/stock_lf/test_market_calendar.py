# -*- coding: utf-8 -*-
"""market_calendar: 거래일·옵션 만기·events_between(연도 경계·연휴·미등록 연도 경고)."""
import datetime

import pytest

import market_calendar as MC

D = datetime.date


@pytest.mark.parametrize("d, want", [
    (D(2026, 11, 2), True),     # 월
    (D(2026, 10, 31), False),   # 토
    (D(2026, 11, 1), False),    # 일
    (D(2026, 9, 24), False), (D(2026, 9, 25), False),   # 추석
    (D(2026, 9, 28), True),     # 대체공휴일 아님(설·추석은 일요일 겹침만)
    (D(2026, 10, 9), False),    # 한글날
    (D(2026, 12, 31), False),   # 연말 휴장
    (D(2026, 2, 16), False), (D(2026, 2, 18), False), (D(2026, 2, 19), True),
])
def test_is_krx_trading_day(d, want):
    assert MC.is_krx_trading_day(d) is want


def test_prev_and_range():
    assert MC.prev_trading_day(D(2026, 9, 28)) == D(2026, 9, 23)
    assert MC.prev_trading_day(D(2027, 1, 4)) == D(2026, 12, 30)
    assert MC.trading_days(D(2026, 9, 21), D(2026, 9, 27)) == [D(2026, 9, 21), D(2026, 9, 22), D(2026, 9, 23)]


@pytest.mark.parametrize("y, m, want", [
    (2026, 11, D(2026, 11, 12)),
    (2026, 10, D(2026, 10, 8)),   # 1일이 목요일 → 둘째 목요일 8일
    (2026, 12, D(2026, 12, 10)),
    (2026, 1, D(2026, 1, 8)),
])
def test_option_expiry(y, m, want):
    assert MC.option_expiry(y, m) == want
    assert want.weekday() == 3


def test_option_expiry_moves_back_on_holiday(monkeypatch):
    monkeypatch.setattr(MC, "KRX_HOLIDAYS", MC.KRX_HOLIDAYS | {D(2026, 11, 12)})
    assert MC.option_expiry(2026, 11) == D(2026, 11, 11)


def titles(ev):
    return [(e["date"], e["title"]) for e in ev]


def test_events_week_of_chuseok():
    ev = titles(MC.events_between(D(2026, 9, 21), D(2026, 9, 27)))
    assert (D(2026, 9, 24), "한국 증시 휴장") in ev and (D(2026, 9, 25), "한국 증시 휴장") in ev
    assert all(t != "⚠ 달력 미등록 연도" for _, t in ev)


def test_events_sorted_and_in_range():
    ev = MC.events_between(D(2026, 11, 1), D(2026, 11, 30))
    ds = [e["date"] for e in ev]
    assert ds == sorted(ds) and all(D(2026, 11, 1) <= x <= D(2026, 11, 30) for x in ds)
    t = titles(ev)
    assert (D(2026, 11, 10), "미국 소비자물가(CPI) 10월분") in t
    assert (D(2026, 11, 12), "코스피200 옵션 만기일") in t
    assert (D(2026, 11, 26), "한국은행 금통위 기준금리 결정") in t
    assert (D(2026, 11, 26), "미국 증시 휴장") in t
    assert (D(2026, 11, 2), "한국 10월 수출입동향") not in t     # 1일이 일요일 → 넣지 않는다


def test_export_data_on_first_trading_day_of_month():
    t = titles(MC.events_between(D(2026, 12, 1), D(2026, 12, 1)))
    assert (D(2026, 12, 1), "한국 11월 수출입동향") in t


def test_year_boundary_warns_for_unregistered_year():
    ev = MC.events_between(D(2026, 12, 28), D(2027, 1, 8))
    t = titles(ev)
    assert (D(2026, 12, 28), "⚠ 달력 미등록 연도") in t
    assert (D(2026, 12, 31), "한국 증시 휴장") in t
    assert (D(2027, 1, 14), "코스피200 옵션 만기일") not in t and (D(2027, 1, 7), "미국 증시 휴장") not in t
    # 1월 수출입동향은 '12월'분이어야 한다(1월이면 전월=12월)
    assert all(not tt.startswith("한국 0월") for _, tt in t)


def test_unregistered_year_fixed_holidays():
    # 회귀: 2027 표가 없어 2027-01-01(신정)을 거래일로 봤다
    assert MC.is_krx_trading_day(D(2027, 1, 1)) is False
    assert MC.is_krx_trading_day(D(2027, 3, 1)) is False
    assert MC.is_krx_trading_day(D(2027, 1, 4)) is True
    assert MC.option_expiry(2027, 1) == D(2027, 1, 14)


def test_fully_unregistered_year_has_only_rule_based_and_warning():
    ev = MC.events_between(D(2028, 3, 6), D(2028, 3, 10))
    kinds = {e["kind"] for e in ev}
    assert "warn" in kinds and "macro" not in kinds


def test_fomc_result_date_included_only_on_result_day():
    t = titles(MC.events_between(D(2026, 12, 7), D(2026, 12, 11)))
    assert t.count((D(2026, 12, 9), "미국 FOMC 금리 결정")) == 1
    assert (D(2026, 12, 8), "미국 FOMC 금리 결정") not in t
