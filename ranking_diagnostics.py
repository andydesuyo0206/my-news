"""Opt-in, non-Pages ranking snapshot and offline replay (public RSS metadata only).

The snapshot starts AFTER translation and deduplication, immediately before
arrange_categories. It contains exactly the fields used by the current ranker:
title, source, publication timestamp, and the number of folded related items.
Links are represented by a digest, not by raw URLs. No summaries, images,
environment dump, secrets, preferences, or AI-generated briefings are exported.
A snapshot is evidence, not an automatic semantic-quality/merge approval.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import ranking


SCHEMA = 1
DISPLAY_LIMITS = {'主要': 5, '文化・科学': 6}


def capture_input(result):
    """Stable per-snapshot IDs also preserve duplicate links and exact input order."""
    identities, rows = {}, {}
    for category, articles in result.items():
        rows[category] = []
        for i, article in enumerate(articles):
            key = f'{category}:{i+1}'
            if id(article) in identities:
                raise ValueError('same article object appears more than once')
            identities[id(article)] = key
            rows[category].append({
                'id': key,
                'title': article.get('title', ''),
                'source': article.get('source', ''),
                'ts': article.get('ts'),
                'link_sha256': hashlib.sha256((article.get('link') or '').encode()).hexdigest(),
                'related_count': len(article.get('related') or []),
            })
    return rows, identities


def output_ids(result, identity):
    return {c: [identity[id(a)] for a in arts] for c, arts in result.items()}


def safe_destination(path):
    dest = Path(path).resolve()
    here = Path(__file__).resolve().parent
    for root in (Path(os.environ.get('BUILD_OUT_DIR') or here / 'dist').resolve(),
                 Path(os.environ.get('BUILD_CACHE_DIR') or here / '.build-cache').resolve()):
        if dest == root or root in dest.parents:
            raise ValueError('diagnostics must be outside Pages and build cache')
    return dest


def write_snapshot(path, data):
    dest = safe_destination(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: an incomplete JSON must never look like an available snapshot.
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=dest.parent,
                                     prefix='.ranking-', delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


def rank_with_diagnostics(result, now, ranker, path):
    """Run the production ranker once, even if diagnostics fail. Never alter its inputs."""
    captured = None
    try:
        safe_destination(path)
        captured = capture_input(result)
    except Exception as exc:
        print(f'[WARN] ranking diagnostics input unavailable: {type(exc).__name__}')
    ranked, lead, demoted = ranker(result, now)
    if captured is not None:
        try:
            inputs, identities = captured
            write_snapshot(path, {
                'schema': SCHEMA, 'ranking_time': now,
                'commit': os.environ.get('GITHUB_SHA', ''),
                'run_id': os.environ.get('GITHUB_RUN_ID', ''),
                'input': inputs, 'output': output_ids(ranked, identities),
                'demoted_counts': demoted,
            })
            print(f'[DEBUG] ranking diagnostics saved: {sum(map(len, inputs.values()))} articles')
        except Exception as exc:
            print(f'[WARN] ranking diagnostics output unavailable: {type(exc).__name__}')
    return ranked, lead, demoted


def replay(snapshot, rank_module=ranking, labels=None):
    """Re-run the active ranker using the exact saved clock and rank-relevant fields.

    Labels, if provided, are independently reviewed economic article IDs mapped
    to booleans (household how-to yes/no). A classifier cannot validate itself.
    """
    if snapshot.get('schema') != SCHEMA:
        raise ValueError('unsupported snapshot schema')
    rows = snapshot['input']
    if set(rows) != set(snapshot['output']):
        raise ValueError('snapshot category mismatch')
    result = {}
    identities = {}
    all_ids = set()
    for category, articles in rows.items():
        result[category] = []
        for row in articles:
            ident = row['id']
            if ident in all_ids:
                raise ValueError('duplicate diagnostic ID')
            all_ids.add(ident)
            article = {'title': row['title'], 'source': row['source'], 'ts': row['ts'],
                       'related': [{} for _ in range(row['related_count'])]}
            result[category].append(article)
            identities[id(article)] = ident
    classifier = getattr(rank_module, '_is_econ_home_article', None)
    targets = {identities[id(a)] for a in result.get('経済', []) if classifier and classifier(a)}
    off_topic = {identities[id(a)]
                 for c, arts in result.items() for a in arts
                 if rank_module.demote_off_topic(c, [a])[1]}
    ranked, _, demoted = rank_module.arrange_categories(result, snapshot['ranking_time'])
    after = output_ids(ranked, identities)
    report = {'schema': SCHEMA, 'snapshot_commit': snapshot.get('commit'),
              'snapshot_run_id': snapshot.get('run_id'), 'ranking_time': snapshot['ranking_time'],
              'classifier_available': classifier is not None, 'target_count': len(targets),
              'categories': {}, 'demoted_counts_before': snapshot['demoted_counts'],
              'demoted_counts_after': demoted}
    integrity = True
    for c, articles in rows.items():
        before = snapshot['output'][c]
        new = after.get(c, [])
        expected = {r['id'] for r in articles}
        missing = sorted(expected - set(new))
        extra = sorted(set(new) - expected)
        valid = (len(before) == len(expected) == len(set(before)) and set(before) == expected
                 and len(new) == len(expected) == len(set(new)) and not missing and not extra)
        integrity &= valid
        old_rank = {ident: i+1 for i, ident in enumerate(before)}
        new_rank = {ident: i+1 for i, ident in enumerate(new)}
        limit = DISPLAY_LIMITS.get(c, 7)
        report['categories'][c] = {
            'input_count': len(articles), 'output_count': len(new),
            'integrity': valid, 'missing': missing, 'extra': extra,
            'order_changed': before != new,
            'top_before': before[:limit], 'top_after': new[:limit],
            'articles': [{'id': r['id'], 'title': r['title'], 'source': r['source'],
                          'before_rank': old_rank.get(r['id']), 'after_rank': new_rank.get(r['id']),
                          'household_howto': r['id'] in targets if c == '経済' and classifier else None,
                          'off_topic': r['id'] in off_topic} for r in articles],
        }
    econ = after.get('経済', [])
    expected_suffix = set(econ[-len(targets):]) if targets else set()
    report['integrity'] = integrity and set(after) == set(rows)
    report['target_at_tail'] = (expected_suffix == targets) if targets else None
    report['target_in_top7'] = len(targets.intersection(econ[:7]))
    report['unrelated_category_order_changes'] = [c for c, v in report['categories'].items()
                                                  if c != '経済' and v['order_changed']]
    if labels is not None:
        econ_ids = {r['id'] for r in rows.get('経済', [])}
        if not set(labels) <= econ_ids or any(type(v) is not bool for v in labels.values()):
            raise ValueError('labels must map known economic article IDs to booleans')
        report['label_review'] = {
            'reviewed': len(labels), 'positive': sum(labels.values()),
            'negative': len(labels)-sum(labels.values()),
            'false_positive': sorted(k for k,v in labels.items() if not v and k in targets),
            'false_negative': sorted(k for k,v in labels.items() if v and k not in targets),
            'unreviewed_targets': sorted(targets-set(labels)),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--labels', type=Path, help='JSON mapping economic IDs to reviewed booleans')
    parser.add_argument('--require-target', action='store_true',
                        help='nonzero without classified targets, tail placement, and independent labels')
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text(encoding='utf-8'))
    labels = json.loads(args.labels.read_text(encoding='utf-8')) if args.labels else None
    report = replay(snapshot, labels=labels)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = report['integrity']
    if args.require_target:
        review = report.get('label_review', {})
        ok = (ok and report['target_count'] > 0 and report['target_at_tail']
              and review.get('positive', 0) > 0 and review.get('negative', 0) > 0
              and not review.get('false_positive', True) and not review.get('false_negative', True)
              and not review.get('unreviewed_targets', True))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
