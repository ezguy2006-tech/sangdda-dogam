# -*- coding: utf-8 -*-
"""상따도감 「주간 사건파일」 5분 롱폼(16:9) — 2026-11-01 시험 제작.

레퍼런스 분석(차트분석남·기릿의 주식노트)에서 가져온 화면 문법:
  - 상단 고정 탭: [상따도감 주간 사건파일] [① SK하이닉스]  ← 지금 어디인지 (기릿)
  - 차트가 화면의 주인공, 대사에 맞춰 동그라미 글로우·화살표·'그 뒤' 강조 띠 (차트분석남)
  - 오른쪽 '사건 메모'에 숫자가 하나씩 쌓인다(인포그래픽)
  - 아래: 말풍선 + 따개미·도감탐정 (Shorts와 같은 캐릭터·같은 목소리)
차트·카드는 전부 직접 그린다(증권사 HTS·인베스팅 캡처·영화 장면 안 씀).
"""
import functools
import inspect
import math
import os
import subprocess

from PIL import Image, ImageDraw

import stock_video as sv  # noqa: F401  (clip_auto 경로를 잡아준다 — 반드시 먼저)
import clip_auto
import stock_dialog as D
import stock_fx as FX

W, H, FPS = 1920, 1080, 30
STAGE = (40, 110, 1340, 800)          # 1300×690
MEMO = (1370, 110, 1880, 700)
BUB = (40, 830, 1340, 1050)
POSX = {"ant": 1500, "owl": 1745}
FEET = 1075
UP, DOWN, YEL, WHITE, INK = D.UP, D.DOWN, D.YELLOW, D.WHITE, D.INK
PANEL, LINE = D.PANEL, D.PANEL_LINE
F = D._font


def _bg():
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(14 + 12 * t), int(18 + 14 * t), int(34 + 22 * t)))
    for x in range(0, W, 48):
        for y in range(0, H, 48):
            d.point((x, y), fill=(42, 50, 78))
    return bg.convert("RGBA")


def _tabs(img, section, period, head="상따도감 주간 사건파일"):
    d = ImageDraw.Draw(img)
    hw = F(38).getlength(head) + 60
    d.rounded_rectangle((40, 24, 40 + hw, 86), radius=18, fill=YEL)
    d.text((40 + hw / 2, 55), head, font=F(38), fill=INK, anchor="mm")
    if section:
        w = F(38).getlength(section) + 60
        d.rounded_rectangle((60 + hw, 24, 60 + hw + w, 86), radius=18, fill=(245, 245, 250))
        d.text((60 + hw + w / 2, 55), section, font=F(38), fill=INK, anchor="mm")
    d.text((1880, 55), period, font=F(34), fill=(170, 178, 205), anchor="rm")


def _panel(box):
    w, h = box[2] - box[0], box[3] - box[1]
    p = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(p).rounded_rectangle((0, 0, w - 1, h - 1), radius=30, fill=PANEL + (245,), outline=LINE, width=4)
    return p, ImageDraw.Draw(p)


def _ease(p):
    p = max(0.0, min(1.0, p))
    return 1 - (1 - p) ** 3


# ── 렌더 캐시 (2026-11 속도 개선) ──────────────────────────
# 카드는 (인자, t)의 순수 함수이고, 등장 애니메이션이 끝난 뒤(_ease 가 1로 고정된 뒤)에는 t 와 무관하게 같은 그림이다.
# 그래서 '끝나는 시각' 이후 호출은 처음 그린 그림을 그대로 돌려준다(같은 객체 — 받은 쪽은 수정하지 말 것).
# render() 는 같은 카드 객체가 연달아 오면 무대+메모 합성 결과까지 재사용한다.
_SETTLE_CACHE = {}
_CHART_BASE = {}


def _settles(end_of):
    """end_of(**인자_t_제외) → 이 시각 이후로는 그림이 안 변한다(None 이면 계속 변함)."""
    def deco(fn):
        sig = inspect.signature(fn)

        def wrap(*args, **kw):
            ba = sig.bind(*args, **kw)
            ba.apply_defaults()
            a = dict(ba.arguments)
            t = a.pop("t")
            end = end_of(**a)
            if end is None or t < end:
                return fn(*args, **kw)
            key = (fn.__name__, repr(sorted(a.items())))
            im = _SETTLE_CACHE.get(key)
            if im is None:
                if len(_SETTLE_CACHE) > 64:
                    _SETTLE_CACHE.clear()
                im = _SETTLE_CACHE[key] = fn(*args, **kw)
            return im
        functools.update_wrapper(wrap, fn)
        return wrap
    return deco


