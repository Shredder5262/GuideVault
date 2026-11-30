import importlib.util
import pathlib
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = pathlib.Path(__file__).with_name("content_intelligence.py")
spec = importlib.util.spec_from_file_location("guidevault_ci", MODULE_PATH)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


class ContentsRecognitionV23Tests(unittest.TestCase):
    def test_branded_contents_categories(self):
        self.assertEqual(ci.contents_category("Super Strategies"), "Strategy guide")
        self.assertEqual(ci.contents_category("Turbo Tips"), "Strategy guide")
        self.assertEqual(ci.contents_category("Cheats, Tips & Tricks"), "Strategy guide")
        self.assertEqual(ci.contents_category("TurboChip Game Reviews"), "Game review")
        self.assertEqual(ci.contents_category("TG-16 Game Reviews"), "Game review")

    def test_explicit_tg16_parent_supplies_platform(self):
        self.assertEqual(ci.contents_section_platform("TG-16 Game Reviews"), "NEC TurboGrafx-16")
        self.assertIsNone(ci.contents_section_platform("TurboChip Game Reviews"))
        self.assertIsNone(ci.contents_category("Doom Reviews"))
        self.assertEqual(ci.contents_category("Game Directory"), "reference")

    def test_layout_selector_prefers_hierarchy(self):
        page = {
            "page": 2,
            "layout_lines": [
                ["Features", 20, 20, 200, 34],
                ["BioForge", 20, 75, 240, 20],
                ["38", 420, 75, 24, 20],
                ["Reviews", 20, 150, 200, 34],
                ["Myst", 20, 205, 160, 20],
                ["64", 420, 205, 24, 20],
                ["Departments", 20, 280, 220, 34],
            ],
            "cached_vision_lines": [],
        }
        profile = ci.toc_layout_profile(page, "layout_lines")
        self.assertEqual(profile["strategy"], "hierarchical")
        self.assertGreaterEqual(profile["category_count"], 3)

    def test_layout_selector_detects_editorial_graphics(self):
        page = {
            "page": 4,
            "layout_lines": [
                ["Neutopia", 20, 20, 280, 42], ["4", 420, 20, 24, 22],
                ["We look at this new adventure and its hidden secrets.", 20, 72, 380, 18],
                ["Sidearms", 20, 150, 260, 40], ["14", 420, 150, 28, 20],
                ["A fast-paced shooter with plenty of surprises.", 20, 200, 380, 18],
            ],
            "cached_vision_lines": [],
        }
        profile = ci.toc_layout_profile(page, "layout_lines")
        self.assertEqual(profile["strategy"], "editorial_graphic")

    def test_layout_selector_detects_multiple_columns(self):
        page = {
            "page": 3,
            "layout_lines": [
                ["Neutopia", 20, 30, 180, 20], ["4", 420, 30, 20, 20],
                ["Sidearms", 20, 80, 180, 20], ["14", 420, 80, 24, 20],
                ["R-Type", 520, 30, 160, 20], ["22", 920, 30, 24, 20],
                ["Ordyne", 520, 80, 160, 20], ["24", 920, 80, 24, 20],
                ["Vigilante", 520, 130, 180, 20], ["26", 920, 130, 24, 20],
            ],
            "cached_vision_lines": [],
        }
        profile = ci.toc_layout_profile(page, "layout_lines")
        self.assertEqual(profile["strategy"], "multi_column")
        self.assertEqual(profile["columns"], 2)

    def test_description_text_stays_with_its_article(self):
        page = {
            "page": 2,
            "layout_lines": [
                ["Doom", 20, 20, 100, 20],
                ["A journey into the depths of a demonic world.", 20, 50, 380, 14],
                ["Myst", 20, 100, 100, 20],
                ["Explore a strange island full of puzzles.", 20, 130, 360, 14],
            ],
        }
        entries = [
            {"heading": "Doom", "box": [20, 20, 100, 20]},
            {"heading": "Myst", "box": [20, 100, 100, 20]},
        ]
        ci.attach_contents_descriptions(page, entries, "layout_lines")
        self.assertIn("demonic world", entries[0]["description_text"].lower())
        self.assertIn("strange island", entries[1]["description_text"].lower())
        self.assertNotIn("strange island", entries[0]["description_text"].lower())

    def test_printed_contents_extracts_categories_articles_and_blurbs(self):
        page = {
            "page": 2,
            "layout_size": [1000, 1400],
            "text": "Contents\nCopyright 1990",
            "layout_lines": [
                ["Contents", 20, 15, 180, 28],
                ["Super Strategies", 20, 80, 280, 38],
                ["Neutopia", 20, 140, 180, 24], ["4", 420, 140, 22, 24],
                ["Secrets, hidden areas and tips for this TurboGrafx adventure.", 20, 174, 390, 18],
                ["TG-16 Game Reviews", 20, 250, 300, 38],
                ["R-Type", 20, 310, 180, 24], ["22", 420, 310, 22, 24],
                ["Ordyne", 20, 360, 180, 24], ["24", 420, 360, 22, 24],
            ],
            "cached_vision_lines": [],
        }
        records = ci.printed_contents([page], "TurboPlay", 1990, 69)
        headings = {r["heading"] for r in records}
        self.assertTrue({"Neutopia", "R-Type", "Ordyne"}.issubset(headings))
        neutopia = next(r for r in records if r["heading"] == "Neutopia")
        self.assertIn("TurboGrafx adventure", neutopia.get("description_text", ""))
        rtype = next(r for r in records if r["heading"] == "R-Type")
        self.assertEqual(rtype["parent_heading"], "TG-16 Game Reviews")
        self.assertEqual(rtype["section_platform_hint"], "NEC TurboGrafx-16")

    def test_printed_contents_keeps_multi_column_locators_in_their_own_lane(self):
        page = {
            "page": 2, "layout_size": [1000, 1400], "text": "Contents",
            "layout_lines": [
                ["Features", 20, 20, 180, 34],
                ["BioForge", 20, 80, 180, 20], ["38", 420, 80, 24, 20],
                ["Doom", 20, 130, 120, 20], ["50", 420, 130, 24, 20],
                ["Reviews", 520, 20, 180, 34],
                ["Myst", 520, 80, 120, 20], ["64", 920, 80, 24, 20],
                ["SimCity 2000", 520, 130, 180, 20], ["75", 920, 130, 24, 20],
            ],
            "cached_vision_lines": [],
        }
        records = ci.printed_contents([page], "PC Gamer", 1994, 124)
        pages = {r["heading"]: r["printed_start"] for r in records}
        self.assertEqual(pages.get("BioForge"), 38)
        self.assertEqual(pages.get("Doom"), 50)
        self.assertEqual(pages.get("Myst"), 64)
        self.assertEqual(pages.get("SimCity 2000"), 75)

    def test_parent_category_platform_flows_to_article(self):
        page = {
            "page": 2,
            "layout_lines": [
                ["TG-16 Game Reviews", 20, 20, 260, 30],
                ["R-Type", 20, 70, 120, 20],
                ["22", 420, 70, 20, 20],
                ["Super Strategies", 20, 150, 220, 30],
            ],
            "cached_vision_lines": [],
        }
        entries = [{
            "heading": "R-Type", "printed_start": 22, "contents_digital_page": 2,
            "source": "layout_lines", "box": [20, 70, 120, 20],
            "locator_evidence": ["22"], "layout_method": "separate_locator",
            "digital_start": {"digital": 24, "method": "footer_anchor", "support": []},
        }]
        result = ci.contents_hierarchy(entries, [page])
        article = next(r for r in result if r["heading"] == "R-Type")
        self.assertEqual(article["parent_heading"], "TG-16 Game Reviews")
        self.assertEqual(article["section_platform_hint"], "NEC TurboGrafx-16")

    def test_single_platform_category_still_groups_its_articles(self):
        page = {"page": 2, "layout_lines": [["TG-16 Game Reviews", 20, 20, 260, 30]], "cached_vision_lines": []}
        entries = [{
            "heading": "R-Type", "printed_start": 22, "contents_digital_page": 2,
            "source": "layout_lines", "box": [20, 70, 120, 20],
            "locator_evidence": ["22"], "layout_method": "separate_locator",
            "digital_start": {"digital": 24, "method": "footer_anchor", "support": []},
        }]
        article = next(r for r in ci.contents_hierarchy(entries, [page]) if r["heading"] == "R-Type")
        self.assertEqual(article["parent_heading"], "TG-16 Game Reviews")
        self.assertEqual(article["section_platform_hint"], "NEC TurboGrafx-16")

    def test_editorial_contents_heading_is_preserved_as_a_section(self):
        page = {"page": 2, "layout_lines": [["Welcome to the Future", 20, 20, 260, 30]], "cached_vision_lines": []}
        entry = {"heading": "BioForge", "printed_start": 38, "contents_digital_page": 2, "source": "layout_lines", "box": [20, 80, 160, 20], "locator_evidence": ["38"], "layout_method": "separate_locator", "digital_start": {"digital": 40, "method": "footer_anchor", "support": []}}
        records = ci.contents_hierarchy([entry], [page])
        editorial = next(r for r in records if r["heading"] == "Welcome to the Future")
        self.assertEqual(editorial["section_role"], "category")
        self.assertEqual(editorial["coverage_role"], "editorial")

    def test_game_directory_children_are_reference_only(self):
        page = {"page": 2, "layout_lines": [["Game Directory", 20, 20, 220, 30]], "cached_vision_lines": []}
        entries = [{
            "heading": "Adventure Island", "printed_start": 65, "contents_digital_page": 2,
            "source": "layout_lines", "box": [20, 70, 180, 20],
            "locator_evidence": ["65"], "layout_method": "separate_locator",
            "digital_start": {"digital": 66, "method": "footer_anchor", "support": []},
        }]
        article = next(r for r in ci.contents_hierarchy(entries, [page]) if r["heading"] == "Adventure Island")
        self.assertEqual(article["section_role"], "reference")
        self.assertEqual(article["coverage_role"], "reference")

    def test_eswat_abbreviation_resolves_as_manual_subtitle_candidate(self):
        row = {"id": "genesis-eswat", "title": "ESWAT: City Under Siege", "platform": "Sega Genesis", "releaseYear": 1990}
        info = ci.game_info(row)
        subtitle = {("eswat", "sega genesis"): {"genesis-eswat": info}}
        title, platform, candidates = ci.contents_game_candidates(
            "E-SWAT (Genesis)", {}, {}, subtitle, 1991
        )
        self.assertEqual(title, "E-SWAT")
        self.assertEqual(platform, "Sega Genesis")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["id"], "genesis-eswat")
        self.assertTrue(candidates[0]["article_subtitle_candidate"])
        self.assertEqual(ci.choose_contents_game(candidates, [], platform, True), candidates[0])

    def test_unique_unqualified_catalog_match_moves_to_game_matches_for_review(self):
        candidate = {"id": "myst-pc", "title": "Myst", "platform": "PC"}
        self.assertEqual(ci.choose_contents_game([candidate], [], None), candidate)
        self.assertIsNone(ci.choose_contents_game([dict(candidate, article_subtitle_candidate=True)], [], None, True))
        self.assertIsNone(ci.choose_contents_game([candidate, dict(candidate, id="myst-saturn", platform="Sega Saturn")], [], None))
        self.assertIsNone(ci.choose_contents_game([candidate], [], "Sega Genesis", False, True))

    def test_full_hyphenated_subtitle_matches_exact_canonical_title(self):
        row = {"id": "genesis-eswat", "title": "ESWAT: City Under Siege", "platform": "Sega Genesis", "releaseYear": 1990}
        info = ci.game_info(row)
        keys = ci.contents_title_keys("E-Swat: City Under Siege")
        self.assertIn("eswat city under siege", keys)
        title, platform, candidates = ci.contents_game_candidates(
            "E-SWAT: City Under Siege (Genesis)",
            {"eswat city under siege": [info]}, {}, {}, 1991
        )
        self.assertEqual(len(candidates), 1)
        self.assertFalse(candidates[0].get("article_subtitle_candidate", False))

    def test_tmnt_nes_and_game_boy_titles_remain_distinct(self):
        nes = {"id": "tmnt-nes", "title": "Teenage Mutant Ninja Turtles", "platform": "Nintendo Entertainment System"}
        game_boy = {"id": "tmnt-gb", "title": "Teenage Mutant Ninja Turtles: Fall of the Foot Clan", "platform": "Nintendo Game Boy"}
        exact = {
            "teenage mutant ninja turtles": [nes],
            "teenage mutant ninja turtles fall of the foot clan": [game_boy],
        }
        a = ci.contents_game_candidates("Teenage Mutant Ninja Turtles (NES)", exact, {}, {}, 1990)
        b = ci.contents_game_candidates("Teenage Mutant Ninja Turtles: Fall of the Foot Clan (Game Boy)", exact, {}, {}, 1990)
        self.assertEqual([g["id"] for g in a[2]], ["tmnt-nes"])
        self.assertEqual([g["id"] for g in b[2]], ["tmnt-gb"])
        self.assertNotEqual(a[2][0]["id"], b[2][0]["id"])

    def test_multi_game_feature_heading_extracts_each_catalog_title(self):
        catalog = [
            {"id": "aces", "title": "Aces of the Deep", "platform": "PC"},
            {"id": "ssn21", "title": "SSN-21 Seawolf", "platform": "PC"},
            {"id": "subwar", "title": "Subwar 2050", "platform": "PC"},
        ]
        trie = ci.build_contents_mention_trie(catalog, time.monotonic() + 2)
        heading = "Test Dive! — Aces of the Deep, SSN-21 Seawolf and Subwar 2050"
        hits = list(ci.find_matches(heading, trie, time.monotonic() + 2))
        self.assertEqual({h["printed_title"] for h in hits}, {"Aces of the Deep", "SSN-21 Seawolf", "Subwar 2050"})

    def test_description_mentions_extract_individual_catalog_games(self):
        catalog = [
            {"id": "r-type", "title": "R-Type", "platform": "NEC TurboGrafx-16"},
            {"id": "ordyne", "title": "Ordyne", "platform": "NEC TurboGrafx-16"},
            {"id": "doom", "title": "Doom", "platform": "PC"},
        ]
        trie = ci.build_contents_mention_trie(catalog, time.monotonic() + 2)
        hits = list(ci.find_matches("Reviews include R-Type, Ordyne, and Doom.", trie, time.monotonic() + 2))
        self.assertEqual({h["printed_title"] for h in hits}, {"R-Type", "Ordyne", "Doom"})


