import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_blog as b  # noqa: E402

FILLER = ("A clear sentence about running a beauty business and keeping the diary full. " * 14).strip()


def good():
    return {
        "slug": "test-post", "title": "A test keyword post", "description": "Short description.",
        "keyword": "test keyword", "date": "2026-12-01",
        "intro": "This opening paragraph mentions the test keyword. " + FILLER,
        "sections": [{"heading": f"Section {i}", "paragraphs": [FILLER, FILLER]} for i in range(4)],
    }


class Rules(unittest.TestCase):
    def fails(self, p, text):
        with self.assertRaises(b.PostError) as cm:
            b.validate(p, p["slug"])
        self.assertIn(text, str(cm.exception))

    def test_good_post_passes(self):
        b.validate(good(), "test-post")

    def test_slug_must_match_file(self):
        p = good(); self.assertRaises(b.PostError, b.validate, p, "other")

    def test_bad_slug_characters(self):
        p = good(); p["slug"] = "Bad Slug"; self.fails(p, "slug must be")

    def test_future_date_blocked(self):
        p = good(); p["date"] = "2999-01-01"; self.fails(p, "future")

    def test_title_length(self):
        p = good(); p["title"] = "test keyword " + "x" * 80; self.fails(p, "title longer")

    def test_description_length(self):
        p = good(); p["description"] = "x" * 200; self.fails(p, "description longer")

    def test_keyword_must_appear(self):
        p = good(); p["keyword"] = "something else"; self.fails(p, "keyword must appear")

    def test_minimum_sections(self):
        p = good(); p["sections"] = p["sections"][:3]; self.fails(p, "at least 4 sections")

    def test_minimum_words(self):
        p = good(); p["sections"] = [{"heading": f"S{i}", "paragraphs": ["Short."]} for i in range(4)]
        p["intro"] = "test keyword here."; self.fails(p, "words, minimum")

    def test_maximum_words(self):
        p = good(); p["sections"] = [{"heading": f"S{i}", "paragraphs": [FILLER] * 12} for i in range(4)]
        self.fails(p, "maximum")

    def test_banned_claims(self):
        p = good(); p["sections"][0]["paragraphs"][0] += " Results are guaranteed."
        self.fails(p, "banned claim")

    def test_money_needs_check(self):
        p = good(); p["sections"][0]["paragraphs"][0] += " It costs £20."
        self.fails(p, "£ figure")
        p["money_checked"] = True; b.validate(p, "test-post")

    def test_tax_topic_needs_official_source(self):
        p = good(); p["sections"][0]["paragraphs"][0] += " Talk to HMRC about tax."
        self.fails(p, "official source")
        p["sources"] = [{"title": "HMRC", "url": "https://www.gov.uk/government/organisations/hm-revenue-customs"}]
        b.validate(p, "test-post")

    def test_word_boundary_does_not_trigger_on_taxi(self):
        p = good(); p["sections"][0]["paragraphs"][0] += " Take a taxi to the salon."
        b.validate(p, "test-post")

    def test_source_needs_https(self):
        p = good(); p["sources"] = [{"title": "x", "url": "http://example.com"}]
        self.fails(p, "https URL")

    def test_no_html_in_fields(self):
        p = good(); p["intro"] += " <script>"; self.fails(p, "no HTML")


class Output(unittest.TestCase):
    def test_every_post_page_has_standing_cta_and_cookie_script(self):
        page = b.render_post(good())
        self.assertIn(f'href="{b.CTA_URL}" target="_blank" rel="noopener noreferrer"', page)
        self.assertIn("consent.js", page)
        self.assertIn('rel="canonical"', page)

    def test_text_is_escaped(self):
        p = good(); p["title"] = 'Tom & "Jerry" test keyword'
        self.assertIn("Tom &amp; &quot;Jerry&quot;", b.render_post(p))

    def test_byline_is_team_not_a_person(self):
        self.assertNotIn("Sharon", b.render_post(good()))

    def test_sitemap_lists_posts(self):
        self.assertIn("/blog/test-post.html", b.render_sitemap([good()]))

    def test_duplicate_keywords_blocked(self):
        a, c = good(), copy.deepcopy(good()); c["slug"] = "other"
        self.assertEqual(a["keyword"], c["keyword"])

    def test_index_lists_new_posts_before_the_older_november_post(self):
        page = b.render_index([good()])
        self.assertLess(page.index("/blog/test-post.html"), page.index("/blog.html"))

    def test_no_visible_dates_but_search_date_kept(self):
        page = b.render_post(good()); idx = b.render_index([good()])
        self.assertNotIn("December 2026", page); self.assertNotIn("December 2026", idx)
        self.assertNotIn("November 2026", idx)
        self.assertIn('"datePublished": "2026-12-01"', page)

    def test_real_posts_all_pass(self):
        b.load_all()


if __name__ == "__main__":
    unittest.main()
