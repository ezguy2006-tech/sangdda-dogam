# -*- coding: utf-8 -*-
"""전체 흐름 모의 실행용 설정.

- stock_ticker·stock_video 는 진짜(하위 의존성만 가짜, tests/stock_core/core_stubs.py)
- stock_dialog·stock_lf_case 도 진짜(그림 함수는 장면 lambda 안에서만 쓰여 대본 단계에선 호출되지 않는다)
  — 가짜로 넣으면 같은 프로세스의 tests/render 가 가짜를 받아 깨진다
- 수집 쪽(stock_longform·stock_weekly·stock_preview·stock_lf_publish)은 가짜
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


_stub("stock_longform")
_stub("stock_weekly")
_stub("stock_preview",
      BAD_SRC=re.compile(r"naver\.com|daum\.net|youtube|blog|tistory|Roughnecks", re.I),
      BAD_TITLE=re.compile(r"사라\??|팔아|매수|매도|급등주 추천|200만원 가"))
import stock_dialog  # noqa: E402,F401
import stock_lf_case  # noqa: E402,F401
_stub("stock_lf_publish", latest_lf=lambda kind: None)
