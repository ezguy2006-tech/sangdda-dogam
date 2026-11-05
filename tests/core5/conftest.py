# -*- coding: utf-8 -*-
"""e2e 와 같은 가짜 모듈 구성(저장소 밖 의존성만 가짜, stock_video·stock_ticker·stock_dialog·stock_lf_case 는 진짜)."""
import importlib.util
import os
import sys

HERE = os.path.dirname(__file__)
_p = os.path.join(HERE, "..", "e2e", "conftest.py")
_spec = importlib.util.spec_from_file_location("e2e_stub_setup_core5", _p)
_spec.loader.exec_module(importlib.util.module_from_spec(_spec))
sys.path.insert(0, os.path.join(HERE, "..", "e2e"))          # synth.py(합성 입력) 재사용
