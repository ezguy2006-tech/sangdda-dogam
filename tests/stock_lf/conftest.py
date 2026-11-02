# -*- coding: utf-8 -*-
"""stock_lf 테스트 공용 설정.

저장소만으로는 파이프라인이 안 돈다(clip_auto·API 키·폰트가 저장소 밖). 그래서 테스트 대상이 import 하는
무거운 모듈을 sys.modules 가짜(stub)로 먼저 넣는다. 실제 네트워크·TTS·영상 생성은 호출하지 않는다.
이미 다른 conftest 가 넣어 둔 모듈은 건드리지 않는다(setdefault).
"""
import os
import re
import sys
import tempfile
import types
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_WORK = tempfile.mkdtemp(prefix="stock_lf_test_")


def _stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    # 테스트가 쓰지 않는 이름은 MagicMock 으로 — 정적 import·속성 접근이 깨지지 않게
    m.__getattr__ = lambda attr: mock.MagicMock(name=f"{name}.{attr}")
    sys.modules.setdefault(name, m)
    return sys.modules[name]


def _say_text(t):  # stock_dialog._say_text 와 같은 규칙(읽기 전용 원본 복사)
    t = t.replace("△", "세모").replace("O·", "동그라미·").replace("%", "퍼센트")
    return re.sub(r"(\d),(\d{3})", r"\1\2", t)


_stub("stock_video", WORK=_WORK, log=lambda *a, **k: None)
_stub("stock_ticker")
_stub("stock_longform")
_stub("stock_weekly")
_stub("stock_preview",
      BAD_SRC=re.compile(r"naver\.com|daum\.net|youtube|blog|tistory|Roughnecks", re.I),
      BAD_TITLE=re.compile(r"사라\??|팔아|매수|매도|급등주 추천|200만원 가"))
_stub("stock_dialog", TTS_ENGINE="typecast", _tc={}, _say_text=_say_text)
_stub("stock_lf_case", GREEN="green", RED="red", ACCENT="accent", WHITE="white", GREY="grey",
      YEL="yel", ORANGE="orange", UP="up", DOWN="down")
_stub("youtube_upload")
