# -*- coding: utf-8 -*-
"""parse_rights: 유상증자결정 공시 원문 → 납입일·상장예정일·방식·규모.
fixture 는 DART 원문을 공백 정리(re.sub(r'\\s+', ' ', …))한 모양을 흉내 낸 합성 문자열이다(실제 공시 아님)."""
import datetime

import stock_lf_week_auto as A

D = datetime.date

BODY_3RD = (
    "1. 신주의 종류와 수 보통주식 (주) 2,500,000 기타주식 (주) - 2. 1주당 액면가액 (원) 500 "
    "3. 증자전 발행주식총수 (주) 보통주식 (주) 20,000,000 기타주식 (주) - "
    "4. 자금조달의 목적 시설자금 (원) 7,500,000,000 영업양수자금 (원) - 운영자금 (원) 5,000,000,000 "
    "채무상환자금 (원) - 타법인 증권 취득자금 (원) - 기타자금 (원) - 5. 증자방식 제3자배정증자 "
    "6. 신주 발행가액 보통주식 (원) 5,000 기타주식 (원) - 7. 기준주가 보통주식 (원) 5,550 "
    "8. 할인율 또는 할증률 (%) 10 9. 이사회결의일 2026년 10월 30일 "
    "10. 납입일 2026년 12월 04일 11. 신주의 배당기산일 2026년 01월 01일 12. 신주권교부예정일 - "
    "13. 신주의 상장 예정일 2026년 12월 22일 14. 대표주관회사 - "
)

# 정정 공시: 앞에 정정표(정정전·정정후)가 오고 뒤에 고친 본문이 온다
CORR_3RD = (
    "【 정정신고 】 정정일자 2026년 11월 10일 정정사항 정정항목 정정전 정정후 "
    "1. 신주의 종류와 수 보통주식 (주) 3,000,000 2,500,000 "
    "10. 납입일 2026년 11월 20일 2026년 12월 04일 "
    "13. 신주의 상장 예정일 2026년 12월 08일 2026년 12월 22일 정정사유 납입일 변경 "
    + BODY_3RD
)

RIGHTS_PUBLIC = (
    "1. 신주의 종류와 수 보통주식 (주) 10,000,000 기타주식 (주) - 2. 1주당 액면가액 (원) 500 "
    "3. 증자전 발행주식총수 (주) 보통주식 (주) 40,000,000 기타주식 (주) - "
    "4. 자금조달의 목적 시설자금 (원) 50,000,000,000 영업양수자금 (원) - 운영자금 (원) 32,500,000,000 "
    "채무상환자금 (원) - 타법인 증권 취득자금 (원) - 기타자금 (원) - 5. 증자방식 주주배정후 실권주 일반공모 "
    "6. 신주 발행가액 보통주식 (원) 8,250 기타주식 (원) - 7. 발행가 산정방법 22. 기타 투자판단에 참고할 사항 참조 "
    "8. 신주배정기준일 2026년 11월 20일 9. 1주당 신주배정주식수 (주) 0.25 "
    "10. 청약예정일 구주주 시작일 2026년 12월 28일 종료일 2026년 12월 29일 "
    "11. 납입일 2027년 01월 06일 12. 신주의 배당기산일 2027년 01월 01일 "
    "13. 신주권교부예정일 2027년 01월 15일 14. 신주의 상장 예정일 2027년 01월 18일 15. 대표주관회사 OO증권 "
)


def test_third_party_correction_uses_after_values():
    r = A.parse_rights(CORR_3RD)
    assert r["pay"] == D(2026, 12, 4)              # 변경 후(마지막) 날짜
    assert r["list"] == D(2026, 12, 22)
    assert r["method"] == "제3자배정"
    assert (r["shares"], r["price"]) == (2_500_000, 5_000)    # 회귀: 정정표의 '정정전' 3,000,000 을 읽어 규모가 사라졌다
    assert r["size"] == 12_500_000_000


def test_third_party_plain():
    r = A.parse_rights(BODY_3RD)
    assert (r["pay"], r["list"], r["size"]) == (D(2026, 12, 4), D(2026, 12, 22), 12_500_000_000)


def test_rights_offering_after_forfeit_public():
    r = A.parse_rights(RIGHTS_PUBLIC)
    assert r["method"] == "주주배정"
    assert r["pay"] == D(2027, 1, 6)               # 연도 경계
    assert r["list"] == D(2027, 1, 18)
    assert r["size"] == 82_500_000_000
    assert A.won(r["size"]) == "825억 원"


def test_size_only_when_funding_total_matches():
    bad = RIGHTS_PUBLIC.replace("운영자금 (원) 32,500,000,000", "운영자금 (원) 40,000,000,000")
    r = A.parse_rights(bad)
    assert r["shares"] == 10_000_000 and r["price"] == 8_250
    assert r["size"] is None                       # 합계가 안 맞으면 규모를 말하지 않는다


def test_size_none_without_price():
    r = A.parse_rights(BODY_3RD.replace("6. 신주 발행가액 보통주식 (원) 5,000", "6. 신주 발행가액 보통주식 (원) -"))
    assert r["price"] is None and r["size"] is None


def test_unnumbered_correction_table_does_not_take_next_item_date():
    # 회귀: 번호 없는 정정표에서 170자 창 안의 '배당기산일 2026년 1월 1일'을 납입일로 읽었다
    t = ("정정사항 정정항목 정정전 정정후 납입일 2026년 11월 20일 2026년 12월 04일 "
         "신주의 배당기산일 2026년 01월 01일 2026년 01월 01일 정정사유 일정 변경 " + BODY_3RD)
    assert A.parse_rights(t)["pay"] == D(2026, 12, 4)


def test_garbage_returns_empty_fields():
    r = A.parse_rights("관련 공시 없음")
    assert r == {"pay": None, "list": None, "method": None, "shares": None, "price": None, "size": None}
