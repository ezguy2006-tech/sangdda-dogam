# -*- coding: utf-8 -*-
"""타입캐스트 무료 크레딧 장부 — 무료분을 다 쓰면 OpenAI(유료, 약 20원/분)로 자동 전환한다 (2026-11-01 사용자 지시).

  prepare(lines)  합성 직전: 이번 달 사용량 + 이번 영상 글자수가 한도를 넘으면 타입캐스트를 끄고 OpenAI로 간다
  record(lines)   합성 직후: 타입캐스트로 실제 합성했다면 글자수를 장부에 더한다

크레딧은 글자당 1(ssfm-v30). 무료는 월 3만. 한도(기본 28,000)까지 쓰고 남은 여유 2천은 장부 오차 대비.
장부는 달력 월 기준이라 계정 갱신일과 어긋날 수 있다 — 그래도 타입캐스트가 실제로 실패하면
stock_dialog.synth_lines 가 알아서 OpenAI 로 영상 전체를 다시 합성하므로(목소리가 섞이지 않게) 안전하다.
새 키·새 계정을 만들어 한도를 우회하지 않는다(남용 감지로 차단된 적 있음).
"""
import datetime
import json
import os

import stock_dialog as D
import stock_video as sv

FILE = os.path.join(sv.WORK, "typecast_usage.json")
LIMIT = int(os.environ.get("TC_FREE_LIMIT", "28000"))
log = sv.log


def _load():
    m = datetime.date.today().strftime("%Y-%m")
    try:
        d = json.load(open(FILE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        d = {}
    if d.get("month") != m:
        d = {"month": m, "chars": 0}
    return d


def chars_of(lines):
    return sum(len(D._say_text(x["text"])) for x in lines)


def prepare(lines):
    """True = 타입캐스트 사용, False = OpenAI 로 전환."""
    if D.TTS_ENGINE != "typecast":
        return False
    d, n = _load(), chars_of(lines)
    D._tc.pop("dead", None)
    if d["chars"] + n > LIMIT:
        D._tc["dead"] = True
        log(f"  🔊 타입캐스트 무료 한도 근접({d['chars']:,}+{n:,}>{LIMIT:,}) → 이번 영상은 OpenAI 음성")
        return False
    log(f"  🔊 타입캐스트 사용 — 이번 달 {d['chars']:,}자 + 이번 {n:,}자 / 한도 {LIMIT:,}")
    return True


def record(lines):
    if D._tc.get("dead") or D.TTS_ENGINE != "typecast":
        return
    d = _load()
    d["chars"] += chars_of(lines)
    json.dump(d, open(FILE, "w", encoding="utf-8"), ensure_ascii=False)
    log(f"  🔊 장부: 이번 달 타입캐스트 {d['chars']:,}자 사용")


def status():
    d = _load()
    return f"{d['month']} 타입캐스트 {d['chars']:,}/{LIMIT:,}자"


if __name__ == "__main__":
    import sys
    if "--set" in sys.argv:                       # python tts_budget.py --set 6000  (이미 쓴 양을 맞춰 넣을 때)
        n = int(sys.argv[sys.argv.index("--set") + 1])
        json.dump({"month": datetime.date.today().strftime("%Y-%m"), "chars": n}, open(FILE, "w", encoding="utf-8"))
    print(status())
