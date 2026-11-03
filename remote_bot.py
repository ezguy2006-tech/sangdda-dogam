# -*- coding: utf-8 -*-
r"""폰에서 이 PC를 조종하는 텔레그램 원격 봇.

사용자 요청(2026-08-16): "클로드 원격 가능하게 해줘" → 밖에서 폰으로 이 PC의
영상 제작·발행 파이프라인을 돌리는 방식으로 확정.

★설계 원칙 — 이 봇은 **셸을 열어주지 않는다.**
텔레그램에서 받은 글자를 명령줄에 그대로 넘기면 그 순간 이 PC는 인터넷에 뚫린
원격 실행 서버가 된다. 그래서:
  ① 실행할 수 있는 건 아래 `JOBS`에 **미리 적어둔 argv 목록뿐**이다. shell=True 안 쓴다.
  ② 사용자가 넣을 수 있는 값은 **정수 하나(소재 번호)**뿐이고, 범위까지 검사한다.
  ③ `OWNER` 채팅에서 온 메시지만 처리한다. 다른 사람이 봇을 찾아 말을 걸어도 무시한다.
     (텔레그램은 발신자를 위조할 수 없으므로 이 잠금이 사실상 유일하고 확실한 방어선이다.)
  ④ 토큰·경로 같은 건 절대 답장에 싣지 않는다.

★★봇 토큰은 **기존 봇과 달라야 한다.** 토큰 하나당 getUpdates 소비자는 1개뿐이라
업무자동화 봇과 같은 토큰을 쓰면 서로 메시지를 훔쳐간다([[telegram-single-poller-gotcha]]).
BotFather에서 새 봇을 만들어 `clip-auto\.env`에 직접 넣을 것:
    TELEGRAM_BOT_TOKEN_REMOTE=새로_발급받은_토큰

실행:
    python remote_bot.py              # 폴링 시작 (계속 떠 있어야 함)
    python remote_bot.py --check      # 설정만 확인하고 종료
"""
import argparse
import os
import subprocess
import sys
import threading
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import pipeline  # noqa: E402
import marine_survival_topics as mst  # noqa: E402

PY = sys.executable
LOG_DIR = os.path.join(BASE, "remote_logs")
POLL_TIMEOUT = 50          # 롱폴링. 짧게 잡으면 텔레그램 API를 쓸데없이 두드린다.
TAIL_LINES = 12            # 작업이 끝났을 때 돌려줄 로그 꼬리 줄 수


# ─────────────────────────────────────────────────────────
# 실행 가능한 작업 — 여기 없는 건 어떤 방법으로도 못 돌린다
# ─────────────────────────────────────────────────────────
# argv는 **완성된 리스트**로 적는다. 문자열을 조립해 셸에 넘기지 않는다.
# `arg`가 True인 작업만 뒤에 정수 하나를 받는다(소재 번호).
JOBS = {
    "해양":   {"argv": [PY, "marine_video.py", "--test", "--flow", "--survival"],
              "arg": True, "desc": "해양 생존 쇼츠 1편 (소재 번호 필요)"},
    "핫이슈": {"argv": [PY, "hotissue_video.py", "--run"],
              "arg": False, "desc": "핫이슈 쇼츠 (승인 대기까지)"},
    "상따":   {"argv": [PY, "stock_video.py", "--run"],
              "arg": False, "desc": "상따도감 주식 쇼츠"},
    "업무":   {"argv": [PY, "pipeline.py", "--run"],
              "arg": False, "desc": "업무 자동화 파이프라인 (주제 전송 + 승인 대기)"},
    # ★대본 검수 메시지의 "🎬 제작 시작" 버튼이 부르는 작업.
    # Claude가 미리 써둔 draft를 읽어 TTS→CLEAN/INFO 이미지→4초 클립→합성까지 한 번에 돈다.
    # 대본이 없으면 스크립트가 스스로 멈춘다(빈 대본으로 크레딧을 쓰지 않게).
    "엔지니어링": {"argv": [PY, "marine_eng.py", "--auto", "--topic"],
                "arg": True, "desc": "해양 공학 쇼츠 제작 (대본 승인 후, 소재 번호 필요)"},
}

