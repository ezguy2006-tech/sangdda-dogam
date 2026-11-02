# -*- coding: utf-8 -*-
"""해양 '생존 사건' 소재 대장 — 사고가 왜 일어났고, 왜 사람들이 살아남았는지.

기존 marine_topics.py(공학 원리 중심)와 **별개 대장**이다. 사용자 요청(2026-08-15):
"바다에서 일어난 사건이 왜 일어났는지, 왜 사람들이 안 다치고 살았는지 이유를 알려주는 주제.
예를 들면 에어포켓이 뭔지 설명하면서 그것 때문에 사람을 구한 사건."

제목 문법은 「신비한 건축사전」 그대로 가져간다(궁금증 유발 + 구체 숫자 + 상식 반전).
달라지는 건 내용의 뼈대다: 원리→반전 이 아니라 **사건→원인→★생존원리→현재**.

python marine_survival_topics.py --fill 10   소재 10개 뽑아 대장에 추가
python marine_survival_topics.py --list      대장 보기
python marine_survival_topics.py --send      대장의 미사용 소재를 텔레그램으로 전송
"""
import argparse
import csv
import html
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import pipeline  # noqa: E402

WORK = os.path.join(BASE, "marine_work")
os.makedirs(WORK, exist_ok=True)
LEDGER = os.path.join(WORK, "survival_topics.csv")

FIELDS = ["id", "category", "title", "incident", "cause", "survival", "principle",
          "number", "used", "used_at", "video_url"]

# 카테고리를 고정해두지 않으면 Gemini가 '타이타닉·에어포켓'만 반복한다(기존 대장에서 실측).
CATEGORIES = [
    ("갇힌 공간", "뒤집힌 선체·침몰선 안의 공기층, 수압 평형, 이산화탄소 축적 한계"),
    ("저체온·표류", "찬물에서 체온이 빠지는 속도, 방어자세, 구명조끼가 자세를 잡아주는 원리"),
    ("구명 설비", "구명뗏목 캐노피, 이머전슈트, 자유낙하 구명정, 부력과 자세 복원"),
    ("구조 신호", "비상위치표지 EPIRB, 선체 타격음, 수중 음파, 위성이 위치를 좁히는 법"),
    ("배가 버틴 이유", "수밀구획, 복원력, 좌초가 오히려 침몰을 막은 경우"),
    ("탈출과 대피", "비상 탈출 슈트, 헬기 인양, 퇴선 순서가 생존율을 바꾼 이유"),
]

PROMPT = """너는 유튜브 지식 쇼츠 채널의 소재 기획자다.
채널 주제는 **바다에서 일어난 사고, 그리고 사람들이 살아남은 이유**다.

## 이 채널의 뼈대 (모든 소재가 이 틀에 들어가야 한다)
① 사건: 바다에서 실제로 일어난 사고 하나
② 원인: 왜 그런 일이 벌어졌는가 (물리적·공학적 메커니즘)
③ ★생존: 왜 사람들이 죽지 않았는가 — 이걸 가능하게 한 원리
④ 지금: 그 원리가 오늘날 어떻게 쓰이는가

★③이 영상의 주인공이다. 사고의 참혹함이 아니라 **살아남게 만든 원리**를 다룬다.
예) 침몰한 예인선 선실에 갇힌 사람이 사흘 가까이 버텼다
    → 에어포켓: 갇힌 공기가 수압과 평형을 이뤄 물이 더 올라오지 못한다
    → 지금도 구조대는 선체를 두드려 에어포켓 위치를 찾는다

## 제목 문법 (편당 평균 86만 조회가 나오는 채널을 실측 분석한 결과다)
아래 세 틀 중 하나를 쓴다. 35자 이내.
- `~한 이유`   예) 물에 잠긴 선실에서 숨을 쉴 수 있었던 이유
- `~있습니다`  예) 구조대가 배를 망치로 두드리며 찾는 것이 있습니다
- `~한 방법`   예) 영하의 바다에서 체온을 3시간 붙잡아 둔 방법

제목에는 반드시 **구체적인 숫자**가 하나 들어가고(시간·미터·명·년·도),
**상식과 반대되는 사실**이 하나 들어간다.
"헤엄쳐 나오는 대신 가만히 있어서 살았다", "물을 퍼내는 대신 가둬서 버텼다" 같은
역발상이 핵심이다. 그리고 **살아남았다는 사실이 제목에서 느껴져야 한다.**

## 이번에 뽑을 것
카테고리: **{category}**
이 범위 안에서: {hint}
여기서 서로 겹치지 않는 소재 {n}개를 뽑아라.

## 반드시 지킬 것
- 실제로 있었던 사건만. 창작·도시전설·미확인 실종담 금지.
- **생존자가 있는 사건만 고른다.** 전원 사망 사고는 다루지 않는다.
- **한국의 대형 인명참사(세월호 등)는 제외한다.** 유가족이 있는 사건을
  지식 콘텐츠로 소비하지 않는다.
- 피해자·생존자의 실명은 쓰지 않는다. "한 기관사", "선원 세 명"처럼 쓴다.
- 숫자는 **네가 확신하는 것만** 쓴다. 애매하면 number 칸을 비워라.
  (틀린 수치 하나가 채널 신뢰도를 무너뜨린다)
- 사고 자체를 자극적으로 묘사하지 않는다. 초점은 언제나 '어떻게 살았나'다.
- 한 소재는 100초 분량으로 설명 가능한 크기여야 한다.
- 아래 제목들은 이미 대장에 있으니 **절대 중복되지 않게** 하라:
{existing}

## 출력
반드시 아래 JSON 배열로만 답한다.
[{{"title": "제목 (세 틀 중 하나, 35자 이내)",
   "incident": "언제 어디서 무슨 일이 있었는지 한 줄",
   "cause": "왜 일어났는지 — 물리적 원인 한 줄",
   "survival": "왜 살았는지 — 핵심 원리 한 줄 (영상의 주인공)",
   "principle": "그 원리의 이름 (예: 에어포켓, 저체온증 방어자세)",
   "number": "핵심 숫자 (없으면 빈 문자열)"}}]"""


