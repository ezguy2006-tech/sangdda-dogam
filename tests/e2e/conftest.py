# -*- coding: utf-8 -*-
"""전체 흐름 모의 실행용 설정.

- stock_ticker·stock_video 는 진짜(하위 의존성만 가짜, tests/stock_core/core_stubs.py)
- 수집·렌더·TTS 쪽(stock_longform·stock_weekly·stock_preview·stock_dialog·stock_lf_case·stock_lf_publish)은 가짜
네트워크·API 키·영상 생성 없음.
"""
import os
import re
import sys
import types
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "stock_core"))
import core_stubs  # noqa: E402

core_stubs.install()


def _stub(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    m.__getattr__ = lambda a: mock.MagicMock(name=f"{name}.{a}")
    return sys.modules.setdefault(name, m)


def _say_text(t):  # stock_dialog._say_text 와 같은 규칙
    t = t.replace("△", "세모").replace("O·", "동그라미·").replace("%", "퍼센트")
    return re.sub(r"(\d),(\d{3})", r"\1\2", t)


_stub("stock_longform")
_stub("stock_weekly")
_stub("stock_preview",
      BAD_SRC=re.compile(r"naver\.com|daum\.net|youtube|blog|tistory|Roughnecks", re.I),
      BAD_TITLE=re.compile(r"사라\??|팔아|매수|매도|급등주 추천|200만원 가"))
_stub("stock_dialog", TTS_ENGINE="typecast", _tc={}, _say_text=_say_text)
_stub("stock_lf_case", GREEN="green", RED="red", ACCENT="accent", WHITE="white", GREY="grey",
      YEL="yel", ORANGE="orange", UP="up", DOWN="down")
_stub("stock_lf_publish", latest_lf=lambda kind: None)
