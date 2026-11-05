# -*- coding: utf-8 -*-
"""상따도감 핵심 기능 5가지 — 실제 서비스가 매일 의존하는 경로를 외부 호출 없이 끝까지 검사한다.

  1. 장마감 데이터 수집      stock_lf_daily.collect      : 오늘 다룰 종목 선정, 거래대금 규칙, 내일 일정
  2. 공시 → 일정 이벤트      stock_lf_week_auto.stock_info: DART 공시에서 IR·납입·상장 일정과 지난주 움직임
  3. 음성 합성 폴백          stock_dialog.synth_lines    : 엔진이 실패해도 한 영상 안에서 목소리가 섞이지 않음
  4. YouTube 예약 업로드     youtube_upload.upload_long · stock_lf_daily.upload_scheduled
  5. 제작 전체 실행          stock_lf_daily.run · stock_lf_week_auto.run : 길이 검사·장부·패키지·TTS 예산

네이버·DART·YouTube·TTS·ffmpeg 는 전부 가짜다(네트워크·비용 없음)."""
import datetime
import importlib.util
import json
import os
import shutil
import sys
import types

import pytest

import market_calendar as MC
import stock_dialog as D
import stock_lf_daily as DL
import stock_lf_week_auto as A
import stock_ticker as T
import stock_video as sv
import synth
import tts_budget as TB

Dt = datetime.date
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


# ═════════════════════════════════════════════════════════
# 1. 장마감 데이터 수집
# ═════════════════════════════════════════════════════════
D_DAY = Dt(2026, 11, 5)            # 목 → 다음 거래일 11/6(금, 미국 10월 고용보고서 발표일)


def index_rows(sym, n):
    rows, c, day = [], 4000.0 if sym == "KOSPI" else 900.0, D_DAY - datetime.timedelta(days=14)
    while day <= D_DAY + datetime.timedelta(days=1):          # 미래 날짜 한 줄(필터되어야 함)
        if day.weekday() < 5:
            rows.append({"date": day.isoformat(), "close": c, "ratio": 0.5})
            c += 10
        day += datetime.timedelta(days=1)
    return rows[-n:]


SNAPS = {   # code: (이름, 등락률, 거래대금)
    "A1": ("크게오름", 12.0, 100e8), "A2": ("최근다룸", 5.0, 900e8), "A3": ("조금오름", 3.5, 50e8),
    "A4": ("보합대형", 0.1, 5000e8), "A5": ("내림", -8.0, 300e8), "A6": ("최근크게", -9.0, 10e8),
}


@pytest.fixture
def daily_sources(monkeypatch, tmp_path):
    monkeypatch.setattr(DL.LF, "fetch_index", index_rows, raising=False)
    monkeypatch.setattr(T, "MAJOR_TICKERS", {c: v[0] for c, v in SNAPS.items()})

    def snap(code):
        if code == "A3":
            raise RuntimeError("시세 실패")                    # 실패 종목은 건너뛰어야 한다
        nm, r, amt = SNAPS[code]
        return {"rate": r, "price": 10000, "trade_amount": int(amt), "high52": 0.0}
    monkeypatch.setattr(T, "_fetch_snapshot", snap)
    monkeypatch.setattr(DL, "_recent_codes", lambda n=2: {"A2", "A6"})
    monkeypatch.setattr(DL, "us_list", lambda s, e: [{"date": D_DAY, "name": "엔비디아", "sym": "NVDA", "when": "장 마감 후"}])
    monkeypatch.setattr(A, "_cache", lambda: {})
    monkeypatch.setattr(A, "CACHE_FILE", str(tmp_path / "cache.json"))
    nxt = Dt(2026, 11, 6)

    def info(code, name, F, verdicts, us, cache):
        ev = {"A1": [{"kind": "ir", "date": nxt, "time": "16:00"}], "A5": [{"kind": "pay", "date": nxt}],
              "A4": [{"kind": "list", "date": nxt}]}.get(code, [])
        return {"code": code, "name": name, "events": ev, "semi": [], "move": None, "score": 0}
    monkeypatch.setattr(A, "stock_info", info)
    monkeypatch.setattr(D, "fetch_company", lambda code: {"sector": "반도체"})
    monkeypatch.setattr(DL, "day_disc", lambda code, d: (True, None, 0))
    monkeypatch.setattr(A, "chart_rows", lambda code: [])
    monkeypatch.setattr(A, "google_news", lambda *a, **k: [])
    monkeypatch.setattr(T, "fetch_upper_limit_stocks", lambda top=3, pool=100: [
        {"code": "U1", "name": "상한1", "rate": 29.9, "trade_amount": 70e8}, {"code": "U2", "name": "상한2", "rate": 29.9, "trade_amount": 9e8}])
    monkeypatch.setattr(A, "EXTRA_FILE", str(tmp_path / "none.json"))
    monkeypatch.setattr(A, "ipo_week", lambda a, b: [
        {"start": nxt, "name": "새공모", "win": "11/6~11/9", "price": "10,000", "fixed": True, "broker": "가"},
        {"start": Dt(2026, 11, 4), "name": "끝공모", "win": "11/4~11/6", "price": "8,000", "fixed": True, "broker": "나"}])


