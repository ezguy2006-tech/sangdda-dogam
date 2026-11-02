# -*- coding: utf-8 -*-
"""상따도감 롱폼 공용 엔진 — 토요일 주간 정리(stock_weekly.py)·일요일 다음 주 예고(stock_preview.py)가 같이 쓴다.

흐름: 구간(section) 목록 → 구간별 대본(Gemini, 캐시·검증) → TTS(1.1배속, 캐시) → 16:9 프레임 → mp4 → 챕터.
구간 형식은 stock_lf_story.py와 같다:
  {"id", "header", "badge": (text, color)|None, "chapter", "facts": [str], "beats": [
      {"id", "visual": {"kind", "data"}, "brief", "min", "max"}]}

★2026-09-19 롱폼에서 손으로 짰던 '문장↔화면 항목 강조표(FOCUS_MAP)'는 여기서는 LLM이 문장마다
  항목 번호(f)를 같이 내게 해서 자동화했다. 숫자는 팩트시트에 있는 것만 쓰도록 stock_lf_build.validate가 검사한다.
"""
import hashlib
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import stock_lf_build as B  # noqa: E402  (검증·TTS 읽기 변환 재사용, import 시 hv.TARGET_SPEED=1.1로 맞춰짐)
import stock_lf_render as R  # noqa: E402
import stock_video as sv  # noqa: E402
import hotissue_video as hv  # noqa: E402
import clip_auto  # noqa: E402
import pipeline  # noqa: E402

log = sv.log
LF_SPEED = B.LF_SPEED           # 1.1배속 (사용자 지시 2026-09-23)
hv.TARGET_SPEED = LF_SPEED

PROMPT = """너는 유튜브 채널 「상따도감」의 나레이션 작가다. {length}짜리 {kind} 롱폼 영상의 [{chapter}] 구간 대본을 쓴다.

# 채널 원칙 (하나라도 어기면 실패)
1. 아래 [팩트시트]와 화면에 있는 사실만 쓴다. 없는 숫자·날짜·회사명·사건은 절대 만들지 않는다. 숫자는 팩트시트 표기 그대로(예: -1.75%, 184,900원, 40.6배). 계산해서 새 숫자를 만들지 않는다.
2. 원인 단정 금지. "~때문에", "~덕분에", "~영향으로", "원인은 ~이다"를 쓰지 않는다. 공시·기사는 '있었다/없었다'와 '무엇이라고 적혀 있다'까지만. 시간 순서는 말해도 되지만 인과는 말하지 않는다.
3. 매수·매도·보유·추격·손절 같은 행동 권유, 우리 쪽 목표주가, 주가 전망·예측("~할 것이다", "오를/내릴") 금지. 기사 속 전망은 "OO는 ~라고 보도했다"로만.
4. "진짜/가짜 급등", "세력", "작전", "개미" 같은 낙인 표현 금지. 특정 개인·조합·회사에 대한 의혹 제기 금지.
5. 공시·기사·일정을 인용할 때는 출처(DART, 매체명, 발표 기관)를 밝힌다.
6. 말투는 정중한 나레이션체("~입니다/~했습니다"). 차분하고 확인하는 사람의 톤. 과장·감탄·낚시 금지.
7. 한 문장은 공백 포함 {lo}~{hi}자. 문장 하나에 사실 하나.
8. 날짜는 "9월 17일"처럼 풀어 쓴다("9/17" 금지). 퍼센트는 "1.75%", 음수는 "-1.75%"처럼 팩트시트 그대로.
9. 비트마다 화면이 정해져 있다. 화면 항목이 여러 개면 위에서 아래(왼쪽에서 오른쪽) 순서로 한 항목씩 설명하고,
   문장마다 지금 말하는 화면 항목 번호를 f에 적어라(0부터, 해당 없으면 null). 화면 항목 수는 비트 설명에 있다.
10. 이미 한 말을 반복하지 않는다. 구간 첫 문장은 인사 없이 바로 시작한다.
11. 용어 설명은 한 문장으로만.

# 출력 (JSON만)
{{"beats": [{{"id": "비트id", "sentences": [{{"t": "문장", "f": 0}}, ...]}}, ...]}}
비트 순서와 id는 아래 [비트]와 똑같이, 문장 수는 각 비트의 지정 범위 안에서.

# 구간 이름: {chapter}
{prev_note}
# 팩트시트
{facts}

# 비트 (화면 → 항목 수 → 지시 → 문장 수)
{beats}
{feedback}"""