# ── 무대 카드들 ──────────────────────────────────────────
@_settles(lambda period, names, head, sub: 0.6 + 0.18 * max(0, len(names) - 1))
def card_title(period, names, t, head="이번 주 사건파일", sub=None):
    p, d = _panel(STAGE)
    d.text((650, 170), head, font=F(110), fill=YEL, anchor="mm")
    d.text((650, 270), sub or period, font=F(52), fill=WHITE, anchor="mm")
    for i, nm in enumerate(names):
        e = _ease((t - 0.3 - i * 0.18) / 0.3)
        if e <= 0:
            continue
        col, row = i % 4, i // 4
        x, y = 140 + col * 260, 380 + row * 120 + int((1 - e) * 40)
        d.rounded_rectangle((x, y, x + 240, y + 92), radius=22, fill=(40, 48, 76), outline=YEL, width=3)
        f = F(40)
        while f.getlength(nm) > 220 and f.size > 24:
            f = F(f.size - 2)
        d.text((x + 120, y + 46), nm, font=f, fill=WHITE, anchor="mm")
    return p


@_settles(lambda tally: 1.3)
def card_tally(tally, t):
    p, d = _panel(STAGE)
    d.text((650, 70), f"판정 성적표 · {sum(tally.values())}건", font=F(60), fill=YEL, anchor="mm")
    cols = {"O": UP, "△": YEL, "X": DOWN}
    mx = max(1, max(tally.values()))
    for i, mk in enumerate(["O", "△", "X"]):
        y = 190 + i * 160
        e = _ease((t - i * 0.25) / 0.8)
        d.text((120, y + 50), mk, font=F(110, num=True), fill=cols[mk], anchor="mm")
        d.rounded_rectangle((220, y + 10, 220 + 820, y + 90), radius=18, fill=(34, 40, 62))
        if tally[mk]:
            d.rounded_rectangle((220, y + 10, 220 + max(30, 820 * tally[mk] / mx * e), y + 90), radius=18, fill=cols[mk])
        d.text((1180, y + 50), f"{round(tally[mk] * e)}건", font=F(76, num=True), fill=WHITE, anchor="mm")
    d.text((650, 660), "O = 당일 사업 내용 공시와 시점이 겹침 · △ = 공시로 설명 부족 · X = 공시 0건",
           font=F(28), fill=(150, 158, 185), anchor="mm")
    return p


