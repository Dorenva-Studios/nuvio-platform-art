import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cover_feed


POSTER = "https://image.tmdb.org/t/p/w500/poster.jpg"
POSTER_2 = "https://image.tmdb.org/t/p/w500/poster-2.jpg"


def editorial_row(source_id, title, media_type="movie", poster=POSTER, **extra):
    row = {
        "rank": 1,
        "slot": "robin",
        "source_id": source_id,
        "title": title,
        "release_date": "1999-03-31",
        "precision": "day",
        "media_type": media_type,
        "poster_url": poster,
    }
    row.update(extra)
    return row


def editorial_cover(name, status="replace", selected=None, **extra):
    entry = {
        "cover": name,
        "folder_id": "folder-" + name,
        "label": name,
        "as_of": "2026-12-12",
        "status": status,
        "selected": selected or [],
    }
    entry.update(extra)
    return entry


def editorial_report(covers):
    return {
        "schema": "nuvio-editorial-live-refresh/selection-v1",
        "as_of": "2026-12-12",
        "covers": covers,
    }


def ranking_row(identifier, name, release, poster=POSTER, **extra):
    row = {
        "position": 0,
        "id": identifier,
        "name": name,
        "type": "movie",
        "release": release,
        "release_precision": "year",
        "release_year": int(str(release)[:4]),
        "release_source": "source",
        "verified_release": True,
        "type_source": "catalog",
        "tmdb_id": None,
        "poster": poster,
    }
    row.update(extra)
    return row


def ranking_cover(rows):
    return {
        "folder_id": "folder",
        "label": "label",
        "catalog": {"kind": "local_verified_catalog", "catalog_id": "rt-top-250"},
        "selection_stats": {},
        "posters": rows,
        "size": [1400, 788],
        "output": "new-popular/cover.jpg",
        "sha256": "0" * 64,
    }


def ranking_report(covers, passed=True):
    return {
        "version": 2,
        "as_of": "2026-12-12",
        "language": "en",
        "passed": passed,
        "covers": covers,
    }


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def read_metas(path):
    return json.loads(path.read_text())["metas"]


class EditorialFeedTests(unittest.TestCase):
    def test_splits_movie_and_series_and_ignores_other_covers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = editorial_report({
                "trending-now": editorial_cover("trending-now", selected=[
                    editorial_row("movie:603", "The Matrix", poster=POSTER),
                    editorial_row("movie:603", "The Matrix duplicate", poster=POSTER_2),
                    editorial_row("tv:1399", "Game of Thrones", media_type="tv", poster=POSTER_2),
                ]),
                "top-rated": editorial_cover("top-rated", selected=[
                    editorial_row("tt0133093", "The Matrix", poster=POSTER),
                    editorial_row("tv:1399", "Game of Thrones", media_type="tv", poster=POSTER_2),
                ]),
                "top-picks": editorial_cover("top-picks", selected=[
                    editorial_row("movie:999", "Not Exported", poster=POSTER),
                ]),
                "movie-series": editorial_cover("movie-series", selected=[
                    editorial_row("collection:1", "Also Not Exported", poster=POSTER),
                ]),
            })
            selection = root / "selection.json"
            write_json(selection, report)

            summary = cover_feed.run("editorial", selection, root=root)

            movie_trending = read_metas(root / "verified-catalogs/catalog/movie/cover-trending.json")
            series_trending = read_metas(root / "verified-catalogs/catalog/series/cover-trending.json")
            movie_imdb = read_metas(root / "verified-catalogs/catalog/movie/cover-imdb.json")
            series_imdb = read_metas(root / "verified-catalogs/catalog/series/cover-imdb.json")

            self.assertEqual([row["id"] for row in movie_trending], ["tmdb:603"])
            self.assertEqual([row["name"] for row in movie_trending], ["The Matrix"])
            self.assertEqual([row["id"] for row in series_trending], ["tmdb:1399"])
            self.assertEqual([row["id"] for row in movie_imdb], ["tt0133093"])
            self.assertEqual([row["id"] for row in series_imdb], ["tmdb:1399"])
            self.assertFalse((root / "verified-catalogs/catalog/movie/cover-top-picks.json").exists())
            exported = "\n".join(
                path.read_text()
                for path in (root / "verified-catalogs/catalog").rglob("*.json")
            )
            self.assertNotIn("Not Exported", exported)
            self.assertNotIn("Also Not Exported", exported)
            for path in [
                root / "verified-catalogs/catalog/movie/cover-trending.json",
                root / "verified-catalogs/catalog/movie/cover-imdb.json",
            ]:
                for meta in read_metas(path):
                    self.assertEqual(sorted(meta), ["id", "name", "poster", "releaseInfo", "type"])
            self.assertEqual(len(summary["written"]), 4)

    def test_uses_imdb_id_when_available_in_extra(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = editorial_report({
                "trending-now": editorial_cover("trending-now", selected=[
                    editorial_row("movie:603", "The Matrix", extra={"imdb_id": "tt0133093"}),
                ]),
            })
            selection = root / "selection.json"
            write_json(selection, report)

            cover_feed.run("editorial", selection, root=root)

            metas = read_metas(root / "verified-catalogs/catalog/movie/cover-trending.json")
            self.assertEqual(metas[0]["id"], "tt0133093")

    def test_keep_existing_preserves_previous_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "verified-catalogs/catalog/movie/cover-trending.json"
            write_json(old, {"metas": [{
                "id": "tt0000001", "type": "movie", "name": "Old",
                "poster": POSTER, "releaseInfo": "1990",
            }]})
            selection = root / "selection.json"
            write_json(selection, editorial_report({
                "trending-now": editorial_cover("trending-now", status="keep_existing"),
                "top-rated": editorial_cover("top-rated", selected=[
                    editorial_row("tt0133093", "The Matrix"),
                ]),
            }))

            summary = cover_feed.run("editorial", selection, root=root)

            self.assertEqual(read_metas(old)[0]["name"], "Old")
            self.assertFalse(
                (root / "verified-catalogs/catalog/series/cover-trending.json").exists()
            )
            self.assertTrue(
                (root / "verified-catalogs/catalog/movie/cover-imdb.json").exists()
            )
            self.assertIn("trending-now", [row["cover"] for row in summary["skipped"]])

    def test_only_selected_rows_are_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, editorial_report({
                "trending-now": editorial_cover("trending-now", selected=[
                    editorial_row("movie:1", "Selected"),
                ], skipped=[{"title": "Skipped Title", "reason": "download"}]),
            }))

            cover_feed.run("editorial", selection, root=root)

            text = (root / "verified-catalogs/catalog/movie/cover-trending.json").read_text()
            self.assertIn("Selected", text)
            self.assertNotIn("Skipped Title", text)

    def test_compacted_output_has_no_trailing_newline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, editorial_report({
                "trending-now": editorial_cover("trending-now", selected=[
                    editorial_row("movie:1", "Selected"),
                ]),
            }))

            cover_feed.run("editorial", selection, root=root)

            raw = (root / "verified-catalogs/catalog/movie/cover-trending.json").read_bytes()
            self.assertFalse(raw.endswith(b"\n"))
            self.assertNotIn(b": ", raw)
            self.assertNotIn(b", ", raw)