def load_ledger():
    if not os.path.exists(LEDGER):
        return []
    with open(LEDGER, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def save_ledger(rows):
    with open(LEDGER, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def _norm(t):
    return "".join(ch for ch in (t or "") if ch.isalnum())


def _ask(category, hint, n, existing_titles):
    existing = "\n".join(f"- {t}" for t in existing_titles[-120:]) or "- (없음)"
    data = pipeline.POOL.post(
        f"{pipeline.TEXT_MODEL}:generateContent",
        {"contents": [{"parts": [{"text": PROMPT.format(
            category=category, hint=hint, n=n, existing=existing)}]}],
         "generationConfig": {"temperature": 0.9,
                              "responseMimeType": "application/json"}},
    )
    return json.loads(data["candidates"][0]["content"]["parts"][0]["text"])


def fill(target):
    rows = load_ledger()
    seen = {_norm(r["title"]) for r in rows}
    next_id = max((int(r["id"]) for r in rows), default=0) + 1
    per = max(1, -(-target // len(CATEGORIES)))   # 카테고리당 올림 분배

    for category, hint in CATEGORIES:
        if len(rows) >= len(load_ledger()) + target:
            break
        try:
            items = _ask(category, hint, per, [r["title"] for r in rows])
        except Exception as e:
            print(f"  ⚠ {category} 실패: {str(e)[:120]}")
            continue
        added = 0
        for it in items:
            title = (it.get("title") or "").strip()
            if not title or _norm(title) in seen:
                continue
            seen.add(_norm(title))
            rows.append({
                "id": next_id, "category": category, "title": title,
                "incident": (it.get("incident") or "").strip(),
                "cause": (it.get("cause") or "").strip(),
                "survival": (it.get("survival") or "").strip(),
                "principle": (it.get("principle") or "").strip(),
                "number": (it.get("number") or "").strip(),
                "used": "0", "used_at": "", "video_url": "",
            })
            next_id += 1
            added += 1
        print(f"  {category}: {added}개 추가")

    save_ledger(rows)
    print(f"\n✅ 대장 {len(rows)}개 → {LEDGER}")
    return rows


def send(limit=10):
    rows = [r for r in load_ledger() if r["used"] != "1"][:limit]
    if not rows:
        print("보낼 소재가 없습니다.")
        return
    e = lambda s: html.escape(str(s), quote=True)   # 펨코류 함정 대비, 항상 이스케이프
    lines = [f"<b>🌊 해양 생존 사건 · 소재 후보 {len(rows)}개</b>",
             "<i>사건 → 왜 일어났나 → 왜 살았나</i>", ""]
    for n, r in enumerate(rows, 1):
        lines.append(f"<b>{n}. {e(r['title'])}</b>")
        lines.append(f"   #{e(r['id'])} · {e(r['category'])}"
                     + (f" · {e(r['number'])}" if r["number"] else ""))
        lines.append(f"   📍 {e(r['incident'])}")
        lines.append(f"   ⚙ {e(r['cause'])}")
        lines.append(f"   ✅ <b>{e(r['survival'])}</b>")
        lines.append("")
    lines.append("원하는 번호를 알려주시면 그 소재로 제작합니다.")

    chat = pipeline.load_state().get("chat_id")
    pipeline.send(chat, "\n".join(lines))
    print(f"📨 텔레그램 전송 완료 ({len(rows)}개)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fill", type=int, default=0)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--send", type=int, nargs="?", const=10, default=0)
    args = ap.parse_args()

    if args.fill:
        fill(args.fill)
    if args.list:
        for r in load_ledger():
            mark = "✔" if r["used"] == "1" else " "
            print(f"{mark} #{r['id']:>3} [{r['category']}] {r['title']}")
            print(f"      ✅ {r['survival']}")
    if args.send:
        send(args.send)
    if not (args.fill or args.list or args.send):
        ap.print_help()


if __name__ == "__main__":
    main()