def n_items(vis):
    k, d = vis["kind"], vis["data"]
    if k in ("bullets", "news", "disclosure", "events"):
        return min(5 if k != "news" else 3, len(d.get("items", [])))
    if k in ("timeline", "table", "contract"):
        return len(d["rows"])
    if k == "market":
        return len(d["days"])
    if k == "stats":
        return len(d["tiles"])
    if k == "followup":
        return len(d["points"])
    if k == "calendar":
        return len(d["days"])
    return 0


def _split_long(sents, focs):
    """58자 넘는 문장을 쉼표/접속 어미 근처에서 둘로 나눈다. 내용은 한 글자도 바꾸지 않는다."""
    out_s, out_f = [], []
    for s, f in zip(sents, focs):
        if len(s) <= 58:
            out_s.append(s); out_f.append(f); continue
        mid = len(s) // 2
        cut = None
        for m in re.finditer(r"(, |고 |며 |면서 |는데 |지만 |서 )", s):
            if cut is None or abs(m.end() - mid) < abs(cut - mid):
                cut = m.end()
        if cut is None:
            sp = [m.start() for m in re.finditer(" ", s)]
            cut = min(sp, key=lambda i: abs(i - mid)) + 1 if sp else mid
        a, b = s[:cut].rstrip(" "), s[cut:].strip()   # 앞 조각은 쉼표·연결어미로 끝나 TTS가 자연스럽게 이어 읽는다
        out_s += [a, b]; out_f += [f, f]
    return out_s, out_f