MENU = [[("🚢 해양 소재 보기", "topics")],
        [("📰 핫이슈", "job:핫이슈"), ("📈 상따", "job:상따")],
        [("🗂 업무 파이프라인", "job:업무")],
        [("📊 상태", "status"), ("⏹ 중지", "stop")]]

HELP = (
    "📱 <b>원격 조종</b>\n\n"
    "/해양 6 — 해양 생존 쇼츠 (소재 6번)\n"
    "/소재 — 안 쓴 해양 소재 목록\n"
    "/핫이슈 · /상따 · /업무 — 각 파이프라인 실행\n"
    "/상태 — 지금 도는 작업\n"
    "/중지 — 도는 작업 중단\n"
    "/도움 — 이 안내\n\n"
    "한 번에 한 작업만 돕니다 — 파이프라인들이 크롬 프로필 하나를 같이 쓰기 때문입니다."
)


# ─────────────────────────────────────────────────────────
# 설정
# ─────────────────────────────────────────────────────────
def token():
    t = pipeline.CFG.get("TELEGRAM_BOT_TOKEN_REMOTE", "")
    if not t:
        raise SystemExit(
            "❌ TELEGRAM_BOT_TOKEN_REMOTE가 없습니다.\n"
            "   BotFather에서 새 봇을 만들고 clip-auto\\.env 에 직접 넣어주세요:\n"
            "       TELEGRAM_BOT_TOKEN_REMOTE=발급받은토큰\n"
            "   ※ 기존 봇 토큰을 재사용하면 두 봇이 서로 메시지를 훔쳐갑니다.")
    return t


def owner():
    """이 채팅에서 온 메시지만 처리한다. 나머지는 전부 버린다."""
    cid = pipeline.load_state().get("chat_id") or pipeline.CFG.get("TELEGRAM_CHAT_ID", "")
    if not cid:
        raise SystemExit("❌ chat_id를 못 찾았습니다. 업무자동화 봇을 한 번 써서 state.json을 만들거나 "
                         "clip-auto\\.env 에 TELEGRAM_CHAT_ID를 넣어주세요.")
    return str(cid)


# ─────────────────────────────────────────────────────────
# 작업 실행 — 동시에 하나만
# ─────────────────────────────────────────────────────────
class Runner:
    r"""돌고 있는 작업 하나를 들고 있는다.

    ★한 번에 하나만 돌린다. 해양·핫이슈·카드뉴스가 전부 `insta-cardnews\chrome_profile`
    하나를 점유해서 겹치면 크롬 ProcessSingleton 충돌로 둘 다 죽는다([[flow-web-automation]]).
    """

    def __init__(self):
        self.proc = None
        self.name = ""
        self.started = 0.0
        self.log_path = ""
        self.lock = threading.Lock()

    def busy(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, name, argv, on_done):
        with self.lock:
            if self.busy():
                return False
            os.makedirs(LOG_DIR, exist_ok=True)
            self.log_path = os.path.join(LOG_DIR, f"{name}_{time.strftime('%m%d_%H%M%S')}.log")
            f = open(self.log_path, "w", encoding="utf-8")
            # cwd를 고정한다 — 스크립트들이 상대경로로 clip-auto\.env 등을 찾는다.
            self.proc = subprocess.Popen(argv, cwd=BASE, stdout=f, stderr=subprocess.STDOUT,
                                         text=True, encoding="utf-8", errors="replace")
            self.name = name
            self.started = time.time()
        threading.Thread(target=self._watch, args=(f, on_done), daemon=True).start()
        return True

    def _watch(self, fh, on_done):
        code = self.proc.wait()
        fh.close()
        on_done(self.name, code, self.log_path, time.time() - self.started)
        self.proc = None

    def stop(self):
        if not self.busy():
            return False
        # 자식(크롬 등)까지 확실히 끊는다. terminate()만으로는 크롬이 남아 프로필을 잠근다.
        subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                       capture_output=True)
        return True