@_settles(lambda rows, ev_idx, focus, pct, tag, label: {"draw": 1.0, "after": 0.6}.get(focus))
def card_chart(rows, ev_idx, t, focus="event", pct=None, tag=None, label="일봉 · 최근 거래일"):
    """rows: [[날짜,시,고,저,종,거래량],...]. ev_idx: 사건일 인덱스.
    focus: 'draw'(그려지는 중) / 'event'(사건일 동그라미 글로우+화살표) / 'after'(그 뒤 며칠 강조 띠)."""
    ck = (repr(rows), ev_idx, label) if focus == "event" else None
    base = _CHART_BASE.get(ck) if ck else None
    if base is not None:                        # 'event' 는 봉·날짜까지 t 와 무관 → 그려 둔 바탕 위에 글로우만 새로 그린다
        p = base.copy()
        d = ImageDraw.Draw(p)
    else:
        p, d = _panel(STAGE)
    lo = min(float(r[3]) for r in rows)
    hi = max(float(r[2]) for r in rows)
    span = (hi - lo) or 1
    x0, x1, y0, y1 = 70, 1230, 90, 620
    n = len(rows)
    step = (x1 - x0) / n
    Y = lambda v: y1 - (float(v) - lo) / span * (y1 - y0)  # noqa: E731
    show = n if focus != "draw" else max(1, int(n * _ease(t / 1.0)))
    if base is None:
        d.text((70, 48), label, font=F(34), fill=(170, 178, 205), anchor="lm")
    if focus == "after" and ev_idx < n - 1:
        ax0 = x0 + step * (ev_idx + 0.5) + step * 0.5
        e = _ease(t / 0.6)
        band = Image.new("RGBA", p.size, (0, 0, 0, 0))
        ImageDraw.Draw(band).rectangle((ax0, y0 - 20, ax0 + (x1 - ax0) * e, y1 + 10), fill=(255, 214, 40, 40))
        p.alpha_composite(band)
        d = ImageDraw.Draw(p)
        d.text((ax0 + 14, y0 - 6), "그 뒤", font=F(36), fill=YEL, anchor="lt")
    for i, r in enumerate(rows[:show] if base is None else ()):
        o, h_, l_, c = (float(v) for v in r[1:5])
        col = UP if c >= o else DOWN
        cx = x0 + step * (i + 0.5)
        d.line((cx, Y(h_), cx, Y(l_)), fill=col, width=3)
        top, bot = sorted((Y(o), Y(c)))
        d.rectangle((cx - step * 0.3, top, cx + step * 0.3, max(bot, top + 3)), fill=col)
        if i % 5 == 0 or i in (n - 1, ev_idx):
            ds = str(r[0])
            d.text((cx, y1 + 30), f"{int(ds[4:6])}/{int(ds[6:8])}", font=F(26), fill=(130, 138, 165), anchor="mm")
    if ck and base is None:
        if len(_CHART_BASE) > 16:
            _CHART_BASE.clear()
        _CHART_BASE[ck] = p.copy()
    if focus == "event" and ev_idx < show:
        cx = x0 + step * (ev_idx + 0.5)
        r = rows[ev_idx]
        cy = (Y(r[2]) + Y(r[3])) / 2
        e = _ease(t / 0.5)
        pulse = 1 + 0.06 * math.sin(t * 5)
        rad = max(step * 0.85, 40) * e * pulse                       # 사건 봉 하나만 감싼다
        ry = (max((Y(r[3]) - Y(r[2])) / 2 + 30, 60) * e * pulse) / max(rad, 1)
        # 글로우는 그 둘레만 담는 작은 레이어에 그린다(정수 칸만큼 옮겨 그리면 래스터 결과가 같다)
        gx0 = max(0, math.floor(cx - rad - 50))
        gy0 = max(0, math.floor(cy - rad * ry - 50))
        gx1 = min(p.width, math.ceil(cx + rad + 50))
        gy1 = min(p.height, math.ceil(cy + rad * ry + 50))
        glow = Image.new("RGBA", (max(1, gx1 - gx0), max(1, gy1 - gy0)), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for k in range(6, 0, -1):
            gd.ellipse((cx - rad - k * 6 - gx0, cy - rad * ry - k * 6 - gy0, cx + rad + k * 6 - gx0, cy + rad * ry + k * 6 - gy0),
                       outline=(255, 90, 160, 26 * (7 - k)), width=8)
        gd.ellipse((cx - rad - gx0, cy - rad * ry - gy0, cx + rad - gx0, cy + rad * ry - gy0), outline=(255, 110, 180, 255), width=7)
        p.alpha_composite(glow, (gx0, gy0))
        d = ImageDraw.Draw(p)
        if t > 0.4:
            ea = _ease((t - 0.4) / 0.4)
            sx, sy = max(cx - 330, 190), max(cy - 170, 110)
            ex, ey = sx + (cx - rad - 20 - sx) * ea, sy + (cy - 40 - sy) * ea
            d.line((sx, sy, ex, ey), fill=YEL, width=10)
            if ea > 0.95:
                d.polygon([(ex, ey), (ex - 34, ey - 6), (ex - 14, ey - 30)], fill=YEL)
            if tag is None:                    # 퍼센트는 기사·공시로 교차 확인한 값만 호출부에서 넘긴다
                tag_ = (f"{pct:+.2f}%", UP if pct >= 0 else DOWN) if pct is not None else None
            else:
                tag_ = tag or None
            if tag_:
                tx, tcol = tag_
                f = F(52, num=True)
                tw = f.getlength(tx) + 40
                d.rounded_rectangle((sx - tw / 2, sy - 70, sx + tw / 2, sy), radius=16, fill=tcol)
                d.text((sx, sy - 35), tx, font=f, fill=INK if tcol == YEL else WHITE, anchor="mm")
    return p


@_settles(lambda items, hot, title, hot_tag: 0.3 + 0.12 * max(0, min(len(items), 7) - 1))
def card_disc(items, hot, t, title=None, hot_tag="사업 내용 공시"):
    """items: 공시 제목들, hot: 강조할 제목(사업 내용 공시)."""
    p, d = _panel(STAGE)
    d.text((650, 60), title or f"그날 DART 공시 {len(items)}건", font=F(56), fill=YEL, anchor="mm")
    y = 130
    for i, tt in enumerate(items[:7]):
        e = _ease((t - i * 0.12) / 0.3)
        if e <= 0:
            break
        is_hot = tt in hot
        x = 80 + int((1 - e) * 60)
        d.rounded_rectangle((x, y, 1220, y + 66), radius=16, fill=(70, 40, 50) if is_hot else (34, 40, 62),
                            outline=UP if is_hot else LINE, width=4 if is_hot else 2)
        f_ = F(38)
        while f_.getlength(tt) > (1000 if is_hot else 1120) and f_.size > 26:
            f_ = F(f_.size - 2)
        d.text((x + 30, y + 33), tt, font=f_, fill=WHITE if is_hot else (200, 205, 225), anchor="lm")
        if is_hot:
            d.text((1190, y + 33), hot_tag, font=F(30), fill=UP, anchor="rm")
        y += 78
    return p


@_settles(lambda mark, label: 0.55)
def card_stamp(mark, label, t):
    p, d = _panel(STAGE)
    d.text((650, 70), "이 움직임, 그날 공시로 설명되나?", font=F(56), fill=YEL, anchor="mm")
    st = D.card_verdict(mark, label, (t - 0.2) / 0.35 if t > 0.2 else 0.0)
    st = st.crop((150, 100, 850, 640)).resize((700, 540))
    p.alpha_composite(st, (300, 130))
    return p


def memo(img, items, t_reveal):
    """오른쪽 사건 메모 — 항목이 하나씩 쌓인다. items: [(라벨, 값, 색, 등장시각(초))]. 항목이 많으면 간격을 줄여 패널 안에 맞춘다."""
    p, d = _panel(MEMO)
    d.text((255, 44), "사건 메모", font=F(40), fill=YEL, anchor="mm")
    items = list(items)
    for drop in ("업종", "52주 고점 대비", "종가", "거래대금", "영업이익 전년비"):      # 한 화면에 6개까지만 — 글자가 작아지면 안 읽힌다
        if len(items) > 6:
            items = [x for x in items if x[0] != drop]
    n = max(1, len(items))
    es = [None if t_reveal < at else _ease((t_reveal - at) / 0.25) for _, _, _, at in items]
    settled = all(e is None or e == 1.0 for e in es)
    key = (repr(items), tuple(e is not None for e in es)) if settled else None
    if key is not None and key in _MEMO_CACHE:
        img.alpha_composite(_MEMO_CACHE[key], MEMO[:2])
        return
    step = min(100, 490 // n)
    k = step / 100
    y = 96
    for lab, val, col, at in items:
        if t_reveal < at:
            continue
        e = _ease((t_reveal - at) / 0.25)
        d.text((30, y + 2), lab, font=F(max(22, int(28 * k))), fill=(150, 158, 185), anchor="lt")
        f = F(max(30, int(46 * k)), num=True)
        while f.getlength(val) > 450 and f.size > 24:
            f = F(f.size - 2, num=True)
        d.text((30 + (1 - e) * 30, y + int(38 * k)), val, font=f, fill=col, anchor="lt")
        y += step
    if key is not None:
        if len(_MEMO_CACHE) > 64:
            _MEMO_CACHE.clear()
        _MEMO_CACHE[key] = p
    img.alpha_composite(p, MEMO[:2])


_MEMO_CACHE = {}
_BUBBLE_CACHE = {}


def _bubble_layer(who, text):
    """말풍선 전체 레이어(1920×1080, 투명 배경) — 같은 줄의 등장 애니메이션 프레임끼리 공유."""
    x0, y0, x1, y1 = BUB
    f = F(54)
    lines = D._wrap(text, f, x1 - x0 - 80)
    while len(lines) > 2 and f.size > 40:
        f = F(f.size - 4)
        lines = D._wrap(text, f, x1 - x0 - 80)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    d.rounded_rectangle((x0, y0, x1, y1), radius=40, fill=(255, 255, 255, 255), outline=INK, width=6)
    ty = (y0 + y1) / 2 - 18
    d.polygon([(x1 - 6, ty - 26), (x1 - 6, ty + 26), (x1 + 70 + (POSX[who] - 1500) * 0.4, ty + 10)],
              fill=(255, 255, 255, 255), outline=INK)
    d.line([(x1 - 3, ty - 24), (x1 - 3, ty + 24)], fill=(255, 255, 255, 255), width=8)
    nm = D.NAMES[who]
    fw = F(32).getlength(nm) + 34
    d.rounded_rectangle((x0 + 30, y0 - 24, x0 + 30 + fw, y0 + 24), radius=18, fill=D.NAME_COL[who] + (255,), outline=INK, width=4)
    d.text((x0 + 30 + fw / 2, y0), nm, font=F(32), fill=INK, anchor="mm")
    lh = f.size + 14
    yy = (y0 + y1) / 2 - lh * (len(lines) - 1) / 2 + 4
    import re
    for k, s_ in enumerate(lines):
        parts = re.split(r"([+-]?\d[\d,\.]*[%배억조건원]?)", s_)
        tot = sum(f.getlength(s) for s in parts)
        cx = (x0 + x1) / 2 - tot / 2
        for s in parts:
            if s:
                d.text((cx, yy + k * lh), s, font=f, fill=(UP if re.match(r"[+-]?\d", s) else INK) + (255,), anchor="lm")
                cx += f.getlength(s)
    return lay


_BUBBLE_LAYER = {}


def bubble(img, ln, p):
    who = ln["who"]
    x0, y0, x1, y1 = BUB
    e = _ease(p / 0.15)
    ck = (who, ln["text"])
    if e >= 0.999 and ck in _BUBBLE_CACHE:      # 등장 애니메이션이 끝난 말풍선은 그린 영역만 잘라 둔 것을 합성
        lay, box = _BUBBLE_CACHE[ck]
        img.alpha_composite(lay, box[:2])
        return
    if ck not in _BUBBLE_LAYER:
        _BUBBLE_LAYER.clear()
        _BUBBLE_LAYER[ck] = _bubble_layer(who, ln["text"])
    lay = _BUBBLE_LAYER[ck]
    box = lay.getbbox()                         # 투명 영역은 합성해도 그대로라 잘라도 결과가 같다
    if e < 0.999:
        s = 0.94 + 0.06 * e
        cxm, cym = (x0 + x1) / 2, (y0 + y1) / 2
        ow, oh = int(W * s), int(H * s)
        rx, ry = W / ow, H / oh
        # 전체 레이어를 줄이는 대신 말풍선이 있는 부분만 같은 좌표계로 줄인다(resize 의 box 인자 — 표본 위치가 전체 축소와 같다)
        j0, i0 = max(0, math.floor(box[0] / rx) - 3), max(0, math.floor(box[1] / ry) - 3)
        j1, i1 = min(ow, math.ceil(box[2] / rx) + 3), min(oh, math.ceil(box[3] / ry) + 3)
        part = lay.resize((j1 - j0, i1 - i0), Image.BILINEAR, box=(j0 * rx, i0 * ry, j1 * rx, i1 * ry))
        img.alpha_composite(part, (int(cxm - cxm * s) + j0, int(cym - cym * s) + i0))
        return
    if len(_BUBBLE_CACHE) > 256:
        _BUBBLE_CACHE.clear()
    _BUBBLE_CACHE[ck] = (lay.crop(box), box)
    img.alpha_composite(_BUBBLE_CACHE[ck][0], box[:2])


def render(scenes, lines, durs, out_path, period, head="상따도감 주간 사건파일", only_times=None):
    """scenes[i]: 줄 i에서 쓸 dict(section, stage=callable(t_scene)->RGBA, memo=list, key).
    only_times 를 주면 영상을 만들지 않고 그 시각의 정지 화면(PIL RGB) 목록만 돌려준다(화면 검수용)."""
    starts = [sum(durs[:i]) for i in range(len(durs))]
    total = sum(durs)
    base = _bg()
    key_start = {}
    for i, sc in enumerate(scenes):
        key_start.setdefault(sc["key"], starts[i])

    stage_cache = {}                       # 무대 레이어(배경+탭+카드+메모+고지) — 카드·메모가 멈춘 동안 재사용

    def make(t, li, faces):
        ln, sc = lines[li], scenes[li]
        lt = t - starts[li]
        ts = t - key_start[sc["key"]]
        card = sc["stage"](ts)
        cp = _ease(ts / 0.2)
        mitems = None
        if sc.get("memo") is not None:     # 등장 시각 = 그 항목이 붙은 대사 줄의 시작
            mitems = [(a, b, c, starts[k]) for a, b, c, k in sc["memo"]]
        skey = None
        if cp >= 0.999 and any(card is v for v in _SETTLE_CACHE.values()):
            mstate = None if mitems is None else tuple(t >= at + 0.25 if t >= at else None for *_, at in mitems)
            if mstate is None or all(x is not False for x in mstate):
                skey = (sc.get("section"), id(card), repr(mitems), mstate)
        if skey is not None and skey in stage_cache:
            frame = stage_cache[skey].copy()
        else:
            frame = base.copy()
            _tabs(frame, sc.get("section"), period, head)
            if cp < 0.999:
                s = 0.95 + 0.05 * cp
                c2 = card.resize((int(card.width * s), int(card.height * s)), Image.BILINEAR)
                frame.alpha_composite(c2, (STAGE[0] + (card.width - c2.width) // 2, STAGE[1] + (card.height - c2.height) // 2))
            else:
                frame.alpha_composite(card, STAGE[:2])
            if mitems is not None:
                memo(frame, mitems, t)
            ImageDraw.Draw(frame).text((1880, 96), "투자 판단의 책임은 본인에게 있습니다", font=F(24), fill=(120, 128, 155), anchor="rm")
            if skey is not None:
                stage_cache.clear()
                stage_cache[skey] = frame.copy()
        for who in ("ant", "owl"):
            spk = who == ln["who"]
            im = D.char_img(who, faces[who], dim=not spk, h=330 if who == "ant" else 350)
            bob = 0
            if spk:
                pop = 1 + 0.08 * max(0.0, 1 - lt / 0.2)
                bob = -abs(math.sin(lt * math.pi * 3.4)) * 10 if lt < durs[li] - 0.15 else 0
                if pop > 1.001:
                    im = im.resize((int(im.width * pop), int(im.height * pop)), Image.BILINEAR)
            frame.alpha_composite(im, (int(POSX[who] - im.width / 2), int(FEET - im.height + bob)))
        bubble(frame, ln, lt)
        return frame

    if only_times is not None:
        shots = []
        for t in only_times:
            li = max(i for i in range(len(starts)) if starts[i] <= t)
            faces = {"ant": "base", "owl": "base"}
            for j in range(li + 1):
                faces[lines[j]["who"]] = lines[j]["face"]
            shots.append(make(t, li, faces).convert("RGB"))
        return shots

    cmd = [clip_auto.FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    faces = {"ant": "base", "owl": "base"}
    li = 0
    for fi in range(int(math.ceil(total * FPS))):
        t = fi / FPS
        while li + 1 < len(lines) and t >= starts[li + 1]:
            li += 1
        faces[lines[li]["who"]] = lines[li]["face"]
        proc.stdin.write(make(t, li, faces).tobytes("raw", "RGB"))     # convert("RGB").tobytes() 와 같은 바이트, 변환 1번 생략
    proc.stdin.close()
    proc.wait()
    ev, prev = [], None
    for i, sc in enumerate(scenes):
        if sc["key"] != prev:
            ev.append((starts[i], "whoosh"))
            if sc["key"].startswith("stamp"):
                ev.append((starts[i] + 0.5, "thud"))
            if sc["key"].startswith("tally"):
                ev.append((starts[i] + 0.8, "ding"))
        prev = sc["key"]
    return ev, total


# ── 일요일 예고용 카드 (2026-11-01) ───────────────────────
GREEN = (90, 200, 140)
PINK = (255, 140, 190)
BLUE = (120, 190, 255)
ORANGE = (255, 170, 80)
KIND_COL = {"us": BLUE, "macro": YEL, "ir": GREEN, "ipo": PINK, "pay": ORANGE}


@_settles(lambda rows, label, base_idx, base_label: 1.1)
def card_index(rows, t, label="코스피 종가", base_idx=1, base_label="전주 금요일"):
    """rows: [(날짜 'YYYY-MM-DD', 종가, 등락률%)] — 거래소 공식 종가만 넣는다."""
    p, d = _panel(STAGE)
    d.text((650, 52), label, font=F(46), fill=YEL, anchor="mm")
    x0, x1, y0, y1 = 120, 1040, 190, 560
    lo = min(r[1] for r in rows)
    hi = max(r[1] for r in rows)
    span = (hi - lo) or 1
    n = len(rows)
    X = lambda i: x0 + (x1 - x0) * i / (n - 1)  # noqa: E731
    Y = lambda v: y1 - (v - lo) / span * (y1 - y0)  # noqa: E731
    peak = max(range(base_idx + 1, n - 1), key=lambda i: abs(rows[i][2]), default=None)   # 가장 크게 움직인 날
    e = _ease(t / 1.1)
    shown = 1 + (n - 1) * e
    pts = []
    for i in range(n):
        if i <= shown:
            pts.append((X(i), Y(rows[i][1])))
        elif i - 1 < shown:
            f = shown - (i - 1)
            pts.append((X(i - 1) + (X(i) - X(i - 1)) * f, Y(rows[i - 1][1]) + (Y(rows[i][1]) - Y(rows[i - 1][1])) * f))
    if len(pts) > 1:
        area = Image.new("RGBA", p.size, (0, 0, 0, 0))
        ImageDraw.Draw(area).polygon(pts + [(pts[-1][0], y1 + 20), (pts[0][0], y1 + 20)], fill=(255, 214, 40, 36))
        p.alpha_composite(area)
        d = ImageDraw.Draw(p)
        d.line(pts, fill=YEL, width=8, joint="curve")
    for i, (ds, cl, rt) in enumerate(rows):
        if i > shown:
            break
        up = rt >= 0
        d.ellipse((X(i) - 11, Y(cl) - 11, X(i) + 11, Y(cl) + 11), fill=UP if up else DOWN, outline=WHITE, width=3)
        d.text((X(i), y1 + 52), f"{int(ds[5:7])}/{int(ds[8:10])}", font=F(28), fill=(150, 158, 185), anchor="mm")
        if e > 0.9 and i in (base_idx, peak, n - 1):
            col_ = UP if rt >= 0 else DOWN
            if i == n - 1:                       # 마지막 점은 오른쪽에 적는다(선과 겹치지 않게)
                d.text((X(i) + 30, Y(cl) - 16), f"{cl:,.2f}", font=F(36, num=True), fill=WHITE, anchor="lm")
                d.text((X(i) + 30, Y(cl) + 24), f"{rt:+.2f}%", font=F(32, num=True), fill=col_, anchor="lm")
            elif i == base_idx:                          # 한 주의 기준점
                if base_label:
                    d.text((X(i), Y(cl) - 74), base_label, font=F(26), fill=(150, 158, 185), anchor="mm")
                d.text((X(i), Y(cl) - 40), f"{cl:,.2f}", font=F(32, num=True), fill=WHITE, anchor="mm")
            else:
                d.text((X(i), Y(cl) - 70), f"{cl:,.2f}", font=F(36, num=True), fill=WHITE, anchor="mm")
                d.text((X(i), Y(cl) - 34), f"{rt:+.2f}%", font=F(32, num=True), fill=col_, anchor="mm")
    return p


@_settles(lambda days, focus, head: 0.3 + 0.08 * max(0, len(days) - 1))
def card_calendar(days, focus, t, head="이번 주 일정표"):
    """days: [(요일, '11/2', [(kind, text), ...]) ×5]. focus: 강조할 열 index 또는 None."""
    p, d = _panel(STAGE)
    d.text((650, 44), head, font=F(46), fill=YEL, anchor="mm")
    cw, gap, x0, y0 = 240, 10, 30, 90
    for i, (wd, dt, evs) in enumerate(days):
        e = _ease((t - i * 0.08) / 0.3)
        if e <= 0:
            continue
        x = x0 + i * (cw + gap)
        on = focus is None or focus == i
        a = 255 if on else 90
        col = Image.new("RGBA", (cw, 560), (0, 0, 0, 0))
        cd = ImageDraw.Draw(col)
        cd.rounded_rectangle((0, 0, cw - 1, 559), radius=22, fill=(30, 36, 58, a), outline=(YEL if focus == i else LINE) + (a,), width=5 if focus == i else 2)
        cd.rounded_rectangle((0, 0, cw - 1, 76), radius=22, fill=(YEL if focus == i else (52, 62, 92)) + (a,))
        cd.text((cw / 2, 38), f"{wd} {dt}", font=F(36), fill=(INK if focus == i else WHITE) + (a,), anchor="mm")
        yy = 92
        for kind, text in evs[:4]:
            f = F(28)
            if max(f.getlength(w_) for w_ in text.split(" ")) > cw - 48:
                f = F(24)                       # 긴 이름(영광와이케이엠씨)이 글자 단위로 끊기지 않게
            lines = D._wrap(text, f, cw - 44)[:3]
            h = 18 + 34 * len(lines)
            cd.rounded_rectangle((10, yy, cw - 10, yy + h), radius=12, fill=(44, 52, 80, a))
            cd.rounded_rectangle((10, yy, 20, yy + h), radius=5, fill=KIND_COL[kind] + (a,))
            for k, ln_ in enumerate(lines):
                cd.text((30, yy + 9 + 34 * k + 17), ln_, font=f, fill=WHITE + (a,), anchor="lm")
            yy += h + 10
        p.alpha_composite(col, (x, y0 + int((1 - e) * 30)))
    d = ImageDraw.Draw(p)
    lx = 40
    for kind, nm in (("us", "미국 실적"), ("macro", "경제 일정"), ("ir", "기업설명회"), ("ipo", "공모주 청약"), ("pay", "납입·상장")):
        d.rounded_rectangle((lx, 660, lx + 18, 678), radius=4, fill=KIND_COL[kind])
        d.text((lx + 28, 669), nm, font=F(26), fill=(170, 178, 205), anchor="lm")
        lx += 28 + F(26).getlength(nm) + 40
    return p


@_settles(lambda rows: 0.5 + 0.12 * max(0, len(rows) - 1))
def card_ipo(rows, t):
    """rows: [(종목, 청약일, 공모가 문자열, 확정여부, 주간사)]"""
    p, d = _panel(STAGE)
    d.text((650, 52), f"이번 주 공모주 청약 {len(rows)}곳", font=F(52), fill=YEL, anchor="mm")
    hx = [60, 380, 700, 1010]
    for x, h_ in zip(hx, ["종목", "청약일", "공모가(원)", "주간사"]):
        d.text((x, 118), h_, font=F(28), fill=(150, 158, 185), anchor="lm")
    y = 150
    for i, (nm, dt, price, fixed, br) in enumerate(rows):
        e = _ease((t - 0.2 - i * 0.12) / 0.3)
        if e <= 0:
            continue
        yy = y + i * 82 + int((1 - e) * 30)
        d.rounded_rectangle((30, yy, 1270, yy + 72), radius=16, fill=(34, 40, 62), outline=LINE, width=2)
        d.text((60, yy + 36), nm, font=F(38), fill=WHITE, anchor="lm")
        d.text((380, yy + 36), dt, font=F(36, num=True), fill=PINK, anchor="lm")
        d.text((700, yy + 36), price, font=F(36, num=True), fill=YEL if fixed else WHITE, anchor="lm")
        if fixed:
            d.rounded_rectangle((926, yy + 20, 986, yy + 52), radius=10, fill=YEL)
            d.text((956, yy + 36), "확정", font=F(24), fill=INK, anchor="mm")
        d.text((1010, yy + 36), br, font=F(26), fill=(190, 196, 218), anchor="lm")
    d.text((650, 664), "※ 확정 표시가 없는 곳은 희망 공모가 범위 (공모가 확정 전)", font=F(26), fill=(130, 138, 165), anchor="mm")
    return p


@_settles(lambda head, big, sub, nodes: max(0.6, 0.6 + 0.35 * max(0, len(nodes) - 1)))
def card_timeline(head, big, sub, nodes, t):
    """nodes: [(날짜, 설명, 색)]"""
    p, d = _panel(STAGE)
    d.text((650, 60), head, font=F(48), fill=YEL, anchor="mm")
    e = _ease(t / 0.6)
    d.text((650, 190), big, font=F(104, num=True), fill=WHITE, anchor="mm")
    d.text((650, 290), sub, font=F(36), fill=(190, 196, 218), anchor="mm")
    n = len(nodes)
    xs = [200 + i * (900 / (n - 1)) for i in range(n)]
    d.line((xs[0], 480, xs[0] + (xs[-1] - xs[0]) * e, 480), fill=(80, 90, 125), width=8)
    for i, (dt, desc, col) in enumerate(nodes):
        ne = _ease((t - 0.3 - i * 0.35) / 0.3)
        if ne <= 0:
            continue
        r_ = 24 * ne
        d.ellipse((xs[i] - r_, 480 - r_, xs[i] + r_, 480 + r_), fill=col, outline=WHITE, width=4)
        d.text((xs[i], 415), dt, font=F(42, num=True), fill=col, anchor="mm")
        for k, ln_ in enumerate(D._wrap(desc, F(32), 300)[:3]):
            d.text((xs[i], 548 + k * 40), ln_, font=F(32), fill=WHITE, anchor="mm")
    return p


@_settles(lambda head, items: 0.3 + 0.15 * max(0, min(len(items), 3) - 1))
def card_news(head, items, t):
    """items: [(언론사, 제목)] — 보도는 반드시 언론사를 붙여 보여준다. 제목이 길면 두 줄로 나눠 상자 안에 넣는다."""
    p, d = _panel(STAGE)
    d.text((650, 60), head, font=F(54), fill=YEL, anchor="mm")
    y = 130
    for i, (office, title) in enumerate(items[:3]):
        e = _ease((t - i * 0.15) / 0.3)
        if e <= 0:
            break
        f_ = F(38)
        lines_ = D._wrap(title, f_, 1140)
        if len(lines_) > 1:
            f_ = F(34)
            lines_ = D._wrap(title, f_, 1140)
        h = 78 + (f_.size + 6) * len(lines_[:2])
        yy = y + int((1 - e) * 40)
        d.rounded_rectangle((40, yy, 1260, yy + h), radius=18, fill=(34, 40, 62), outline=LINE, width=2)
        d.rounded_rectangle((64, yy + 14, 64 + F(26).getlength(office) + 28, yy + 50), radius=12, fill=(70, 78, 104))
        d.text((78, yy + 32), office, font=F(26), fill=WHITE, anchor="lm")
        for k, ln_ in enumerate(lines_[:2]):
            d.text((66, yy + 76 + k * (f_.size + 6)), ln_, font=f_, fill=WHITE, anchor="lm")
        y += h + 14
    return p
