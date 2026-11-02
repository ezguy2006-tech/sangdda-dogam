# -*- coding: utf-8 -*-
"""주말 롱폼(토요일 정리·일요일 예고) 텔레그램 승인 → 유튜브 업로드.

offer(pkg): 영상·썸네일·제목 후보를 상따도감 봇으로 보내고 버튼을 단 뒤, 누를 때까지 기다린다.
  버튼: [제목 1로 업로드] [제목 2로 업로드] ... [🗑 폐기]
★같은 봇 토큰을 평일 Shorts(stock_ticker --run)도 쓴다 — getUpdates 소비자는 하나여야 하는데
  주말엔 Shorts가 안 돌아서 겹치지 않는다(telegram-single-poller-gotcha).
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import stock_video as sv  # noqa: E402
import pipeline  # noqa: E402

log = sv.log
STATE = os.path.join(sv.WORK, "longform", "publish_state.json")
WAIT_SEC = 10 * 3600
TG_LIMIT = 49 * 1024 * 1024


def _load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _preview_copy(mp4):
    """텔레그램 50MB 한계 — 넘으면 확인용 저화질 사본을 만들어 보낸다(업로드는 원본)."""
    if os.path.getsize(mp4) <= TG_LIMIT:
        return mp4
    import clip_auto
    small = os.path.splitext(mp4)[0] + "_tg.mp4"
    clip_auto.run_ffmpeg(["-y", "-i", mp4, "-vf", "scale=1280:-2", "-c:v", "libx264", "-crf", "30",
                          "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", small], quiet=True)
    return small


def offer(pkg, wait=True):
    key = os.path.basename(pkg["mp4"]).split(".")[0][-10:] + pkg["kind"][:1]
    st = _load()
    st[key] = pkg
    _save(st)
    mins = int(pkg["total_sec"] // 60)
    kind = "토요일 주간 정리" if pkg["kind"] == "weekly" else "일요일 다음 주 예고"
    try:
        sv.tg_send_video(_preview_copy(pkg["mp4"]), f"🎬 상따도감 {kind} ({mins}분 {int(pkg['total_sec'] % 60)}초)")
        sv.tg_send_photo(pkg["thumb"], "썸네일")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ 텔레그램 영상 전송 실패: {str(e)[:100]}")
    titles = "\n".join(f"{i + 1}. {sv.esc(t)}" for i, t in enumerate(pkg["titles"]))
    chap = "\n".join(sv.esc(c) for c in pkg["chapters"])
    buttons = [[(f"⬆️ 제목 {i + 1}로 공개 업로드", f"lfu:{key}:{i}")] for i in range(len(pkg["titles"]))]
    buttons.append([("🗑 이번 주 건너뛰기", f"lfx:{key}")])
    sv.send(f"📝 <b>{kind} 검수</b>\n\n<b>제목 후보</b>\n{titles}\n\n<b>챕터</b>\n{chap}\n\n"
            f"숫자·공시가 맞는지 확인 후 제목을 골라 주세요.", buttons)
    if wait:
        serve(WAIT_SEC)


LF_LEDGER = os.path.join(sv.WORK, "longform", "uploads.json")


def lf_ledger():
    """업로드된 주말 롱폼 기록 — Shorts 설명란에서 최신 롱폼으로 연결하고, 주간 판정 회차 번호를 매기는 데 쓴다."""
    try:
        return json.load(open(LF_LEDGER, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def latest_lf(kind):
    rows = [x for x in lf_ledger() if x["kind"] == kind]
    return rows[-1] if rows else None


def upload(key, idx):
    import datetime
    import youtube_upload
    pkg = _load()[key]
    title = pkg["titles"][idx]
    # ★2026-10-13: 시리즈로 인식되게 주간 판정에 회차 번호(구독 전환은 '다시 볼 이유'에서 나온다 — 주언규 강의)
    if pkg["kind"] == "weekly" and "주간 급등주 판정" in title and "#" not in title:
        title = f"{title} #{len([x for x in lf_ledger() if x['kind'] == 'weekly']) + 1}"
    # 반대편 롱폼(토↔일)으로 가는 링크를 설명란 맨 위 블록 뒤에 붙인다
    other = latest_lf("preview" if pkg["kind"] == "weekly" else "weekly")
    desc = pkg["description"]
    if other:
        lab = "📅 다음 주 증시 대비(일요일)" if other["kind"] == "preview" else "📊 지난 주 급등주 판정(토요일)"
        desc = desc.replace("\n\n📌 챕터", f"\n{lab}: {other['url']}\n\n📌 챕터", 1)
    pkg = {**pkg, "description": desc}
    tags = pkg.get("tags") or ["주식", "코스피", "급등주" if pkg["kind"] == "weekly" else "증시일정", "공시", "DART"]
    url, terr = youtube_upload.upload_long(pkg["mp4"], title, pkg["description"], tags=tags,
                                           category_id=pipeline.CFG.get("YOUTUBE_CATEGORY_STOCK", "25"),
                                           privacy="public", channel=sv.CHANNEL, thumbnail=pkg["thumb"])
    sv.add_to_playlist(url, pkg["kind"])
    led = lf_ledger()
    led.append({"date": datetime.date.today().isoformat(), "kind": pkg["kind"], "title": title, "url": url})
    json.dump(led, open(LF_LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return url, terr, title


def handle(cb):
    data = cb.get("data", "")
    st = _load()
    if data.startswith("lfx:"):
        key = data[4:]
        if st.pop(key, None) is not None:
            _save(st)
            sv.send("🗑 이번 롱폼은 올리지 않습니다.")
        return True
    if data.startswith("lfu:"):
        _, key, i = data.split(":")
        if key not in st:
            sv.send("이미 처리된 항목입니다.")
            return True
        sv.send("⬆️ 업로드 중... (몇 분 걸립니다)")
        try:
            url, terr, title = upload(key, int(i))
            sv.send(f"✅ 업로드 완료(전체공개)\n{sv.esc(title)}\n{url}"
                    + (f"\n⚠️ 썸네일 설정 실패: {sv.esc(terr[:120])}" if terr else ""))
            st.pop(key, None)
            _save(st)
        except Exception as e:  # noqa: BLE001
            sv.send(f"❌ 업로드 실패: {sv.esc(str(e)[:200])}")
        return True
    return False


def serve(timeout=WAIT_SEC):
    started, offset = time.time(), None
    log("텔레그램 롱폼 승인 대기 중...")
    while time.time() - started < timeout:
        try:
            r = sv.tg("getUpdates", offset=offset, timeout=30, allowed_updates=["callback_query"])
        except Exception as e:  # noqa: BLE001
            log(f"  폴링 오류(재시도): {str(e)[:80]}")
            time.sleep(5)
            continue
        for up in r.get("result", []):
            offset = up["update_id"] + 1
            cb = up.get("callback_query")
            if not cb:
                continue
            try:
                sv.tg("answerCallbackQuery", callback_query_id=cb["id"])
            except Exception:  # noqa: BLE001
                pass
            if handle(cb):
                return
    log("승인 대기 시간 초과 — 나중에 `python stock_lf_publish.py --serve`로 다시 받을 수 있습니다.")


if __name__ == "__main__":
    for s_ in (sys.stdout, sys.stderr):
        try:
            s_.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    if "--serve" in sys.argv:
        serve()
