# -*- coding: utf-8 -*-
"""한국어 도우미: won / has_batchim / josa / and_join / clean_title."""
import pytest

import stock_lf_week_auto as A


@pytest.mark.parametrize("n, want", [
    (0, "0억 원"),
    (1_480_899_838_000, "1조 4,809억 원"),
    (10 ** 12, "1조 원"),                         # 정확히 1조
    (999_949_000_000, "9,999억 원"),
    (999_950_000_000, "1조 원"),                  # 9,999.5억 → 반올림하면 1조(‘1조 0억’·‘10,000억’이 아니어야)
    (50_000_000, "1억 원"),                       # 0.5억 → 1억(사사오입)
    (49_999_999, "1억 원 미만"),                 # 회귀: '0억 원'이 나왔다
    (2_000_050_000_000, "2조 1억 원"),            # 회귀: 짝수 반올림으로 '2조 원'이 나왔다
    (12_345_678_900_000, "12조 3,457억 원"),
])
def test_won_boundaries(n, want):
    assert A.won(n) == want


@pytest.mark.parametrize("n, want", [
    (-1_480_899_838_000, "-1조 4,809억 원"),       # 회귀: divmod 음수 → '-1조 5,191억'이 나왔다
    (-500_000_000_000, "-5,000억 원"),
    (-10 ** 12, "-1조 원"),
])
def test_won_negative(n, want):
    assert A.won(n) == want


def test_won_rounds_half_up_not_bankers():
    # 회귀: round()는 짝수 반올림이라 2.5억 → 2억이 됐다
    assert A.won(250_000_000) == "3억 원"
    assert A.won(150_000_000) == "2억 원"


@pytest.mark.parametrize("w, want", [
    ("삼성전자", False), ("SK하이닉스", False), ("현대차", False), ("네이버", False), ("엔비디아", False),
    ("카카오뱅크", False), ("한국경제", False), ("연합뉴스", False), ("뉴스1", True),
    ("LG에너지솔루션", True), ("셀트리온", True), ("코스피", False),
    ("NAVER", True), ("AMD", False), ("ARM", True), ("KT", False), ("HMM", True), ("CJ ENM", True),
    ("1", True), ("2", False), ("3", True), ("4", False), ("5", False), ("6", True), ("7", True), ("8", True), ("9", False),
    ("0", True),                                   # 회귀: 영(0)·십·백·천·만은 받침이 있다
    ("10", True), ("100", True), ("2026년", True),
    ("3.5%", False),                               # '%'는 무시 → 5(오)
    ("", False), ("···", False),
])
def test_has_batchim(w, want):
    assert A.has_batchim(w) is want


def test_josa():
    assert A.josa("셀트리온", "은", "는") == "셀트리온은"
    assert A.josa("삼성전자", "은", "는") == "삼성전자는"
    assert A.josa("뉴스1", "은", "는") == "뉴스1은"
    assert A.josa("10", "이", "가") == "10이"


def test_and_join():
    assert A.and_join([]) == ""
    assert A.and_join(["삼성전자"]) == "삼성전자"
    assert A.and_join(["셀트리온", "삼성전자"]) == "셀트리온과 삼성전자"
    assert A.and_join(["삼성전자", "셀트리온"]) == "삼성전자와 셀트리온"
    assert A.and_join(["A", "B", "C"]) == "A·B·C"


@pytest.mark.parametrize("s, want", [
    ("美 증시 ‘불안’", "미국 증시 'ble'".replace("ble", "불안")),
    ("韓中日 정상회의", "한국중국일본 정상회의"),
    ("“금리” 동결  漢字 제거", '"금리" 동결 제거'),
    ("  여러   칸   공백 ", "여러 칸 공백"),
])
def test_clean_title(s, want):
    assert A.clean_title(s) == want
