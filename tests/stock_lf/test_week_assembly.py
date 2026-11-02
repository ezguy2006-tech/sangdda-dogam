# -*- coding: utf-8 -*-
"""주간 일정표 조립: calendar_items → build_script → lint_script → make_titles / make_chapters.
F 는 collect() 결과 모양을 흉내 낸 합성 dict(네트워크 없음). 대사 길이는 글자 수 비례 가짜 TTS 길이."""
import copy
import datetime
import re

import pytest

import market_calendar as MC
import stock_lf_week_auto as A

D = datetime.date
MON, FRI = D(2026, 11, 9), D(2026, 11, 13)


def chart(start_close=50_000):
    rows, c = [], start_close
    for i, d in enumerate(MC.trading_days(D(2026, 10, 12), D(2026, 11, 6))):
        c = round(c * (1.08 if d == D(2026, 11, 4) else 1.003))
        rows.append((d.strftime("%Y%m%d"), c, c, c, c, 1000))
    return rows


def make_F():
    days = [MON + datetime.timedelta(days=i) for i in range(5)]
    macro = [e for e in MC.events_between(MON, FRI) if e["kind"] != "warn"]
    us = [{"date": D(2026, 11, 11), "name": "엔비디아", "sym": "NVDA", "when": "장 마감 후"},
          {"date": D(2026, 11, 11), "name": "AMD", "sym": "AMD", "when": "장 마감 후"},
          {"date": D(2026, 11, 12), "name": "암젠", "sym": "AMGN", "when": "장 시작 전"}]
    hynix = {"code": "000660", "name": "SK하이닉스", "score": 5, "rows": chart(), "news": [{"office": "연합뉴스", "title": "하이닉스 HBM 공급 확대"}],
             "move": {"date": D(2026, 11, 4), "rate": 8.0, "close": None, "phrase": ("영업 잠정실적을 공시했습니다", "영업(잠정)실적")},
             "events": [{"kind": "ir", "date": D(2026, 11, 12), "time": "16:00", "rcept": "x"}],
             "semi": [e for e in us if e["sym"] in A.US_SEMI]}
    pay = {"kind": "pay", "date": D(2026, 11, 10), "disc_date": D(2026, 10, 2), "fix": True, "pay": D(2026, 11, 10),
           "list": D(2026, 11, 27), "method": "제3자배정", "shares": 2_500_000, "price": 5_000, "size": 12_500_000_000}
    abc = {"code": "123456", "name": "가나바이오", "score": 4, "rows": chart(5_000), "news": [], "move": None, "semi": [], "events": [pay]}
    lst = {"kind": "list", "date": D(2026, 11, 13), "disc_date": D(2026, 10, 1), "fix": False, "pay": D(2026, 10, 30),
           "list": D(2026, 11, 13), "method": "주주배정", "shares": 1_000_000, "price": 8_250, "size": 8_250_000_000}
    xyz = {"code": "654321", "name": "다라전자", "score": 4, "rows": [], "news": [], "move": None, "semi": [], "events": [lst]}
    k_rows = [("2026-10-29", 4000.0, 0.5), ("2026-10-30", 4010.0, 0.25), ("2026-11-02", 4030.0, 0.5), ("2026-11-03", 3940.0, -2.23),
              ("2026-11-04", 4050.0, 2.79), ("2026-11-05", 4060.0, 0.25), ("2026-11-06", 4070.0, 0.25)]
    return {"sun": D(2026, 11, 8), "mon": MON, "fri": FRI, "lmon": D(2026, 11, 2), "lfri": D(2026, 11, 6), "days": days,
            "kospi": {"rows": k_rows, "base_idx": 1, "week_pct": (4070 / 4010 - 1) * 100},
            "macro": macro, "us": us,
            "ipo": [{"name": "마바로봇", "start": D(2026, 11, 10), "win": "11/10~11/11", "price": "12,000", "fixed": True, "broker": "OO증권"},
                    {"name": "사아소재", "start": D(2026, 11, 12), "win": "11/12~11/13", "price": "9,000~11,000", "fixed": False, "broker": "OO증권"}],
            "infos": [hynix, abc, xyz], "focus": [hynix, abc, xyz], "outlook": [{"office": "한국경제", "title": "美 CPI 앞둔 증시"}]}


def fake_durs(lines):
    return [0.4 + 0.13 * len(x["text"]) for x in lines]


@pytest.fixture
def built():
    F = make_F()
    lines, scenes = A.build_script(F)
    return F, lines, scenes


def test_calendar_items(built):
    F = make_F()
    by = A.calendar_items(F)
    assert set(by) == set(F["days"])
    tue = [x["chip"] for x in by[D(2026, 11, 10)]]
    assert tue[0] == "미국 10월 소비자물가 (한국 시간 밤)"          # macro 가 맨 앞
    assert "가나바이오 신주 납입일" in tue and "청약 시작 마바로봇" in tue
    wed = by[D(2026, 11, 11)]
    assert [x["chip"] for x in wed] == ["AMD·엔비디아 실적 (미국 장 마감 후)"]
    thu = [x["chip"] for x in by[D(2026, 11, 12)]]
    assert thu[0] == "코스피200 옵션 만기일" and "SK하이닉스 IR 16:00" in thu
    assert "다라전자 신주 상장" in [x["chip"] for x in by[FRI]]
    for d, its in by.items():
        assert [x["p"] for x in its] == sorted(x["p"] for x in its)


