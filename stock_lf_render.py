# -*- coding: utf-8 -*-
"""상따도감 롱폼(16:9, 1920x1080) 화면 렌더러.

Shorts(1080x1920)의 stock_video.render_scene과 레이아웃이 완전히 다르다 — 세로 화면의 "위 자막 /
아래 카드"가 아니라 "위 헤더 / 중앙 시각자료 / 아래 자막"이다. 폰트는 브랜드 폰트(구미로맨스)를
큰 글씨·자막에, 숫자·표·라벨은 맑은고딕 볼드(가독성)를 쓴다.
모든 시각자료는 데이터에서 직접 그린다(스톡사진·캡처 없음 — 저작권·일관성).
"""
import os

from PIL import Image, ImageDraw, ImageFont

import clip_auto
import hotissue_video as hv
import stock_video as sv

W, H = 1920, 1080
BG = (10, 11, 14)
PANEL = (22, 24, 30)
LINE = (58, 64, 78)
ACCENT = (255, 214, 40)
GREEN = (80, 210, 140)
RED = (235, 100, 100)
WHITE = (240, 242, 248)
GREY = (150, 158, 176)
DIM = (96, 102, 118)

PX0, PY0, PX1, PY1 = 80, 168, W - 80, 800           # 시각자료 패널
SUB_Y0, SUB_Y1 = 822, 1030                            # 자막 영역

F_BRAND = sv.FONT_BOLD
F_TEXT = r"C:\Windows\Fonts\malgunbd.ttf"
F_TEXT_R = r"C:\Windows\Fonts\malgun.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def _panel(d, box=(PX0, PY0, PX1, PY1), fill=PANEL):
    d.rounded_rectangle(box, radius=28, fill=fill, outline=LINE, width=3)


def _t(d, xy, text, size, fill=WHITE, anchor="la", path=F_TEXT):
    d.text(xy, str(text), font=font(path, size), fill=fill, anchor=anchor)


def _fit(text, path, max_w, start, minimum=22):
    size = start
    while size > minimum:
        if font(path, size).getlength(text) <= max_w:
            return size
        size -= 2
    return minimum


_ROWS = []      # 이번 프레임의 '항목 상자' 목록 — focus 강조(나머지 어둡게)에 쓴다


def _reg(box):
    _ROWS.append(tuple(int(v) for v in box))


def pct(v, digits=2, plus=True):
    s = f"{v:+.{digits}f}%" if plus else f"{v:.{digits}f}%"
    return s


def _col(v):
    return RED if v > 0 else (GREEN if v < 0 else GREY)    # 한국식: 상승=빨강, 하락=파랑… 아래 참조


# ★한국 증시 색 관례는 상승=빨강·하락=파랑이지만, Shorts의 캔들차트는 상승=녹색·하락=빨강으로 이미
# 나갔다(stock_video.render_chart_card). 같은 채널에서 색 의미가 뒤집히면 혼란이라 여기서도 그
# 규칙(상승=녹색, 하락=빨강)을 그대로 따른다.
def up_down_color(v):
    return GREEN if v > 0 else (RED if v < 0 else GREY)


# ─────────────────────────────────────────────────────────
# 공통 프레임(헤더·자막·진행바·면책)
# ─────────────────────────────────────────────────────────
def header(d, section, badge=None, badge_color=GREY, chapter=None):
    _t(d, (80, 44), section, 62, ACCENT, path=F_BRAND)
    if badge:
        bw = font(F_TEXT, 34).getlength(badge) + 56
        x1 = W - 80
        d.rounded_rectangle((x1 - bw, 52, x1, 112), radius=30, fill=(34, 37, 46), outline=badge_color, width=3)
        _t(d, (x1 - bw / 2, 82), badge, 34, badge_color, anchor="mm")
    if chapter:
        _t(d, (80, 116), chapter, 26, DIM, path=F_TEXT_R)