class Job:
    def __init__(self, work_dir, out_mp4, kind, length="10~12분", chapter_groups=None):
        self.work = work_dir
        self.script_dir = os.path.join(work_dir, "script")
        self.frame_dir = os.path.join(work_dir, "frames")
        self.build_dir = os.path.join(work_dir, "build")
        self.tts_dir = os.path.join(B.LF, "tts")          # TTS 캐시는 주마다 공유(같은 문장 재사용)
        for d in (self.script_dir, self.frame_dir, self.build_dir, self.tts_dir):
            os.makedirs(d, exist_ok=True)
        self.out_mp4 = out_mp4
        self.kind = kind
        self.length = length
        self.chapter_groups = chapter_groups

    # ── 대본
    def _validate(self, sec, out):
        norm = {"beats": []}
        probs = []
        for b in out.get("beats", []):
            ss = b.get("sentences") or []
            texts, focs = [], []
            for s in ss:
                if isinstance(s, dict):
                    texts.append(str(s.get("t", "")).strip())
                    focs.append(s.get("f"))
                else:
                    texts.append(str(s).strip())
                    focs.append(None)
            norm["beats"].append({"id": b.get("id"), "sentences": texts, "focus": focs})
        # 공시 용어(장내매수·장내매도 등)는 권유가 아니라 사실 표기라 금지어 검사에서 뺀다
        chk = {"beats": [{"id": b["id"], "sentences": [re.sub(r"장내\s?(매수|매도)", "장내거래", s) for s in b["sentences"]]}
                         for b in norm["beats"]]}
        probs += B.validate(sec, chk)
        for b in sec["beats"]:
            nb = next((x for x in norm["beats"] if x["id"] == b["id"]), None)
            if not nb:
                continue
            k = b.get("items", 0)
            for f in nb["focus"]:
                if f is not None and not (isinstance(f, int) and 0 <= f < max(k, 1)):
                    probs.append(f"비트 '{b['id']}'의 f={f}는 범위 밖(항목 {k}개, 0~{k - 1} 또는 null)")
                    break
        return norm, [p for p in probs if not self._soft(p)]

    @staticmethod
    def _soft(p):
        """자막이 두 줄까지 들어가서 58자까지는 괜찮고, 문장 수는 ±2까지 허용한다(숫자·금지어·인과는 엄격)."""
        m = re.match(r"너무 길다\((\d+)자", p)
        if m:
            return int(m.group(1)) <= 58
        m = re.match(r"비트 '.+' 문장 수 (\d+)개 — (\d+)~(\d+)개", p)
        if m:
            n, lo, hi = map(int, m.groups())
            return lo - 2 <= n <= hi + 2
        return False

    def gen_section(self, sec, prev_last, tries=5):
        path = os.path.join(self.script_dir, f"{sec['id']}.json")
        if os.path.exists(path):
            return json.load(open(path, encoding="utf-8"))
        beats_txt = "\n".join(
            f"- id={b['id']} | 화면: {B.screen_text(b['visual'])}\n  화면 항목 수: {b.get('items', 0)}\n"
            f"  지시: {b['brief']}\n  문장 수: {b['min']}~{b['max']}개" for b in sec["beats"])
        prev_note = (f"직전 구간의 마지막 문장: \"{prev_last}\"\n" if prev_last
                     else "이 구간이 영상의 맨 처음이다(첫 문장이 훅이다).\n")
        feedback, last = "", None
        for attempt in range(tries):
            prompt = PROMPT.format(length=self.length, kind=self.kind, chapter=sec["chapter"],
                                   facts="\n".join(f"- {x}" for x in sec["facts"]), beats=beats_txt,
                                   lo=26, hi=44, prev_note=prev_note, feedback=feedback)
            data = pipeline.POOL.post(f"{pipeline.TEXT_MODEL}:generateContent",
                                      {"contents": [{"parts": [{"text": prompt}]}],
                                       "generationConfig": {"responseMimeType": "application/json",
                                                            "temperature": 0.5}})
            raw = data["candidates"][0]["content"]["parts"][0]["text"]
            try:
                out = json.loads(raw)
            except json.JSONDecodeError:
                feedback = "\n# 직전 시도는 JSON 파싱에 실패했다. 유효한 JSON만 출력하라."
                continue
            norm, probs = self._validate(sec, out)
            last = (norm, probs)
            if not probs:
                json.dump(norm, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                log(f"  ✓ {sec['id']} 대본 통과({attempt + 1}회차)")
                return norm
            log(f"  ↻ {sec['id']} {attempt + 1}회차 문제 {len(probs)}건: {probs[0][:70]}")
            feedback = ("\n# 직전 시도의 문제 (전부 고쳐서 다시 써라)\n" + "\n".join(f"- {p}" for p in probs[:14]))
        # ★2026-10-22: 10/17 주간 롱폼이 기사 제목을 그대로 옮긴 60자 문장 하나(한도 58자) 때문에 5회 다 실패하고
        #   통째로 죽었다. 남은 문제가 '너무 길다'뿐이면 그 문장만 쉼표·접속어미에서 기계적으로 둘로 나눠 통과시킨다.
        if last and all(p.startswith("너무 길다") for p in last[1]):
            norm = last[0]
            for b in norm["beats"]:
                b["sentences"], b["focus"] = _split_long(b["sentences"], b["focus"])
            if not [p for p in self._validate(sec, {"beats": [{"id": b["id"], "sentences": b["sentences"]} for b in norm["beats"]]})[1]
                    if not p.startswith("비트")]:
                json.dump(norm, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                log(f"  ✓ {sec['id']} 긴 문장 자동 분할 후 통과")
                return norm
        if last:
            json.dump({"FAILED": last[1], **last[0]},
                      open(os.path.join(self.script_dir, f"{sec['id']}.FAILED.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
        raise RuntimeError(f"[{sec['id']}] 대본 검증 {tries}회 실패: " + ("; ".join(last[1][:3]) if last else "no output"))

    def scripts(self, secs):
        prev_last, out = None, {}
        for sec in secs:
            for b in sec["beats"]:
                b["items"] = n_items(b["visual"])
            o = self.gen_section(sec, prev_last)
            out[sec["id"]] = {b["id"]: (b["sentences"], b.get("focus") or [None] * len(b["sentences"]))
                              for b in o["beats"]}
            prev_last = out[sec["id"]][sec["beats"][-1]["id"]][0][-1]
        return out

    @staticmethod
    def flatten(secs, scripts):
        rows = []
        for si, sec in enumerate(secs):
            for b in sec["beats"]:
                ss, fs = scripts[sec["id"]][b["id"]]
                if len(ss) >= 3 and len(set(fs)) == 1:      # 모든 문장에 같은 항목(대개 0)을 찍었으면 강조 안 함
                    fs = [None] * len(ss)
                for j, text in enumerate(ss):
                    f = fs[j] if j < len(fs) else None
                    rows.append({"text": text, "sec": si, "sec_id": sec["id"], "beat": b["id"],
                                 "visual": b["visual"], "focus": f if b.get("items", 0) >= 2 else None})
        return rows

    # ── TTS
    def synth(self, rows):
        hv.WORK = self.tts_dir
        seg_wavs, durs = [], []
        n = len(rows)
        for i, r in enumerate(rows):
            spoken = B.to_speech(r["text"])
            h = hashlib.sha1(f"{LF_SPEED}|{spoken}".encode("utf-8")).hexdigest()[:12]
            last = i == n - 1
            seg = os.path.join(self.tts_dir, f"seg_{h}{'_last' if last else ''}.wav")
            if not os.path.exists(seg):
                raw = os.path.join(self.tts_dir, f"raw_{h}.wav")
                hv._supertonic_synth(spoken, raw)
                gap = hv.LAST_SENTENCE_TAIL if last else hv.SENTENCE_GAP + 0.12
                hv._standardize(raw, seg, gap, hv._post_tempo_for(spoken))
            seg_wavs.append(seg)
            durs.append(clip_auto.wav_duration(seg))
            if (i + 1) % 25 == 0:
                log(f"  TTS {i + 1}/{n}")
        return seg_wavs, durs

    # ── 영상
    def build(self, secs, only_script=False):
        scripts = self.scripts(secs)
        rows = self.flatten(secs, scripts)
        log(f"대본 완료: 문장 {len(rows)}개 · {sum(len(r['text']) for r in rows)}자")
        if only_script:
            return {"rows": rows}
        seg_wavs, durs = self.synth(rows)
        total, starts, _ = B.report_timing(secs, rows, durs)
        log("프레임 렌더링...")
        zooms = B.assign_zoom(rows, durs)
        cards, t = [], 0.0
        for f in os.listdir(self.frame_dir):
            os.remove(os.path.join(self.frame_dir, f))
        for i, (r, d) in enumerate(zip(rows, durs)):
            sec = secs[r["sec"]]
            badge, bcol = sec["badge"] or ("", R.GREY)
            p = os.path.join(self.frame_dir, f"f_{i:04d}.png")
            R.render_frame(p, r["visual"], r["text"], sec["header"], badge, bcol, (t + d / 2) / total,
                           chapter=sec["chapter"], focus=r["focus"], zoom=zooms[i])
            cards.append(p)
            t += d
        clip_auto.WORK = self.build_dir
        log("영상 합성...")
        os.makedirs(os.path.dirname(self.out_mp4), exist_ok=True)
        clip_auto.build_video(cards, seg_wavs, durs, self.out_mp4)
        ids = {s["id"]: i for i, s in enumerate(secs)}
        groups = self.chapter_groups or [(s["chapter"], s["id"]) for s in secs if s["chapter"]]
        chapters = [f"{B.fmt_t(starts[ids[sid]])} {name}" for name, sid in groups if sid in ids]
        # 유튜브 챕터는 첫 줄 0:00, 각 10초 이상이어야 한다 — 짧은 챕터(마무리 등)는 빼고 검사
        meta = {"total_sec": total, "chapters": chapters, "sentences": len(rows),
                "script": [{"sec": r["sec_id"], "beat": r["beat"], "text": r["text"]} for r in rows]}
        json.dump(meta, open(os.path.splitext(self.out_mp4)[0] + ".meta.json", "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log(f"완성: {self.out_mp4} ({B.fmt_t(total)})")
        return meta
