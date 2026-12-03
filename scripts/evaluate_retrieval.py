"""Reproducible page-retrieval metrics, not model answer-accuracy scores."""
import argparse
import json
from pathlib import Path
import statistics
import sys
import time

import paper_bm25
from library_paths import INDEX
from paper_search_index import search_cache


def validate_cases(cases):
    identifiers, document_splits = set(), {}
    if not cases:
        raise ValueError('The evaluation needs at least one case.')
    for case in cases:
        if case.get('id') in identifiers or not case.get('id') or not case.get('query'):
            raise ValueError('Each case needs a unique id and a nonempty query.')
        identifiers.add(case['id'])
        if case.get('split') not in ['dev', 'test'] or not isinstance(case.get('answerable'), bool):
            raise ValueError('Cases need split=dev/test and an explicit answerable boolean.')
        if case['answerable'] != bool(case.get('gold')):
            raise ValueError('Answerable cases need gold locations; negative cases must have an empty gold list.')
        for gold in case.get('gold', []):
            unit = gold.get('pdf_page') or gold.get('content_unit')
            if not gold.get('paper') or not isinstance(unit, int) or unit < 1:
                raise ValueError('Gold locations need a document ID and positive source unit.')
            if 'char_start' in gold or 'char_end' in gold:
                if not isinstance(gold.get('char_start'),int) or not isinstance(gold.get('char_end'),int) or not 0 <= gold['char_start'] < gold['char_end']:
                    raise ValueError('Gold offsets need 0 <= char_start < char_end.')
        documents = {gold['paper'] for gold in case.get('gold', [])} | set(case.get('scope', []))
        for identifier in documents:
            previous = document_splits.setdefault(identifier, case['split'])
            if previous != case['split']:
                raise ValueError('Document overlap between dev and test split.')


def metrics(rows, k):
    positive = [row for row in rows if row['answerable']]
    negative = [row for row in rows if not row['answerable']]
    return {'cases': len(rows), 'answerable_cases': len(positive), 'negative_cases': len(negative), 'k': k,
            'hit_at_1': sum(row['rank'] == 1 for row in positive) / len(positive) if positive else None,
            'hit_at_k': sum(row['rank'] is not None and row['rank'] <= k for row in positive) / len(positive) if positive else None,
            'mrr_at_k': sum(1 / row['rank'] for row in positive if row['rank'] is not None and row['rank'] <= k) / len(positive) if positive else None,
            'document_hit_at_k': sum(row['document_hit'] for row in positive) / len(positive) if positive else None,
            'negative_no_hit_rate': sum(row['matched'] == 0 for row in negative) / len(negative) if negative else None,
            'mean_gold_coverage': statistics.mean(row.get('gold_coverage',0) for row in positive) if positive else None,
            'mean_source_units': statistics.mean(row.get('source_units',0) for row in rows) if rows else None,
            'median_latency_ms': statistics.median(row['latency_ms'] for row in rows) if rows else None}


def matches_gold(hit, gold):
    if hit['paper'] != gold['paper']:
        return False
    spans = hit.get('spans') or [hit]
    for span in spans:
        if (span.get('pdf_page'),span.get('content_unit')) != (gold.get('pdf_page'),gold.get('content_unit')):
            continue
        if 'char_start' not in gold:
            return True
        if span.get('char_start',-1) <= gold['char_start'] and span.get('char_end',-1) >= gold['char_end']:
            return True
    return False


def evaluate(index, cases, k=3, split='test', granularity='page'):
    validate_cases(cases)
    results = []
    for mode in ['fixed_document', 'full_catalog']:
        for expansion in ['literal', 'aliases']:
            rows = []
            for case in cases:
                if case['split'] != split:
                    continue
                if mode == 'fixed_document' and not case.get('scope'):
                    continue
                start = time.perf_counter()
                if expansion == 'aliases':
                    _, groups = paper_bm25.expand(case['query'])
                else:
                    groups = [(word,) for word in case['query'].split()]
                clauses = paper_bm25.make_clauses(groups)
                found = search_cache(index, clauses, case['scope'] if mode == 'fixed_document' else None, k,granularity)
                expected = {(gold['paper'], gold.get('pdf_page'), gold.get('content_unit')) for gold in case['gold']}
                keys = [(hit['paper'], hit.get('pdf_page'), hit.get('content_unit')) for hit in found['results']]
                rank = next((i for i, hit in enumerate(found['results'],1) if any(matches_gold(hit,gold) for gold in case['gold'])),None)
                source_units = {(hit['paper'],span.get('pdf_page'),span.get('content_unit'))
                                for hit in found['results'] for span in hit.get('spans',[hit])}
                rows.append({'id': case['id'], 'answerable': case['answerable'], 'rank': rank,
                             'matched': found['matched'], 'match_mode': found['match_mode'],
                             'document_hit': bool({key[0] for key in keys} & {key[0] for key in expected}),
                             'source_units':len(source_units),
                             'gold_coverage':sum(any(matches_gold(hit,gold) for hit in found['results']) for gold in case['gold']) / len(case['gold']) if case['gold'] else None,
                             'latency_ms': round((time.perf_counter() - start) * 1000, 3),
                             'locations': [{'paper':hit['paper'],'pdf_page':hit.get('pdf_page'),
                                            'content_unit':hit.get('content_unit'),'unit_id':hit.get('unit_id'),
                                            'spans':hit.get('spans',[])} for hit in found['results']]})
            results.append({'mode': mode, 'terms': expansion, 'metrics': metrics(rows, k), 'cases': rows})
    return {'split': split, 'granularity':granularity, 'results': results,
            'limitations': 'Retrieval only. Hit@K means at least one labeled location was retrieved, not all evidence. '
                            'Negative no-hit rate is not answer refusal accuracy. Synthetic results do not estimate real-corpus quality.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--split', choices=['dev', 'test'], default='test')
    parser.add_argument('--limit', type=int, choices=range(1, 21), default=3)
    parser.add_argument('--granularity',choices=['page','passage','section'],default='page')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        value = json.loads(args.cases.read_text(encoding='utf-8'))
        result = evaluate(INDEX, value['cases'] if isinstance(value, dict) else value, args.limit, args.split,args.granularity)
        result['dataset'] = value.get('description') if isinstance(value, dict) else None
        if args.output:
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({**result, 'results': [{k: v for k, v in row.items() if k != 'cases'} for row in result['results']]}, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, KeyError, OSError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
