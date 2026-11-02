# -*- coding: utf-8 -*-
"""상따도감 주간 롱폼 빌드: 구간별 대본(Gemini, 캐시) → 검증 → TTS(캐시) → 프레임 → 영상.

  python stock_lf_build.py script            # 대본만 (구간별 캐시, 실패 구간만 재시도)
  python stock_lf_build.py script --only 뷰티스킨   # 한 구간만 다시 생성
  python stock_lf_build.py tts               # 대본 → 음성 길이 측정만
  python stock_lf_build.py build             # 전체 (대본→TTS→프레임→mp4→챕터)

★숫자는 코드가 화면에 그린다. 나레이션은 구간별 팩트시트 안의 숫자만 쓰도록 검증한다.
"""
import hashlib
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import stock_longform as L  # noqa: E402  (경로 세팅: clip_auto 등)
import stock_lf_story as S  # noqa: E402
import stock_lf_render as R  # noqa: E402
import stock_video as sv  # noqa: E402
import hotissue_video as hv  # noqa: E402
import clip_auto  # noqa: E402
import pipeline  # noqa: E402

log = sv.log
LF = L.LF_WORK

# ★롱폼 나레이션은 1.1배속 (2026-09-23 사용자 지시). Shorts는 hv 기본값 1.3 그대로.
# hv._gen_speed_for/_post_tempo_for가 호출 시점에 hv.TARGET_SPEED를 읽으므로 모듈 값을 바꿔 둔다.
LF_SPEED = 1.1
hv.TARGET_SPEED = LF_SPEED
SCRIPT_DIR = os.path.join(LF, "script")
TTS_DIR = os.path.join(LF, "tts")
FRAME_DIR = os.path.join(LF, "frames")
BUILD_DIR = os.path.join(LF, "build")
for d in (SCRIPT_DIR, TTS_DIR, FRAME_DIR, BUILD_DIR):
    os.makedirs(d, exist_ok=True)
DATE = "2026-09-19"
OUT_DIR = os.path.join(sv.OUT, DATE)
os.makedirs(OUT_DIR, exist_ok=True)
OUT_MP4 = os.path.join(OUT_DIR, "상따도감_주간롱폼_2026-09-19.mp4")

MAX_CHARS, MIN_CHARS = 48, 10

BANNED = re.compile(
    r"매수|매도|사세요|파세요|사야|팔아|추격|손절|물타기|담아|올라타|가짜|진짜 급등|세력|작전|개미|"
    r"오를 것|떨어질 것|상승할|하락할|급등할|추천|유망|수혜주|"
    r"때문에|덕분에|영향으로|탓에|힘입어|이끌려|원인(이다|이었|입니다|으로|이라)")

PROMPT = """너는 유튜브 채널 「상따도감」의 나레이션 작가다. 12분짜리 주간 롱폼 영상의 [{chapter}] 구간 대본을 쓴다.

# 채널 원칙 (하나라도 어기면 실패)
1. 아래 [팩트시트]에 있는 사실만 쓴다. 팩트시트에 없는 숫자·날짜·회사명·사건은 절대 만들지 않는다. 숫자는 팩트시트 표기 그대로 쓴다(예: -1.75%, 184,900원, 40.6배). 계산해서 새 숫자를 만들지 않는다.
2. 원인 단정 금지. "~때문에", "~덕분에", "~영향으로", "원인은 ~이다"를 쓰지 않는다. 공시·기사는 '있었다/없었다'와 '무엇이라고 적혀 있다'까지만 말한다. 시간 순서(먼저·나중)는 말해도 되지만 인과는 말하지 않는다.
3. 매수·매도·보유·추격·손절 같은 행동 권유, 우리 쪽 목표주가, 전망·예측("~할 것이다"), 좋은 종목·나쁜 종목 평가 금지. 기사에 나온 증권사 목표주가는 "기사에 이렇게 나왔다"로만 전달한다.
4. "진짜/가짜 급등", "세력", "작전", "개미" 같은 낙인 표현 금지. 특정 개인·조합·회사에 대한 의혹 제기 금지. 공시에 적힌 사실을 공시에 적힌 표현으로만 전한다.
5. 공시·기사를 인용할 때는 출처(DART, 매체명)를 밝힌다.
6. 말투는 정중한 나레이션체("~입니다/~했습니다/~였습니다"). 차분하고 검증하는 사람의 톤. 과장·감탄·낚시 금지.
7. 한 문장은 공백 포함 {lo}~{hi}자. 문장 하나에 사실 하나. 쉼표로 길게 잇지 말고 끊는다.
8. 날짜는 "9월 17일"처럼 풀어 쓴다("9/17" 금지). 퍼센트는 "1.75%"처럼 숫자와 % 기호로, 음수는 "-1.75%"로 팩트시트 그대로 쓴다.
9. 비트마다 정해진 화면이 뜬다. 화면 항목이 여러 개면 위에서 아래(왼쪽에서 오른쪽) 순서대로 한 항목씩 설명한다. 화면에 없는 사실은 팩트시트 안에서만 골라 쓴다.
10. 이미 한 말을 반복하지 않는다. 구간 첫 문장은 인사 없이 바로 시작한다.
11. 용어 설명은 팩트시트·비트 지시에 있는 범위 안에서 쉬운 말로만. 새 숫자·새 사례를 덧붙이지 않는다.

# 출력 (JSON만)
{{"beats": [{{"id": "비트id", "sentences": ["문장", "..."]}}, ...]}}
비트 순서와 id는 아래 [비트]와 똑같이, 문장 수는 각 비트의 지정 범위 안에서.

# 구간 이름: {chapter}
{prev_note}
# 팩트시트
{facts}

# 비트 (화면 → 지시 → 문장 수)
{beats}
{feedback}"""


