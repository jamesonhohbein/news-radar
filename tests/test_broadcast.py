"""News broadcast, specs/001-broadcast.md NB-1 to NB-7. NB-8 to NB-11 are
live checks recorded in the spec's Execution notes."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from newsradar.broadcast import build, card, check, fetch, pick, segment
from tests.dbcase import DBCase

FIX = Path(__file__).resolve().parent / "fixtures"


class NB1Pick(DBCase):
    def setUp(self):
        super().setUp()
        self.conn.execute("TRUNCATE story, broadcast_story")
        self.conn.commit()

    def _story(self, n, url, title, outlets):
        eid = self.conn.execute("""INSERT INTO event (source_id, external_id, added_at, country, geom, num_mentions, num_sources, num_articles, url)
                                   VALUES (1, %s, now() - interval '1 hour', 'UK', ST_SetSRID(ST_MakePoint(0,0),4326), 1, 1, 1, %s)
                                   RETURNING id""", (str(n), url)).fetchone()[0]
        self.conn.execute("INSERT INTO story (url, title, site, status) VALUES (%s, %s, 'x.com', 'ok')", (url, title))
        self._mentions(eid, 0, outlets)
        self.conn.commit()
        return eid

    def _mentions(self, eid, start, stop):
        for o in range(start, stop):
            self.conn.execute("INSERT INTO mention VALUES (%s, now() - interval '20 minutes', %s)", (eid, f"o{o}"))

    def _aired(self, skey, outlets, hours_ago):
        self.conn.execute("""INSERT INTO broadcast_story (bulletin_at, skey, outlets, segment)
                             VALUES (now() - make_interval(hours => %s), %s, %s, '/x.mp4')""", (hours_ago, skey, outlets))
        self.conn.commit()

    def test_skip_recent_readmit_when_doubled(self):
        a = self._story(1, "https://x.com/a", "Alpha happens", 10)
        self._story(2, "https://x.com/b", "Bravo happens", 8)
        self._story(3, "https://x.com/c", "Charlie happens", 5)
        self._aired("alpha happens", 10, 2)          # aired 2 h ago at 10 outlets
        self._aired("charlie happens", 5, 7)         # aired 7 h ago: outside 6 h
        got = [c["skey"] for c in pick.pick(self.conn)]
        self.assertEqual(got, ["bravo happens", "charlie happens"])
        self._mentions(a, 10, 19)                    # 19 outlets: not yet doubled
        self.conn.commit()
        self.assertNotIn("alpha happens", [c["skey"] for c in pick.pick(self.conn)])
        self._mentions(a, 19, 20)                    # 20 = 2 x 10: doubled
        self.conn.commit()
        self.assertEqual(pick.pick(self.conn)[0]["skey"], "alpha happens")

    def test_dropped_rows_do_not_count_as_aired(self):
        self._story(1, "https://x.com/a", "Alpha happens", 10)
        self.conn.execute("""INSERT INTO broadcast_story (bulletin_at, skey, outlets) VALUES (now(), 'alpha happens', 10)""")
        self.conn.commit()
        self.assertEqual([c["skey"] for c in pick.pick(self.conn)], ["alpha happens"])

    def test_source_urls_distinct_sites_first(self):
        for i, url in enumerate(["https://a.com/1", "https://a.com/2", "https://b.com/1", "https://c.com/1"]):
            eid = self.conn.execute("""INSERT INTO event (source_id, external_id, added_at, country, geom, num_mentions, num_sources, num_articles, url)
                                       VALUES (1, %s, now(), 'UK', ST_SetSRID(ST_MakePoint(0,0),4326), 1, 1, 1, %s) RETURNING id""",
                                    (f"s{i}", url)).fetchone()[0]
            self.conn.execute("INSERT INTO story (url, title, site, status) VALUES (%s, 'Same story', 'x', 'ok')", (url,))
            self._mentions(eid, 0, 5 - i)
        self.conn.commit()
        urls = pick.source_urls(self.conn, "same story")
        self.assertEqual(urls, ["https://a.com/1", "https://b.com/1", "https://c.com/1"])


class NB2Fetch(unittest.TestCase):
    def test_extracts_body_from_fixture(self):
        page = (FIX / "article.html").read_text()
        got = fetch.fetch_sources(["https://example.com/bridge"], fetcher=lambda u: page)
        self.assertEqual(len(got), 1)
        text = got[0]["text"]
        self.assertIn("1,200 metres of steel cable", text)
        self.assertIn("Lena Okafor", text)
        self.assertNotIn("Unrelated story one", text)
        self.assertNotIn("We use cookies", text)
        self.assertEqual(got[0]["site"], "example.com")

    def test_all_sources_fail_means_skip(self):
        def boom(url):
            raise OSError("timed out")
        self.assertEqual(fetch.fetch_sources(["https://a.com/1", "https://b.com/2"], fetcher=boom), [])
        self.assertEqual(fetch.fetch_sources(["https://a.com/1"], fetcher=lambda u: "<html><body>Subscribe</body></html>"), [])


ARTICLE = [{"site": "example.com", "text": (
    "Engineers replaced 1,200 metres of cable over eleven weeks. Mayor Lena Okafor thanked residents. "
    "About 40,000 vehicles crossed daily. The work cost 14.5 million dollars and finished two days early.")}]


class NB3Numbers(unittest.TestCase):
    def test_absent_number_dropped(self):
        kept, dropped = check.check([{"text": "Engineers replaced 1,500 metres of cable.", "src": 0}], ARTICLE)
        self.assertEqual(kept, [])
        self.assertIn("1500", dropped[0]["reason"])

    def test_comma_and_plain_forms_match(self):
        kept, _ = check.check([{"text": "Engineers replaced 1200 metres of cable.", "src": 0},
                               {"text": "Roughly 40000 vehicles a day used it.", "src": 0},
                               {"text": "It took 11 weeks and finished 2 days early.", "src": 0},
                               {"text": "It cost 14.5 million dollars.", "src": 0}], ARTICLE)
        self.assertEqual(len(kept), 4)

    def test_number_words_normalised(self):
        kept, dropped = check.check([{"text": "The repairs lasted eleven weeks.", "src": 0},
                                     {"text": "The repairs lasted nine weeks.", "src": 0}], ARTICLE)
        self.assertEqual(len(kept), 1)
        self.assertIn("9", dropped[0]["reason"])


class NB4Names(unittest.TestCase):
    def test_absent_person_dropped_present_kept(self):
        kept, dropped = check.check([{"text": "The city thanked residents, said Mayor Lena Okafor.", "src": 0},
                                     {"text": "The city thanked residents, said Governor John Smith.", "src": 0}], ARTICLE)
        self.assertEqual([k["text"] for k in kept], ["The city thanked residents, said Mayor Lena Okafor."])
        self.assertIn("Governor John Smith", dropped[0]["reason"])

    def test_sentence_initial_word_ignored_unless_run(self):
        self.assertEqual(check.names("Engineers replaced cable."), [])
        self.assertEqual(check.names("Lena Okafor thanked residents."), ["Lena Okafor"])
        self.assertEqual(check.names("Okafor's office said so."), [])

    def test_bad_citation_dropped(self):
        _, dropped = check.check([{"text": "Engineers replaced cable.", "src": 3}], ARTICLE)
        self.assertEqual(dropped[0]["reason"], "cites no supplied source")


class NB5StoryDrop(DBCase):
    def test_under_two_survivors_dropped_with_reasons(self):
        self.conn.execute("TRUNCATE broadcast_story")
        verdict = check.judge_story([{"text": "Engineers replaced 1,200 metres of cable.", "src": 0},
                                     {"text": "Engineers replaced 900 metres of cable.", "src": 0},
                                     {"text": "President Jane Doe opened it.", "src": 0}], ARTICLE)
        self.assertEqual(verdict["status"], "dropped")
        self.assertEqual(len(verdict["script"]), 1)
        reasons = [d["reason"] for d in verdict["dropped"]]
        self.assertEqual(len(reasons), 3)
        self.assertTrue(reasons[-1].startswith("story dropped"))
        # Recorded as a row with no segment, which pick does not count as aired.
        build._record(self.conn, datetime.now(timezone.utc), {"skey": "k", "outlets": 3},
                      script=verdict["script"], dropped=verdict["dropped"])
        row = self.one("SELECT segment, jsonb_array_length(dropped), dropped->2->>'reason' FROM broadcast_story")
        self.assertIsNone(row[0])
        self.assertEqual(row[1], 3)
        self.assertTrue(row[2].startswith("story dropped"))

    def test_two_survivors_kept(self):
        verdict = check.judge_story([{"text": "Engineers replaced 1,200 metres of cable.", "src": 0},
                                     {"text": "Mayor Lena Okafor thanked residents.", "src": 0}], ARTICLE)
        self.assertEqual(verdict["status"], "kept")


class NB6Card(unittest.TestCase):
    def test_1080p_and_long_headline_fits_three_lines(self):
        headline = ("Officials in several neighbouring provinces confirm sweeping new restrictions on "
                    "river traffic after record flooding damaged bridges, ports and rail links across the region")
        headline = (headline + " and beyond, officials in the capital said on Tuesday")[:200]
        self.assertEqual(len(headline), 200)
        with tempfile.TemporaryDirectory() as d:
            p = card.render(Path(d) / "c.png", headline, country="Germany", outlets=["dw.com", "bbc.co.uk"],
                            built="10:15 PM PST, Dec 8", n_sources=2)
            img = Image.open(p)
            self.assertEqual(img.size, (1920, 1080))
        draw = ImageDraw.Draw(Image.new("RGB", (1920, 1080)))
        font, lines, line_h = card.fit_headline(draw, headline)
        self.assertLessEqual(len(lines), 3)
        self.assertEqual(" ".join(lines), headline)   # nothing cut
        for line in lines:
            self.assertLessEqual(draw.textlength(line, font=font), 1920 - 2 * card.MARGIN)
        self.assertLessEqual(card.HEADLINE_TOP + line_h * len(lines), card.HEADLINE_BOTTOM)


class NB7Segment(unittest.TestCase):
    def test_duration_is_voice_plus_two_seconds(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            wav = d / "v.wav"
            t = np.arange(int(24000 * 7.3)) / 24000
            sf.write(str(wav), (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24000)
            c = card.render(d / "c.png", "Test headline", outlets=["a.com"], built="now", n_sources=1)
            out = segment.make(c, wav, d / "s.mp4")
            self.assertAlmostEqual(segment.duration(out), 7.3 + 2.0, delta=0.2)


if __name__ == "__main__":
    unittest.main()
