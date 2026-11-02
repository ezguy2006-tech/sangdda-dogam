# -*- coding: utf-8 -*-
"""tts_budget: 월 한도(기본 28,000자)를 넘으면 OpenAI 로 전환, 달이 바뀌면 장부 리셋."""
import datetime
import json
import types

import pytest

import stock_dialog as D
import tts_budget as TB


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    f = tmp_path / "typecast_usage.json"
    monkeypatch.setattr(TB, "FILE", str(f))
    monkeypatch.setattr(TB, "LIMIT", 28_000)
    monkeypatch.setattr(D, "TTS_ENGINE", "typecast")
    monkeypatch.setattr(D, "_tc", {})
    return f


def set_today(monkeypatch, d):
    class FakeDate(datetime.date):
        @classmethod
        def today(cls):
            return d
    monkeypatch.setattr(TB, "datetime", types.SimpleNamespace(date=FakeDate))


def lines(n):
    return [{"text": "가" * n}]


def test_chars_of_uses_spoken_text():
    # 숫자 콤마는 빠지고 %는 '퍼센트'로 읽는다
    assert TB.chars_of([{"text": "1,000원 5%"}]) == len("1000원 5퍼센트")


def test_under_limit_uses_typecast_and_records(ledger, monkeypatch):
    set_today(monkeypatch, datetime.date(2026, 11, 2))
    assert TB.prepare(lines(300)) is True
    TB.record(lines(300))
    assert json.loads(ledger.read_text(encoding="utf-8")) == {"month": "2026-11", "chars": 300}


def test_exact_limit_still_typecast(ledger, monkeypatch):
    set_today(monkeypatch, datetime.date(2026, 11, 2))
    ledger.write_text(json.dumps({"month": "2026-11", "chars": 27_700}), encoding="utf-8")
    assert TB.prepare(lines(300)) is True          # 27,700 + 300 = 28,000 (초과 아님)


def test_over_limit_switches_to_openai_and_does_not_record(ledger, monkeypatch):
    set_today(monkeypatch, datetime.date(2026, 11, 2))
    ledger.write_text(json.dumps({"month": "2026-11", "chars": 27_701}), encoding="utf-8")
    assert TB.prepare(lines(300)) is False
    assert D._tc.get("dead") is True
    TB.record(lines(300))
    assert json.loads(ledger.read_text(encoding="utf-8"))["chars"] == 27_701


def test_prepare_clears_previous_dead_flag(ledger, monkeypatch):
    set_today(monkeypatch, datetime.date(2026, 11, 2))
    D._tc["dead"] = True
    assert TB.prepare(lines(10)) is True
    assert "dead" not in D._tc


def test_month_change_resets(ledger, monkeypatch):
    ledger.write_text(json.dumps({"month": "2026-11", "chars": 27_999}), encoding="utf-8")
    set_today(monkeypatch, datetime.date(2026, 12, 1))
    assert TB.prepare(lines(500)) is True
    TB.record(lines(500))
    assert json.loads(ledger.read_text(encoding="utf-8")) == {"month": "2026-12", "chars": 500}
    assert TB.status() == "2026-12 타입캐스트 500/28,000자"


def test_year_change_resets(ledger, monkeypatch):
    ledger.write_text(json.dumps({"month": "2026-12", "chars": 28_000}), encoding="utf-8")
    set_today(monkeypatch, datetime.date(2027, 1, 1))
    assert TB.prepare(lines(1)) is True


def test_missing_or_broken_ledger(ledger, monkeypatch):
    set_today(monkeypatch, datetime.date(2026, 11, 2))
    assert TB.prepare(lines(1)) is True
    ledger.write_text("{깨진", encoding="utf-8")
    assert TB.prepare(lines(1)) is True


def test_openai_engine_never_uses_typecast(ledger, monkeypatch):
    monkeypatch.setattr(D, "TTS_ENGINE", "openai")
    assert TB.prepare(lines(1)) is False
    TB.record(lines(1))
    assert not ledger.exists()
