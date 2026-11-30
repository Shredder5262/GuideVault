"""Catalog-independent discovery of dense numbered editorial list regions.

Only proposes structural evidence. No known magazine names or title vocabulary.
"""
import csv
import io
import re
import statistics
import time
import subprocess
from pathlib import Path


def normalize_image(image):
    from PIL import ImageChops, ImageOps
    image=ImageOps.exif_transpose(image).convert('RGB')
    scale=min(2.0, 2200/max(image.size))
    if scale!=1:
        image=image.resize(tuple(max(1,round(n*scale)) for n in image.size))
    r,g,b=image.split()
    hi=ImageChops.lighter(ImageChops.lighter(r,g),b)
    lo=ImageChops.darker(ImageChops.darker(r,g),b)
    # Preserve both black and white lettering on saturated backgrounds.
    return ImageChops.darker(hi.point(lambda v:0 if v<110 else 255),lo.point(lambda v:0 if v>180 else 255))


def words_from_tsv(tsv):
    words=[]
    for r in csv.DictReader(io.StringIO(tsv),delimiter='\t'):
        if r.get('level')!='5' or not (r.get('text') or '').strip():continue
        try:
            confidence=float(r['conf']); box=tuple(int(r[k]) for k in ('left','top','width','height'))
            if confidence<20 or min(box[2:])<=0:continue
        except (ValueError,KeyError,TypeError):continue
        words.append(dict(text=r['text'].strip(),box=box,confidence=confidence,line=tuple(r[k] for k in ('block_num','par_num','line_num'))))
    return words


def locator_lanes(words,size,total):
    """Find repeated right edges and line rhythm, independent of text meaning."""
    w,h=size; groups=[]
    numbers=[(r,int(r['text'])) for r in words if re.fullmatch(r'\d{1,3}',r['text']) and 1<=int(r['text'])<=total*2+8]
    for r,n in sorted(numbers,key=lambda q:q[0]['box'][0]+q[0]['box'][2]):
        x,y,rw,rh=r['box'];edge=x+rw
        g=next((g for g in groups if abs(edge-statistics.median(z[0]['box'][0]+z[0]['box'][2] for z in g))<=w*.018),None)
        if g is None:groups.append([(r,n)])
        else:g.append((r,n))
    lanes=[]
    for g in groups:
        g.sort(key=lambda z:z[0]['box'][1]); height=statistics.median(z[0]['box'][3] for z in g)
        if len(g)<8 or height< h*.004:continue
        # Remove overprinted/small numeric noise, then keep monotonic runs with
        # repeated folios allowed. A directory can have two reviews on one page.
        g=[z for z in g if .60*height<=z[0]['box'][3]<=1.65*height]
        if len(g)<8:continue
        runs=[[]]
        for z in g:
            if runs[-1] and (z[1]<runs[-1][-1][1] or z[1]-runs[-1][-1][1]>12 or z[0]['box'][1]-runs[-1][-1][0]['box'][1]>h*.13):runs.append([])
            runs[-1].append(z)
        run=max(runs,key=len)
        if len(run)<8 or len({n for _,n in run})<5:continue
        gaps=[b[0]['box'][1]-a[0]['box'][1] for a,b in zip(run,run[1:]) if b[0]['box'][1]-a[0]['box'][1]>height*.6]
        if len(gaps)<6:continue
        step=statistics.median(gaps)
        if step<height*.9 or step>height*5 or sum(abs(g/step-round(g/step))<.23 for g in gaps)<len(gaps)*.70:continue
        edge=statistics.median(r['box'][0]+r['box'][2] for r,_ in run)
        lanes.append(dict(edge=edge,step=step,height=height,anchors=run))
    lanes.sort(key=lambda q:q['edge'])
    out=[]
    for i,lane in enumerate(lanes):
        edge=lane['edge']; height=lane['height']; step=lane['step']; run=lane['anchors']
        previous=lanes[i-1]['edge'] if i else 0
        lefts=[]
        for anchor,n in run:
            ax,ay,aw,ah=anchor['box']; cy=ay+ah/2
            candidates=[r['box'][0] for r in words if previous+w*.012<r['box'][0]<ax-w*.04 and abs(r['box'][1]+r['box'][3]/2-cy)<=height*.8 and re.search(r'[A-Za-z]{2}',r['text']) and .5*height<=r['box'][3]<=height*2]
            if candidates:lefts.append(min(candidates))
        if len(lefts)<len(run)*.55:continue
        lefts.sort(); left=lefts[int((len(lefts)-1)*.20)]
        if edge-left<w*.10:continue
        box=(max(0,round(left-height*.8)),max(0,round(run[0][0]['box'][1]-step*3.2)),min(w,round(edge+height*.8)),min(h,round(run[-1][0]['box'][1]+step*1.5)))
        out.append(dict(box=box,anchors=[dict(page=n,box=r['box'],confidence=r['confidence']) for r,n in run],step=step))
    return out


