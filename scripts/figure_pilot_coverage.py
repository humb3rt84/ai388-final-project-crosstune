"""Render a descriptive figure from a verified pilot audit; no predictions or scores."""
import argparse
import logging
import sys
from collections import Counter
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_data as data


def render(report):
    total = data.int_value(report["catalog_rows"], "catalog_rows")
    counts = Counter()
    requests = 0
    for packet in report["packets"].values():
        for condition, n in packet["conditions"].items():
            if condition not in data.CONDITIONS:
                raise data.DataError(f"Unknown condition: {condition}")
            counts[condition] += data.int_value(n, condition)
        requests += data.int_value(packet["requests"], "requests")
    panels = (
        ("Catalog associations", total, report["association_status"], {
            "corroborated_exact": "Exact metadata corroboration",
            "not_corroborated": "Not corroborated",
            "not_checked_non_song_candidate": "Flagged non-song candidate"}),
        ("Catalog votes (one reviewer)", total, report["review_status"], {
            "approved": "Approved", "pending": "Pending", "rejected": "Rejected"}),
        ("Pilot requests (not a test set)", requests, counts, {
            "EN_cmd_EN_title": "English command / English title",
            "EN_cmd_ES_title": "English command / Spanish title",
            "ES_cmd_ES_title": "Spanish command / Spanish title"}),
    )
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="690" height="435" viewBox="0 0 690 435">',
           '<title>CrossTune: catalog and request-pilot coverage</title>',
           '<desc>Each panel uses its own denominator. Counts of inputs, not retrieval results.</desc>',
           '<rect width="690" height="435" fill="white"/>',
           '<g fill="#182631" font-family="sans-serif">',
           '<text x="16" y="28" font-size="20">CrossTune: catalog and request-pilot coverage</text>']
    rows = []
    for j, (heading, denominator, observed, labels) in enumerate(panels):
        if not denominator or set(observed) - set(labels):
            raise data.DataError(f"Unexpected categories or empty denominator: {heading}")
        if sum(data.int_value(n, heading) for n in observed.values()) != denominator:
            raise data.DataError(f"Category counts do not add to their denominator: {heading}")
        y = 58 + 116*j
        svg.append(f'<text x="16" y="{y}" font-size="15" font-weight="bold">{heading} (n={denominator})</text>')
        for k, (category, label) in enumerate(labels.items()):
            n = observed.get(category, 0)
            ypos = y+24+23*k
            rows.append({"panel": heading, "category": category, "n": str(n), "denominator": str(denominator)})
            svg.extend((f'<text x="22" y="{ypos}" font-size="14">{escape(label)}</text>',
                        f'<rect x="290" y="{ypos-11}" width="280" height="13" fill="#e9eef0"/>',
                        f'<rect x="290" y="{ypos-11}" width="{280*n/denominator:.3f}" height="13" fill="#286978"/>',
                        f'<text x="582" y="{ypos}" font-size="14">{n} ({100*n/denominator:.1f}%)</text>'))
    svg.extend(('<text x="16" y="398" font-size="13">Each panel has its own denominator. Votes are not joint version confirmations.</text>',
                '<text x="16" y="419" font-size="13">Spanish-title prompts are paired by song. These bars do not measure model performance.</text>',
                '</g></svg>'))
    return "\n".join(svg)+"\n", data.csv_text(rows, ("panel", "category", "n", "denominator"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    try:
        data.verify_bundle(args.bundle, "pilot_input_audit")
        source = args.bundle / "readiness.json"
        figure, counts = render(data.read_json(source))
        data.save_bundle(args.out, {"coverage.svg": figure, "counts.csv": counts}, {
            "artifact_type": "pilot_description_figure", "readiness_sha256": data.digest(source.read_bytes()),
            "renderer_sha256": data.digest(Path(__file__).read_bytes()),
        })
    except (OSError, ValueError, KeyError) as exc:
        logging.error("%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
