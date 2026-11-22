"""Evaluate CrossTune retrieval baselines against accepted song IDs."""

import json
from collections import defaultdict
from pathlib import Path

from scripts.retrieval_baselines import rank_exact, rank_fuzzy


def first_accepted_rank(ranked_ids, accepted_ids):
    """Return the one-based rank of the earliest accepted song, or None for a miss."""
    accepted = set(accepted_ids)
    for rank, song_id in enumerate(ranked_ids, start=1):
        if song_id in accepted:
            return rank
    return None


def evaluate_requests(catalog, requests):
    """Return one prediction per request and retrieval method."""
    predictions = []
    for method, ranker in (("exact", rank_exact), ("fuzzy", rank_fuzzy)):
        for request in requests:
            ranked_ids = ranker(request["query_text"], catalog)
            accepted_ids = request["accepted_song_ids"]
            predictions.append({
                "example_id": request["example_id"],
                "query_text": request["query_text"],
                "condition": request["condition"],
                "method": method,
                "accepted_song_ids": accepted_ids,
                "ranked_song_ids": ranked_ids,
                "first_accepted_rank": first_accepted_rank(ranked_ids, accepted_ids),
            })
    return predictions


def write_predictions(path, predictions):
    """Write one UTF-8 JSON object per line."""
    with Path(path).open("w", encoding="utf-8") as output:
        for prediction in predictions:
            output.write(json.dumps(prediction, ensure_ascii=False) + "\n")


def summarize_predictions(predictions):
    groups = defaultdict(list)
    for row in predictions:
        key = (row["method"], row["condition"])
        groups[key].append(row["first_accepted_rank"])

    summaries = []
    for (method, condition), ranks in sorted(groups.items()):
        n = len(ranks)
        top1_hits = sum(rank == 1 for rank in ranks)
        top5_hits = sum(rank is not None and 1 <= rank <= 5 for rank in ranks)
        summaries.append({
            "method": method,
            "condition": condition,
            "n": n,
            "top1_hits": top1_hits,
            "top5_hits": top5_hits,
            "top1_accuracy": top1_hits / n,
            "hit_at_5": top5_hits / n,
        })
    return summaries
