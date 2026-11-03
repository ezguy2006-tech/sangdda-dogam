# -*- coding: utf-8 -*-
"""stock_ticker·stock_video 단위 테스트 — 외부 호출(네이버·DART·YouTube)은 전부 가짜."""
import datetime
import json
import sys
import types
from unittest import mock

import pytest

import core_stubs
import stock_ticker as T
import stock_video as sv

pytestmark = pytest.mark.skipif(not (core_stubs.is_real(T) and core_stubs.is_real(sv)),
                                reason="다른 conftest 가 가짜 모듈을 먼저 넣음 — pytest tests/stock_core 로 따로 실행")


# ── _fetch_snapshot: 거래소 정규장 값 우선 ─────────────────────
class Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def snap(monkeypatch, krx):
    import requests
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **k: calls.append(url) or Resp({"krx": krx}))
    out = T._fetch_snapshot("000270")
    assert "000270" in calls[0]
    return out


def test_snapshot_prefers_regular_market(monkeypatch):
    out = snap(monkeypatch, {"currentPrice": 94800, "changeRate": -12.47, "regularMarketClosingPrice": 95600,
                             "regularMarketChangeRate": -11.73, "tradingValue": 1_234_000_000_000, "highPriceOf52Weeks": 120000})
    assert out == {"rate": -11.73, "price": 95600, "trade_amount": 1_234_000_000_000, "high52": 120000.0}


def test_snapshot_falls_back_to_current(monkeypatch):
    out = snap(monkeypatch, {"currentPrice": 94800, "changeRate": -12.47, "tradingValue": 10})
    assert (out["rate"], out["price"]) == (-12.47, 94800)


def test_snapshot_regular_zero_is_used_not_fallback(monkeypatch):
    # 정규장 보합(0)은 None 이 아니므로 통합가로 떨어지면 안 된다
    out = snap(monkeypatch, {"currentPrice": 101000, "changeRate": 1.0, "regularMarketClosingPrice": 100000, "regularMarketChangeRate": 0})
    assert (out["rate"], out["price"]) == (0.0, 100000)


def test_snapshot_string_numbers(monkeypatch):
    out = snap(monkeypatch, {"regularMarketClosingPrice": "95600", "regularMarketChangeRate": "-11.73", "tradingValue": "5"})
    assert (out["rate"], out["price"], out["trade_amount"]) == (-11.73, 95600, 5)


def test_snapshot_empty_block(monkeypatch):
    assert snap(monkeypatch, {}) == {"rate": 0.0, "price": 0, "trade_amount": 0, "high52": 0.0}


# ── auto_pick: 4단계 우선순위 ───────────────────────────────
def cand(code, amt, major=False, disc=False):
    today = datetime.date.today().strftime("%Y%m%d")
    return {"code": code, "trade_amount": amt, "is_major": major, "disclosures": [{"date": today}] if disc else []}


@pytest.fixture
def no_recent(monkeypatch):
    monkeypatch.setattr(T, "_recent_codes", lambda days=14: set())


def test_auto_pick_tier_order(no_recent):
    major = cand("M", 3_000_000_000_000, major=True)
    upper = cand("U", 60e8)
    upper_disc = cand("UD", 55e8, disc=True)
    small = cand("S", 10e8, disc=True)                       # 50억 미만 상한가는 대형주보다 뒤
    assert T.auto_pick([major, upper, upper_disc, small])["code"] == "UD"     # ② 상한가+당일 공시
    assert T.auto_pick([major, upper, small])["code"] == "U"                  # ③ 상한가 50억↑
    assert T.auto_pick([major, small])["code"] == "M"                         # ④ 대형주
    assert T.auto_pick([small])["code"] == "S"


def test_auto_pick_same_tier_by_trade_amount(no_recent):
    assert T.auto_pick([cand("A", 60e8, disc=True), cand("B", 90e8, disc=True)])["code"] == "B"


def test_auto_pick_excludes_recent_unless_all_recent(monkeypatch):
    monkeypatch.setattr(T, "_recent_codes", lambda days=14: {"UD"})
    cs = [cand("UD", 90e8, disc=True), cand("U", 60e8)]
    assert T.auto_pick(cs)["code"] == "U"                                     # ① 최근 14일 제외
    monkeypatch.setattr(T, "_recent_codes", lambda days=14: {"UD", "U"})
    assert T.auto_pick(cs)["code"] == "UD"                                    # 전부 최근이면 전체에서


def test_auto_pick_empty():
    assert T.auto_pick([]) is None