def subtitle(d, text):
    max_w = W - 220
    size = 64
    while size >= 44:
        f = font(F_BRAND, size)
        lines = clip_auto.wrap_text(text, f, max_w)
        if len(lines) <= 2:
            break
        size -= 3
    line_h = size + 16
    block = line_h * len(lines)
    y = SUB_Y0 + (SUB_Y1 - SUB_Y0 - block) / 2
    for ln in lines:
        hv._draw_outlined(d, W / 2, y, ln, f, WHITE, max(5, size // 12), anchor="ma")
        y += line_h


def footer(d, progress):
    _t(d, (W / 2, 1052), "※ 투자 조언 아님 · 공시 기반 정리 · 투자 판단의 책임은 본인에게 있습니다", 24, DIM,
       anchor="mm", path=F_TEXT_R)
    d.rectangle((0, H - 8, W, H), fill=(28, 30, 38))
    d.rectangle((0, H - 8, int(W * max(0.0, min(1.0, progress))), H), fill=ACCENT)


# ─────────────────────────────────────────────────────────
# 시각자료들
# ─────────────────────────────────────────────────────────
def v_bignum(d, data):
    """가운데에 큰 문구/숫자. data: {big, label, sub}"""
    _panel(d)
    big = data["big"]
    size = _fit(big, F_BRAND, PX1 - PX0 - 160, 250, 90)
    _t(d, (W / 2, 430), big, size, data.get("color", ACCENT), anchor="mm", path=F_BRAND)
    if data.get("label"):
        _t(d, (W / 2, 610), data["label"], 54, WHITE, anchor="mm")
    if data.get("sub"):
        _t(d, (W / 2, 700), data["sub"], 36, GREY, anchor="mm", path=F_TEXT_R)


def v_stats(d, data):
    """타일 3~4개. data: {title, tiles:[{label, value, sub, color}]}"""
    _panel(d)
    if data.get("title"):
        _t(d, (PX0 + 50, PY0 + 40), data["title"], 40, GREY)
    tiles = data["tiles"]
    n = len(tiles)
    gap = 36
    tw = (PX1 - PX0 - 100 - gap * (n - 1)) / n
    x = PX0 + 50
    for t in tiles:
        box = (x, PY0 + 120, x + tw, PY1 - 50)
        _reg(box)
        d.rounded_rectangle(box, radius=22, fill=(30, 33, 42), outline=LINE, width=2)
        _t(d, (x + tw / 2, PY0 + 175), t["label"], 36, GREY, anchor="mm")
        vs = _fit(t["value"], F_BRAND, tw - 50, 120, 50)
        _t(d, (x + tw / 2, PY0 + 330), t["value"], vs, t.get("color", WHITE), anchor="mm", path=F_BRAND)
        if t.get("sub"):
            _t(d, (x + tw / 2, PY0 + 470), t["sub"], 32, GREY, anchor="mm", path=F_TEXT_R)
        x += tw + gap


def v_chart(d, data):
    """캔들 + 거래량 + 우측 요약. data: {rows, event_idx, title, callout, side:[(label,value,color)]}"""
    _panel(d)
    rows = data["rows"]
    ei = data["event_idx"]
    n = len(rows)
    _t(d, (PX0 + 50, PY0 + 36), data["title"], 38, GREY)
    px0, px1 = PX0 + 60, PX0 + 1180
    top, bot = PY0 + 120, PY0 + 470
    vtop, vbot = PY0 + 500, PY1 - 40
    hi = max(r["high"] for r in rows)
    lo = min(r["low"] for r in rows)
    span = (hi - lo) or 1
    y = lambda v: bot - (v - lo) / span * (bot - top)
    for i in range(4):
        gy = top + (bot - top) * i / 3
        d.line([(px0, gy), (px1, gy)], fill=(40, 44, 54), width=1)
        _t(d, (px1 + 8, gy), f"{lo + span * (3 - i) / 3:,.0f}", 22, DIM, anchor="lm", path=F_TEXT_R)
    slot = (px1 - px0) / n
    bw = slot * 0.56
    vmax = max(r["vol"] for r in rows) or 1
    for i, r in enumerate(rows):
        cx = px0 + slot * i + slot / 2
        is_ev = i == ei
        up = r["close"] >= r["open"]
        c = ACCENT if is_ev else (GREEN if up else RED)
        d.line([(cx, y(r["high"])), (cx, y(r["low"]))], fill=c, width=3)
        tb, bb = sorted([y(r["open"]), y(r["close"])])
        d.rectangle([cx - bw / 2, tb, cx + bw / 2, max(bb, tb + 3)], fill=c)
        vh = (r["vol"] / vmax) * (vbot - vtop)
        d.rectangle([cx - bw / 2, vbot - vh, cx + bw / 2, vbot], fill=(ACCENT if is_ev else (70, 76, 92)))
    if data.get("callout"):
        cx = px0 + slot * ei + slot / 2
        cy = y(rows[ei]["high"]) - 14
        tw = font(F_TEXT, 30).getlength(data["callout"]) + 36
        bx0 = min(max(cx - tw / 2, px0), px1 - tw)
        by0 = max(cy - 58, top - 30)
        d.rounded_rectangle((bx0, by0, bx0 + tw, by0 + 48), radius=16, fill=(48, 42, 14), outline=ACCENT, width=2)
        _t(d, (bx0 + tw / 2, by0 + 24), data["callout"], 30, ACCENT, anchor="mm")
    sx = PX0 + 1290
    sy = PY0 + 120
    for label, value, color in data.get("side", []):
        d.rounded_rectangle((sx, sy, PX1 - 50, sy + 130), radius=18, fill=(30, 33, 42), outline=LINE, width=2)
        _t(d, (sx + 28, sy + 24), label, 26, GREY, path=F_TEXT_R)
        vs = _fit(value, F_BRAND, PX1 - 50 - sx - 56, 54, 32)
        _t(d, (sx + 28, sy + 92), value, vs, color, anchor="lm", path=F_BRAND)
        sy += 150


def v_disclosure(d, data):
    """DART 조회 결과 카드. data: {query, items:[{date,title}], footer}. items 비면 '0건' 화면."""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 40), "DART 전자공시 조회", 40, GREY)
    _t(d, (PX1 - 50, PY0 + 44), data.get("query", ""), 32, DIM, anchor="ra", path=F_TEXT_R)
    items = data.get("items", [])
    if not items:
        _t(d, (W / 2, 430), "0건", 260, RED, anchor="mm", path=F_BRAND)
        _t(d, (W / 2, 620), data.get("empty_label", "해당 기간 공시 없음"), 52, WHITE, anchor="mm")
        _t(d, (W / 2, 705), data.get("footer", ""), 32, GREY, anchor="mm", path=F_TEXT_R)
        return
    y = PY0 + 100
    for it in items[:5]:
        _reg((PX0 + 50, y, PX1 - 50, y + 76))
        d.rounded_rectangle((PX0 + 50, y, PX1 - 50, y + 76), radius=16, fill=(30, 33, 42), outline=LINE, width=2)
        _t(d, (PX0 + 80, y + 38), it["date"], 32, ACCENT, anchor="lm")
        ts = _fit(it["title"], F_TEXT, PX1 - PX0 - 460, 38, 26)
        _t(d, (PX0 + 300, y + 38), it["title"], ts, WHITE, anchor="lm")
        y += 88
    if data.get("footer"):
        _t(d, (PX0 + 50, PY1 - 32), data["footer"], 30, GREY, anchor="lm", path=F_TEXT_R)