def read_lane(words, lane, page, size, target, total):
    """Read lines within a detected column; never deduplicate by folio."""
    x,y,_,_=lane['box']; lines={}
    for r in words:lines.setdefault(r['line'],[]).append(r)
    rows=[]; sx,sy=target[0]/size[0],target[1]/size[1]
    for line in lines.values():
        line.sort(key=lambda r:r['box'][0]); raw=' '.join(r['text'] for r in line)
        m=re.fullmatch(r"(.+?)\s*(?:[.·…]\s*){2,}\s*(\d{1,3})\s*",raw)
        if not m:continue
        title=m[1].strip(' .:*-'); title=re.split(r'(?:[.·…]\s*){2,}',title,maxsplit=1)[0].strip(); n=int(m[2]);
        if not 1<=n<=total*2+8 or not re.search(r'[A-Za-z]',title) or len(title)>100 or len(title.split())>14:continue
        bx=min(r['box'][0] for r in line)+x; by=min(r['box'][1] for r in line)+y
        right=max(r['box'][0]+r['box'][2] for r in line)+x; bottom=max(r['box'][1]+r['box'][3] for r in line)+y
        if right<lane['box'][2]-(lane['box'][2]-x)*.22:continue
        # Conflicting independently read folio: leave this row out rather than invent a number.
        near=[a for a in lane['anchors'] if abs(a['box'][1]+a['box'][3]/2-(by+bottom)/2)<=lane['step']*.35]
        if near and any(a['page']!=n for a in near):continue
        rows.append(dict(heading=title,printed_start=n,contents_digital_page=page,source='independent_layout_ocr',box=[round(bx*sx),round(by*sy),max(1,round((right-bx)*sx)),max(1,round((bottom-by)*sy))],locator_evidence=[raw],layout_method='aligned_locator_column',section_role='article',coverage_role='Game review',numbered_structure=True,heading_unverified=False))
    rows.sort(key=lambda r:r['box'][1]); result=[]
    for i,r in enumerate(rows):
        n=r['printed_start']; before=rows[i-1]['printed_start'] if i else None; after=rows[i+1]['printed_start'] if i+1<len(rows) else None
        if (before is not None and after is not None and before<=after and not before<=n<=after):continue
        result.append(r)
    # A commercial price list or table of statistics is not automatically a TOC.
    if len(result)<7 or len({r['printed_start'] for r in result})<5 or sum(a['printed_start']<=b['printed_start'] for a,b in zip(result,result[1:]))<.9*(len(result)-1):return []
    return result


def discover_page(image,page,target,total,tmp,deadline):
    mask=normalize_image(image); path=Path(tmp)/'layout-page.png'; mask.save(path)
    def ocr(p,psm):
        remaining=deadline-time.monotonic()
        if remaining<.5:raise TimeoutError('layout budget reached')
        return words_from_tsv(subprocess.run(['tesseract',str(p),'stdout','--psm',str(psm),'tsv'],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=min(10,remaining),check=True).stdout)
    words=ocr(path,11); lanes=locator_lanes(words,mask.size,total); result=[]
    for i,lane in enumerate(lanes[:4]):
        p=Path(tmp)/f'layout-column-{i}.png'; mask.crop(lane['box']).save(p)
        rows=read_lane(ocr(p,6),lane,page,mask.size,target,total)
        result.append(dict(box=lane['box'],anchors=lane['anchors'],rows=rows))
    return result


