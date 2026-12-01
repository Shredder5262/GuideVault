"""Catalog-independent, conservative contents-first reading plan.

A planned scan is not exhaustive coverage. Keep unknown sections and all
unmapped material eligible; omit only bounded, already identified review/
preview continuation pages. Never infer a printed-to-digital page offset here.
"""
import re
from collections import defaultdict


def mapped(row, total):
    n = (row.get('digital_start') or {}).get('digital')
    return n if type(n) is int and 1 <= n <= total else None


def plan_reading(contents, total, opening=10):
    front = set(range(1, min(opening, total) + 1))
    rows = [r for r in contents if r.get('section_role') != 'category']
    toc = sorted({r['contents_digital_page'] for r in contents
                  if type(r.get('contents_digital_page')) is int and 1 <= r['contents_digital_page'] <= total})
    front.update(toc)
    groups = defaultdict(list)
    for r in rows:
        n = mapped(r, total)
        if n is not None:
            groups[n].append(r)
    starts = sorted(groups)
    reasons = {n: 'opening / contents' if n in front else 'unmapped or additional editorial coverage' for n in range(1, total + 1)}
    skipped = set()
    ranges = []
    # Avoid optimizing a weak or incomplete TOC. Never use a generic directory
    # entry to suppress pages. Unnumbered summaries retain full fallback.
    reliable = len(starts) >= 4 and bool(rows) and sum(mapped(r, total) is not None for r in rows) / len(rows) >= .75
    for start, end in zip(starts, starts[1:]):
        group = groups[start]
        next_group = groups[end]
        headings = [str(r.get('heading', '')) for r in group]
        review = all(r.get('section_role') == 'article' and r.get('coverage_role') in ('Game review', 'Game preview') and not r.get('heading_unverified') and not r.get('department_heading') and not r.get('unnumbered_summary') and not re.search(r'(?i)\b(?:intro(?:duction)?|index|round.?up|directory|reviews?|previews?|news|tips|cheats|guides?|features?|special)\b', str(r.get('heading', ''))) for r in group)
        # A missing folio between these starts could be another article.
        folios = [r.get('printed_start') for r in group + next_group]
        numeric = all(type(n) is int for n in folios)
        unknown = any(mapped(r,total) is None and (type(r.get('printed_start')) is not int or (numeric and min(folios) <= r['printed_start'] <= max(folios))) for r in rows)
        # Keep both the start and the following page. Long spans are suspicious
        # and may contain unlisted editorial content, so retain them in full.
        selective = reliable and review and numeric and not unknown and 2 < end-start <= 8 and not any(n in front for n in range(start,end))
        reason = 'named review / preview; verify opening pages' if selective else 'section or uncertain interval; read all pages'
        for n in range(start,end):
            if n not in front: reasons[n] = reason
        if selective:
            skipped.update(range(start+2,end))
        ranges.append({'start':start,'end_exclusive':end,'headings':headings,'strategy':'verify_start' if selective else 'deep_section','pages':list(range(start,min(end,start+2))) if selective else list(range(start,end))})
    if starts:
        ranges.append({'start':starts[-1],'end_exclusive':total+1,'headings':[str(r.get('heading','')) for r in groups[starts[-1]]],'strategy':'deep_section','pages':list(range(starts[-1],total+1))})
    selected = sorted(set(range(1,total+1))-skipped)
    # Opening pages, explicitly mapped starts, and then section pages. Never
    # use priority to silently publish a timed-out partial scan.
    # A mapped editorial block is a reading task. Prioritize its bounded
    # section pages ahead of unclassified pages; never skip unknown material.
    priority=set()
    for r in ranges:
        entries=groups[r['start']]
        if any(q.get('region_structure') and q.get('coverage_role') in ('Game feature / article','Game review','Game preview','Strategy guide','Walkthrough') for q in entries):
            # Last interval has no observed end: do not label the whole tail.
            if r['start']!=starts[-1]:priority.update(r['pages'])
    order = sorted(selected, key=lambda n:(0 if n in front else 1 if n in groups else 2 if n in priority else 3,n))
    return {'mode':'toc_guided' if skipped else 'full_fallback' if not contents or not reliable else 'toc_guided_full',
            'opening_pages':sorted(front),'contents_pages':toc,'mapped_starts':starts,
            'selected_pages':order,'deferred_pages':sorted(skipped),'ranges':ranges,
            'exhaustive_page_search':not bool(skipped),'total_pages':total,
            'note':'Only bounded named review/preview continuations may be deferred; omitted pages are not evidence of absent coverage.'}
