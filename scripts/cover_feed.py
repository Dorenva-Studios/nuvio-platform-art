#!/usr/bin/env python3
"""Export the selected cover titles as Stremio catalogs.

Usage::

    python scripts/cover_feed.py editorial PATH_TO_selection.json
    python scripts/cover_feed.py ranking PATH_TO_selection.json

The two cover publishers already decide which titles are on each cover.  This
script only mirrors those decisions into catalog files consumed by Stremio:

* editorial ``trending-now`` -> ``cover-trending`` (movie + series)
* editorial ``top-rated``   -> ``cover-imdb`` (movie + series)
* ranking ``rotten-tomatoes`` -> ``cover-rt`` (movie only)
* ranking ``metacritic``      -> ``cover-metacritic`` (movie only)

Only the titles listed in the report's ``selected``/``posters`` arrays are
exported, in report order, deduplicated by id.  A cover that was skipped by the
publisher (an editorial ``keep_existing`` status, a failed ranking report, or a
selection that cannot be validated) leaves its previous catalog file or files
untouched.  No title is ever invented, padded, or carried over from an
unselected source.

Identifiers follow Nuvio conventions: an IMDb id (``tt...``) is kept whenever
the report provides one; TMDB-backed entries use ``tmdb:<numeric id>`` and are
never given an invented IMDb id.  Poster URLs must be public http(s) image
URLs without embedded credentials or token-bearing query parameters.

Nothing here reads or writes an API key.  The selection reports never contain
one, and untrusted poster URLs are rejected without being echoed.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("verified-catalogs") / "catalog"

# cover id in the publisher report -> (catalog slug, media types to export)
EDITORIAL_FEEDS = {
    "trending-now": ("trending", ("movie", "series")),
    "top-rated": ("imdb", ("movie", "series")),
}
RANKING_FEEDS = {
    "rotten-tomatoes": ("rt", ("movie",)),
    "metacritic": ("metacritic", ("movie",)),
}

TT_RE = re.compile(r"^tt\d{7,10}$")
TMDB_RE = re.compile(r"^tmdb:(\d+)$")
PREFIXED_NUMBER_RE = re.compile(r"^(?:movie|tv|series):(\d+)$")
NUMBER_RE = re.compile(r"^(\d+)$")
YEAR_RE = re.compile(r"^((?:18|19|20|21)\d{2})(?:\D|$)")
SECRET_QUERY_RE = re.compile(
    r"^(?:api[_-]?key|apikey|access[_-]?token|auth|authorization|credential|"
    r"key|password|passwd|secret|sig|signature|token|"
    r"x-amz-credential|x-amz-security-token|x-amz-signature)$",
    re.IGNORECASE,
)
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class CoverFeedError(RuntimeError):
    """The report cannot be used; no catalog has been written."""


class InvalidRow(ValueError):
    """A selected row is missing an id, a name, or a usable poster."""


def catalog_root(root: Path | str | None = None) -> Path:
    return Path(root if root is not None else ROOT) / CATALOG


def read_json(path: Path | str) -> dict:
    path = Path(path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CoverFeedError(
            f"cannot read selection report {path.name} ({type(exc).__name__})"
        ) from None
    if not isinstance(payload, dict):
        raise CoverFeedError("selection report is not a JSON object")
    return payload


def canonical_id(row: dict) -> str | None:
    """Return ``tt...`` when available, otherwise ``tmdb:<number>``.

    Only TMDB-shaped identifiers become ``tmdb:`` ids.  An arbitrary source id
    is rejected instead of being guessed.
    """
    if not isinstance(row, dict):
        return None
    values: list[object] = []
    for key in ("imdb_id", "imdbId", "imdb", "id", "source_id"):
        values.append(row.get(key))
    extra = row.get("extra")
    if isinstance(extra, dict):
        values.extend(extra.get(key) for key in ("imdb_id", "imdbId", "imdb"))

    cleaned = [str(value).strip() for value in values if value is not None]
    for value in cleaned:
        if TT_RE.match(value):
            return value
    for value in cleaned:
        match = TMDB_RE.match(value)
        if match:
            return "tmdb:" + match.group(1)
    for value in cleaned:
        match = PREFIXED_NUMBER_RE.match(value)
        if match:
            return "tmdb:" + match.group(1)
    for value in cleaned:
        match = NUMBER_RE.match(value)
        if match:
            return "tmdb:" + match.group(1)

    tmdb_id = row.get("tmdb_id")
    if not isinstance(tmdb_id, bool) and tmdb_id is not None:
        text = str(tmdb_id).strip()
        if text.isdigit():
            return "tmdb:" + text
    return None


def poster_is_trusted(url: object) -> bool:
    """True for a public http(s) image URL with no obvious embedded secret."""
    if not isinstance(url, str):
        return False
    text = url.strip()
    if not text or len(text) > 2048 or CONTROL_RE.search(text):
        return False
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"}:
        return False
    if parts.username or parts.password:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            return False
    for name, _value in parse_qsl(parts.query, keep_blank_values=True):
        if SECRET_QUERY_RE.match(name.strip()):
            return False
    return True


def release_year(row: dict) -> str:
    for key in ("release_year", "releaseInfo", "release", "release_date"):
        value = row.get(key)
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, int):
            if 1000 <= value <= 9999:
                return str(value)
            continue
        text = str(value).strip()
        match = YEAR_RE.match(text)
        if match:
            return match.group(1)
        match = re.search(r"\b((?:18|19|20|21)\d{2})\b", text)
        if match:
            return match.group(1)
    return ""


def _media_type(value: object) -> str | None:
    text = str(value or "").strip().lower()
    if text == "movie":
        return "movie"
    if text in {"series", "tv", "show", "tvshow"}:
        return "series"
    return None


def editorial_media_type(row: dict) -> str | None:
    media = _media_type(row.get("media_type") or row.get("type"))
    if media:
        return media
    catalog_id = str(row.get("catalog_id") or "").strip().lower()
    if catalog_id.endswith("-series"):
        return "series"
    if catalog_id.endswith("-movie"):
        return "movie"
    return None


def _poster(row: dict) -> str:
    for key in ("poster", "poster_url"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def make_meta(row: dict, media_type: str, poster: str | None = None) -> dict:
    if media_type not in {"movie", "series"}:
        raise InvalidRow("unsupported media type")
    identifier = canonical_id(row)
    if not identifier:
        raise InvalidRow("missing id")
    name = str(row.get("name") or row.get("title") or "").strip()
    if not name:
        raise InvalidRow("missing name")
    image = (poster if poster is not None else _poster(row)).strip()
    if not poster_is_trusted(image):
        raise InvalidRow("poster is not a public image URL")
    return {
        "id": identifier,
        "type": media_type,
        "name": name,
        "poster": image,
        "releaseInfo": release_year(row),
    }


def dedupe(rows: list[dict]) -> list[dict]:
    """Keep the first occurrence of each id, preserving selection order."""
    seen: set[str] = set()
    unique: list[dict] = []
    for row in rows:
        identifier = row["id"]
        if identifier in seen:
            continue
        seen.add(identifier)
        unique.append(row)
    return unique


def _rt_catalog_posters(root: Path) -> tuple[dict[str, str], dict[int, tuple[str, str]]]:
    """Read the public Rotten Tomatoes catalog for a poster fallback.

    A ranking report records the selected ids and the source index but not the
    poster URL.  The Rotten Tomatoes source is the public repository catalog,
    so its poster is authoritative and can be recovered by id or by the
    recorded source index.  The Metacritic source is remote, so it has no local
    fallback; its report needs a poster field (see the module docstring).
    """
    path = catalog_root(root) / "movie" / "rt-top-250.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    metas = payload.get("metas") if isinstance(payload, dict) else None
    if not isinstance(metas, list):
        return {}, {}
    by_id: dict[str, str] = {}
    by_index: dict[int, tuple[str, str]] = {}
    for index, row in enumerate(metas):
        if not isinstance(row, dict):
            continue
        identifier = str(row.get("id") or "").strip()
        poster = str(row.get("poster") or "").strip()
        if identifier and poster_is_trusted(poster):
            by_id.setdefault(identifier, poster)
            by_index[index] = (identifier, poster)
    return by_id, by_index


def _ranking_poster(
    row: dict,
    slug: str,
    by_id: dict[str, str],
    by_index: dict[int, tuple[str, str]],
) -> str:
    poster = _poster(row)
    if poster or slug != "rt":
        return poster
    identifier = str(row.get("id") or "").strip()
    source_index = row.get("source_index")
    if isinstance(source_index, int) and not isinstance(source_index, bool):
        indexed = by_index.get(source_index)
        if indexed and (not identifier or indexed[0] == identifier):
            return indexed[1]
    return by_id.get(identifier, "")


def _editorial_plan(report: dict, root: Path) -> list[dict]:
    covers = report.get("covers")
    if not isinstance(covers, dict):
        raise CoverFeedError("editorial report has no covers object")

    plan: list[dict] = []
    for cover_id, (slug, media_types) in EDITORIAL_FEEDS.items():
        entry = covers.get(cover_id)
        if not isinstance(entry, dict):
            plan.append({"cover": cover_id, "skip": "cover_missing"})
            continue
        status = str(entry.get("status") or "").strip().lower()
        if status != "replace":
            plan.append({
                "cover": cover_id,
                "skip": f"status:{status or 'missing'}",
            })
            continue
        selected = entry.get("selected")
        if not isinstance(selected, list) or not selected:
            plan.append({"cover": cover_id, "skip": "no_selected_titles"})
            continue

        grouped: dict[str, list[dict]] = {media: [] for media in media_types}
        try:
            for row in selected:
                if not isinstance(row, dict):
                    raise InvalidRow("selected row is not an object")
                media = editorial_media_type(row)
                if media not in media_types:
                    raise InvalidRow("selected row has no supported media type")
                grouped[media].append(make_meta(row, media))
        except InvalidRow as exc:
            plan.append({"cover": cover_id, "skip": f"invalid_selection:{exc}"})
            continue

        plan.append({
            "cover": cover_id,
            "slug": slug,
            "media_types": media_types,
            "metas": {media: dedupe(grouped[media]) for media in media_types},
        })
    return plan


def _ranking_plan(report: dict, root: Path) -> list[dict]:
    covers = report.get("covers")
    if not isinstance(covers, dict):
        raise CoverFeedError("ranking report has no covers object")

    if report.get("passed") is False:
        return [
            {"cover": cover_id, "skip": "report_not_passed"}
            for cover_id in RANKING_FEEDS
        ]

    by_id, by_index = _rt_catalog_posters(root)
    plan: list[dict] = []
    for cover_id, (slug, media_types) in RANKING_FEEDS.items():
        entry = covers.get(cover_id)
        if not isinstance(entry, dict):
            plan.append({"cover": cover_id, "skip": "cover_missing"})
            continue
        rows = entry.get("posters")
        if not isinstance(rows, list) or not rows:
            plan.append({"cover": cover_id, "skip": "no_selected_titles"})
            continue

        grouped: dict[str, list[dict]] = {media: [] for media in media_types}
        try:
            for row in rows:
                if not isinstance(row, dict):
                    raise InvalidRow("selected row is not an object")
                media = _media_type(row.get("type"))
                if media not in media_types:
                    if media is None:
                        raise InvalidRow("selected row has no supported media type")
                    # rt/metacritic are movie-only feeds; never export a series row.
                    continue
                poster = _ranking_poster(row, slug, by_id, by_index)
                grouped[media].append(make_meta(row, media, poster))
        except InvalidRow as exc:
            plan.append({"cover": cover_id, "skip": f"invalid_selection:{exc}"})
            continue

        metas = {media: dedupe(grouped[media]) for media in media_types}
        if not any(metas[media] for media in media_types):
            plan.append({"cover": cover_id, "skip": "no_usable_selected_titles"})
            continue
        plan.append({
            "cover": cover_id,
            "slug": slug,
            "media_types": media_types,
            "metas": metas,
        })
    return plan


def write_catalog(path: Path, metas: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"metas": metas}, ensure_ascii=False, separators=(",", ":"))
    descriptor, temporary = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(temporary, path)
    finally:
        if Path(temporary).exists():
            Path(temporary).unlink()


def run(mode: str, selection_path: Path | str, *, root: Path | str | None = None) -> dict:
    root = Path(root if root is not None else ROOT)
    if mode == "editorial":
        plan = _editorial_plan(read_json(selection_path), root)
    elif mode == "ranking":
        plan = _ranking_plan(read_json(selection_path), root)
    else:
        raise CoverFeedError(f"unknown mode: {mode}")

    written: list[dict] = []
    skipped: list[dict] = []
    for entry in plan:
        if entry.get("skip"):
            skipped.append({"cover": entry["cover"], "reason": entry["skip"]})
            continue
        for media in entry["media_types"]:
            path = catalog_root(root) / media / f"cover-{entry['slug']}.json"
            metas = entry["metas"][media]
            write_catalog(path, metas)
            written.append({
                "path": str(path.relative_to(root)),
                "count": len(metas),
            })
    return {"mode": mode, "written": written, "skipped": skipped}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export selected cover titles as Stremio catalogs."
    )
    parser.add_argument("mode", choices=("editorial", "ranking"))
    parser.add_argument("selection", help="path to the publisher selection report")
    args = parser.parse_args(argv)

    try:
        summary = run(args.mode, args.selection, root=ROOT)
    except CoverFeedError as exc:
        print(f"cover feed failed: {exc}")
        return 2

    for row in summary["written"]:
        print(f"wrote {row['path']} ({row['count']} titles)")
    for row in summary["skipped"]:
        print(f"skipped {row['cover']}: {row['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