def screen_text(vis):
    k, d = vis["kind"], vis["data"]
    if k == "chart":
        return f"[일봉 차트] {d['title']} / 표시: {d['callout']} / " + " · ".join(f"{a}: {b}" for a, b, _ in d["side"])
    if k == "closing":
        return f"[엔딩] {d['line1']}"
    txt = json.dumps(d, ensure_ascii=False, default=str)
    return f"[{k}] " + (txt[:1100] + "…" if len(txt) > 1100 else txt)


def blob_of(sec):
    parts = list(sec["facts"])
    for b in sec["beats"]:
        parts.append(screen_text(b["visual"]))
        parts.append(b["brief"])
    return re.sub(r"(?<=\d),(?=\d)", "", " ".join(parts))


NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def validate(sec, out):
    """문제 목록(빈 리스트면 통과)."""
    probs = []
    got = {b.get("id"): b.get("sentences") for b in out.get("beats", [])}
    blob = blob_of(sec)
    seen = set()
    for b in sec["beats"]:
        ss = got.get(b["id"])
        if not isinstance(ss, list) or not ss:
            probs.append(f"비트 '{b['id']}'가 없다")
            continue
        if not (b["min"] <= len(ss) <= b["max"]):
            probs.append(f"비트 '{b['id']}' 문장 수 {len(ss)}개 — {b['min']}~{b['max']}개여야 한다")
        for s in ss:
            s = str(s).strip()
            if len(s) > MAX_CHARS:
                probs.append(f"너무 길다({len(s)}자, {MAX_CHARS}자 이하로 끊어라): {s}")
            if len(s) < MIN_CHARS:
                probs.append(f"너무 짧다: {s}")
            m = BANNED.search(s)
            if m:
                probs.append(f"금지 표현 '{m.group(0)}': {s}")
            if s in seen:
                probs.append(f"중복 문장: {s}")
            seen.add(s)
            for tok in NUM.findall(s):
                t = tok.replace(",", "")
                if t in blob:
                    continue
                try:
                    small = float(t) <= 31 and "." not in t
                except ValueError:
                    small = False
                nxt = s[s.index(tok) + len(tok): s.index(tok) + len(tok) + 1]
                if small and nxt not in "%배원억조":
                    continue
                probs.append(f"팩트시트에 없는 숫자 '{tok}': {s}")
    extra = set(got) - {b["id"] for b in sec["beats"]}
    if extra:
        probs.append(f"모르는 비트 id: {sorted(extra)}")
    return probs


