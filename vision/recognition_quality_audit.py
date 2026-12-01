#!/usr/bin/env python3
"""Audit exported GuideVault diagnostics offline; no model, catalog or server required.
Structural flags are not ground truth. Use recognition_benchmark.py score with
independently verified truth to measure actual accuracy.
"""
import argparse
import json
from pathlib import Path
from editorial_regions import quality_gate


def audit(paths):
    selected={}; errors=[]
    for path in paths:
        try:
            data=json.loads(path.read_text(encoding='utf-8-sig'))
            for m in data['magazines']:
                report=m['report']; evidence=m['evidence']; key=m['document_key']
                if report['document_key']!=key or report['source_fingerprint']!=evidence['source_fingerprint'] or key.split('/')[-1]!=evidence['source_fingerprint']:
                    raise ValueError('report/evidence identity mismatch')
                pages=evidence['source_pages']; total=report['total_pages']
                if [p['page'] for p in pages]!=list(range(1,total+1)):raise ValueError('incomplete evidence')
                stamp=m.get('report_modified_at','')
                if key not in selected or stamp>selected[key][0]:selected[key]=(stamp,m)
        except (OSError,ValueError,KeyError,TypeError) as ex:errors.append(dict(file=str(path),error=str(ex)))
    cases=[]
    for _,m in sorted(selected.values(),key=lambda v:v[1]['label']):
        r=m['report'];p=m['evidence']['source_pages'];clean,q=quality_gate(r.get('structural_contents',r.get('printed_contents',[])),p,r['total_pages'])
        cases.append(dict(label=m['label'],document_key=m['document_key'],engine=m.get('report_engine'),analysis_seconds=r.get('analysis_seconds'),proposed_games=len(r.get('games',[])),quality=q,selected_pages=len(r.get('reading_plan',{}).get('selected_pages',[])),deferred_pages=len(r.get('reading_plan',{}).get('deferred_pages',[]))))
    return dict(schema='guidevault-recognition-quality-audit-v1',cases=cases,errors=errors,note='Latest report per document; structural checks only, not measured recognition accuracy.')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('exports',nargs='+',type=Path);a=ap.parse_args()
    result=audit(a.exports);print(json.dumps(result,ensure_ascii=True,indent=2));raise SystemExit(0 if result['cases'] and not result['errors'] else 1)
