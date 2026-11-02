# -*- coding: utf-8 -*-
"""상따도감 Shorts '재미' 레이어 (2026-10-13) — 사건파일 배지·퀴즈 배너·숫자 카운트업·판정 도장·효과음.

전부 코드로 직접 만든다(외부 효과음·음원 파일 없음 → 저작권 문제 없음).
  - 효과음: numpy로 합성(휙/띵/쾅/톡). stock_work/sfx/*.wav 에 한 번 만들어 둔다.
  - 효과음 트랙: 이벤트(시각, 종류)를 한 wav로 합쳐 완성 영상 오디오에 섞는다(영상 스트림은 복사).
"""
import math
import os
import re
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import stock_video as sv
import clip_auto

SR = 44100
SFX_DIR = os.path.join(sv.WORK, "sfx")
os.makedirs(SFX_DIR, exist_ok=True)


# ─────────────────────────────────────────────────────────
# 효과음 합성
# ─────────────────────────────────────────────────────────
def _env(n, attack=0.005, decay=0.25):
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def _whoosh(dur=0.35):
    n = int(SR * dur)
    noise = np.random.default_rng(1).standard_normal(n)
    # 대역을 위로 쓸어 올리는 효과: 이동평균 창 크기를 줄여가며 저역→고역
    out = np.zeros(n)
    for k, w in enumerate(np.linspace(40, 4, 8)):
        seg = slice(k * n // 8, (k + 1) * n // 8)
        kern = np.ones(int(w)) / int(w)
        out[seg] = np.convolve(noise, kern, mode="same")[seg]
    env = np.sin(np.linspace(0, math.pi, n)) ** 2
    return out * env * 0.55


def _ding(dur=0.6, f=1318.5):
    n = int(SR * dur)
    t = np.arange(n) / SR
    s = np.sin(2 * math.pi * f * t) + 0.5 * np.sin(2 * math.pi * f * 2 * t) + 0.25 * np.sin(2 * math.pi * f * 3.01 * t)
    return s * _env(n, 0.003, 0.22) * 0.35


def _thud(dur=0.5):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 6) + 45                     # 아래로 떨어지는 저음 = 도장 '쾅'
    s = np.sin(2 * math.pi * np.cumsum(f) / SR) * _env(n, 0.002, 0.12)
    click = np.random.default_rng(2).standard_normal(n) * _env(n, 0.0005, 0.012) * 0.6
    return (s + click) * 0.9


def _tick(dur=0.08):
    n = int(SR * dur)
    t = np.arange(n) / SR
    return np.sin(2 * math.pi * 2200 * t) * _env(n, 0.001, 0.015) * 0.35


SFX = {"whoosh": _whoosh, "ding": _ding, "thud": _thud, "tick": _tick}


def _write(path, x):
    x = np.clip(x, -1, 1)
    st = np.stack([x, x], axis=1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())


def sfx_track(events, total_sec, path):
    """events: [(초, 종류)] → 영상 길이만큼의 효과음 wav."""
    n = int(SR * (total_sec + 1))
    buf = np.zeros(n)
    cache = {}
    for t, kind in events:
        if kind not in SFX:
            continue
        s = cache.setdefault(kind, SFX[kind]())
        i = int(t * SR)
        j = min(n, i + len(s))
        if i < n:
            buf[i:j] += s[:j - i]
    _write(path, buf * 0.8)
    return path


def mix_sfx(video, sfx_wav, out=None):
    """완성 영상 오디오(나레이션)에 효과음 트랙을 섞는다. 영상 스트림은 재인코딩하지 않는다."""
    out = out or os.path.splitext(video)[0] + "_fx.mp4"
    clip_auto.run_ffmpeg(["-y", "-i", video, "-i", sfx_wav, "-filter_complex",
                          "[1:a]volume=0.55[s];[0:a][s]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                          "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out], quiet=True)
    os.replace(out, video)
    return video


# ─────────────────────────────────────────────────────────
# 숫자 카운트업
# ─────────────────────────────────────────────────────────
_NUM = re.compile(r"(\d[\d,]*)(\.\d+)?")