def at_clock(monkeypatch, today, hh, mm):
    """collect 가 보는 '지금'을 고정 — 거래대금은 그날 16:05 이전 실행(15:40 스냅샷)일 때만 말한다."""
    class FD(datetime.date):
        @classmethod
        def today(cls):
            return today

    class FDT(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.datetime(today.year, today.month, today.day, hh, mm)
    fake = types.SimpleNamespace(date=FD, datetime=FDT, time=datetime.time, timedelta=datetime.timedelta)
    monkeypatch.setattr(DL, "datetime", fake)


@pytest.mark.parametrize("today, hh, mm, live", [(D_DAY, 15, 40, True), (D_DAY, 16, 6, False), (Dt(2026, 11, 6), 15, 40, False)])
def test_collect_trade_amount_rule(daily_sources, monkeypatch, today, hh, mm, live):
    at_clock(monkeypatch, today, hh, mm)
    assert DL.collect(D_DAY)["trade_ok"] is live


def test_collect_daily(daily_sources, monkeypatch):
    at_clock(monkeypatch, Dt(2026, 11, 6), 9, 0)
    X = DL.collect(D_DAY)
    assert X["next"] == Dt(2026, 11, 6)
    assert X["kospi"][-1][0] == D_DAY.isoformat() and len(X["kospi"]) == 7          # 오늘 이후 줄은 빠짐
    names = [m["name"] for m in X["movers"]]
    # 등락률 큰 순: ±7% 이상은 최근에 다뤘어도 포함, 3~7%는 최근 2편에 없을 때만, 최대 3개
    assert names == ["크게오름", "최근크게", "내림"]
    assert X["trade_ok"] is False                       # 과거 날짜(15:40 스냅샷 아님) → 거래대금 말하지 않음
    assert X["upper_n"] == 2 and [u["name"] for u in X["uppers"]] == ["상한1", "상한2"]
    items = X["items"]
    assert [x["p"] for x in items] == sorted(x["p"] for x in items)
    texts = [(x["when"], x["text"]) for x in items]
    assert ("내일", "미국 10월 고용보고서") in texts
    assert ("오늘 밤", "엔비디아 실적 (미국 장 마감 후)") in texts
    assert ("내일", "크게오름 기업설명회 16:00") in texts
    assert ("내일", "내림 신주 납입일") in texts and ("내일", "보합대형 신주 상장") in texts
    assert ("내일", "공모주 청약 시작 새공모") in texts and ("내일", "공모주 청약 마감 끝공모") in texts


def test_collect_fills_with_trade_amount_on_quiet_day(daily_sources, monkeypatch):
    quiet = {"Q1": ("작은1", 1.0, 10e8), "Q2": ("큰거래", 0.5, 9000e8), "Q3": ("중간", -1.2, 500e8), "Q4": ("최근", 0.1, 99999e8)}
    monkeypatch.setattr(T, "MAJOR_TICKERS", {c: v[0] for c, v in quiet.items()})
    monkeypatch.setattr(T, "_fetch_snapshot", lambda c: {"rate": quiet[c][1], "price": 1, "trade_amount": int(quiet[c][2]), "high52": 0.0})
    monkeypatch.setattr(DL, "_recent_codes", lambda n=2: {"Q4"})
    X = DL.collect(D_DAY)
    assert [m["name"] for m in X["movers"]] == ["큰거래", "중간"]   # 움직임 작은 날 → 거래대금 순, 최근 다룬 종목 제외


def test_collect_stops_when_index_not_ready(daily_sources, monkeypatch):
    monkeypatch.setattr(DL.LF, "fetch_index", lambda sym, n: [r for r in index_rows(sym, n) if r["date"] < D_DAY.isoformat()], raising=False)
    with pytest.raises(AssertionError, match="지수가 아직 없음"):
        DL.collect(D_DAY)


# ═════════════════════════════════════════════════════════
# 2. 공시 → 일정 이벤트 (주간)
# ═════════════════════════════════════════════════════════
def test_stock_info_events_from_dart(monkeypatch):
    import test_parse_rights_fixtures as RF
    sun = Dt(2026, 11, 8)
    F = {"sun": sun, "mon": Dt(2026, 11, 9), "fri": Dt(2026, 11, 13), "lmon": Dt(2026, 11, 2), "lfri": Dt(2026, 11, 6)}
    discs = [
        {"title": "기업설명회(IR)개최(안내공시)", "rcept_no": "IR1", "date": "20261030"},
        {"title": "기업설명회(IR)개최(안내공시)", "rcept_no": "IR2", "date": "20261001"},      # 지난 IR → 제외
        {"title": "기업설명회(IR)개최결과", "rcept_no": "IR3", "date": "20261102"},            # 결과 공시 → 제외
        {"title": "주요사항보고서(유상증자결정)", "rcept_no": "R1", "date": "20261002"},
        {"title": "[기재정정]주요사항보고서(유상증자결정)", "rcept_no": "R2", "date": "20261103"},
        {"title": "유상증자결정(종속회사의주요경영사항)", "rcept_no": "R3", "date": "20261001"},  # 납입이 주 밖 → 제외
    ]
    docs = {"IR1": "1. 일시 및 장소 일시 2026-11-12 16:00 장소 여의도", "IR2": "일시 및 장소 일시 2026-10-02 --:--",
            "IR3": "", "R1": RF.BODY_3RD.replace("2026년 12월 04일", "2026년 11월 10일"),
            "R2": RF.BODY_3RD.replace("2026년 12월 04일", "2026년 11월 10일"), "R3": RF.BODY_3RD}
    monkeypatch.setattr(A.WK, "dart_range", lambda code, a, b: discs, raising=False)
    monkeypatch.setattr(A, "_doc", lambda rcept, cache: docs[rcept])
    monkeypatch.setattr(A, "classify_day", lambda code, d: ("영업 잠정실적을 공시했습니다", "영업(잠정)실적"))
    verdicts = [{"code": "000660", "date": "2026-11-04", "rate": 8.2, "close": 1}, {"code": "000660", "date": "2026-11-03", "rate": -3.0},
                {"code": "000660", "date": "2026-10-28", "rate": 25.0}]                 # 지난주 밖 → 무시
    us = [{"date": Dt(2026, 11, 11), "name": "AMD", "sym": "AMD", "when": "장 마감 후"},
          {"date": Dt(2026, 11, 12), "name": "암젠", "sym": "AMGN", "when": "장 시작 전"}]
    info = A.stock_info("000660", "SK하이닉스", F, verdicts, us, {})
    kinds = [(e["kind"], e["date"]) for e in info["events"]]
    assert kinds == [("pay", Dt(2026, 11, 10)), ("ir", Dt(2026, 11, 12))]          # 정정 2건은 하나로, 날짜순
    ir = info["events"][1]
    assert ir["time"] == "16:00"
    pay = info["events"][0]
    assert pay["fix"] is True and pay["disc_date"] == Dt(2026, 11, 3)               # 같은 날짜·종류는 마지막(정정) 공시
    assert pay["size"] == 12_500_000_000
    assert info["move"]["rate"] == 8.2 and info["move"]["date"] == Dt(2026, 11, 4)
    assert [e["name"] for e in info["semi"]] == ["AMD"]                              # 반도체 종목만 반도체 실적 연결
    assert info["score"] == 4 + 2 + 2 + (1 if "000660" in T.MAJOR_TICKERS else 0) + 3


def test_stock_info_dart_failure_is_empty_not_crash(monkeypatch):
    def boom(*a):
        raise RuntimeError("DART 장애")
    monkeypatch.setattr(A.WK, "dart_range", boom, raising=False)
    F = {"sun": Dt(2026, 11, 8), "mon": Dt(2026, 11, 9), "fri": Dt(2026, 11, 13), "lmon": Dt(2026, 11, 2), "lfri": Dt(2026, 11, 6)}
    info = A.stock_info("123450", "가나", F, [], [], {})
    assert info["events"] == [] and info["move"] is None and info["score"] == 0


# ═════════════════════════════════════════════════════════
# 3. 음성 합성 폴백 — 한 영상 안에서 목소리가 섞이지 않아야 한다
# ═════════════════════════════════════════════════════════
@pytest.fixture
def tts(monkeypatch, tmp_path):
    calls = []
    fail = {"typecast": set(), "openai": set(), "supertonic": set()}

    def eng(name):
        def f(text, who, *rest):
            out = rest[-1]
            i = int(os.path.basename(out)[4:6])
            if i in fail[name]:
                raise RuntimeError(f"{name} 실패")
            calls.append((name, i))
        return f
    monkeypatch.setattr(D, "_typecast_tts", eng("typecast"))
    monkeypatch.setattr(D, "_openai_tts", eng("openai"))
    monkeypatch.setattr(D, "_supertonic_tts", eng("supertonic"))
    monkeypatch.setattr(D, "DWORK", str(tmp_path))
    ff = []
    monkeypatch.setattr(D.clip_auto, "run_ffmpeg", lambda args, quiet=False: ff.append(args), raising=False)
    monkeypatch.setattr(D.clip_auto, "wav_duration", lambda p: 2.0, raising=False)
    monkeypatch.setattr(D, "TTS_ENGINE", "typecast")
    monkeypatch.setattr(D, "_tc", {})
    lines = [{"who": "owl" if i % 2 else "ant", "face": "base", "text": f"{i}번 대사", "show": "x"} for i in range(5)]

    def final_engines():
        last = {}
        for name, i in calls:
            last[i] = name
        return [last[i] for i in range(len(lines))]
    return types.SimpleNamespace(lines=lines, calls=calls, fail=fail, final=final_engines, ff=ff)


def test_tts_typecast_all_lines(tts):
    segs, durs = D.synth_lines(tts.lines)
    assert tts.final() == ["typecast"] * 5 and len(segs) == 5 and sum(durs) == 10.0
    assert all("atempo=1.0" in " ".join(a) for a in tts.ff)            # 배속은 타입캐스트 서버가 처리


def test_tts_typecast_fails_midway_redoes_whole_video_with_openai(tts):
    tts.fail["typecast"].add(2)
    D.synth_lines(tts.lines)
    assert tts.final() == ["openai"] * 5 and D._tc.get("dead") is True
    assert all(f"atempo={D.TEMPO}" in " ".join(a) for a in tts.ff[-5:])


def test_tts_openai_fails_midway_does_not_mix_voices(tts):
    # 회귀: OpenAI 가 3번째 줄에서 실패하면 그 줄만 슈퍼토닉 → 한 영상에 목소리 2종
    D._tc["dead"] = True
    tts.fail["openai"].add(2)
    D.synth_lines(tts.lines)
    assert tts.final() == ["supertonic"] * 5


def test_tts_openai_fails_first_line_does_not_mix_voices(tts):
    # 회귀: 첫 줄만 슈퍼토닉, 나머지는 OpenAI 로 다시 돌아갔다
    D._tc["dead"] = True
    tts.fail["openai"].add(0)
    D.synth_lines(tts.lines)
    assert tts.final() == ["supertonic"] * 5


def test_tts_openai_engine_setting(tts, monkeypatch):
    monkeypatch.setattr(D, "TTS_ENGINE", "openai")
    D.synth_lines(tts.lines)
    assert tts.final() == ["openai"] * 5


# ═════════════════════════════════════════════════════════
# 4. YouTube 예약 업로드
# ═════════════════════════════════════════════════════════
@pytest.fixture
def YU(tmp_path, monkeypatch):
    src = tmp_path / "youtube_upload_copy.py"
    shutil.copy(os.path.join(ROOT, "youtube_upload.py"), src)
    spec = importlib.util.spec_from_file_location("youtube_upload_under_test", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rec = types.SimpleNamespace(body=None, thumb=None, thumb_fail=False)

    class Req:
        n = 0

        def next_chunk(self):
            Req.n += 1
            return None, ({"id": "VID123abc"} if Req.n >= 2 else None)          # 재개 업로드: 두 번째 조각에서 완료

    class YT:
        def videos(self):
            yt = self

            class V:
                def insert(self, part, body, media_body):
                    rec.body, rec.part = body, part
                    return Req()
            return V()

        def thumbnails(self):
            class Th:
                def set(self, videoId, media_body):
                    rec.thumb = videoId

                    class Ex:
                        def execute(self):
                            if rec.thumb_fail:
                                raise RuntimeError("썸네일 권한 없음")
                    return Ex()
            return Th()
    g = types.ModuleType("googleapiclient")
    disc = types.ModuleType("googleapiclient.discovery")
    disc.build = lambda *a, **k: YT()
    http = types.ModuleType("googleapiclient.http")
    http.MediaFileUpload = lambda path, **k: ("media", path)
    for k, v in {"googleapiclient": g, "googleapiclient.discovery": disc, "googleapiclient.http": http}.items():
        monkeypatch.setitem(sys.modules, k, v)
    monkeypatch.setattr(mod, "_get_credentials", lambda interactive=False, channel="default", account=None: "creds")
    mod.rec = rec
    return mod


KST = datetime.timezone(datetime.timedelta(hours=9))


def test_upload_long_scheduled(YU):
    url, terr = YU.upload_long("v.mp4", "가" * 120, "  설명  ", tags=["#주식", " ", "코스피"] + [f"t{i}" for i in range(20)],
                               privacy="public", publish_at=datetime.datetime(2026, 11, 5, 19, 0, tzinfo=KST), channel="stock", thumbnail="t.png")
    b = YU.rec.body
    assert url == "https://youtu.be/VID123abc" and terr is None
    assert b["status"]["privacyStatus"] == "private"                       # 예약 공개는 반드시 private
    assert b["status"]["publishAt"] == "2026-11-05T10:00:00Z"              # KST 19:00 = UTC 10:00
    assert len(b["snippet"]["title"]) == 100 and b["snippet"]["description"] == "설명"
    assert b["snippet"]["tags"][:2] == ["주식", "코스피"] and len(b["snippet"]["tags"]) == 15
    assert YU.rec.thumb == "VID123abc"


def test_upload_long_thumbnail_failure_keeps_upload(YU):
    YU.rec.thumb_fail = True
    url, terr = YU.upload_long("v.mp4", "제목", "설명", thumbnail="t.png")
    assert url.endswith("VID123abc") and "썸네일 권한 없음" in terr
    assert YU.rec.body["status"]["privacyStatus"] == "public" and "publishAt" not in YU.rec.body["status"]


def test_upload_scheduled_daily(monkeypatch):
    when = datetime.datetime(2026, 11, 5, 19, 0)
    monkeypatch.setattr(T, "publish_time", lambda: when)
    got = {}

    def up(mp4, title, desc, **k):
        got.update(k, mp4=mp4, title=title)
        return "https://youtu.be/XYZ", None
    monkeypatch.setattr(DL.YU, "upload_long", up, raising=False)
    monkeypatch.setattr(sv, "add_to_playlist", lambda url, key: (_ for _ in ()).throw(RuntimeError("재생목록 실패")))
    pkg = {"mp4": "a.mp4", "titles": ["제목1", "제목2"], "description": "d", "tags": ["t"], "thumb": "th.png"}
    url, terr, w = DL.upload_scheduled(pkg)
    assert (url, terr, w) == ("https://youtu.be/XYZ", None, when)        # 재생목록 실패해도 업로드 결과는 그대로
    assert got["privacy"] == "private" and got["publish_at"] == when and got["channel"] == sv.CHANNEL
    assert got["title"] == "제목1" and got["thumbnail"] == "th.png" and got["category_id"] == "25"


# ═════════════════════════════════════════════════════════
# 5. 제작 전체 실행 (수집 → 대본 → 음성 → 렌더 → 패키지 → 업로드·장부)
# ═════════════════════════════════════════════════════════
@pytest.fixture
def pipeline_env(monkeypatch, tmp_path):
    rec = types.SimpleNamespace(render=0, mux=0, notify=None, offer=None)
    monkeypatch.setattr(sv, "OUT", str(tmp_path / "out"))
    monkeypatch.setattr(DL, "OUT_DIR", str(tmp_path / "lf"))
    monkeypatch.setattr(A, "OUT_DIR", str(tmp_path / "lf"))
    os.makedirs(tmp_path / "lf")
    monkeypatch.setattr(DL, "LEDGER", str(tmp_path / "daily_ledger.json"))
    monkeypatch.setattr(TB, "FILE", str(tmp_path / "tc_usage.json"))
    monkeypatch.setattr(D, "TTS_ENGINE", "typecast")
    monkeypatch.setattr(D, "_tc", {})
    rec.durs = None
    monkeypatch.setattr(D, "synth_lines", lambda lines: ([f"s{i}" for i in range(len(lines))], rec.durs or [3.0] * len(lines)))

    def render(scenes, lines, durs, out, period, head=None, only_times=None):
        rec.render += 1
        return [(0.0, "whoosh")], sum(durs)
    monkeypatch.setattr(DL.C, "render", render)
    monkeypatch.setattr(D, "mux", lambda *a: setattr(rec, "mux", rec.mux + 1))
    monkeypatch.setattr(DL, "make_thumb", lambda *a: None)
    monkeypatch.setattr(A, "make_thumb", lambda *a: None)
    monkeypatch.setattr(A, "google_news", lambda *a, **k: [])
    monkeypatch.setattr(A, "day_earnings", lambda code, d: None)
    PB = sys.modules["stock_lf_publish"]
    monkeypatch.setattr(PB, "lf_ledger", lambda: [], raising=False)
    monkeypatch.setattr(PB, "LF_LEDGER", str(tmp_path / "lf_ledger.json"), raising=False)
    monkeypatch.setattr(PB, "offer", lambda pkg: setattr(rec, "offer", pkg), raising=False)
    monkeypatch.setattr(DL, "upload_scheduled", lambda pkg: ("https://youtu.be/NEW", None, datetime.datetime(2026, 11, 3, 19)))
    monkeypatch.setattr(DL, "notify_and_wait", lambda pkg, url, terr, when: setattr(rec, "notify", (url, when)))
    rec.tmp = tmp_path
    return rec


def chars_of(lines):
    return TB.chars_of(lines)


def test_daily_run_end_to_end(pipeline_env, monkeypatch):
    X = synth.daily_X(1)
    monkeypatch.setattr(DL, "collect", lambda d: X)
    pkg = DL.run(X["d"])
    assert pipeline_env.render == 1 and pipeline_env.mux == 1
    assert os.path.exists(os.path.splitext(pkg["mp4"])[0] + ".publish.json")
    assert pkg["kind"] == "daily" and pkg["titles"] and pkg["chapters"][0].startswith("0:00")
    led = json.load(open(DL.LEDGER, encoding="utf-8"))
    assert led[-1]["codes"] == [m["code"] for m in X["movers"]] and led[-1]["url"] == "https://youtu.be/NEW"
    assert json.load(open(pipeline_env.tmp / "lf_ledger.json", encoding="utf-8"))[-1]["kind"] == "daily"
    assert pipeline_env.notify[0] == "https://youtu.be/NEW"
    lines = DL.build_script(synth.daily_X(1))[0]
    assert json.load(open(TB.FILE, encoding="utf-8"))["chars"] == chars_of(lines)       # 타입캐스트 사용량 장부


@pytest.mark.parametrize("sec, msg", [(400.0, "5분 초과"), (1.0, "재료 부족")])
def test_daily_run_length_guards_stop_before_render(pipeline_env, monkeypatch, sec, msg):
    X = synth.daily_X(1)
    monkeypatch.setattr(DL, "collect", lambda d: X)
    n = len(DL.build_script(synth.daily_X(1))[0])
    pipeline_env.durs = [sec / n] * n
    with pytest.raises(RuntimeError, match=msg):
        DL.run(X["d"])
    assert pipeline_env.render == 0 and pipeline_env.notify is None and not os.path.exists(DL.LEDGER)


def test_daily_run_stops_on_lint_failure(pipeline_env, monkeypatch):
    X = synth.daily_X(1)
    X["movers"][0]["news"] = [{"office": "연합뉴스", "title": "주가 폭등 기대"}]          # 금지어가 대사에 인용됨
    monkeypatch.setattr(DL, "collect", lambda d: X)
    with pytest.raises(RuntimeError, match="금지어"):
        DL.run(X["d"])
    assert pipeline_env.render == 0


def test_weekly_run_end_to_end_records_tts_budget(pipeline_env, monkeypatch):
    F = synth.week_F(2)
    monkeypatch.setattr(A, "collect", lambda sun: F)
    lines = A.build_script(synth.week_F(2))[0]
    pipeline_env.durs = [200.0 / len(lines)] * len(lines)
    pkg = A.run(F["sun"], send=True)
    assert pipeline_env.render == 1 and pipeline_env.offer is pkg and pkg["kind"] == "preview"
    assert os.path.exists(os.path.splitext(pkg["mp4"])[0] + ".publish.json")
    # 회귀: 주간 영상은 타입캐스트 예산 장부(tts_budget)를 거치지 않아 사용량이 기록되지 않았다
    assert json.load(open(TB.FILE, encoding="utf-8"))["chars"] == chars_of(lines)


def test_weekly_run_switches_to_openai_when_budget_exhausted(pipeline_env, monkeypatch):
    F = synth.week_F(2)
    monkeypatch.setattr(A, "collect", lambda sun: F)
    m = datetime.date.today().strftime("%Y-%m")
    json.dump({"month": m, "chars": TB.LIMIT}, open(TB.FILE, "w", encoding="utf-8"))
    n = len(A.build_script(synth.week_F(2))[0])
    pipeline_env.durs = [200.0 / n] * n
    A.run(F["sun"], send=False)
    assert D._tc.get("dead") is True                                       # 한도 초과 → OpenAI 음성
    assert json.load(open(TB.FILE, encoding="utf-8"))["chars"] == TB.LIMIT  # OpenAI 로 만든 건 장부에 더하지 않음