class WorkflowSafetyV23Tests(unittest.TestCase):
    def test_rejection_is_inline_and_has_no_confirmation(self):
        app = (ROOT / "src/Guidevault.Web/wwwroot/app.js").read_text(encoding="utf-8")
        body = app.split("async function rejectMatch", 1)[1].split("function rejectButton", 1)[0]
        self.assertNotIn("window.confirm", body)
        self.assertNotIn("render()", body)
        self.assertIn("removeRejectedMatchInline(game.id)", body)
        self.assertIn("[data-ci-candidate-id]", app)
        self.assertIn("line.dataset.ciCandidateId=String(c.id||'')", app)
        self.assertIn("danger gv-ci-reject", app)
        self.assertIn("data-ci-engine", app)
        self.assertIn("report?.engine_revision", app)
        self.assertIn("!c.article_subtitle_candidate", app)

    def test_analysis_budget_is_bounded_and_adaptive(self):
        py = MODULE_PATH.read_text(encoding="utf-8")
        cs = (ROOT / "src/Guidevault.Web/GuidevaultContentIntelligence.cs").read_text(encoding="utf-8")
        index = (ROOT / "src/Guidevault.Web/GuidevaultDocumentIndex.cs").read_text(encoding="utf-8")
        self.assertIn("Budget must be 1–360 seconds", py)
        self.assertIn("Math.Clamp(90+2*totalPages,120,360)", cs)
        self.assertIn("2.0*todo.Length+m.TotalPages", index)


if __name__ == "__main__":
    unittest.main()
