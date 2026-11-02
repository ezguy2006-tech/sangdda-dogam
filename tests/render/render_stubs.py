# -*- coding: utf-8 -*-
"""렌더 테스트·벤치 공용 가짜 모듈(stub).

저장소 밖에 있는 clip_auto·pipeline(.env)·윈도우 폰트 없이 stock_lf_case 를 import 하기 위해
sys.modules 에 최소한의 가짜를 넣는다. 캐릭터는 저장소의 stock_work/chars 실제 PNG,
폰트는 시스템에 있는 한글 폰트(없으면 Pillow 기본 폰트)를 더미로 쓴다. 네트워크 호출 없음.
"""
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FONT_CANDIDATES = [os.environ.get("BENCH_FONT", ""),
                   os.path.join(os.path.dirname(ROOT), "font", "Gumi Romance.ttf"),   # 실제 PC: 저장소 옆 font 폴더(hotissue_video.FONT_BOLD)
                   r"C:\Windows\Fonts\malgunbd.ttf",
                   "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                   "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                   "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"]


def _num_font(default):
    p = r"C:\Windows\Fonts\malgunbd.ttf"                    # 원본 stock_dialog.FONT_NUM
    return p if os.path.exists(p) else default


def _dummy_font():
    for p in FONT_CANDIDATES:
        if p and os.path.exists(p):
            return p
    from PIL import Image, ImageDraw, ImageFont  # noqa: F401
    return None


def install():
    if "stock_lf_case" in sys.modules and getattr(sys.modules.get("stock_video"), "_render_stub", False):
        return
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    work = tempfile.mkdtemp(prefix="render_stub_")
    src = os.path.join(ROOT, "stock_work", "chars")
    dst = os.path.join(work, "chars")
    if os.path.isdir(src):
        shutil.copytree(src, dst)
    else:                                      # 캐릭터 PNG 가 없으면 Pillow 더미
        from PIL import Image, ImageDraw
        os.makedirs(dst)
        for who, col in (("ant", (120, 200, 70)), ("owl", (226, 170, 90))):
            im = Image.new("RGBA", (400, 600), (0, 0, 0, 0))
            ImageDraw.Draw(im).ellipse((20, 20, 380, 580), fill=col + (255,))
            im.save(os.path.join(dst, f"{who}_base.png"))
    font = _dummy_font()

    def mod(name, **kw):
        m = types.ModuleType(name)
        m.__dict__.update(kw)
        sys.modules.setdefault(name, m)
        return sys.modules[name]

    mod("stock_video", WORK=work, FONT_BOLD=font, log=lambda *a, **k: None, _render_stub=True)
    mod("stock_ticker")
    mod("pipeline", CFG={})
    mod("clip_auto", FFMPEG=shutil.which("ffmpeg") or "ffmpeg")
    import stock_dialog as D
    D.FONT_NUM = _num_font(font)                # 원본은 C:\Windows\Fonts\malgunbd.ttf
    D.FONT_CUTE = font
    return D