def v_contract(d, data):
    """계약 공시 세부. data: {title, rows:[(label,value)], note}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 36), data["title"], 38, ACCENT)
    y = PY0 + 110
    for label, value, big in data["rows"]:
        h = 84 if big else 68
        _reg((PX0 + 50, y, PX1 - 50, y + h))
        d.rounded_rectangle((PX0 + 50, y, PX1 - 50, y + h), radius=14, fill=(30, 33, 42), outline=LINE, width=2)
        _t(d, (PX0 + 80, y + h / 2), label, 30, GREY, anchor="lm", path=F_TEXT_R)
        vs = _fit(value, F_BRAND if big else F_TEXT, PX1 - PX0 - 640, 56 if big else 36, 24)
        _t(d, (PX0 + 470, y + h / 2), value, vs, ACCENT if big else WHITE, anchor="lm",
           path=F_BRAND if big else F_TEXT)
        y += h + 10
    if data.get("note"):
        _t(d, (PX0 + 50, PY1 - 34), data["note"], 27, GREY, anchor="lm", path=F_TEXT_R)


def v_news(d, data):
    """뉴스 헤드라인 카드. data: {title, items:[{office,title,time,tag}]}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 40), data["title"], 40, GREY)
    y = PY0 + 120
    for it in data["items"][:3]:
        _reg((PX0 + 50, y, PX1 - 50, y + 150))
        d.rounded_rectangle((PX0 + 50, y, PX1 - 50, y + 150), radius=18, fill=(30, 33, 42), outline=LINE, width=2)
        chip = it["office"]
        cw = font(F_TEXT, 28).getlength(chip) + 36
        d.rounded_rectangle((PX0 + 80, y + 22, PX0 + 80 + cw, y + 66), radius=20, fill=(52, 56, 70))
        _t(d, (PX0 + 80 + cw / 2, y + 44), chip, 28, WHITE, anchor="mm")
        _t(d, (PX0 + 110 + cw, y + 44), it.get("time", ""), 26, DIM, anchor="lm", path=F_TEXT_R)
        if it.get("tag"):
            tc = it.get("tag_color", GREY)
            tw = font(F_TEXT, 26).getlength(it["tag"]) + 30
            d.rounded_rectangle((PX1 - 80 - tw, y + 24, PX1 - 80, y + 64), radius=18, outline=tc, width=2)
            _t(d, (PX1 - 80 - tw / 2, y + 44), it["tag"], 26, tc, anchor="mm")
        lines = clip_auto.wrap_text(it["title"], font(F_TEXT, 36), PX1 - PX0 - 220)[:2]
        for j, ln in enumerate(lines):
            _t(d, (PX0 + 80, y + 82 + j * 44), ln, 36, WHITE, anchor="la")
        y += 170


