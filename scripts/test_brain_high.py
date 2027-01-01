"""Isolated dry-run test: high-level brain + optional trend source.

No publishing, no keys, no login. Run: python scripts/test_brain_high.py
Exit 0 = pass. Trend fetch is fail-soft (0 signals is OK offline).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.brain_high import (comment_feeling, feeling_scores, record_prediction,
                            update_high_brain)

def main() -> int:
    f = feeling_scores("Phone hack secret setting, data leak se bacho?")
    assert f["strength"] >= 3 and f["dominant"] in f["scores"], f
    print(f"[TEST] feeling={f['dominant']} {f['strength']}/10 energy={f['voice_energy']}")

    cf = comment_feeling(["mast video thanks", "kaise kare batao?", "bakwas fake"])
    assert cf["total"] >= 3, cf
    print(f"[TEST] comment_feeling={cf}")

    videos = [
        {"youtube_id": f"v{i}", "title": f"weak topic {i}", "genre": "Lottery News",
         "yt_views": 3, "date": "2026-12-28", "hook": "a very long boring hook with many words here now"}
        for i in range(4)
    ] + [{"youtube_id": "win1", "title": "Phone secret setting hack", "genre": "AI Life Hacks & Tools",
          "yt_views": 99, "date": "2026-12-30", "hook": "1 setting, phone fast"}]
    brain = {"central_brain": {}}
    record_prediction(brain, "Phone secret setting hack", "2026-12-28", 15, f, winning_genre=True)
    hl = update_high_brain(brain, videos, "2027-01-01", 15.0, ["AI Life Hacks & Tools"], ["Lottery News"])
    assert hl["diary"] and hl["weekly_plan"] and hl["weekly_summary"], hl.keys()
    assert hl["permanent_avoid"], "3+ losses should create permanent avoid"
    assert hl["sequel_plan"], "99 views vs baseline 15 should plan sequel"
    assert hl["predictions"][0].get("graded"), "48h prediction should be graded"
    print(f"[TEST] diary={hl['diary'][0]['diagnosis'][:80]}")
    print(f"[TEST] permanent_avoid={hl['permanent_avoid']} sequel={hl['sequel_plan']['title']}")
    print(f"[TEST] prediction graded={hl['predictions'][0]} accuracy={hl['prediction_accuracy']}")

    try:
        from src.trend_sources import fetch_pytrends_modern_india
        sig = fetch_pytrends_modern_india(limit=5)
        print(f"[TEST] pytrends-modern signals={len(sig)}"
              + (f" first={sig[0]['title'][:50]!r} source={sig[0]['source']}" if sig else " (offline/fail-soft OK)"))
    except Exception as exc:
        print(f"[TEST] pytrends-modern import skipped: {exc}")
    print("[TEST] PASS brain-high dry-run (no publish)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
