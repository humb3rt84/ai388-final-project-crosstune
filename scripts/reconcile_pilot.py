#!/usr/bin/env python3
"""Reconcile two human-review pilots without changing reviewer decisions or source data."""
from __future__ import annotations
import argparse
import csv
import io
import json
import logging
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_data as data

LOG = logging.getLogger('crosstune.pilot')
REVIEW_FIELDS = ('song_id', 'title', 'primary_artist', 'title_language',
                 'review_status', 'reviewer_id', 'split_group_id', 'review_notes')
VERSION_STATUSES = {'confirmed', 'pending', 'incompatible'}
RECONCILIATION_STATES = (
    'provisional_pilot_pass', 'hold_for_adjudication', 'not_human_reviewed_in_pilot',
)
SUSPECT_VERSION_NOTE = re.compile(
    r'\b(?:need(?:s)?\s+(?:matching|apple|additional|more)|check whether|'
    r'different (?:edits?|editions?|versions?|recordings?)|mismatch(?:ed)?|'
    r'wrong (?:edition|version)|not the same (?:edition|version)|'
    r'(?:recording|edition|version) is incorrect|no coincide(?:n)?|'
    r'no es la misma (?:versi[oó]n|edici[oó]n))\b', re.I)
SOURCE_PLACEHOLDER = 'no human review has occurred'


def read_rows(path: Path, needed: tuple[str, ...]) -> tuple[list[dict[str, str]], str]:
    snapshot = path.read_bytes()
    reader = csv.DictReader(io.StringIO(snapshot.decode('utf-8-sig'), newline=''), strict=True)
    header = reader.fieldnames or []
    missing = set(needed) - set(header)
    if missing or len(header) != len(set(header)):
        raise data.DataError(f'{path}: missing columns {sorted(missing)} or duplicate headers')
    rows: list[dict[str, str]] = []
    for line, raw_row in enumerate(reader, 2):
        row: dict[str, str] = {}
        for key, value in raw_row.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise data.DataError(f'{path}:{line}: incorrect number of CSV fields')
            row[key] = value
        rows.append(row)
    ids = [r['song_id'] for r in rows]
    if len(ids) != len(set(ids)) or any(not sid.strip() for sid in ids):
        raise data.DataError(f'{path}: duplicate or blank song_id')
    return rows, data.digest(snapshot)


