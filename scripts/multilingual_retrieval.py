"""Produce frozen multilingual retrieval rankings for CrossTune."""

import numpy as np


def rank_embeddings(song_ids, candidate_embeddings, query_embeddings):
    """Rank normalized candidate embeddings for each normalized query."""
    song_ids = list(song_ids)
    if (
        not song_ids
        or any(not isinstance(sid, str) or not sid.strip() for sid in song_ids)
        or len(set(song_ids)) != len(song_ids)
    ):
        raise ValueError("Expected unique, nonempty song IDs")

    candidates = np.asarray(candidate_embeddings, dtype=np.float32)
    queries = np.asarray(query_embeddings, dtype=np.float32)

    if (
        candidates.ndim != 2
        or queries.ndim != 2
        or candidates.shape[0] != len(song_ids)
        or queries.shape[0] == 0
        or candidates.shape[1] == 0
        or candidates.shape[1] != queries.shape[1]
    ):
        raise ValueError("Embedding shapes must match the catalog and each other")

    for embeddings in (candidates, queries):
        if not np.isfinite(embeddings).all():
            raise ValueError("Embeddings must contain finite values")
        norms = np.linalg.norm(embeddings, axis=1)
        if not np.allclose(norms, 1.0, rtol=1e-4, atol=1e-6):
            raise ValueError("Embeddings must have unit length")

    scores = queries @ candidates.T
    ids = np.asarray(song_ids)
    return [
        ids[np.lexsort((ids, -query_scores))].tolist()
        for query_scores in scores
    ]


def write_prediction_bundle(out, catalog_path, prompts, rankings, producer_config):
    """Write label-free predictions and fingerprints for the frozen input files."""
    import json
    from pathlib import Path

    import prepare_data as data

    catalog_path = Path(catalog_path)
    catalog = data.read_csv(
        catalog_path, ("song_id", "title", "primary_artist")
    )
    catalog_ids = {row["song_id"] for row in catalog}
    if len(catalog_ids) != len(catalog):
        raise data.DataError("Duplicate catalog song IDs")
    for row in catalog:
        for field in ("song_id", "title", "primary_artist"):
            data.text_value(row[field], f"catalog {field}")

    if not prompts or len(prompts) != len(rankings):
        raise data.DataError("Expected one ranking per prompt")

    seen = set()
    predictions = []
    pairs = []
    for prompt, ranking in zip(prompts, rankings):
        if not isinstance(prompt, dict) or set(prompt) != {"example_id", "query_text"}:
            raise data.DataError("Prompts must contain only example_id and query_text")
        example_id = data.text_value(prompt["example_id"], "example_id")
        query_text = data.text_value(prompt["query_text"], "query_text")
        if example_id in seen:
            raise data.DataError(f"Duplicate example_id: {example_id}")
        seen.add(example_id)

        if (
            not isinstance(ranking, list)
            or any(not isinstance(sid, str) for sid in ranking)
            or len(ranking) != len(catalog_ids)
            or set(ranking) != catalog_ids
        ):
            raise data.DataError(f"{example_id}: expected each catalog ID exactly once")

        pairs.append((example_id, query_text))
        predictions.append({
            "example_id": example_id,
            "ranked_song_ids": ranking,
        })

    predictions.sort(key=lambda row: row["example_id"])
    prediction_text = data.jsonl_text(predictions)
    config_text = json.dumps(
        producer_config, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    )
    query_text = json.dumps(
        sorted(pairs), ensure_ascii=False, separators=(",", ":"),
    )

    data.save_bundle(Path(out), {"predictions.jsonl": prediction_text}, {
        "artifact_type": "retrieval_predictions",
        "method": "multilingual-minilm",
        "catalog_sha256": data.digest(catalog_path.read_bytes()),
        "query_set_sha256": data.digest(query_text.encode("utf-8")),
        "predictions_sha256": data.digest(prediction_text.encode("utf-8")),
        "config_sha256": data.digest(config_text.encode("utf-8")),
        "producer_config": producer_config,
        "candidate_count": len(catalog),
        "prediction_count": len(predictions),
    })