# ── publish_time: 오늘 PUBLISH_HOUR 정각, 단 최소 60분 뒤 ─────────
def freeze(monkeypatch, now):
    class FakeDT(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(T, "datetime", types.SimpleNamespace(datetime=FakeDT, timedelta=datetime.timedelta, date=datetime.date))


@pytest.mark.parametrize("now, want", [
    (datetime.datetime(2026, 11, 2, 15, 40), datetime.datetime(2026, 11, 2, 19, 0)),
    (datetime.datetime(2026, 11, 2, 18, 0), datetime.datetime(2026, 11, 2, 19, 0)),      # 정확히 60분
    (datetime.datetime(2026, 11, 2, 18, 30, 5), datetime.datetime(2026, 11, 2, 19, 30, 5)),
    (datetime.datetime(2026, 11, 2, 23, 30), datetime.datetime(2026, 11, 3, 0, 30)),
])
def test_publish_time(monkeypatch, now, want):
    monkeypatch.setattr(T, "PUBLISH_HOUR", 19)
    freeze(monkeypatch, now)
    assert T.publish_time() == want


# ── YouTube: set_privacy / add_to_playlist ────────────────────
@pytest.fixture
def yt(monkeypatch):
    y = mock.MagicMock()
    y.videos().list().execute.return_value = {"items": [{"status": {"privacyStatus": "private", "publishAt": "2026-11-02T10:00:00Z",
                                                                    "embeddable": False, "license": "creativeCommon"}}]}
    disc = types.ModuleType("googleapiclient.discovery")
    disc.build = lambda *a, **k: y
    monkeypatch.setitem(sys.modules, "googleapiclient", types.ModuleType("googleapiclient"))
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", disc)
    logs = []
    monkeypatch.setattr(sv, "log", logs.append)
    y.logs = logs
    return y


def test_set_privacy_cancel_schedule_drops_publish_at(yt):
    sv.set_privacy("abc123", "private")
    body = yt.videos().update.call_args.kwargs["body"]
    assert yt.videos().update.call_args.kwargs["part"] == "status"
    assert body["id"] == "abc123"
    st = body["status"]
    assert st["privacyStatus"] == "private"
    assert "publishAt" not in st                    # part=status 전체를 덮어쓰므로 빠지면 예약이 지워진다
    assert st["embeddable"] is False and st["license"] == "creativeCommon"     # 기존 설정 유지
    assert st["selfDeclaredMadeForKids"] is False


def test_set_privacy_public_now(yt):
    sv.set_privacy("abc123", "public")
    st = yt.videos().update.call_args.kwargs["body"]["status"]
    assert st["privacyStatus"] == "public" and "publishAt" not in st


def test_add_to_playlist_inserts_at_top(yt, tmp_path, monkeypatch):
    f = tmp_path / "playlists.json"
    f.write_text(json.dumps({"shorts": "PL123"}), encoding="utf-8")
    monkeypatch.setattr(sv, "PLAYLISTS_FILE", str(f))
    sv.add_to_playlist("https://youtube.com/shorts/AbCdEf_123", "shorts")
    body = yt.playlistItems().insert.call_args.kwargs["body"]
    assert body["snippet"] == {"playlistId": "PL123", "position": 0, "resourceId": {"kind": "youtube#video", "videoId": "AbCdEf_123"}}


@pytest.mark.parametrize("content", [json.dumps({"weekly": "PL9"}), None])
def test_add_to_playlist_missing_key_or_file_only_logs(yt, tmp_path, monkeypatch, content):
    f = tmp_path / "playlists.json"
    if content:
        f.write_text(content, encoding="utf-8")
    monkeypatch.setattr(sv, "PLAYLISTS_FILE", str(f))
    sv.add_to_playlist("https://youtu.be/AbCdEf_123", "shorts")                # 예외가 밖으로 나오면 안 된다
    yt.playlistItems().insert.assert_not_called()
    assert any("재생목록 추가 실패(shorts)" in x for x in yt.logs)


def test_add_to_playlist_youtube_error_only_logs(yt, tmp_path, monkeypatch):
    f = tmp_path / "playlists.json"
    f.write_text(json.dumps({"shorts": "PL123"}), encoding="utf-8")
    monkeypatch.setattr(sv, "PLAYLISTS_FILE", str(f))
    yt.playlistItems().insert().execute.side_effect = RuntimeError("quotaExceeded")
    sv.add_to_playlist("https://www.youtube.com/watch?v=AbCdEf_123", "shorts")
    assert any("quotaExceeded" in x for x in yt.logs)
