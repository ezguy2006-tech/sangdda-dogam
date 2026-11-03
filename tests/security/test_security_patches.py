# -*- coding: utf-8 -*-
"""docs/SECURITY_REVIEW.md 의 S-1·S-3·S-4 수정 확인. 네트워크·텔레그램·YouTube 호출은 전부 가짜."""
import datetime
import importlib.util
import os
import shutil
import sys
import types

import pytest
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOKEN = "123456789:AAFakeTokenForTestsOnly_xxxxxxxxxxxx"


def load_copy(name, tmp_path, extra_modules):
    """원본 파일을 임시 폴더에 복사해 다른 이름으로 import — import 때 만드는 폴더(work·logs 등)가 저장소에 안 생기게."""
    src = tmp_path / f"{name}.py"
    shutil.copy(os.path.join(ROOT, f"{name}.py"), src)
    saved = {k: sys.modules.get(k) for k in extra_modules}
    sys.modules.update(extra_modules)
    try:
        spec = importlib.util.spec_from_file_location(f"{name}_under_test", src)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod


@pytest.fixture
def P(tmp_path):
    gk = types.ModuleType("gemini_keys")
    gk.KeyPool = lambda cfg: types.SimpleNamespace(openai_key=None)
    gk.QuotaExhausted = Exception
    return load_copy("pipeline", tmp_path, {"gemini_keys": gk, "youtube_upload": types.ModuleType("youtube_upload")})


# ── S-1: 연결 오류 문구에서 봇 토큰이 빠진다 ──────────────────────
def boom(url, **k):
    raise requests.ConnectionError(f"HTTPSConnectionPool(host='api.telegram.org', port=443): Max retries exceeded with url: "
                                   f"{url.split('api.telegram.org')[1]} (Caused by NameResolutionError)")


def test_tg_connection_error_has_no_token(P, monkeypatch):
    monkeypatch.setattr(requests, "post", boom)
    with pytest.raises(RuntimeError) as e:
        P.tg("sendMessage", token=TOKEN, chat_id=1, text="x")
    assert TOKEN not in str(e.value) and "AAFake" not in str(e.value)
    assert "ConnectionError" in str(e.value)


def test_send_video_and_doc_errors_have_no_token(P, monkeypatch, tmp_path):
    monkeypatch.setattr(requests, "post", boom)
    f = tmp_path / "a.mp4"
    f.write_bytes(b"0")
    for fn in (lambda: P.send_video(1, str(f), "c", token=TOKEN), lambda: P.send_doc(1, str(f), "c", token=TOKEN)):
        with pytest.raises(RuntimeError) as e:
            fn()
        assert TOKEN not in str(e.value)


def test_tg_success_path_unchanged(P, monkeypatch):
    class R:
        def json(self):
            return {"ok": True, "result": {"message_id": 7}}
    seen = []
    monkeypatch.setattr(requests, "post", lambda url, **k: seen.append(url) or R())
    assert P.tg("sendMessage", token=TOKEN, chat_id=1) == {"message_id": 7}
    assert seen == [f"https://api.telegram.org/bot{TOKEN}/sendMessage"]


# ── S-4: pipeline.serve 는 주인 채팅의 버튼만 ─────────────────────
def test_pipeline_serve_ignores_other_chat(P, monkeypatch):
    monkeypatch.setattr(P, "load_state", lambda: {"chat_id": 111})
    handled = []
    monkeypatch.setattr(P, "handle", lambda cb: handled.append(cb["data"]) or cb["data"] == "done")
    ups = iter([[{"update_id": 1, "callback_query": {"id": "a", "data": "evil", "message": {"chat": {"id": 222}}}},
                 {"update_id": 2, "callback_query": {"id": "b", "data": "done", "message": {"chat": {"id": 111}}}}]])
    monkeypatch.setattr(P, "tg", lambda method, **k: next(ups) if method == "getUpdates" else {})
    P.serve(timeout=60)
    assert handled == ["done"]


# ── S-3: 원격 봇 버튼 경로도 소재 번호를 검사 ─────────────────────
@pytest.fixture
def RB(tmp_path):
    sent = []
    pl = types.ModuleType("pipeline")
    pl.CFG = {"TELEGRAM_BOT_TOKEN_REMOTE": TOKEN}
    pl.send = lambda chat, text, **k: sent.append(text)
    pl.log = lambda *a: None
    pl.load_state = lambda: {"chat_id": "111"}
    mst = types.ModuleType("marine_survival_topics")
    mst.load_ledger = lambda: [{"id": 6, "used": "0", "category": "c", "title": "t"}]
    rb = load_copy("remote_bot", tmp_path, {"pipeline": pl, "marine_survival_topics": mst})
    started = []
    rb.RUN.start = lambda name, argv, done: started.append(argv) or True
    rb.RUN.busy = lambda: False
    rb._sent, rb._started = sent, started
    return rb


@pytest.mark.parametrize("data", ["job:해양:--evil", "job:해양:7", "job:해양:6 --x", "job:엔지니어링:../x", "job:상따:--flag"])
def test_callback_bad_arg_does_not_launch(RB, data):
    RB.handle_callback("111", data)
    assert RB._started == []


def test_callback_valid_arg_launches(RB):
    RB.handle_callback("111", "job:해양:6")
    RB.handle_callback("111", "job:상따")
    assert RB._started[0][-1] == "6" and RB._started[1][-1] == "--run"


def test_text_path_unchanged(RB):
    RB.handle_text("111", "/해양 6")
    RB.handle_text("111", "/해양 abc")
    assert len(RB._started) == 1


# ── S-4: 장마감 취소 버튼은 주인 채팅 + 방금 올린 영상만 ────────────
def test_daily_cancel_button_checks_chat_and_video(monkeypatch):
    import stock_lf_daily as DL
    import stock_video as sv
    calls = []
    monkeypatch.setattr(sv, "set_privacy", lambda vid, p: calls.append((vid, p)))
    monkeypatch.setattr(sv, "send", lambda *a, **k: None)
    monkeypatch.setattr(sv, "tg_send_video", lambda *a, **k: None)
    monkeypatch.setattr(sv, "tg_send_photo", lambda *a, **k: None)
    monkeypatch.setattr(sv, "tg_chat_id", lambda chat_id=None: "111")
    monkeypatch.setattr(DL.time, "sleep", lambda s: None)
    def cb(chat, data):
        return {"update_id": 0, "callback_query": {"id": "x", "data": data, "message": {"chat": {"id": chat}}}}
    batches = iter([{"result": [cb(222, "dlc:REALVID01"), cb(111, "dln:OTHERVID9"), cb(111, "dlc:REALVID01")]}])
    monkeypatch.setattr(sv, "tg", lambda method, **k: next(batches) if method == "getUpdates" else {})
    pkg = {"mp4": "x.mp4", "thumb": "t.jpg", "total_sec": 200, "titles": ["제목"]}
    DL.notify_and_wait(pkg, "https://youtu.be/REALVID01", "", datetime.datetime.now() + datetime.timedelta(hours=1))
    assert calls == [("REALVID01", "private")]
