# -*- coding: utf-8 -*-
r"""타입캐스트(Typecast) TTS — 슈퍼토닉 대체용.

사용자 요청(2026-08-16): "타입캐스트 무료버전, 필재 보이스, 1.3배속".

★슈퍼토닉과 다른 점: 배속을 **서버가 처리한다**(`output.audio_tempo`, 0.5~2.0).
슈퍼토닉은 짧은 문장에 speed를 과하게 먹여 끝말이 뭉개져서 "모델 speed를 낮추고 뒤에서
atempo로 보정"하는 요령이 필요했는데([[marine-narration-supertonic]]), 여기선 그냥 1.3을 준다.

★API 키는 이 파일에 넣지 않는다. `clip-auto\.env`에 아래 줄을 직접 추가할 것:
    TYPECAST_API_KEY=발급받은키
    TYPECAST_VOICE_ID=tc_xxxxxxxx      (--voices 로 찾아서 채운다)

python typecast_tts.py --voices              사용 가능한 목소리 목록
python typecast_tts.py --voices 필재          이름으로 검색
python typecast_tts.py --test "안녕하세요"     한 문장 합성해보기
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import wave

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

API_TTS = "https://api.typecast.ai/v1/text-to-speech"
API_VOICES = "https://api.typecast.ai/v2/voices"
MODEL = "ssfm-v30"          # 최신 모델. 문제가 생기면 ssfm-v21(안정판)으로 내린다.

DEFAULT_SPEED = 1.3         # 사용자 지정
SENTENCE_GAP = 0.02         # 문장 사이 최소 간격
LAST_SENTENCE_TAIL = 0.5    # 마지막 문장 꼬리 여유 (끝 잘림 체감 방지)


def _cfg(key, default=""):
    """clip-auto\\.env에서 값을 읽는다 (pipeline.CFG와 같은 파일)."""
    import pipeline
    return pipeline.CFG.get(key, os.environ.get(key, default))


def _api_key():
    k = _cfg("TYPECAST_API_KEY")
    if not k:
        raise RuntimeError(
            "TYPECAST_API_KEY가 없습니다. clip-auto\\.env 에 다음 줄을 추가하세요:\n"
            "    TYPECAST_API_KEY=발급받은키")
    return k


def _post(url, body):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"X-API-KEY": _api_key(), "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        # ★에러 본문을 반드시 읽어야 원인을 안다. 안 읽으면 그냥 "400 Bad Request"만 남는다
        # (stock_video의 텔레그램 400 사고와 같은 교훈).
        detail = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"타입캐스트 {e.code}: {detail}") from None


def list_voices(keyword=None):
    req = urllib.request.Request(API_VOICES, headers={"X-API-KEY": _api_key()})
    with urllib.request.urlopen(req, timeout=60) as r:
        voices = json.loads(r.read().decode("utf-8"))
    if keyword:
        voices = [v for v in voices
                  if keyword.lower() in json.dumps(v, ensure_ascii=False).lower()]
    return voices


def synth_raw(text, out_path, voice_id=None, speed=DEFAULT_SPEED, fmt="wav"):
    """한 문장을 합성해 파일로 저장한다. 배속은 서버가 처리한다."""
    voice_id = voice_id or _cfg("TYPECAST_VOICE_ID")
    if not voice_id:
        raise RuntimeError(
            "TYPECAST_VOICE_ID가 없습니다. `python typecast_tts.py --voices 필재`로 찾아서 "
            "clip-auto\\.env 에 TYPECAST_VOICE_ID=tc_... 를 추가하세요.")
    if len(text) > 2000:
        raise RuntimeError(f"타입캐스트는 요청당 2000자까지입니다 (현재 {len(text)}자)")

    audio, _ = _post(API_TTS, {
        "voice_id": voice_id,
        "text": text,
        "model": MODEL,
        "output": {"audio_format": fmt,
                   "audio_tempo": round(float(speed), 2)},
    })
    with open(out_path, "wb") as f:
        f.write(audio)
    return out_path


def clean(raw_path, out_wav, ffmpeg, gap=SENTENCE_GAP):
    """앞 침묵 제거 → 페이드 → 44.1k 스테레오 → 뒤 간격.

    ★실측(2026-08-16): 타입캐스트는 앞에 0.32초, 뒤에 0.34초씩 침묵을 붙여서 준다.
    문장마다 쌓이면 83조각짜리 대본에서 1분 가까이 늘어지고 "뚝뚝 끊기는" 느낌이 된다.
    **앞 침묵만** 자른다 — 뒤는 건드리지 않는다(슈퍼토닉에서 뒤를 깎았다가 끝말이 통째로
    잘렸던 전례가 있다, [[marine-narration-supertonic]]). 잘린 지점에서 파형이 0이 아니라
    클릭음이 날 수 있어 20ms 페이드로 올린다.
    배속(atempo)은 서버가 이미 처리했으므로 여기서 손대지 않는다.
    """
    af = ("silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.05,"
          "afade=t=in:st=0:d=0.02,"
          f"apad=pad_dur={gap}")
    subprocess.run([ffmpeg, "-y", "-i", raw_path, "-af", af,
                    "-ar", "44100", "-ac", "2", out_wav, "-loglevel", "error"],
                   check=True)
    return out_wav


def duration(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voices", nargs="?", const="", help="목소리 목록 (키워드로 검색 가능)")
    ap.add_argument("--test", help="한 문장 합성 테스트")
    ap.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    args = ap.parse_args()

    if args.voices is not None:
        vs = list_voices(args.voices or None)
        print(f"{len(vs)}개")
        for v in vs[:60]:
            print(f"  {v.get('voice_id','?'):<32} {v.get('voice_name','?'):<20} "
                  f"{v.get('gender','')} {v.get('age','')}")
        return 0
    if args.test:
        raw = os.path.join(BASE, "marine_work", "typecast_test.wav")
        os.makedirs(os.path.dirname(raw), exist_ok=True)
        synth_raw(args.test, raw, speed=args.speed)
        print(f"저장: {raw} ({os.path.getsize(raw):,} bytes)")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
