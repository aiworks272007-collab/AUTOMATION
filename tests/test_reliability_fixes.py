"""Regression tests for TTS fallback, niche relevance, and persisted run accounting.

Stdlib-only so they run locally without the full pipeline dependencies:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import niche_rules, schedule_utils, tts_fallback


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
                self.assertFalse(tts_fallback.synthesize_windows_sapi("hello", out, ffmpeg_bin="/usr/bin/ffmpeg"))
                self.assertEqual(tts_fallback.synthesize_espeak("hello", out, ffmpeg_bin="/usr/bin/ffmpeg"), (False, ""))


class NicheRulesTests(unittest.TestCase):
    OFF_NICHE_TITLES = (
        "gulmarg temperature",
        "newcastle vs man city",
        "afc champions league",
        "new harry potter series where to watch",
        "sensex stock market crash today",
        "exit poll election result live",
    )

    def test_real_off_niche_trends_are_rejected(self) -> None:
        for title in self.OFF_NICHE_TITLES:
            with self.subTest(title=title):
                self.assertFalse(niche_rules.is_niche_relevant(f"{title} Trending in India today"))

    def test_focused_pool_is_in_niche_and_valid(self) -> None:
        self.assertGreaterEqual(len(niche_rules.FOCUSED_PILLAR_POOL), 16)
        for item in niche_rules.FOCUSED_PILLAR_POOL:
            with self.subTest(topic=item["topic"]):
                self.assertTrue(niche_rules.is_niche_relevant(item["topic"]))
                self.assertTrue(
                    niche_rules.is_valid_focused_topic(item["topic"], item["fact_context"]),
                    item["topic"],
                )

    def test_genre_or_fact_cannot_rescue_off_niche_topic(self) -> None:
        self.assertFalse(
            niche_rules.is_valid_focused_topic(
                "Gulmarg Temperature Today Live Update",
                "AI phone camera tech science sensor update for travelers",
            )
        )
        self.assertFalse(
            niche_rules.is_valid_focused_topic(
                "Stock Market AI Prediction Trick Today",
                "AI tools analyze data and patterns for digital investors",
            )
        )

    def test_ai_comparison_topic_is_not_blocked_by_vs(self) -> None:
        self.assertTrue(niche_rules.is_niche_relevant("AI vs Human: Can a phone think like us?"))

    def test_fallback_has_diverse_pillars_and_rotates(self) -> None:
        seen: set[str] = set()
        for offset in range(5):
            picked = niche_rules.select_focused_fallback(4, avoid_topics=[], day_offset=offset)
            self.assertEqual(len(picked), 4)
            self.assertEqual(len({p["genre"] for p in picked}), 4)
            for item in picked:
                self.assertTrue(
                    niche_rules.is_valid_focused_topic(item["topic"], item["fact_context"]),
                    item["topic"],
                )
                self.assertNotIn(item["topic"], seen)
                seen.add(item["topic"])
        self.assertEqual(len(seen), 20)

    def test_fallback_avoids_recent_and_still_fills_count_when_exhausted(self) -> None:
        first = niche_rules.select_focused_fallback(4, avoid_topics=[], day_offset=0)
        second = niche_rules.select_focused_fallback(
            4, avoid_topics=[item["topic"] for item in first], day_offset=0
        )
        self.assertEqual(len(second), 4)
        self.assertTrue(set(x["topic"] for x in first).isdisjoint(x["topic"] for x in second))

        all_topics = [item["topic"] for item in niche_rules.FOCUSED_PILLAR_POOL]
        exhausted = niche_rules.select_focused_fallback(4, avoid_topics=all_topics, day_offset=0)
        self.assertEqual(len(exhausted), 4)
        self.assertEqual(len({item["topic"] for item in exhausted}), 4)

        full_pool = niche_rules.select_focused_fallback(len(niche_rules.FOCUSED_PILLAR_POOL))
        self.assertEqual(len(full_pool), len(niche_rules.FOCUSED_PILLAR_POOL))
        self.assertEqual(len({item["topic"] for item in full_pool}), len(niche_rules.FOCUSED_PILLAR_POOL))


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


class IgCandidateIsolationTests(unittest.TestCase):
    def test_one_failed_candidate_does_not_abort_second(self) -> None:
        import scripts.ig_original_producer as producer

        def fake_script(topic_obj, niche_key, meta, brain, idx):
            return {
                "hook_caption": "HOOK",
                "caption": "CAPTION",
                "hashtags": ["#AI"],
                "scenes": [
                    {"line": "line one", "visual_query": "tech", "caption": "ONE"},
                    {"line": "line two", "visual_query": "tech", "caption": "TWO"},
                    {"line": "line three", "visual_query": "tech", "caption": "THREE"},
                ],
                "spoken_script": "line one line two line three",
                "provider": "test",
            }

        voice_state = {"failed_once": False}

        def fake_voice(text, out_base, voice, allow_silent):
            if not voice_state["failed_once"]:
                voice_state["failed_once"] = True
                raise RuntimeError("edge-tts unavailable")
            path = out_base.with_suffix(".mp3")
            path.write_bytes(b"a" * 2000)
            return path, "edge-tts:test"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            topics = [
                {"topic": "First candidate topic", "context": "context one", "signal_source": "test"},
                {"topic": "Second candidate topic", "context": "context two", "signal_source": "test"},
            ]
            with (
                patch.object(producer, "ROOT_DIR", root),
                patch.object(producer, "WORK_ASSETS_DIR", root / "_work"),
                patch.object(producer, "EDIT_PLAN_FILE", root / "edit_plan.json"),
                patch.object(producer, "ensure_ig_dirs"),
                patch.object(producer, "load_ig_brain", return_value={"central_strategy_brain": {}}),
                patch.object(producer, "_select_niche", return_value="ai_tech_explained"),
                patch.object(producer, "_recent_used_topics", return_value=set()),
                patch.object(
                    producer,
                    "_niche_meta",
                    return_value={
                        "display_name": "AI Tech",
                        "banner_text": "AI TECH",
                        "accent_rgb": [0, 0, 0],
                    },
                ),
                patch.object(producer, "_gather_trend_signals", return_value=[]),
                patch.object(producer, "_pick_topics", side_effect=[[topics[0]], [topics[1]]]),
                patch.object(producer, "_write_genz_script", side_effect=fake_script),
                patch.object(producer, "_synthesize_scene_voice", side_effect=fake_voice),
                patch.object(producer, "probe_media_duration", return_value=4.0),
                patch.object(
                    producer,
                    "_fetch_scene_visual",
                    return_value={"type": "image", "path": "x.png", "source": "test"},
                ),
            ):
                plan = producer.build_original_edit_plan(
                    niche_arg="ai_tech_explained",
                    max_candidates=2,
                    allow_silent_fallback=False,
                )

        self.assertEqual(len(plan["candidates"]), 1)
        self.assertEqual(plan["candidates"][0]["topic"], "Second candidate topic")
        self.assertEqual(len(plan["candidate_failures"]), 1)
        self.assertEqual(plan["candidate_failures"][0]["candidate"], 1)
        self.assertIn("RuntimeError", plan["candidate_failures"][0]["error"])
        self.assertIn("edge-tts unavailable", plan["candidate_failures"][0]["error"])


if __name__ == "__main__":
    unittest.main()
