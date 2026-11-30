import importlib.util
import pathlib
import time
import unittest

MODULE_PATH = pathlib.Path(__file__).with_name("content_intelligence.py")
spec = importlib.util.spec_from_file_location("guidevault_ci_v25", MODULE_PATH)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


class PriorityCoverageV25Tests(unittest.TestCase):
    def test_toc_recognizes_walkthrough_code_and_feature_sections(self):
        self.assertEqual(ci.contents_category("Walkthroughs"), "Walkthrough")
        self.assertEqual(ci.contents_category("Game Genie Codes"), "Strategy guide")
        self.assertEqual(ci.contents_category("Cheat Codes & Passwords"), "Strategy guide")
        self.assertEqual(ci.contents_category("Level Maps"), "Strategy guide")
        self.assertEqual(ci.contents_category("Cover Story"), "Game feature / article")

    def test_walkthrough_category_flows_to_toc_game_entry(self):
        page = {
            "page": 2,
            "layout_lines": [
                ["Walkthroughs", 20, 20, 220, 32],
                ["Doom", 20, 80, 120, 20],
                ["44", 420, 80, 24, 20],
            ],
            "cached_vision_lines": [],
        }
        entries = [{
            "heading": "Doom", "printed_start": 44, "contents_digital_page": 2,
            "source": "layout_lines", "box": [20, 80, 120, 20],
            "locator_evidence": ["44"], "layout_method": "separate_locator",
            "digital_start": {"digital": 45, "method": "footer_anchor", "support": []},
        }]
        article = next(r for r in ci.contents_hierarchy(entries, [page]) if r["heading"] == "Doom")
        self.assertEqual(article["coverage_role"], "Walkthrough")

    def test_code_and_walkthrough_language_is_classified(self):
        self.assertEqual(
            ci.classify_instruction_text("Enter the Game Genie code at the title screen for unlimited lives."),
            "Cheats & Secrets",
        )
        self.assertEqual(
            ci.classify_instruction_text("Passwords: type the passcode at the title screen to unlock the hidden level."),
            "Passwords",
        )
        self.assertEqual(
            ci.classify_instruction_text("Follow this step-by-step walkthrough through every level and defeat each boss."),
            "Walkthrough",
        )

    def test_region_leads_find_codes_walkthroughs_and_major_features(self):
        page = {
            "page": 5,
            "text": "",
            "layout_size": [1000, 1400],
            "layout_lines": [
                ["Contra", 40, 100, 220, 40],
                ["Game Genie code: enter at the title screen for 30 lives.", 40, 155, 620, 20],
                ["Doom", 40, 300, 220, 40],
                ["Complete walkthrough: follow each level, find the keys,", 40, 355, 650, 20],
                ["and defeat the bosses to reach the final area.", 40, 385, 600, 20],
                ["BioForge", 40, 550, 220, 40],
                ["BioForge arrived at a moment when science-fiction adventures", 40, 605, 650, 20],
                ["were changing. Its atmosphere, setting, and cast gave the", 40, 635, 650, 20],
                ["magazine a long-form story. The editorial examines the", 40, 665, 650, 20],
                ["production history, design decisions, and world behind this", 40, 695, 650, 20],
                ["unusual release, including the expectations surrounding launch.", 40, 725, 680, 20],
            ],
            "cached_vision_lines": [],
        }
        candidates = [
            {"page": 5, "title_key": "contra", "catalog_candidates": [{"id": "contra-nes", "title": "Contra", "platform": "Nintendo Entertainment System", "chronology": "compatible"}]},
            {"page": 5, "title_key": "doom", "catalog_candidates": [{"id": "doom-pc", "title": "Doom", "platform": "PC", "chronology": "compatible"}]},
            {"page": 5, "title_key": "bioforge", "catalog_candidates": [{"id": "bioforge-pc", "title": "BioForge", "platform": "PC", "chronology": "compatible"}]},
        ]
        records, _, _ = ci.region_leads(
            [page], candidates, {5: {"kind": "unclassified", "signals": []}}, 1994
        )
        by_title = {r["printed_title"]: r["content_kind"] for r in records}
        self.assertEqual(by_title.get("Contra"), "Cheats & Secrets")
        self.assertEqual(by_title.get("Doom"), "Walkthrough")
        self.assertEqual(by_title.get("BioForge"), "Game feature / article")

    def test_region_lead_does_not_promote_a_body_text_mention(self):
        page = {
            "page": 6, "text": "", "layout_size": [1000, 1400],
            "layout_lines": [
                ["Doom is mentioned in this paragraph about other games.", 40, 100, 700, 22],
                ["The article continues with unrelated editorial discussion.", 40, 135, 700, 22],
            ],
            "cached_vision_lines": [],
        }
        candidates = [{
            "page": 6, "title_key": "doom",
            "catalog_candidates": [{"id": "doom-pc", "title": "Doom", "platform": "PC", "chronology": "compatible"}],
        }]
        records, _, _ = ci.region_leads(
            [page], candidates, {6: {"kind": "unclassified", "signals": []}}, 1994
        )
        self.assertEqual(records, [])

    def test_ambiguous_ports_remain_unselected_without_platform_evidence(self):
        page = {
            "page": 7, "text": "", "layout_size": [1000, 1400],
            "layout_lines": [
                ["Tetris", 40, 100, 220, 40],
                ["The following guide explains how to complete each level and", 40, 155, 650, 20],
                ["use the best strategy to clear the board.", 40, 185, 500, 20],
            ],
            "cached_vision_lines": [],
        }
        candidates = [{
            "page": 7, "title_key": "tetris",
            "catalog_candidates": [
                {"id": "tetris-nes", "title": "Tetris", "platform": "Nintendo Entertainment System", "chronology": "compatible"},
                {"id": "tetris-gb", "title": "Tetris", "platform": "Nintendo Game Boy", "chronology": "compatible"},
            ],
        }]
        records, _, _ = ci.region_leads(
            [page], candidates, {7: {"kind": "unclassified", "signals": []}}, 1990
        )
        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0]["selected"])
        self.assertEqual(len(records[0]["catalog_candidates"]), 2)

    def test_direct_code_context_promotes_a_non_heading_match_to_review(self):
        hit = {
            "page": 8,
            "title_key": "doom",
            "catalog_candidates": [{"id": "doom-pc", "title": "Doom", "platform": "PC"}],
            "flags": [],
            "evidence": [{
                "page": 8, "source": "ocr", "printed_title": "Doom",
                "quote": "The following Game Genie codes for Doom can be entered at the title screen to unlock unlimited lives.",
            }],
        }
        pages = [{
            "page": 8, "text": hit["evidence"][0]["quote"],
            "layout_lines": [], "cached_vision_lines": [],
        }]
        ranked, _, _ = ci.refine([hit], pages, time.monotonic() + 5)
        self.assertEqual(ranked[0]["review_tier"], "priority_review")
        self.assertEqual(ranked[0]["direct_context_evidence"][0]["kind_hint"], "Cheats & Secrets")


if __name__ == "__main__":
    unittest.main()