def gen_section(sec, prev_last, tries=5):
    path = os.path.join(SCRIPT_DIR, f"{sec['id']}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    beats_txt = "\n".join(
        f"- id={b['id']} | 화면: {screen_text(b['visual'])}\n  지시: {b['brief']}\n  문장 수: {b['min']}~{b['max']}개"
        for b in sec["beats"])
    prev_note = f"직전 구간의 마지막 문장: \"{prev_last}\"\n" if prev_last else "이 구간이 영상의 맨 처음이다(첫 문장이 훅이다).\n"
    feedback, last = "", None
    for attempt in range(tries):
        prompt = PROMPT.format(chapter=sec["chapter"], facts="\n".join(f"- {x}" for x in sec["facts"]),
                               beats=beats_txt, lo=20, hi=44, prev_note=prev_note, feedback=feedback)
        data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent",
                                  {"contents": [{"parts": [{"text": prompt}]}],
                                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0.55}})
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        try:
            out = json.loads(raw)
        except json.JSONDecodeError:
            feedback = "\n# 직전 시도는 JSON 파싱에 실패했다. 유효한 JSON만 출력하라."
            continue
        probs = validate(sec, out)
        last = (out, probs)
        if not probs:
            json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            log(f"  ✓ {sec['id']} 대본 통과({attempt + 1}회차)")
            return out
        log(f"  ↻ {sec['id']} {attempt + 1}회차 문제 {len(probs)}건: {probs[0][:70]}")
        feedback = "\n# 직전 시도의 문제 (전부 고쳐서 다시 써라. 고치지 않은 문장은 그대로 둬도 된다)\n" + \
                   "\n".join(f"- {p}" for p in probs[:14])
    json.dump({"FAILED": [str(p) for p in last[1]], **last[0]} if last else {"FAILED": ["no output"]},
              open(os.path.join(SCRIPT_DIR, f"{sec['id']}.FAILED.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    raise RuntimeError(f"[{sec['id']}] 대본 검증 {tries}회 실패: " + "; ".join(last[1][:3]) if last else "no output")


def load_sections():
    facts_path = os.path.join(LF, "facts.json")
    F = json.load(open(facts_path, encoding="utf-8")) if os.path.exists(facts_path) else L.build_week_facts()
    return F, S.finalize(S.build_sections(F))


def all_scripts(secs, only=None):
    prev_last, scripts = None, {}
    for sec in secs:
        if only and sec["id"] == only:
            p = os.path.join(SCRIPT_DIR, f"{sec['id']}.json")
            if os.path.exists(p):
                os.remove(p)
        out = gen_section(sec, prev_last)
        scripts[sec["id"]] = {b["id"]: [str(x).strip() for x in b["sentences"]] for b in out["beats"]}
        last_beat = sec["beats"][-1]["id"]
        prev_last = scripts[sec["id"]][last_beat][-1]
    return scripts


# 문장 ↔ 화면 항목 대응표 (None=강조 없음). 대본을 읽고 문장마다 실제로 말하는 항목을 지정했다.
FOCUS_MAP = {
    ("hook", "hook_table"): [None, 0, 1, 2, 3, 4, None],
    ("market", "mk_bars"): [None, 0, 1, 2, 3, 4, None, None],
    ("market", "mk_news"): [0, 0, 1, 2, 2, None, None],
    ("포스코퓨처엠", "c"): [0, 0, 0, 0, 0, 0, 0, 1],
    ("뷰티스킨", "e"): [0, 1, 2],
    ("뷰티스킨", "k"): [0, 1, 2, 3, 3, 3, 4, 4],
    ("뷰티스킨", "k2"): [0, 1, 1, 2, 2, 3],
    ("한국첨단소재", "d"): [None, 0, 2],
    ("한국첨단소재", "e"): [0, 1],
    ("한국첨단소재", "t"): [0, 1, 2, 2, 3, 4, 5, 6, 6, 6],
    ("한국첨단소재", "c"): [0, 0, 1],
    ("SK하이닉스", "e"): [0, 1],
    ("SK하이닉스", "k"): [0, 0, 1, 1],
    ("SK하이닉스", "c"): [0, 3, 3],
    ("선도전기", "e"): [0, 1, 2],
    ("선도전기", "c"): [0, 0, 0, None],
    ("pattern", "pt_vol"): [None, 3, 1, 2, None],
    ("pattern", "pt_check"): [None, 0, 0, 1, 2, None, None],
    ("next", "nx"): [0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3],
}


def flatten(secs, scripts):
    rows = []
    for si, sec in enumerate(secs):
        for b in sec["beats"]:
            ss = scripts[sec["id"]][b["id"]]
            for j, text in enumerate(ss):
                fmap = FOCUS_MAP.get((sec["id"], b["id"]))
                focus = fmap[j] if fmap and len(fmap) == len(ss) else None
                rows.append({"text": text, "sec": si, "sec_id": sec["id"], "beat": b["id"], "visual": b["visual"],
                             "focus": focus, "first_of_section": (b is sec["beats"][0] and j == 0)})
    return rows


_SPOKEN = [("SBS Biz", "에스비에스 비즈"), ("SK하이닉스", "에스케이하이닉스"), ("NH투자증권", "엔에이치투자증권"),
           ("DART", "다트"), ("LFP", "엘에프피"), ("AI", "에이아이"), ("CB", "씨비"), ("TV", "티브이"),
           ("bp", "베이시스포인트"), ("PCE", "피씨이"), ("GDP", "지디피"), ("CME", "씨엠이"), ("GPU", "지피유"),
           ("CPI", "씨피아이"), ("FOMC", "에프오엠씨"), ("FY26", "2026 회계연도"), ("IR", "아이알"),
           ("ㆍ", " "), ("·", " ")]
_HOURS = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "열한", "열두"]


_D = "영일이삼사오육칠팔구"


def _ko_int(n):
    """정수를 한글 수사로: 6627 → 육천육백이십칠, 184900 → 십팔만 사천구백."""
    if n == 0:
        return "영"
    out = []
    for unit, name in ((10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만"), (1, "")):
        q, n = divmod(n, unit)
        if not q:
            continue
        s = ""
        for u, un in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
            d, q = divmod(q, u)
            if d:
                s += ("" if (d == 1 and un) else _D[d]) + un
        out.append(s + name)
    return " ".join(out) if len(out) > 1 else out[0]


_NUM_RE = re.compile(r"(\d[\d,]*)(\.\d+)?(?=(억|만|천|조|원|주|배|퍼센트|%|포인트)?)")


def _num_to_ko(m):
    ip, frac, unit = m.group(1), m.group(2), m.group(3)
    raw = ip.replace(",", "")
    # 소수·쉼표가 있거나 단위가 붙은 수만 읽어 준다(9월·17일·20거래일 같은 작은 정수는 TTS가 잘 읽는다)
    if not (frac or "," in ip or unit):
        return m.group(0)
    s = _ko_int(int(raw))
    if frac:
        s += " 점 " + "".join(_D[int(c)] for c in frac[1:])
    return s


def to_speech(text):
    """자막은 그대로 두고, 읽기만 TTS가 정확히 읽도록 바꾼다(부호·영문 약어·숫자를 한글 수사로).
    2026-09-19 피드백: 6,627.26 / -0.85% / +0.60% 같은 표기를 TTS가 뭉개 읽어 숫자가 틀리게 들렸다."""
    s = text
    # 판정 기호는 말로 읽는다(△를 TTS가 건너뛰거나 O를 '오'로 읽는다)
    s = s.replace("△", "세모")
    s = re.sub(r"(?<![A-Za-z0-9])O(?![A-Za-z0-9])", "동그라미", s)
    s = re.sub(r"(?<![A-Za-z0-9])X(?![A-Za-z0-9])", "엑스", s)
    for a, b in _SPOKEN:
        s = s.replace(a, b)
    s = re.sub(r"(?<!\d)(1[0-2]|[1-9])시(?=\s|$|[^간작])", lambda m: _HOURS[int(m.group(1))] + " 시", s)   # 8시 → 여덟 시
    s = re.sub(r"(?<![\d)])-(?=\d)", "마이너스 ", s)
    s = re.sub(r"\+(?=\d)", "플러스 ", s)
    s = re.sub(r"(\d)\.0(?!\d)", lambda m: m.group(1), s)      # 8.0조 → 8조
    s = re.sub(r"(\d+)(거래일|회차|회|건)", lambda m: _ko_int(int(m.group(1))) + " " + m.group(2), s)   # 3거래일 → 삼 거래일
    s = _NUM_RE.sub(_num_to_ko, s)
    return re.sub(r"\s*%", " 퍼센트", s)


def synth_cached(rows):
    hv.WORK = TTS_DIR
    seg_wavs, durs = [], []
    n = len(rows)
    for i, r in enumerate(rows):
        spoken = to_speech(r["text"])
        h = hashlib.sha1(f"{LF_SPEED}|{spoken}".encode("utf-8")).hexdigest()[:12]
        last = i == n - 1
        seg = os.path.join(TTS_DIR, f"seg_{h}{'_last' if last else ''}.wav")
        if not os.path.exists(seg):
            raw = os.path.join(TTS_DIR, f"raw_{h}.wav")
            hv._supertonic_synth(spoken, raw)
            gap = hv.LAST_SENTENCE_TAIL if last else hv.SENTENCE_GAP
            hv._standardize(raw, seg, gap, hv._post_tempo_for(spoken))
        seg_wavs.append(seg)
        durs.append(clip_auto.wav_duration(seg))
        if (i + 1) % 25 == 0:
            log(f"  TTS {i + 1}/{n}")
    return seg_wavs, durs


def fmt_t(sec):
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def report_timing(secs, rows, durs):
    t = 0.0
    starts = {}
    for r, d in zip(rows, durs):
        starts.setdefault(r["sec"], t)
        t += d
    total = t
    # 같은 화면(비트+focus)이 이어지는 구간 — 10초 넘는 것을 모두 보고한다
    runs, cur, cur_key = [], 0.0, None
    zooms = assign_zoom(rows, durs)
    for r, d, z in zip(rows, durs, zooms):
        key = (r["sec_id"], r["beat"], f"{r['focus']}/z{z}")
        if key == cur_key:
            cur += d
        else:
            if cur_key:
                runs.append((cur_key, cur))
            cur, cur_key = d, key
    runs.append((cur_key, cur))
    longs = [(f"{k[0]}/{k[1]}#{k[2]}", round(v, 1)) for k, v in runs if v > 10.0]
    longest = max(runs, key=lambda x: x[1])
    longest = (f"{longest[0][0]}/{longest[0][1]}", longest[1])
    log(f"총 길이 {fmt_t(total)} ({total:.0f}초) · 문장 {len(rows)}개 · 최장 정지화면 {longest[0]} {longest[1]:.1f}초")
    if longs:
        log("  10초 넘는 정지화면: " + ", ".join(f"{a} {b}s" for a, b in longs))
    return total, starts, longest


def assign_zoom(rows, durs):
    """같은 화면(비트+focus)이 8초 넘게 이어지면, 그 안에서 문장마다 1.0 ↔ 1.045 배로 번갈아 밀어 넣는다."""
    runs, cur = [], []
    for i, r in enumerate(rows):
        key = (r["sec_id"], r["beat"], r["focus"])
        if cur and cur[0][0] == key:
            cur[0][1].append(i)
        else:
            if cur:
                runs.append(cur[0])
            cur = [(key, [i])]
    if cur:
        runs.append(cur[0])
    zooms = [1.0] * len(rows)
    for key, idx in runs:
        if len(idx) >= 2 and sum(durs[i] for i in idx) > 8.0 and rows[idx[0]]["visual"]["kind"] != "closing":
            for k, i in enumerate(idx):
                zooms[i] = 1.045 if k % 2 == 1 else 1.0
    return zooms


def build_frames(rows, durs, secs):
    total = sum(durs)
    zooms = assign_zoom(rows, durs)
    cards, t = [], 0.0
    for i, (r, d) in enumerate(zip(rows, durs)):
        sec = secs[r["sec"]]
        badge, bcol = sec["badge"] or ("", R.GREY)
        p = os.path.join(FRAME_DIR, f"f_{i:04d}.png")
        R.render_frame(p, r["visual"], r["text"], sec["header"], badge, bcol, (t + d / 2) / total,
                       chapter=sec["chapter"], focus=r["focus"], zoom=zooms[i])
        cards.append(p)
        t += d
    return cards


CHAPTER_GROUPS = [   # (챕터명, 이 구간 id들의 첫 구간) — 5개 챕터
    ("결론부터: 5개 중 1개", "hook"), ("이번 주 코스피 1분", "market"),
    ("뷰티스킨 300억 계약, 상한가 다음날", "뷰티스킨"), ("나머지 4종목 판정", "포스코퓨처엠"),
    ("월요일 체크 4가지", "next"),
]


def chapters(secs, starts):
    ids = {s["id"]: i for i, s in enumerate(secs)}
    return [f"{fmt_t(starts[ids[sid]])} {name}" for name, sid in CHAPTER_GROUPS]


def main(argv):
    cmd = argv[0] if argv else "build"
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    F, secs = load_sections()
    scripts = all_scripts(secs, only)
    rows = flatten(secs, scripts)
    chars = sum(len(r["text"]) for r in rows)
    log(f"대본 완료: 문장 {len(rows)}개 · {chars}자")
    if cmd == "script":
        return
    seg_wavs, durs = synth_cached(rows)
    total, starts, _ = report_timing(secs, rows, durs)
    if cmd == "tts":
        return
    log("프레임 렌더링...")
    cards = build_frames(rows, durs, secs)
    clip_auto.WORK = BUILD_DIR
    log("영상 합성...")
    clip_auto.build_video(cards, seg_wavs, durs, OUT_MP4)
    ch = chapters(secs, starts)
    json.dump({"total_sec": total, "chapters": ch, "sentences": len(rows),
               "script": [{"sec": r["sec_id"], "beat": r["beat"], "text": r["text"]} for r in rows]},
              open(os.path.join(OUT_DIR, "longform_meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"완성: {OUT_MP4}")
    print("\n".join(ch))


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    main(sys.argv[1:])
