# -*- coding: utf-8 -*-
"""다른 모듈이 stock_ticker·stock_video 에서 가져다 쓰는 이름 전수 목록(grep 으로 생성, 2026-11-02).
이름이 사라지거나 바뀌면 운영 중인 stock_lf_daily·stock_lf_week_auto 등이 깨진다 → 존재를 고정한다."""
import pytest

import stock_ticker as T
import stock_video as sv
import core_stubs

USED = {
    "stock_ticker": {
        "DART_API": ['stock_weekly.py'],
        "MAJOR_TICKERS": ['stock_lf_daily.py', 'stock_lf_week_auto.py', 'stock_preview.py'],
        "UPPER_LIMIT_RATE": ['stock_dialog.py'],
        "VERDICT_LEDGER": ['stock_weekly.py'],
        "_fetch_snapshot": ['stock_lf_daily.py'],
        "_fmt_disc_short": ['stock_dialog.py'],
        "_load_corp_map": ['stock_weekly.py'],
        "classify_news": ['stock_weekly.py'],
        "fetch_price_history": ['stock_dialog.py', 'stock_lf_week_auto.py', 'stock_lf_week_preview.py'],
        "fetch_stock_news": ['weekly_1010.py'],
        "fetch_upper_limit_stocks": ['stock_lf_daily.py'],
        "glossary_for": ['stock_weekly.py'],
        "judge_facts": ['stock_dialog.py'],
        "next_case_no": ['stock_dialog.py'],
        "publish_time": ['stock_lf_daily.py'],
        "verdict_label": ['stock_dialog.py'],
    },
    "stock_video": {
        "ACCENT": ['stock_fx.py'],
        "CARD_BOTTOM": ['stock_fx.py'],
        "CHANNEL": ['stock_lf_daily.py', 'stock_lf_publish.py', 'stock_weekly.py'],
        "FONT_BOLD": ['stock_dialog.py', 'stock_fx.py', 'stock_lf_render.py'],
        "OUT": ['stock_dialog.py', 'stock_lf_build.py', 'stock_lf_daily.py', 'stock_lf_week_auto.py', 'stock_longform.py', 'stock_preview.py', 'stock_preview_0927.py', 'stock_weekly.py', 'weekly_1010.py'],
        "W": ['stock_fx.py'],
        "WORK": ['stock_dialog.py', 'stock_fx.py', 'stock_lf_case_pilot.py', 'stock_lf_daily.py', 'stock_lf_publish.py', 'stock_lf_week_auto.py', 'stock_lf_week_preview.py', 'stock_longform.py', 'tts_budget.py'],
        "add_to_playlist": ['stock_lf_daily.py', 'stock_lf_publish.py'],
        "build_title": ['stock_weekly.py'],
        "esc": ['stock_lf_daily.py', 'stock_lf_publish.py', 'stock_lf_week_auto.py', 'stock_preview.py', 'stock_weekly.py'],
        "log": ['lf_engine.py', 'stock_dialog.py', 'stock_lf_build.py', 'stock_lf_daily.py', 'stock_lf_publish.py', 'stock_lf_week_auto.py', 'stock_longform.py', 'stock_preview.py', 'stock_preview_0927.py', 'stock_preview_fmt.py', 'stock_weekly.py', 'tts_budget.py', 'weekly_1010.py'],
        "send": ['stock_lf_daily.py', 'stock_lf_publish.py', 'stock_lf_week_auto.py', 'stock_preview.py', 'stock_weekly.py'],
        "set_privacy": ['stock_lf_daily.py'],
        "tg": ['stock_lf_daily.py', 'stock_lf_publish.py'],
        "tg_send_photo": ['stock_lf_daily.py', 'stock_lf_publish.py'],
        "tg_send_video": ['stock_lf_case_pilot.py', 'stock_lf_daily.py', 'stock_lf_publish.py', 'stock_lf_week_preview.py'],
    },
}


@pytest.mark.parametrize("mod, name", [(m, n) for m, ns in USED.items() for n in ns])
def test_name_exists(mod, name):
    M = {"stock_ticker": T, "stock_video": sv}[mod]
    if not core_stubs.is_real(M):
        pytest.skip("다른 conftest 가 가짜 모듈을 먼저 넣음 — pytest tests/stock_core 로 따로 실행")
    assert hasattr(M, name), f"{mod}.{name} (사용처: {USED[mod][name]})"


def test_required_names_from_task():
    for n in ("MAJOR_TICKERS", "_fetch_snapshot", "fetch_upper_limit_stocks", "fetch_price_history", "fetch_dart_disclosures", "publish_time"):
        assert n in USED["stock_ticker"] or hasattr(T, n)
        assert hasattr(T, n), n
    for n in ("send", "tg_send_video", "tg_send_photo", "set_privacy", "add_to_playlist", "esc", "log", "WORK", "OUT", "CHANNEL"):
        assert hasattr(sv, n), n