def v_table(d, data):
    """이번 주 종목 표. data: {title, cols:[..], rows:[[..]], colors: 행별 열 색}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 34), data["title"], 38, GREY)
    xs = data["xs"]
    hy = PY0 + 100
    for x, c in zip(xs, data["cols"]):
        _t(d, (PX0 + x, hy), c, 30, DIM)
    d.line([(PX0 + 40, hy + 42), (PX1 - 40, hy + 42)], fill=LINE, width=2)
    y = hy + 62
    rh = min(88, (PY1 - y - 10) / max(1, len(data["rows"])))    # 행이 많으면(6~7개) 간격을 줄여 패널 안에 넣는다
    for ri, row in enumerate(data["rows"]):
        _reg((PX0 + 30, y - 8, PX1 - 30, y + rh - 18))
        if data.get("hl") == ri:
            d.rounded_rectangle((PX0 + 30, y - 8, PX1 - 30, y + rh - 18), radius=14, fill=(40, 44, 34))
        for ci, (x, cell) in enumerate(zip(xs, row)):
            col = data["colors"][ri][ci] if data.get("colors") else WHITE
            _t(d, (PX0 + x, y + rh * 0.3), cell, (36 if ci else 40) if rh >= 80 else (32 if ci else 36), col, anchor="lm")
        y += rh


def v_followup(d, data):
    """이벤트일 이후 종가 흐름. data: {title, points:[(label, close, ratio)], summary, sub}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 36), data["title"], 38, GREY)
    pts = data["points"]
    n = len(pts)
    x0, x1 = PX0 + 200, PX1 - 200
    top, bot = PY0 + 170, PY0 + 330
    vals = [p[1] for p in pts]
    hi, lo = max(vals), min(vals)
    span = (hi - lo) or 1
    xy = []
    for i, p in enumerate(pts):
        x = x0 + (x1 - x0) * (i / max(1, n - 1))
        y = bot - (p[1] - lo) / span * (bot - top)
        xy.append((x, y))
    if n > 1:
        d.line(xy, fill=ACCENT, width=6)
    for (x, y), p in zip(xy, pts):
        _reg((x - 110, top - 50, x + 110, bot + 130))
        d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=ACCENT)
        _t(d, (x, bot + 50), p[0], 30, GREY, anchor="mm", path=F_TEXT_R)
        if p[2] is not None:
            _t(d, (x, bot + 100), pct(p[2]), 40, up_down_color(p[2]), anchor="mm")
        _t(d, (x, y - 36), f"{p[1]:,.0f}", 28, WHITE, anchor="mm", path=F_TEXT_R)
    _t(d, (W / 2, PY1 - 110), data["summary"], _fit(data["summary"], F_BRAND, 1500, 76, 44),
       data.get("summary_color", ACCENT), anchor="mm", path=F_BRAND)
    if data.get("sub"):
        _t(d, (W / 2, PY1 - 46), data["sub"], 28, GREY, anchor="mm", path=F_TEXT_R)