def reconcile(catalog_path: Path, ashka_path: Path, humberto_path: Path,
              output_dir: Path) -> dict[str, object]:
    if output_dir.is_symlink():
        raise data.DataError(f'Output already exists as a symbolic link: {output_dir}')
    data.require_new_output(output_dir)
    source, source_hash = read_rows(
        catalog_path, REVIEW_FIELDS + ('association_status', 'eligibility_status'))
    ashka_rows, ashka_hash = read_rows(ashka_path, REVIEW_FIELDS)
    humberto_rows, humberto_hash = read_rows(humberto_path, REVIEW_FIELDS)
    if not source:
        raise data.DataError(f'{catalog_path}: catalog has no rows')
    input_hashes = {'catalog': source_hash, 'ashka': ashka_hash, 'humberto': humberto_hash}
    a = {r['song_id']: r for r in ashka_rows}
    h = {r['song_id']: r for r in humberto_rows}
    lookup = {r['song_id']: r for r in source}
    unknown = (set(a) | set(h)) - set(lookup)
    if unknown:
        raise data.DataError(f'Pilot contains IDs absent from catalog: {sorted(unknown)}')
    result: list[dict[str, str]] = []
    flags_total: Counter[str] = Counter()
    for s in source:
        sid = s['song_id']
        ar, hr = a.get(sid), h.get(sid)
        flags: list[str] = []
        versions: dict[str, str] = {}
        for label, r in (('ashka', ar), ('humberto', hr)):
            if r is None:
                continue
            for field in ('song_id', 'title', 'primary_artist', 'split_group_id'):
                if r.get(field, '') != s.get(field, ''):
                    flags.append(f'{label}_{field}_conflict')
            if not data.normalized(r['reviewer_id']):
                flags.append(f'{label}_reviewer_id_missing')
            version = data.normalized(r.get('version_status', ''))
            if version and version not in VERSION_STATUSES:
                raise data.DataError(f'{label} {sid}: invalid version_status {version!r}; '
                                     f'expected one of {sorted(VERSION_STATUSES)}')
            versions[label] = version
            if version != 'confirmed':
                flags.append(f'{label}_version_status_{version or "missing"}')
        if ar and hr:
            if (data.normalized(ar['reviewer_id'])
                    and data.normalized(ar['reviewer_id']) == data.normalized(hr['reviewer_id'])):
                flags.append('reviewer_identity_not_independent')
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
        versions_confirmed = versions.get('ashka') == versions.get('humberto') == 'confirmed'
        blocking = any(f.endswith('_conflict') or f.startswith('reviewer_') or
                       f == 'version_or_edition_evidence_unresolved' or
                       f.endswith('_id_missing') for f in flags)
        association_ok = (s.get('association_status') == 'corroborated_exact' and
                          s.get('eligibility_status') == 'metadata_candidate')
        if ar or hr:
            if both_approved and versions_confirmed and association_ok and not blocking:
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
            'ashka_reviewer_id': ar['reviewer_id'] if ar else '',
            'humberto_reviewer_id': hr['reviewer_id'] if hr else '',
            'ashka_version_status': ar.get('version_status', '') if ar else '',
            'humberto_version_status': hr.get('version_status', '') if hr else '',
            'agreed_title_language': ar['title_language'] if both_approved else '',
            'pilot_reconciliation_status': state,
            'review_flags': '|'.join(flags),
            'ashka_notes': ar.get('review_notes', '') if ar else '',
            'humberto_notes': hr.get('review_notes', '') if hr else '',
        })
    counts = Counter(row['pilot_reconciliation_status'] for row in result)
    statuses = {state: counts[state] for state in RECONCILIATION_STATES}
    out_fields = list(result[0])
    def fold_title(value: str) -> str:
        return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                       if not unicodedata.combining(c) and c.isalnum())
    missing_anchor = not any(r['primary_artist'].casefold() == 'bad bunny' and
                             fold_title(r['title']) == 'callaita' for r in source)
    report: dict[str, object] = {'protocol_version': 2,
              'catalog_rows': len(source), 'pilot_entries_ashka': len(a),
              'pilot_entries_humberto': len(h), 'status_counts': statuses,
              'review_flags': dict(sorted(flags_total.items())),
              'callaita_example_missing_from_catalog': missing_anchor,
              'readiness': 'NOT_RESEARCH_READY',
              'version_policy': ('Both distinct, nonblank reviewer identities must explicitly '
                  'declare version_status=confirmed. Missing or pending statuses remain on hold; '
                  'notes never supply confirmation. Explicit statuses are human declarations, '
                  'not facts software can independently establish.'),
              'interpretation': ('A provisional pilot pass is not gold-standard '
                  'version identity. Keep metadata, reviewer notes, and catalog '
                  'selection decisions distinct. Do not train or test on the '
                  'provisional group before resolving versions and split groups.'),
              'source_sha256': source_hash, 'input_sha256': input_hashes}
    files = {
        'reconciliation.csv': data.csv_text(result, out_fields),
        'provisional_pilot.csv': data.csv_text(
            [r for r in result if r['pilot_reconciliation_status'] == 'provisional_pilot_pass'], out_fields),
        'adjudication_queue.csv': data.csv_text(
            [r for r in result if r['pilot_reconciliation_status'] == 'hold_for_adjudication'], out_fields),
        'reconciliation_report.json': data.json_text(report),
    }
    data.save_bundle(output_dir, files, {
        'artifact_type': 'pilot_reconciliation',
        'protocol_version': 2, 'input_sha256': input_hashes,
        'reconciliation_tool_sha256': data.digest(Path(__file__).read_bytes()),
        'readiness': 'NOT_RESEARCH_READY',
    })
    return report


def main() -> int:
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalog', type=Path, required=True)
    p.add_argument('--ashka', type=Path, required=True)
    p.add_argument('--humberto', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    try:
        report = reconcile(args.catalog, args.ashka, args.humberto, args.out)
    except (data.DataError, OSError, UnicodeError, csv.Error) as exc:
        LOG.error('event=reconciliation_failed message=%s', exc)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
