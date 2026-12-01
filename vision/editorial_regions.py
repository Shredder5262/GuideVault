"""Geometry-first editorial blocks, independent of catalog and publication names.

Numbers and headings are paired within local geometry, never by flattened
reading order. Uncertain folios stay unresolved. No OCR or model calls here.
"""
import re
import statistics

MARKER = re.compile(r"(?i)\b(?:table of contents|contents|what['’]?s in this issue|inside this issue|in this issue)\b")
STAFF = re.compile(r'(?i)\b(?:publisher|editor.in.chief|assistant editors?|advertising|contributors|circulation|subscription|copyright|all rights(?: reserved)?|postmaster|published|staff|account executive|customer service|production)\b')
NUM = re.compile(r'^[\s:.,—–\-_=|]*([0-9]{1,3})[\s:.,—–\-_=|]*$')
INLINE = re.compile(r'^\s*(\d{1,3})\s*[.·…:–—-]+\s*(.+)$')
TRAIL = re.compile(r'^(.+?)\s+(?:[.·…—–-]+\s*)?(\d{1,3})[.]?$')
# Explicit editorial phrase embedded in a fused OCR line (e.g. masthead + TOC).
EMBED = re.compile(r'(?i)(?<!\d)(\d{1,3})[\s.,·…:–—-]+(?:[a-z]\s+-\s*)?([A-Z][A-Z0-9 &’\'-]{2,55}?)\s+pages?\s+(?:on|of|about)\s+(.+)$')


def role(t):
    if re.search(r'(?i)\b(?:tips|tricks|cheats|secrets|strategy|strategies|classified information|counselors.? corner)\b',t): return 'Strategy guide'
    if re.search(r'(?i)\b(?:reviews?)\b',t): return 'Game review'
    if re.search(r'(?i)\b(?:previews?|upcoming releases|future(?: play| releases| games)?|coming soon)\b',t): return 'Game preview'
    if re.search(r'(?i)\b(?:editorial|mail|letters|staff|subscri\w+|back issues|next issue)\b',t): return 'department'
    return 'Game feature / article'


def heading(t):
    t=t.strip(' |:.,—–-_=»®')
    if not 3<=len(t)<=85 or len(t.split())>10 or not re.search(r'[A-Za-z]{3}',t) or STAFF.search(t) or MARKER.search(t) or '©' in t: return ''
    if re.search(r'[!?;.]$',t) or re.match(r'(?i)^(?:the editors|we |you |our |this is |check out|look for|published|copyright|page\s)',t): return ''
    return t


def overlap(a,b):
    return max(0,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))


def center(r): return r[1]+r[3]/2