def v_stamp(d, data):
    """O/X 판정. data: {mark:'O'|'X', question, answer}"""
    _panel(d)
    mark = data["mark"]
    color = GREEN if mark == "O" else (ACCENT if mark == "△" else RED)
    d.ellipse((W / 2 - 200 - 380, 260, W / 2 + 200 - 380, 660), outline=color, width=16)
    if mark == "△":      # 폰트에 △ 글리프가 없을 수 있어 직접 그린다
        cx, cy = W / 2 - 380, 470
        d.polygon([(cx, cy - 110), (cx + 120, cy + 90), (cx - 120, cy + 90)], outline=color, width=16)
    elif mark == "O":
        d.ellipse((W / 2 - 380 - 105, 365, W / 2 - 380 + 105, 575), outline=color, width=30)
    else:
        _t(d, (W / 2 - 380, 460), mark, 260, color, anchor="mm", path=F_BRAND)
    _t(d, (W / 2 - 60, 380), data["question"], 44, GREY, anchor="lm", path=F_TEXT_R)
    lines = clip_auto.wrap_text(data["answer"], font(F_BRAND, 66), 900)[:3]
    for i, ln in enumerate(lines):
        _t(d, (W / 2 - 60, 470 + i * 84), ln, 66, WHITE, anchor="lm", path=F_BRAND)


def v_bullets(d, data):
    """항목 나열. data: {title, items:[str], numbered}. 항목 수에 맞춰 줄 간격·글자 크기를 줄여 패널 안에 넣는다."""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 40), data["title"], 42, ACCENT)
    items = data["items"][:5]
    avail = PY1 - (PY0 + 130) - 20
    size = 44
    while True:
        wrapped = [clip_auto.wrap_text(it, font(F_TEXT, size), PX1 - PX0 - 260)[:2] for it in items]
        need = sum((size + 44) if len(w) == 1 else (2 * size + 58) for w in wrapped)
        if need <= avail or size <= 30:
            break
        size -= 2
    extra = min(44, max(0, (avail - need) / max(1, len(items))))
    y = PY0 + 130
    for i, (it, lines) in enumerate(zip(items, wrapped)):
        h = ((size + 44) if len(lines) == 1 else (2 * size + 58)) + extra
        _reg((PX0 + 50, y - 6, PX1 - 50, y + h - 10))
        r_ = size * 0.64
        d.ellipse((PX0 + 98 - r_, y + size / 2 + 6 - r_, PX0 + 98 + r_, y + size / 2 + 6 + r_), fill=ACCENT)
        _t(d, (PX0 + 98, y + size / 2 + 6), str(i + 1) if data.get("numbered", True) else "•", int(size * 0.8),
           (20, 20, 24), anchor="mm")
        for j, ln in enumerate(lines):
            _t(d, (PX0 + 160, y + j * (size + 10)), ln, size, WHITE)
        y += h


