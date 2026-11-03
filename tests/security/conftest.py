# -*- coding: utf-8 -*-
"""e2e 와 같은 가짜 모듈 구성(stock_video·stock_ticker 는 진짜, 저장소 밖 의존성만 가짜)."""
import importlib.util
import os

_p = os.path.join(os.path.dirname(__file__), "..", "e2e", "conftest.py")
_spec = importlib.util.spec_from_file_location("e2e_stub_setup", _p)
_spec.loader.exec_module(importlib.util.module_from_spec(_spec))