RUN = Runner()


def tail(path, n=TAIL_LINES):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip() for ln in f if ln.strip()]
        return "\n".join(lines[-n:])[:1500] or "(출력 없음)"
    except OSError:
        return "(로그를 읽지 못했습니다)"


# ─────────────────────────────────────────────────────────
# 명령 처리
# ─────────────────────────────────────────────────────────
def unused_topics(limit=12):
    # ★대장의 미사용 표시는 빈칸이 아니라 문자열 "0"이다 (marine_survival_topics.fill이 그렇게 쓴다).
    # 빈칸으로 판단하면 전부 "사용됨"으로 보여 목록이 통째로 빈다 — 실측으로 밟은 함정.
    rows = [r for r in mst.load_ledger() if r.get("used") != "1"]
    return rows[:limit]


def launch(chat, name, extra=None):
    """JOBS에 있는 작업만 돌린다. extra는 이미 검증된 정수 문자열이어야 한다."""
    job = JOBS.get(name)
    if not job:
        pipeline.send(chat, f"모르는 명령입니다: {name}", token=token())
        return
    if RUN.busy():
        el = int(time.time() - RUN.started)
        pipeline.send(chat, f"⏳ 이미 <b>{RUN.name}</b>이(가) 도는 중입니다 ({el // 60}분 {el % 60}초). "
                            f"먼저 /중지 하거나 끝날 때까지 기다려주세요.", token=token())
        return

    argv = list(job["argv"])
    if job["arg"]:
        if extra is None:
            pipeline.send(chat, "소재 번호가 필요합니다. 예: <code>/해양 6</code>\n"
                                "번호는 /소재 로 확인하세요.", token=token())
            return
        # 버튼(callback_data) 경로도 텍스트 경로와 같은 검사를 거친다 — 명령줄에 닿는 값은 대장에 있는 정수뿐
        if not extra.isdigit() or extra not in {str(r["id"]) for r in mst.load_ledger()}:
            pipeline.send(chat, "잘못된 소재 번호입니다. /소재 로 확인해주세요.", token=token())
            return
        argv.append(extra)
    elif extra is not None:
        return                                   # 인자를 받지 않는 작업에 인자가 붙어 오면 버린다

    def done(nm, code, log_path, secs):
        icon = "✅" if code == 0 else "❌"
        pipeline.send(chat, f"{icon} <b>{nm}</b> 종료 (코드 {code}, {int(secs) // 60}분 "
                            f"{int(secs) % 60}초)\n\n<pre>{_esc(tail(log_path))}</pre>",
                      token=token())

    if RUN.start(name, argv, done):
        label = f"{name} {extra}" if extra else name
        pipeline.send(chat, f"▶️ <b>{label}</b> 시작했습니다. 끝나면 알려드릴게요.", token=token())


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def handle_text(chat, text):
    t = (text or "").strip()
    if not t:
        return
    parts = t.lstrip("/").split()
    cmd = parts[0]
    arg = parts[1] if len(parts) > 1 else None

    if cmd in ("도움", "help", "start", "시작"):
        pipeline.send(chat, HELP, buttons=MENU, token=token())
        return
    if cmd in ("상태", "status"):
        send_status(chat)
        return
    if cmd in ("중지", "stop"):
        pipeline.send(chat, "⏹ 중지했습니다." if RUN.stop() else "도는 작업이 없습니다.",
                      token=token())
        return
    if cmd in ("소재", "topics"):
        send_topics(chat)
        return
    if cmd in JOBS:
        extra = None
        if JOBS[cmd]["arg"]:
            # ★사용자 입력이 명령줄에 닿는 유일한 지점 — 정수인지, 실제로 있는 번호인지 본다.
            if not (arg or "").isdigit():
                pipeline.send(chat, f"번호를 붙여주세요. 예: <code>/{cmd} 6</code>", token=token())
                return
            ids = {str(r["id"]) for r in mst.load_ledger()}
            if arg not in ids:
                pipeline.send(chat, f"{arg}번 소재가 대장에 없습니다. /소재 로 확인해주세요.",
                              token=token())
                return
            extra = arg
        launch(chat, cmd, extra)
        return
    pipeline.send(chat, "모르는 명령입니다.\n\n" + HELP, buttons=MENU, token=token())