def encode_rankings(encoder, catalog, prompts, config):
    """Encode candidate identities and raw prompts, then rank the full catalog."""
    import prepare_data as data

    required_settings = {
        "normalize_embeddings": True,
        "embedding_precision": "float32",
        "catalog_text_template": "{title} by {primary_artist}",
        "query_text_processing": "preserve submitted text",
        "similarity": "dot_product_of_normalized_embeddings",
        "ranking_depth": "full_catalog",
        "tie_break": "ascending song_id",
    }
    for key, expected in required_settings.items():
        if config.get(key) != expected:
            raise ValueError(f"Unsupported configuration: {key}")
    for key in ("batch_size", "max_seq_length"):
        if type(config.get(key)) is not int or config[key] <= 0:
            raise ValueError(f"Expected a positive integer: {key}")

    if not catalog or not prompts:
        raise data.DataError("Catalog and prompts must be nonempty")

    song_ids = []
    candidate_texts = []
    for song in catalog:
        for key in ("song_id", "title", "primary_artist"):
            data.text_value(song.get(key), key)
        song_ids.append(song["song_id"])
        candidate_texts.append(config["catalog_text_template"].format(**song))
    if len(set(song_ids)) != len(song_ids):
        raise data.DataError("Duplicate catalog song IDs")

    query_texts = []
    example_ids = set()
    for prompt in prompts:
        if not isinstance(prompt, dict) or set(prompt) != {"example_id", "query_text"}:
            raise data.DataError("Prompts must contain only example_id and query_text")
        example_id = data.text_value(prompt["example_id"], "example_id")
        if example_id in example_ids:
            raise data.DataError(f"Duplicate example_id: {example_id}")
        example_ids.add(example_id)
        query_texts.append(data.text_value(prompt["query_text"], "query_text"))

    encoder.max_seq_length = config["max_seq_length"]
    options = {
        "batch_size": config["batch_size"],
        "normalize_embeddings": True,
        "precision": "float32",
        "convert_to_numpy": True,
        "show_progress_bar": False,
    }
    candidates = encoder.encode(candidate_texts, **options)
    queries = encoder.encode(query_texts, **options)
    rankings = rank_embeddings(song_ids, candidates, queries)
    if len(rankings) != len(prompts):
        raise ValueError("Encoder returned an incorrect number of query embeddings")
    return rankings


def main(argv=None):
    import argparse
    import re
    import sys
    from importlib.metadata import version
    from pathlib import Path

    import prepare_data as data

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args(argv)

    try:
        if args.out.exists() or args.out.is_symlink():
            raise data.DataError("Output path already exists; choose a new directory")

        config = data.read_json(args.config)
        model_id = data.text_value(config.get("model_id"), "model_id")
        revision = config.get("model_revision")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise data.DataError("model_revision must be a full commit SHA")

        catalog = data.read_csv(
            args.catalog, ("song_id", "title", "primary_artist")
        )
        prompts = data.read_jsonl(args.queries)

        from sentence_transformers import SentenceTransformer

        encoder = SentenceTransformer(
            model_id,
            revision=revision,
            device=args.device,
            trust_remote_code=False,
        )
        encoder.float()
        encoder.eval()

        rankings = encode_rankings(encoder, catalog, prompts, config)
        producer_config = {
            **config,
            "producer_sha256": data.digest(Path(__file__).read_bytes()),
            "backend": "torch",
            "execution_device": args.device,
            "libraries": {
                package: version(package)
                for package in (
                    "numpy",
                    "torch",
                    "transformers",
                    "sentence-transformers",
                    "tokenizers",
                    "huggingface-hub",
                )
            },
        }
        write_prediction_bundle(
            args.out, args.catalog, prompts, rankings, producer_config
        )
    except (
        data.DataError, OSError, ValueError, TypeError, KeyError,
        ImportError, RuntimeError,
    ) as exc:
        print(f"multilingual retrieval: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote prediction bundle to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