def v_market(d, data):
    """코스피 일별 등락 막대 5개. data: {title, days:[(label, ratio, close)], week}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 36), data["title"], 38, GREY)
    days = data["days"]
    n = len(days)
    base_y = PY0 + 300
    scale = 26
    slot = 210
    x0 = PX0 + 130
    d.line([(x0 - 40, base_y), (x0 + slot * n, base_y)], fill=LINE, width=2)
    for i, (lab, ratio, close) in enumerate(days):
        cx = x0 + slot * i + slot / 2
        _reg((cx - slot / 2 + 4, PY0 + 110, cx + slot / 2 - 4, base_y + 265))
        h = abs(ratio) * scale
        c = up_down_color(ratio)
        if ratio >= 0:
            d.rectangle((cx - 42, base_y - h, cx + 42, base_y), fill=c)
            _t(d, (cx, base_y - h - 32), pct(ratio), 34, c, anchor="mm")
        else:
            d.rectangle((cx - 42, base_y, cx + 42, base_y + h), fill=c)
            _t(d, (cx, base_y + h + 32), pct(ratio), 34, c, anchor="mm")
        _t(d, (cx, base_y + 200), lab, 30, GREY, anchor="mm", path=F_TEXT_R)
        _t(d, (cx, base_y + 240), f"{close:,.0f}", 26, DIM, anchor="mm", path=F_TEXT_R)
    bx = PX1 - 420
    d.rounded_rectangle((bx, PY0 + 120, PX1 - 50, PY0 + 330), radius=20, fill=(30, 33, 42), outline=LINE, width=2)
    _t(d, (bx + 30, PY0 + 165), "주간 등락 (전주 금요일 대비)", 26, GREY, path=F_TEXT_R)
    _t(d, ((bx + PX1 - 50) / 2, PY0 + 260), pct(data["week"]), 84, up_down_color(data["week"]), anchor="mm", path=F_BRAND)


def v_timeline(d, data):
    """공시·주가 타임라인. data: {title, rows:[{date, text, tag, tag_color, hl}]}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 34), data["title"], 38, GREY)
    rows = data["rows"]
    n = len(rows)
    avail = PY1 - (PY0 + 100) - 24
    rh = min(96, avail / n)
    y = PY0 + 100
    lx = PX0 + 250
    d.line([(lx, y + 10), (lx, y + rh * (n - 1) + 44)], fill=LINE, width=4)
    for r in rows:
        cy = y + rh / 2 - 6
        hl = r.get("hl")
        _reg((PX0 + 30, y - 4, PX1 - 30, y + rh - 14))
        if hl:
            d.rounded_rectangle((PX0 + 30, y - 4, PX1 - 30, y + rh - 14), radius=14, fill=(40, 42, 30))
        _t(d, (PX0 + 190, cy), r["date"], 34, ACCENT if hl else WHITE, anchor="rm")
        d.ellipse((lx - 11, cy - 11, lx + 11, cy + 11), fill=ACCENT if hl else (110, 118, 136))
        ts = _fit(r["text"], F_TEXT, PX1 - PX0 - 250 - 300, 34, 22)
        _t(d, (lx + 36, cy), r["text"], ts, WHITE, anchor="lm")
        if r.get("tag"):
            tc = r.get("tag_color", GREY)
            tw = font(F_TEXT, 28).getlength(r["tag"]) + 34
            d.rounded_rectangle((PX1 - 60 - tw, cy - 24, PX1 - 60, cy + 24), radius=20, outline=tc, width=3)
            _t(d, (PX1 - 60 - tw / 2, cy), r["tag"], 28, tc, anchor="mm")
        y += rh


