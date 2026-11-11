#!/usr/bin/env python3
"""Reconcile two human-review pilots without changing reviewer decisions or source data."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

REVIEW_FIELDS = ('song_id', 'title', 'primary_artist', 'title_language',
                 'review_status', 'reviewer_id', 'split_group_id', 'review_notes')
SUSPECT_VERSION_NOTE = re.compile(
    r'\b(?:need(?:s)?\s+(?:matching|apple|additional|more)|check whether|different edits?|'
    r'different editions?|mismatch(?:ed)?|wrong (?:edition|version)|'
    r'not the same (?:edition|version))\b', re.I)
SOURCE_PLACEHOLDER = 'no human review has occurred'


def read_rows(path: Path, needed: tuple[str, ...]) -> list[dict[str, str]]:
    with path.open(newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        missing = set(needed) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f'{path}: missing columns {sorted(missing)}')
        rows = list(reader)
    ids = [r['song_id'] for r in rows]
    if len(ids) != len(set(ids)) or not all(ids):
        raise ValueError(f'{path}: duplicate or blank song_id')
    return rows


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows({key: row.get(key, '') for key in fields} for row in rows)


def reconcile(catalog_path: Path, ashka_path: Path, humberto_path: Path,
              output_dir: Path) -> dict:
    source = read_rows(catalog_path, REVIEW_FIELDS)
    a = {r['song_id']: r for r in read_rows(ashka_path, REVIEW_FIELDS)}
    h = {r['song_id']: r for r in read_rows(humberto_path, REVIEW_FIELDS)}
    lookup = {r['song_id']: r for r in source}
    unknown = (set(a) | set(h)) - set(lookup)
    if unknown:
        raise ValueError(f'Pilot contains IDs absent from catalog: {sorted(unknown)}')
    result = []
    flags_total = Counter()
    for s in source:
        sid = s['song_id']
        ar, hr = a.get(sid), h.get(sid)
        flags: list[str] = []
        for label, r in (('ashka', ar), ('humberto', hr)):
            if r is None:
                continue
            for field in ('song_id', 'title', 'primary_artist', 'split_group_id'):
                if r.get(field, '') != s.get(field, ''):
                    flags.append(f'{label}_{field}_conflict')
            if r.get('reviewer_id', '') == '':
                flags.append(f'{label}_reviewer_id_missing')
        if ar and hr:
            if ar['title_language'] != hr['title_language']:
                flags.append('reviewer_language_disagreement')
            if ar['review_status'] != hr['review_status']:
                flags.append('reviewer_status_disagreement')
        if ar and SUSPECT_VERSION_NOTE.search(ar.get('review_notes', '')):
            flags.append('version_or_edition_evidence_unresolved')
        if hr and SUSPECT_VERSION_NOTE.search(hr.get('review_notes', '')):
            flags.append('version_or_edition_evidence_unresolved')
        if ar and SOURCE_PLACEHOLDER in ar.get('review_notes', '').lower():
            flags.append('ashka_note_not_updated')
        if hr and SOURCE_PLACEHOLDER in hr.get('review_notes', '').lower():
            flags.append('humberto_note_not_updated')
        both_approved = bool(ar and hr and
            ar['review_status'] == hr['review_status'] == 'approved' and
            ar['title_language'] == hr['title_language'] and
            ar['title_language'] in {'en', 'es'})
        blocking = any(f.endswith('_conflict') or f.startswith('reviewer_') or
                       f == 'version_or_edition_evidence_unresolved' or
                       f.endswith('_id_missing') for f in flags)
        association_ok = (s.get('association_status') == 'corroborated_exact' and
                          s.get('eligibility_status') == 'metadata_candidate')
        if ar or hr:
            if both_approved and association_ok and not blocking:
                state = 'provisional_pilot_pass'
            else:
                state = 'hold_for_adjudication'
        else:
            state = 'not_human_reviewed_in_pilot'
        if not association_ok and (ar or hr):
            flags.append('not_independently_corroborated')
        flags = list(dict.fromkeys(flags))
        flags_total.update(flags)
        result.append({
            'song_id': sid, 'title': s['title'], 'primary_artist': s['primary_artist'],
            'split_group_id': s['split_group_id'],
            'source_association_status': s.get('association_status', ''),
            'source_eligibility_status': s.get('eligibility_status', ''),
            'ashka_review_status': ar.get('review_status', '') if ar else '',
            'humberto_review_status': hr.get('review_status', '') if hr else '',
            'agreed_title_language': ar['title_language'] if both_approved else '',
            'pilot_reconciliation_status': state,
            'review_flags': '|'.join(flags),
            'ashka_notes': ar.get('review_notes', '') if ar else '',
            'humberto_notes': hr.get('review_notes', '') if hr else '',
        })
    statuses = dict(Counter(row['pilot_reconciliation_status'] for row in result))
    out_fields = list(result[0]) if result else []
    write_csv(output_dir / 'reconciliation.csv', result, out_fields)
    write_csv(output_dir / 'provisional_pilot.csv',
              [r for r in result if r['pilot_reconciliation_status'] == 'provisional_pilot_pass'], out_fields)
    write_csv(output_dir / 'adjudication_queue.csv',
              [r for r in result if r['pilot_reconciliation_status'] == 'hold_for_adjudication'], out_fields)
    def fold_title(value: str) -> str:
        return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                       if not unicodedata.combining(c) and c.isalnum())
    missing_anchor = not any(r['primary_artist'].casefold() == 'bad bunny' and
                             fold_title(r['title']) == 'callaita' for r in source)
    report = {'catalog_rows': len(source), 'pilot_entries_ashka': len(a),
              'pilot_entries_humberto': len(h), 'status_counts': statuses,
              'review_flags': dict(sorted(flags_total.items())),
              'callaita_example_missing_from_catalog': missing_anchor,
              'readiness': 'NOT_RESEARCH_READY',
              'interpretation': ('A provisional pilot pass is not gold-standard '
                  'version identity. Keep metadata, reviewer notes, and catalog '
                  'selection decisions distinct. Do not train or test on the '
                  'provisional group before resolving versions and split groups.'),
              'source_sha256': hashlib.sha256(catalog_path.read_bytes()).hexdigest()}
    (output_dir / 'reconciliation_report.json').write_text(
        json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + '\n',
        encoding='utf-8')
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalog', type=Path, required=True)
    p.add_argument('--ashka', type=Path, required=True)
    p.add_argument('--humberto', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(reconcile(args.catalog, args.ashka, args.humberto, args.out), indent=2))


if __name__ == '__main__':
    main()