class RankingFeedTests(unittest.TestCase):
    def test_writes_movie_only_rt_and_metacritic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995", poster=POSTER),
                    ranking_row("tt0114709", "Toy Story duplicate", "1995", poster=POSTER_2),
                ]),
                "metacritic": ranking_cover([
                    ranking_row("tt0071562", "The Godfather Part II", "1974-12-18",
                                poster="https://m.media-amazon.com/images/M/poster.jpg"),
                ]),
            }))

            summary = cover_feed.run("ranking", selection, root=root)

            rt = read_metas(root / "verified-catalogs/catalog/movie/cover-rt.json")
            mc = read_metas(root / "verified-catalogs/catalog/movie/cover-metacritic.json")
            self.assertEqual(rt, [{
                "id": "tt0114709", "type": "movie", "name": "Toy Story",
                "poster": POSTER, "releaseInfo": "1995",
            }])
            self.assertEqual(mc[0]["releaseInfo"], "1974")
            self.assertEqual(mc[0]["poster"], "https://m.media-amazon.com/images/M/poster.jpg")
            self.assertFalse((root / "verified-catalogs/catalog/series/cover-rt.json").exists())
            self.assertFalse((root / "verified-catalogs/catalog/series/cover-metacritic.json").exists())
            self.assertEqual(len(summary["written"]), 2)

    def test_rt_series_rows_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995", poster=POSTER),
                    ranking_row("tt0944947", "Game of Thrones", "2011",
                                poster=POSTER_2, type="series"),
                ]),
            }))

            cover_feed.run("ranking", selection, root=root)

            metas = read_metas(root / "verified-catalogs/catalog/movie/cover-rt.json")
            self.assertEqual([row["id"] for row in metas], ["tt0114709"])

    def test_prefers_imdb_id_over_tmdb_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995", tmdb_id=862),
                ]),
            }))

            cover_feed.run("ranking", selection, root=root)

            self.assertEqual(
                read_metas(root / "verified-catalogs/catalog/movie/cover-rt.json")[0]["id"],
                "tt0114709",
            )

    def test_rt_poster_falls_back_to_local_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_json(root / "verified-catalogs/catalog/movie/rt-top-250.json", {"metas": [{
                "id": "tt0114709", "type": "movie", "name": "Toy Story",
                "poster": POSTER, "releaseInfo": "1995",
            }]})
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995", poster=None),
                ]),
            }))

            cover_feed.run("ranking", selection, root=root)

            self.assertEqual(
                read_metas(root / "verified-catalogs/catalog/movie/cover-rt.json")[0]["poster"],
                POSTER,
            )

    def test_missing_metacritic_poster_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "verified-catalogs/catalog/movie/cover-metacritic.json"
            write_json(old, {"metas": [{
                "id": "tt0000001", "type": "movie", "name": "Old",
                "poster": POSTER, "releaseInfo": "1990",
            }]})
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995", poster=POSTER),
                ]),
                "metacritic": ranking_cover([
                    ranking_row("tt0071562", "The Godfather Part II", "1974", poster=None),
                ]),
            }))

            summary = cover_feed.run("ranking", selection, root=root)

            self.assertEqual(read_metas(old)[0]["name"], "Old")
            self.assertTrue(
                (root / "verified-catalogs/catalog/movie/cover-rt.json").exists()
            )
            self.assertIn("metacritic", [row["cover"] for row in summary["skipped"]])

    def test_failed_report_preserves_everything(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "verified-catalogs/catalog/movie/cover-rt.json"
            write_json(old, {"metas": [{
                "id": "tt0000001", "type": "movie", "name": "Old",
                "poster": POSTER, "releaseInfo": "1990",
            }]})
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row("tt0114709", "Toy Story", "1995"),
                ]),
            }, passed=False))

            cover_feed.run("ranking", selection, root=root)

            self.assertEqual(read_metas(old)[0]["name"], "Old")

    def test_secret_bearing_poster_is_not_written(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "verified-catalogs/catalog/movie/cover-rt.json"
            write_json(old, {"metas": [{
                "id": "tt0000001", "type": "movie", "name": "Old",
                "poster": POSTER, "releaseInfo": "1990",
            }]})
            selection = root / "selection.json"
            write_json(selection, ranking_report({
                "rotten-tomatoes": ranking_cover([
                    ranking_row(
                        "tt0114709", "Toy Story", "1995",
                        poster="https://image.tmdb.org/t/p/w500/x.jpg?api_key=SECRET",
                    ),
                ]),
            }))

            summary = cover_feed.run("ranking", selection, root=root)

            self.assertEqual(read_metas(old)[0]["name"], "Old")
            self.assertNotIn("SECRET", json.dumps(summary))
            self.assertIn("rotten-tomatoes", [row["cover"] for row in summary["skipped"]])


class PosterTrustTests(unittest.TestCase):
    def test_trusted_urls(self):
        self.assertTrue(cover_feed.poster_is_trusted(POSTER))
        self.assertTrue(cover_feed.poster_is_trusted(
            "https://m.media-amazon.com/images/M/MV5B.jpg"
        ))

    def test_untrusted_urls(self):
        for url in [
            "http://localhost/poster.jpg",
            "http://127.0.0.1/poster.jpg",
            "http://10.0.0.1/poster.jpg",
            "http://192.168.1.1/poster.jpg",
            "https://example.local/poster.jpg",
            "https://user:pass@image.tmdb.org/poster.jpg",
            "https://image.tmdb.org/poster.jpg?token=abc",
            "https://image.tmdb.org/poster.jpg?api_key=abc",
            "https://image.tmdb.org/poster.jpg?X-Amz-Signature=abc",
            "ftp://image.tmdb.org/poster.jpg",
            "not a url",
            "",
        ]:
            self.assertFalse(cover_feed.poster_is_trusted(url), url)


class IdTests(unittest.TestCase):
    def test_tmdb_only_for_tmdb_identifiers(self):
        self.assertEqual(cover_feed.canonical_id({"source_id": "movie:603"}), "tmdb:603")
        self.assertEqual(cover_feed.canonical_id({"source_id": "tv:1399"}), "tmdb:1399")
        self.assertEqual(cover_feed.canonical_id({"source_id": "603"}), "tmdb:603")
        self.assertEqual(cover_feed.canonical_id({"id": "tmdb:603"}), "tmdb:603")

    def test_tt_wins(self):
        self.assertEqual(
            cover_feed.canonical_id({"id": "tt0133093", "tmdb_id": 603}),
            "tt0133093",
        )
        self.assertEqual(
            cover_feed.canonical_id({"source_id": "movie:603",
                                     "extra": {"imdb_id": "tt0133093"}}),
            "tt0133093",
        )

    def test_unknown_id_is_rejected(self):
        self.assertIsNone(cover_feed.canonical_id({"id": "not-an-id"}))
        self.assertIsNone(cover_feed.canonical_id({"id": ""}))


class CliTests(unittest.TestCase):
    def test_main_runs_against_module_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selection = root / "selection.json"
            write_json(selection, editorial_report({
                "trending-now": editorial_cover("trending-now", selected=[
                    editorial_row("movie:603", "The Matrix"),
                ]),
            }))
            with patch.object(cover_feed, "ROOT", root):
                code = cover_feed.main(["editorial", str(selection)])
            self.assertEqual(code, 0)
            self.assertTrue(
                (root / "verified-catalogs/catalog/movie/cover-trending.json").exists()
            )

    def test_main_rejects_unknown_mode(self):
        with self.assertRaises(SystemExit):
            cover_feed.main(["unknown", "selection.json"])


if __name__ == "__main__":
    unittest.main()