def v_calendar(d, data):
    """다음 주 달력 5칸. data: {title, days:[{label, holiday, events:[(text, color)]}]}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 34), data["title"], 38, GREY)
    days = data["days"]
    n = max(1, len(days))
    gap = 18
    cw = (PX1 - PX0 - 80 - gap * (n - 1)) / n
    x = PX0 + 40
    for day in days:
        box = (x, PY0 + 100, x + cw, PY1 - 30)
        _reg(box)
        hol = day.get("holiday")
        d.rounded_rectangle(box, radius=18, fill=(40, 26, 26) if hol else (30, 33, 42),
                            outline=RED if hol else LINE, width=2)
        _t(d, (x + cw / 2, PY0 + 140), day["label"], 36, RED if hol else ACCENT, anchor="mm")
        y = PY0 + 190
        evs = day.get("events") or ([("휴장", RED)] if hol else [("—", DIM)])
        for text, col in evs[:4]:
            lines = clip_auto.wrap_text(text, font(F_TEXT, 30), cw - 36)[:3]
            for ln in lines:
                _t(d, (x + 18, y), ln, 30, col)
                y += 38
            y += 16
        x += cw + gap


def v_events(d, data):
    """일정/이벤트 목록(날짜 칩 + 제목 + 출처 태그). data: {title, items:[{date, title, detail, tag, tag_color}]}"""
    _panel(d)
    _t(d, (PX0 + 50, PY0 + 34), data["title"], 38, GREY)
    items = data["items"][:5]
    rh = min(118, (PY1 - PY0 - 110) / max(1, len(items)))
    y = PY0 + 96
    for it in items:
        box = (PX0 + 40, y, PX1 - 40, y + rh - 12)
        _reg(box)
        d.rounded_rectangle(box, radius=16, fill=(30, 33, 42), outline=LINE, width=2)
        cy = y + (rh - 12) / 2
        _t(d, (PX0 + 80, cy), it["date"], 34, ACCENT, anchor="lm")
        tx = PX0 + 330
        maxw = PX1 - PX0 - 330 - 60 - (font(F_TEXT, 26).getlength(it.get("tag", "")) + 60 if it.get("tag") else 0)
        if it.get("detail"):
            _t(d, (tx, cy - 20), it["title"], _fit(it["title"], F_TEXT, maxw, 38, 24), WHITE, anchor="lm")
            _t(d, (tx, cy + 24), it["detail"], _fit(it["detail"], F_TEXT_R, maxw, 28, 20), GREY, anchor="lm",
               path=F_TEXT_R)
        else:
            _t(d, (tx, cy), it["title"], _fit(it["title"], F_TEXT, maxw, 38, 24), WHITE, anchor="lm")
        if it.get("tag"):
            tc = it.get("tag_color", GREY)
            tw = font(F_TEXT, 26).getlength(it["tag"]) + 30
            d.rounded_rectangle((PX1 - 70 - tw, cy - 22, PX1 - 70, cy + 22), radius=18, outline=tc, width=2)
            _t(d, (PX1 - 70 - tw / 2, cy), it["tag"], 26, tc, anchor="mm")
        y += rh


def v_closing(d, data):
    d.rectangle((0, 0, W, H), fill=(0, 0, 0))
    _t(d, (W / 2, 470), data["line1"], 84, WHITE, anchor="mm", path=F_BRAND)
    _t(d, (W / 2, 610), data["line2"], 48, GREY, anchor="mm")


VISUALS = {
    "bignum": v_bignum, "stats": v_stats, "chart": v_chart, "disclosure": v_disclosure,
    "contract": v_contract, "news": v_news, "table": v_table, "followup": v_followup,
    "stamp": v_stamp, "bullets": v_bullets, "market": v_market, "timeline": v_timeline,
    "calendar": v_calendar, "events": v_events,
}


def render_frame(path, visual, sub_text, section, badge, badge_color, progress, chapter=None, focus=None, zoom=1.0):
    """visual = {"kind":..., "data":{...}} — 자막 한 단계 = 프레임 한 장.
    focus=i 이면 i번째 항목만 밝게, 나머지는 어둡게 → 같은 화면이 10초 넘게 정지하지 않게 한다."""
    _ROWS.clear()
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    if visual["kind"] == "closing":
        v_closing(d, visual["data"])
        img.save(path)
        return path
    header(d, section, badge, badge_color, chapter)
    VISUALS[visual["kind"]](d, visual["data"])
    if focus is not None and len(_ROWS) > 1:
        fi = max(0, min(len(_ROWS) - 1, focus))
        dark = Image.new("RGB", (W, H), BG)
        for i, bx in enumerate(_ROWS):
            if i != fi:
                bx = (max(0, bx[0]), max(0, bx[1]), min(W, bx[2]), min(H, bx[3]))
                img.paste(Image.blend(img.crop(bx), dark.crop(bx), 0.68), bx[:2])
        d = ImageDraw.Draw(img)
    if zoom > 1.0:      # 같은 화면이 길게 이어질 때 살짝 밀어 넣어 움직임을 준다
        pw, ph = PX1 - PX0, PY1 - PY0
        cw, ch = pw / zoom, ph / zoom
        cx0, cy0 = PX0 + (pw - cw) / 2, PY0 + (ph - ch) / 2
        crop = img.crop((int(cx0), int(cy0), int(cx0 + cw), int(cy0 + ch))).resize((pw, ph), Image.LANCZOS)
        img.paste(crop, (PX0, PY0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((PX0, PY0, PX1, PY1), radius=28, outline=LINE, width=3)
    subtitle(d, sub_text)
    footer(d, progress)
    img.save(path)
    return path
