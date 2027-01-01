"""Stdlib-only regression tests for the trend-first office, IG Reels & Agnes integrations.

Run locally without pipeline dependencies:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import check_views_sync, ig_brain_improver, ig_common, ig_policy_guard, ig_reel_renderer, publish_instagram
from scripts import ig_original_producer as producer
from src import agnes_provider, dry_run_sandbox, niche_rules, quality_rules, schedule_utils, secret_scan, trend_logic, tts_fallback

ROOT = Path(__file__).resolve().parents[1]

IG_LINES = [
    "Delhi weather alerts just changed how millions plan their morning commute today",
    "The latest live update explains why several districts are preparing for sudden rain",
    "Local transport teams say school timings may shift because roads could flood fast",
    "Forecast maps show dark clouds building over the capital within the next few hours",
    "People are sharing photos of crowded markets and long queues outside metro stations",
    "Experts advise carrying rain gear and checking official alerts before leaving home",
    "The surprise twist is how quickly the weather changed from bright sun to storm",
    "Save this update and share it with someone commuting through the city tonight",
]

IG_VISUALS = [
    "Rain clouds gathering over Delhi city skyline at dusk, cinematic editorial illustration",
    "Crowded Indian metro station entrance with commuters holding umbrellas",
    "School bus driving through wet city street with monsoon rain reflections",
    "Weather radar map glowing over northern India in a dark control room",
    "Traffic police officer directing cars through heavy rain on avenue",
    "Person checking weather alert on smartphone beside window with rain",
    "Dramatic split sky bright sunshine turning into dark monsoon clouds",
    "Family sharing rain update on phone in cozy Indian living room",
]

IG_QUERIES = [
    "delhi rain clouds",
    "metro station crowd",
    "school bus rain",
    "weather radar map",
    "traffic rain street",
    "smartphone weather alert",
    "monsoon clouds sky",
    "family phone update",
]

IG_CAPTIONS = [
    "DELHI RAIN ALERT",
    "LIVE UPDATE",
    "SCHOOL TIMING SHIFT",
    "RADAR MAP",
    "METRO CROWD",
    "CHECK ALERTS",
    "SUN TO STORM",
    "SAVE AND SHARE",
]


def _fresh_anchor() -> dict[str, str]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    title = "Delhi weather alert issued for morning commute"
    url = "https://news.google.com/rss/articles/delhi-weather-alert"
    return {
        "source": "GoogleNewsIndia",
        "signal_title": title,
        "url": url,
        "evidence": f"GoogleNewsIndia: {title} ({url})",
        "fetched_at": now,
    }


def _scenes() -> list[dict[str, str]]:
    return [
        {
            "line": line,
            "scene_visual": visual,
            "visual_query": query,
            "stock_query": query,
            "caption": caption,
        }
        for line, visual, query, caption in zip(IG_LINES, IG_VISUALS, IG_QUERIES, IG_CAPTIONS)
    ]


def _valid_ig_candidate() -> dict:
    anchor = _fresh_anchor()
    scenes = _scenes()
    caption = (
        "Here is what the live weather trend actually says and how to plan your commute safely "
        "before heading out."
    )
    return {
        "clip_id": "ig_weather_test_c1",
        "source_id": "orig_weather_test_signal",
        "source_type": "original_ai",
        "category": "weather",
        "genre": "Weather & Environment",
        "topic": "Delhi weather alert changes morning commute plans",
        "hook_caption": "Delhi rain alert changes today",
        "post_caption": caption,
        "caption": caption,
        "hashtags": ["#DelhiWeather", "#RainAlert", "#IndiaWeather", "#MonsoonUpdate", "#DelhiTraffic"],
        "scenes": scenes,
        "spoken_script": " ".join(sc["line"] for sc in scenes),
        "trend_anchor": anchor,
        "trend_source": anchor["source"],
        "trend_signal_title": anchor["signal_title"],
        "trend_url": anchor["url"],
        "trend_evidence": anchor["evidence"],
        "trend_fetched_at": anchor["fetched_at"],
        "critic_score": 9.0,
        "audio_mode": "edge-tts:en-US-AndrewNeural",
        "visual_sources": ["agnes-video", "pexels-video"],
        "visual_source_counts": {"agnes-video": 1, "pexels-video": 7},
        "agnes_clips": [{"scene_index": 0, "ok": True}],
        "duration_sec": 32.0,
        "is_fallback": False,
    }


def _valid_yt_script() -> dict:
    anchor = _fresh_anchor()
    scenes = [
        {
            "line": sc["line"],
            "scene_visual": sc["scene_visual"],
            "stock_query": sc["stock_query"],
            "caption": sc["caption"],
            "speaker": "narrator",
            "energy": "normal",
        }
        for sc in _scenes()
    ]
    return {
        "title": "Delhi Rain Alert Changes Morning Commute Plans #Shorts",
        "hook": "Why Delhi rain matters today",
        "spoken_script": " ".join(sc["line"] for sc in scenes),
        "caption": "Live weather update: what the alert means for commuters in Delhi today.",
        "hashtags": ["#DelhiWeather", "#RainAlert", "#IndiaWeather", "#MonsoonUpdate", "#Shorts"],
        "scenes": scenes,
        "trend_anchor": anchor,
        "critic_score": 9.0,
        "is_fallback": False,
    }


YT_CFG = {
    "min_duration_seconds": 28,
    "max_duration_seconds": 38,
    "critic_min_score": 8,
    "min_script_words": 78,
    "max_script_words": 112,
    "trend_max_age_hours": 12,
}


class TrendLogicTests(unittest.TestCase):
    def test_filter_keeps_all_safe_topics_and_rejects_unsafe_vague_duplicates(self) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        signals = [
            trend_logic.normalize_signal(
                title="India vs Australia cricket final score updates",
                source="YouTubeTrendingIN",
                context="India chased down the target in the final over of the cricket match.",
                url="https://youtube.com/watch?v=cricket1",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="Delhi rain alert changes morning commute plans",
                source="GoogleNewsIndia",
                context="India Meteorological Department issued a heavy rain alert for Delhi today.",
                url="https://news.google.com/rss/articles/rain1",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="Sensex stock market closes higher on bank gains",
                source="GoogleNewsIndia",
                context="Indian stock market benchmark Sensex ended higher led by banking shares.",
                url="https://news.google.com/rss/articles/market1",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="New Harry Potter series release date announced",
                source="GoogleTrendsIndia",
                context="Streaming platform announced the release date for its new Harry Potter series.",
                url="https://trends.google.com/trends/trendingsearches/daily?geo=IN",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="NEET UG result date announced by NTA",
                source="GoogleNewsIndia",
                context="The National Testing Agency announced the result date for NEET UG candidates.",
                url="https://news.google.com/rss/articles/neet1",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="How to hack someone account password free",
                source="GoogleTrendsIndia",
                context="Users are searching for account password hacking steps online.",
                url="https://trends.google.com/unsafe",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="Guaranteed profit stock tips today",
                source="GoogleTrendsIndia",
                context="Traders are searching for guaranteed profit stock tips in the market.",
                url="https://trends.google.com/guarantee",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="Viral news today",
                source="GoogleTrendsIndia",
                context="Some viral news today is trending across social media feeds.",
                url="https://trends.google.com/vague",
                fetched_at=now,
            ),
            trend_logic.normalize_signal(
                title="Delhi rain alert update morning commute plans",
                source="RedditIndiaPublic",
                context="Residents discussed the Delhi rain alert and morning commute plans today.",
                url="https://reddit.com/r/india/rain1",
                fetched_at=now,
            ),
        ]
        kept = trend_logic.filter_live_signals(signals, per_source_limit=20)
        titles = [s["title"] for s in kept]
        self.assertEqual(len(kept), 5)
        self.assertIn("India vs Australia cricket final score updates", titles)
        self.assertIn("Delhi rain alert changes morning commute plans", titles)
        self.assertIn("Sensex stock market closes higher on bank gains", titles)
        self.assertIn("New Harry Potter series release date announced", titles)
        self.assertIn("NEET UG result date announced by NTA", titles)
        self.assertFalse(any("hack" in t.lower() or "guaranteed" in t.lower() for t in titles))
        self.assertNotIn("Viral news today", titles)
        self.assertEqual(sum("Delhi rain alert" in t for t in titles), 1)

    def test_unicode_dedupe_works_for_hindi_and_hinglish(self) -> None:
        self.assertTrue(
            niche_rules.is_similar_topic(
                "दिल्ली में बारिश अलर्ट आज",
                ["दिल्ली में बारिश अलर्ट जारी"],
            )
        )
        self.assertFalse(
            niche_rules.is_similar_topic(
                "Delhi rain alert morning commute",
                ["Mumbai metro fare update today"],
            )
        )

    def test_topic_anchor_requires_supporting_live_signal(self) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        signal = trend_logic.normalize_signal(
            title="Delhi rain alert changes morning commute plans",
            source="GoogleNewsIndia",
            context="India Meteorological Department issued a heavy rain alert for Delhi today.",
            url="https://news.google.com/rss/articles/rain1",
            fetched_at=now,
        )
        supported = trend_logic.anchor_topic_to_live_signal(
            {
                "topic": "Delhi rain alert changes morning commute plans",
                "fact_context": "India Meteorological Department issued a heavy rain alert for Delhi today.",
            },
            [signal],
        )
        self.assertIsNotNone(supported)
        assert supported is not None
        self.assertEqual(supported["trend_source"], "GoogleNewsIndia")
        self.assertEqual(supported["trend_url"], signal["url"])
        self.assertEqual(supported["trend_fetched_at"], now)
        self.assertGreaterEqual(supported["trend_match_score"], 0.35)

        unrelated = trend_logic.anchor_topic_to_live_signal(
            {
                "topic": "New space telescope finds water vapour on distant exoplanet",
                "fact_context": "Astronomers detected water vapour in the atmosphere of a distant exoplanet.",
            },
            [signal],
        )
        self.assertIsNone(unrelated)

    def test_synthesize_topic_stays_live_anchored_never_fallback(self) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        signal = trend_logic.normalize_signal(
            title="Delhi rain alert changes morning commute plans",
            source="GoogleNewsIndia",
            context="India Meteorological Department issued a heavy rain alert for Delhi today.",
            url="https://news.google.com/rss/articles/rain1",
            fetched_at=now,
        )
        topic = trend_logic.synthesize_topic_from_signal(signal, index=1)
        self.assertEqual(topic["trend_source"], "GoogleNewsIndia")
        self.assertEqual(topic["trend_signal_title"], signal["title"])
        self.assertEqual(topic["trend_url"], signal["url"])
        self.assertEqual(topic["trend_fetched_at"], now)
        self.assertEqual(topic["category"], "weather")
        self.assertNotIn("is_fallback", topic)
        self.assertTrue(niche_rules.is_valid_trend_topic(topic["topic"], topic["fact_context"], []))

    def test_validate_trend_anchor_freshness_and_fields(self) -> None:
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        base = {
            "source": "GoogleNewsIndia",
            "signal_title": "Delhi weather alert issued",
            "url": "https://example.com/signal",
            "evidence": "GoogleNewsIndia: Delhi weather alert issued",
            "fetched_at": (now - timedelta(hours=1)).isoformat(),
        }
        self.assertEqual(quality_rules.validate_trend_anchor(base, now=now), [])
        stale = dict(base, fetched_at=(now - timedelta(hours=13)).isoformat())
        self.assertTrue(any("stale" in r for r in quality_rules.validate_trend_anchor(stale, now=now)))
        future = dict(base, fetched_at=(now + timedelta(hours=2)).isoformat())
        self.assertTrue(any("future" in r for r in quality_rules.validate_trend_anchor(future, now=now)))
        missing_url = dict(base, url="")
        self.assertTrue(any("URL" in r for r in quality_rules.validate_trend_anchor(missing_url, now=now)))
        missing_time = dict(base, fetched_at="")
        self.assertTrue(any("fetched_at" in r for r in quality_rules.validate_trend_anchor(missing_time, now=now)))
        self.assertTrue(quality_rules.validate_trend_anchor(None, now=now))


class QualityRulesTests(unittest.TestCase):
    def test_valid_ig_script_passes_all_gates(self) -> None:
        candidate = _valid_ig_candidate()
        self.assertEqual(quality_rules.validate_ig_script_quality(candidate), [])

    def test_ig_gate_rejects_quality_violations(self) -> None:
        base = _valid_ig_candidate()
        cases: list[tuple[str, str]] = []

        stale = _valid_ig_candidate()
        stale["trend_anchor"]["fetched_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=20)
        ).isoformat(timespec="seconds")
        cases.append(("stale trend anchor", "stale"))

        low_critic = _valid_ig_candidate()
        low_critic["critic_score"] = 7.9
        cases.append(("critic below 8", "critic"))

        seven_beats = _valid_ig_candidate()
        seven_beats["scenes"] = seven_beats["scenes"][:7]
        cases.append(("not 8 beats", "8 micro-beats"))

        short_words = _valid_ig_candidate()
        short_words["scenes"] = [
            dict(sc, line="Short line here") for sc in short_words["scenes"]
        ]
        cases.append(("under 78 words", "78-112"))

        repeated_visuals = _valid_ig_candidate()
        for sc in repeated_visuals["scenes"]:
            sc["scene_visual"] = "same generic visual prompt"
        cases.append(("repeated visuals", "distinct concrete visuals"))

        vague_query = _valid_ig_candidate()
        vague_query["scenes"][0]["visual_query"] = "a very long and vague search query"
        cases.append(("vague stock query", "visual_query"))

        long_hook = _valid_ig_candidate()
        long_hook["hook_caption"] = "This hook caption is definitely way too long for reels"
        cases.append(("long hook", "hook_caption"))

        repeated_caption = _valid_ig_candidate()
        repeated_caption["post_caption"] = repeated_caption["hook_caption"]
        cases.append(("caption repeats hook", "repeats the hook"))

        few_tags = _valid_ig_candidate()
        few_tags["hashtags"] = ["#One", "#Two", "#Three", "#Four"]
        cases.append(("too few hashtags", "at least 5"))

        profane = _valid_ig_candidate()
        profane["scenes"][0]["line"] = profane["scenes"][0]["line"] + " shit"
        cases.append(("profanity", "Profanity"))

        risky = _valid_ig_candidate()
        risky["post_caption"] = "This plan offers guaranteed income and financial advice for everyone."
        cases.append(("risky claim", "Risky"))

        cliche = _valid_ig_candidate()
        cliche["post_caption"] = "Ek aisi sachai jo 99% log nahi jaante, save this today."
        cases.append(("boilerplate cliche", "boilerplate"))

        fallback = _valid_ig_candidate()
        fallback["is_fallback"] = True
        cases.append(("fallback flagged", "fallback"))

        del base  # keep base unchanged reference clear
        for label, expected in cases:
            with self.subTest(label=label):
                if label == "stale trend anchor":
                    cand = stale
                elif label == "critic below 8":
                    cand = low_critic
                elif label == "not 8 beats":
                    cand = seven_beats
                elif label == "under 78 words":
                    cand = short_words
                elif label == "repeated visuals":
                    cand = repeated_visuals
                elif label == "vague stock query":
                    cand = vague_query
                elif label == "long hook":
                    cand = long_hook
                elif label == "caption repeats hook":
                    cand = repeated_caption
                elif label == "too few hashtags":
                    cand = few_tags
                elif label == "profanity":
                    cand = profane
                elif label == "risky claim":
                    cand = risky
                elif label == "boilerplate cliche":
                    cand = cliche
                else:
                    cand = fallback
                reasons = quality_rules.validate_ig_script_quality(cand)
                self.assertTrue(
                    any(expected.lower() in r.lower() for r in reasons),
                    f"expected '{expected}' in {reasons}",
                )

    def test_valid_youtube_script_passes_all_gates(self) -> None:
        reasons = quality_rules.validate_script_quality(
            YT_CFG,
            _valid_yt_script(),
            duration_sec=32.0,
            width=1080,
            height=1920,
            has_audio=True,
            visual_source_counts={"agnes-video": 2, "pexels-video": 6},
        )
        self.assertEqual(reasons, [])

    def test_youtube_gate_rejects_quality_violations(self) -> None:
        def check(script: dict | None = None, **overrides) -> list[str]:
            data = _valid_yt_script() if script is None else script
            kwargs = {
                "duration_sec": 32.0,
                "width": 1080,
                "height": 1920,
                "has_audio": True,
                "visual_source_counts": {"agnes-video": 2, "pexels-video": 6},
            }
            kwargs.update(overrides)
            return quality_rules.validate_script_quality(YT_CFG, data, **kwargs)

        self.assertTrue(any("28-38" in r for r in check(duration_sec=27.5)))
        self.assertTrue(any("28-38" in r for r in check(duration_sec=38.5)))
        self.assertTrue(any("1080x1920" in r for r in check(width=720, height=1280)))
        self.assertTrue(any("audio" in r.lower() for r in check(has_audio=False)))

        low_critic = _valid_yt_script()
        low_critic["critic_score"] = 7.5
        self.assertTrue(any("Critic" in r for r in check(low_critic)))

        seven = _valid_yt_script()
        seven["scenes"] = seven["scenes"][:7]
        self.assertTrue(any("8 micro-beats" in r for r in check(seven)))

        repeated = _valid_yt_script()
        for sc in repeated["scenes"]:
            sc["scene_visual"] = "generic repeated visual"
        self.assertTrue(any("distinct concrete visuals" in r for r in check(repeated)))

        no_stock = _valid_yt_script()
        for sc in no_stock["scenes"]:
            sc["stock_query"] = ""
        self.assertTrue(any("stock" in r.lower() for r in check(no_stock)))

        short = _valid_yt_script()
        for sc in short["scenes"]:
            sc["line"] = "Too short line"
            sc["stock_query"] = sc["stock_query"]
        short["spoken_script"] = " ".join(sc["line"] for sc in short["scenes"])
        self.assertTrue(any("78-112" in r for r in check(short)))

        bad_title = _valid_yt_script()
        bad_title["title"] = "Delhi Rain Alert Changes Plans"
        self.assertTrue(any("#Shorts" in r for r in check(bad_title)))

        cliche_title = _valid_yt_script()
        cliche_title["title"] = "Kya Aapne Socha Delhi Rain #Shorts"
        self.assertTrue(any("cliché" in r or "clickbait" in r for r in check(cliche_title)))

        repeat_hook = _valid_yt_script()
        repeat_hook["hook"] = "Delhi Rain Alert Changes Morning Commute Plans"
        repeat_hook["title"] = "Delhi Rain Alert Changes Morning Commute Plans #Shorts"
        self.assertTrue(any("repeats the hook" in r for r in check(repeat_hook)))

        few_tags = _valid_yt_script()
        few_tags["hashtags"] = ["#One", "#Two", "#Three"]
        self.assertTrue(any("4 relevant hashtags" in r for r in check(few_tags)))

        stale = _valid_yt_script()
        stale["trend_anchor"]["fetched_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=20)
        ).isoformat(timespec="seconds")
        self.assertTrue(any("stale" in r for r in check(stale)))

        no_anchor = _valid_yt_script()
        no_anchor["trend_anchor"] = {}
        self.assertTrue(any("anchor" in r.lower() for r in check(no_anchor)))

        placeholders = _valid_yt_script()
        self.assertTrue(
            any(
                "placeholder" in r.lower()
                for r in check(placeholders, visual_source_counts={"procedural": 3, "pexels-video": 5})
            )
        )

        profane = _valid_yt_script()
        profane["caption"] = "This is shit"
        self.assertTrue(any("Profanity" in r for r in check(profane)))

        risky = _valid_yt_script()
        risky["caption"] = "Guaranteed income from this stock tip"
        self.assertTrue(any("Risky" in r for r in check(risky)))

        copied = _valid_yt_script()
        copied["caption"] = "Downloaded from tiktok"
        self.assertTrue(any("Copyright" in r for r in check(copied)))

        cliche_line = _valid_yt_script()
        cliche_line["caption"] = "Comment mein zaroor likhna"
        self.assertTrue(any("boilerplate" in r for r in check(cliche_line)))

        fallback = _valid_yt_script()
        fallback["is_fallback"] = True
        self.assertTrue(any("fallback" in r.lower() for r in check(fallback)))


class ScriptPayloadNormalizationTests(unittest.TestCase):
    def test_mechanical_repairs_let_good_script_pass_guardrail(self) -> None:
        data = _valid_yt_script()
        data["title"] = data["title"].replace(" #Shorts", "")
        data["hook"] = "Why Delhi rain matters so much for commuters today right now"
        data["hashtags"] = "DelhiWeather, RainAlert IndiaWeather MonsoonUpdate Shorts"
        data["scenes"][0].pop("stock_query")
        data["scenes"][0]["caption"] = ""
        data["scenes"][1]["line"] = data["scenes"][1]["line"]  # unchanged control
        normalized, repairs = quality_rules.normalize_script_payload(
            data, YT_CFG, {"topic": "Delhi rain alert"}
        )
        joined = " ".join(repairs)
        self.assertIn("#Shorts", normalized["title"])
        self.assertLessEqual(len(normalized["hook"].split()), 8)
        self.assertIsInstance(normalized["hashtags"], list)
        self.assertTrue(normalized["scenes"][0]["stock_query"])
        self.assertTrue(normalized["scenes"][0]["caption"])
        self.assertIn("filled missing stock_query", joined)
        reasons = quality_rules.validate_script_quality(
            YT_CFG,
            normalized,
            duration_sec=32.0,
            width=1080,
            height=1920,
            has_audio=True,
            visual_source_counts={"agnes-video": 2, "pexels-video": 6},
        )
        self.assertEqual(reasons, [])

    def test_normalization_never_relaxes_content_quality_gates(self) -> None:
        data = _valid_yt_script()
        data["hashtags"] = "DelhiWeather, RainAlert, IndiaWeather, MonsoonUpdate, Shorts"
        normalized, _ = quality_rules.normalize_script_payload(data, YT_CFG, {"topic": "Delhi rain"})
        self.assertIsInstance(normalized["hashtags"], list)

        risky = _valid_yt_script()
        risky["caption"] = "Guaranteed income from this stock tip"
        normalized_risky, _ = quality_rules.normalize_script_payload(risky, YT_CFG, {"topic": "Delhi rain"})
        reasons = quality_rules.validate_script_quality(
            YT_CFG,
            normalized_risky,
            duration_sec=32.0,
            width=1080,
            height=1920,
            has_audio=True,
            visual_source_counts={"agnes-video": 2, "pexels-video": 6},
        )
        self.assertTrue(any("Risky" in r for r in reasons))

        short = _valid_yt_script()
        for sc in short["scenes"]:
            sc["line"] = "Delhi rain update today"
        normalized_short, _ = quality_rules.normalize_script_payload(short, YT_CFG, {"topic": "Delhi rain"})
        reasons = quality_rules.validate_script_quality(
            YT_CFG,
            normalized_short,
            duration_sec=32.0,
            width=1080,
            height=1920,
            has_audio=True,
            visual_source_counts={"agnes-video": 2, "pexels-video": 6},
        )
        self.assertTrue(any("78-112" in r for r in reasons))

        seven = _valid_yt_script()
        seven["scenes"] = seven["scenes"][:7]
        normalized_seven, _ = quality_rules.normalize_script_payload(seven, YT_CFG, {"topic": "Delhi rain"})
        reasons = quality_rules.validate_script_quality(
            YT_CFG,
            normalized_seven,
            duration_sec=32.0,
            width=1080,
            height=1920,
            has_audio=True,
            visual_source_counts={"agnes-video": 2, "pexels-video": 6},
        )
        self.assertTrue(any("8 micro-beats" in r for r in reasons))

    def test_ig_hashtag_string_is_normalized(self) -> None:
        tags = ig_common.clean_hashtags("#DelhiWeather, #RainAlert, #IndiaWeather, #MonsoonUpdate, #DelhiTraffic")
        self.assertGreaterEqual(len(tags), 5)
        self.assertIn("#DelhiWeather", tags)
        self.assertIn("#MonsoonUpdate", tags)

    def test_critic_revision_inherits_hashtags_and_falls_back_to_draft_on_length(self) -> None:
        import copy
        import sys
        import types

        anchor = _fresh_anchor()
        draft = _valid_yt_script()
        revised = copy.deepcopy(draft)
        revised.pop("hashtags", None)
        # Keep the revision under 78 words while the validated draft stays in-range.
        for sc in revised["scenes"]:
            sc["line"] = " ".join(sc["line"].split()[:8])

        topic_info = {
            "topic": "Delhi rain alert changes morning commute plans",
            "trend_fetched_at": anchor["fetched_at"],
            "trend_source": anchor["source"],
            "trend_url": anchor["url"],
            "trend_evidence": anchor["evidence"],
            "trend_signal_title": anchor["signal_title"],
            "fact_context": "Delhi weather alert issued for morning commute.",
            "category": "weather",
        }

        class FakeCrewRunner:
            def __init__(self, *_args, **_kwargs):
                pass

            def kickoff(self):
                return [
                    {"output": copy.deepcopy(draft), "provider": "test-writer", "notes": []},
                    {
                        "output": {
                            "overall_score": 9,
                            "critique": "Sharp pacing.",
                            "approved": True,
                            "revised_script": revised,
                        },
                        "provider": "test-critic",
                        "notes": [],
                    },
                ]

        stubs = {}
        if "requests" not in sys.modules:
            stubs["requests"] = types.ModuleType("requests")
        if "yaml" not in sys.modules:
            stubs["yaml"] = types.ModuleType("yaml")
        if "dotenv" not in sys.modules:
            dotenv_mod = types.ModuleType("dotenv")
            dotenv_mod.load_dotenv = lambda *a, **k: None
            stubs["dotenv"] = dotenv_mod
        with patch.dict(sys.modules, stubs):
            from src import script_writer

        with (
            patch.object(script_writer, "CrewRunner", FakeCrewRunner),
            patch.object(script_writer, "read_board_messages", return_value=[]),
            patch.object(script_writer, "read_playbook", return_value=""),
            patch.object(script_writer, "get_agent_brain", return_value={}),
            patch.object(script_writer, "load_performance", return_value={"videos": []}),
            patch.object(script_writer, "update_agent_state"),
            patch.object(script_writer, "post_board_message"),
            patch.object(script_writer, "record_brain_decision"),
        ):
            result = script_writer.write_video_script(YT_CFG, topic_info, "v1")

        self.assertEqual(result["critic_score"], 9.0)
        # Draft kept because the revision only failed word-count pacing.
        self.assertEqual(result["scenes"], draft["scenes"])
        self.assertGreaterEqual(len(result["hashtags"]), 4)


class AgnesProviderTests(unittest.TestCase):
    def test_budget_and_scene_selection(self) -> None:
        cfg = {"use_agnes": True, "agnes_clips_per_video": 2, "agnes_clips_per_reel": 1}
        with patch.dict(os.environ, {"AGNES_API_KEY": ""}):
            self.assertFalse(agnes_provider.is_agnes_available(cfg))
            self.assertEqual(agnes_provider.agnes_clip_budget(cfg, "youtube"), 0)
        with patch.dict(os.environ, {"AGNES_API_KEY": "unit-test-key"}):
            self.assertTrue(agnes_provider.is_agnes_available(cfg))
            self.assertEqual(agnes_provider.agnes_clip_budget(cfg, "youtube"), 2)
            self.assertEqual(agnes_provider.agnes_clip_budget(cfg, "instagram"), 1)
            self.assertEqual(
                agnes_provider.agnes_clip_budget({"use_agnes": True, "agnes_clips_per_video": 9}, "youtube"),
                2,
            )
            self.assertEqual(
                agnes_provider.agnes_clip_budget({"use_agnes": False}, "youtube"),
                0,
            )
        self.assertEqual(agnes_provider.pick_agnes_scene_indices(8, 2, "youtube"), [0, 6])
        self.assertEqual(agnes_provider.pick_agnes_scene_indices(8, 1, "instagram"), [0])
        self.assertEqual(agnes_provider.pick_agnes_scene_indices(8, 0, "youtube"), [])
        self.assertEqual(agnes_provider.pick_agnes_scene_indices(1, 2, "youtube"), [0])

    def test_prompt_is_safe_illustrative_only(self) -> None:
        prompt = agnes_provider.build_agnes_prompt(
            topic="Delhi rain alert changes commute",
            scene_visual="Rain clouds over Delhi skyline\n#cinematic",
            scene_line="Heavy rain hits the city today",
            platform="instagram",
        )
        self.assertTrue(prompt.startswith(agnes_provider.AGNES_STYLE_PREFIX))
        self.assertIn("Do not depict any real person's likeness", prompt)
        self.assertIn("Rain clouds over Delhi skyline", prompt)
        self.assertIn("Delhi rain alert changes commute", prompt)
        self.assertNotIn("#cinematic", prompt)
        self.assertIn("Short vertical Instagram Reel hero shot.", prompt)

    def test_portrait_rotation_defect_detection(self) -> None:
        self.assertTrue(agnes_provider.needs_portrait_rotation_fix(1280, 720, 720, 1280))
        self.assertFalse(agnes_provider.needs_portrait_rotation_fix(720, 1280, 720, 1280))
        self.assertFalse(agnes_provider.needs_portrait_rotation_fix(0, 720, 720, 1280))
        self.assertFalse(agnes_provider.needs_portrait_rotation_fix(None, None, None, None))

    def test_missing_key_returns_fallback_without_raising(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "clip.mp4"
            with patch.dict(os.environ, {"AGNES_API_KEY": ""}):
                res = agnes_provider.generate_agnes_clip(
                    prompt="Cinematic illustrative rain clouds over a city skyline at dusk.",
                    out_path=out,
                    cfg={"use_agnes": True},
                )
            self.assertFalse(res["ok"])
            self.assertIn("AGNES_API_KEY missing", res["error"])
            self.assertFalse(out.exists())

    def test_cache_hit_copies_clip_without_api_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prompt = "Stylized cinematic illustration of monsoon rain clouds over Delhi skyline with dramatic lighting."
            cfg = {
                "use_agnes": True,
                "agnes_model": "agnes-video-2.5-flash",
                "agnes_size": "720P",
                "agnes_clip_seconds": 5,
            }
            cache_dir = root / "cache"
            cache_dir.mkdir()
            key = agnes_provider._cache_key(
                model="agnes-video-2.5-flash",
                prompt=prompt,
                seconds=5,
                aspect_ratio="9:16",
                size="720P",
                seed=7,
            )
            (cache_dir / f"{key}.mp4").write_bytes(b"c" * 25000)
            out = root / "out.mp4"
            with patch.dict(os.environ, {"AGNES_API_KEY": "unit-test-key"}), patch.object(
                agnes_provider, "_submit_video", side_effect=AssertionError("should not submit")
            ):
                res = agnes_provider.generate_agnes_clip(
                    prompt=prompt,
                    out_path=out,
                    cfg=cfg,
                    cache_dir=cache_dir,
                    seconds=5,
                    seed=7,
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["cached"])
            self.assertTrue(out.exists())
            self.assertEqual(out.stat().st_size, 25000)

    def test_invalid_token_probes_all_bases_once_then_caches_rejection(self) -> None:
        agnes_provider.reset_rejected_keys()
        calls: list[str] = []

        def fake_http(_method: str, url: str, **_kwargs):
            calls.append(url)
            return 401, {"error": {"message": "Invalid token"}}, '{"error":{"message":"Invalid token"}}'

        try:
            with patch.object(agnes_provider, "_http_json", side_effect=fake_http):
                with self.assertRaises(agnes_provider.AgnesError) as ctx:
                    agnes_provider._submit_video(
                        {"model": "agnes-video-2.5-flash", "prompt": "test"},
                        api_key="unit-test-key",
                        bases=["https://a.example", "https://b.example", "https://c.example"],
                        timeout=5.0,
                        attempts=2,
                        sleep_fn=lambda _: None,
                    )
                # Try every domain once (key may be valid on .com but not .cn),
                # then stop immediately instead of repeating the auth-failed attempts.
                self.assertEqual(len(calls), 3)
                self.assertIn("AGNES_API_KEY rejected on all bases", str(ctx.exception))
                with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"AGNES_API_KEY": "unit-test-key"}):
                    res = agnes_provider.generate_agnes_clip(
                        prompt="A long enough synthetic prompt for Agnes rejected key caching test.",
                        out_path=Path(td) / "clip.mp4",
                        cfg={"use_agnes": True},
                        cache_dir=Path(td) / "cache",
                    )
                self.assertFalse(res["ok"])
                self.assertIn("previously rejected", res["error"])
                self.assertEqual(len(calls), 3)
        finally:
            agnes_provider.reset_rejected_keys()
        self.assertNotIn("unit-test-key", str(ctx.exception))

    def test_poll_failure_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fail.mp4"
            cfg = {"use_agnes": True, "agnes_poll_timeout_sec": 15, "agnes_poll_interval_sec": 0.2}
            with patch.dict(os.environ, {"AGNES_API_KEY": "unit-test-key"}), patch.object(
                agnes_provider, "_submit_video", return_value=("vid123", "https://base.example")
            ), patch.object(
                agnes_provider,
                "_poll_video",
                side_effect=agnes_provider.AgnesError("poll timeout after 1s"),
            ), patch.object(agnes_provider, "_maybe_fix_rotation") as rotate_mock:
                res = agnes_provider.generate_agnes_clip(
                    prompt="Cinematic illustrative rain clouds over a city skyline at dusk.",
                    out_path=out,
                    cfg=cfg,
                    sleep_fn=lambda _: None,
                )
            self.assertFalse(res["ok"])
            self.assertIn("poll timeout", res["error"])
            self.assertFalse(out.exists())
            rotate_mock.assert_not_called()

    def test_success_path_downloads_caches_and_invokes_rotation_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ok.mp4"
            cache_dir = Path(tmp) / "cache"
            cfg = {"use_agnes": True, "agnes_clip_seconds": 5}

            def fake_download(_url: str, dest: Path, timeout: float = 120.0) -> None:
                Path(dest).write_bytes(b"v" * 24000)

            perf = {"width": 720, "height": 1280}
            with patch.dict(os.environ, {"AGNES_API_KEY": "unit-test-key"}), patch.object(
                agnes_provider, "_submit_video", return_value=("vid123", "https://base.example")
            ), patch.object(
                agnes_provider,
                "_poll_video",
                return_value={"video_url": "https://cdn.example/v.mp4", "perf_params": perf},
            ), patch.object(
                agnes_provider, "_download_file", side_effect=fake_download
            ), patch.object(
                agnes_provider, "_maybe_fix_rotation", return_value=False
            ) as rotate_mock:
                res = agnes_provider.generate_agnes_clip(
                    prompt="Cinematic illustrative rain clouds over a city skyline at dusk.",
                    out_path=out,
                    cfg=cfg,
                    cache_dir=cache_dir,
                    sleep_fn=lambda _: None,
                )
            self.assertTrue(res["ok"])
            self.assertFalse(res["cached"])
            self.assertTrue(out.exists())
            self.assertEqual(out.stat().st_size, 24000)
            rotate_mock.assert_called_once()
            self.assertEqual(rotate_mock.call_args.kwargs["perf_params"], perf)
            self.assertEqual(len(list(cache_dir.glob("*.mp4"))), 1)

    def test_rotation_fix_runs_transpose_only_when_enabled_and_defect_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            clip.write_bytes(b"original" * 1000)
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                out_name = cmd[-1]
                Path(out_name).write_bytes(b"rotated" * 4000)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch.dict(os.environ, {"AGNES_FIX_V25_PORTRAIT_ROTATION": "1"}), patch.object(
                agnes_provider, "_probe_video_dims", return_value=(720, 1280)
            ), patch.object(agnes_provider, "_ffmpeg_bin", return_value="ffmpeg"), patch.object(
                agnes_provider.subprocess, "run", side_effect=fake_run
            ):
                fixed = agnes_provider._maybe_fix_rotation(
                    clip,
                    perf_params={"width": 1280, "height": 720},
                    requested_aspect="9:16",
                )
            self.assertTrue(fixed)
            self.assertEqual(len(calls), 1)
            self.assertIn("transpose=2", calls[0])
            self.assertTrue(clip.read_bytes().startswith(b"rotated"))

        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            clip.write_bytes(b"original" * 1000)
            with patch.dict(os.environ, {"AGNES_FIX_V25_PORTRAIT_ROTATION": "0"}), patch.object(
                agnes_provider, "_probe_video_dims", return_value=(720, 1280)
            ), patch.object(agnes_provider.subprocess, "run") as run_mock:
                fixed = agnes_provider._maybe_fix_rotation(
                    clip,
                    perf_params={"width": 1280, "height": 720},
                )
            self.assertFalse(fixed)
            run_mock.assert_not_called()


class IgPolicyGuardTests(unittest.TestCase):
    def _audit(self, candidate: dict, *, dry_run: bool, media: dict | None = None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp)
        video = root / "output_ig_reels" / "weather" / f"{candidate['clip_id']}.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"m" * 60000)
        media_info = media or {
            "duration_sec": 32.0,
            "width": 1080,
            "height": 1920,
            "has_audio": True,
        }
        ig_data = root / "ig_data"
        review_hold = root / "review_hold"
        with patch.object(ig_policy_guard, "REVIEW_HOLD_DIR", review_hold), patch.object(
            ig_policy_guard, "IG_DATA_DIR", ig_data
        ), patch.object(
            ig_policy_guard, "POLICY_LOGS_FILE", ig_data / "policy_logs.json"
        ), patch.object(
            ig_policy_guard, "probe_media_info", return_value=media_info
        ):
            approved, reasons, metrics = ig_policy_guard.audit_reel_candidate(
                candidate, video, dry_run=dry_run
            )
        return {
            "approved": approved,
            "reasons": reasons,
            "metrics": metrics,
            "root": root,
            "video": video,
            "ig_data": ig_data,
            "review_hold": review_hold,
        }

    def test_valid_candidate_approved_with_rubric_score_and_live_log(self) -> None:
        outcome = self._audit(_valid_ig_candidate(), dry_run=False)
        self.assertTrue(outcome["approved"], outcome["reasons"])
        self.assertEqual(outcome["reasons"], [])
        metrics = outcome["metrics"]
        self.assertEqual(metrics["source_id"], _valid_ig_candidate().get("source_id", ""))
        self.assertEqual(metrics["dry_run"], False)
        self.assertEqual(metrics["production_score"], 98)
        self.assertEqual(metrics["critic_score"], 9.0)
        self.assertTrue(outcome["video"].exists())
        log_file = outcome["ig_data"] / "policy_logs.json"
        self.assertTrue(log_file.exists())
        log = json.loads(log_file.read_text(encoding="utf-8"))
        self.assertEqual(log["logs"][0]["approved"], True)

    def test_policy_rejects_non_original_stale_silent_and_placeholder_live(self) -> None:
        non_original = _valid_ig_candidate()
        non_original["source_type"] = "external_clip"
        out = self._audit(non_original, dry_run=True)
        self.assertFalse(out["approved"])
        self.assertTrue(any("original_ai" in r for r in out["reasons"]))

        silent = _valid_ig_candidate()
        silent["audio_mode"] = "silent_test"
        silent["allow_silent_fallback"] = True
        out_live = self._audit(silent, dry_run=False)
        self.assertFalse(out_live["approved"])
        self.assertTrue(any("Silent test audio" in r for r in out_live["reasons"]))
        out_dry = self._audit(silent, dry_run=True)
        self.assertTrue(out_dry["approved"], out_dry["reasons"])

        placeholders = _valid_ig_candidate()
        placeholders["visual_source_counts"] = {"procedural": 4, "pexels-video": 4}
        out_ph = self._audit(placeholders, dry_run=True)
        self.assertFalse(out_ph["approved"])
        self.assertTrue(any("placeholder" in r.lower() for r in out_ph["reasons"]))

        bad_media = _valid_ig_candidate()
        out_spec = self._audit(
            bad_media,
            dry_run=True,
            media={"duration_sec": 39.0, "width": 1280, "height": 720, "has_audio": False},
        )
        self.assertFalse(out_spec["approved"])
        joined = " ".join(out_spec["reasons"])
        self.assertIn("outside strict", joined)
        self.assertIn("1080x1920", joined)
        self.assertIn("No audio stream", joined)

    def test_live_rejection_moves_clip_to_review_hold_and_writes_reason(self) -> None:
        bad = _valid_ig_candidate()
        bad["critic_score"] = 5.0
        outcome = self._audit(bad, dry_run=False)
        self.assertFalse(outcome["approved"])
        self.assertFalse(outcome["video"].exists())
        held = outcome["review_hold"] / "weather" / outcome["video"].name
        self.assertTrue(held.exists())
        reason_file = outcome["review_hold"] / "weather" / f"{bad['clip_id']}_reason.json"
        self.assertTrue(reason_file.exists())
        reason_doc = json.loads(reason_file.read_text(encoding="utf-8"))
        self.assertFalse(reason_doc["approved"])
        self.assertEqual(outcome["metrics"]["held_file"], str(held))
        self.assertTrue((outcome["ig_data"] / "policy_logs.json").exists())

    def test_dry_run_rejection_is_strictly_non_mutating(self) -> None:
        bad = _valid_ig_candidate()
        bad["critic_score"] = 5.0
        outcome = self._audit(bad, dry_run=True)
        self.assertFalse(outcome["approved"])
        self.assertEqual(outcome["metrics"]["dry_run"], True)
        self.assertTrue(outcome["video"].exists())
        self.assertFalse(outcome["review_hold"].exists())
        self.assertFalse(outcome["ig_data"].exists())


class IgRendererTests(unittest.TestCase):
    def test_filters_are_1080x1920_lanczos_30fps(self) -> None:
        self.assertEqual(ig_reel_renderer.FPS, 30)
        kb = ig_reel_renderer._ken_burns_filter(0, 120, "eq=contrast=1.08")
        self.assertIn("fps=30", kb)
        self.assertIn("flags=lanczos", kb)
        self.assertIn("1080:1920", kb)
        self.assertIn("zoompan", kb)
        vid = ig_reel_renderer._video_media_filter("eq=contrast=1.08")
        self.assertIn("fps=30", vid)
        self.assertIn("flags=lanczos", vid)
        self.assertIn("1080:1920", vid)

    def test_validate_rendered_info_enforces_strict_specs(self) -> None:
        good = {"duration_sec": 32.0, "width": 1080, "height": 1920, "has_audio": True}
        self.assertEqual(ig_reel_renderer.validate_rendered_info(good), [])
        self.assertTrue(
            ig_reel_renderer.validate_rendered_info(dict(good, duration_sec=27.5))
        )
        self.assertTrue(
            ig_reel_renderer.validate_rendered_info(dict(good, duration_sec=38.5))
        )
        self.assertTrue(
            ig_reel_renderer.validate_rendered_info(dict(good, duration_sec=0))
        )
        self.assertTrue(
            ig_reel_renderer.validate_rendered_info(dict(good, width=720, height=1280))
        )
        self.assertTrue(
            ig_reel_renderer.validate_rendered_info(dict(good, has_audio=False))
        )

    def test_render_failure_isolated_to_one_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            edit_plan = root / "edit_plan.json"
            rendered_file = root / "rendered.json"
            edit_plan.write_text(
                json.dumps({"candidates": [{"clip_id": "c1"}, {"clip_id": "c2"}]}), encoding="utf-8"
            )
            out2 = root / "output" / "c2.mp4"
            out2.parent.mkdir(parents=True)
            out2.write_bytes(b"m" * 60000)

            def fake_render(cand: dict) -> Path:
                if cand["clip_id"] == "c1":
                    raise RuntimeError("ffmpeg exploded")
                return out2

            with patch.object(ig_reel_renderer, "EDIT_PLAN_FILE", edit_plan), patch.object(
                ig_reel_renderer, "RENDERED_FILE", rendered_file
            ), patch.object(ig_reel_renderer, "ROOT_DIR", root), patch.object(
                ig_reel_renderer, "render_candidate_reel", side_effect=fake_render
            ), patch.object(
                ig_reel_renderer,
                "probe_media_info",
                return_value={"duration_sec": 32.0, "width": 1080, "height": 1920, "has_audio": True},
            ):
                rendered = ig_reel_renderer.render_all_planned_reels()
            self.assertEqual(len(rendered), 1)
            self.assertEqual(rendered[0]["clip_id"], "c2")
            self.assertEqual(rendered[0]["render_fps"], 30)
            doc = json.loads(rendered_file.read_text(encoding="utf-8"))
            self.assertEqual(len(doc["render_failures"]), 1)
            self.assertIn("RuntimeError: ffmpeg exploded", doc["render_failures"][0]["error"])

    def test_all_candidates_failing_raises_after_recording_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            edit_plan = root / "edit_plan.json"
            rendered_file = root / "rendered.json"
            edit_plan.write_text(
                json.dumps({"candidates": [{"clip_id": "c1"}, {"clip_id": "c2"}]}), encoding="utf-8"
            )
            with patch.object(ig_reel_renderer, "EDIT_PLAN_FILE", edit_plan), patch.object(
                ig_reel_renderer, "RENDERED_FILE", rendered_file
            ), patch.object(
                ig_reel_renderer,
                "render_candidate_reel",
                side_effect=RuntimeError("always fails"),
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    ig_reel_renderer.render_all_planned_reels()
            self.assertIn("All 2 Reel candidate", str(ctx.exception))
            doc = json.loads(rendered_file.read_text(encoding="utf-8"))
            self.assertEqual(len(doc["render_failures"]), 2)
            self.assertEqual(doc["rendered"], [])


class IgProducerIsolationTests(unittest.TestCase):
    def test_one_failed_candidate_does_not_abort_second(self) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")

        def topic_obj(n: int) -> dict:
            title = f"Live trend signal number {n} for Delhi weather"
            return {
                "topic": f"Delhi weather alert update number {n}",
                "fact_context": f"India Meteorological Department issued weather alert number {n} for Delhi today.",
                "category": "weather",
                "trend_source": "GoogleNewsIndia",
                "trend_signal_title": title,
                "trend_url": f"https://example.com/signal-{n}",
                "trend_evidence": f"GoogleNewsIndia: {title} (https://example.com/signal-{n})",
                "trend_fetched_at": now,
            }

        def fake_script(topic: dict, brain: dict, idx: int) -> dict:
            scenes = _scenes()
            spoken = " ".join(sc["line"] for sc in scenes)
            return {
                "hook_caption": "Delhi rain alert changes today",
                "post_caption": "Here is what the live weather trend actually says for commuters today.",
                "hashtags": ["#DelhiWeather", "#RainAlert", "#IndiaWeather", "#MonsoonUpdate", "#DelhiTraffic"],
                "scenes": scenes,
                "spoken_script": spoken,
                "provider": "test+test",
                "critic_score": 9.0,
                "critic_critique": "Strong",
                "target_length_sec": 32,
            }

        state = {"voice_calls": 0}

        def fake_voice(text: str, out_base: Path, voice: str, allow_silent: bool) -> tuple[Path, str]:
            state["voice_calls"] += 1
            if state["voice_calls"] == 1:
                raise RuntimeError("edge-tts unavailable")
            path = out_base.with_suffix(".mp3")
            path.write_bytes(b"a" * 2400)
            return path, "edge-tts:test"

        topics = [topic_obj(1), topic_obj(2), topic_obj(3)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(producer, "ROOT_DIR", root), patch.object(
                producer, "WORK_ASSETS_DIR", root / "output_ig_reels" / "_work"
            ), patch.object(
                producer, "EDIT_PLAN_FILE", root / "ig_data" / "edit_plan.json"
            ), patch.object(producer, "ensure_ig_dirs"), patch.object(
                producer, "load_ig_brain", return_value={"central_strategy_brain": {}}
            ), patch.object(
                producer, "_recent_used_topics", return_value=set()
            ), patch.object(
                producer, "_select_live_topics", return_value=(topics, {"raw_signals": 3, "selected_signals": 3})
            ), patch.object(
                producer, "_write_and_critique_genz_script", side_effect=fake_script
            ), patch.object(
                producer, "_synthesize_scene_voice", side_effect=fake_voice
            ), patch.object(
                producer, "probe_media_duration", return_value=4.0
            ), patch.object(
                producer,
                "_fetch_scene_visual",
                return_value={"type": "image", "path": "frame.png", "source": "pexels-photo"},
            ), patch.dict(os.environ, {"AGNES_API_KEY": ""}):
                plan = producer.build_original_edit_plan(max_candidates=2, allow_silent_fallback=False)

        self.assertEqual(plan["mode"], "trend_first_all_topics")
        self.assertEqual(len(plan["candidates"]), 2)
        self.assertEqual(plan["candidates"][0]["topic"], "Delhi weather alert update number 2")
        self.assertEqual(plan["candidates"][1]["topic"], "Delhi weather alert update number 3")
        self.assertEqual(plan["candidates"][0]["source_type"], "original_ai")
        self.assertEqual(plan["candidates"][0]["critic_score"], 9.0)
        self.assertIn("source_id", plan["candidates"][0])
        self.assertTrue(28.0 <= plan["candidates"][0]["duration_sec"] <= 38.0)
        self.assertEqual(len(plan["candidate_failures"]), 1)
        self.assertEqual(plan["candidate_failures"][0]["candidate"], 1)
        self.assertIn("RuntimeError", plan["candidate_failures"][0]["error"])
        self.assertIn("edge-tts unavailable", plan["candidate_failures"][0]["error"])


class IgProducerGuardrailRepairTests(unittest.TestCase):
    def _topic_obj(self) -> dict:
        anchor = _fresh_anchor()
        return {
            "topic": "Delhi weather alert changes morning commute plans",
            "fact_context": "India Meteorological Department issued a heavy rain alert for Delhi today.",
            "category": "weather",
            "trend_source": anchor["source"],
            "trend_signal_title": anchor["signal_title"],
            "trend_url": anchor["url"],
            "trend_evidence": anchor["evidence"],
            "trend_fetched_at": anchor["fetched_at"],
        }

    def _draft_payload(self) -> dict:
        return {
            "hook_caption": "Delhi rain alert changes today",
            "post_caption": (
                "Here is what the live weather trend actually says and how to plan your commute safely "
                "before heading out."
            ),
            "hashtags": ["#DelhiWeather", "#RainAlert", "#IndiaWeather", "#MonsoonUpdate", "#DelhiTraffic"],
            "scenes": [dict(sc) for sc in _scenes()],
        }

    def test_visual_query_repair_keeps_valid_and_fixes_vague_or_long_queries(self) -> None:
        topic = self._topic_obj()
        self.assertEqual(
            producer._repair_visual_query("Delhi rain alert", "Crowded metro station in rain", topic),
            "delhi rain alert",
        )
        vague = producer._repair_visual_query("rain", "Crowded metro station entrance in heavy rain", topic)
        self.assertTrue(2 <= len(vague.split()) <= 5, vague)
        self.assertLessEqual(len(vague), 42)
        long_q = producer._repair_visual_query(
            "extremely long unrealistic stock footage search phrase about monsoon traffic",
            "Commuters waiting under umbrellas near Delhi metro gate",
            topic,
        )
        self.assertTrue(2 <= len(long_q.split()) <= 5, long_q)
        self.assertLessEqual(len(long_q), 42)
        fallback = producer._repair_visual_query("", "", {"topic": "", "fact_context": ""})
        self.assertEqual(fallback, "trending visual")

    def test_script_guardrail_repairs_query_caption_and_hook_instead_of_rejecting(self) -> None:
        topic = self._topic_obj()
        payload = self._draft_payload()
        payload["scenes"][0]["visual_query"] = "rain"
        payload["scenes"][0]["stock_query"] = "rain"
        payload["scenes"][1]["visual_query"] = " ".join(["very", "long", "stock", "search", "phrase", "extra"])
        payload["scenes"][2]["caption"] = ""
        payload["scenes"][3]["caption"] = "THIS CAPTION HAS WAY TOO MANY LOUD WORDS NOW"
        payload["hook_caption"] = "Delhi rain alert changes today and traffic will slow everyone down badly"
        payload["hashtags"] = "#DelhiWeather, #RainAlert"

        captured: dict = {}

        def fake_guarded(**kwargs):
            captured[kwargs["role"]] = kwargs
            if "Scriptwriter" in kwargs["role"]:
                ok, reason = kwargs["guardrail_fn"](payload)
                if not ok:
                    raise AssertionError(f"writer guardrail rejected repaired draft: {reason}")
                return payload, "test-writer"
            if "Critic" in kwargs["role"]:
                return (
                    {"overall_score": 8.5, "critique": "Sharp and accurate.", "approved": True, "revised_script": None},
                    "test-critic",
                )
            raise AssertionError(f"unexpected role {kwargs['role']}")

        with patch.object(producer, "call_ig_llm_guarded", side_effect=fake_guarded):
            result = producer._write_and_critique_genz_script(topic, {"central_strategy_brain": {}}, 0)

        self.assertEqual(captured["Gen Z Trend-First Original IG Reels Scriptwriter"]["max_retries"], 3)
        self.assertEqual(captured["IG Reels Retention Critic & Fact/Punch-Up Editor"]["max_retries"], 2)
        self.assertEqual(result["critic_score"], 8.5)
        for sc in result["scenes"]:
            self.assertTrue(2 <= len(sc["visual_query"].split()) <= 5, sc["visual_query"])
            self.assertLessEqual(len(sc["visual_query"]), 42)
            self.assertLessEqual(len(sc["caption"].split()), 6)
            self.assertTrue(sc["caption"])
        self.assertLessEqual(len(result["hook_caption"].split()), 8)
        self.assertLessEqual(len(result["hook_caption"]), 44)
        self.assertGreaterEqual(len(result["hashtags"]), 5)

    def test_critic_sub8_rejected_even_with_revision_and_bad_revision_falls_back_to_draft(self) -> None:
        topic = self._topic_obj()
        payload = self._draft_payload()
        captured: dict = {}

        def fake_guarded(**kwargs):
            captured[kwargs["role"]] = kwargs
            if "Scriptwriter" in kwargs["role"]:
                ok, reason = kwargs["guardrail_fn"](payload)
                self.assertTrue(ok, reason)
                return payload, "test-writer"
            if "Critic" in kwargs["role"]:
                return (
                    {
                        "overall_score": 8.4,
                        "critique": "Hook could be tighter.",
                        "approved": True,
                        "revised_script": {
                            "hook_caption": "Delhi rain alert today",
                            "post_caption": "Short revision caption with context for commuters in Delhi today.",
                            "hashtags": ["#DelhiWeather", "#RainAlert", "#IndiaWeather", "#MonsoonUpdate", "#DelhiTraffic"],
                            "scenes": [
                                {**dict(sc), "line": " ".join(sc["line"].split()[:8])}
                                for sc in _scenes()
                            ],
                        },
                    },
                    "test-critic",
                )
            raise AssertionError(f"unexpected role {kwargs['role']}")

        with patch.object(producer, "call_ig_llm_guarded", side_effect=fake_guarded):
            result = producer._write_and_critique_genz_script(topic, {"central_strategy_brain": {}}, 0)

        # Revision has ~74 words (invalid), so the already validated draft is kept.
        self.assertTrue(result["critic_revision_kept_draft"])
        self.assertEqual(result["spoken_script"], " ".join(sc["line"] for sc in _scenes()))
        valid_reasons = quality_rules.validate_ig_script_quality(result)
        self.assertEqual(valid_reasons, [])

        critic_guard = captured["IG Reels Retention Critic & Fact/Punch-Up Editor"]["guardrail_fn"]
        ok_no_rev, reason_no_rev = critic_guard({"overall_score": 7.5, "revised_script": None})
        self.assertFalse(ok_no_rev)
        self.assertIn("8", reason_no_rev)
        ok_with_rev, _ = critic_guard({"overall_score": 7.5, "revised_script": payload})
        self.assertFalse(ok_with_rev)
        ok_pass, _ = critic_guard({"overall_score": 8.0, "revised_script": None})
        self.assertTrue(ok_pass)


class IgPublisherDryRunTests(unittest.TestCase):
    def test_dry_run_publish_is_read_only_and_mirrors_duplicate_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history_path = root / "posted_history.json"
            rendered_path = root / "rendered_candidates.json"
            original_history = json.dumps(
                {
                    "posts": [
                        {
                            "clip_id": "old_clip",
                            "source_id": "orig_old_signal",
                            "date": "2026-12-20",
                            "dry_run": False,
                        }
                    ]
                },
                indent=2,
            )
            history_path.write_text(original_history, encoding="utf-8")
            cand = _valid_ig_candidate()
            cand["rendered_mp4"] = "output_ig_reels/weather/ig_weather_test_c1.mp4"
            rendered_path.write_text(json.dumps({"rendered": [cand]}), encoding="utf-8")

            with patch.object(publish_instagram, "ROOT_DIR", root), patch.object(
                publish_instagram, "POSTED_HISTORY_FILE", history_path
            ), patch.object(publish_instagram, "RENDERED_FILE", rendered_path), patch.object(
                publish_instagram, "ensure_ig_dirs"
            ) as ensure_mock, patch.object(
                publish_instagram,
                "audit_reel_candidate",
                return_value=(True, [], {"production_score": 97, "trend_source": "GoogleNewsIndia"}),
            ) as audit_mock:
                result = publish_instagram.run_publish(dry_run=True)

            self.assertEqual(result["status"], "dry_run_approved")
            self.assertEqual(result["clip_id"], "ig_weather_test_c1")
            self.assertEqual(result["policy_metrics"]["production_score"], 97)
            self.assertEqual(result["trend_anchor"]["source"], "GoogleNewsIndia")
            self.assertFalse(result["history_mutated"])
            self.assertEqual(history_path.read_text(encoding="utf-8"), original_history)
            ensure_mock.assert_not_called()
            audit_mock.assert_called_once()
            self.assertEqual(audit_mock.call_args.kwargs["dry_run"], True)

            # Mirror live duplicate history in dry-run: candidate already posted -> skipped, audit not called.
            dup_history = {
                "posts": [
                    {
                        "clip_id": "ig_weather_test_c1",
                        "source_id": cand["source_id"],
                        "date": "2026-12-20",
                        "dry_run": False,
                    }
                ]
            }
            history_path.write_text(json.dumps(dup_history), encoding="utf-8")
            before = history_path.read_text(encoding="utf-8")
            with patch.object(publish_instagram, "ROOT_DIR", root), patch.object(
                publish_instagram, "POSTED_HISTORY_FILE", history_path
            ), patch.object(publish_instagram, "RENDERED_FILE", rendered_path), patch.object(
                publish_instagram, "ensure_ig_dirs"
            ), patch.object(publish_instagram, "audit_reel_candidate") as audit_dup:
                dup_result = publish_instagram.run_publish(dry_run=True)
            self.assertEqual(dup_result["status"], "all_held")
            audit_dup.assert_not_called()
            self.assertEqual(history_path.read_text(encoding="utf-8"), before)


class IgInsightsTests(unittest.TestCase):
    def test_store_insight_metrics_is_zero_safe_and_max_merge(self) -> None:
        row = {"ig_views": 500, "ig_plays": 480, "ig_likes": 20}
        positive = ig_brain_improver._store_insight_metrics(
            row,
            [
                {"name": "views", "values": [{"value": 0}]},
                {"name": "plays", "total_value": {"value": 0}},
                {"name": "likes", "values": [{"value": 0}]},
            ],
        )
        self.assertEqual(positive, 0)
        self.assertEqual(row["ig_views"], 500)
        self.assertEqual(row["ig_plays"], 480)
        self.assertEqual(row["ig_likes"], 20)

        positive = ig_brain_improver._store_insight_metrics(
            row,
            [
                {"name": "plays", "values": [{"value": 700}]},
                {"name": "reach", "values": [{"value": 1200}]},
                {"name": "likes", "values": [{"value": 15}]},
            ],
        )
        self.assertEqual(positive, 1)
        self.assertEqual(row["ig_views"], 700)
        self.assertEqual(row["ig_plays"], 700)
        self.assertEqual(row["ig_reach"], 1200)
        self.assertEqual(row["ig_likes"], 20)

        fresh_row: dict = {}
        ig_brain_improver._store_insight_metrics(fresh_row, [{"name": "views", "values": [{"value": 0}]}])
        self.assertEqual(fresh_row.get("ig_views"), 0)

    def test_extract_and_merge_views_sync_payload(self) -> None:
        self.assertEqual(
            check_views_sync.extract_metric_value({"name": "views", "values": [{"value": 10}, {"value": 44}]}),
            44,
        )
        self.assertEqual(
            check_views_sync.extract_metric_value({"name": "plays", "total_value": {"value": 88}}),
            88,
        )
        acc = {"views": 500, "plays": 480}
        positive, seen = check_views_sync.merge_insight_payload(
            acc,
            {
                "data": [
                    {"name": "views", "values": [{"value": 0}]},
                    {"name": "plays", "values": [{"value": 0}]},
                ]
            },
        )
        self.assertEqual(positive, 0)
        self.assertEqual(seen, 2)
        self.assertEqual(acc["views"], 500)
        self.assertEqual(acc["plays"], 480)

        positive, seen = check_views_sync.merge_insight_payload(
            acc,
            {"data": [{"name": "plays", "values": [{"value": 700}]}]},
        )
        self.assertEqual(positive, 1)
        self.assertEqual(seen, 1)
        self.assertEqual(acc["views"], 700)
        self.assertEqual(acc["plays"], 700)

    def test_probe_batch_fallback_to_plays_metric(self) -> None:
        calls: list[tuple[str, str | None]] = []

        def fetch(url: str, params: dict) -> tuple[int, dict, str]:
            self.assertIn("/123/insights", url)
            metric = str(params["metric"])
            calls.append((metric, params.get("period")))
            if metric.startswith("views,"):
                return 400, {"error": {"message": "unsupported metric"}}, "bad"
            if metric.startswith("plays,"):
                return (
                    200,
                    {
                        "data": [
                            {"name": "plays", "values": [{"value": 900}]},
                            {"name": "reach", "values": [{"value": 1500}]},
                        ]
                    },
                    "ok",
                )
            raise AssertionError(f"unexpected metric {metric}")

        result = check_views_sync.probe_media_insights("123", "unit-test-token", fetch=fetch)
        self.assertEqual(result["positive_plays"], 900)
        self.assertEqual(result["values"]["views"], 900)
        self.assertEqual(result["values"]["plays"], 900)
        self.assertEqual(result["values"]["reach"], 1500)
        self.assertTrue(result["saw_200_data"])
        self.assertEqual(calls[0][1], "lifetime")
        self.assertEqual(calls[1][1], "lifetime")
        self.assertTrue(calls[1][0].startswith("plays,"))

    def test_probe_zero_200_continues_to_individual_metric_fallback(self) -> None:
        calls: list[tuple[str, str | None]] = []

        def fetch(url: str, params: dict) -> tuple[int, dict, str]:
            metric = str(params["metric"])
            calls.append((metric, params.get("period")))
            if "," in metric:
                return 200, {"data": [{"name": metric.split(",")[0], "values": [{"value": 0}]}]}, "zero"
            if metric == "views":
                return 200, {"data": [{"name": "views", "values": [{"value": 0}]}]}, "zero"
            if metric == "plays":
                return 200, {"data": [{"name": "plays", "total_value": {"value": 432}}]}, "ok"
            return 400, {"error": {"message": "unsupported"}}, "bad"

        result = check_views_sync.probe_media_insights("123", "unit-test-token", fetch=fetch)
        self.assertEqual(result["positive_plays"], 432)
        self.assertEqual(result["values"]["views"], 432)
        self.assertEqual(result["values"]["plays"], 432)
        self.assertTrue(result["saw_200_data"])
        self.assertTrue(any(metric == "plays" for metric, _ in calls))
        self.assertTrue(any(period is None for _, period in calls))
        self.assertGreater(len(calls), 10)

    def test_probe_distinguishes_readable_zero_from_failure(self) -> None:
        def zero_fetch(url: str, params: dict) -> tuple[int, dict, str]:
            return 200, {"data": [{"name": "views", "values": [{"value": 0}]}]}, "zero"

        zero_res = check_views_sync.probe_media_insights("123", "unit-test-token", fetch=zero_fetch)
        self.assertTrue(zero_res["saw_200_data"])
        self.assertEqual(zero_res["positive_plays"], 0)

        def fail_fetch(url: str, params: dict) -> tuple[int, dict, str]:
            return 400, {"error": {"message": "blocked"}}, "bad"

        fail_res = check_views_sync.probe_media_insights("123", "unit-test-token", fetch=fail_fetch)
        self.assertFalse(fail_res["saw_200_data"])
        self.assertEqual(fail_res["positive_plays"], 0)
        self.assertTrue(fail_res["errors"])


class TtsFallbackTests(unittest.TestCase):
    def test_edge_voice_candidates_primary_first_then_alternate(self) -> None:
        self.assertEqual(
            tts_fallback.edge_voice_candidates("hi-IN-MadhurNeural", attempts=2),
            ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
        )
        self.assertEqual(
            tts_fallback.edge_voice_candidates("en-US-AndrewNeural", attempts=2),
            ["en-US-AndrewNeural", "en-US-GuyNeural"],
        )

    def test_edge_retry_switches_voice_and_returns_timings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voice.mp3"
            calls: list[str] = []

            def edge_fn(voice: str):
                calls.append(voice)
                if len(calls) == 1:
                    raise ConnectionError("service closed connection 1006")
                out.write_bytes(b"a" * 2000)
                return [{"word": "hello", "start": 0.0}]

            with patch.object(tts_fallback, "synthesize_espeak") as espeak_mock, patch.object(
                tts_fallback, "synthesize_windows_sapi"
            ) as sapi_mock:
                src, timings = tts_fallback.synthesize_scene_with_fallbacks(
                    "hello world",
                    out,
                    "en-US-AndrewNeural",
                    "English",
                    edge_fn,
                    edge_attempts=2,
                    retry_delay=0,
                )

            self.assertEqual(src, "edge-tts:en-US-GuyNeural")
            self.assertEqual(calls, ["en-US-AndrewNeural", "en-US-GuyNeural"])
            self.assertEqual(timings, [{"word": "hello", "start": 0.0}])
            espeak_mock.assert_not_called()
            sapi_mock.assert_not_called()

    def test_espeak_fallback_when_edge_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voice.mp3"

            def edge_fn(voice: str):
                raise ConnectionError("1006")

            def fake_espeak(text: str, dest: Path, language: str = "Hindi", ffmpeg_bin=None):
                Path(dest).write_bytes(b"e" * 2000)
                return True, "espeak:en-us"

            with patch.object(tts_fallback, "synthesize_espeak", side_effect=fake_espeak) as espeak_mock, patch.object(
                tts_fallback, "synthesize_windows_sapi"
            ) as sapi_mock:
                src, timings = tts_fallback.synthesize_scene_with_fallbacks(
                    "hello world",
                    out,
                    "hi-IN-MadhurNeural",
                    "Hindi",
                    edge_fn,
                    edge_attempts=2,
                    retry_delay=0,
                )

            self.assertEqual(src, "espeak:en-us")
            self.assertIsNone(timings)
            self.assertEqual(espeak_mock.call_count, 1)
            sapi_mock.assert_not_called()

    def test_all_fallbacks_fail_with_clear_error_not_powershell_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voice.mp3"

            def edge_fn(voice: str):
                raise ConnectionError("1006")

            with patch.object(tts_fallback, "synthesize_espeak", return_value=(False, "")), patch.object(
                tts_fallback, "synthesize_windows_sapi", return_value=False
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    tts_fallback.synthesize_scene_with_fallbacks(
                        "hello world",
                        out,
                        "hi-IN-MadhurNeural",
                        "Hindi",
                        edge_fn,
                        edge_attempts=2,
                        retry_delay=0,
                    )
            message = str(ctx.exception)
            self.assertIn("hi-IN-MadhurNeural", message)
            self.assertIn("hi-IN-SwaraNeural", message)
            self.assertIn("espeak-ng", message)
            self.assertIn("Windows SAPI", message)

    def test_missing_binaries_are_skipped_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voice.mp3"
            with patch.object(tts_fallback.shutil, "which", return_value=None):
                self.assertFalse(
                    tts_fallback.synthesize_windows_sapi("hello", out, ffmpeg_bin="/usr/bin/ffmpeg")
                )
                self.assertEqual(
                    tts_fallback.synthesize_espeak("hello", out, ffmpeg_bin="/usr/bin/ffmpeg"),
                    (False, ""),
                )


class ScheduleAccountingTests(unittest.TestCase):
    def test_rendered_count_survives_missing_work_artifacts(self) -> None:
        slots = [
            {
                "video_id": "2026-12-27_v1",
                "video_file": "data/work/2026-12-27_v1/2026-12-27_v1_final.mp4",
                "qa_passed": True,
                "published": True,
            },
            {
                "video_id": "2026-12-27_v2",
                "video_file": "data/work/2026-12-27_v2/2026-12-27_v2_final.mp4",
                "qa_passed": True,
                "published": True,
            },
            {
                "video_id": "2026-12-27_v3",
                "rendered": True,
                "video_file": "data/work/2026-12-27_v3/2026-12-27_v3_final.mp4",
                "qa_passed": False,
            },
            {
                "video_id": "2026-12-27_v4",
                "rendered": False,
                "video_file": "data/work/2026-12-27_v4/2026-12-27_v4_final.mp4",
                "qa_passed": False,
            },
            {"video_id": "2026-12-27_v5", "stage": "planned"},
        ]
        self.assertEqual(schedule_utils.count_rendered_slots(slots), 3)
        self.assertTrue(schedule_utils.slot_was_rendered(slots[0]))
        self.assertFalse(schedule_utils.slot_was_rendered(slots[3]))

    def test_scripted_slots_count(self) -> None:
        slots = [
            {"title": "Scripted title"},
            {"script_data": {"hook": "x"}},
            {"video_file": "data/work/v.mp4"},
            {"rendered": True},
            {"stage": "planned"},
        ]
        self.assertEqual(schedule_utils.count_scripted_slots(slots), 4)


class DryRunIsolationTests(unittest.TestCase):
    def test_sandbox_snapshots_state_without_touching_originals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            runs_dir = data_dir / "runs"
            runs_dir.mkdir(parents=True)
            (data_dir / "state.json").write_text('{"marker": "original"}', encoding="utf-8")
            (data_dir / "schedule.json").write_text('{"date": "2026-12-28"}', encoding="utf-8")
            (data_dir / "team_playbook.md").write_text("# Original", encoding="utf-8")
            (runs_dir / "2026-12-28.json").write_text('{"date": "2026-12-28"}', encoding="utf-8")
            (runs_dir / "index.json").write_text('{"days": []}', encoding="utf-8")
            (runs_dir / "notes.txt").write_text("ignore", encoding="utf-8")

            superseded = root / "data" / "dry_run"
            superseded.mkdir()
            (superseded / "stale.txt").write_text("stale", encoding="utf-8")

            mapping = dry_run_sandbox.prepare_dry_run_sandbox(data_dir, runs_dir, superseded)
            sandbox = mapping["sandbox"]
            self.assertEqual(sandbox, superseded)
            self.assertFalse((sandbox / "stale.txt").exists())
            self.assertEqual(
                mapping["STATE_FILE"].read_text(encoding="utf-8"),
                '{"marker": "original"}',
            )
            self.assertEqual(
                mapping["PLAYBOOK_FILE"].read_text(encoding="utf-8"),
                "# Original",
            )
            self.assertTrue((mapping["RUNS_DIR"] / "2026-12-28.json").exists())
            self.assertTrue((mapping["RUNS_DIR"] / "index.json").exists())
            self.assertFalse((mapping["RUNS_DIR"] / "notes.txt").exists())
            self.assertEqual(mapping["TREND_BRIEF_FILE"], sandbox / "trend_brief.json")

            # Mutating sandbox paths must never leak back to the tracked originals.
            mapping["STATE_FILE"].write_text('{"marker": "dry-run"}', encoding="utf-8")
            mapping["SCHEDULE_FILE"].write_text('{"dry_run": true}', encoding="utf-8")
            self.assertEqual(
                (data_dir / "state.json").read_text(encoding="utf-8"),
                '{"marker": "original"}',
            )
            self.assertEqual(
                (data_dir / "schedule.json").read_text(encoding="utf-8"),
                '{"date": "2026-12-28"}',
            )

    def test_ig_brain_dry_run_skips_persisting_brain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain_file = Path(tmp) / "ig_brain.json"
            brain_file.write_text('{"marker": "untouched"}', encoding="utf-8")
            with patch.object(ig_brain_improver, "BRAIN_FILE", brain_file), patch.object(
                ig_brain_improver, "ensure_ig_dirs"
            ), patch.dict(os.environ, {"IG_DRY_RUN": "true"}):
                ig_brain_improver.save_ig_brain(ig_brain_improver._default_ig_brain())
            self.assertEqual(brain_file.read_text(encoding="utf-8"), '{"marker": "untouched"}')

            brain_file.write_text('{"marker": "untouched"}', encoding="utf-8")
            with patch.object(ig_brain_improver, "BRAIN_FILE", brain_file), patch.object(
                ig_brain_improver, "ensure_ig_dirs"
            ), patch.dict(os.environ, {"IG_DRY_RUN": ""}):
                ig_brain_improver.save_ig_brain(ig_brain_improver._default_ig_brain())
            self.assertIn("central_strategy_brain", brain_file.read_text(encoding="utf-8"))


class DryRunModulePatchTests(unittest.TestCase):
    def test_main_module_paths_are_patched_and_restored(self) -> None:
        class FakeState:
            STATE_FILE = "real/state.json"
            RUNS_DIR = "real/runs"

        class FakeMain:
            STATE_FILE = "real/state.json"
            SCHEDULE_FILE = "real/schedule.json"
            RUNS_DIR = "real/runs"
            TREND_BRIEF_FILE = "real/trend_brief.json"
            UNRELATED = "keep"

        mapping = {
            "STATE_FILE": Path("sandbox/state.json"),
            "SCHEDULE_FILE": Path("sandbox/schedule.json"),
            "RUNS_DIR": Path("sandbox/runs"),
            "TREND_BRIEF_FILE": Path("sandbox/trend_brief.json"),
        }
        fake_state, fake_main = FakeState(), FakeMain()
        patches = dry_run_sandbox.apply_module_path_patches(mapping, [fake_state, fake_main, fake_main])
        try:
            self.assertEqual(fake_state.STATE_FILE, Path("sandbox/state.json"))
            self.assertEqual(fake_state.RUNS_DIR, Path("sandbox/runs"))
            self.assertEqual(fake_main.STATE_FILE, Path("sandbox/state.json"))
            self.assertEqual(fake_main.SCHEDULE_FILE, Path("sandbox/schedule.json"))
            self.assertEqual(fake_main.TREND_BRIEF_FILE, Path("sandbox/trend_brief.json"))
            self.assertEqual(fake_main.UNRELATED, "keep")
        finally:
            dry_run_sandbox.restore_module_path_patches(patches)
        self.assertEqual(fake_state.STATE_FILE, "real/state.json")
        self.assertEqual(fake_main.SCHEDULE_FILE, "real/schedule.json")
        self.assertEqual(fake_main.TREND_BRIEF_FILE, "real/trend_brief.json")

    def test_attempted_slot_count_includes_failed_production(self) -> None:
        slots = [
            {"video_id": "v1", "stage": "awaiting_live_trend_research"},
            {"video_id": "v2", "stage": "qa_failed", "production_attempted": True},
            {"video_id": "v3", "stage": "qa_passed", "qa_passed": True},
            {"video_id": "v4", "stage": "published", "title": "t"},
        ]
        self.assertFalse(schedule_utils.slot_was_attempted(slots[0]))
        self.assertTrue(schedule_utils.slot_was_attempted(slots[1]))
        self.assertTrue(schedule_utils.slot_was_attempted(slots[2]))
        self.assertTrue(schedule_utils.slot_was_attempted(slots[3]))
        self.assertEqual(schedule_utils.count_attempted_slots(slots), 3)


class SafetyAndWorkflowTests(unittest.TestCase):
    def test_secret_scan_clean(self) -> None:
        self.assertEqual(secret_scan.scan_repository(), [])

    def test_workflows_enforce_dry_run_agnes_and_no_niche(self) -> None:
        office = (ROOT / ".github" / "workflows" / "daily_office.yml").read_text(encoding="utf-8")
        ig = (ROOT / ".github" / "workflows" / "daily_ig_reels.yml").read_text(encoding="utf-8")
        config = (ROOT / "config" / "config.yaml").read_text(encoding="utf-8")

        for text in (office, ig):
            self.assertIn("AGNES_API_KEY: ${{ secrets.AGNES_API_KEY }}", text)
            self.assertIn('AGNES_FIX_V25_PORTRAIT_ROTATION: "1"', text)
            self.assertIn("default: true", text)
            self.assertIn("vars.DRY_RUN == 'false'", text)
            self.assertNotIn("OFFICE_NICHE", text)
            self.assertNotIn("niche:", text)

        self.assertIn("steps.mode.outputs.dry_run != 'true'", office)
        self.assertIn("steps.mode.outputs.dry_run != 'true'", ig)
        self.assertIn("IG_DRY_RUN: ${{ steps.mode.outputs.dry_run }}", ig)
        self.assertIn("data/dry_run/runs/*.json", office)
        self.assertIn("isolated_dry_run_state", (ROOT / "src" / "manager.py").read_text(encoding="utf-8"))
        self.assertIn("python scripts/publish_instagram.py --dry-run", ig)
        self.assertIn("dry_run: true", config)
        state_src = (ROOT / "src" / "state.py").read_text(encoding="utf-8")
        self.assertIn("__main__", state_src)
        self.assertIn("llama-3.3-70b-versatile", state_src)
        self.assertIn("_cooldown_model", state_src)
        manager_src = (ROOT / "src" / "manager.py").read_text(encoding="utf-8")
        self.assertIn("count_attempted_slots", manager_src)
        self.assertIn("production_attempted", manager_src)
        self.assertIn("mode: \"trend_first_all_topics\"", config)
        self.assertIn("agnes_clips_per_video: 2", config)
        self.assertIn("agnes_clips_per_reel: 1", config)
        # Keep setup fast on throttled GitHub mirrors: no heavy apt ffmpeg/fonts trees.
        self.assertNotIn("fonts-noto-core", office)
        self.assertNotIn("apt-get install -y -qq ffmpeg", ig)
        self.assertIn("notofonts", office)
        self.assertIn("imageio_ffmpeg", ig)


class VoiceTempoFittingTests(unittest.TestCase):
    def test_no_change_when_already_inside_window(self) -> None:
        self.assertEqual(quality_rules.compute_voice_tempo([4.0] * 8), 1.0)

    def test_long_narration_is_compressed_into_28_38s_window(self) -> None:
        factor = quality_rules.compute_voice_tempo([5.1] * 8)
        self.assertGreater(factor, 1.05)
        self.assertLessEqual(factor, 1.45)
        projected = sum([5.1] * 8) / factor + 0.03 * 7 + 0.25
        self.assertGreaterEqual(projected, 28.0)
        self.assertLessEqual(projected, 38.0)

    def test_short_narration_is_slightly_slowed_but_bounded(self) -> None:
        factor = quality_rules.compute_voice_tempo([2.6] * 8)
        self.assertLess(factor, 1.0)
        self.assertGreaterEqual(factor, 0.75)


class VideoEditorVfxTests(unittest.TestCase):
    def test_config_declares_all_vfx_toggles_enabled(self) -> None:
        cfg_text = (ROOT / "config" / "config.yaml").read_text(encoding="utf-8")
        self.assertIn("\nvfx:\n", cfg_text)
        for key in (
            "ken_burns: true",
            "flash_transition: true",
            "impact_shake: true",
            "color_grade: true",
            "vignette: true",
            "film_grain: true",
            "caption_pop: true",
        ):
            self.assertIn(key, cfg_text)

    def test_vfx_filters_and_chunk_helpers(self) -> None:
        try:
            from src import video_editor
        except Exception:
            self.skipTest("Pillow not installed in stdlib-only environment")

        self.assertTrue(video_editor._vfx_enabled({}, "ken_burns"))
        self.assertFalse(video_editor._vfx_enabled({"vfx": {"ken_burns": False}}, "ken_burns"))

        kb_even = video_editor._ken_burns_bg_filter(0, 0, is_video=False)
        kb_odd = video_editor._ken_burns_bg_filter(1, 90, is_video=True)
        self.assertIn("on/1", kb_even)
        self.assertIn("1-on/90", kb_odd)
        self.assertIn("[bg0]", kb_odd)

        detailed = video_editor._group_word_chunks_detailed(
            [
                {"word": "One", "start": 0.0, "end": 0.4},
                {"word": "Two", "start": 0.4, "end": 0.8},
                {"word": "Three", "start": 0.8, "end": 1.2},
            ],
            "One Two Three",
            2.0,
        )
        self.assertEqual(len(detailed), 1)
        self.assertEqual(len(detailed[0]), 4)
        compat = video_editor._group_word_chunks([], "Hello world test", 2.0)
        self.assertEqual(len(compat[0]), 3)

        chain_on = video_editor._vfx_bg_chain(kb_odd, {"vfx": {}}, detailed)
        self.assertIn("eq=contrast=", chain_on)
        self.assertIn("vignette=PI/7", chain_on)
        self.assertIn("noise=alls=2", chain_on)
        self.assertIn("between(t,", chain_on)

        all_off = {
            "vfx": {
                "ken_burns": False,
                "flash_transition": False,
                "impact_shake": False,
                "color_grade": False,
                "vignette": False,
                "film_grain": False,
                "caption_pop": False,
            }
        }
        chain_off = video_editor._vfx_bg_chain(kb_odd, all_off, detailed)
        self.assertNotIn("vignette=", chain_off)
        self.assertNotIn("between(t,", chain_off)
        self.assertIn("[bg]", chain_off)


class IgCommonCooldownTests(unittest.TestCase):
    def test_groq_429_cools_down_model_for_subsequent_calls(self) -> None:
        ig_common.reset_ig_llm_cooldowns()
        seen: list[str] = []

        def fake_http(_method: str, _url: str, *, json_body=None, **_kwargs):
            model = str((json_body or {}).get("model", ""))
            seen.append(model)
            if model == "openai/gpt-oss-120b":
                return 429, b'{"error":{"message":"Rate limit reached"}}'
            return 200, b'{"choices":[{"message":{"content":"{\\"ok\\": true}"}}]}'

        try:
            with patch.dict(os.environ, {"GROQ_API_KEY": "gsk-test-key", "GEMINI_API_KEY": ""}), patch.object(
                ig_common, "http_request", side_effect=fake_http
            ):
                p1, src1 = ig_common.call_ig_llm("sys", "usr")
                p2, src2 = ig_common.call_ig_llm("sys", "usr")
            self.assertEqual(p1, {"ok": True})
            self.assertEqual(src1, "groq:openai/gpt-oss-20b")
            self.assertEqual(p2, {"ok": True})
            self.assertEqual(src2, "groq:openai/gpt-oss-20b")
            self.assertEqual(seen, ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "openai/gpt-oss-20b"])
        finally:
            ig_common.reset_ig_llm_cooldowns()


if __name__ == "__main__":
    unittest.main()