def candidate_pages(pages):
    scored=[]
    for p in pages:
        n=p['page']
        if not 2<=n<=12:continue
        lines=[r[0] for r in p.get('layout_lines',[]) if len(r)>=5]
        loc=sum(bool(re.search(r'\d{1,3}\W*$',t)) for t in lines)
        dots=sum(bool(re.search(r'(?:[.·…]\s*){2,}',t)) for t in lines)
        # An explicit heading helps but is not required; rank structural clues.
        explicit=bool(re.search(r'(?im)^\s*(?:table of )?contents\s*$',p.get('text','')))
        scored.append((min(loc,25)*2+min(dots,12)+20*explicit+max(0,7-n),n))
    return [n for _,n in sorted(scored,key=lambda q:(-q[0],q[1]))[:4]]


def validated_columns(observations):
    """Accept only mutually supporting columns across an early adjacent spread.

    No isolated price/directory column is sufficient. This is a structural
    candidate, not proof of game identity or actual article coverage.
    """
    lanes=[]
    for obs in observations:
        for region in obs.get('regions',[]):
            rows=region['rows']
            if len(rows)<7:continue
            ns=[r['printed_start'] for r in rows]
            if min(ns)<=obs['page'] or max(ns)-min(ns)<4:continue
            lanes.append((obs['page'],region['box'][0],rows,min(ns),max(ns)))
    lanes.sort(key=lambda v:(v[0],v[1])); accepted=set()
    for i,a in enumerate(lanes):
        for j,b in enumerate(lanes[i+1:],i+1):
            if b[0]-a[0] not in (0,1) or not 0<=b[3]-a[4]<=8:continue
            # Cross-page continuation is strong evidence for a dense contents
            # spread; no automatic acceptance of a one-page alphabetical list.
            if b[0]==a[0]:continue
            accepted.update((i,j))
    if not accepted:return []
    # Extend only to neighboring non-overlapping columns on those same pages.
    changed=True
    while changed:
        changed=False
        for i,a in enumerate(lanes):
            if i in accepted:continue
            for j in list(accepted):
                b=lanes[j]
                if a[0]==b[0] and (0<=b[3]-a[4]<=8 or 0<=a[3]-b[4]<=8):accepted.add(i);changed=True;break
    return [r for i,lane in enumerate(lanes) if i in accepted for r in lane[2]]


def corroborate(rows,pages,total):
    """A numeric list alone is insufficient: verify destinations independently."""
    import unicodedata
    from collections import defaultdict
    def norm(t):return ' '.join(re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',t).casefold()))
    body={p['page']:norm(p.get('text','')) for p in pages}
    def hit(title,n):
        key=norm(title)
        return bool(len(key)>=4 and re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',body.get(n,'')))
    offsets=defaultdict(list)
    for r in rows:
        n=r['printed_start']
        if len(norm(r['heading']).split())<2:continue
        for off in range(-3,4):
            if n+off>r['contents_digital_page'] and hit(r['heading'],n+off):offsets[off].append((n,n+off))
    if not offsets:return []
    ranked=sorted(offsets.items(),key=lambda z:len(set(z[1])),reverse=True); off,support=ranked[0]; support=sorted(set(support))
    if len(support)<max(5,len(rows)*.20) or (len(ranked)>1 and len(support)<2*len(set(ranked[1][1]))):return []
    # Require editorial context rather than infer reviews from a game catalog.
    intro=' '.join(p.get('text','') for p in pages if p['page']<=3)
    is_reviews=bool(re.search(r'(?i)\b(?:reviews?|reviewed)\b',intro))
    result=[]
    for r in rows:
        r=dict(r); n=r['printed_start']; d=n+off; direct=hit(r['heading'],d)
        if not r['contents_digital_page']<d<=total or (not direct and not support[0][0]<=n<=support[-1][0]):
            r['digital_start']={'digital':None,'method':'unresolved','support':[]}
        else:
            r['digital_start']={'digital':d,'method':'independent_layout_corroborated_offset','support':[dict(printed=a,digital=b) for a,b in support]}
        r['heading_unverified']=not direct
        r['coverage_role']='Game review' if is_reviews else 'Game feature / article'
        r['layout_destination_title_corroborated']=direct
        result.append(r)
    return result
