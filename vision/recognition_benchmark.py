#!/usr/bin/env python3
"""Read-only GuideVault recognition benchmark; human truth is never inferred from predictions."""
import argparse
import json
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

import content_intelligence as ci

SCHEMA = 'guidevault-recognition-benchmark-v1'
KEY = re.compile(r'[0-9a-f]{64}/[0-9a-f]{64}')


def normalize(value):
    # Normalize typography, not game identities, digits, prefixes or sequels.
    value = unicodedata.normalize('NFKC', value).casefold().replace('&', ' and ')
    return ' '.join(re.findall(r'[^\W_]+', value, re.UNICODE))


def valid_report(report, key):
    if not KEY.fullmatch(key) or report.get('document_key') != key or report.get('source_fingerprint') != key.split('/')[1]:
        raise ValueError('Published report identity mismatch')
    if not report.get('complete_index_discovery'):
        plan=report.get('reading_plan',{}); selected=plan.get('selected_pages',[]); deferred=plan.get('deferred_pages',[]); total=report.get('total_pages',0)
        if not (report.get('complete_planned_discovery') and report.get('validated_index_pages')==total and selected and deferred and sorted(selected+deferred)==list(range(1,total+1)) and report.get('searched_pages')==selected):
            raise ValueError('Published report is not a completed reading plan')