def count_up(text, p):
    """'40.6배' → p(0~1)에 따라 '0.0배'…'40.6배'. 숫자가 없으면 그대로."""
    m = _NUM.search(text or "")
    if not m:
        return text
    ip, frac = m.group(1), m.group(2) or ""
    val = float(ip.replace(",", "") + frac)
    e = 1 - (1 - min(1.0, max(0.0, p))) ** 3          # ease-out
    cur = val * e
    dec = len(frac) - 1 if frac else 0
    s = f"{cur:,.{dec}f}" if "," in ip else f"{cur:.{dec}f}"
    return text[:m.start()] + s + text[m.end():]


# ─────────────────────────────────────────────────────────
# 오버레이: 사건파일 배지 · 퀴즈 배너 · 판정 도장
# ─────────────────────────────────────────────────────────
def _font(n):
    return ImageFont.truetype(sv.FONT_BOLD, n)


def draw_case_badge(d, case_no):
    txt = f"사건파일 No.{case_no}"
    f = _font(44)
    w = f.getlength(txt) + 50
    d.rounded_rectangle((36, 30, 36 + w, 98), radius=16, fill=(28, 24, 8), outline=sv.ACCENT, width=3)
    d.text((36 + w / 2, 64), txt, font=f, fill=sv.ACCENT, anchor="mm")


def draw_quiz(d, q):
    """화면 중앙 위쪽 퀴즈 배너(자막 위)."""
    txt = f"Q. {q}"
    f = _font(64)
    w = f.getlength(txt) + 90
    x0 = (sv.W - w) / 2
    y0 = sv.CARD_BOTTOM - 150          # 차트 패널 아래쪽(오래된 캔들 자리) — 헤드라인·자막과 안 겹친다
    d.rounded_rectangle((x0, y0, x0 + w, y0 + 100), radius=50, fill=sv.ACCENT)
    d.text((sv.W / 2, y0 + 50), txt, font=f, fill=(18, 18, 22), anchor="mm")


STAMP_COL = {"O": (80, 210, 140), "△": (255, 214, 40), "X": (235, 90, 90)}


def stamp_overlay(img, mark, p):
    """판정 도장이 2.2배 크기에서 내려와 '쾅' 찍힌다. p: 0(시작)~1(정착)."""
    col = STAMP_COL.get(mark, sv.ACCENT)
    S = 300
    st = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    d.ellipse((12, 12, S - 12, S - 12), fill=(24, 26, 32, 255), outline=col + (255,), width=16)
    d.ellipse((44, 44, S - 44, S - 44), outline=col + (200,), width=5)
    word = {"O": "동그라미", "△": "세모", "X": "엑스"}.get(mark, mark)
    d.text((S / 2, S / 2 - 34), "판정", font=_font(52), fill=col + (255,), anchor="mm")
    d.text((S / 2, S / 2 + 38), word, font=_font(64 if len(word) <= 2 else 54), fill=col + (255,), anchor="mm")
    e = min(1.0, max(0.0, p))
    scale = 2.2 - 1.2 * (1 - (1 - e) ** 3)
    alpha = int(255 * min(1.0, e * 1.6))
    st = st.rotate(-14, resample=Image.BICUBIC, expand=False)
    sz = int(S * scale)
    st = st.resize((sz, sz), Image.LANCZOS)
    if alpha < 255:
        a = st.split()[3].point(lambda v: v * alpha // 255)
        st.putalpha(a)
    cx, cy = sv.W / 2, 1261           # 판정 카드의 기호(O/△/X) 자리 — 기호 대신 도장이 찍힌다
    out = img.convert("RGBA")
    # 정착 직후 살짝 흔들림
    jit = int(10 * math.sin(e * 18) * (1 - e)) if e > 0.6 else 0
    out.alpha_composite(st, (int(cx - sz / 2) + jit, int(cy - sz / 2)))
    return out.convert("RGB")


def apply_overlays(path, case_no=None, quiz=None, stamp=None):
    """render_scene이 저장한 프레임 위에 오버레이를 얹어 같은 경로에 다시 저장한다."""
    img = Image.open(path).convert("RGB")
    if stamp:
        img = stamp_overlay(img, *stamp)
    d = ImageDraw.Draw(img)
    if case_no:
        draw_case_badge(d, case_no)
    if quiz:
        draw_quiz(d, quiz)
    img.save(path)
    return path
