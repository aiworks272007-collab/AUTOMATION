"""High-level brain: memory, reasoning, feeling, prediction, autonomy.

Pure, dependency-free helpers. They never publish, never change niche /
limits / schedule / quality gate; they only write thinking state into the
brain dict the caller already saves. Feeling = audience-emotion prediction
scored from text signals, then graded against real views after 48h.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

FEELING_WORDS: dict[str, tuple[str, ...]] = {
    "curiosity": ("kyun", "kaise", "secret", "raaz", "hidden", "chhupa", "why", "how", "mystery", "code"),
    "surprise": ("hairaan", "shocking", "ajeeb", "unbelievable", "wow", "pehli baar", "record", "sabse"),
    "fear": ("khatra", "danger", "hack", "leak", "alert", "bacho", "warning", "scam", "fraud"),
    "joy": ("khushi", "jeet", "win", "celebration", "maza", "funny", "hasna", "party"),
    "anger": ("gussa", "dhokha", "loot", "galat", "protest", "ban", "band karo"),
    "benefit": ("fayda", "free", "setting", "trick", "bachao", "save", "fast", "asli", "kaam ka", "hack"),
}
COMMENT_WORDS = {
    "happy": ("mast", "badhiya", "super", "thanks", "dhanyavaad", "great", "love"),
    "confused": ("samajh nahi", "matlab", "kya hai", "confuse", "?"),
    "angry": ("bakwas", "galat", "jhooth", "fake", "gussa"),
    "question": ("kaise", "kyun", "kab", "kahan", "batao"),
}


def feeling_scores(text: str) -> dict[str, Any]:
    blob = f" {str(text or '').lower()} "
    scores: dict[str, int] = {}
    for name, words in FEELING_WORDS.items():
        hits = sum(1 for w in words if w in blob)
        scores[name] = max(0, min(10, hits * 3 + (2 if "?" in blob and name == "curiosity" else 0)))
    dominant = max(scores, key=lambda k: scores[k]) if scores else "curiosity"
    strength = scores.get(dominant, 0)
    energy = "high" if dominant in ("surprise", "fear", "anger") and strength >= 3 else (
        "suspense" if dominant == "curiosity" else "normal")
    return {"scores": scores, "dominant": dominant, "strength": strength,
            "voice_energy": energy,
            "hook_advice": f"Lead with {dominant} in first 1.5s; end with a comment question."}


def comment_feeling(comments: list[str]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    for c in comments or []:
        blob = str(c).lower()
        for name, words in COMMENT_WORDS.items():
            if any(w in blob for w in words):
                counts[name] += 1
    total = sum(counts.values())
    return {"counts": dict(counts), "total": total,
            "dominant": counts.most_common(1)[0][0] if counts else "none"}


def predict_views(baseline: float, feeling: dict[str, Any], winning_genre: bool = False) -> dict[str, Any]:
    base = max(5.0, float(baseline or 0))
    mult = 1.0 + 0.12 * int(feeling.get("strength", 0)) + (0.35 if winning_genre else 0.0)
    return {"predicted_views": int(round(base * mult)),
            "why": f"baseline {base:.0f} x feeling({feeling.get('dominant')},{feeling.get('strength')}/10)"
                   + (" x winning-genre" if winning_genre else "")}


def _d(s: str) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def diagnose(videos: list[dict[str, Any]], baseline: float) -> dict[str, Any]:
    recent = [v for v in videos if int(v.get("yt_views", 0) or 0) >= 0][-15:]
    reasons: list[str] = []
    if not recent:
        return {"reasons": ["no data yet"], "action": "publish and measure"}
    weak = [v for v in recent if int(v.get("yt_views", 0)) < max(10, baseline * 0.6)]
    long_hooks = [v for v in weak if len(str(v.get("hook", "")).split()) > 8]
    if long_hooks:
        reasons.append(f"hook too long in {len(long_hooks)} weak videos (>8 words)")
    genres = Counter(str(v.get("genre", "")) for v in recent if v.get("genre"))
    if len(genres) >= 4:
        reasons.append(f"topic scatter: {len(genres)} genres in last {len(recent)} videos")
    no_feeling = [v for v in weak if feeling_scores(str(v.get("title", "")))["strength"] < 3]
    if no_feeling:
        reasons.append(f"weak feeling signal in {len(no_feeling)} weak titles")
    if not reasons:
        reasons.append("no clear pattern; keep experiment rotation")
    return {"reasons": reasons, "action": "fix top reason in today's one-variable experiment"}


def update_high_brain(brain: dict[str, Any], videos: list[dict[str, Any]], today: str,
                      baseline: float, winners: list[str], probation: list[str]) -> dict[str, Any]:
    """Mutates brain['central_brain'] with high-level state; returns summary."""
    cs = brain.setdefault("central_brain", {})
    hl = cs.setdefault("high_level", {})
    today_d = _d(today) or date.today()
    live = [v for v in videos if v.get("youtube_id") and not str(v["youtube_id"]).startswith("dryrun_")]

    # A. Memory: genre that lost 3+ times -> permanent avoid with reason.
    genre_views: dict[str, list[int]] = defaultdict(list)
    for v in live:
        if v.get("genre"):
            genre_views[str(v["genre"])].append(int(v.get("yt_views", 0)))
    perm = {str(x.get("pattern")): x for x in hl.get("permanent_avoid", []) if isinstance(x, dict)}
    for g, vs in genre_views.items():
        losses = sum(1 for x in vs if x < max(10, baseline * 0.6))
        if losses >= 3 and g not in winners:
            perm[g] = {"pattern": g, "reason": f"{losses} weak videos below 60% baseline", "since": today}
    hl["permanent_avoid"] = list(perm.values())[-12:]

    # B. Reasoning + diary; repeat diagnosis 3x -> strategy shift.
    diag = diagnose(live, baseline)
    diary = hl.setdefault("diary", [])
    entry = {"date": today, "diagnosis": "; ".join(diag["reasons"])[:220], "action": diag["action"],
             "baseline": round(baseline, 1)}
    if not diary or diary[0].get("date") != today:
        diary.insert(0, entry)
    hl["diary"] = diary[:30]
    same = sum(1 for e in hl["diary"][:5] if e.get("diagnosis") == entry["diagnosis"])
    hl["strategy_shift"] = bool(same >= 3)
    if hl["strategy_shift"]:
        cs["next_experiment"] = ("STRATEGY SHIFT (same diagnosis 3x): change topic type AND hook style today; "
                                 + str(cs.get("next_experiment", "")))[:400]

    # D. Prediction grading after 48h + accuracy.
    preds = hl.setdefault("predictions", [])
    graded = []
    by_title = {str(v.get("title", ""))[:70]: v for v in live}
    for p in preds:
        if p.get("graded"):
            graded.append(p); continue
        pd = _d(str(p.get("date", "")))
        v = by_title.get(str(p.get("title", ""))[:70])
        if pd and v is not None and today_d >= pd + timedelta(days=2):
            actual = int(v.get("yt_views", 0)); pred = max(1, int(p.get("predicted_views", 1)))
            p.update({"graded": True, "actual_views": actual,
                      "error_ratio": round(abs(actual - pred) / pred, 2),
                      "lesson": "under-predicted: feeling/topic stronger than scored" if actual > pred * 1.5
                                else "over-predicted: hook/feeling weaker than scored" if actual < pred * 0.5
                                else "prediction close"})
        graded.append(p)
    hl["predictions"] = graded[-40:]
    done = [p for p in hl["predictions"] if p.get("graded")]
    hl["prediction_accuracy"] = (round(max(0.0, 1 - sum(float(p["error_ratio"]) for p in done) / len(done)), 2)
                                 if done else None)

    # E. Autonomy: winner sequel, weekly plan, cross-learning note.
    sequel = None
    for v in reversed(live[-10:]):
        if baseline > 0 and int(v.get("yt_views", 0)) >= baseline * 3:
            sequel = {"title": str(v.get("title", ""))[:70], "views": int(v["yt_views"]),
                      "plan": "Make part-2/sequel within 48h, same feeling, new payoff."}
            break
    hl["sequel_plan"] = sequel
    hl["weekly_plan"] = {
        "week_of": today, "focus_genres": winners[:3] or ["discovering"],
        "avoid": [x["pattern"] for x in hl["permanent_avoid"]],
        "experiments": ["hook style", "duration", "caption style", "topic type"],
        "cross_learning": "YT winning genre/hooks feed IG proxy; IG winners (when insights return) feed YT.",
    }
    # A2. Weekly memory summary (refresh when 7+ days old).
    ws = hl.get("weekly_summary") or {}
    ws_d = _d(str(ws.get("date", "")))
    if not ws_d or today_d >= ws_d + timedelta(days=7):
        hl["weekly_summary"] = {"date": today, "baseline": round(baseline, 1),
                                "winners": winners[:3], "probation": probation[:3],
                                "learned": diag["reasons"][:3],
                                "dropped": [x["pattern"] for x in hl["permanent_avoid"]]}
    print(f"[BRAIN-HIGH] diary={entry['diagnosis'][:90]} | shift={hl['strategy_shift']} "
          f"perm_avoid={len(hl['permanent_avoid'])} sequel={'yes' if sequel else 'no'} "
          f"pred_accuracy={hl['prediction_accuracy']}")
    return hl


def record_prediction(brain: dict[str, Any], title: str, today: str,
                      baseline: float, feeling: dict[str, Any], winning_genre: bool = False) -> dict[str, Any]:
    hl = brain.setdefault("central_brain", {}).setdefault("high_level", {})
    p = {"date": today, "title": str(title)[:70], "feeling": feeling.get("dominant"),
         **predict_views(baseline, feeling, winning_genre), "graded": False}
    preds = [x for x in hl.get("predictions", []) if x.get("title") != p["title"]]
    preds.append(p)
    hl["predictions"] = preds[-40:]
    print(f"[BRAIN-HIGH] prediction {p['predicted_views']} views for '{p['title'][:45]}' ({p['why']})")
    return p
