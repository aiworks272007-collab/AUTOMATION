"""Isolated test for src/extra_tools.py (no publish, network optional)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.extra_tools import (clip_virality_score, engagement_score,
                             fetch_ddg_public_search, fetch_github_public_trending,
                             fetch_hn_last30_engagement, karaoke_ass)

for name, fn in [("github", fetch_github_public_trending),
                 ("hn30", fetch_hn_last30_engagement),
                 ("ddg", fetch_ddg_public_search)]:
    try:
        items = fn()
        print(f"[TEST] {name} signals={len(items)} first={items[0]['title'][:60] if items else '-'}")
    except Exception as exc:
        print(f"[TEST] {name} FAILED {type(exc).__name__}: {exc} (fallback ok)")

ass = karaoke_ass([{"word": "Phone", "start": 0.0, "end": 0.4},
                   {"word": "secret", "start": 0.4, "end": 0.9}])
assert "\\kf" in ass and "Dialogue:" in ass
clip = clip_virality_score("Phone ki ye secret setting band karo? 30 second me battery double!")
assert clip["score"] >= 5, clip
assert engagement_score({"context": "120 points, 40 comments"}) == 200.0
print(f"[TEST] karaoke ok, clip={clip}")
print("[TEST] PASS extra-tools dry-run (no publish)")