def page_records(p, source, total):
    rows=[r for r in p.get(source,[]) if len(r)>=5 and isinstance(r[0],str) and all(isinstance(v,(int,float)) for v in r[1:5]) and r[3]>0 and r[4]>0]
    if not rows:return []
    w,h=(p.get('layout_size') or [max(r[1]+r[3] for r in rows),max(r[2]+r[4] for r in rows)])[:2]
    if not w or not h:return []
    rows=[r for r in rows if r[2]<h*.965]
    if not rows:return []
    body=statistics.median(r[4] for r in rows)
    loc=[(int(m[1]),r) for r in rows if (m:=NUM.fullmatch(r[0])) and 1<=int(m[1])<=total*2+8]
    out=[]
    def add(n,t,r,number,method,desc='',loc_text=None):
        if not t or not 1<=n<=total*2+8:return
        out.append(dict(heading=t,printed_start=n,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[loc_text or number[0],r[0]],locator_box=list(number[1:5]),layout_method=method,layout_strategy='editorial_regions',section_role='article',coverage_role=role(t),region_structure=True,description_text=desc,description_evidence=[desc] if desc else [],department_heading=True))
    # A fused staff/editorial line cannot be split geometrically. Extract only
    # the explicit numbered editorial phrase and its literal inline description.
    for r in rows:
        m=EMBED.search(r[0]); t=heading(m[2]) if m else ''
        if m and t:add(int(m[1]),t,r,r,'embedded_editorial_locator',m[3],m[1]);continue
        m=INLINE.fullmatch(r[0]) or None
        if m and (t:=heading(m[2])):add(int(m[1]),t,r,r,'inline_locator');continue
        m=TRAIL.fullmatch(r[0])
        if m:
            raw=m[1]; suffix=re.search(r'[*»®]\s*([A-Z][A-Z &’\'-]+)$',raw)
            t=heading(suffix[1] if suffix else raw)
            if t and (t.upper()==t or re.search(r'[.·…—–-]{2,}',r[0])):add(int(m[2]),t,r,r,'trailing_locator')
    # Side-by-side numbers; above-heading numbers in repeated vertical lanes.
    proposals=[]
    for n,num in loc:
        for r in rows:
            t=heading(r[0]);
            if not t or r is num or NUM.fullmatch(r[0]):continue
            if TRAIL.fullmatch(r[0]) and not (t.upper()==t and re.search(r'[-—–]\s*$',r[0])):continue
            dy=r[2]-(num[2]+num[4]); cy=abs(r[2]+r[4]/2-num[2]-num[4]/2)
            gap=max(r[1]-num[1]-num[3],num[1]-r[1]-r[3]);
            if cy<=max(5,min(r[4],num[4])*.7) and -3<=gap<=w*.65:
                # Very wide OCR boxes containing a number are unreliable.
                if num[3]>w*.35 or r[4]<num[4]*.48 or r[4]>num[4]*2.2:continue
                if t!=t.upper() and len(t.split())>5 and not all(x[:1].isupper() or x.isdigit() or x.lower() in ('the','of','and','from','to','in','a','will','for') for x in t.split()):continue
                proposals.append((cy*3+gap*.12,n,num,r,t,'side_locator'))
            elif -2<=dy<=max(num[4]*1.15,body*2.1) and abs(center(r)-center(num))<=max(num[3],r[3])*.28 and num[4]>=r[4]*1.20 and t==t.upper():
                proposals.append((dy+abs(center(r)-center(num))*.15,n,num,r,t,'stacked_locator'))
    # A sparse OCR engine can merge a distant number into a wide blank box.
    # Accept only a single display heading on that baseline; otherwise leave it unresolved.
    for n,num in loc:
        if num[3]<=w*.35:continue
        peers=[r for r in rows if r is not num and (t:=heading(r[0])) and t==t.upper() and not TRAIL.fullmatch(r[0]) and r[4]>=body*.85 and abs(r[2]+r[4]/2-num[2]-num[4]/2)<=min(r[4],num[4])*.5 and overlap(r,num)>0]
        if len(peers)==1:
            r=peers[0];proposals.append((100,n,num,r,heading(r[0]),'wide_locator_baseline'))
    usedn=set();usedr=set()
    for _,n,num,r,t,method in sorted(proposals,key=lambda z:z[0]):
        if id(num) in usedn or id(r) in usedr or any(q['printed_start']==n and q['heading']==t for q in out):continue
        usedn.add(id(num));usedr.add(id(r));add(n,t,r,num,method)
    # A stacked heading must belong to a repeated centered-number lane.
    stacks=[r for r in out if r['layout_method']=='stacked_locator']
    out=[r for r in out if r['layout_method']!='stacked_locator' or sum(abs(center(['',*r['locator_box']])-center(['',*q['locator_box']]))<=w*.045 for q in stacks)>=2]
    sides=[r for r in out if r['layout_method']=='side_locator']
    for a in sides:
        b=['',*a['box']]; peers=[q for q in sides if abs(q['box'][0]-b[1])<=w*.018 and .75*b[4]<=q['box'][3]<=1.3*b[4]]
        if len(peers)<3:continue
        for r in rows:
            t=heading(r[0]);
            if not t or any(q['box']==list(r[1:5]) for q in out) or NUM.fullmatch(r[0]) or TRAIL.fullmatch(r[0]):continue
            if not min(q['box'][1] for q in peers)<r[2]<max(q['box'][1] for q in peers) or abs(r[1]-b[1])>w*.012 or not .75*b[4]<=r[4]<=1.3*b[4]:continue
            if not all(x[:1].isupper() or x[:1].isdigit() or x.lower() in ('the','of','and','from','to','in','a','will') for x in t.split()):continue
            if not re.search(r'(?i)\b(?:interview|conference|gallery|reactions?|releases?|reviews?|features?|news|preview)\b',t):continue
            out.append(dict(heading=t,printed_start=None,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[r[0]],locator_box=list(r[1:5]),layout_method='unlocated_editorial_heading',layout_strategy='editorial_regions',section_role='article',coverage_role=role(t),region_structure=True,description_text='',description_evidence=[],department_heading=True))
    # Bound each description by the next locator in the same physical lane.
    # Don't absorb the masthead or the neighbouring column. Never infer text
    # for merged OCR boxes: the live visual fallback may recover them later.
    for a in out:
        if a['layout_method'] in ('embedded_editorial_locator','unlocated_editorial_heading'):continue
        b=['',*a['box']]; lane_center=center(b)
        if a['layout_method']=='stacked_locator':
            lane_center=center(['',*a['locator_box']]); others=[center(['',*r['locator_box']]) for r in stacks if abs(center(['',*r['locator_box']])-lane_center)>w*.08]; half=min([abs(x-lane_center)*.48 for x in others]+[w*.23]); left,right=lane_center-half,lane_center+half
            same=lambda r: left<=center(r)<=right and r[1]>=left-w*.02 and r[1]+r[3]<=right+w*.02
        else:
            left=b[1]-w*.035; right=min(w,max(b[1]+b[3]+w*.12,b[1]+w*.33));same=lambda r:r[1]>=left and center(r)<=right and overlap(r,b)>0
        end=min([r['locator_box'][1] for r in out if r is not a and r['locator_box'][1]>b[2] and same(['',*r['box']])]+[h*.965])
        lines=[];last=b[2]+b[4]
        for r in sorted(rows,key=lambda r:(r[2],r[1])):
            if r[2]<last-2 or r[2]>=end or not same(r) or NUM.fullmatch(r[0]) or re.search(r'(?i)copyright|all rights reserved|postmaster|subscription rates',r[0]) or MARKER.search(r[0]):continue
            if r[2]-last>max(body*2.8,min(b[4],body*1.6)*1.8):break
            if r[4]>max(body*1.6,b[4]*1.15) or any(q is not a and q['box']==list(r[1:5]) for q in out):break
            lines.append(r[0]);last=r[2]+r[4]
        a['description_evidence']=lines;a['description_text']=' '.join(lines)
    return sorted(out,key=lambda r:(r['printed_start'] is None,r['printed_start'] or 0,r['box'][1],r['box'][0]))


