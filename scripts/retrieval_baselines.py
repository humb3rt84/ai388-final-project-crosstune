"""Lexical baselines for CrossTune song retrieval."""

import re
import unicodedata
from collections.abc import Iterable, Mapping


def normalize(text: str) -> str:
    """Normalize case, Unicode composition, punctuation, and whitespace."""
    text = unicodedata.normalize("NFC", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", text))


def rank_exact(
    query_text: str, catalog: Iterable[Mapping[str, str]]
) -> list[str]:
    """Rank songs whose full normalized title appears in the request."""
    query = f" {normalize(query_text)} "
    matches = []

    for song in catalog:
        title = normalize(song["title"])
        if not title or f" {title} " not in query:
            continue

        artist = normalize(song["primary_artist"])
        artist_matches = bool(artist) and f" {artist} " in query
        matches.append((artist_matches, len(title), song["song_id"]))

    matches.sort(key=lambda match: (-match[0], -match[1], match[2]))
    return [song_id for _, _, song_id in matches]


def fold_accents(text: str) -> str:
    """Remove combining marks for accent-insensitive matching."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def rank_fuzzy(
    query_text: str,
    catalog: Iterable[Mapping[str, str]],
    min_score: float = 0.75,
) -> list[str]:
    """Rank songs by title similarity, using artist matches to break ties."""
    from difflib import SequenceMatcher

    query = fold_accents(normalize(query_text))
    query_words = query.split()
    padded_query = f" {query} "
    matches = []

    for song in catalog:
        title = fold_accents(normalize(song["title"]))
        word_count = len(title.split())
        if not word_count or word_count > len(query_words):
            continue

        score = max(
            SequenceMatcher(
                None, title, " ".join(query_words[start:start + word_count])
            ).ratio()
            for start in range(len(query_words) - word_count + 1)
        )
        if score < min_score:
            continue

        artist = fold_accents(normalize(song["primary_artist"]))
        artist_matches = bool(artist) and f" {artist} " in padded_query
        matches.append((score, artist_matches, len(title), song["song_id"]))

    matches.sort(key=lambda match: (-match[0], -match[1], -match[2], match[3]))
    return [song_id for _, _, _, song_id in matches]