def send_status(chat):
    if RUN.busy():
        el = int(time.time() - RUN.started)
        msg = (f"🟢 <b>{RUN.name}</b> 실행 중 ({el // 60}분 {el % 60}초)\n\n"
               f"<pre>{_esc(tail(RUN.log_path, 8))}</pre>")
    else:
        msg = "⚪ 도는 작업이 없습니다."
    pipeline.send(chat, msg, buttons=MENU, token=token())


def send_topics(chat):
    rows = unused_topics()
    if not rows:
        pipeline.send(chat, "안 쓴 해양 소재가 없습니다. 대장을 채워주세요.", token=token())
        return
    lines = [f"<b>{r['id']}</b>. [{r['category']}] {r['title']}" for r in rows]
    btns = [[(f"{r['id']}번 제작", f"job:해양:{r['id']}")] for r in rows[:6]]
    pipeline.send(chat, "🚢 안 쓴 해양 소재\n\n" + "\n".join(lines)
                  + "\n\n번호로도 됩니다: <code>/해양 6</code>", buttons=btns, token=token())


def handle_callback(chat, data):
    if data == "status":
        send_status(chat)
    elif data == "stop":
        pipeline.send(chat, "⏹ 중지했습니다." if RUN.stop() else "도는 작업이 없습니다.",
                      token=token())
    elif data == "topics":
        send_topics(chat)
    elif data.startswith("job:"):
        p = data.split(":")
        launch(chat, p[1], p[2] if len(p) > 2 else None)


# ─────────────────────────────────────────────────────────
# 폴링
# ─────────────────────────────────────────────────────────
def serve():
    tok, own = token(), owner()
    pipeline.log(f"원격 봇 시작 — 이 채팅만 받습니다 (chat_id …{own[-4:]})")
    pipeline.send(own, "📱 원격 봇이 켜졌습니다.\n\n" + HELP, buttons=MENU, token=tok)

    offset = None
    while True:
        try:
            ups = pipeline.tg("getUpdates", token=tok, offset=offset, timeout=POLL_TIMEOUT,
                              allowed_updates=["message", "callback_query"])
        except Exception as e:
            pipeline.log(f"  폴링 오류(재시도): {str(e)[:80]}")
            time.sleep(5)
            continue

        for up in ups:
            offset = up["update_id"] + 1
            cb, msg = up.get("callback_query"), up.get("message")
            src = cb["message"] if cb else msg
            if not src:
                continue
            chat = str(src["chat"]["id"])
            # ★주인 외의 채팅은 조용히 버린다. 답장조차 하지 않는다 —
            #   응답을 주면 봇이 살아있다는 것과 명령 체계를 알려주는 셈이다.
            if chat != own:
                pipeline.log(f"  ⚠ 외부 채팅 무시 (…{chat[-4:]})")
                continue
            try:
                if cb:
                    try:
                        pipeline.tg("answerCallbackQuery", token=tok,
                                    callback_query_id=cb["id"])
                    except Exception:
                        pass
                    handle_callback(chat, cb.get("data") or "")
                else:
                    handle_text(chat, msg.get("text"))
            except Exception as e:
                pipeline.log(f"  처리 오류: {str(e)[:200]}")
                try:
                    pipeline.send(chat, f"⚠️ 오류가 났습니다.\n{_esc(str(e)[:300])}", token=tok)
                except Exception:
                    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="설정만 확인")
    args = ap.parse_args()

    if args.check:
        tok, own = token(), owner()
        me = pipeline.tg("getMe", token=tok)
        print(f"✅ 봇: @{me.get('username')}")
        print(f"✅ 주인 chat_id: …{own[-4:]}")
        print(f"✅ 실행 가능한 작업: {', '.join(JOBS)}")
        return 0

    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