# Repeated navigation bullets and explicit page labels are a separate structural
# signal, useful when a decorative contents masthead is unreadable. Require
# multiple independently printed locators; never infer missing numbers.
PAGE_LABEL = re.compile(r'(?i)\b(?:pg|page)\.?\s*(\d{1,3})(?!\d)')
BULLET = re.compile(r'^\s*[>»›•]+\s*')


def navigation_list(p, source, total):
    rows=[r for r in p.get(source,[]) if len(r)>=5 and isinstance(r[0],str) and all(isinstance(v,(int,float)) for v in r[1:5]) and r[3]>0 and r[4]>0]
    candidates=[]
    for r in rows:
        raw=r[0]; m=BULLET.match(raw)
        if not m: continue
        text=raw[m.end():]; loc=PAGE_LABEL.search(text)
        t=heading(re.split(r'[.·…]{2,}|[>»›•]|\b(?:pg|page)\.?\s*\d',text, maxsplit=1,flags=re.I)[0])
        if not t or not re.match(r'[A-Za-z]',t):continue
        n=int(loc[1]) if loc else None
        if n is not None and not p['page']<n<=total*2+8:n=None
        candidates.append(dict(heading=t,printed_start=n,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[raw],locator_box=list(r[1:5]),layout_method='explicit_navigation_bullet',layout_strategy='editorial_regions',section_role='article',coverage_role=role(t),region_structure=True,description_text='',description_evidence=[],department_heading=True))
    # A list of game names alone is not a TOC. Require repeated labelled
    # navigation, including at least three distinct locators, and a list lane.
    if len({int(m[1]) for r in rows if BULLET.match(r[0]) for m in PAGE_LABEL.finditer(r[0]) if p['page']<int(m[1])<=total*2+8})<3:return []
    if len(candidates)<6:return []
    width=(p.get('layout_size') or [1])[0]
    if sum(abs(r['box'][0]-statistics.median(q['box'][0] for q in candidates))<=width*.06 for r in candidates)<6:return []
    return candidates


