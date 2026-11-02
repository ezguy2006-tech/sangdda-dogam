# -*- coding: utf-8 -*-
"""업로드 없이 제작만 하고 대본을 파일로 남긴다 (실명 인물 소재 검토용)."""
import json, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import hotissue_video as h

url = sys.argv[1]
src = sys.argv[2] if len(sys.argv) > 2 else "fmkorea"
res = h.run_one(src, url, "(검토용)")
plan = res["plan"]
out = {
    "mp4": res["mp4"],
    "qa_ok": res["qa_ok"],
    "qa_reason": res.get("qa_reason"),
    "headline": [plan.get("headline_top"), plan.get("headline_bottom")],
    "excluded": plan.get("excluded_reason") or plan.get("제외"),
    "titles": plan.get("titles"),
    "sentences": [s.get("text") for s in plan.get("sentences", [])],
}
with open("review_plan.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print("\n=== 저장: review_plan.json ===")
print("영상:", res["mp4"], "| QA:", res["qa_ok"])
