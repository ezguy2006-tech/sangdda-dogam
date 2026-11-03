# -*- coding: utf-8 -*-
"""stock_ticker·stock_video 를 '진짜로' import 하기 위한 하위 의존성 가짜(stub).

저장소 밖(clip-auto 의 clip_auto, .env 를 읽는 pipeline, hotissue_video 의 폰트·TTS, youtube_upload 의 OAuth)을
sys.modules 가짜로 넣고, 그 위에 실제 stock_video·stock_ticker 를 올린다. 네트워크·API 키 없음.
로그는 임시 폴더에 쓴다. 이미 다른 conftest 가 넣어 둔 모듈은 덮어쓰지 않는다(setdefault).
"""
import os
import sys
import tempfile
import types
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FONT = next((p for p in ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", r"C:\Windows\Fonts\malgunbd.ttf") if os.path.exists(p)), None)


def _mod(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    m.__getattr__ = lambda a: mock.MagicMock(name=f"{name}.{a}")
    return sys.modules.setdefault(name, m)


def install():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    _mod("clip_auto", W=1080, H=1920, FFMPEG="ffmpeg", FONT_REG=FONT)
    _mod("pipeline", CFG={}, POOL=types.SimpleNamespace(openai_key=None), TOKEN="")
    _mod("hotissue_video", FONT_BOLD=FONT)
    _mod("stock_scraper")
    _mod("youtube_upload")
    import stock_video as sv
    import stock_ticker as T  # noqa: F401
    if getattr(sv, "__file__", None):            # 진짜 모듈일 때만 — 로그는 임시 폴더로
        sv.LOGS = tempfile.mkdtemp(prefix="stock_logs_")
    return sv


def is_real(mod):
    return bool(getattr(mod, "__file__", None))