def discover(pages,total,opening=24):
    result=[];prior=None
    for p in sorted(pages,key=lambda p:p['page']):
        if not 2<=p['page']<=opening:continue
        options=[]
        for source in ('layout_lines','cached_vision_lines'):
            nav=navigation_list(p,source,total)
            if nav:options.append(nav)
            rows=page_records(p,source,total)
            marker=any(MARKER.search(r[0]) and (len(r[0].split())<=8 or re.search(r"(?i)what['’]?s in this issue",r[0])) for r in p.get(source,[]) if r)
            distinct=len({r['printed_start'] for r in rows if r['printed_start'] is not None})
            continuation=prior==p['page']-1 and distinct>=3 and sum(r['coverage_role']!='department' for r in rows)>=2
            if (marker and distinct>=1) or continuation:options.append(rows)
        if options:
            best=max(options,key=lambda rs:(sum(r['printed_start'] is not None for r in rs),sum(len(r['description_text']) for r in rs),len(rs)))
            result.extend(best);prior=p['page']
    return result if len({r['printed_start'] for r in result if r['printed_start'] is not None})>=2 else []

# A quality check is deliberately independent of game names or catalog hits.
# Do not reject a legitimate title merely because it contains a generic word
# such as 'staff', 'production', or 'editor'. Require stronger masthead cues.
MASTHEAD_ROW = re.compile(r'(?i)\b(?:vice president|chief financial officer|editor.in.chief|advertising (?:director|manager|circulation|carculation)|circulation manager|fulfillment manager|production (?:director|coordinator)|national advertising|regional advertising|subscription (?:rate|information)|postmaster|all rights reserved|\bISSN\b|e-?mail\s*:|P\.?\s*O\.?\s*Box)\b')
ADDRESS_ROW = re.compile(r'(?i)(?:\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b)')
LEADER_NUMBER = re.compile(r'(?:[.·…]\s*){2,}\d{1,3}(?!\d)')


def quality_gate(records, pages, total):
    """Quarantine corrupted navigation, and report weak/continuation pages.

    This is a structural check, not a completeness or accuracy score. A page
    with mostly fused rows is not safe as a navigation source. Independent
    clean regions can survive even when legacy flattened rows are quarantined.
    """
    by_page = {}
    for r in records:
        by_page.setdefault(r['contents_digital_page'], []).append(r)
    accepted, rejected, weak = [], [], set()
    for n, rows in by_page.items():
        assessments = []
        for r in rows:
            t = r.get('heading', '')
            reasons = []
            if MASTHEAD_ROW.search(t) or ADDRESS_ROW.search(t): reasons.append('masthead_or_contact')
            if LEADER_NUMBER.search(t): reasons.append('embedded_secondary_locator')
            if re.search(r'(?i)\b(?:subscription|publishing)\b.{0,35}\b(?:inc|address|rate|information)\b', t): reasons.append('publishing_information')
            assessments.append((r, reasons))
        bad = sum(bool(v) for _, v in assessments)
        compromised = bad >= 2 and bad * 2 >= len(rows)
        for r, reasons in assessments:
            if compromised and not r.get('region_structure') and not reasons:
                reasons = ['contaminated_legacy_page']
            if reasons:
                rejected.append(dict(page=n, heading=r.get('heading'), printed_start=r.get('printed_start'), reasons=reasons))
                weak.add(n)
            else: accepted.append(r)
    # A nearby page is a recovery lead, not an automatically accepted TOC.
    # Require multiple distinct explicit or trailing distant printed locators
    # plus a section cue (features/reviews/tips/etc.), or an explicit marker.
    continuations = set()
    for p in pages:
        n = p['page']
        if n in by_page or not any(abs(n-k)==1 for k in by_page): continue
        lines = [r[0] for r in p.get('layout_lines',[]) + p.get('cached_vision_lines',[]) if r and isinstance(r[0],str)]
        if any(MARKER.search(t) and len(t.split())<=7 for t in lines):
            continuations.add(n); continue
        locs = set()
        for t in lines:
            for m in re.finditer(r'(?i)(?:\b(?:pg|page)\.?\s*(\d{1,3})\b|\s(\d{1,3})[.]?$)',t):
                value=int(m[1] or m[2])
                if n+5<=value<=total*2+8:locs.add(value)
        if len(locs)>=2 and any(re.search(r'(?i)\b(?:features?|reviews?|previews?|tips|codes|strategies|how to|special report)\b',t) and len(t.split())<=8 for t in lines):
            continuations.add(n)
    return accepted, dict(status='needs_recovery' if weak or continuations else 'structurally_clean' if accepted else 'no_contents',
        input_records=len(records),accepted_records=len(accepted),rejected_records=rejected,
        weak_pages=sorted(weak),continuation_candidates=sorted(continuations),
        note='Structural quality checks only; accepted rows are not proof of complete or correct contents.')