def list_cases(root, title=''):
    for p in sorted((root/'content-intelligence-results/managed').glob('*/*/magazine-review.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        key = '/'.join(p.parts[-3:-1])
        try:
            report = ci.read(p); valid_report(report, key)
        except (ValueError, OSError, TypeError):
            continue
        if title.casefold() in report.get('label', '').casefold():
            yield {'key':key, 'label':report.get('label'), 'engine':report.get('engine_revision'), 'pages':report.get('total_pages')}


def capture(root, key, partition):
    if not KEY.fullmatch(key): raise ValueError('Use an exact document key from list')
    if partition not in ('development', 'holdout'): raise ValueError('Invalid partition')
    target = root/'content-intelligence-results/managed'/key
    report = ci.read(target/'magazine-review.json'); valid_report(report, key)
    evidence = None; diagnostics = {}; provenance = 'persistent_index'
    # Never attach diagnostics from a failed or unrelated run. Require the exact published report.
    for p in sorted(target.glob('runs/*/gv-ci-catalog-*/magazine-review.json'), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            if ci.read(p) != report: continue
            source = ci.read(p.parent/'magazine-evidence.json')
            if source.get('source_fingerprint') != report['source_fingerprint']: continue
        except (OSError, ValueError, TypeError):
            continue
        evidence = source; provenance = 'matching_published_run'
        for name in ('layout-discovery.json','toc-recovery.json','visual-toc.json','toc-row-recovery.json','article-vision.json'):
            f = p.parent/name
            if f.exists():
                d = ci.read(f)
                if d.get('source_fingerprint') == report['source_fingerprint']: diagnostics[name] = d
        break
    if evidence is None:
        m,pages = ci.load_pages(root/'document-index/v8.0-phase1'/key)
        if m['fingerprint'] != report['source_fingerprint']: raise ValueError('Index fingerprint mismatch')
        evidence = {'source_fingerprint':m['fingerprint'],'total_pages':len(pages),'source_pages':pages}
    if evidence.get('total_pages') != report['total_pages'] or [p.get('page') for p in evidence['source_pages']] != list(range(1,report['total_pages']+1)):
        raise ValueError('Evidence page count or order mismatch')
    return {'schema':SCHEMA,'document_key':key,'partition':partition,'engine_revision':report.get('engine_revision'),
            'label':report['label'],'evidence_provenance':provenance,'report':report,'evidence':evidence,'diagnostics':diagnostics}


def truth_template(case):
    return {'schema':SCHEMA,'document_key':case['document_key'],'partition':case['partition'],
            'verified':False,'verification_note':'Replace with independently checked source pages. Null means not assessed; [] means verified absent.',
            'toc_pages':None,'categories':None,'entries':None,'games':None}


def counts(pred, gold):
    pred, gold = Counter(pred), Counter(gold)
    tp = sum((pred & gold).values()); fp = sum((pred-gold).values()); fn = sum((gold-pred).values())
    return {'correct':tp,'false_positive':fp,'missed':fn,'precision':round(tp/(tp+fp),4) if tp+fp else None,
            'recall':round(tp/(tp+fn),4) if tp+fn else None}


def score(case, truth):
    key = case['document_key']; report = case['report']; valid_report(report,key)
    if case.get('schema') != SCHEMA or truth.get('schema') != SCHEMA or truth.get('document_key') != key or truth.get('partition') != case.get('partition'):
        raise ValueError('Truth/capture identity, schema or partition mismatch')
    if truth.get('verified') is not True or not truth.get('verification_note','').strip():
        raise ValueError('Independently verify truth before scoring')
    def row_key(row): return (normalize(row.get('parent_heading') or ''),normalize(row['heading']))
    def gold_key(row): return (normalize(row.get('section') or ''),normalize(row['title']))
    def stage(rows):
        if rows is None: return None
        out = {}; gold = truth.get('entries')
        entries = [r for r in rows if r.get('section_role')!='category']; readable = [r for r in entries if not r.get('heading_unverified')]
        if truth.get('toc_pages') is not None:
            out['toc_pages'] = counts(set(r['contents_digital_page'] for r in rows),set(truth['toc_pages']))
        if truth.get('categories') is not None:
            out['categories'] = counts([normalize(r['heading']) for r in rows if r.get('section_role')=='category'],[normalize(t) for t in truth['categories']])
        if gold is not None:
            out['entry_titles'] = counts([row_key(r) for r in readable],[gold_key(r) for r in gold])
            # Unreadable titles count as misses, and independently evaluate folios.
            out['unreadable_entries'] = len(entries)-len(readable)
            out['entry_count'] = len(entries)
            if all('printed_page' in r for r in gold):
                out['printed_folios'] = counts([(normalize(r.get('parent_heading') or ''),r['printed_start']) for r in entries if r.get('printed_start') is not None],[(normalize(r.get('section') or ''),r['printed_page']) for r in gold if r['printed_page'] is not None])
                out['title_and_printed_page'] = counts([(*row_key(r),r.get('printed_start')) for r in readable],[(*gold_key(r),r['printed_page']) for r in gold])
            if all('digital_page' in r for r in gold):
                out['title_and_digital_page'] = counts([(*row_key(r),r.get('digital_start',{}).get('digital')) for r in readable],[(*gold_key(r),r['digital_page']) for r in gold])
        return out
    result = {'label':case['label'],'partition':case['partition'],'engine_revision':case.get('engine_revision'),
              'structural_recognition':stage(report.get('structural_contents')),'final_recognition':stage(report.get('printed_contents',[])),
              'game_matches':None,'analysis_seconds':report.get('analysis_seconds')}
    if truth.get('games') is not None:
        # Only supply games when the expected set is exhaustive for the entire issue.
        identity = lambda g:(normalize(g['title']),normalize(g['platform']))
        result['game_matches'] = counts([identity(g) for g in report.get('games',[])],[identity(g) for g in truth['games']])
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--root',type=Path,default=Path(os.environ.get('GUIDEVAULT_DATA','/data')))
    sub=ap.add_subparsers(dest='command',required=True)
    ls=sub.add_parser('list'); ls.add_argument('--title',default='')
    cap=sub.add_parser('capture');cap.add_argument('--key',required=True);cap.add_argument('--partition',choices=['development','holdout'],required=True)
    template=sub.add_parser('truth-template');template.add_argument('--capture',type=Path,required=True)
    sc=sub.add_parser('score');sc.add_argument('--capture',type=Path,required=True);sc.add_argument('--truth',type=Path,required=True)
    a=ap.parse_args()
    if a.command=='list':result=list(list_cases(a.root,a.title))
    elif a.command=='capture':result=capture(a.root,a.key,a.partition)
    elif a.command=='truth-template':result=truth_template(ci.read(a.capture))
    else:result=score(ci.read(a.capture),ci.read(a.truth))
    print(json.dumps(result,ensure_ascii=True,indent=2))

if __name__=='__main__':main()