def test_calendar_merges_same_day_ir():
    F = make_F()
    F["infos"].append({"code": "111111", "name": "셀트리온", "events": [{"kind": "ir", "date": D(2026, 11, 12), "time": None}]})
    thu = A.calendar_items(F)[D(2026, 11, 12)]
    ir = [x for x in thu if x["kind"] in ("ir", "irf")]
    assert len(ir) == 1 and ir[0]["kind"] == "irf" and ir[0]["say"] == "SK하이닉스와 셀트리온 기업설명회"


def test_calendar_ignores_out_of_week():
    F = make_F()
    F["us"].append({"date": D(2026, 11, 16), "name": "애플", "sym": "AAPL", "when": "장 마감 후"})
    assert all("애플" not in x["chip"] for its in A.calendar_items(F).values() for x in its)


def test_build_script_passes_lint_and_invariants(built):
    F, lines, scenes = built
    A.lint_script(lines)
    assert len(lines) == len(scenes)
    assert not lines[0]["text"].startswith("상따도감")
    total = sum(fake_durs(lines))
    assert A.MIN_SEC <= total <= A.MAX_SEC, total
    text = "\n".join(x["text"] for x in lines)
    assert "12,500,000,000" not in text and "125억 원" in text       # 규모는 won() 으로
    assert "11월 10일" in text


def test_list_event_does_not_call_listing_date_pay_date(built):
    # 회귀: kind=list 이벤트에서 상장예정일(11/13)을 '납입일은 11월 13일입니다'라고 말했다
    _, lines, _ = built
    text = "\n".join(x["text"] for x in lines)
    assert "납입일은 11월 13일" not in text
    assert "납입일은 10월 30일, 신주 상장 예정일은 11월 13일입니다." in text


def test_numbers_in_script_come_from_input(built):
    F, lines, _ = built
    allowed = {"2026", "10", "11", "12", "13", "16", "00", "1", "2", "3", "4", "5", "6", "7", "9", "27", "29", "30"}
    allowed |= {f"{r[1]:,.2f}" for r in F["kospi"]["rows"]} | {f"{abs(r[2]):.2f}" for r in F["kospi"]["rows"]}
    allowed |= {f"{abs(F['kospi']['week_pct']):.2f}", "8.00", "5,000", "8,250", "12,000", "125", "83", "50", "8", "200"}
    for x in lines:
        for n in re.findall(r"\d[\d,.]*\d|\d", x["text"]):
            assert n in allowed, (n, x["text"])


def test_make_titles(built):
    F, lines, _ = built
    thumb = A.thumb_words(F)
    titles, wk = A.make_titles(F, thumb)
    assert wk == "11/9~13"
    assert 1 <= len(titles) <= 3 and len(set(titles)) == len(titles)
    for t in titles:
        assert len(t) <= 60, t
        assert not any(w in t for w in thumb), (t, thumb)
        assert "증시 일정" in t
    assert 28 <= len(titles[0]) <= 40 or len(titles[0]) <= 60


def test_make_titles_cross_month():
    F = make_F()
    F["mon"], F["fri"] = D(2026, 11, 30), D(2026, 12, 4)
    _, wk = A.make_titles(F, ["x"])
    assert wk == "11/30~12/4"


def test_make_titles_fallback_when_nothing():
    F = make_F()
    F.update(focus=[], ipo=[], us=[])
    titles, _ = A.make_titles(F, ["증시"])          # 모든 머리말에 '증시'가 들어가 후보가 0개
    assert titles == ["11/9~13 증시 일정 총정리"]


def test_make_chapters(built):
    F, lines, _ = built
    ch = A.make_chapters(F, fake_durs(lines))
    assert ch[0].startswith("0:00 ") and len(ch) >= 3
    secs = [int(c.split()[0].split(":")[0]) * 60 + int(c.split()[0].split(":")[1]) for c in ch]
    total = int(sum(fake_durs(lines)))
    for a, b in zip(secs, secs[1:] + [total]):
        assert b - a >= 10, ch


def test_make_chapters_short_first_chapter_merges():
    # 회귀: 첫 챕터는 길이 검사를 안 해서 0:00~0:05 같은 5초짜리 챕터가 나왔다
    F = {"secs": [(None, 0), ("지난주 시장", 1), ("이번 주 일정", 2), ("공모주 청약", 3)]}
    ch = A.make_chapters(F, [5, 30, 30, 30])
    assert ch == ["0:00 이번 주 한눈에", "0:35 요일별 일정표", "1:05 공모주 청약 일정"]


def test_make_chapters_too_few_raises():
    F = {"secs": [(None, 0), ("지난주 시장", 1)]}
    with pytest.raises(AssertionError):
        A.make_chapters(F, [30, 30])


def test_description_first_two_lines_have_search_terms(built):
    F, lines, _ = built
    thumb = A.thumb_words(F)
    titles, wk = A.make_titles(F, thumb)
    desc = A.make_description(F, wk, A.make_chapters(F, fake_durs(lines)), thumb)
    first2 = "\n".join(desc.split("\n")[:2])
    assert "증시 일정" in first2 and wk in first2


def test_build_script_without_focus_or_ipo():
    F = make_F()
    F.update(focus=[], ipo=[], infos=[], outlook=[])
    lines, _ = A.build_script(copy.deepcopy(F))
    A.lint_script(lines)
