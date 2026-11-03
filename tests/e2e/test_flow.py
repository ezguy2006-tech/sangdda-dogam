# -*- coding: utf-8 -*-
"""전체 흐름 모의 실행: build_script → lint_script → make_titles / make_chapters / make_description.
TTS 는 글자 수 비례 가짜 길이. 불변식 + 숫자 출처(대사의 모든 숫자가 입력 데이터에서 유도 가능) 속성 테스트."""
import datetime
import re

import pytest

import stock_lf_daily as DL
import stock_lf_week_auto as A
import synth

SEC_PER_CHAR, SEC_PER_LINE = 0.13, 0.4          # 타입캐스트 TC_TEMPO 1.4 기준 대략치(가짜 TTS)
SEEDS = range(12)


def fake_durs(lines):
    return [SEC_PER_LINE + SEC_PER_CHAR * len(A.re.sub(r"\s+", "", x["text"])) for x in lines]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """수집 함수 중 대본 단계에서 부르는 것(뉴스 검색·잠정실적 원문)을 합성 데이터로."""
    monkeypatch.setattr(A, "google_news", lambda q, today, days=4, limit=2, must=None:
                        [{"office": "연합뉴스", "title": "코스피, 외국인 매도에 하락 마감"}] if "코스피" in q else [])
    monkeypatch.setattr(A, "day_earnings", lambda code, d: A.parse_earnings(synth.EARN_DOC))


# ── 불변식 ───────────────────────────────────────────────
def check_common(lines, titles, thumb, chapters, durs, desc, search_terms):
    A.lint_script(lines)                                                       # 금지어·채널 소개 시작·요청 2개 이상 → 예외
    assert not lines[0]["text"].startswith("상따도감"), lines[0]["text"]
    asks = [x["text"] for x in lines if re.search(r"댓글|구독|좋아요|알려 주세요", x["text"])]
    assert len(asks) == 1, asks                                                # 요청은 정확히 1개
    assert sum(durs) <= 300, f"추정 길이 {sum(durs):.0f}초"
    for t in titles:
        assert len(t) <= 60, t
        assert not any(w in t for w in thumb), (t, thumb)
    secs = []
    for c in chapters:
        mm, ss = c.split()[0].split(":")
        secs.append(int(mm) * 60 + int(ss))
    assert secs[0] == 0 and len(secs) >= 3, chapters
    for a, b in zip(secs, secs[1:] + [int(sum(durs))]):
        assert b - a >= 10, chapters
    first2 = "\n".join(desc.split("\n")[:2])
    assert any(s in first2 for s in search_terms), first2


def run_daily(X):
    lines, scenes = DL.build_script(X)
    durs = fake_durs(lines)
    thumb = DL.thumb_words(X)
    titles = DL.make_titles(X, thumb)
    chapters = DL.make_chapters(X, durs)
    return lines, scenes, durs, thumb, titles, chapters, DL.make_description(X, chapters)


def run_week(F):
    lines, scenes = A.build_script(F)
    durs = fake_durs(lines)
    thumb = A.thumb_words(F)
    titles, wk = A.make_titles(F, thumb)
    chapters = A.make_chapters(F, durs)
    return lines, scenes, durs, thumb, titles, chapters, A.make_description(F, wk, chapters, thumb)


@pytest.mark.parametrize("seed", SEEDS)
def test_daily_flow_invariants(seed):
    X = synth.daily_X(seed)
    lines, scenes, durs, thumb, titles, chapters, desc = run_daily(X)
    assert len(lines) == len(scenes)
    check_common(lines, titles, thumb, chapters, durs, desc, ["장 마감", "코스피"])


@pytest.mark.parametrize("seed", SEEDS)
def test_week_flow_invariants(seed):
    F = synth.week_F(seed)
    lines, scenes, durs, thumb, titles, chapters, desc = run_week(F)
    assert len(lines) == len(scenes)
    assert sum(durs) >= A.MIN_SEC
    check_common(lines, titles, thumb, chapters, durs, desc, ["증시 일정"])


# ── 숫자 출처 ────────────────────────────────────────────
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _variants(v, out):
    if isinstance(v, bool):
        return
    if isinstance(v, (int, float)):
        a = abs(float(v))
        out |= {a, float(int(a)), round(a), round(a, 1), round(a, 2)}
        if a >= 5e7:                                  # won(): 억 단위 사사오입 → 조·억
            eok = (int(a) + 50_000_000) // 100_000_000
            out |= {float(eok), float(eok // 10000), float(eok % 10000)}
    elif isinstance(v, datetime.date):
        out |= {float(v.year), float(v.month), float(v.day)}
    elif isinstance(v, str):
        for n in NUM.findall(v):
            out.add(float(n.replace(",", "")))
        m = re.fullmatch(r"(20\d\d)-(\d\d)-(\d\d)", v) or re.fullmatch(r"(20\d\d)(\d\d)(\d\d)", v)
        if m:
            out |= {float(int(g)) for g in m.groups()}
    elif isinstance(v, dict):
        for x in v.values():
            _variants(x, out)
    elif isinstance(v, (list, tuple, set)):
        out.add(float(len(v)))
        for x in v:
            _variants(x, out)
    return out


def allowed_numbers(data, derived=()):
    out = set()
    _variants(data, out)
    for v in derived:
        _variants(v, out)
    return out


def unexplained(lines, allowed):
    bad = []
    for x in lines:
        for n in NUM.findall(x["text"]):
            if float(n.replace(",", "")) not in allowed:
                bad.append((n, x["text"]))
    return bad


def daily_derived(X):
    rows = X["kospi"]
    dn = sum(1 for r in rows if r[2] < 0)
    d = [dn, len(rows) - dn]
    for m in X["movers"]:
        if m.get("high52"):
            d.append((1 - m["price"] / m["high52"]) * 100)          # 52주 고점 대비(%)
    er = A.parse_earnings(synth.EARN_DOC)
    d += [er["rev"], er["op"], 52]                                   # 52 = '52주 최고가' 고정 문구
    return d


@pytest.mark.parametrize("seed", SEEDS)
def test_daily_numbers_come_from_data(seed):
    X = synth.daily_X(seed)
    lines = DL.build_script(X)[0]
    bad = unexplained(lines, allowed_numbers(X, daily_derived(X)))
    assert not bad, bad


@pytest.mark.parametrize("seed", SEEDS)
def test_week_numbers_come_from_data(seed):
    F = synth.week_F(seed)
    lines = A.build_script(F)[0]
    total_items = sum(len(v) for v in A.calendar_items(F).values())
    bad = unexplained(lines, allowed_numbers(F, [total_items, 200]))        # 200 = '코스피200' 고유명사
    assert not bad, bad


def test_unexplained_detector_catches_invented_number():
    X = synth.daily_X(0)
    lines = DL.build_script(X)[0] + [{"who": "owl", "face": "base", "text": "내일은 37.77% 오를 수 있습니다."}]
    assert unexplained(lines, allowed_numbers(X, daily_derived(X)))
