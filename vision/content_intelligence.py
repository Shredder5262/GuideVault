#!/usr/bin/env python3
"""GuideVault read-only catalog-driven OCR discovery. No AI inference or metadata updates."""
import argparse, json, os, re, sys, time, tempfile, unicodedata, statistics
from collections import Counter, defaultdict
from pathlib import Path
REV = 'content-intelligence-v8.0-visual-comprehension'
DATA = Path(os.environ.get("GUIDEVAULT_DATA", "/data"))
def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p, value):
    tmp=p.with_name(p.name+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    os.replace(tmp,p)

def listing(root):
    out=[]
    for p in root.glob('*/*/manifest.json'):
        try:
            m=read(p); d=p.parent
            if m.get('revision')!='v8.0-phase1' or m.get('fingerprint')!=d.name: continue
            report=d/'catalog-report.json'; fields={}
            if report.exists():
                try: fields={f['field']:f.get('current') for f in read(report).get('publication',{}).get('fields',[])}
                except (ValueError,KeyError,TypeError): pass
            out.append({'key':d.parent.name+'/'+d.name,'directory':d,'total':m['totalPages'],'label':' | '.join(str(fields.get(k) or '?') for k in ('magazineTitle','issueNumber','coverDate')),'mtime':(report if report.exists() else p).stat().st_mtime})
        except (OSError,ValueError,KeyError,TypeError): continue
    return sorted(out,key=lambda x:x['mtime'],reverse=True)

def load_pages(directory):
    m=read(directory/'manifest.json'); count=m['totalPages']
    if not isinstance(count,int) or not 1<=count<=10000: raise ValueError('Invalid manifest count')
    pages=[]
    for n in range(1,count+1):
        p=read(directory/f'page-{n:06d}.json')
        if p.get('page')!=n or p.get('revision')!=m['revision'] or not isinstance(p.get('text'),str): raise ValueError(f'Invalid page index: {n}')
        # Include layout lines as separate coordinate evidence; not old interpretation results.
        lines=[[l.get('text',''),l.get('x'),l.get('y'),l.get('width'),l.get('height')] for l in p.get('lines',[]) if l.get('text')]
        v=directory/('cover-vision-phase45.json' if n==1 else f'contents-vision-phase47-{n:06d}.json')
        vision=[]
        if v.exists():
            obj=read(v); vision=[[l.get('text',''),l.get('x'),l.get('y'),l.get('width'),l.get('height')] for l in obj.get('lines',[]) if l.get('text')]
        pages.append({'page':n,'source':p.get('source'),'warning':p.get('warning'),'text':p['text'],'layout_size':[p.get('width'),p.get('height'),p.get('units')],'layout_lines':lines,'cached_vision_lines':vision})
    return m,pages


# Normalized token matching, with offsets into original text for review evidence.
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
NUMERAL = re.compile(r'(?:\d+|i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii|xiii|xiv|xv|xvi|xvii|xviii|xix|xx)$', re.I)

def tokens(text):
    return [unicodedata.normalize('NFKC', m.group()).replace('’', "'").casefold() for m in WORD.finditer(text)]

def catalog_rows(obj):
    # Accept only a recognizable game collection, not the relationship list.
    def rows(value):
        if isinstance(value, list): return value
        if isinstance(value, dict): return list(value.values())
        return []
    def valid(value):
        rr=rows(value)
        return rr if rr and all(isinstance(r,dict) and isinstance(r.get('title'),str) and r.get('id') and isinstance(r.get('platform'),str) for r in rr) else None
    if isinstance(obj,list):
        rr=valid(obj)
        if rr: return rr
    found=[]
    def walk(node):
        if not isinstance(node,dict): return
        for k,v in node.items():
            if k.casefold()=='games':
                rr=valid(v)
                if rr: found.append(rr)
            elif isinstance(v,dict): walk(v)
    walk(obj)
    if len(found)!=1: raise ValueError('Could not identify one game collection with id/title/platform fields. No files changed; inspect catalog schema.')
    return found[0]

def build_trie(rows,deadline):
    trie={}; unique=set()
    for r in rows:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired while building title index')
        title=r['title'].strip(); key=tuple(tokens(title))
        if not key: continue
        unique.add(key); node=trie
        for t in key: node=node.setdefault(t,{})
        node.setdefault(None,[]).append(game_info(r))
    return trie,len(unique)

def find_matches(text,trie,deadline):
    ms=list(WORD.finditer(text)); ts=[unicodedata.normalize('NFKC',m.group()).replace('’',"'").casefold() for m in ms]
    i=0
    while i<len(ts):
        if i%64==0 and time.monotonic()>=deadline: raise TimeoutError('Magazine budget expired during page scan')
        node=trie; j=i; best=None
        while j<len(ts) and ts[j] in node:
            node=node[ts[j]]; j+=1
            if None in node: best=(j,node[None])
        if best is None: i+=1; continue
        end, games=best
        # Never reduce a numbered sequel to its base title, even if the sequel is absent from the catalog.
        if end<len(ts) and NUMERAL.fullmatch(ts[end]) and not re.search(r'[.!?\n]',text[ms[end-1].end():ms[end].start()]):
            i=end+1; continue
        a,b=ms[i].start(),ms[end-1].end()
        left=max(0,a-100); right=min(len(text),b+140)
        flags=['unverified_coverage']
        if end-i==1: flags.append('single_word_title')
        if len({g['platform'] for g in games})>1: flags.append('multiple_catalog_platforms')
        if len({g['id'] for g in games})>1: flags.append('multiple_catalog_ids')
        yield {'key':' '.join(ts[i:end]),'printed_title':text[a:b],'quote':text[left:right], 'games':games,'flags':flags}
        i=end

def scan_page(p,trie,deadline):
    sources=[('ocr',p['text'])]
    for field in ('layout_lines','cached_vision_lines'):
        sources.extend((field,row[0]) for row in p[field] if isinstance(row[0],str))
    seen={}
    for name,text in sources:
        if time.monotonic()>=deadline: raise TimeoutError('Magazine budget expired during page scan')
        for hit in find_matches(text,trie,deadline):
            key=hit['key']; evidence={'page':p['page'],'source':name,'printed_title':hit['printed_title'],'quote':hit['quote']}
            if key not in seen:
                seen[key]={'page':p['page'],'title_key':key,'catalog_candidates':hit['games'],'flags':hit['flags'],'evidence':[],'status':'unverified_mention','kind':None}
            ev=seen[key]['evidence']
            if len(ev)<3 and not any(e['quote']==evidence['quote'] for e in ev): ev.append(evidence)
    return list(seen.values())

def refine(hits, pages, deadline):
    """Rank candidates, never silently delete or promote to confirmed records."""
    from collections import Counter
    bypage={p['page']:p for p in pages}
    contents=set()
    for p in pages:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired during refinement')
        lines=[r[0] for r in p['layout_lines']+p['cached_vision_lines'] if isinstance(r[0],str)]
        if explicit_contents_heading(p) and not strong_promotion(p): contents.add(p['page'])
    def line_match(key,line):
        ts=tokens(line); k=key.split()
        if ts==k: return True
        # A title with a printed contents-page locator, or parenthetical platform.
        tail=ts[len(k):]
        return ts[:len(k)]==k and bool(tail) and (all(t.isdecimal() for t in tail) and bool(re.search(r'\.{2,}|\s{2,}',line)) or tail in (['nintendo'],['nes'],['genesis'],['game','boy'],['sega'],['master','system']))
    common={'up','one','two','three','max','vs','it','go','on','in','a','i','the','and','of','to','no','yes'}
    ad_patterns=[r'\bcontest entry form\b',r'\border back issues\b',r'\bcredit card\b',r'\bdealer[’\']?s?\b',r'\ball rights reserved\b',r'\btrademarks? of\b',r'\bphone\s*\(?\d{3}',r'\bmail order\b',r'\bcall now\b',r'\bgrand prize\b',r'\b(?:inc|corp)\.\s*\d{2,}']
    tip=re.compile(r'\b(?:game\s*genie|genie codes?|cheat(?:s|ing)?|passwords?|passcodes?|sound test|level select|secret (?:codes?|rooms?|levels?|stages?)|unlimited|infinite|invincib\w*|extra lives|extra continues|hidden|walk ?throughs?|step.by.step|strategy|tactics|tips|tricks|hints|codes?|maps?|routes?|continues?)\b',re.I)
    pageinfo={}
    for p in pages:
        txt=p['text']; ad=[s for s in ad_patterns if re.search(s,txt,re.I)]
        pageinfo[p['page']]={'advertising_signals':len(ad),'contents_page':p['page'] in contents}
    toc_keys={x['title_key'] for x in hits if x['page'] in contents and any(line_match(x['title_key'],r[0]) for r in bypage[x['page']]['layout_lines']+bypage[x['page']]['cached_vision_lines'] if isinstance(r[0],str))}
    tiers=Counter(); reviewed=[]
    for hit in hits:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired during refinement')
        p=bypage[hit['page']]; key=hit['title_key']; single=len(key.split())==1
        rows=p['layout_lines']+p['cached_vision_lines']
        heading=[r for r in rows if isinstance(r[0],str) and any(line_match(k,r[0]) for k in [key]+hit.get('matched_alias_keys',[]))]
        # Retain all matching lines including coordinates for manual review.
        local=[]
        for r in heading:
            if len(r)<5 or not all(isinstance(z,(int,float)) for z in r[1:5]): continue
            x,y,w,h=r[1:5]
            for other in rows:
                if len(other)<5 or not isinstance(other[0],str) or not all(isinstance(z,(int,float)) for z in other[1:5]): continue
                xx,yy,ww,hh=other[1:5]
                if yy>=y+h*0.6 and yy<=y+max(h*6,100) and abs(xx-x)<=max(w*.5,80) and tip.search(other[0]):
                    if other[0] not in local: local.append(other[0])
        # The exact-title match already gives us a bounded quote around the
        # occurrence. Use that local text to recover explicit code and guide
        # references even when OCR did not preserve a standalone heading.
        direct_context=[]
        for ev in hit.get('evidence',[]):
            quote=ev.get('quote','')
            printed=ev.get('printed_title','')
            at=quote.casefold().find(printed.casefold()) if printed else -1
            context=quote[max(0,at-100):at+len(printed)+140] if at>=0 else quote
            kind=classify_instruction_text(context)
            if kind:
                item={'kind_hint':kind,'page':hit['page'],'source':ev.get('source','ocr'),
                      'title_line':printed,'quote':context,'evidence_scope':'direct_title_context'}
                if item not in direct_context: direct_context.append(item)
        signals=[]
        if heading: signals.append('standalone_title_line')
        if key in toc_keys: signals.append('listed_in_contents')
        if local: signals.append('nearby_gameplay_heading')
        if direct_context: signals.append('direct_gameplay_context')
        if pageinfo[hit['page']]['advertising_signals']: signals.append('possible_advertising_page')
        if single: signals.append('single_word_title')
        if len(key.replace(' ',''))<=2 or key in common: signals.append('high_collision_title')
        if hit['page'] in contents:
            tier='contents_lead' if heading else 'low_priority'
        elif pageinfo[hit['page']]['advertising_signals']>=2:
            tier='possible_advertisement'
        elif 'high_collision_title' in signals:
            tier='review' if (heading and (key in toc_keys or local)) or direct_context else 'low_priority'
        elif direct_context: tier='priority_review'
        elif heading and (local or key in toc_keys): tier='priority_review'
        elif heading or (not single and key in toc_keys): tier='review'
        elif not single: tier='unverified_mention'
        else: tier='low_priority'
        item=dict(hit, review_tier=tier, review_signals=signals, heading_evidence=heading,
                  nearby_gameplay_text=local[:8],direct_context_evidence=direct_context); reviewed.append(item); tiers[tier]+=1
    order={'priority_review':0,'review':1,'contents_lead':2,'unverified_mention':3,'possible_advertisement':4,'low_priority':5}
    reviewed.sort(key=lambda x:(order[x['review_tier']],x['page'],x['title_key']))
    # Contents entries without exact catalog matches are leads, not inferred titles.
    toc_lines=[{'page':p['page'],'lines':p['layout_lines']+p['cached_vision_lines']} for p in pages if p['page'] in contents]
    return reviewed,dict(tiers),toc_lines


# Lower bounds only: deliberately use conservative platform-era years, not game dates.
# Unknown dates/platforms stay eligible. A future game release alone is a warning
# because previews can precede release; chronology is not a deletion rule.
PLATFORM_MIN = {
    'sony playstation':1994, 'sony playstation 2':2000, 'sony playstation 3':2006,
    'sony playstation 4':2013, 'sony playstation 5':2020, 'sony psp':2004,
    'sony playstation vita':2011, 'nintendo ds':2004, 'nintendo 3ds':2011,
    'nintendo wii':2006, 'nintendo wii u':2012, 'nintendo switch':2017,
    'nintendo game boy advance':2001, 'nintendo game boy color':1998,
    'nintendo gamecube':2001, 'nintendo 64':1996, 'sega dreamcast':1998,
    'sega saturn':1994, 'sega 32x':1994, 'sega cd':1991,
    'microsoft xbox':2001, 'microsoft xbox 360':2005, 'microsoft xbox one':2013,
    'atari jaguar':1993, '3do interactive multiplayer':1993,
}

def game_info(r):
    g={k:r[k] for k in ('id','title','platform')}
    for k in ('releaseDate','releaseYear','year','ReleaseDate','ReleaseYear','Year'):
        v=r.get(k)
        if isinstance(v,(str,int)) and not isinstance(v,bool):
            m=re.search(r'\b(?:19[3-9]\d|20\d{2})\b',str(v))
            if m: g['release_year']=int(m.group()); g['release_year_field']=k; break
    return g

def issue_year(label):
    # Only use an explicit four-digit year in the cover-date field.
    date=label.split(' | ')[-1] if ' | ' in label else ''
    m=re.findall(r'\b(?:19\d{2}|20\d{2})\b',date)
    return int(m[0]) if len(set(m))==1 else None

def chronology(g,year):
    if year is None: return 'unknown_issue_date'
    floor=PLATFORM_MIN.get(' '.join(tokens(g['platform'])))
    release=g.get('release_year')
    if floor and floor>year+1: return 'platform_later_era'
    if isinstance(release,int) and release>year+1: return 'release_later_than_issue'
    if isinstance(release,int) and release>year: return 'possible_preview'
    return 'not_excluded' if release or floor else 'unknown_game_date'

def build_aliases(rows,deadline):
    # Explicit alternate titles and colon-subtitle abbreviations only. Never
    # infer arbitrary word prefixes or remove a numbered sequel.
    exact=defaultdict(set); aliases=defaultdict(dict)
    for r in rows:
        exact[' '.join(tokens(r['title']))].add(r['title'])
    for r in rows:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired building aliases')
        title=r['title']; full=' '.join(tokens(title)); variants=[]
        if ':' in title: variants.append((title.split(':',1)[0],'subtitle_abbreviation'))
        # A region-only ROM/catalog suffix is not a sequel or subtitle.
        regional=re.fullmatch(r'(.+?)\s*\((?:USA|US|United States|North America|Japan|Europe|World|PAL|NTSC-U|NTSC-J)\)\s*',title,re.I)
        if regional:variants.append((regional[1],'catalog_alias'))
        for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
            val=r.get(field,[])
            if isinstance(val,str): val=[val]
            if isinstance(val,list):
                for v in val:
                    if isinstance(v,dict): v=v.get('title') or v.get('name')
                    if isinstance(v,str): variants.append((v,'catalog_alias'))
        for raw,kind in variants:
            key=' '.join(tokens(raw)); kk=key.split(); ff=full.split()
            if not key or key==full or len(key.replace(' ',''))<4 or key in exact: continue
            if any(NUMERAL.fullmatch(x) for x in ff if x not in kk): continue
            aliases[key][str(r['id'])]=(game_info(r),kind)
    # Ambiguous aliases across canonical titles are never auto-selected.
    return {k:list(v.values()) for k,v in aliases.items() if len({' '.join(tokens(g['title'])) for g,_ in v.values()})==1}

ROMAN_NUMBERS = dict(zip('ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx'.split(), range(2,21)))
def numeric_key(value):
    ts=tokens(value)
    # Only terminal sequel numerals, with a substantive title before them.
    if len(ts)>=3 and ts[-1] in ROMAN_NUMBERS:
        ts[-1]=str(ROMAN_NUMBERS[ts[-1]])
    return ' '.join(ts)

def numeral_index(rows,deadline):
    index=defaultdict(dict)
    for r in rows:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired building numeral index')
        k=numeric_key(r['title']); ts=k.split()
        if len(ts)>=3 and ts[-1].isdigit() and 2<=int(ts[-1])<=20:
            index[k][str(r['id'])]=game_info(r)
    return index

def numeral_hits(p,index,deadline):
    result={}
    for field in ('layout_lines','cached_vision_lines'):
        for row in p[field]:
            if time.monotonic()>=deadline: raise TimeoutError('Budget expired matching sequel headings')
            raw=row[0]; clean=re.sub(r'\.{2,}\s*\d+(?:\s*[-,–]\s*\d+)*\s*$','',raw)
            k=numeric_key(clean)
            for g in index.get(k,{}).values():
                canonical=' '.join(tokens(g['title'])); alias=' '.join(tokens(clean))
                if canonical==alias: continue
                h=result.setdefault(canonical,{'page':p['page'],'title_key':canonical,'catalog_candidates':[],'flags':['unverified_coverage','numeral_equivalence'],'evidence':[],'status':'unverified_mention','kind':None,'matched_alias_keys':[]})
                if not any(z['id']==g['id'] for z in h['catalog_candidates']): h['catalog_candidates'].append(g)
                if alias not in h['matched_alias_keys']: h['matched_alias_keys'].append(alias)
                ev={'page':p['page'],'source':field,'printed_title':clean,'quote':raw,'match_method':'terminal_numeral_equivalence'}
                if ev not in h['evidence']: h['evidence'].append(ev)
    return list(result.values())

def promotion_text(page):
    # OCR engines can recover different parts of a full-page advertisement.
    return ' '.join(tokens(' '.join([page.get('text',''), *[r[0] for f in ('layout_lines','cached_vision_lines') for r in page.get(f,[]) if r and isinstance(r[0],str)]])))


def commercial_region_signals(raw):
    """Require transactional or promotional evidence, not gameplay vocabulary."""
    text=' '.join(tokens(raw))
    direct=bool(re.search(r'\b(?:order (?:yours|today|now|direct)|call (?:now|today|to order|toll free)|send (?:check|money order)|mail order|ask (?:your|for it at your) (?:local )?dealer|visit (?:your|our) (?:local )?(?:dealer|retailer|store)|buy (?:now|today)|available at (?:participating|your local)|for ordering information)\b',text))
    price=bool(re.search(r'(?:[$£€]\s*\d+(?:[.,]\d{2})?|\b(?:msrp|list price|our price|sale price)\b)',raw,re.I))
    contact=bool(re.search(r'\b(?:\d{3}[-. ]\d{3}[-. ]\d{4}|1[- ]800[- ]|www\.|\d{3,5}\s+\w+\s+(?:street|avenue|road|blvd))',raw,re.I))
    legal=bool(re.search(r'\b(?:trademarks? of|all rights reserved|licensed by|registered trademark|copyright)\b',text))
    sales=bool(re.search(r'\b(?:free shipping|shipping and handling|dealer inquiries|while supplies last|limited time offer|available now|sold separately|coming soon|at your favorite (?:store|retailer)|money back guarantee)\b',text))
    pitch=bool(re.search(r'\b(?:experience the|you(?:\'| )ve never|get ready for|the ultimate|like never before|the hottest|new from|only on|only for|don(?:\'| )t miss)\b',text))
    if direct and (price or contact or legal or sales or pitch):return ['direct purchase solicitation','corroborating commercial evidence']
    if price and contact and (sales or direct):return ['price and ordering contact','sales language']
    if legal and sales and pitch:return ['manufacturer legal notice','availability','promotional pitch']
    return []


def editorial_digest_entries(p):
    """Recover an early editorial digest with a masthead and repeated heading/blurb blocks.

    No game catalog, publication name or printed folio is required. Require an
    independent imprint, a strong issue-introduction cue, at least four aligned
    display headings with prose, and at least three editorial synopsis blocks.
    This is intentionally not a general article or game-list classifier.
    """
    if not 2<=p['page']<=8:return []
    size=p.get('layout_size') or []
    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]):return []
    width,height=size[:2]; raw=p.get('text','')
    if not re.search(r'(?i)\b(?:published by|ISSN|editorial offices|all rights reserved)\b',raw):return []
    if not re.search(r'(?i)\b(?:executive editor|editorial assistant|art director|managing editor|editor in chief)\b',raw):return []
    # Never exempt a transactional form or a retailer/manufacturer advertisement.
    if re.search(r'(?i)\b(?:order yours|mail to:|sign me up|check or money order|credit card number|available at (?:your|toys)|send your name and address)\b',raw):return []
    rows=[r for r in p.get('layout_lines',[]) if coords(r) and height*.08<r[2]<height*.86]
    if not rows:return []
    heads=[r for r in rows if 4<=len(r[0].strip())<=55 and 1<=len(tokens(r[0]))<=7 and r[0].isupper() and r[4]>=height*.010 and not re.search(r'[:.!?]$',r[0].strip())]
    def editorial_role(t,body):
        k=' '.join(tokens(t)); b=' '.join(tokens(body))
        if re.search(r'\b(?:reviews? of|give you reviews|reviewed here|our reviews)\b',b) or re.search(r'\breviews?\b',k):return 'Game review'
        if re.search(r'\b(?:previews? of|release schedule|games to be reviewed)\b',b) or re.search(r'\b(?:previews?|coming soon)\b',k):return 'Game preview'
        if re.search(r'\b(?:tips|tricks|cheats|passwords|codes)\b',b) or re.search(r'(?:tips|tricks|cheats)$',k):return 'Strategy guide'
        return 'department'
    best=[]
    for anchor in heads:
        lane=sorted([r for r in heads if abs(r[1]-anchor[1])<=width*.045],key=lambda r:r[2])
        if len(lane)<4:continue
        blocks=[]
        for i,r in enumerate(lane):
            t,x,y,w,h=r[:5];end=lane[i+1][2] if i+1<len(lane) else min(height*.86,y+height*.13)
            body=[q for q in rows if y+h*.65<q[2]<end and abs(q[1]-x)<=width*.055 and q[4]<=h*1.35 and len(tokens(q[0]))>=3 and q[3]>=width*.055 and not q[0].isupper()]
            body.sort(key=lambda q:q[2]); lines=[q[0] for q in body[:5]]; desc=' '.join(lines)
            if len(tokens(desc))<10 or not re.search(r'[a-z]',desc):continue
            blocks.append((r,desc,lines))
        if len(blocks)<4:continue
        cues=sum(bool(re.search(r'(?i)\b(?:this issue|last issue|next issue|this month|we(?:[’\']ll| give| review| have|\b)|our|you|readers?|reviews?|previews?|tips|questions|contest|imports)\b',desc)) for _,desc,_ in blocks)
        # A repeated editorial column must be distinct from the staff masthead.
        staff=[r for r in rows if re.search(r'(?i)\b(?:editor|advertising manager|production coordinator|subscriptions)\b',r[0]) and abs(r[1]-anchor[1])>width*.12]
        intro=' '.join(r[0] for r in p.get('layout_lines',[]) if coords(r) and r[2]<blocks[0][0][2] and r[1]+r[3]/2>anchor[1] and len(tokens(r[0]))>=5)
        if len(staff)<2 or cues<max(3,len(blocks)*.6) or not re.search(r'(?i)\b(?:this issue|this month|next issue|readers|reviews|previews|turn the page|inside)\b',intro):continue
        if len(blocks)>len(best):best=blocks
    result=[]
    for r,desc,lines in best:
        # Cover credit is not a TOC department; it may follow the final blurb.
        clean=[]
        for line in lines:
            if re.match(r'(?i)^cover (?:art|illustration|photo)\s*:',line):break
            clean.append(line)
        if clean:desc=' '.join(clean);lines=clean
        role=editorial_role(r[0],desc)
        result.append(dict(heading=r[0].strip(),printed_start=None,contents_digital_page=p['page'],source='layout_lines',box=list(r[1:5]),locator_evidence=[r[0]],description_text=desc,description_evidence=lines,layout_method='editorial_digest',layout_strategy='editorial_graphic',layout_confidence=.75,layout_signals=['aligned editorial heading and synopsis blocks','separate staff masthead and issue introduction'],section_role='article',coverage_role=role,department_heading=True,unnumbered_summary=True,section_platform_hint=None))
    return result


def strong_promotion(page):
    text=promotion_text(page)
    raw='\n'.join([page.get('text',''), *[r[0] for f in ('layout_lines','cached_vision_lines') for r in page.get(f,[]) if r and isinstance(r[0],str)]])
    # Explicit retailer distribution copy is stronger than gameplay marketing text.
    if re.search(r'(?i)\bavailable at\b.{0,160}\b(?:catalog|retailers?|boutique|stores?|software etc)\b',raw.replace('\n',' ')) and (re.search(r'[$£€]\s*\d',raw) or re.search(r'(?i)\b(?:copyright|trademark|technologies|catalog)\b',raw)):
        return ['retailer distribution copy','commercial price or manufacturer notice']
    if re.search(r'(?i)\b(?:through|from)\s+\w+\s+catalog\b',raw) and re.search(r'(?i)\b(?:give.away|send your name|more affordable|available|free video)\b',raw):return ['retailer catalog distribution','commercial offer']
    if re.search(r'(?i)\bmail to\s*:',raw) and re.search(r'(?i)\b(?:subscription|each issue|sign me|issues for|subscribe)\b',raw):return ['subscription solicitation']
    if editorial_digest_entries(page):return []
    commercial=commercial_region_signals(raw)
    if commercial and not explicit_contents_heading(page):return commercial
    patterns=[r'\border back issues\b',r'\bcredit card\b',r'\bpostage and handling\b',r'\bcheck or money order\b',r'\bcontest entry form\b',r'\bgrand prize\b',r'\bsubscription(?:s| form)?\b',r'\bsubscribe now\b',r'\b(?:name|city)\s+(?:address|state)\b']
    signals=[pat for pat in patterns if re.search(pat,text,re.I)]
    # Manufacturer and retailer ads often have no order form. Require multiple
    # independent commercial signals, not a single phrase such as Coming Soon.
    families={
        'exclusive product slogan':r'\b(?:only (?:on|for|from) the|the hottest (?:video )?games|the ultimate (?:gaming|video game) (?:system|experience))\b',
        'sales or availability':r'\b(?:sold separately|available (?:now|at participating retailers|at your local)|ask your (?:local )?dealer|visit your (?:local )?retailer|suggested retail price|while supplies last|order now|call toll free)\b',
        'product library promotion':r'\b(?:largest (?:[0-9]+ bit )?(?:game )?library|(?:game|software) library|the library|coming soon|and more to come)\b',
        'manufacturer legal notice':r'\b(?:trademarks? of|registered trademarks?|all rights reserved|licensed (?:by|from|to)|copyright)\b',
        'product marketing':r'\b(?:superior (?:cd |stereo )?(?:graphics|sound)|spectacular (?:cd )?quality|supplement the system|game system of the year|first video games on)\b',
    }
    found=[name for name,pattern in families.items() if re.search(pattern,text,re.I)]
    commercial_anchor=any(name in found for name in ('exclusive product slogan','sales or availability','product marketing'))
    if commercial_anchor and len(found)>=3: return found
    raw=page.get('text','')
    legal_lines=[line for line in raw.splitlines() if re.search(r'\bis a trademark of\b',line,re.I)]
    marked_copy=[line for line in raw.splitlines() if '™' in line and re.search(r'!|\b(?:drive|shoot|delve|infiltrate|maneuver|journey|dribble|destroy)\b',line,re.I) and not re.search(r'\btrademark\b',line,re.I)]
    if len(legal_lines)>=3 and len(marked_copy)>=2 and not explicit_contents_heading(page):return ['repeated product trademark notices','multiple trademark-marked promotional blurbs']
    # A genuine contents page may share its space with the publisher masthead,
    # subscription details and copyright notice. Do not discard that page as a form.
    if len(signals)>=2:
        if explicit_contents_heading(page) and mixed_contents_entries(page, 999):return []
        if explicit_contents_heading(page) and any(
            len({int(re.search(r'\d+',r[0])[0]) for r in page.get(source,[]) if coords(r) and re.fullmatch(r'\d{1,3}',r[0].strip())})>=2
            and any(contents_category(r[0]) for r in page.get(source,[]) if coords(r))
            for source in ('layout_lines','cached_vision_lines')):
            return []
        return signals
    return []


def explicit_contents_heading(page):
    lines=[r[0] for f in ('layout_lines','cached_vision_lines') for r in page.get(f,[]) if r and isinstance(r[0],str)]
    lines+=page.get('text','').splitlines()
    for line in lines:
        words=' '.join(tokens(line)); compact=words.replace(' ','').replace("'",'')
        if compact in ('tableofcontents','contents','contentsofthisissue','inthisissue','insidethisissue','whatsinside','whatisinside','thismonthscontents','thisissue','inthismonth','contentspage','issuecontents','inthisedition','insidethisedition','thisissuescontents'):return True
        if len(tokens(line))<=6 and re.fullmatch(r'.+ contents',words):return True
        if re.fullmatch(r'(?:in ?this issue|inside this issue|contents|table of contents)\s*[:|.]*',line.strip(),re.I):return True
        if len(tokens(line))<=7 and re.search(r'\b(?:in ?this issue|inside this issue|table of contents)\s*$',words):return True
    return False


def alias_hits(p,aliases,deadline):
    hits={}
    for field in ('layout_lines','cached_vision_lines'):
        for r in p[field]:
            if time.monotonic()>=deadline: raise TimeoutError('Budget expired matching aliases')
            raw=r[0]; key=' '.join(tokens(raw))
            if key not in aliases: continue
            options=aliases[key]; games=[g for g,_ in options]
            canonical=' '.join(tokens(games[0]['title']))
            h=hits.setdefault(canonical,{'page':p['page'],'title_key':canonical,'catalog_candidates':games,'flags':['unverified_coverage','alternate_title_match'],'evidence':[],'status':'unverified_mention','kind':None,'matched_alias_keys':[]})
            if key not in h['matched_alias_keys']: h['matched_alias_keys'].append(key)
            h['evidence'].append({'page':p['page'],'source':field,'printed_title':raw,'quote':raw,'match_method':options[0][1]})
    return list(hits.values())

PLATFORM_HEADINGS={
    'nintendo':'Nintendo Entertainment System','nes':'Nintendo Entertainment System',
    'nintendo entertainment system':'Nintendo Entertainment System',
    'genesis':'Sega Genesis','sega genesis':'Sega Genesis','mega drive':'Sega Genesis',
    'sega master system':'Sega Master System','master system':'Sega Master System',
    'turbografx 16':'NEC TurboGrafx-16','turbo grafx 16':'NEC TurboGrafx-16','tg 16':'NEC TurboGrafx-16','tg16':'NEC TurboGrafx-16','turhogr atx 16':'NEC TurboGrafx-16',
    'turhogra tx 16':'NEC TurboGrafx-16','turhogra tx16':'NEC TurboGrafx-16',
    'turhogratx 16':'NEC TurboGrafx-16','game boy':'Nintendo Game Boy',
    'super nintendo':'Super Nintendo Entertainment System','super nes':'Super Nintendo Entertainment System','snes':'Super Nintendo Entertainment System',
    'game gear':'Sega Game Gear','arcade':'Arcade','atari 2600':'Atari 2600',
    'sega saturn':'Sega Saturn','saturn':'Sega Saturn','sony playstation':'Sony Playstation','playstation':'Sony Playstation',
    'ps1':'Sony Playstation','ps2':'Sony Playstation 2','playstation 2':'Sony Playstation 2','ps3':'Sony Playstation 3','playstation 3':'Sony Playstation 3','psp':'Sony PSP','playstation portable':'Sony PSP',
}

def platform_key(p):
    k=' '.join(tokens(p)); return {'turbografx 16':'nec turbografx 16','sega mega drive':'sega genesis','nintendo super nintendo entertainment system':'super nintendo entertainment system','nes':'nintendo entertainment system'}.get(k,k)

def coords(r):
    return len(r)>=5 and isinstance(r[0],str) and all(isinstance(x,(int,float)) for x in r[1:5]) and r[3]>0 and r[4]>0

def projected_headings(p):
    # Both OCR sources may use different image sizes. Fit scale using shared
    # unique lines and only project if their coordinates agree reasonably.
    a=defaultdict(list); b=defaultdict(list)
    for r in p['layout_lines']:
        if coords(r): a[' '.join(tokens(r[0]))].append(r)
    for r in p['cached_vision_lines']:
        if coords(r): b[' '.join(tokens(r[0]))].append(r)
    pairs=[(a[k][0],b[k][0]) for k in a.keys()&b.keys() if len(a[k])==len(b[k])==1 and len(k)>4]
    if len(pairs)<4: return []
    sx=statistics.median(x[1]/y[1] for x,y in pairs if y[1]>0) if any(y[1]>0 for x,y in pairs) else 0
    sy=statistics.median(x[2]/y[2] for x,y in pairs if y[2]>0) if any(y[2]>0 for x,y in pairs) else 0
    if not (0.5<sx<2 and 0.5<sy<2): return []
    if statistics.median(abs(x[1]-y[1]*sx)+abs(x[2]-y[2]*sy) for x,y in pairs)>45: return []
    return [[r[0],r[1]*sx,r[2]*sy,r[3]*sx,r[4]*sy] for r in p['cached_vision_lines'] if coords(r) and ' '.join(tokens(r[0])) in PLATFORM_HEADINGS]

def title_line_match(key,line):
    ts=tokens(line); ks=key.split()
    if ts==ks: return True
    m=re.fullmatch(r'\s*(.*?)\s*\(([^()]+)\)\s*[.™® ]*',region_text(line))
    if m and region_key(m.group(1))==key and region_key(m.group(2)) in PLATFORM_HEADINGS: return True
    # Strip a page locator only with explicit leader dots, avoiding sequel numerals.
    m=re.match(r'^(.*?)\.{2,}\s*([0-9]+(?:\s*[,–-]\s*[0-9]+)*)\s*$',line)
    return bool(m and tokens(m.group(1))==ks)

def toc_extract(hits,pages,toc,deadline):
    bypage=defaultdict(list)
    for h in hits: bypage[h['page']].append(h)
    toc_ids={t['page'] for t in toc}; leads=[]
    for p in pages:
        if p['page'] not in toc_ids: continue
        for source in ('layout_lines','cached_vision_lines'):
            rows=[r for r in p[source] if coords(r)]
            if not rows: continue
            anchors=[r for r in rows if ' '.join(tokens(r[0])) in PLATFORM_HEADINGS]
            if source=='layout_lines': anchors+=projected_headings(p)
            # infer left edges of columns from title lines, not standalone page numbers
            xclusters=[]
            for x in sorted(r[1] for r in rows if len(tokens(r[0])) and not all(t.isdecimal() for t in tokens(r[0]))):
                if not xclusters or abs(x-statistics.median(xclusters[-1]))>55: xclusters.append([x])
                else: xclusters[-1].append(x)
            cols=[statistics.median(c) for c in xclusters if len(c)>=5]
            def col(r): return min(range(len(cols)),key=lambda i:abs(cols[i]-r[1])) if cols else 0
            if not cols: continue
            # Same-column headings, or the last heading in the preceding column.
            for h in bypage[p['page']]:
                keys=[h['title_key']]+h.get('matched_alias_keys',[])
                for r in rows:
                    if time.monotonic()>=deadline: raise TimeoutError('Budget expired interpreting contents')
                    if not any(title_line_match(k,r[0]) for k in keys): continue
                    same=[a for a in anchors if col(a)==col(r) and a[2]<r[2]]
                    previous=[a for a in anchors if col(a)==col(r)-1]
                    anchor=max(same,key=lambda a:a[2]) if same else (max(previous,key=lambda a:a[2]) if previous else None)
                    heading_scope='same_column' if same else ('preceding_column_unverified' if anchor else None)
                    platform=PLATFORM_HEADINGS.get(' '.join(tokens(anchor[0]))) if anchor else None
                    m=re.search(r'\.{2,}\s*([0-9]+(?:\s*[,–-]\s*[0-9]+)*)\s*$',r[0]); loc=None; loc_ev=None
                    if m: loc=m.group(1); loc_ev=r[0]
                    else:
                        # Right-hand locator on same baseline within the column; no inferred offset.
                        end=cols[col(r)+1]-12 if col(r)+1<len(cols) else float('inf')
                        nums=[n for n in rows if re.fullmatch(r'\d{1,3}(?:\s*[,–-]\s*\d{1,3})*',n[0].strip()) and n[1]>=r[1]+r[3]+8 and n[1]<end and abs((n[2]+n[4]/2)-(r[2]+r[4]/2))<=max(7,min(r[4],n[4])*.32)]
                        if len(nums)==1: loc=nums[0][0]; loc_ev=nums[0][0]
                    if loc and any(int(z)>len(pages)+10 or int(z)<1 for z in re.findall(r'\d+',loc)): loc=None; loc_ev=None
                    leads.append({'title_key':h['title_key'],'contents_digital_page':p['page'],'source':source,'printed_title':r[0],'title_box':r[1:5],'platform_hint':platform,'platform_heading':anchor[0] if anchor else None,'platform_heading_scope':heading_scope,'platform_heading_source':('cached_vision_lines_projected' if source=='layout_lines' and anchor not in rows else source) if anchor else None,'printed_locator':loc,'locator_evidence':loc_ev,'status':'unverified_contents_lead'})
    return leads

# Deliberately limited to heading-adjacent lines, never infer a classification
# from unrelated words elsewhere on a page.
KIND_RULES=[
    ('Cheats / passwords',r'\b(?:game\s*genie|gamegenie|genie codes?|cheat(?:s|ing)?|cheat sheets?|code lists?|codes?|passwords?|passcodes?|secret codes?|sound test|level select|unlimited|infinite lives|invincib\w*|extra lives|extra continues|button combinations?|button codes?|hidden (?:levels?|rooms?|stages?)|secret (?:levels?|rooms?|stages?))\b'),
    ('Walkthrough',r'\b(?:walk ?throughs?|step.by.step|complete solutions?|level.by.level|how to beat|how to finish|getting through (?:the )?levels?)\b'),
    ('Strategy guide',r'\b(?:strategy guides?|tactics|boss guides?|level guides?)\b'),
    ('Map / level guide',r'\b(?:maps?|routes?|level layouts?|maps? and diagrams?)\b'),
    ('Gameplay tips',r'\b(?:tips|tricks|hints|super screen|find the scrolls|how to|beat\b)')
]

def classify_local(h,p):
    keys=[h['title_key']]+h.get('matched_alias_keys',[]); results=[]
    for source in ('layout_lines','cached_vision_lines'):
        rows=[r for r in p[source] if coords(r)]
        for r in rows:
            if not any(title_line_match(k,r[0]) for k in keys): continue
            x,y,w,ht=r[1:5]
            for n in rows:
                xx,yy,ww,hh=n[1:5]
                if not (y+ht*.7<=yy<=y+max(ht*3,100) and abs(xx-x)<=max(55,w*.28)): continue
                for kind,pat in KIND_RULES:
                    if re.search(pat,n[0],re.I):
                        item={'kind_hint':kind,'page':p['page'],'source':source,'title_line':r[0],'quote':n[0]}
                        if item not in results: results.append(item)
    return results

def consolidate(ranked,pages,toc,year,deadline):
    leads=toc_extract(ranked,pages,toc,deadline); bytitle=defaultdict(list); leadmap=defaultdict(list)
    pmap={p['page']:p for p in pages}
    for l in leads: leadmap[l['title_key']].append(l)
    tiers=Counter(); dates=Counter()
    for h in ranked:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired consolidating')
        games=[]
        for g in h['catalog_candidates']:
            status=chronology(g,year); dates[status]+=1; games.append(dict(g,chronology=status))
        h['catalog_candidates']=games
        eligible=[g for g in games if g['chronology'] not in ('platform_later_era','release_later_than_issue')]
        h['eligible_catalog_candidates']=eligible
        if not eligible and games:
            h['previous_review_tier']=h['review_tier']; h['review_tier']='chronology_review'
        lds=leadmap[h['title_key']]
        hints=sorted({l['platform_hint'] for l in lds if l['platform_hint']})
        h['contents_platform_hints']=hints
        h['platform_supported_catalog_candidates']=[g for g in eligible if platform_key(g['platform']) in {platform_key(x) for x in hints}]
        strong_hints={platform_key(l['platform_hint']) for l in lds if l['platform_hint'] and l.get('platform_heading_scope')=='same_column'}
        article_hint=h.get('article_platform_hint')
        if article_hint: strong_hints={platform_key(article_hint)}
        h['platform_conflict']=bool(len(strong_hints)==1 and eligible and not any(platform_key(g['platform']) in strong_hints for g in eligible))
        h['promotion_signals']=strong_promotion(pmap[h['page']])
        if h['promotion_signals'] and h['review_tier']!='contents_lead':
            h['review_tier']='possible_advertisement'
        elif h['platform_conflict'] and h['review_tier'] in ('priority_review','review'):
            h['review_tier']='identity_review'
        excluded_tier=h['review_tier'] in ('contents_lead','possible_advertisement','chronology_review','low_priority','identity_review')
        h['kind_evidence']=[] if excluded_tier else classify_local(h,pmap[h['page']])
        if not excluded_tier:
            h['kind_evidence'].extend(e for e in h.get('direct_context_evidence',[]) if e not in h['kind_evidence'])
        if h['kind_evidence'] and h['review_tier']=='review': h['review_tier']='priority_review'
        tiers[h['review_tier']]+=1; bytitle[h['title_key']].append(h)
    groups=[]
    for key,items in bytitle.items():
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired grouping titles')
        relevant=[x for x in items if x['review_tier'] in ('priority_review','review')]
        lds=leadmap[key]
        if not relevant and not lds and not any(x['review_tier']=='identity_review' for x in items): continue
        games={str(g['id']):g for x in items for g in x['eligible_catalog_candidates']}
        supported={str(g['id']):g for x in items for g in x['platform_supported_catalog_candidates']}
        evidence=[e for x in relevant for e in x['kind_evidence']]
        # Same title across pages is a group of leads, NOT a contiguous article.
        groups.append({'title_key':key,'catalog_candidates':list(games.values()),'platform_supported_catalog_candidates':list(supported.values()),'contents_leads':lds,'review_digital_pages':sorted({x['page'] for x in relevant}),'all_matched_digital_pages':sorted({x['page'] for x in items}),'kind_hints':sorted({e['kind_hint'] for e in evidence}),'kind_evidence':evidence,'status':'unverified_group','article_range':None,'identity_review_digital_pages':sorted({x['page'] for x in items if x['review_tier']=='identity_review'})})
    groups.sort(key=lambda g:(not bool(g['kind_evidence']),not bool(g['review_digital_pages']),g['title_key']))
    return groups,leads,dict(tiers),dict(dates)


# Section navigation is separate from candidate verification: a TOC interval is
# not proof that every page is about the listed title.
def section_locators(p, total):
    w,h,*_=p.get('layout_size') or [0,0]
    if not isinstance(w,(int,float)) or not isinstance(h,(int,float)) or not w or not h: return []
    out=[]
    for source in ('layout_lines','cached_vision_lines'):
        rows=[r for r in p[source] if coords(r)]
        if not rows: continue
        sw=w
        if source=='cached_vision_lines':
            # Coordinates may come from a different raster; use the greater extent.
            sw=max(w,max(r[1]+r[3] for r in rows))
        for r in rows:
            text,x,y,rw,rh=r[:5]; clean=text.strip(' |—_')
            if y>h*.95 or not re.search('[A-Za-z]',clean): continue
            letters=[ch for ch in clean if ch.isalpha()]
            if not letters or sum(ch.isupper() for ch in letters)/len(letters)<.8: continue
            # Feature-style TOCs have spaced display headings rather than dense lists.
            if rh<max(16,h*.012) or len(tokens(clean))>12: continue
            m=re.fullmatch(r'(.+?)[\s.—–-]+(\d{1,3})',clean)
            title=None; loc=None; ev=None
            if m and (rw>=sw*.46 or re.search(r'\.{2,}|[—–]',clean)):
                title=m[1].strip(' .—–_-|'); loc=int(m[2]); ev=text
            else:
                nums=[n for n in rows if re.fullmatch(r'\d{1,3}',n[0].strip()) and n[1]>=x+rw+8
                      and abs((n[2]+n[4]/2)-(y+rh/2))<=max(6,min(rh,n[4])*.35)
                      and n[1]-x>=sw*.26]
                if len(nums)==1:
                    title=clean; loc=int(nums[0][0]); ev=[text,nums[0][0]]
            if not title or not 1<=loc<=total or not tokens(title) or len(title)<4: continue
            if loc<=p['page'] or not re.search('[A-Za-z]',title): continue
            # Exclude publication date/footer and obvious form labels.
            if re.search(r'\b(?:copyright|staff|january|february|march|april|may|june|july|august|september|october|november|december)\b',title,re.I): continue
            out.append({'contents_digital_page':p['page'],'heading':title,'printed_start':loc,'source':source,'box':[x,y,rw,rh],'locator_evidence':ev})
    # Prefer clean vision headings where duplicate observations share a locator.
    # Conflicting headings remain as observations; only one distinct printed
    # start defines a possible boundary.
    seen=set(); result=[]
    for x in sorted(out,key=lambda z:(z['printed_start'],z['source']!='cached_vision_lines')):
        key=(tuple(tokens(x['heading'])),x['printed_start'])
        if key not in seen: result.append(x); seen.add(key)
    return result

def footer_map(pages,label,year,deadline):
    name=label.split('|')[0].strip()
    mast=r'\s+'.join(re.escape(t) for t in tokens(name)) if name not in ('','?','Explicit index directory') else None
    anchors=[]; conflicts=[]
    for p in pages:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired mapping footers')
        height=p['layout_size'][1]
        if not isinstance(height,(int,float)) or not height: continue
        nums=defaultdict(list)
        for r in p['layout_lines']:
            if not coords(r) or r[2]+r[4]/2<height*.89: continue
            t=r[0]; matches=[]
            if mast:
                m=re.search(r'(?<!\d)(\d{1,3})\s*[. |]*'+mast+r'\b',t,re.I)
                if m: matches.append(int(m[1]))
                # Alternating recto/verso footers often put the masthead first.
                m=re.search(r'\b'+mast+r'\s*[. |:–—-]+\s*(\d{1,3})\s*[. |]*$',t,re.I)
                if m: matches.append(int(m[1]))
            if year:
                m=re.search(r'(?<!\d)'+str(year)+r'\s+(\d{1,3})(?:\s*[|.]?\s*)$',t)
                if m and re.search(r'\b(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)',t,re.I): matches.append(int(m[1]))
            for n in matches:
                if 1<=n<=len(pages) and abs(p['page']-n)<=max(12,len(pages)*.2): nums[n].append(t)
        if len(nums)==1:
            n=next(iter(nums)); anchors.append({'printed':n,'digital':p['page'],'offset':p['page']-n,'evidence':nums[n]})
        elif len(nums)>1: conflicts.append({'digital':p['page'],'printed_options':sorted(nums),'evidence':dict(nums)})
    # A lone footer offset is too weak to support interpolation. Only support
    # offsets observed on multiple distinct pages; keep outliers in audit.
    counts=Counter(a['offset'] for a in anchors)
    accepted=[a for a in anchors if counts[a['offset']]>=2]
    def locate(n):
        exact=[a for a in accepted if a['printed']==n]
        if len(exact)==1: return {'digital':exact[0]['digital'],'method':'footer_anchor','support':[exact[0]]}
        if len(exact)>1: return {'digital':None,'method':'duplicate_printed_footer','support':exact}
        left=[a for a in accepted if a['printed']<n]; right=[a for a in accepted if a['printed']>n]
        if left and right:
            l=max(left,key=lambda a:a['printed']); r=min(right,key=lambda a:a['printed'])
            if l['offset']==r['offset'] and l['digital']<r['digital'] and not any(l['digital']<x['digital']<r['digital'] for x in conflicts) and not any(l['digital']<a['digital']<r['digital'] and a['offset']!=l['offset'] for a in anchors):
                return {'digital':n+l['offset'],'method':'same_offset_between_anchors','support':[l,r]}
        return {'digital':None,'method':'unresolved','support':[]}
    return {'anchors':accepted,'unconfirmed_anchors':[a for a in anchors if a not in accepted],'conflicts':conflicts,'offset_counts':dict(counts)},locate

def contents_category(title):
    """Recognize reusable editorial category patterns, including publication-branded prefixes."""
    k=' '.join(tokens(title))
    if re.fullmatch(r'(?:game |software )?reviews?',k) or re.fullmatch(r'(?:[a-z0-9]+ ){1,2}game reviews?',k) or (re.search(r'\breviews?\b',k) and contents_section_platform(title)):return 'Game review'
    if re.fullmatch(r'(?:game |software )?(?:previews?|scoops|news|first looks?)',k) or re.fullmatch(r'(?:[a-z0-9]+ ){1,2}game previews?',k):return 'Game preview'
    if re.fullmatch(r'(?:special |game |cover )?features?|articles|cover stor(?:y|ies)|game spotlights?|spotlights?|game profiles?|interviews?|inside stor(?:y|ies)|behind the scenes|special reports?|game of the month',k):return 'Game feature / article'
    if re.fullmatch(r'(?:regular )?(?:departments|columns|regulars)',k):return 'department'
    if re.fullmatch(r'(?:reader(?:s|s\')? (?:letters|mail|mailbag|questions|tips)|letters(?: to the editor)?|mailbag|editorial|from the editor|high scores|news briefs|release calendar|coming attractions|industry news|editor s desk|editorial desk)',k):return 'department'
    if k in ('index','game index','game directory','directory','directories','references','game references'):return 'reference'
    if re.fullmatch(r'(?:complete |game |level )?(?:walk ?throughs?|solutions?)|walk ?throughs?',k):return 'Walkthrough'
    if re.fullmatch(r'(?:game )?genie(?: codes?)?|(?:game )?(?:genie )?(?:cheat )?codes?|code lists?|(?:game )?cheat sheets?|(?:game )?cheats?|(?:game )?passwords?|passcodes?|(?:game )?secrets?|hints?|(?:game )?maps?|level maps?|boss guides?|level guides?|maps? and diagrams?',k):return 'Strategy guide'
    if re.fullmatch(r'(?:[a-z0-9]+ )*(?:super )?strateg(?:y|ies)(?: guides?)?',k):return 'Strategy guide'
    if re.fullmatch(r'(?:[a-z0-9]+ )*(?:tips|tricks|cheats|passwords)(?: (?:and )?(?:secrets|tricks|tips|codes|passwords|cheats)){0,3}(?: guides?)?',k):return 'Strategy guide'
    if re.search(r'\bcover\s?dis[ck]\b',k) and len(k.split())<=10:return 'coverdisk'
    return None


def contents_section_platform(title):
    """Return a platform only when the printed category explicitly names one."""
    k=' '.join(tokens(title))
    for alias,platform in sorted(PLATFORM_HEADINGS.items(),key=lambda x:len(x[0]),reverse=True):
        a=' '.join(tokens(alias))
        if a and (k==a or k.startswith(a+' ')):
            return platform
    return None


def contents_column_model(rows,width):
    """Infer column lanes from repeated text left edges; return conservative horizontal bands."""
    candidates=[r for r in rows if coords(r) and not re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',r[0].strip()) and len(tokens(r[0]))>=1 and len(r[0].strip())>=4]
    xs=sorted(r[1] for r in candidates)
    clusters=[]; threshold=max(48,width*.075)
    for x in xs:
        if not clusters or abs(x-statistics.median(clusters[-1]))>threshold:clusters.append([x])
        else:clusters[-1].append(x)
    clusters=[c for c in clusters if len(c)>=2]
    if len(clusters)<2:return [(0.0,float(width))]
    if len(clusters)>4:clusters=sorted(clusters,key=len,reverse=True)[:4];clusters.sort(key=lambda c:statistics.median(c))
    centers=[statistics.median(c) for c in clusters]
    edges=[0.0]+centers[1:]+[float(width)]
    return [(edges[i],edges[i+1]) for i in range(len(centers))]


def contents_column_index(row,bounds):
    if len(bounds)<=1:return 0
    x,y,w,h=row[1:5]
    is_number=bool(re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',row[0].strip()))
    point=x+w/2 if is_number else x+min(w, max(8,w*.12))
    for i,(left,right) in enumerate(bounds):
        if left<=point<right or (i==len(bounds)-1 and point<=right):return i
    return min(range(len(bounds)),key=lambda i:abs(point-(bounds[i][0]+bounds[i][1])/2))


def toc_layout_profile(p,source):
    """Score generic TOC strategies from the page's visual structure, not its publication name."""
    rows=[r for r in p.get(source,[]) if coords(r)]
    if not rows:return {'strategy':'flat_list','confidence':0.0,'score':0.0,'columns':1,'category_count':0,'signals':[]}
    width=max(r[1]+r[3] for r in rows); bounds=contents_column_model(rows,width)
    groups=contents_groups(p,source); category_count=sum(role!='editorial' for _,role,_ in groups)
    heights=[r[4] for r in rows if len(tokens(r[0]))>=1 and len(r[0].strip())>=4 and r[4]>0]
    median_h=statistics.median(heights) if heights else 1
    large=sum(1 for r in rows if len(tokens(r[0]))>=1 and len(r[0].strip())>=4 and r[4]>=median_h*1.35)
    locators=sum(1 for r in rows if re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',r[0].strip()))
    column_count=len(bounds)
    scores={
        'flat_list':0.45+(0.20 if category_count<2 else 0)+(0.10 if column_count==1 else 0),
        'multi_column':0.18+(0.55 if column_count>=2 else 0)+(0.05 if locators>=3 else 0),
        'editorial_graphic':0.18+(0.35 if large>=2 else 0)+(0.28 if locators>=2 else 0)+(0.15 if category_count==1 else 0),
        'hierarchical':0.18+(0.58 if category_count>=2 else 0)+(0.08 if column_count>=2 else 0)
    }
    strategy=max(scores,key=scores.get); score=scores[strategy]
    signals=[]
    if category_count:signals.append(f'{category_count} explicit category headings')
    if column_count>1:signals.append(f'{column_count} text columns')
    if large:signals.append(f'{large} display-sized text blocks')
    if locators:signals.append(f'{locators} standalone page locators')
    return {'strategy':strategy,'confidence':round(min(.99,.55+max(0,score-.45)*.8),2),'score':round(score,3),'columns':column_count,'category_count':category_count,'signals':signals,'scores':{k:round(v,3) for k,v in scores.items()}}


def attach_contents_descriptions(p,entries,source):
    """Attach short, same-column descriptive copy to a TOC entry without absorbing the next heading."""
    rows=[r for r in p.get(source,[]) if coords(r)]
    if not rows or not entries:return
    width=max(r[1]+r[3] for r in rows); bounds=contents_column_model(rows,width)
    for entry in entries:
        x,y,w,h=entry['box']; lane=contents_column_index(['',x,y,w,h],bounds)
        later=[q['box'][1] for q in entries if q is not entry and q['box'][1]>y+h*.35 and contents_column_index(['',q['box'][0],q['box'][1],q['box'][2],q['box'][3]],bounds)==lane]
        next_y=min(later) if later else y+max(4*h,140)
        candidates=[]
        for row in rows:
            text=row[0].strip(); rx,ry,rw,rh=row[1:5]
            if contents_column_index(row,bounds)!=lane or ry<y+h*.55 or ry>=next_y-1:continue
            if re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',text) or contents_category(text):continue
            if len(text)>240 or len(tokens(text))<1:continue
            # Short wrap lines can contain the last game in a review list.
            # Only accept them when they follow accepted body text closely.
            short=len(text)<14 or len(tokens(text))<4 or (len(tokens(text))<7 and not re.search(r'[.!?:,;]',text))
            if short and not any(0<=ry-prev_y<=max(36,rh*2.4) for prev_y,_ in candidates):continue
            if ' '.join(tokens(text))==' '.join(tokens(entry['heading'])):continue
            if re.match(r'(?i)^(?:contents|table of contents|index|copyright|issn|all rights reserved)\b',text):continue
            if rh>max(h*2.5,statistics.median([r[4] for r in rows])*2.2):continue
            candidates.append((ry,text))
        candidates.sort(key=lambda z:z[0])
        lines=[]; seen=set()
        for _,text in candidates[:5]:
            k=' '.join(tokens(text))
            if k and k not in seen:lines.append(text);seen.add(k)
        if lines:
            entry['description_text']=' '.join(lines)[:600]
            entry['description_evidence']=lines

def contents_groups(p,source):
    rows=[r for r in p.get(source,[]) if coords(r)]
    out=[]
    for r in rows:
        t=re.sub(r'(?i)\s+(?:p(?:age)?\.?\s*)\d{1,3}\s*$','',r[0]).strip(' |:')
        role=contents_category(t)
        # A numbered Strategy Central / Reviews Roundup is a named department or article, not a new column header.
        if role and (role=='coverdisk' or not re.search(r'(?i)\s+(?:p(?:age)?\.?\s*)\d{1,3}\s*$',r[0])):out.append((t,role,r))
        elif re.fullmatch(r'(?i)(?:welcome to (?:the |our )?.{2,45}|from the editor|editorial)',t):out.append((t,'editorial',r))
    return out

def contents_hierarchy(entries,pages):
    """Attach children only to observed headings on the same source image/column."""
    groups={}; page_by={p['page']:p for p in pages}
    for n in {r['contents_digital_page'] for r in entries}:
        p=page_by[n]
        for source in ('layout_lines','cached_vision_lines'):
            observed=contents_groups(p,source)
            # One explicit category is enough when it owns article rows on this page;
            # platform and reference headings must not be discarded as isolated labels.
            if not observed:continue
            rows=[r for r in entries if r['contents_digital_page']==n and r['source']==source]
            geom=[q for q in p.get(source,[]) if coords(q)]
            width=max((q[1]+q[3] for q in geom),default=1)
            centers=[]
            for t,role,q in sorted(observed,key=lambda g:g[2][1]+g[2][3]/2):
                if role=='editorial':continue
                cx=q[1]+q[3]/2
                if centers and abs(cx-statistics.mean(centers[-1]))<=width*.14:centers[-1].append(cx)
                else:centers.append([cx])
            lanes=[statistics.mean(c) for c in centers]
            def lane(x):return min(range(len(lanes)),key=lambda i:abs(lanes[i]-x))
            for t,role,q in observed:
                key=' '.join(tokens(t));gid=f'{n}:{key}'
                match=next((r for r in entries if r['contents_digital_page']==n and ' '.join(tokens(r['heading']))==key),None)
                if match:
                    # A numbered reviews/previews/tips block is itself an article,
                    # not merely a parent label. Keep its descriptive game list.
                    leaf=bool(match.get('printed_start') and match.get('description_text') and role not in ('reference','department','editorial','coverdisk'))
                    match.update(section_id=gid,section_role='article' if leaf else 'category',coverage_role=role,section_platform_hint=contents_section_platform(t))
                elif gid not in groups:
                    groups[gid]={'heading':t,'printed_start':None,'contents_digital_page':n,'source':source,'box':list(q[1:5]),'locator_evidence':[q[0]],'layout_method':'category_heading','digital_start':{'digital':None,'method':'unresolved','support':[]},'section_id':gid,'section_role':'category','coverage_role':role,'section_platform_hint':contents_section_platform(t) if role!='editorial' else None}
                if role=='editorial':continue
            for r in rows:
                if r.get('section_role') in ('category','article'):continue
                x,y,w,h=r['box'];cx=x+w/2
                # Use title center, not the printed locator's coordinate. Do not cross a neighboring lane.
                choices=[(t,role,q) for t,role,q in observed if role!='editorial' and q[2]+q[4]*.5<y+h*.5 and lane(q[1]+q[3]/2)==lane(cx)]
                if not choices:continue
                t,role,q=max(choices,key=lambda g:g[2][2]);gid=f'{n}:'+ ' '.join(tokens(t))
                if any(z.get('section_id')==gid and z.get('section_role')=='article' for z in entries):continue
                r.update(parent_section_id=gid,parent_heading=t,section_role='department' if role=='department' else 'reference' if role=='reference' else 'article',coverage_role=role,section_platform_hint=contents_section_platform(t))
    # Keep flat TOCs intact. A category must actually be printed; never fabricate a parent.
    return sorted([*entries,*groups.values()],key=lambda r:(r['contents_digital_page'],r['box'][1],r['box'][0])) if groups or any(r.get('section_role')=='category' for r in entries) else entries


def spread_footer_anchors(pages,label,total):
    name=label.split('|')[0].strip()
    if not name or name=='?':return {}
    mast=r'\s+'.join(re.escape(t) for t in tokens(name))
    if not mast:return {}
    result={}
    for p in pages:
        size=p.get('layout_size') or []
        if len(size)<2 or not all(isinstance(z,(int,float)) and z>0 for z in size[:2]):continue
        w,h=size[:2]
        if w<h*1.15:continue
        halves=[set(),set()]
        for q in p.get('layout_lines',[]):
            if not coords(q) or q[2]<h*.89 or q[3]>w*.48:continue
            t=q[0];m=re.search(r'(?<!\d)(\d{1,3})\s*[|. ]*'+mast+r'\b',t,re.I)
            if not m:m=re.search(mast+r'\b[^\d]{0,40}\s+(\d{1,3})\s*$',t,re.I)
            if m and 1<=int(m[1])<=total*2+8:halves[int(q[1]+q[3]/2>=w/2)].add(int(m[1]))
        if len(halves[0])==len(halves[1])==1:
            a,b=next(iter(halves[0])),next(iter(halves[1]))
            if b==a+1:result[p['page']]=a
    return result


def mixed_contents_entries(p, total):
    """Recover editorial headings from fused masthead/body OCR rows.

    Boxes span both columns, so never pretend the right-hand text has its own
    measured coordinates. Keep the original row as evidence. Missing printed
    locators remain unknown; only independent article evidence may locate them.
    """
    size=p.get('layout_size') or []
    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]):return []
    width,height=size[:2]
    rows=sorted((r for r in p.get('layout_lines',[]) if coords(r)),key=lambda r:r[2])
    markers=[r for r in rows if r[2]<height*.45 and re.search(r'(?i)\b(?:in\s*this issue|table of contents|inside this issue)\W*$',r[0]) and len(tokens(r[0]))<=7]
    if not markers:return []
    marker=markers[0];found=[];parent=None
    for r in rows:
        raw,x,y,w,h=r[:5]
        if y<=marker[2] or y>=height*.86 or h<height*.016:continue
        # Limit fallback to display type, not masthead names or body sentences.
        m=re.search(r'(?<![A-Za-z0-9])([A-Z][A-Z0-9&’–-]*(?:[ \t]+[A-Z][A-Z0-9&’–-]*){0,7})(?:[ \t]+(\d{1,3}))?\s*[|\]}.:]*\s*$',raw)
        if not m:continue
        title=m[1].strip(); number=m[2]
        # A greedy capital run may include the final locator as a word only if
        # it begins with a letter, so a standalone number remains separate.
        role=contents_category(title)
        if number and not (p['page']<int(number)<=total*2+8):continue
        if not role and not number:continue
        if len(title)<4:continue
        if not role and (not parent or parent['coverage_role'] not in ('Strategy guide','Walkthrough','Game review','Game preview','Game feature / article')):continue
        entry=dict(heading=title,printed_start=int(number) if number else None,
            contents_digital_page=p['page'],source='layout_lines',box=list(r[1:5]),locator_evidence=[raw],
            layout_method='mixed_row_suffix',layout_strategy='editorial_graphic',layout_confidence=.72,
            layout_signals=['damaged contents masthead','fused display heading; original coordinates retained'],
            coverage_role=role or parent['coverage_role'],section_role='article',
            section_platform_hint=contents_section_platform(title) or (parent.get('section_platform_hint') if parent else None),
            mixed_row_recovery=True)
        if role and not number:parent=entry
        elif not role and parent:entry['parent_heading']=parent['heading']
        found.append(entry)
    numbered=[r for r in found if r['printed_start'] is not None]
    roles={r['coverage_role'] for r in found if contents_category(r['heading'])}
    merged=sum(r['box'][0]<width*.35 and r['box'][0]+r['box'][2]>width*.55 for r in found)
    if len({r['printed_start'] for r in numbered})<2 or len(roles)<2 or merged<2:return []
    # Preserve only rows near the editorial column or fused across it. Do not
    # concatenate the narrow left-hand masthead rows. No invented title text.
    for i,r in enumerate(found):
        y=r['box'][1]; end=found[i+1]['box'][1] if i+1<len(found) else min(height*.86,y+height*.12)
        lines=[]
        for q in rows:
            text,x,qy,w,h=q[:5]
            if not y+r['box'][3]*.35<qy<end or x+w<width*.46 or h<height*.008:continue
            if len(tokens(text))<2 or len(text)>240 or re.search(r'(.)\1{8,}',text):continue
            # Explicit punctuation is reliable enough to discard a left-side
            # prefix. Other merged rows remain verbatim for corroboration.
            if x<width*.35 and x+w>width*.55:
                parts=re.split(r'\s[;:]\s+',text,maxsplit=1)
                if len(parts)==2:text=parts[1]
            lines.append(text.strip())
        if lines:r.update(description_text=' '.join(lines)[:900],description_evidence=lines)
    # A category with numbered children is a parent, not an article with a
    # missing locator. Other observed category blocks can retain game blurbs.
    for r in found:
        if r['printed_start'] is None and any(q.get('parent_heading')==r['heading'] for q in found):
            r['section_role']='category';r['section_id']=f"{p['page']}:{' '.join(tokens(r['heading']))}"
            for q in found:
                if q.get('parent_heading')==r['heading']:q['parent_section_id']=r['section_id']
    return found


def aligned_numbered_contents(p,total):
    """Recover a repeated left-title/right-folio list with damaged dotted leaders.

    Category spelling repair is confined to a validated geometric list. Never
    fuzzy-match a damaged game title or interpret an ordinary paragraph as one.
    """
    from difflib import SequenceMatcher
    if not 2<=p['page']<=12:return []
    size=p.get('layout_size') or []
    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]):return []
    width,height=size[:2]
    if re.search(r'(?i)\b(?:order now|order yours|mail order|credit card number|postage and handling|call toll free|available at participating retailers)\b',p.get('text','')):return []
    names={'previews':'Game preview','reviews':'Game review','regulars':'department','features':'Game feature / article','strategies':'Strategy guide','walkthroughs':'Walkthrough','departments':'department'}
    best=[]
    for source in ('layout_lines','cached_vision_lines'):
        rows=sorted((r for r in p.get(source,[]) if coords(r) and .06*height<r[2]<.97*height),key=lambda r:r[2])
        numbered=[]
        for r in rows:
            m=re.search(r'(?<![0-9])\s+(\d{1,3})\s*[|\]]?$',r[0])
            if m and p['page']<int(m[1])<=total*2+8 and re.search(r'[A-Za-z]{3}',r[0][:m.start()]):numbered.append((r,int(m[1])))
        if not 8<=len(numbered)<=120:continue
        for seed,_ in numbered:
            lane=[(r,n) for r,n in numbered if abs(r[1]-seed[1])<=width*.035 and abs(r[1]+r[3]-seed[1]-seed[3])<=width*.05 and .5*seed[4]<=r[4]<=1.8*seed[4]]
            if len({n for _,n in lane})<8:continue
            y0,y1=lane[0][0][2],lane[-1][0][2]
            if y1-y0<height*.20:continue
            # Repeated dot leaders are independent evidence of navigation, not a price list.
            if sum(bool(re.search(r'(?:[.·…]\s*){3,}',r[0])) for r,_ in lane)<5:continue
            groups=[]
            for r in rows:
                if not y0-height*.08<=r[2]<=y1 or abs(r[1]-seed[1])>width*.035 or r[3]>seed[3]*.75:continue
                k=''.join(tokens(r[0]));scores=sorted(((SequenceMatcher(None,k,n).ratio(),n) for n in names),reverse=True)
                if scores[0][0]>=.76 and scores[0][0]-scores[1][0]>=.045:
                    groups.append((r,scores[0][1]))
            if len({n for _,n in groups})<2:continue
            if sum(any(q[2]<r[2] for q,_ in groups) for r,_ in lane)<8:continue
            result=[]
            for r,name in groups:
                heading=name.title();gid=f'{p["page"]}:{name}'
                result.append(dict(heading=heading,printed_start=None,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[r[0]],layout_method='aligned_numbered_category',section_role='category',section_id=gid,coverage_role=names[name],section_platform_hint=None,numbered_structure=True))
            for r,n in lane:
                parents=[(q,name) for q,name in groups if q[2]<r[2]]
                if not parents:continue
                _,name=parents[-1]; raw=re.sub(r'\s+\d{1,3}\s*[|\]]?$','',r[0]).strip()
                leader=re.search(r'(?:[.·…]\s*){2,}',raw)
                # A clean dotted prefix may contain a full title. If dots are
                # badly corrupted, keep the reading as unverified evidence only.
                clean=bool(leader)
                title=raw[:leader.start()].strip(' .:;–—-') if clean else raw
                if clean:title=re.split(r'\s+[*•©®™]+[. ]*',title,maxsplit=1)[0].strip()
                # A suffix of OCR junk before a leader is not a confident title.
                if len(tokens(title))>12 or re.search(r"[^\w\s&\-:’'.,!?/()]",title):clean=False
                role=names[name]; section='department' if role=='department' else 'article'
                guide=re.fullmatch(r'(?i)(.+?)\s+(?:guide|walkthrough|strategy guide)',title) if clean and role=='department' else None
                if guide:role='Strategy guide';section='article'
                result.append(dict(heading=title or raw,printed_start=n,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[r[0]],layout_method='aligned_numbered_row',section_role=section,parent_section_id=f'{p["page"]}:{name}',parent_heading=name.title(),coverage_role=role,section_platform_hint=None,numbered_structure=True,heading_unverified=not clean,**({'game_title_hint':guide[1]} if guide else {})))
            # Keep rows whose page number was unreadable, but never invent a locator.
            numbered_boxes={tuple(r[1:5]) for r,_ in lane}
            group_boxes={tuple(r[1:5]) for r,_ in groups}
            for r in rows:
                if tuple(r[1:5]) in numbered_boxes|group_boxes or not y0<=r[2]<=y1+seed[4]*2:continue
                if abs(r[1]-seed[1])>width*.035 or abs(r[1]+r[3]-seed[1]-seed[3])>width*.065:continue
                if not .5*seed[4]<=r[4]<=1.8*seed[4]:continue
                parents=[(q,name) for q,name in groups if q[2]<r[2]]
                if not parents:continue
                _,name=parents[-1]; leader=re.search(r'(?:[.·…]\s*){2,}',r[0]); title=r[0][:leader.start()].strip() if leader else r[0]
                if not re.search(r'[A-Za-z]{3}',title):continue
                result.append(dict(heading=title,printed_start=None,contents_digital_page=p['page'],source=source,box=list(r[1:5]),locator_evidence=[r[0]],layout_method='aligned_numbered_row_missing_folio',section_role='department' if names[name]=='department' else 'article',parent_section_id=f'{p["page"]}:{name}',parent_heading=name.title(),coverage_role=names[name],section_platform_hint=None,numbered_structure=True,heading_unverified=not bool(leader)))
            if len(result)>len(best):best=result
    return best


def corroborate_numbered_offsets(rows,pages,total):
    """Infer a bounded printed/digital offset from independent full-title hits."""
    if not any(r.get('numbered_structure') for r in rows):return
    body={p['page']:' '.join(tokens(p.get('text',''))) for p in pages if not strong_promotion(p)}
    offsets=defaultdict(list)
    for r in rows:
        n=r.get('printed_start');key=' '.join(tokens(r.get('game_title_hint') or r['heading']))
        if not r.get('numbered_structure') or r.get('heading_unverified') or r.get('section_role')!='article' or not n or len(tokens(key))<2:continue
        hits=[d for d in range(max(r['contents_digital_page']+1,n-3),min(total,n+3)+1) if re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',body.get(d,''))]
        if hits:offsets[min(hits)-n].append((n,min(hits)))
    if not offsets:return
    off,support=max(offsets.items(),key=lambda x:len(x[1]))
    if len(support)<5 or len(support)<.75*sum(map(len,offsets.values())):return
    lo,hi=min(n for n,d in support),max(n for n,d in support)
    for r in rows:
        n=r.get('printed_start')
        if not r.get('numbered_structure') or not n or r['digital_start'].get('digital') is not None or not lo<=n<=hi+4:continue
        d=n+off
        if not r['contents_digital_page']<d<=total:continue
        # A small extension beyond the last anchor requires its own title evidence.
        if n>hi:
            key=' '.join(tokens(r.get('game_title_hint') or r['heading']))
            if r.get('heading_unverified') or not any(re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',body.get(q,'')) for q in (d,d+1)):continue
        r['digital_start']={'digital':d,'method':'corroborated_toc_title_offset','support':[{'printed':a,'digital':b} for a,b in support]}


def printed_contents(pages, label, year, total, search_pages=None, region_records=None):
    """Contents-only navigation, independent of catalog/game matching.
    Retain printed locators and source pages even if destination cannot be mapped.
    """
    def heading(t):
        t=' '.join(t.split()).strip(' |_.–—-')
        if not 4<=len(t)<=145 or len(tokens(t))>19 or not re.search(r'[A-Za-z]{3}',t): return ''
        if re.search(r'(?i)^(?:see (?:pg|page)|page\s+|copyright|available|published|subscribe|check out|you |your |we |get the |compare your |jump into |avoid |keep )|[©]|\b(?:all rights reserved|trademarks? of|see (?:pg|page))\b',t): return ''
        return t
    def rows_for(p, source, strategy='flat_list'):
        rows=[r for r in p.get(source,[]) if coords(r)]
        if not rows:return []
        w=max(r[1]+r[3] for r in rows); h=max(r[2]+r[4] for r in rows)
        if not w or not h:return []
        result=[]; used=set(); column_bounds=contents_column_model(rows,w)
        graphic=explicit_contents_heading(p)
        gap_ratio=.98 if graphic or strategy=='editorial_graphic' else .72 if strategy in ('multi_column','hierarchical') else .88
        baseline_ratio=.95 if strategy=='editorial_graphic' else .70 if strategy in ('multi_column','hierarchical') else .85
        def add(n,t,r,kind,number=None):
            # A locator and the first title line may be fused into one OCR row.
            # Complete obvious line wraps before deduplication, regardless of locator style.
            rx,ry,tw,th=r[1:5]
            evidence=[number[0],r[0]] if number else [r[0]]
            if t.count('(')>t.count(')') or re.search(r'(?i)\b(?:the|of|and|in|a|to)\s*$',t):
                next_rows=[q for q in rows if 0<q[2]-ry<=th*2.2 and abs(q[1]-rx)<=max(24,w*.10) and .70*th<=q[4]<=1.4*th and heading(q[0]) and not re.match(r'^\d+\s',q[0])]
                if next_rows:
                    continuation=min(next_rows,key=lambda q:q[2]); t+=' '+continuation[0]; evidence.append(continuation[0])
            t=heading(t)
            if not t or not 1<=n<=total*2+8:return
            mast=label.split('|')[0].strip()
            if mast and mast!='?' and ry>=h*.89 and ' '.join(tokens(mast)) in ' '.join(tokens(t)):return
            result.append({'heading':t,'printed_start':n,'contents_digital_page':p['page'],'source':source,'box':list(r[1:5]),'locator_evidence':evidence,'layout_method':kind,'layout_strategy':strategy})
        numbers=[r for r in rows if re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',r[0].strip())]
        # A standalone locator can be on either side of a mixed-case title.
        for n in numbers:
            x,y,rw,rh=n[1:5]; cy=y+rh/2
            options=[]
            for j,r in enumerate(rows):
                t,rx,ry,tw,th=r[:5]; gap=max(rx-x-rw,x-rx-tw)
                aligned=abs(ry+th/2-cy)<=max(5,min(th,rh)*(baseline_ratio if re.match(r'(?i)p',n[0]) else baseline_ratio*.62))
                if graphic and min(ry+th,y+rh)>max(ry,y): aligned=True
                if r is n or (len(column_bounds)>1 and contents_column_index(r,column_bounds)!=contents_column_index(n,column_bounds)) or gap< -3 or gap>(column_bounds[contents_column_index(n,column_bounds)][1]-column_bounds[contents_column_index(n,column_bounds)][0])*gap_ratio or not aligned or not heading(t):continue
                if re.fullmatch(r'(?i)(?:p(?:age)?\.?\s*)?\d{1,3}',t.strip()) or re.match(r'^\d{1,3}\s+',t) or th<rh*(.20 if graphic else .35) or th>rh*(5 if graphic else 2.5):continue
                options.append((max(0,gap)+abs(ry+th/2-cy)*3,j,r))
            if not options:continue
            _,j,r=min(options,key=lambda v:v[0]); used.add(j)
            text=r[0]; rx,ry,tw,th=r[1:5]
            add(int(re.search(r'\d+',n[0])[0]),text,r,'separate_locator',n)
        for j,r in enumerate(rows):
            if j in used:continue
            t=r[0].strip(' |');
            # Printed folios often appear inside a box or with OCR-damaged closing punctuation.
            t=re.sub(r'(?<=\d)\s*[\]|}]+\s*$','',t)
            m=re.fullmatch(r'(?i)(.+?)\s+(?:p(?:age)?\.?\s*)(\d{1,3})',t)
            if m:add(int(m[2]),m[1],r,'explicit_page_locator');continue
            m=re.fullmatch(r'(\d{1,3})\s*[.·:–—-]?\s+(.+)',t)
            if m:add(int(m[1]),m[2],r,'leading_locator');continue
            m=re.fullmatch(r'(.+?)(?:\s*[.·…]{2,}\s*|\s+[—–-]\s*|\s+)(\d{1,3})',t)
            # A compact numbered list is common even when each heading occupies
            # only a small fraction of the page. Require other aligned numbered
            # rows, an explicit contents marker and future, distinct locators.
            compact=False
            if m and graphic and int(m[2])>p['page'] and len(tokens(m[1]))<=12:
                lane=contents_column_index(r,column_bounds)
                peers=set()
                for q in rows:
                    if contents_column_index(q,column_bounds)!=lane or abs(q[1]-r[1])>max(24,w*.07) or q[4]<r[4]*.55 or q[4]>r[4]*1.8:continue
                    qm=re.fullmatch(r'(.+?)\s+(\d{1,3})\s*[\]|}]*',q[0].strip())
                    if qm and heading(qm[1]) and p['page']<int(qm[2])<=total*2+8 and len(tokens(qm[1]))<=12:peers.add(int(qm[2]))
                compact=len(peers)>=3
            if m and (r[3]>=w*.40 or re.search(r'[.·…]{2,}',t) or compact):
                add(int(m[2]),m[1],r,'trailing_locator')
        return result
    detected=list(region_records or []); prior=None
    for p in ([] if region_records is not None else pages):
        if search_pages is not None and p['page'] not in search_pages:continue
        if p['page']==1 or (p['page']>12 and not explicit_contents_heading(p)) or strong_promotion(p):continue
        digest=editorial_digest_entries(p)
        numbered=aligned_numbered_contents(p,total)
        rows=[]; profiles={source:toc_layout_profile(p,source) for source in ('layout_lines','cached_vision_lines')}
        page_profile=max(profiles.values(),key=lambda z:z.get('score',0))
        for source in ('layout_lines','cached_vision_lines'):
            if p.get(source):rows.extend(rows_for(p,source,profiles[source]['strategy']))
        # Prefer clean separated vision readings but retain distinct headings sharing a page.
        by={}
        for r in sorted(rows,key=lambda r:(r['heading'].count('(')>r['heading'].count(')') or bool(re.search(r'(?i)\b(?:the|of|and|in|a|to)$',r['heading'])),r['source']!='cached_vision_lines',r['layout_method']!='separate_locator',-len(r['heading']))):
            k=r['printed_start']; key=' '.join(tokens(r['heading']))
            existing=by.setdefault(k,[])
            if any(key==a or a.startswith(key+' ') for a,_ in existing):continue
            # A full reading of the same heading takes precedence over a truncated prefix.
            existing[:]=[(a,x) for a,x in existing if not key.startswith(a+' ')]
            # Prefer vision for conflicting OCR at a single printed locator; do not invent a heading.
            if existing and any(x['source']=='cached_vision_lines' for _,x in existing) and r['source']!='cached_vision_lines':continue
            existing.append((key,r))
        entries=[r for k in sorted(by) for _,r in by[k]]
        for entry in entries:
            profile=profiles.get(entry['source'],page_profile)
            entry['layout_strategy']=profile['strategy'];entry['layout_confidence']=profile['confidence'];entry['layout_signals']=profile['signals']
        for source in ('layout_lines','cached_vision_lines'):
            attach_contents_descriptions(p,[r for r in entries if r['source']==source],source)
        # Dense alphabetical game indexes are not feature/department TOCs even
        # when they carry a Contents masthead. Look for display hierarchy or
        # leading numbered heading rows instead of ordinary directory lines.
        layout=[r for r in p.get('layout_lines',[]) if coords(r) and len(tokens(r[0]))>=1 and len(r[0].strip())>=4]
        body_height=statistics.median(r[4] for r in layout) if layout else 0
        display_count=sum(r['box'][3]>=body_height*1.35 for r in entries if body_height and r['source']=='layout_lines')
        leading_count=sum(r['layout_method']=='leading_locator' or (r['layout_method']=='separate_locator' and isinstance(r['locator_evidence'],list) and any(coords(q) and q[0].strip()==r['locator_evidence'][0].strip() and q[1]<r['box'][0] and abs(q[2]-r['box'][1])<r['box'][3] for q in p.get(r['source'],[]))) for r in entries)
        group_count=max((len(contents_groups(p,source)) for source in ('layout_lines','cached_vision_lines')),default=0)
        explicit=explicit_contents_heading(p)
        explicit_directory=any(contents_category(q[0])=='reference' for q in layout)
        if len(layout)>65 and display_count<3 and group_count<2 and (not explicit or explicit_directory) and not digest:continue
        imprint=bool(re.search(r'(?i)\b(?:ISSN|all rights reserved|published monthly)\b|©',p.get('text','')))
        locators={r['printed_start'] for r in entries}
        continuation=prior is not None and p['page']==prior+1 and len(locators)>=4 and len(locators&{r['printed_start'] for r in detected})<=1
        editorial_groups={role for source in ('layout_lines','cached_vision_lines') for _,role,_ in contents_groups(p,source) if role not in ('reference','editorial','coverdisk')}
        structured=not explicit_directory and len(editorial_groups)>=2 and len(locators)>=4 and (display_count>=2 or leading_count>=3)
        mixed=mixed_contents_entries(p,total)
        if numbered and not explicit and not digest and len(numbered)>len(mixed):
            detected.extend(numbered);prior=p['page']
        elif mixed and (not explicit or len(locators)<=len([r for r in mixed if r['printed_start'] is not None]) and len(mixed)>len(entries)):
            detected.extend(mixed);prior=p['page']
        elif len(locators)>=2 and (explicit or structured or (imprint and len(locators)>=4 and (display_count>=3 or leading_count>=4)) or continuation):
            detected.extend(entries);prior=p['page']
        elif digest:
            detected.extend(digest);prior=p['page']
    if not detected:return []
    # Use existing anchored pagination. Add standalone footer folios only when a
    # stable offset is corroborated on several distinct digital pages.
    try: footer_evidence,locate=footer_map(pages,label,year,time.monotonic()+2)
    except TimeoutError:
        footer_evidence={};locate=lambda n:{'digital':None,'method':'unresolved','support':[]}
    anchors=[]
    for p in pages:
        h=(p.get('layout_size') or [0,0])[1]
        if not isinstance(h,(int,float)) or not h:continue
        nums={int(r[0].strip()) for r in p.get('layout_lines',[]) if coords(r) and r[2]>=h*.89 and re.fullmatch(r'\d{1,3}',r[0].strip()) and 1<=int(r[0].strip())<=total*2+8 and abs(p['page']-int(r[0].strip()))<=12}
        if len(nums)==1:
            n=next(iter(nums));anchors.append((n,p['page']))
    offsets=Counter(d-n for n,d in anchors)
    stable=offsets.most_common(1)
    valid=stable and stable[0][1]>=3 and stable[0][1]>=len(anchors)*.8
    spreads=spread_footer_anchors(pages,label,total)
    seen=set();out=[]
    for r in detected:
        n=r['printed_start'];k=(' '.join(tokens(r['heading'])),n)
        if k in seen:continue
        seen.add(k);mapping=locate(n) if n is not None else {'digital':None,'method':'missing_printed_locator','support':[]}
        if n is None:
            out.append({**r,'digital_start':mapping});continue
        exact_spreads=[d for d,a in spreads.items() if n in (a,a+1)]
        if len(exact_spreads)==1:
            d=exact_spreads[0];mapping={'digital':d,'method':'paired_spread_footer','support':[{'printed':spreads[d],'digital':d},{'printed':spreads[d]+1,'digital':d}]}
        elif spreads:
            # Interpolate only between paired anchors with a constant two-page stride,
            # and only if every intervening digital image is itself landscape.
            mapping={'digital':None,'method':'unresolved_spread_pagination','support':[]}
            left=[(d,a) for d,a in spreads.items() if a+1<n];right=[(d,a) for d,a in spreads.items() if a>n]
            if left and right:
                ld,la=max(left,key=lambda z:z[1]);rd,ra=min(right,key=lambda z:z[1]);d=ld+(n-la)//2
                interval=[q for q in pages if ld<=q['page']<=rd]
                if rd>ld and ra-la==2*(rd-ld) and len(interval)==rd-ld+1 and all(len(q.get('layout_size') or [])>=2 and q['layout_size'][0] and q['layout_size'][1] and q['layout_size'][0]>=q['layout_size'][1]*1.15 for q in interval) and all(a==la+2*(b-ld) for b,a in spreads.items() if ld<=b<=rd):
                    mapping={'digital':d,'method':'corroborated_spread_stride','support':[{'printed':la,'digital':ld},{'printed':ra,'digital':rd}]}
        if mapping['digital'] is None and valid and not spreads:
            off=stable[0][0];support=[(a,b) for a,b in anchors if b-a==off];d=n+off
            if 1<=d<=total and min(a for a,b in support)<=n<=max(a for a,b in support) and not any(a==n and b!=d for a,b in anchors):
                mapping={'digital':d,'method':'corroborated_footer_offset','support':[{'printed':a,'digital':b} for a,b in support]}
        if mapping['digital'] is None and r.get('mixed_row_recovery') and not spreads and not contents_category(r['heading']):
            support=footer_evidence.get('anchors',[])
            # Extend a single consistent offset by at most one short feature
            # before the first known footer, with independent title evidence.
            if len(support)>=3 and len({a['offset'] for a in support})==1 and not footer_evidence.get('conflicts') and not footer_evidence.get('unconfirmed_anchors'):
                d=n+support[0]['offset']; key=' '.join(tokens(r['heading']))
                nearby=[q for q in pages if q['page'] in (d,d+1) and not strong_promotion(q) and re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',' '.join(tokens(q.get('text',''))))]
                if len(key)>=5 and r['contents_digital_page']<d<=total and nearby and min(abs(d-a['digital']) for a in support)<=8:
                    mapping={'digital':d,'method':'corroborated_offset_adjacent_title','support':support+[{'digital':q['page'],'title_evidence':r['heading']} for q in nearby]}
        if mapping['digital'] is not None and not 1<=mapping['digital']<=total:mapping={'digital':None,'method':'unresolved','support':[]}
        out.append({**r,'digital_start':mapping})
    corroborate_numbered_offsets(out,pages,total)
    recovered=[r for r in out if r.get('mixed_row_recovery') or r.get('unnumbered_summary') or r.get('numbered_structure') or r.get('region_structure')]
    normal=[r for r in out if not (r.get('mixed_row_recovery') or r.get('unnumbered_summary') or r.get('numbered_structure') or r.get('region_structure'))]
    result=sorted([*contents_hierarchy(normal,pages),*recovered],key=lambda r:(r['contents_digital_page'],r['box'][1],r['box'][0])) if recovered else contents_hierarchy(normal,pages)
    for entry in result:
        if entry.get('printed_start') and not entry.get('section_role'):
            entry.update(section_role='article',coverage_role='Game feature / article')
    return result


def section_report(ranked,pages,toc,label,year,deadline):
    toc_pages={t['page'] for t in toc}; pmap={p['page']:p for p in pages}; total=len(pages)
    found={n:section_locators(pmap[n],total) for n in toc_pages}
    # Follow at most two immediate pages only when the preceding TOC contains
    # several feature starts and the next page has several later numbered headings.
    continuations=[]
    for n in sorted(toc_pages):
        if len({x['printed_start'] for x in found[n]})<3: continue
        prior=found[n]
        for k in (n+1,n+2):
            if k in toc_pages or k not in pmap or k>min(12,total): break
            rows=section_locators(pmap[k],total)
            distinct={x['printed_start'] for x in rows}
            if len(distinct)<3 or sum(z>min(x['printed_start'] for x in prior) for z in distinct)<3: break
            found[k]=rows; continuations.append(k); prior=rows
    mapping,locate=footer_map(pages,label,year,deadline)
    obs=[x for n in sorted(found) for x in found[n]]
    starts=sorted({x['printed_start'] for x in obs})
    bytitle=defaultdict(list)
    for h in ranked: bytitle[h['title_key']].append(h)
    records=[]
    for n in starts:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired building section leads')
        observations=[x for x in obs if x['printed_start']==n]
        # Preserve alternate OCR readings; prefer clean vision over fused OCR.
        best=min(observations,key=lambda x:(x['source']!='cached_vision_lines',-(x['box'][0]+x['box'][2]),-len(x['heading'])))
        heading=best['heading']; hk=' '.join(tokens(heading))
        nxt=next((x for x in starts if x>n),None)
        start=locate(n); end=locate(nxt-1) if nxt else {'digital':None,'method':'no_next_locator','support':[]}
        # TOC end is an upper bound only; unnumbered headings, inserts, or
        # omitted entries may occur between locators. Never certify a range.
        a,b=start['digital'],end['digital']
        candidate_pages=list(range(a,b+1)) if a and b and a<=b else []
        exact_keys=[k for k,items in bytitle.items() if k==hk or any(hk in x.get('matched_alias_keys',[]) for x in items)]
        title_options=[]
        for k in exact_keys:
            games={str(g['id']):g for h in bytitle[k] for g in h.get('eligible_catalog_candidates',[])}
            supported=sorted({h['page'] for h in bytitle[k] if h['page'] in candidate_pages or (a is not None and h['page']==a)})
            title_options.append({'title_key':k,'method':'exact_heading_or_catalog_alias','catalog_candidates':list(games.values()),'title_mention_digital_pages':supported})
        if not title_options and a is not None:
            # Only propose an identity for review, never use this as a match.
            generic={'second','first','quest','world','power','information','feature','round','guide','game','player','players','watch','corner','editor','classified','journal','contest','spotlight','issue','next','baseball','loaded','playing'}
            distinctive={t for t in tokens(heading) if len(t)>=5 and t not in generic}
            window=set(candidate_pages[:10]) if candidate_pages else set(range(a,min(total,a+7)+1))
            contextual=[]
            for k,items in bytitle.items():
                if not distinctive.intersection(tokens(k)) or len(tokens(k))<2: continue
                local=[h for h in items if h['page'] in window and h.get('eligible_catalog_candidates')]
                if not local: continue
                games={str(g['id']):g for h in local for g in h['eligible_catalog_candidates']}
                contextual.append({'title_key':k,'method':'shared_distinctive_word_near_section_start_review_only','catalog_candidates':list(games.values()),'title_mention_digital_pages':sorted({h['page'] for h in local})})
            if len(contextual)==1: title_options=contextual
        records.append({'heading':heading,'contents_observations':observations,'printed_start':n,'next_printed_locator':nxt,'printed_end_upper_bound':nxt-1 if nxt else None,
                        'digital_start':start,'digital_end_upper_bound':end,'possible_digital_pages':candidate_pages,
                        'no_readable_text_pages':[i for i in candidate_pages if not pmap[i]['text'].strip() and not pmap[i]['cached_vision_lines']],
                        'title_options':title_options,'status':'unverified_section_lead','note':'TOC-based navigation proposal, not a confirmed article or game link. The next known locator is an upper bound, not proof of article length.'})
    return {'contents_pages':sorted(toc_pages),'possible_contents_continuation_pages':sorted(set(continuations)),'footer_mapping':mapping,'sections':records,'note':'Separate experimental navigation report; original candidate rankings unchanged. No metadata changed.'}

# Independent directory-profile extraction. A profile is not a review or walkthrough.
PROFILE_BY = re.compile(r'^\s*BY\s+([A-Z][A-Z0-9 .&’\'-]{1,45})\s*$', re.I)
PROFILE_GENERIC = set('action adventure arcade basketball boxing combat driving football golf puzzle racing roleplaying shooter simulation soccer sports strategy tennis theme title volleyball wrestling'.split())
PROFILE_PLATFORMS = [('Sega Genesis',r'\b(?:genesis|mega drive)\b'),('Sega Game Gear',r'\bgame gear\b'),('Sega CD',r'\b(?:sega[ -]?cd|cd[ -]?rom)\b'),('Sega Master System',r'\bmaster system\b'),('Nintendo Entertainment System',r'\b(?:nes|nintendo entertainment system)\b'),('Super Nintendo Entertainment System',r'\b(?:snes|super nintendo)\b')]
def profile_report(ranked,pages,sections,deadline):
    hits=defaultdict(list)
    for h in ranked: hits[h['page']].append(h)
    records=[]; detected=[]; excluded=[]; unresolved=[]
    for p in pages:
        if time.monotonic()>=deadline: raise TimeoutError('Budget expired extracting game profiles')
        page=p['page']; size=p.get('layout_size') or []
        if len(size)<2 or not all(isinstance(x,(int,float)) and x>0 for x in size[:2]): continue
        W,H=size[:2]; lines=[r for r in p['layout_lines'] if coords(r)]
        by=[r for r in lines if PROFILE_BY.fullmatch(r[0]) and r[3]<W*.45 and r[4]<H*.05]
        labels=[r for r in lines if re.search(r'\b(?:theme|cart\s*size|cartsize)\b',r[0],re.I)]
        # Repeated bylines AND repeated metadata, or exceptionally dense bylines.
        if len(by)<3 or (len(labels)<2 and len(by)<6): continue
        if page==1 or strong_promotion(p) or re.search(r'\b(?:reader service card|introductory subscription)\b',p['text'],re.I):
            excluded.append(page); continue
        detected.append(page)
        # A repeated vertical platform rail is strong page-level evidence only if legible.
        rails=[r[0] for r in lines if r[4]>H*.45 and r[3]<W*.12]
        rail_platforms={name for name,pat in PROFILE_PLATFORMS if any(len(re.findall(pat,t,re.I))>=2 for t in rails)}
        for anchor in by:
            ax,ay,aw,ah=anchor[1:5]; column=0 if ax+aw/2<W/2 else 1
            # Build the paragraph immediately above this publisher line from the same column.
            def samecol(r): return (0 if r[1]+r[3]/2<W/2 else 1)==column
            prior=[r[2] for r in by if samecol(r) and r[2]<ay]
            lower=max(ay-H*.15, max(prior,default=0)+ah)
            body=[r for r in lines if samecol(r) and lower<r[2]<ay and abs((r[1]+r[3]/2)-(ax+aw/2))<W*.15 and len(tokens(r[0]))>=3 and not PROFILE_BY.fullmatch(r[0]) and not re.search(r'\b(?:theme|cart\s*size|cartsize)\b',r[0],re.I) and r[4]<H*.04]
            body.sort(key=lambda r:r[2]); paragraph=[]; prev=ay
            for r in reversed(body):
                if prev-r[2]>H*.055: break
                paragraph.append(r); prev=r[2]
            paragraph.reverse()
            if len(paragraph)<2 or sum(len(tokens(r[0])) for r in paragraph)<12: continue
            top=paragraph[0][2]; text=' '.join(r[0] for r in paragraph); pub=PROFILE_BY.fullmatch(anchor[0]).group(1)
            # The title belongs to this block only if it occurs above the paragraph,
            # not merely somewhere on the page or in a description of another game.
            heads=[r for r in lines if samecol(r) and lower<=r[2]<top and top-r[2]<H*.105 and r[1]<paragraph[0][1]+W*.08 and r[4]<H*.1]
            heads.sort(key=lambda r:(r[2],r[1])); keys=[]
            for h in hits[page]:
                if not h.get('eligible_catalog_candidates'): continue
                canonical=h['title_key']; aliases=h.get('matched_alias_keys',[])
                matches=[]
                for i,r in enumerate(heads):
                    strings=[r[0]]
                    if i+1<len(heads):
                        nxt=heads[i+1]
                        if abs(nxt[1]-r[1])<W*.06 and 0<nxt[2]-r[2]<H*.027: strings.append(r[0]+' '+nxt[0])
                    for raw in strings:
                        k=' '.join(tokens(raw))
                        if not k or k in PROFILE_GENERIC: continue
                        if k==canonical or numeric_key(k)==numeric_key(canonical) or (k in aliases and len(k.split())>=2):
                            # Do not resolve a shortened heading if a following line completes a different title.
                            if len(strings)>1 and raw==strings[0] and k in aliases: continue
                            matches.append((len(k.split()),raw,r))
                if matches:
                    best=max(matches,key=lambda x:x[0]); keys.append((h,best))
            # Multi-title blocks remain unresolved, rather than choosing an arbitrary game.
            keys.sort(key=lambda x:x[1][0],reverse=True)
            if len(keys)>1 and keys[0][1][0]>keys[1][1][0] and tokens(keys[1][1][1])==tokens(keys[0][1][1])[:keys[1][1][0]]: keys=keys[:1]
            explicit={name for name,pat in PROFILE_PLATFORMS if re.search(pat,text,re.I)}
            platforms=sorted(explicit or rail_platforms)
            common={'digital_page':page,'publisher_text':pub,'description_ocr':text,'description_boxes':paragraph,'publisher_box':anchor,'platform_hints':platforms,'platform_evidence_scope':'profile_text' if explicit else 'page_rail' if rail_platforms else 'unknown','kind':'Game profile / catalog description','status':'unverified_profile'}
            if len(keys)!=1:
                unresolved.append(dict(common,reason='ambiguous_title' if keys else 'title_not_read_or_matched',heading_ocr=[r[0] for r in heads],title_keys=[h['title_key'] for h,_ in keys])); continue
            h,best=keys[0]; games=h['eligible_catalog_candidates']; supported=[g for g in games if platform_key(g['platform']) in {platform_key(t) for t in platforms}]
            # Without explicit platform evidence a single catalog ID is still only a possibility.
            records.append(dict(common,title_key=h['title_key'],heading_text=best[1],heading_box=best[2],catalog_candidates=games,platform_supported_catalog_candidates=supported,identity_status='platform_conflict' if platforms and not supported else 'platform_supported_unique' if len(supported)==1 else 'platform_ambiguous_or_unknown'))
    return {'directory_pages':detected,'excluded_promotion_pages':excluded,'profiles':records,'unresolved_profiles':unresolved,'note':'Independent layout evidence only. Publisher bylines and bounded text blocks support catalog profiles, not verified game links or reviews. Existing candidate and section reports are preserved.'}


def masthead_collision(hit, page, label):
    """Suppress cover branding only when all observed matching headings are masthead-sized."""
    if hit.get('page') != 1 or not page or ' | ' not in label: return False
    title=tokens(label.split(' | ',1)[0])
    if not title or title==['?']: return False
    def branding(text):
        ts=tokens(text)
        return bool(ts and (ts==title or (len(ts)==1 and len(ts[0])>=4 and ts[0] in title)))
    ev=hit.get('evidence',[])
    if not ev or not all(branding(e.get('printed_title','')) for e in ev): return False
    size=page.get('layout_size',[])
    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]): return False
    w,h=size[:2]
    lines=[r for field in ('layout_lines','cached_vision_lines') for r in page.get(field,[]) if coords(r) and branding(r[0]) and any(tokens(r[0])==tokens(e.get('printed_title','')) for e in ev)]
    return bool(lines and all(r[2]<h*.30 and r[3]>=w*.20 and r[4]>=h*.035 for r in lines))


def weak_alias(hit):
    ev=hit.get('evidence',[])
    return bool(ev and all(e.get('match_method') in ('catalog_alias','subtitle_abbreviation') and len(tokens(e.get('printed_title','')))==1 and tokens(e['printed_title'])[0].isalpha() for e in ev)
                and not hit.get('nearby_gameplay_text') and not hit.get('kind_evidence'))


def fragmented_heading(key,p):
    # A split title such as SUPER / MARIO BROS. or FINAL FANTASY / VII
    # is not reliable evidence for the shorter catalog identity.
    if not p: return False
    for field in ('layout_lines','cached_vision_lines'):
        rows=[r for r in p.get(field,[]) if coords(r)]
        for r in rows:
            if not title_line_match(key,r[0]): continue
            x,y,w,h=r[1:5]
            for n in rows:
                if n is r: continue
                xx,yy,ww,hh=n[1:5]; nt=tokens(n[0])
                if not nt or not .55<=hh/h<=1.65 or abs(xx-x)>max(25,w*.22): continue
                if 0<=y-(yy+hh)<=h*.9 and nt in (['super'],['the'],['new'],['ultimate']): return True
                if 0<=yy-(y+h)<=h*.9 and len(nt)==1 and NUMERAL.fullmatch(nt[0]): return True
    return False


def page_platform_hint(p):
    # A standalone platform heading is useful, but never assume a platform from the magazine brand.
    if not p: return None, []
    size=p.get('layout_size',[])
    if len(size)<2 or not isinstance(size[1],(int,float)) or size[1]<=0: return None, []
    found=[]
    for field in ('layout_lines','cached_vision_lines'):
        for r in p.get(field,[]):
            if not coords(r) or r[2]>size[1]*.25: continue
            k=' '.join(tokens(r[0])); platform=PLATFORM_HEADINGS.get(k)
            if platform and k not in ('nintendo','sega','arcade'):
                found.append({'platform':platform,'digital_page':p['page'],'source':field,'quote':r[0]})
    keys={platform_key(x['platform']) for x in found}
    return (found[0]['platform'] if len(keys)==1 else None),found


def bounded_platform_label(rows):
    found=[]
    if not rows:return None,found
    anchor=rows[0]; x,y,w,h=anchor[1:5]
    for q in rows[1:]:
        if not coords(q):continue
        xx,yy,ww,hh=q[1:5]
        if not (y+h*.60<=yy<=y+h*3.4 and min(x+w,xx+ww)>max(x,xx)):continue
        raw=region_text(q[0]); m=re.match(r'(?i)^\s*(?:\(([^()]+)\)\s*$|(.{2,30}?)\s+(?:available|release(?: date)?|genre|publisher|developer|players|format)\s*:)',raw)
        if not m:continue
        platform=PLATFORM_HEADINGS.get(region_key(m[1] or m[2]))
        if platform and region_key(m[1] or m[2]) not in ('nintendo','sega','arcade'):found.append((platform,raw))
    keys={platform_key(p) for p,_ in found}
    return (found[0][0] if len(keys)==1 else None),found


def article_platform_hint(record, page):
    keys={record['title_key'],*record.get('matched_alias_keys',[])}
    found=[]
    for field in ('layout_lines','cached_vision_lines'):
        rows=[r for r in page.get(field,[]) if coords(r)]
        for r in rows:
            text=region_text(r[0]); x,y,w,h=r[1:5]
            m=re.fullmatch(r"\s*(.*?)\s*\(([^()]+)\)\s*[.™® ]*",text)
            if m and region_key(m.group(1)) in keys:
                platform=PLATFORM_HEADINGS.get(region_key(m.group(2)))
                if platform: found.append({'platform':platform,'digital_page':page['page'],'source':field,'quote':text})
            if region_key(text.rstrip('. ')) not in keys: continue
            _, labels=bounded_platform_label([r,*[q for q in rows if q is not r]])
            found.extend({'platform':v,'digital_page':page['page'],'source':field,'quote':text+' '+raw} for v,raw in labels)
            for q in rows:
                xx,yy,ww,hh=q[1:5]
                if not (y+h*.65<=yy<=y+h*2.7 and min(x+w,xx+ww)>max(x,xx)): continue
                # Require an isolated parenthetical label, not a neighboring title.
                m=re.fullmatch(r"\s*\(([^()]+)\)\s*",region_text(q[0]))
                if not m: continue
                platform=PLATFORM_HEADINGS.get(region_key(m.group(1)))
                if platform: found.append({'platform':platform,'digital_page':page['page'],'source':field,'quote':text+' '+q[0]})
    # OCR sometimes splits a title and its printed parenthetical across lines.
    # Use direct adjacency only, never a general platform mention on the page.
    if not found:
        text=region_text(page.get('text',''))
        for key in keys:
            if len(key.split())<2: continue
            pattern=r'(?<!\w)'+r'\s+'.join(re.escape(t) for t in key.split())+r'\s*[.)™® ]*\s*\(([^()\n]+)\)'
            for m in re.finditer(pattern,text,re.I):
                platform=PLATFORM_HEADINGS.get(region_key(m.group(1)))
                if platform: found.append({'platform':platform,'digital_page':page['page'],'source':'ocr','quote':m.group()})
    platforms={x['platform'] for x in found}
    return (next(iter(platforms)) if len(platforms)==1 else None),found


def subtitle_root_keys(value):
    key=region_key(value); ts=key.split(); result={key}
    # Only merge a separated single initial letter (E-SWAT / E SWAT), not arbitrary words or numerals.
    if len(ts)==2 and len(ts[0])==1 and ts[0].isalpha() and ts[1].isalpha() and len(ts[1])>=3:result.add(''.join(ts))
    return result


def platform_subtitle_candidates(rows):
    pool=defaultdict(dict)
    for r in rows:
        parts=re.split(r':|\s[-–—]\s',r['title'],maxsplit=1)
        variants=[]
        if len(parts)==2:variants.append(parts[0])
        for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
            vals=r.get(field,[])
            if isinstance(vals,str):vals=[vals]
            if isinstance(vals,list):
                variants.extend(v if isinstance(v,str) else (v.get('title') or v.get('name') or '') for v in vals if isinstance(v,(str,dict)))
        for raw in variants:
            full=region_key(r['title']).split(); root=region_key(raw).split()
            if any(NUMERAL.fullmatch(x) for x in full if x not in root):continue
            for key in subtitle_root_keys(raw):
                if len(key.replace(' ',''))>=4:pool[(key,platform_key(r['platform']))][str(r['id'])]=game_info(r)
    return {k:list(v.values()) for k,v in pool.items()}


def enrich_article_platform(hit,page,pool):
    platform,evidence=article_platform_hint(hit,page)
    if not platform:return
    hit['article_platform_hint']=platform;hit['article_platform_evidence']=evidence
    if any(platform_key(c['platform'])==platform_key(platform) for c in hit['catalog_candidates']):return
    keys=set().union(*(subtitle_root_keys(k) for k in [hit['title_key'],*hit.get('matched_alias_keys',[])]))
    variants={str(c['id']):c for k in keys for c in pool.get((k,platform_key(platform)),[])}
    # Never auto-approve a shortened subtitle edition without independent exact-title evidence.
    hit['catalog_candidates'] += [dict(c,article_subtitle_candidate=True) for c in variants.values() if c['id'] not in {g['id'] for g in hit['catalog_candidates']}]


def direct_visual_review(options,out,pages,manifest,label,year,catalog_path,config,document_key):
    """Independent image observations, followed by catalog identity resolution.

    No legacy title proposals are mixed into this experimental review. The
    complete index is used only to find destinations and likely article pages.
    """
    from visual_comprehension import inspect
    total=len(pages);fp=manifest['fingerprint'];started=time.monotonic()
    report_path=out/'visual-comprehension.json'
    def checkpoint(data):save(report_path,dict(source_fingerprint=fp,**data))
    try:_,footer_locate=footer_map(pages,label,year,min(options.deadline-5,time.monotonic()+3))
    except TimeoutError:footer_locate=lambda n:dict(digital=None,method='unresolved',support=[])
    spreads=spread_footer_anchors(pages,label,total)
    def locate(n):
        matches=[d for d,a in spreads.items() if n in (a,a+1)]
        if len(matches)==1:return dict(digital=matches[0],method='paired_spread_footer',support=[dict(printed=n,digital=matches[0])])
        result=footer_locate(n)
        if spreads or not isinstance(result.get('digital'),int) or not 1<=result['digital']<=total:return dict(digital=None,method='unresolved',support=[])
        return result
    # Index literal headings once, independent of the game catalog. These are
    # navigation hints only; the visual model must inspect the actual image.
    heading_pages=defaultdict(set)
    for p in pages:
        if time.monotonic()>options.deadline-25:break
        if p['page']==1 or explicit_contents_heading(p) or strong_promotion(p):continue
        for r in p.get('layout_lines',[]):
            if coords(r) and 2<=len(tokens(r[0]))<=20:heading_pages[tuple(tokens(r[0]))].add(p['page'])
    def title_targets(e):
        votes=Counter(n for g in e['games'] for n in heading_pages.get(tuple(tokens(g['title'])),()))
        return [n for n,_ in sorted(votes.items(),key=lambda x:(-x[1],x[0]))[:2]]
    get,close=source_reader(options.source,total)
    try:
        result=inspect(config,get,pages,toc_recovery_candidates(pages),locate,options.deadline-15,checkpoint,title_targets=title_targets)
    finally:close()
    if result['status']!='completed':raise ValueError('Visual comprehension failed; previous published review retained. Check visual-comprehension.json in the run directory.')
    observations=result['observations'];inspected=result['inspected_pages'];remaining=result['uninspected_pages']
    # Direct visual observations are not ground truth. Catalog lookup only after
    # the model has returned literal titles and local supporting evidence.
    catalog=catalog_rows(read(catalog_path));exact=defaultdict(dict)
    for row in catalog:
        info=game_info(row)
        variants=[row['title']]
        for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
            vals=row.get(field,[]);vals=[vals] if isinstance(vals,str) else vals
            if isinstance(vals,list):variants.extend(v if isinstance(v,str) else (v.get('title') or v.get('name') or '') for v in vals if isinstance(v,(dict,str)))
        for value in variants:
            for k in contents_title_keys(value):exact[k][str(info['id'])]=info
    platform_aliases={**PLATFORM_HEADINGS,'mega cd':'Sega CD','sega cd':'Sega CD','sega mega cd':'Sega CD','sega mega drive':'Sega Genesis','dreamcast':'Sega Dreamcast','sega dreamcast':'Sega Dreamcast','pc':'Windows','windows pc':'Windows','pc windows':'Windows','atari lynx':'Atari Lynx','xbox':'Microsoft Xbox','xbox 360':'Microsoft Xbox 360'}
    def canonical_platform(v):return platform_aliases.get(' '.join(tokens(v)),v) if v else None
    publication=next((p['publication'] for p in observations if p['kind']=='cover'),{})
    scope_list=list(dict.fromkeys(canonical_platform(v) for v in publication.get('platforms',[]) if v))
    scope=scope_list[0] if len(scope_list)==1 else None
    observed_folios=defaultdict(set)
    for p in observations:
        for f in p['printed_folios']:observed_folios[f].add(p['digital_page'])
    article_pages=defaultdict(set)
    for p in observations:
        if p['kind']!='editorial':continue
        for e in p['entries']:
            if substantive_kind(e['kind']):
                for g in e['games']:
                    if g['role']=='featured':article_pages[region_key(g['title'])].add(p['digital_page'])
    contents=[];games={};unresolved=[];features={};mentions={};platforms=set(scope_list);evidence_records=[]
    for p in observations:
        n=p['digital_page']
        for e in p['entries']:
            row=None
            if p['kind']=='contents':
                f=e['printed_start'];mapping=locate(f) if f is not None else dict(digital=None,method='missing_printed_locator',support=[])
                if f is not None and len(observed_folios[f])==1:
                    actual=next(iter(observed_folios[f]));mapping=dict(digital=actual,method='visual_footer_observation',support=[dict(printed=f,digital=actual)])
                # Keep the printed locator unchanged; a unique dedicated title
                # observed on a real editorial page is independent navigation evidence.
                if len(e['games'])==1 and region_key(e['heading'])==region_key(e['games'][0]['title']):
                    targets=article_pages[region_key(e['games'][0]['title'])]
                    if len(targets)==1:
                        actual=next(iter(targets));mapping=dict(digital=actual,method='visual_article_title_observation',support=[dict(printed=f,digital=actual,observed_title=e['games'][0]['title'])])
                row=dict(heading=e['heading'],parent_heading=e['section'] or None,section_role='department' if e['kind']=='department' else 'article',coverage_role=e['kind'],printed_start=f,printed_end=e['printed_end'],digital_start=mapping,contents_digital_page=n,description_text=e['description'],source='direct_visual_comprehension',region_structure=True,locator_evidence=[e['evidence']],related_review_game_ids=[],game_mentions=[],department_heading=e['kind']=='department')
                contents.append(row)
            for g in e['games']:
                title=g['title'];hint=canonical_platform(g['platform']);key=region_key(title)
                candidates={}
                for k in contents_title_keys(title):candidates.update(exact.get(k,{}))
                candidates=[dict(c,chronology=chronology(c,year)) for c in candidates.values()]
                # Explicit local platform overrides publication context. A
                # missing platform remains ambiguous instead of guessing a port.
                viable=[c for c in candidates if c['chronology'] not in ('release_later_than_issue','platform_later_era') and (not hint or platform_key(c['platform'])==platform_key(hint))]
                if not hint and scope:viable=[c for c in viable if platform_key(c['platform'])==platform_key(scope)]
                substantive=p['kind']=='editorial' and g['role']=='featured' and substantive_kind(e['kind'])
                kind=e['kind'] if substantive else 'Cover mention' if p['kind']=='cover' else 'Contents reference' if p['kind']=='contents' else 'Game directory reference' if e['kind']=='Game directory reference' else 'Brief Mention'
                chosen=viable[0] if substantive and len(viable)==1 else None
                ev=dict(digital_page=n,printed_title=title,content_kind=kind,confidence='section_inferred_review' if chosen else 'unresolved',source_status='unverified_direct_visual_observation',coverage_status='unverified',evidence=dict(collection='direct_visual_comprehension',article_heading=e['heading'],article_platform_hint=hint,context_compatible_catalog_ids=[c['id'] for c in viable],quotes=[dict(quote=g['evidence'],source='model transcription of original image')],printed_start=e['printed_start'],model_role=g['role']),source_ref=dict(file='visual-comprehension.json',record_index=len(evidence_records)),catalog_candidates=candidates,viable_catalog_candidates=viable)
                evidence_records.append(dict(digital_page=n,heading=e['heading'],kind=kind,**g))
                if chosen:
                    gid=chosen['id'];game=games.setdefault(gid,dict(game_id=gid,title=chosen['title'],platform=chosen['platform'],review_status='pending_review',evidence=[],magazine_role='featured'));game['evidence'].append(ev)
                else:
                    ev['resolution_reason']='Reference only; inspect destination article' if not substantive else 'No compatible catalog identity' if not viable else 'Multiple catalog identities';ev['related_review_game_ids']=[];unresolved.append(ev)
                if row is not None:row['game_mentions'].append(dict(title=title,game_id=None,candidates=[dict(id=c['id'],title=c['title'],platform=c['platform']) for c in viable]))
                # Preserve source-derived titles even if not present in LaunchBox.
                # They remain reviewable metadata proposals, not approved tags.
                if p['kind'] in ('contents','editorial') and g['role'] in ('featured','mentioned') and e['kind']!='Game directory reference':
                    (features if g['role']=='featured' else mentions).setdefault(key,title)
                    if hint:platforms.add(hint)
    for game in games.values():
        nums=sorted({e['digital_page'] for e in game['evidence']});game.update(digital_pages=nums,primary_digital_page=nums[0],coverage_pages=nums,coverage_review_pages=[],reference_pages=[],content_kinds=sorted({e['content_kind'] for e in game['evidence']}),confidence='section_inferred_review')
    for row in contents:
        for mention in row['game_mentions']:
            matched=[g for g in games.values() if any(region_key(e['printed_title'])==region_key(mention['title']) for e in g['evidence']) and any(c['id']==g['game_id'] for c in mention['candidates'])]
            if len(matched)==1:mention['game_id']=matched[0]['game_id'];row['related_review_game_ids'].append(matched[0]['game_id'])
    plan=dict(mode='direct_visual_comprehension',opening_pages=[n for n in inspected if n<=24],contents_pages=result['toc_pages'],mapped_starts=sorted({r['digital_start']['digital'] for r in contents if r['digital_start']['digital'] is not None}),selected_pages=inspected,deferred_pages=remaining,ranges=[],total_pages=total,exhaustive_page_search=not remaining,note='Bounded direct-image inspection; uninspected images are not evidence of absence.')
    ordered=sorted(games.values(),key=lambda g:(g['title'].casefold(),g['platform']))
    summary=dict(distinct_game_review_rows=len(ordered),unresolved_evidence=len(unresolved),section_inferred_review=len(ordered),platform_supported_review=0,probable_review=0,navigation_leads=len(contents))
    report=dict(revision='unified-magazine-review-v1',document_key=document_key,source_fingerprint=fp,label=label,issue_year=year,total_pages=total,engine_revision=REV,complete_index_discovery=not remaining,complete_planned_discovery=True,validated_index_pages=total,reading_plan=plan,searched_pages=inspected,front_matter=dict(status='recognized' if contents else 'not_recovered',method='direct_visual_comprehension',contents_pages=result['toc_pages']),visual_comprehension=result,visual_publication=publication,visual_status='direct_image_model',visual_resolution_status='unverified',issue_platform_scope=scope,issue_platform_evidence=[],publication_platform_hint=None,games=ordered,unresolved_evidence=unresolved,navigation_leads=[],printed_contents=contents,structural_contents=contents,suppressed_evidence=[],overview_discovery=dict(featuredGames=sorted(features.values(),key=str.casefold),mentionedGames=sorted((v for k,v in mentions.items() if k not in features),key=str.casefold),featuredPlatforms=sorted(platforms),primarySystem=scope or None,sectionsAndDepartments=list(dict.fromkeys(r['parent_heading'] or r['heading'] for r in contents if r['parent_heading'] or r['department_heading'])),coverageTierPolicy='direct-visual-proposals-v1',hasMappedContents=False),summary=summary,analysis_seconds=round(time.monotonic()-started,2),note='Experimental visual model review; all metadata and game relationships require explicit approval. Partial image inspection is not exhaustive discovery.')
    result['records']=evidence_records;checkpoint(result)
    save(out/'printed-contents.json',dict(source_fingerprint=fp,records=contents));save(out/'reading-plan.json',dict(source_fingerprint=fp,**plan));save(out/'magazine-review.json',report)
    print('Magazine review:',json.dumps(summary),flush=True)
    return report


def discovery_main(options=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=Path,default=DATA/'document-index/v8.0-phase1')
    ap.add_argument('--catalog',type=Path,default=DATA/'config/launchbox.integration.json')
    ap.add_argument('--output',type=Path,default=DATA/'content-intelligence-results')
    ap.add_argument('--budget-seconds',type=int,default=120)
    ap.add_argument('--label', help='Publication label, including cover date, for explicit index directory')
    ap.add_argument('--issue-year',type=int,help='Optional explicit publication year when the catalog report has no cover date')
    pick=ap.add_mutually_exclusive_group(); pick.add_argument('--list',action='store_true'); pick.add_argument('--latest',action='store_true'); pick.add_argument('--select'); pick.add_argument('--index-directory',type=Path)
    a=ap.parse_args()
    if not 1<=a.budget_seconds<=360: ap.error('Budget must be between 1 and 360 seconds')
    if a.issue_year is not None and not 1900<=a.issue_year<=2100: ap.error('Invalid issue year')
    if a.index_directory: directory=a.index_directory; label=a.label or 'Explicit index directory'
    else:
        if not a.root.is_dir(): raise ValueError(f'Index root not found: {a.root}')
        items=listing(a.root)
        if a.list or not (a.latest or a.select):
            for x in items: print(f'{x["label"]} | {x["total"]} pages | {x["key"]}')
            return
        matches=items[:1] if a.latest else [x for x in items if x['key']==a.select or a.select.casefold() in x['label'].casefold()]
        if len(matches)!=1: raise ValueError(f'Selection returned {len(matches)} indexes; use --list and an exact key.')
        directory=matches[0]['directory']; label=matches[0]['label']
    start=time.monotonic(); deadline=start+a.budget_seconds
    # No inference worker in this pass; the budget is cooperative, not an OS I/O timeout.
    manifest,pages=load_pages(directory)
    a.output.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='gv-ci-catalog-',dir=a.output)); print(f'Output: {out}',flush=True)
    save(out/'magazine-evidence.json',{'revision':REV,'source_fingerprint':manifest['fingerprint'],'total_pages':len(pages),'source_pages':pages})
    plan=None
    year=a.issue_year if a.issue_year is not None else issue_year(label)
    if options is not None and options.visual and options.source and not options.reuse_report:
        from visual_comprehension import configuration
        config=configuration()
        if config:
            key=options.document_key or (a.select if a.select and re.fullmatch(r'[0-9a-f]{64}/[0-9a-f]{64}',a.select) else None)
            if not key or key.split('/')[-1]!=manifest['fingerprint']:raise ValueError('Direct visual review requires a matching document key')
            direct_visual_review(options,out,pages,manifest,label,year,a.catalog,config,key)
            return out
    if options is not None and not options.reuse_report:
        deadline=min(deadline,options.deadline-4)
        plan=front_matter_discovery(options,out,pages,manifest['fingerprint'],label,year)
    by_page={p['page']:p for p in pages}
    selected=pages if plan is None else [by_page[n] for n in plan['selected_pages']]
    rows=catalog_rows(read(a.catalog)); trie,unique=build_trie(rows,deadline); aliases=build_aliases(rows,deadline); numerals=numeral_index(rows,deadline); subtitle_pool=platform_subtitle_candidates(rows)
    print(f'Selected {label}; {len(pages)} indexed pages; {len(selected)} scheduled for catalog discovery; {len(rows)} catalog entries; {unique} normalized titles.',flush=True)
    hits=[]; done=[]; stop=None; suppressed=[]
    try:
        for p in selected:
            if time.monotonic()>=deadline: raise TimeoutError('Magazine time budget')
            result=scan_page(p,trie,deadline)
            existing={x['title_key']:x for x in result}
            for h in alias_hits(p,aliases,deadline)+numeral_hits(p,numerals,deadline):
                if h['title_key'] not in existing:
                    result.append(h); existing[h['title_key']]=h
                else:
                    old=existing[h['title_key']]; old['evidence'].extend(h['evidence']); old['matched_alias_keys']=sorted(set(old.get('matched_alias_keys',[])+h.get('matched_alias_keys',[])))
                    old['catalog_candidates']=list({str(g['id']):g for g in old['catalog_candidates']+h['catalog_candidates']}.values())
                    old['flags']=sorted(set(old['flags']+h['flags']))
            for hit in result:
                enrich_article_platform(hit,p,subtitle_pool)
                if masthead_collision(hit,p,label): suppressed.append({'reason':'publication_masthead','record':hit})
                else: hits.append(hit)
            done.append(p['page'])
            if len(done)%10==0 or len(done)==len(selected): print(f'{len(done)}/{len(selected)} pages scanned; {len(hits)} unverified title/page candidates',flush=True)
    except TimeoutError as e: stop=str(e)
    except KeyboardInterrupt: stop='user_cancelled'
    report={'revision':REV,'label':label,'source_fingerprint':manifest['fingerprint'],'publication_platform_hint':os.environ.get('GUIDEVAULT_PUBLICATION_PLATFORM',''),'catalog_entries':len(rows),'unique_catalog_titles':unique,'total_pages':len(pages),'scanned_pages':done,'unscanned_pages':[p['page'] for p in pages if p['page'] not in done],'complete_discovery':len(done)==len(pages),'complete_planned_discovery':len(done)==len(selected) and stop is None,'validated_index_pages':len(pages),'reading_plan':plan or {},'stop_reason':stop,'seconds':round(time.monotonic()-start,2),'candidate_count':len(hits),'candidates':hits,'suppressed_evidence':suppressed,'records':[],'note':'Exact normalized token matches and conservative heading aliases are unverified mentions, not articles or confirmed game links. Platform lists are catalog possibilities, not printed evidence. Matching uses indexed evidence and the scheduled reading plan; opening-page recovery may have used optional regional vision. No metadata changed.'}
    try:
        ranked,tiers,toc=refine(hits,selected,deadline)
        year=a.issue_year if a.issue_year is not None else issue_year(label)
        groups,leads,tiers,dates=consolidate(ranked,pages,toc,year,deadline)
        report.update(candidates=ranked, review_counts=tiers, contents_evidence=toc, contents_leads=leads, title_groups=groups, chronology_counts=dates, issue_year=year, refinement_complete=True)
        save(out/'title-groups.json',{'revision':REV,'source_fingerprint':manifest['fingerprint'],'groups':groups,'note':'Unverified grouped leads only. Printed locators are not reader page IDs.'})
        print(f'{len(groups)} grouped title leads; {len(leads)} contents observations; chronology: '+json.dumps(dates),flush=True)
        print('Review tiers: '+json.dumps(tiers),flush=True)
        sections=section_report(ranked,pages,toc,label,year,deadline)
        save(out/'section-leads.json',{'revision':REV,'source_fingerprint':manifest['fingerprint'],**sections})
        report['section_summary']={'contents_pages':sections['contents_pages'],'possible_contents_continuation_pages':sections['possible_contents_continuation_pages'],'section_leads':len(sections['sections']),'mapped_starts':sum(x['digital_start']['digital'] is not None for x in sections['sections'])}
        print('Section navigation: '+json.dumps(report['section_summary']),flush=True)
        profiles=profile_report(ranked,pages,sections,deadline)
        save(out/'profile-leads.json',{'revision':REV,'source_fingerprint':manifest['fingerprint'],**profiles})
        report['profile_summary']={'directory_pages':len(profiles['directory_pages']),'profile_leads':len(profiles['profiles']),'unresolved_profiles':len(profiles['unresolved_profiles']),'platform_supported_unique':sum(r['identity_status']=='platform_supported_unique' for r in profiles['profiles'])}
        print('Game profiles: '+json.dumps(report['profile_summary']),flush=True)
        save(out/'review-queue.json',{'revision':REV,'source_fingerprint':manifest['fingerprint'],'records':[x for x in ranked if x['review_tier'] in ('priority_review','review','contents_lead','identity_review')],'note':'Unverified review leads only; no game relationships created.'})
    except TimeoutError as e:
        report.update(refinement_complete=False,stop_reason=str(e)); stop=str(e)
    report['seconds']=round(time.monotonic()-start,2)
    save(out/'content-candidates.json',report)
    print(f'{len(hits)} unverified title/page candidates; {len(done)}/{len(pages)} pages scanned in {time.monotonic()-start:.2f}s. No metadata changed.',flush=True)
    if stop: sys.exit(2)
    return out



def source_reader(path,count):
    from PIL import Image, ImageOps
    import zipfile, io, subprocess
    def natural(s): return tuple((1,int(x)) if x.isdigit() else (0,x.casefold()) for x in re.split(r"(\d+)",s))
    if path.suffix.lower() in ('.cbz','.zip'):
        z=zipfile.ZipFile(path)
        names=sorted((n for n in z.namelist() if not n.startswith('__MACOSX/') and not Path(n).name.startswith('.') and Path(n).suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp','.gif','.tif','.tiff')),key=natural)
        if len(names)!=count: z.close(); raise ValueError(f'Archive image count {len(names)} != index count {count}; refusing to assume page order')
        def get(n):
            with Image.open(io.BytesIO(z.read(names[n-1]))) as im: return ImageOps.exif_transpose(im).convert('RGB'),names[n-1]
        return get,z.close
    if path.suffix.lower()=='.pdf':
        s=subprocess.check_output(['pdfinfo',str(path)],text=True,errors='replace')
        m=re.search(r'^Pages:\s*(\d+)',s,re.M)
        if not m or int(m[1])!=count: raise ValueError('PDF page count differs from index or could not be read')
        def get(n):
            with tempfile.TemporaryDirectory() as t:
                dest=Path(t)/'page'; subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-r','180','-singlefile','-png',str(path),str(dest)],check=True,stdout=subprocess.DEVNULL)
                with Image.open(dest.with_suffix('.png')) as im: return im.convert('RGB'),f'PDF page {n}'
        return get,lambda:None
    raise ValueError('Pilot supports PDF and ZIP-based CBZ only; no archive conversion is performed')

def visual_pipeline(a, out):
    active_deadline = a.visual_deadline
    import argparse, json, os, re, sys, time, signal, subprocess, tempfile, zipfile, io, importlib.util
    from pathlib import Path
    from collections import defaultdict, Counter
    import csv, unicodedata, shutil

    def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
    def save(p,obj):
        q=p.with_suffix('.tmp'); q.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); os.replace(q,p)
    def natural(s): return tuple((1,int(x)) if x.isdigit() else (0,x.casefold()) for x in re.split(r'(\d+)',s))

    def crop_box(record,page,im):
        w,h=page['layout_size'][:2]; iw,ih=im.size
        if abs((iw/ih)/(w/h)-1)>.06: raise ValueError('Original page aspect ratio differs from OCR coordinates')
        anchor=record['publisher_box']; top=min(r[2] for r in record['description_boxes']); col=int((anchor[1]+anchor[3]/2)>=w/2)
        x0,x1=col*w/2,(col+1)*w/2
        y0=max(0,top-h*.14); y1=min(h,top+h*.018)
        return (round(x0*iw/w),round(y0*ih/h),round(x1*iw/w),round(y1*ih/h))

    ROMAN=dict(zip('ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx'.split(),map(str,range(2,21))))

    def tokens(s):
        s=unicodedata.normalize('NFKC',s).casefold()
        s=re.sub(r'(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])',' ',s)
        return re.findall(r'[^\W_]+',s)

    def key(s):
        t=tokens(s)
        # Numerals inside titles are normalized only after at least one title token.
        t=[ROMAN.get(x,x) if i>0 else x for i,x in enumerate(t)]
        if len(t)>2 and t[-2]=='part' and t[-1].isdigit(): t.pop(-2)
        if t and t[0]=='the': t=t[1:]
        return ' '.join(t)

    def full_keys(s):
        k=key(s); out={k} if k else set(); t=k.split()
        # T2 versus Terminator 2, but only with the complete multi-word subtitle.
        # Never collapse the subtitle or use a bare T2 as identity evidence.
        if len(t)>=4 and t[1].isdigit() and len(t[0])>=1 and t[0].isalpha():
            out.add(' '.join([t[0][0],*t[1:]]))
        return out

    def geometry(rec):
        rows=[]
        for text,b in zip(rec.get('recognized_lines',[]),rec.get('quad_boxes',[])):
            if len(b)!=8 or not all(isinstance(v,(float,int)) for v in b): continue
            x,y,X,Y=min(b[::2]),min(b[1::2]),max(b[::2]),max(b[1::2])
            if X>x and Y>y: rows.append((str(text),x,y,X,Y))
        return rows

    def extract(rec):
        rows=geometry(rec)
        themes=[r for r in rows if key(r[0])=='theme']
        sizes=[r for r in rows if key(r[0])=='cart size']
        anchors=[(t,s) for t in themes for s in sizes if s[1]>t[3] and abs(t[2]-s[2])<=max(t[4]-t[2],s[4]-s[2])]
        if len(anchors)!=1: return None, [], 'missing_or_ambiguous_header_anchor'
        t,s=anchors[0]; h=max(t[4]-t[2],s[4]-s[2]); left=t[1]; top=min(t[2],s[2]); bottom=max(t[4],s[4])+2.5*h
        found=[]
        for r in rows:
            txt,x,y,X,Y=r
            if X>left+0.15*h or x<0 or y<top-.35*h or Y>bottom or Y-y>3*h or Y-y<.45*h: continue
            if not re.search(r'[A-Za-z]',txt) or key(txt) in {'theme','cart size','new','action','sports','adventure','simulation'} or re.match(r'^BY\s',txt,re.I): continue
            found.append(r)
        found.sort(key=lambda r:(r[2],r[1]))
        if not found or len(found)>3: return None, [], 'missing_or_ambiguous_title_lines'
        if any(b[2]-a[4]>1.5*h for a,b in zip(found,found[1:])): return None, [], 'disjoint_title_lines'
        return ' '.join(r[0] for r in found), [list(r) for r in found], 'layout_header'

    def platform(rec):
        hits=[]
        for t,x,y,X,Y in geometry(rec):
            # Side rail is a tall narrow vertical text region, not a body mention.
            if Y-y<3*(X-x): continue
            k=key(t)
            for pat,p in [(r'\bgenesis\b','Sega Genesis'),(r'\bmega drive\b','Sega Genesis'),(r'\bgame gear\b','Sega Game Gear'),(r'\bmaster system\b','Sega Master System'),(r'\bsega cd\b','Sega CD'),(r'\bmega cd\b','Sega CD')]:
                if re.search(pat,k): hits.append((p,t))
        return hits

    def resolve(report,rows,gv,year):
        if year is None: raise ValueError('Supply publication year; no date inferred from file name')
        index=defaultdict(dict)
        for row in rows:
            g=gv.game_info(row); variants=[row['title']]
            for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
                v=row.get(field,[]); v=[v] if isinstance(v,str) else v
                if isinstance(v,list):
                    for a in v:
                        if isinstance(a,dict): a=a.get('title') or a.get('name')
                        if isinstance(a,str):
                            # Reject aliases dropping a numbered sequel or substantial subtitle.
                            main=key(row['title']).split(); alias=key(a).split()
                            if not set(x for x in main if x.isdigit()).issubset(alias): continue
                            if ':' in row['title'] and len(alias)<len(main): continue
                            variants.append(a)
            for v in variants:
                for k in full_keys(v): index[k][str(g['id'])]=g
        page_hints=defaultdict(set)
        edge_evidence=defaultdict(list)
        for page, observations in report.get('page_rails',{}).items():
            for observation in observations:
                for plat in observation.get('platforms',[]):
                    page_hints[int(page)].add(plat)
                    edge_evidence[int(page)].append([plat, observation['text']])
        for r in report['records']:
            for p,t in platform(r): page_hints[r['digital_page']].add(p)
        out=[]
        for r in report['records']:
            if r.get('status')!='ocr_completed': continue
            title,lines,reason=extract(r); own=platform(r); ph=sorted({p for p,t in own} | page_hints[r['digital_page']]); scope='crop_rail' if own else 'page_edge_ocr' if edge_evidence[r['digital_page']] else 'same_page_rail' if ph else 'unknown'
            candidates={}
            if title:
                for k in full_keys(title): candidates.update(index.get(k,{}))
            assessed=[]
            for g in candidates.values():
                if title and ':' in title and ':' in g['title']:
                    lhs=key(title.split(':',1)[1]); rhs=key(g['title'].split(':',1)[1])
                    if lhs and rhs and lhs!=rhs and not set(lhs.split()).issubset(rhs.split()): continue
                date=gv.chronology(g,year); conflict=bool(ph and g['platform'] not in ph)
                assessed.append({**g,'chronology':date,'platform_conflict':conflict})
            eligible=[g for g in assessed if not g['platform_conflict'] and g['chronology'] not in ('release_later_than_issue','platform_later_era')]
            if not title: status=reason
            elif not assessed: status='no_full_title_match'
            elif not eligible: status='platform_or_date_conflict'
            elif len(ph)>1: status='platform_evidence_conflict'
            elif len(eligible)>1: status='multiple_catalog_matches'
            elif len(ph)!=1: status='platform_unresolved'
            else: status='unique_review_lead'
            out.append(dict(sample=r['sample'],digital_page=r['digital_page'],title=title,title_lines=lines,platform_hints=ph,platform_evidence_scope=scope,platform_evidence=own or edge_evidence[r['digital_page']],catalog_candidates=assessed,eligible_catalog_candidates=eligible,status=status,coverage_status='unverified',source_ocr_truncated=r.get('token_limit_reached',False)))
        return dict(revision='visual-profile-resolver-v1.1',source_fingerprint=report.get('source_fingerprint'),source=report.get('source'),issue_year=year,records=out,summary=dict(Counter(r['status'] for r in out)),note='Same-page rail hints are tentative. Full title and subtitle retained. No metadata changes or inferred missing catalog IDs.')


    def tesseract(im,psm=11,tsv=True):
        buf=io.BytesIO(); im.save(buf,format='PNG')
        cmd=['tesseract','stdin','stdout','-l','eng','--psm',str(psm)]
        if tsv: cmd.append('tsv')
        r=subprocess.run(cmd,input=buf.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=max(.05,min(12,active_deadline-time.monotonic())),check=True,env={**os.environ,'OMP_THREAD_LIMIT':'2'})
        return r.stdout.decode('utf-8',errors='replace')

    def recognize_crop(im):
        groups=defaultdict(list)
        for row in csv.DictReader(io.StringIO(tesseract(im)),delimiter='\t'):
            if row.get('text','').strip() and row.get('level')=='5':
                groups[tuple(row[k] for k in ('block_num','par_num','line_num'))].append(row)
        labels=[]; boxes=[]
        for rows in groups.values():
            x=min(int(r['left']) for r in rows); y=min(int(r['top']) for r in rows)
            X=max(int(r['left'])+int(r['width']) for r in rows); Y=max(int(r['top'])+int(r['height']) for r in rows)
            labels.append(' '.join(r['text'] for r in rows)); boxes.append([x,y,X,y,X,Y,x,Y])
        return labels,boxes

    def read_rails(im):
        w,h=im.size; observations=[]
        patterns=[(r'\bgenesis\b','Sega Genesis'),(r'\bmega\s*drive\b','Sega Genesis'),(r'\bgame\s*gear\b','Sega Game Gear'),(r'\bmaster\s*system\b','Sega Master System'),(r'\b(?:sega|mega)\s*cd\b','Sega CD')]
        # Both edges are sampled because the two sides of a spread can differ.
        for side,box in [('left',(0,0,round(w*.055),h)),('right',(w-round(w*.055),0,w,h))]:
            strip=im.crop(box)
            for angle in (-90,90):
                rotated=strip.rotate(angle,expand=True)
                raw=tesseract(rotated,6,False); normalized=' '.join(tokens(raw))
                hits=sorted({plat for pat,plat in patterns if re.search(pat,normalized)})
                if hits:
                    observations.append(dict(side=side,angle=angle,text=raw.strip(),platforms=hits)); break
        return observations

    def retry_rails(im):
        # Narrower strips avoid illustrations adjacent to vertical labels. Rotate,
        # threshold, and read smaller sections rather than a long noisy strip.
        from PIL import ImageOps, ImageEnhance
        w,h=im.size; found=[]
        patterns=[(r'\bgenesis\b','Sega Genesis'),(r'\bmega\s*drive\b','Sega Genesis'),(r'\bgame\s*gear\b','Sega Game Gear'),(r'\bmaster\s*system\b','Sega Master System'),(r'\b(?:sega|mega)\s*cd\b','Sega CD')]
        for side in ('left','right'):
            edge=round(w*.045); inner=round(w*.012)
            x,X=(inner,edge) if side=='left' else (w-edge,w-inner)
            strip=im.crop((x,round(h*.10),X,round(h*.90)))
            for angle in (-90,90):
                rotated=ImageOps.autocontrast(ImageOps.grayscale(strip.rotate(angle,expand=True)))
                # PSM 7: a single horizontal line of repeated platform labels.
                # Invert white lettering on a dark rail into black on white.
                rotated=ImageOps.invert(rotated) if rotated.histogram()[:128] and sum(rotated.histogram()[:128])>rotated.width*rotated.height/2 else rotated
                rotated=rotated.resize((rotated.width*2,rotated.height*2))
                try: raw=tesseract(rotated,7,False).strip()
                except (subprocess.SubprocessError,OSError): continue
                normalized=' '.join(tokens(raw))
                # Demand repeated matching labels to guard against incidental text.
                hits=sorted({plat for pat,plat in patterns if len(re.findall(pat,normalized))>=2})
                if hits:
                    found.append(dict(side=side,angle=angle,text=raw,platforms=hits,method='narrow_rotated_rail')); break
        return found

    def reuse_worker(a,out,evidence):
        report=load(a.reuse_report)
        if report.get('source_fingerprint')!=a.fingerprint or report.get('engine')!='tesseract': raise ValueError('Reuse requires a matching Tesseract report')
        if report.get('status')!='completed' or report.get('completed')!=report.get('selected'): raise ValueError('Reuse requires a completed prior report')
        if a.source is not None and a.source != Path(report['source']): raise ValueError('Reuse source path mismatch')
        report['reused_report']=str(a.reuse_report); report['prior_elapsed_seconds']=report.pop('elapsed_seconds',None); report.pop('resolution_status',None)
        if a.cached_only:
            report['status']='completed'; save(out/'visual-profile-results.json',report); print('Cached OCR reused; no images or AI processed.',flush=True); return
        report['status']='retrying_rails'; report['rail_retry_pages']=[]; report['rail_retry_attempted']=[]
        rawfile=out/'visual-profile-results.json'; save(rawfile,report)
        path=a.source or Path(report['source']); report['source']=str(path)
        if not path.is_file(): raise ValueError('Prior source missing; supply --source')
        get,close=source_reader(path,evidence['total_pages'])
        try:
            targets=sorted({r['digital_page'] for r in report['records'] if not report['page_rails'].get(str(r['digital_page']))})
            for n in targets:
                if time.monotonic() >= a.visual_deadline:
                    report['status']='budget_reached'; save(rawfile,report); return
                im,entry=get(n); prior={r['source_entry'] for r in report['records'] if r['digital_page']==n}
                if prior!={entry}: raise ValueError(f'Source page identity changed at {n}')
                observations=retry_rails(im); report['rail_retry_attempted'].append(n)
                if observations:
                    report['page_rails'][str(n)]=observations; report['rail_retry_pages'].append(n)
                save(rawfile,report)
                print(f'Page {n}: {sorted({p for o in observations for p in o["platforms"]}) or "unresolved"}',flush=True)
        finally: close()
        report['status']='completed'; save(rawfile,report)
        print(f'Rail retry: {len(report["rail_retry_pages"])}/{len(report["rail_retry_attempted"])} previously unresolved pages recovered; prior crop OCR preserved.',flush=True)

    def worker(a,out):
        from PIL import Image
        profiles=load(a.results/'profile-leads.json'); evidence=load(a.results/'magazine-evidence.json')
        if profiles.get('source_fingerprint')!=a.fingerprint or evidence.get('source_fingerprint')!=a.fingerprint: raise ValueError('Reports do not match the selected source fingerprint')
        if not a.cached_only and not shutil.which('tesseract'): raise ValueError('Tesseract executable is not available')
        if a.reuse_report: return reuse_worker(a,out,evidence)
        pages={p['page']:p for p in evidence['source_pages']}; records=profiles['unresolved_profiles'][:a.limit]
        report=dict(source_fingerprint=a.fingerprint,source=None,selected=len(records),completed=0,records=[],page_rails={},status='preparing',engine='tesseract',note='Unverified suggestions. No metadata changed.')
        rawfile=out/'visual-profile-results.json'; save(rawfile,report)
        path=a.source; report['source']=str(path); save(rawfile,report); print('Source:',path,flush=True)
        get,close=source_reader(path,evidence['total_pages']); current=None; page_img=None
        try:
            for i,r in enumerate(records,1):
                if time.monotonic() >= a.visual_deadline:
                    report['status']='budget_reached'; save(rawfile,report); return
                started=time.monotonic(); n=r['digital_page']; p=pages[n]
                if n!=current:
                    page_img,entry=get(n); current=n
                    if str(n) not in report['page_rails']:
                        try: report['page_rails'][str(n)]=read_rails(page_img)
                        except (subprocess.SubprocessError,OSError) as exc: report['page_rails'][str(n)]=[]; print('Rail OCR failed:',n,str(exc),flush=True)
                        save(rawfile,report)
                box=crop_box(r,p,page_img); crop=page_img.crop(box); crop.thumbnail((1600,1600)); filename=f'crop-{i:03d}-page-{n:03d}.png'
                if a.save_crops: crop.save(out/filename)
                rec=dict(sample=i,digital_page=n,source_entry=entry,crop_box_original_pixels=list(box),publisher=r['publisher_text'],description_ocr=r['description_ocr'],status='prepared')
                if a.save_crops: rec['crop_file']=filename
                try:
                    labels,boxes=recognize_crop(crop)
                    rec.update(status='ocr_completed',recognized_lines=labels,quad_boxes=boxes,token_limit_reached=False)
                    title,_,reason=extract(rec); rec['extracted_title']=title; rec['heading_status']=reason
                    report['completed']+=1
                except (subprocess.SubprocessError,OSError,ValueError) as exc: rec.update(status='ocr_error',error=str(exc))
                rec['seconds']=round(time.monotonic()-started,3); report['records'].append(rec); report['status']='recognizing'; save(rawfile,report)
                print(f"{i}/{len(records)} page {n}: {rec.get('extracted_title') or rec.get('heading_status') or rec['status']} ({rec['seconds']}s)",flush=True)
            # Reuse the existing page-edge retry pass for fresh scans, after title OCR.
            report['rail_retry_pages']=[]; report['rail_retry_attempted']=[]
            targets=sorted({r['digital_page'] for r in report['records'] if not report['page_rails'].get(str(r['digital_page']))})
            for n in targets:
                if time.monotonic()>=a.visual_deadline:
                    report['status']='budget_reached'; save(rawfile,report); return
                try:
                    im,entry=get(n)
                    prior={r['source_entry'] for r in report['records'] if r['digital_page']==n}
                    if prior!={entry}: raise ValueError(f'Source page identity changed at {n}')
                    observations=retry_rails(im)
                except (subprocess.SubprocessError,OSError) as exc:
                    observations=[]; print('Rail retry failed:',n,str(exc),flush=True)
                report['rail_retry_attempted'].append(n)
                if observations:
                    report['page_rails'][str(n)]=observations; report['rail_retry_pages'].append(n)
                save(rawfile,report)
            print(f"Rail retry: {len(report['rail_retry_pages'])}/{len(report['rail_retry_attempted'])} pages recovered.",flush=True)
        finally: close()
        report['status']='completed'; save(rawfile,report)

    def section_hints(result, report, profiles):
        # Infer only inside a bracket of identical directly recognized rail labels.
        # Never promote this weaker evidence to a unique_review_lead.
        direct={}
        for r in result['records']:
            if r['platform_hints']:
                direct.setdefault(r['digital_page'],set()).update(r['platform_hints'])
        pages=sorted(set(profiles.get('directory_pages',[])))
        anchors=sorted(direct)
        inferred={}
        for n in pages:
            if n in direct: continue
            left=max((x for x in anchors if x<n),default=None)
            right=min((x for x in anchors if x>n),default=None)
            if left is None or right is None or right-left>16: continue
            if len(direct[left])!=1 or direct[left]!=direct[right]: continue
            # Do not bridge a long gap in detected directory pages.
            chain=[left]+[x for x in pages if left<x<right]+[right]
            if max(b-a for a,b in zip(chain,chain[1:]))>4: continue
            inferred[n]={'platform':next(iter(direct[left])),'anchor_pages':[left,right],'status':'tentative_section_hint'}
        for r in result['records']:
            hint=inferred.get(r['digital_page'])
            if not hint or r['platform_hints']: continue
            r['section_platform_hint']=hint
            r['section_compatible_candidates']=[g for g in r['eligible_catalog_candidates'] if g['platform']==hint['platform']]
            if len(r['section_compatible_candidates'])==1 and r['status'] in ('platform_unresolved','multiple_catalog_matches'):
                r['section_review_status']='tentative_unique_review_lead'
        result['section_hint_summary']={'direct_pages':len(direct),'inferred_pages':len(inferred),'tentative_unique_review_leads':sum(r.get('section_review_status')=='tentative_unique_review_lead' for r in result['records'])}
        result['section_hints']={str(k):v for k,v in inferred.items()}
        result['note']+=' Section hints are bracketed hypotheses only; original platform evidence, eligibility and status remain unchanged.'
        return result

    def finalize(a,out,report):
        from types import SimpleNamespace
        gv=SimpleNamespace(game_info=game_info, chronology=chronology)
        rows=catalog_rows(load(a.catalog)); result=resolve(report,rows,gv,a.year)
        result=section_hints(result,report,load(a.results/'profile-leads.json')); result['revision']='visual-profile-resolver-v1.2-section-hints'
        print('Section hints:',json.dumps(result['section_hint_summary']),flush=True)
        result['engine']='tesseract'; result['selected']=report.get('selected',0); result['completed']=report.get('completed',0)
        save(out/'visual-profile-resolved.json',result)
        print('Resolution:',json.dumps(result['summary']),flush=True)
        print('Extracted headings:',sum(bool(r.get('title')) for r in result['records']),flush=True)

    started=time.monotonic()
    try:
        worker(a,out)
    except Exception as exc:
        f=out/'visual-profile-results.json'
        report=load(f) if f.exists() else {'source_fingerprint':a.fingerprint,'records':[],'completed':0,'selected':0}
        report.update(status='error',error=str(exc))
        save(f,report)
        print('Visual stage error:',exc,flush=True)
        return 1
    f=out/'visual-profile-results.json'
    report=load(f)
    if report.get('completed') and time.monotonic() < a.deadline-1:
        try:
            finalize(a,out,report)
            report['resolution_status']='completed'
        except Exception as exc:
            report['resolution_status']='error'
            report['resolution_error']=str(exc)
            print('Resolution error:',exc,flush=True)
    report['elapsed_seconds']=round(time.monotonic()-started,2)
    save(f,report)
    print(f"Visual stage: {report.get('completed',0)}/{report.get('selected',0)} regions; {report.get('status')}; {report['elapsed_seconds']}s. No metadata changed.",flush=True)
    return 0 if report.get('status')=='completed' and (not report.get('completed') or report.get('resolution_status')=='completed') else 2

def page_context(p, title_count=0):
    """Classify only explicit page-wide signals, not arbitrary gameplay words."""
    if not p: return {'kind':'unclassified','signals':[]}
    if p['page']==1: return {'kind':'cover','signals':['first digital page (possible cover)']}
    lines=[r[0] for f in ('layout_lines','cached_vision_lines') for r in p.get(f,[]) if coords(r)]
    text=' '.join(tokens(p.get('text','')+' '+ ' '.join(lines)))
    promotion=strong_promotion(p)
    if promotion: return {'kind':'advertisement','signals':promotion}
    if explicit_contents_heading(p): return {'kind':'contents','signals':['explicit contents heading']}
    if any(region_key(r) in ('scoreboard','sega scoreboard','high scores','high score board') for r in lines) and re.search(r'\b(?:top \d+ scores|highest score|high score)\b',text): return {'kind':'scoreboard','signals':['scoreboard and score-list language']}
    checklist=[q for q in ('software checklist','game checklist','games checklist','games for your reference','check off the ones','check off the games') if q in text]
    if title_count>=5 and checklist: return {'kind':'checklist','signals':checklist}
    size=p.get('layout_size',[])
    h=size[1] if len(size)>=2 and isinstance(size[1],(int,float)) else 0
    review=[]
    for f in ('layout_lines','cached_vision_lines'):
        for r in p.get(f,[]):
            if not coords(r) or not h or r[2]>h*.30: continue
            t=' '.join(tokens(r[0]))
            if len(t.split())<=8 and re.search(r'\b(?:special(?: \w+){0,3} review|game review|in depth review|review)\b',t) and (t.endswith('review') or t.endswith('reviews')):
                review.append(r[0])
    if review: return {'kind':'review','signals':sorted(set(review))}
    preview=[r[0] for f in ('layout_lines','cached_vision_lines') for r in p.get(f,[]) if coords(r) and h and r[2]<h*.25 and ' '.join(tokens(r[0])) in ('game preview','special preview','preview','sneak preview','first look')]
    if preview: return {'kind':'preview','signals':sorted(set(preview))}
    return {'kind':'unclassified','signals':[]}


def context_title_heading(r,p):
    # Exact observed alias is accepted only for a full, prominent heading.
    # Do not drop sequel numerals, nor use arbitrary short subtitle aliases.
    keys={r['title_key'],*r.get('matched_alias_keys',[])}
    for e in r.get('evidence',[]):
        if e.get('match_method')=='catalog_alias' and len(tokens(e.get('printed_title','')))>=2:
            keys.add(' '.join(tokens(e['printed_title'])))
    size=p.get('layout_size',[]) if p else []
    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]): return False
    w,h=size[:2]
    for f in ('layout_lines','cached_vision_lines'):
        for line in p.get(f,[]):
            if not coords(line): continue
            if line[2]>h*.32 or line[3]<w*.10 or line[4]<h*.018: continue
            for k in keys:
                if title_line_match(k,line[0]) and not fragmented_heading(k,p):
                    # Require the printed heading to recur in body OCR, not just a masthead.
                    phrase=' '.join(tokens(line[0])); body=' '.join(tokens(p.get('text','')))
                    if len(phrase)>=4 and len(re.findall(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',body))>=2:
                        return True
    return False


# Use the OCR text and geometry already present in the index. Coverage evidence
# is title-led and bounded to the same column/article region; it supplements
# explicit tips columns and the existing hardware-feature rules.
def region_text(s):
    for a,b in [('â„¢','™'),('â€œ','“'),('â€\x9d','”'),('â€','”'),('â€™','’'),('Â®','®')]:
        s=s.replace(a,b)
    return s.replace('™','').replace('®','')


def region_key(s):
    return ' '.join(tokens(region_text(s)))


def article_heading_key(text, pool):
    """Resolve a short game-led heading, including common code/guide wrappers."""
    raw=region_text(text).strip()
    # A dangling colon is a label or incomplete subtitle, not a complete identity.
    if raw.endswith(':'):return None
    key=region_key(raw)
    if key in pool:return key
    # A printed platform suffix is part of the evidence, not part of the game title.
    m=re.fullmatch(r'\s*(.*?)\s*\(([^()]+)\)\s*[.™® ]*',raw)
    if m and region_key(m.group(2)) in PLATFORM_HEADINGS:
        base=region_key(m.group(1))
        if base in pool:return base
    prefixes=(
        'game genie codes for ','gamegenie codes for ','game genie codes ','game genie ',
        'cheat codes for ','cheat codes ','secret codes for ','passwords for ','passwords ',
        'codes for ','codes ','cheats for ','cheats ','walkthrough for ','walkthrough of ',
        'walkthrough ','walk through for ','walk through ','strategy guide for ',
        'strategy guide ','tips for ','tips ','hints for ','hints ','secrets for ',
        'map for ','guide to ','review of ','preview of ','feature on '
    )
    for prefix in prefixes:
        if key.startswith(prefix):
            candidate=key[len(prefix):].strip()
            if candidate in pool:return candidate
    suffixes=(
        ' game genie codes',' gamegenie codes',' game genie',' cheat codes',' secret codes',' passwords',
        ' passcodes',' walkthrough',' walk through',' strategy guide',' tips and tricks',
        ' secrets',' boss guide',' level guide',' maps',' map',' cheats',' codes',' tips',
        ' hints',' review',' preview',' feature',' guide'
    )
    for suffix in suffixes:
        if key.endswith(suffix):
            candidate=key[:-len(suffix)].strip()
            if candidate in pool:return candidate
    return None


def region_article_body(rows, anchor, anchor_key, pool, median, page_width, bounds=None, lane_rows=None, heading_keys=None):
    """Collect bounded same-column text beneath a game heading, stopping at the next game."""
    x,y,w,h=anchor[1:5]
    bounds=bounds or contents_column_model(rows,page_width)
    lane=contents_column_index(anchor,bounds)
    ordered=lane_rows.get(lane,[]) if lane_rows is not None else sorted(
        (r for r in rows if contents_column_index(r,bounds)==lane),key=lambda r:(r[2],r[1]))
    end_y=y+max(median*24,h*18,320)
    body=[]
    for row in ordered:
        if row is anchor or row[2]<y+h*.55:continue
        if row[2]>end_y:break
        other_key=heading_keys.get(id(row)) if heading_keys is not None else article_heading_key(row[0],pool)
        if other_key and other_key!=anchor_key:
            break
        text=region_text(row[0]).strip()
        if re.fullmatch(r'(?:p(?:age)?\.?\s*)?\d{1,3}',text,re.I):continue
        # A new large display heading is a natural article boundary even when it
        # is not a LaunchBox game title.
        if body and row[4]>=median*1.8 and len(tokens(text))<=8:
            break
        body.append(row)
        if len(body)>=32:break
    return body


def classify_region_article(body, page_kind):
    text=' '.join(region_text(r[0]) for r in body)
    word_count=len(tokens(text))
    if word_count<6 or commercial_region_signals(' '.join(r[0] for r in body)):return None
    instruction=classify_instruction_text(text)
    if instruction:return instruction
    if page_kind=='review' and word_count>=10:return 'Game review'
    if page_kind=='preview' and word_count>=10:return 'Game preview'
    if re.search(r'\b(?:interview|we asked|Q\s*&\s*A|questions for)\b',text,re.I):return 'Interview'
    if re.search(r'\b(?:review|our verdict|final verdict|rated?\s+[a-f0-9])\b',text,re.I) and word_count>=15:return 'Game review'
    if re.search(r'\b(?:preview|first look|hands.on|in development|upcoming)\b',text,re.I) and word_count>=12:return 'Game preview'
    if re.search(r'\b(?:retrospective|history of|making of|behind the scenes|cover story|spotlight|exclusive feature|game of the month)\b',text,re.I) and word_count>=20:
        return 'Retrospective' if re.search(r'\b(?:retrospective|history of|making of)\b',text,re.I) else 'Game feature / article'
    action_count=len({m.group(0).casefold() for m in re.finditer(r'\b(?:press|push|jump|punch\w*|kick\w*|defeat|beat|attack|avoid|trap|move|shoot|protect|rescue|enemies|levels?|weakness\w*|controller|joystick|button\w*|continue|collect|explore|find)\b',text,re.I)})
    if word_count>=24 and action_count>=2:return 'Game feature / article'
    sentence_count=len(re.findall(r'[.!?](?:\s|$)',text))
    if word_count>=40 and sentence_count>=2 and re.search(r'\b(?:editorial|interview|development|design|production|history|developer|reviewer|we (?:played|tested|found|examine|look at)|gameplay|mechanics|story|feature)\b',text,re.I):return 'Game feature / article'
    return None


def region_leads(pages, candidates, contexts, year, explicit_scope=None):
    # Hardware-specific signals establish an inferred platform only when the
    # issue editorial expressly identifies its own manufacturer's newsletter.
    # Do not infer platform from brand name or catalog majority alone.
    editorial=[p for p in pages if p['page']<=3 and re.search(r'\bteam sega\s+newsletter\b',p.get('text',''),re.I) and re.search(r'\bour\b.{0,45}\bsega games\b',p.get('text',''),re.I|re.S)]
    hardware=[p for p in pages if re.search(r'\bpower base\b',p.get('text',''),re.I) and re.search(r'\bsega\s*[-\n]?\s*scope\b',p.get('text',''),re.I) and re.search(r'\blight\s+phaser\b',region_text(p.get('text','')),re.I)]
    platform='Sega Master System' if editorial and hardware and year is not None and 1985<=year<=1990 and (not explicit_scope or platform_key(explicit_scope)=='sega master system') else None
    scope=[]
    if platform:
        scope=[{'platform':platform,'digital_page':editorial[0]['page'],'source':'ocr','quote':'Team Sega Newsletter; own Sega games (editorial context)'}, {'platform':platform,'digital_page':hardware[0]['page'],'source':'ocr','quote':'Power Base; SegaScope 3-D; Light Phaser (hardware context)'}]
    # Catalog identity is grounded in actual discovery reports, including low-tier
    # matches. Index the canonical full title and observed catalog aliases, not
    # arbitrary prefixes. Never strip a numeral or manufacture a catalog ID.
    pool=defaultdict(dict); provenance=defaultdict(list)
    for i,r in enumerate(candidates):
        keys={r.get('title_key',''),*r.get('matched_alias_keys',[])}
        for c in r.get('catalog_candidates',[]):
            keys2=keys|{region_key(c['title'])}
            for k in keys2:
                if k:
                    pool[k][c['id']]=c
                    if len(provenance[k])<16: provenance[k].append({'file':'content-candidates.json','record_index':i,'digital_page':r['page']})
    records=[]
    action=re.compile(r'\b(?:press|push|jump|punch\w*|kick\w*|defeat|beat|attack|avoid|trap|receive|move|shoot|stop|protect|rescue|enemies|levels?|weakness\w*|controller|joystick|button\w*|continue)\b',re.I)
    def emit(p, title, kind, rows, signals, identity_key=None, source='layout_lines'):
        key=identity_key or region_key(title); cs=list(pool.get(key,{}).values()); local,local_ev=page_platform_hint(p)
        direct,direct_labels=bounded_platform_label(rows)
        direct_ev=[{'platform':v,'digital_page':p['page'],'source':source,'quote':raw} for v,raw in direct_labels]
        if direct:local,local_ev=direct,direct_ev
        inferred=local or explicit_scope or platform
        if local and (explicit_scope or platform) and platform_key(local)!=platform_key(explicit_scope or platform): inferred=None; conflict=True
        else: conflict=len({platform_key(x['platform']) for x in local_ev+direct_ev})>1
        viable=[c for c in cs if c.get('chronology') not in ('release_later_than_issue','platform_later_era') and not c.get('platform_conflict') and (not inferred or platform_key(c['platform'])==platform_key(inferred))]
        # An explicit platform can disambiguate ports; otherwise a globally
        # unique catalog identity is still a useful tentative review lead.
        selected=viable[0] if len(viable)==1 and not conflict and (inferred or len({c['id'] for c in cs})==1) else None
        if not cs or not selected:
            # Keep unresolved full titles including titles not present in the
            # discovered catalog. This is especially important for sequels.
            selected=None
        text=' '.join(region_text(r[0]) for r in rows)
        if commercial_region_signals(' '.join(r[0] for r in rows)):return
        records.append({'digital_page':p['page'],'printed_title':title,'content_kind':kind,'catalog_candidates':cs,'selected':selected,'evidence':{'region_kind':kind,'region_signals':signals,'region_boxes':rows,'article_platform_hint':direct,'article_platform_evidence':direct_ev,'quotes':[{'quote':text,'source':source}], 'issue_platform_scope':inferred,'issue_platform_evidence':scope if inferred==platform and platform else [],'page_platform_evidence':local_ev,'context_compatible_catalog_ids':[c['id'] for c in viable], 'platform_conflict':conflict,'identity_method':'inferred_hardware_and_editorial' if selected and inferred==platform and platform else 'local_platform' if selected and local else 'unique_catalog_identity_tentative' if selected else None,'catalog_source_refs':provenance.get(key,[])}})
    for p in pages:
        pc=contexts[p['page']]['kind']
        if pc in ('cover','checklist','advertisement','contents','scoreboard','directory'): continue
        rows=[r for r in p.get('layout_lines',[]) if coords(r)]
        if not rows: continue
        median=statistics.median(r[4] for r in rows)
        # A tips heading may be split over two adjacent lines in one column.
        tip_heads=[]
        for r in rows:
            k=region_key(r[0]); x,y,w,h=r[1:5]
            if re.fullmatch(r'(?:tips|hints) from (?:the )?(?:team|readers|experts|pros)',k): tip_heads.append(r)
            elif k in ('tips from','hints from') and any(region_key(q[0]) in ('the team','the readers','the experts','the pros') and abs(q[1]-x)<median*2 and 0<=q[2]-y-h<median*2 for q in rows): tip_heads.append(r)
        for head in tip_heads[:2]:
            x,y,w,h=head[1:5]
            col=sorted([r for r in rows if r[2]>y+h and abs(r[1]-x)<=max(median*2,w*.20)],key=lambda r:r[2])
            for j,r in enumerate(col):
                t=region_text(r[0]); m=re.match(r'^\s*[“"‘\']?\s*In\s+([^,]{2,65}),\s*(.*)$',t,re.I)
                if not m: continue
                title=m.group(1).strip(); key=region_key(title)
                if not key or len(key.split())>9: continue
                block=[r]; closed=bool(re.search(r'[”"]\s*$',t))
                for nxt in col[j+1:j+10]:
                    if closed or nxt[2]-(block[-1][2]+block[-1][4])>median*1.5 or re.match(r'^\s*[“"‘\']?\s*In\s+[^,]+,',region_text(nxt[0]),re.I) or re.search(r'\bAge\s+\d+\b',nxt[0]): break
                    block.append(nxt); closed=bool(re.search(r'[”"]\s*$',region_text(nxt[0])))
                body=' '.join(region_text(q[0]) for q in block)
                if len(tokens(body))>=10 and action.search(body): emit(p,title,'Tips and tricks',block,['bounded title-led tip in a tips column'])
        # A prominent exact game heading outside the tips column, with nearby
        # body prose and game-specific language, supports a separate feature.
        if tip_heads:
            for r in rows:
                key=region_key(r[0]); x,y,w,h=r[1:5]
                if key not in pool or h<median*2.2 or fragmented_heading(key,p) or any(abs(x-head[1])<max(median*3,head[3]*.25) for head in tip_heads): continue
                nearby=sorted([q for q in rows if 0<q[2]-y-h<median*18 and max(0,min(x+w,q[1]+q[3])-max(x,q[1]))>=min(w,q[3])*.25 and q[4]<median*1.6],key=lambda q:q[2])[:16]
                text=' '.join(q[0] for q in nearby)
                if len(tokens(text))>=35 and len(set(m.group(0).casefold() for m in action.finditer(text)))>=2:
                    emit(p,region_text(r[0]),'Game feature / article', [r]+nearby,['prominent full title with local gameplay prose'])
        # General title-led coverage pass. The previous recognizer only examined
        # large headings on pages containing a tips-column marker or one special
        # hardware feature. This pass independently checks both indexed OCR line
        # sources and recognizes code lists, walkthroughs, reviews and substantial
        # game stories without treating a passing body-text mention as a heading.
        page_width=(p.get('layout_size') or [0])[0] if p.get('layout_size') else 0
        for source in ('layout_lines','cached_vision_lines'):
            source_rows=[r for r in p.get(source,[]) if coords(r)]
            if not source_rows:continue
            width=max(page_width,max(r[1]+r[3] for r in source_rows),1)
            line_median=statistics.median(r[4] for r in source_rows)
            bounds=contents_column_model(source_rows,width)
            lane_rows=defaultdict(list)
            heading_keys={}
            for row in source_rows:
                lane_rows[contents_column_index(row,bounds)].append(row)
                heading_keys[id(row)]=article_heading_key(row[0],pool)
            for lane in lane_rows:lane_rows[lane].sort(key=lambda r:(r[2],r[1]))
            anchors=[]
            for r in source_rows:
                key=heading_keys[id(r)]
                if not key or fragmented_heading(key,p):continue
                if len(tokens(key))==1 and len(key.replace(' ',''))<4:continue
                # A short exact catalog title must have either display weight or
                # substantive text immediately below it; the body test below
                # supplies the latter and avoids relying on font size alone.
                anchors.append((r,key))
            for anchor,key in anchors:
                body=region_article_body(source_rows,anchor,key,pool,line_median,width,bounds,lane_rows,heading_keys)
                body_text=' '.join(region_text(q[0]) for q in body)
                kind=classify_region_article(body,pc)
                if not kind:continue
                minimum=6 if kind in ('Passwords','Cheats & Secrets') else 10 if kind in ('Walkthrough','Boss Guide','Maps & Diagrams','Tips & Tricks','Strategy Guide') else 18
                if len(tokens(body_text))<minimum:continue
                signals=['exact catalog title heading','bounded same-column article text']
                if kind in ('Passwords','Cheats & Secrets'):signals.append('game-code or password evidence')
                elif kind in ('Walkthrough','Boss Guide','Maps & Diagrams'):signals.append('walkthrough or level-guide evidence')
                elif kind in ('Game review','Game preview'):signals.append('review or preview evidence')
                else:signals.append('substantial game-specific feature evidence')
                emit(p,region_text(anchor[0]),kind,[anchor]+body,signals,identity_key=key,source=source)
        # Hardware feature: a full title in a screenshot caption plus a
        # nearby repeated title in prose and game-specific mechanics. No
        # promotion based on the hardware name alone or a single mention.
        if p in hardware:
            body=region_key(p.get('text',''))
            for j,r in enumerate(rows):
                key=region_key(r[0]); x,y,w,h=r[1:5]
                if key not in pool or len(key.split())<2 or len(re.findall(r'(?<!\w)'+re.escape(key)+r'(?!\w)',body))<2: continue
                prev=rows[j-1] if j else None
                if not prev or abs(prev[1]-x)>median*2 or not action.search(prev[0]): continue
                # Caption text supports the game-specific gameplay claim;
                # require a second title occurrence in the article OCR.
                emit(p,region_text(r[0]).strip(' .'),'Game feature / gameplay information',[prev,r],['gameplay screenshot caption and repeated full title in hardware article'])
            # Preserve full preview titles, including the 3-D suffix split
            # over lines. The catalog may not contain these titles; retain as
            # unresolved evidence rather than substitute a base game.
            for j,r in enumerate(rows[:-1]):
                q=rows[j+1]
                if abs(q[1]-r[1])>median*2 or not 0<=q[2]-r[2]<=median*2: continue
                joined=' '.join(region_text(v[0]) for v in (r,q))
                match=re.match(r'^(.{4,110}?)\s+are\s+in\s+(?:the\s+)?(?:design|development)\s+stages\b',joined,re.I)
                if not match: continue
                names=re.split(r'\s+and\s+',match.group(1),flags=re.I)
                if len(names)!=2 or any(len(tokens(n))<2 or len(tokens(n))>7 for n in names): continue
                for title in names:
                    if not re.search(r'\b(?:3\s*[- ]?\s*d|[ivx]+|\d+)\s*$',title,re.I) and region_key(title) not in pool: continue
                    emit(p,title.strip(),'Game preview',[r,q],['explicit design/development-stage statement; full title preserved'])
    # The two OCR sources can describe the same title/page. Keep one review
    # observation per title, page and coverage type while retaining both proofs.
    deduplicated={}
    for record in records:
        marker=(record['digital_page'],region_key(record['printed_title']),record['content_kind'])
        existing=deduplicated.get(marker)
        if existing is None:
            deduplicated[marker]=record
            continue
        evidence=existing['evidence']; incoming=record['evidence']
        evidence['region_signals']=sorted(set(evidence.get('region_signals',[])+incoming.get('region_signals',[])))
        evidence['region_boxes'].extend(row for row in incoming.get('region_boxes',[]) if row not in evidence['region_boxes'])
        evidence['quotes'].extend(q for q in incoming.get('quotes',[]) if q not in evidence['quotes'])
        if existing.get('selected') is None and record.get('selected') is not None:
            existing['selected']=record['selected']
    return list(deduplicated.values()), platform, scope


def descriptive_coverage(r, p, selected):
    # Interpret local evidence independently of whether the LaunchBox identity is resolved.
    # Never turn a distant page-level keyword into a game-specific article.
    hints=list(dict.fromkeys(e['kind_hint'] for e in r.get('kind_evidence',[]) if e.get('kind_hint')))
    if hints: return ' / '.join(hints)
    keys=[r['title_key'],*r.get('matched_alias_keys',[])]
    if fragmented_heading(r['title_key'],p): return 'Classification Pending'
    rows=(p or {}).get('layout_lines',[])
    size=(p or {}).get('layout_size',[])
    if len(size)>=2 and size[1]>0:
        w,h=size[:2]
        for row in rows:
            if not coords(row) or not any(title_line_match(k,row[0]) for k in keys): continue
            x,y,ww,hh=row[1:5]
            if hh<h*.014 or ww<w*.06: continue
            local=[n[0] for n in rows if coords(n) and y+hh*.8<=n[2]<=y+h*.20 and n[1]<x+ww+w*.05 and n[1]+n[3]>x-w*.05 and len(tokens(n[0]))>=5 and n[4]<hh*.85]
            text=' '.join(local)
            if len(tokens(text))>=25:
                if re.search(r'\b(?:boss|defeat)\b',text,re.I) and re.search(r'\b(?:attack|weakness|dodge|hit|kick)\b',text,re.I): return 'Boss Guide'
                if re.search(r'\b(?:interview|we asked|Q&A)\b',text,re.I): return 'Interview'
                if re.search(r'\b(?:coming soon|in development|upcoming|scheduled for release)\b',text,re.I): return 'Game Preview'
                return 'Game Feature'
            if len(tokens(text))>=8: return 'Game Spotlight'
    if r.get('nearby_gameplay_text'): return 'Gameplay information (review lead)'
    if selected: return 'Game title heading (coverage unverified)'
    if r.get('heading_evidence'): return 'Game heading reference'
    return 'Brief Mention'


def assistance_coverage(r, kind, label):
    """Use article-local evidence; publication genre is only a fallback for existing gameplay evidence."""
    if kind not in ('Gameplay information (review lead)','Gameplay tips','Cheats / passwords','Game Feature','Game Spotlight','Strategy guide','Walkthrough'):
        return kind
    local=' '.join(region_text(str(x)) for x in r.get('nearby_gameplay_text',[]))
    local+=' '+' '.join(region_text(e.get('quote','')) for e in r.get('kind_evidence',[]))
    classified=classify_instruction_text(local)
    if classified:return classified
    if re.search(r'\b(?:passwords?|passw\w{2,})\b',local,re.I): return 'Passwords'
    if re.search(r'\b(?:cheat codes?|secret codes?|sound test|level select|invincib\w*|unlimited (?:lives|ammo|ammunition)|extra lives|extra continues|button combination)\b',local,re.I): return 'Cheats & Secrets'
    if kind=='Cheats / passwords': return kind
    if re.search(r'\b(?:walkthrough|step.by.step)\b',local,re.I): return 'Walkthrough'
    if re.search(r'\b(?:boss|defeat)\b',local,re.I) and re.search(r'\b(?:attack|weakness|dodge|hit|kick)\b',local,re.I): return 'Boss Guide'
    if re.search(r'\b(?:strategy guide|tactics)\b',local,re.I): return 'Strategy Guide'
    if re.search(r'\b(?:tips|tricks|how to|strategy|hidden|continue[sd]?|beat|codes?)\b',local,re.I) or kind=='Gameplay tips': return 'Tips & Tricks'
    if kind=='Gameplay information (review lead)' and local.strip() and re.search(r'\b(?:tips|cheats|strategy|walkthrough|secret weapons and tactics)\b',label,re.I): return 'Tips & Tricks (publication context; verify)'
    return 'Gameplay coverage (type needs review)' if kind=='Gameplay information (review lead)' else kind


def bounded_article_text(record, page, page_records):
    """Use each OCR coordinate space independently. Stop at the next game heading in the same column."""
    if not page: return ''
    anchors=record.get('heading_evidence',[])
    other_heads=[h for r in page_records if r is not record and r.get('title_key')!=record.get('title_key') for h in r.get('heading_evidence',[]) if coords(h)]
    regions=[]
    for rows in (page.get('layout_lines',[]),page.get('cached_vision_lines',[])):
        rows=[h for h in rows if coords(h)]
        for anchor in anchors:
            if not coords(anchor) or anchor not in rows: continue
            x,y,w,h=anchor[1:5]
            # Text columns may be wider than short titles; use overlapping horizontal spans.
            def same_column(row):
                xx,yy,ww,hh=row[1:5]
                return min(x+w,xx+ww)>max(x,xx) or abs(xx-x)<=max(h*2,w*.15)
            following=[o[2] for o in other_heads if o in rows and o[2]>y+h*.5 and same_column(o)]
            end=min(following,default=y+max(h*18,200))
            body=[r for r in rows if y+h*.5<=r[2]<end and same_column(r)]
            if body: regions.append(' '.join(region_text(r[0]) for r in sorted(body,key=lambda r:(r[2],r[1]))))
    return ' '.join(regions)


def scoped_assistance_label(record, kind, page, page_records, genre):
    # Never change game admission based on a different classification pass.
    if not re.match(r'^(?:Passwords|Cheats|Tips|Gameplay coverage|Walkthrough|Strategy guide|Boss Guide)',kind,re.I): return kind
    local=bounded_article_text(record,page,page_records)
    if not local.strip(): return kind
    classified=classify_instruction_text(local)
    if classified:return classified
    if re.search(r'\b(?:passwords?|passw\w{2,})\b',local,re.I): return 'Passwords'
    if re.search(r'\b(?:cheat codes?|secret codes?|sound test|level select|invincib\w*|unlimited (?:lives|ammo|ammunition)|extra lives|extra continues|button combination)\b',local,re.I): return 'Cheats & Secrets'
    if re.search(r'\b(?:walkthrough|step.by.step)\b',local,re.I): return 'Walkthrough'
    if re.search(r'\b(?:boss|defeat)\b',local,re.I) and re.search(r'\b(?:attack|weakness|dodge|hit|kick)\b',local,re.I): return 'Boss Guide'
    if re.search(r'\b(?:strategy guide|tactics)\b',local,re.I): return 'Strategy Guide'
    if re.search(r'\b(?:tips|tricks|how to|strategy|hidden|continue[sd]?|beat|codes?|press|jump|attack|avoid|move)\b',local,re.I): return 'Tips & Tricks'
    # A neighbouring title's password is not this game's password.
    if re.search(r'\b(?:tips|cheats|strategy|walkthrough|secret weapons and tactics)\b',genre,re.I): return 'Tips & Tricks (publication context; verify)'
    return 'Gameplay coverage (type needs review)'


def heading_assistance(record, page, page_records):
    """Interpret instructions under a supported title, not distant page keywords."""
    local=bounded_article_text(record,page,page_records)
    return classify_instruction_text(local),local

def classify_instruction_text(local):
    if not local.strip(): return None
    if re.search(r'\b(?:passwords?|pass ?codes?)\b',local,re.I): return 'Passwords'
    explicit_cheat=re.search(r'\b(?:game\s*genie|gamegenie|genie codes?|cheat(?:s|ing)?|cheat codes?|secret codes?|sound test|level select|invincib\w*|unlimited (?:lives|ammo|ammunition)|infinite lives|extra (?:lives|continues)|hidden (?:level|room|stage|area)|secret (?:level|room|stage|area)|extra life|button combinations?|button codes?)\b',local,re.I)
    code_mechanics=re.search(r'\b(?:enter|type|input|press|hold|push|buttons?|title screen|pause|unlock|warp|level select|sound test|infinite|invincib\w*|extra lives)\b',local,re.I)
    if explicit_cheat or (re.search(r'\bcodes?\b',local,re.I) and code_mechanics): return 'Cheats & Secrets'
    if re.search(r'\b(?:boss|defeat)\b',local,re.I) and re.search(r'\b(?:attack|weakness|dodge|hit|kick)\b',local,re.I): return 'Boss Guide'
    if re.search(r'\b(?:walk ?throughs?|step.by.step|complete solutions?|level.by.level|how to beat|how to finish|getting through (?:the )?levels?)\b',local,re.I): return 'Walkthrough'
    if re.search(r'\b(?:maps?|routes?|level layouts?|maps? and diagrams?)\b',local,re.I) and re.search(r'\b(?:level|stage|area|room|route|location|secret|boss)\b',local,re.I): return 'Maps & Diagrams'
    if re.search(r'\b(?:strategy guide|tactics|strategy|battle plan)\b',local,re.I): return 'Strategy Guide'
    if re.search(r'\b(?:press|hold|jump|attack|avoid|move|dodge|shoot|collect|enter|defeat|beat|throw|switch|select)\b',local,re.I) and re.search(r'\b(?:you|your|then|when|to|before|after)\b',local,re.I): return 'Tips & Tricks'
    return None


def substantive_kind(kind):
    return bool(re.match(r'^(?:Game review|Game feature|Game profile|Preview|Game preview|Tips|Gameplay|Cheats|Passwords|Walkthrough|Strategy|Game Spotlight|Game Overview|Game News|Game Comparison|Interview|Reader Q&A|Reader Tips|Retrospective|Boss Guide|Level Guide|Map / level guide|Maps & Diagrams)',kind or '',re.I))


def directory_context(p, records, context):
    if not p or context['kind'] != 'unclassified': return context
    keys={r['title_key'] for r in records}
    if len(keys)<12: return context
    rows=[r for r in p.get('layout_lines',[]) if coords(r)]
    explicit=any(re.fullmatch(r'(?:game(?:s)? (?:index|directory|list)|index of games|game title index|alphabetical (?:game )?index|game finder|game listings)',region_key(row[0])) for row in rows)
    if explicit: return {'kind':'directory','signals':['explicit game index/directory heading and many titles']}
    # A densely packed list is not an article; require short title rows and
    # overwhelmingly weak per-title evidence, not just a large title count.
    weak=[r for r in records if not r.get('kind_evidence') and not r.get('nearby_gameplay_text')]
    short_rows=sum(1 for row in rows if len(tokens(row[0]))<=10)
    if len(keys)>=30 and len(weak)>=.85*len(records) and rows and short_rows>=.75*len(rows):
        return {'kind':'directory','signals':['dense short-line title directory; no substantive local evidence for most entries']}
    return context


def dedicated_contents_feature(row):
    """A named game article, not a review/preview roundup or short tips department."""
    if row.get('department_heading'):return False
    if row.get('section_role') != 'article' or not row.get('digital_start', {}).get('digital'):
        return False
    if row.get('coverage_role') not in ('Strategy guide', 'Walkthrough', 'Game feature / article'):
        return False
    heading=row.get('heading','')
    if not heading or contents_category(heading): return False
    parent=' '.join(tokens(row.get('parent_heading') or ''))
    if re.search(r'\b(?:tips|tricks|cheats|codes|passwords|hints|secrets|news|reviews|previews)\b',parent): return False
    return not row.get('platform_scope_conflict')


def toc_department_names(contents):
    """Export printed department/category headings, not individual feature titles.

    Numbered editorial roundup rows can be articles in the navigation tree,
    but they are still publication departments. Retain printed spelling/order.
    """
    names=[]; seen=set()
    for row in contents:
        heading=row.get('heading','').strip()
        role=row.get('section_role')
        if row.get('numbered_structure') and row.get('parent_section_id'):continue
        # Parent categories and explicitly named departments are eligible;
        # a top-level numbered review/preview/tips block is also a department.
        if not heading or not (role in ('category','department','reference') or row.get('department_heading') or
                (not row.get('parent_section_id') and not row.get('parent_heading') and contents_category(heading))):continue
        key=region_key(heading)
        if key and key not in seen:
            names.append(heading);seen.add(key)
    return names


def overview_discovery(games, unresolved, scope=None, contents=()):
    # A relationship confirms identity, not prominence. Only a directly named
    # TOC feature qualifies; games in its description or a roundup do not.
    feature_ids=set()
    for g in games:
        for e in g.get('evidence',[]):
            ref=e.get('source_ref',{}); ev=e.get('evidence',{}); i=ref.get('record_index')
            if ref.get('file')!='printed-contents.json' or ev.get('collection')!='printed_contents' or not isinstance(i,int) or not 0<=i<len(contents): continue
            row=contents[i]
            if dedicated_contents_feature(row) and g['game_id'] in row.get('related_review_game_ids',[]) and e.get('digital_page')==row['digital_start']['digital']:
                feature_ids.add(g['game_id'])
    featured={}; mentions={}; votes=defaultdict(set)
    for g in games:
        key=region_key(g['title'])
        if not key: continue
        editorial=any(substantive_kind(e.get('content_kind','')) for e in g.get('evidence',[]))
        if not editorial: continue
        g['magazine_role']='featured' if g['game_id'] in feature_ids else 'mentioned'
        (featured if g['magazine_role']=='featured' else mentions).setdefault(key,g['title'])
        if g.get('platform'):votes[g['platform']].add(key)
    # Do not promote ambiguous, advertisement-only, or unverified titles into
    # publication metadata. They remain available in the review diagnostics.
    ranked=sorted(({'platform':p,'distinct_games':len(keys)} for p,keys in votes.items()),key=lambda x:(-x['distinct_games'],x['platform']))
    primary=ranked[0]['platform'] if ranked and (len(ranked)==1 or ranked[0]['distinct_games']>ranked[1]['distinct_games']) else 'Multi-Platform' if ranked else scope
    platforms=[x['platform'] for x in ranked]
    if scope and scope not in platforms: platforms.append(scope)
    return {'featuredGames':sorted(featured.values(),key=str.casefold),'mentionedGames':sorted((v for k,v in mentions.items() if k not in featured),key=str.casefold),'featuredPlatforms':platforms,'primarySystem':primary,'platformVotes':ranked,
            'sectionsAndDepartments':toc_department_names(contents),'coverageTierPolicy':'named-toc-feature-v1','hasMappedContents':any(r.get('section_role')=='article' and r.get('digital_start',{}).get('digital') for r in contents)}


def contents_with_recovery(pages, recovered, label, year, total):
    """Use independent alternate OCR geometry only for TOC parsing."""
    by={r['page']:r['lines'] for r in recovered if r.get('lines')}
    # Never replace the original page text or persistent index. The secondary
    # layout is isolated from the ordinary article/game recognition pipeline.
    candidates=[dict(p,cached_vision_lines=by[p['page']]) if p['page'] in by else p for p in pages]
    rows=editorial_region_contents(candidates,label,year,total,printed_contents(candidates,label,year,total))
    for r in rows:
        if r['contents_digital_page'] in by and r['source']=='cached_vision_lines':
            r['recovery_engine']='Tesseract sparse text (PSM 11)'
    return rows


def toc_recovery_candidates(pages):
    """Bounded ranking, independent of publication title or catalog matches."""
    scored=[]
    for p in pages:
        n=p['page']
        if n<=1:continue
        explicit=explicit_contents_heading(p)
        if n>24 and not explicit:continue
        if strong_promotion(p) and not explicit:continue
        lines=[r[0] for r in p.get('layout_lines',[]) if coords(r)]
        groups=sum(bool(contents_category(t)) for t in lines)
        locators=sum(bool(re.search(r'(?:^\d{1,3}\s+\D|\s+\d{1,3}\W*$|^\d{1,3}$)',t)) for t in lines)
        navigation=sum(bool(re.search(r'(?i)\b(?:pg|page)\.?\s*\d{1,3}\b',t)) for t in lines)
        bullets=sum(bool(re.match(r'^\s*[>»›•]',t)) for t in lines)
        score=100*explicit+80*bool(editorial_digest_entries(p))+ (70 if navigation>=3 and bullets>=5 else 0)+min(groups,5)*3+min(locators,10)+max(0,12-n)*4
        scored.append((score,n))
    return [n for _,n in sorted(scored,key=lambda v:(-v[0],v[1]))[:3]]


def sparse_toc_lines(tsv, width, height, target):
    import csv, io
    groups={}
    for r in csv.DictReader(io.StringIO(tsv),delimiter='\t'):
        if r.get('level')!='5' or not (r.get('text') or '').strip():continue
        try:
            if float(r['conf'])<20:continue
            x,y,w,h=(int(r[k]) for k in ('left','top','width','height'))
        except (KeyError,ValueError,TypeError):continue
        key=tuple(r.get(k) for k in ('page_num','block_num','par_num','line_num'))
        groups.setdefault(key,[]).append((r['text'],x,y,w,h))
    sx,sy=target[0]/width,target[1]/height
    lines=[]
    for words in groups.values():
        words.sort(key=lambda z:z[1]);x=min(z[1] for z in words);y=min(z[2] for z in words)
        right=max(z[1]+z[3] for z in words);bottom=max(z[2]+z[4] for z in words)
        lines.append([' '.join(z[0] for z in words),round(x*sx),round(y*sy),max(1,round((right-x)*sx)),max(1,round((bottom-y)*sy))])
    return sorted(lines,key=lambda r:(r[2],r[1]))


def targeted_toc_recovery(a,out,baseline):
    """Retry a few likely contents pages with a different segmentation mode.

    No extra full-magazine OCR, no model download, no persistent index changes.
    Only a validated contents result can enter the unified review.
    """
    import subprocess
    evidence=read(out/'magazine-evidence.json');pages=evidence['source_pages']
    candidates=list(dict.fromkeys([*getattr(a,'quality_recovery_pages',[]),*toc_recovery_candidates(pages)]))[:3]; by={p['page']:p for p in pages}
    dest=out/'toc-recovery.json'
    report=dict(source_fingerprint=baseline['source_fingerprint'],engine='Tesseract PSM 11',status='not_needed',candidates=candidates,attempts=[],pages=[])
    def finish(status):
        report['status']=status;save(dest,report)
        print(f"TOC recovery: {status}; {len(report['attempts'])}/{len(candidates)} pages attempted.",flush=True)
        return status=='recovered'
    if not candidates:return finish('no_candidates')
    required=set(getattr(a,'quality_recovery_pages',[])) & set(candidates)
    recovered_pages=set()
    stop=min(a.deadline-12,time.monotonic()+24)
    if stop-time.monotonic()<4:return finish('insufficient_budget')
    try:
        get,close=source_reader(a.source,baseline['total_pages'])
        try:
            with tempfile.TemporaryDirectory(prefix='gv-toc-') as tmp:
                for n in candidates:
                    if stop-time.monotonic()<4:break
                    p=by[n];size=p.get('layout_size') or []
                    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]):continue
                    try:
                        im,_=get(n)
                        if abs((im.width/im.height)/(size[0]/size[1])-1)>.06:continue
                        im.thumbnail((2200,2200)); path=Path(tmp)/'page.png';im.save(path)
                        result=subprocess.run(['tesseract',str(path),'stdout','-l','eng','--psm','11','tsv'],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=max(.1,min(7,stop-time.monotonic())),check=True)
                        lines=sparse_toc_lines(result.stdout,im.width,im.height,size)
                        report['attempts'].append(dict(page=n,lines=len(lines),status='read'))
                        alternate=[*report['pages'],dict(page=n,lines=lines)]
                        from editorial_regions import quality_gate
                        recovered_rows=contents_with_recovery(pages,alternate,baseline['label'],baseline.get('issue_year'),baseline['total_pages'])
                        clean,_=quality_gate(recovered_rows,pages,baseline['total_pages'])
                        recovered_pages.update(r['contents_digital_page'] for r in clean if r.get('recovery_engine'))
                        report['pages']=alternate;save(dest,report)
                        if recovered_pages and required<=recovered_pages:return finish('recovered')
                    except (OSError,ValueError,subprocess.SubprocessError) as exc:
                        report['attempts'].append(dict(page=n,status='error',error=str(exc)[:250]));save(dest,report)
        finally:close()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        report['error']=str(exc)[:250];report['pages']=[];return finish('runtime_error')
    if recovered_pages:return finish('recovered')
    report['pages']=[]  # unsuccessful attempts are diagnostic only
    return finish('not_recovered')


def visual_toc_candidates(pages):
    """Diversify early-page candidates even when OCR misses all headings."""
    ranked=toc_recovery_candidates(pages)
    eligible={p['page'] for p in pages if p['page']>1 and not strong_promotion(p)}
    # Reserve a slot for a conventional early contents page rather than using
    # only OCR-derived rankings (which can favour dense non-contents pages).
    early=next((n for n in (3,4,2,5,6) if n in eligible and n not in ranked[:2]),None)
    adjacent=next((p['page']+1 for p in pages if p['page'] in ranked[:1] and explicit_contents_heading(p) and p['page']+1 in eligible and p['page']+1<=24),None)
    return list(dict.fromkeys([*ranked[:1], *([adjacent] if adjacent is not None else []), *([early] if early is not None else []), *ranked]))[:3]


def visual_toc_lines(result, target, crop=None):
    """Project independently recognized image regions into index coordinates."""
    import math
    w,h=result.get('width',0),result.get('height',0)
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in (w,h,*target[:2])):return []
    x0,y0,x1,y1=crop or (0,0,target[0],target[1]);lines=[]
    for r in result.get('regions',[])[:800]:
        if not isinstance(r,dict):continue
        t=r.get('text','');box=[r.get(k) for k in ('x','y','width','height')]
        if not isinstance(t,str) or not t.strip() or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in box):continue
        x,y,rw,rh=box
        if rw<=0 or rh<=0:continue
        l=max(0,min(w,x));rgt=max(0,min(w,x+rw));top=max(0,min(h,y));bottom=max(0,min(h,y+rh))
        if rgt<=l or bottom<=top:continue
        lines.append([t.strip()[:500],round(x0+l*(x1-x0)/w),round(y0+top*(y1-y0)/h),max(1,round((rgt-l)*(x1-x0)/w)),max(1,round((bottom-top)*(y1-y0)/h))])
    return sorted(lines,key=lambda r:(r[2],r[1]))


def editorial_region_contents(pages,label,year,total,legacy=None):
    """Choose stronger region observations before catalog matching, retaining proven legacy layouts."""
    from editorial_regions import discover
    candidates=discover([p for p in pages if not strong_promotion(p)],total)
    if not candidates:return list(legacy or [])
    by=defaultdict(list)
    for r in candidates:by[r['contents_digital_page']].append(r)
    selected=[]; old=list(legacy or [])
    for n,rows in by.items():
        existing=[r for r in old if r['contents_digital_page']==n]
        methods=Counter(r['layout_method'] for r in rows)
        # A fused editorial locator is direct evidence; prefer it over
        # staff-masthead text incorrectly interpreted as navigation.
        strong=methods['stacked_locator']>=3 or methods['embedded_editorial_locator']>=2
        if not existing or strong or (len(rows)>len(existing) and not any(r.get('numbered_structure') or r.get('unnumbered_summary') for r in existing)):
            selected.extend(rows);old=[r for r in old if r['contents_digital_page']!=n]
    if not selected:return list(legacy or [])
    mapped=printed_contents(pages,label,year,total,region_records=selected)
    return sorted(old+mapped,key=lambda r:(r['contents_digital_page'],r['box'][1],r['box'][0]))


def visual_contents(pages, recovered, label, year, total):
    """Validate independent visual layout, not a catalog-driven guess at a TOC."""
    by={r['page']:r['lines'] for r in recovered if r.get('lines')}
    accepted=[]
    for p in pages:
        n=p['page']
        if n not in by or strong_promotion(p):continue
        # Do not mix contaminated whole-line OCR and independent geometry.
        q=dict(p,layout_lines=by[n],cached_vision_lines=[],text='\n'.join(r[0] for r in by[n]))
        if strong_promotion(q):continue
        if not explicit_contents_heading(q):
            # Without an explicit marker require multiple distinct editorial
            # sections plus the existing parser's structural validation.
            roles={role for _,role,_ in contents_groups(q,'layout_lines') if role not in ('reference','editorial','coverdisk')}
            if len(roles)<2:continue
        candidates=[q if z['page']==n else z for z in pages]
        legacy=printed_contents(candidates,label,year,total)
        rows=[r for r in editorial_region_contents(candidates,label,year,total,legacy) if r['contents_digital_page']==n]
        distinct={r['printed_start'] for r in rows if r.get('printed_start') is not None}
        if len(distinct)<(2 if explicit_contents_heading(q) else 4):continue
        for r in rows:
            r['recovery_engine']='Florence-2 regional OCR';r['source']='visual_toc_regions'
        accepted.extend(rows)
    return accepted


def targeted_visual_toc(a,out,baseline):
    """Offline visual TOC discovery, with the same outer cancellation watchdog.

    One model process, at most three pages plus two optional column crops;
    results are validated and checkpointed one at a time. No index writes.
    """
    import subprocess, selectors
    pages=read(out/'magazine-evidence.json')['source_pages'];by={p['page']:p for p in pages}
    candidates=list(dict.fromkeys([*getattr(a,'region_visual_candidates',[]),*visual_toc_candidates(pages)]))[:3];dest=out/'visual-toc.json'
    report=dict(source_fingerprint=baseline['source_fingerprint'],engine='Florence-2 regional OCR',status='starting',candidates=candidates,attempts=[],pages=[])
    def finish(status):
        report['status']=status;save(dest,report)
        print(f"Visual TOC discovery: {status}; {len(report['attempts'])} image regions attempted.",flush=True)
        return status=='recovered'
    stop=min(a.deadline-18,time.monotonic()+45)
    if not candidates:return finish('no_candidates')
    if stop-time.monotonic()<12:return finish('insufficient_budget')
    script=Path(__file__).with_name('cover_ocr.py')
    if not script.is_file():return finish('runtime_unavailable')
    try:
        get,close=source_reader(a.source,baseline['total_pages'])
        with tempfile.TemporaryDirectory(prefix='gv-visual-toc-') as tmp:
            plans=[];files=[]
            def add(im,n,target,box,kind):
                im.thumbnail((1800,1800));path=Path(tmp)/f'{len(files):02d}.png';im.save(path)
                files.append(str(path));plans.append(dict(page=n,target=target,box=box,kind=kind))
            first=None
            try:
                for n in candidates:
                    if stop-time.monotonic()<10:break
                    p=by[n];im,_=get(n);size=p.get('layout_size') or list(im.size)
                    if len(size)<2 or not all(isinstance(v,(int,float)) and v>0 for v in size[:2]):size=list(im.size)
                    target=list(size[:2])
                    if abs((im.width/im.height)/(target[0]/target[1])-1)>.06:
                        report['attempts'].append(dict(page=n,status='geometry_mismatch'));continue
                    if first is None:first=(im.copy(),n,target)
                    add(im,n,target,None,'full_page')
                if first and stop-time.monotonic()>=10:
                    im,n,target=first;w,h=im.size
                    for left,right in ((0,.55),(.45,1)):
                        add(im.crop((round(w*left),0,round(w*right),h)),n,target,(target[0]*left,0,target[0]*right,target[1]),'column_crop')
            finally:close()
            if not files:return finish('no_safe_images')
            report['planned']=len(files);save(dest,report)
            env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
            print(f'Visual TOC discovery: {len(files)} candidate image regions; Florence-2 starting',flush=True)
            print(f'0/{len(files)} page {plans[0]["page"]}: visual TOC discovery starting',flush=True)
            crops=defaultdict(list);seen=set();found=False;timed_out=False;buffer=b''
            required=set(getattr(a,'quality_recovery_pages',[])) & set(candidates)
            def consume(line):
                nonlocal found
                try:
                    row=json.loads(line);j=row['index'];result=row['result']
                    if type(j)!=int or not 0<=j<len(plans) or j in seen or not isinstance(result,dict):return
                    seen.add(j);plan=plans[j];n=plan['page'];lines=visual_toc_lines(result,plan['target'],plan['box'])
                    print(f'{len(seen)}/{len(files)} page {n}: visual TOC discovery',flush=True)
                    report['attempts'].append(dict(page=n,kind=plan['kind'],lines=len(lines),truncated=bool(result.get('truncated')),status='error' if result.get('error') else 'read',error=str(result.get('error',''))[:250]))
                    if plan['kind']=='column_crop':
                        crops[n].append(lines)
                        if len(crops[n])<2:save(dest,report);return
                        # Deduplicate overlapping crop readings without joining neighbouring columns.
                        merged=[]
                        for r in sorted([z for group in crops[n] for z in group],key=lambda r:(r[2],r[1])):
                            if any(tokens(r[0])==tokens(q[0]) and abs(r[1]-q[1])<max(r[3],q[3])*.3 and abs(r[2]-q[2])<max(r[4],q[4])*.6 for q in merged):continue
                            merged.append(r)
                        lines=merged
                    candidate=[dict(page=n,lines=lines)]
                    report.setdefault('observations',[]).extend(candidate)
                    from editorial_regions import quality_gate
                    visual_rows=visual_contents(pages,candidate,baseline['label'],baseline.get('issue_year'),baseline['total_pages'])
                    if quality_gate(visual_rows,pages,baseline['total_pages'])[0]:
                        report['pages']=[p for p in report['pages'] if p['page']!=n]+candidate
                        found=required<={p['page'] for p in report['pages']}
                    save(dest,report)
                    print(f'Visual TOC discovery: page {n} ({plan["kind"]}), {len(lines)} text regions',flush=True)
                except (ValueError,KeyError,TypeError):pass
            with tempfile.TemporaryFile() as err:
                proc=subprocess.Popen([sys.executable,str(script),'--stream-batch',*files],stdout=subprocess.PIPE,stderr=err,env=env)
                try:
                    with selectors.DefaultSelector() as sel:
                        sel.register(proc.stdout,selectors.EVENT_READ)
                        while not found:
                            remaining=stop-time.monotonic()
                            if remaining<=0:timed_out=True;break
                            if not sel.select(timeout=min(.5,remaining)):continue
                            chunk=os.read(proc.stdout.fileno(),65536)
                            if not chunk:break
                            buffer+=chunk
                            while b'\n' in buffer and not found:
                                line,buffer=buffer.split(b'\n',1);consume(line)
                    if buffer and not timed_out and not found:consume(buffer)
                    if not timed_out and not found:
                        try:proc.wait(timeout=max(.01,stop-time.monotonic()))
                        except subprocess.TimeoutExpired:timed_out=True
                finally:
                    if proc.poll() is None:proc.kill()
                    proc.wait();proc.stdout.close()
                if report['pages']:return finish('recovered')
                if timed_out:return finish('budget_reached')
                if proc.returncode or (report['attempts'] and all(r['status']!='read' for r in report['attempts'])):
                    err.seek(0,os.SEEK_END);err.seek(max(0,err.tell()-1500));report['error']=err.read().decode('utf-8',errors='replace')[-500:];return finish('runtime_error')
            return finish('not_recovered')
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        report['error']=str(exc)[:500];return finish('runtime_error')


def article_crop_plan(report, indexed, pages, profile_pages=()):
    """Select bounded, low-density article regions; never use a whole page as evidence."""
    by_page=defaultdict(list)
    for i,r in enumerate(indexed): by_page[r['page']].append(r)
    plans=[]
    for item in report.get('unresolved_evidence',[]):
        ref=item.get('source_ref',{}); n=item['digital_page']; ev=item.get('evidence',{})
        if ref.get('file')!='review-queue.json' or n<=1 or n in profile_pages or len(by_page[n])>12: continue
        if item.get('content_kind') not in ('Game heading reference','Game title heading (coverage unverified)','Classification Pending','Brief Mention','Gameplay coverage (type needs review)'): continue
        if ev.get('platform_conflict') or ev.get('fragmented_heading') or ev.get('page_context',{}).get('kind') not in ('unclassified','review','preview'): continue
        if not item.get('viable_catalog_candidates'): continue
        i=ref['record_index']; r=indexed[i]; p=pages.get(n,{})
        if r.get('promotion_signals') or 'high_collision_title' in r.get('review_signals',[]): continue
        if r.get('review_tier') not in ('priority_review','review'): continue
        rows=[h for h in p.get('layout_lines',[]) if coords(h)]
        size=p.get('layout_size') or []
        if len(size)<2 or not rows: continue
        W,H=size[:2]
        if not isinstance(W,(int,float)) or not isinstance(H,(int,float)) or min(W,H)<=0: continue
        keys={r['title_key'],*r.get('matched_alias_keys',[])}
        anchors=[h for h in r.get('heading_evidence',[]) if h in rows and any(title_line_match(k,h[0]) or region_key(h[0])==region_key(k) for k in keys)]
        if len(anchors)!=1: continue
        x,y,w,h=anchors[0][1:5]
        other=[o for q in by_page[n] if q is not r and q.get('title_key')!=r['title_key'] for o in q.get('heading_evidence',[]) if o in rows and coords(o)]
        # Fit to the actual left-aligned text column. Refuse a heading with no
        # nearby layout evidence rather than guessing across the next column.
        def samecol(o): return abs(o[1]-x)<=max(h*2.5,W*.045) or (o[1]<=x<=o[1]+o[3] and o[3]<=W*.55)
        below=[o for o in other if o[2]>y+h*.5 and samecol(o)]
        end=min([H,y+max(h*18,H*.16),*(o[2] for o in below)])
        body=[o for o in rows if y+h*.65<=o[2]<end and samecol(o) and o not in other]
        if not body: continue
        x0=max(0,min([x,*[o[1] for o in body]])-h*.2)
        x1=min(W,max([x+w,*[o[1]+o[3] for o in body]])+h*.2)
        # Never cross a competing heading in an adjacent column.
        right=[o[1] for o in other if o[1]>x+w*.8 and y-h<=o[2]<end and not samecol(o)]
        if right: x1=min(x1,min(right)-h*.15)
        if x1<x+w*.95 or x1-x0>W*.72 or end-y<h*2: continue
        plans.append({'record_index':i,'digital_page':n,'title_key':r['title_key'],'title_keys':sorted(keys),'box':[max(0,x0),max(0,y-h*.12),x1,end], 'layout_size':[W,H], 'other_keys':sorted({q['title_key'] for q in by_page[n] if q is not r and q['title_key']!=r['title_key']}),'unique_candidate':len({c['id'] for c in item['viable_catalog_candidates']})==1})
    return sorted(plans,key=lambda r:(not r['unique_candidate'],r['digital_page'],r['record_index']))


def interpret_article_crop(plan, result):
    if result.get('error') or result.get('truncated'): return None
    rows=[r for r in result.get('regions',[]) if r.get('text') and all(isinstance(r.get(k),(int,float)) for k in ('x','y','width','height'))]
    rows.sort(key=lambda r:(r['y'],r['x']))
    keys=set(plan['title_keys'])
    matches=[r for r in rows if any(title_line_match(k,r['text']) or region_key(r['text'])==region_key(k) for k in keys)]
    if len(matches)!=1: return None
    anchor=matches[0]
    # Avoid accepting a crop that contains a competing title, even if our
    # indexed OCR had missed its position. Require instructions below title.
    if any(any(title_line_match(k,r['text']) or region_key(r['text'])==region_key(k) for k in plan['other_keys']) for r in rows if r is not anchor): return None
    body=' '.join(region_text(r['text']) for r in rows if r['y']>=anchor['y']+anchor['height']*.65)
    if len(tokens(body))<5: return None
    kind=classify_instruction_text(body)
    if not kind: return None
    return {'record_index':plan['record_index'],'digital_page':plan['digital_page'],'title_key':plan['title_key'],'recognized_title':anchor['text'],'content_kind':kind,'article_text':body[:1600],'crop_box_layout':plan['box'],'layout_size':plan['layout_size'],'engine':'Florence-2','coverage_status':'unverified'}


def targeted_article_vision(a,out,baseline):
    import subprocess
    from PIL import Image
    fp=baseline['source_fingerprint']; dest=out/'article-vision.json'
    indexed=read(out/'review-queue.json')['records']; pages={p['page']:p for p in read(out/'magazine-evidence.json')['source_pages']}
    profiles=read(out/'profile-leads.json')
    profile_pages={r.get('digital_page') for r in profiles.get('profiles',[])+profiles.get('unresolved_profiles',[])}
    plans=article_crop_plan(baseline,indexed,pages,profile_pages)
    report={'source_fingerprint':fp,'engine':'Florence-2','status':'not_needed','eligible':len(plans),'selected':0,'completed':0,'records':[],'attempts':[]}
    def finish(status):
        report['status']=status; save(dest,report); print(f"Article vision: {report['completed']}/{report['selected']} crops; {len(report['records'])} supported coverage observations; {status}.",flush=True)
    if not plans: return finish('no_eligible_regions')
    # Keep time for the final unified review and server-side metadata generation.
    stop=min(a.deadline-6,time.monotonic()+45)
    if stop-time.monotonic()<15: return finish('insufficient_budget')
    script=Path(__file__).with_name('cover_ocr.py')
    if not script.is_file(): return finish('runtime_unavailable')
    try:
        get,close=source_reader(a.source,baseline['total_pages'])
        with tempfile.TemporaryDirectory(prefix='gv-article-') as tmp:
            files=[]; selected=[]; current=None
            try:
                for plan in plans[:6]:
                    if stop-time.monotonic()<12: break
                    n=plan['digital_page']; W,H=plan['layout_size']
                    if n!=current: im,entry=get(n); current=n
                    if abs((im.width/im.height)/(W/H)-1)>.06: continue
                    box=tuple(round(v*(im.width/W if i%2==0 else im.height/H)) for i,v in enumerate(plan['box']))
                    if box[2]-box[0]<20 or box[3]-box[1]<20: continue
                    crop=im.crop(box); crop.thumbnail((1500,1500)); path=Path(tmp)/f'{len(files):02d}.png'; crop.save(path)
                    files.append(str(path)); selected.append(plan)
            finally: close()
            report['selected']=len(files); report['status']='recognizing'; save(dest,report)
            if not files: return finish('no_safe_crops')
            print(f'0/{len(files)} article crops: Florence-2 starting',flush=True)
            env=dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
            # Read one JSON record at a time without blocking on a slow model.
            # Completed crops are checkpointed immediately and progress is live.
            import selectors
            def consume(line):
                try:
                    row=json.loads(line); j=row['index']; result=row['result']
                    if type(j)!=int or not 0<=j<len(selected) or any(x['index']==j for x in report['attempts']): return
                    plan=selected[j]; accepted=interpret_article_crop(plan,result)
                    report['completed']+=1; report['attempts'].append({'index':j,'record_index':plan['record_index'],'digital_page':plan['digital_page'],'status':'supported' if accepted else 'unverified','error':str(result.get('error',''))[:300]})
                    if accepted: report['records'].append(accepted)
                    save(dest,report)
                    print(f"{report['completed']}/{len(files)} article crops: page {plan['digital_page']}",flush=True)
                except (ValueError,KeyError,TypeError): pass
            timed_out=False; buffer=b''
            with tempfile.TemporaryFile() as err:
                proc=subprocess.Popen([sys.executable,str(script),'--stream-batch',*files],stdout=subprocess.PIPE,stderr=err,env=env)
                try:
                    with selectors.DefaultSelector() as sel:
                        sel.register(proc.stdout,selectors.EVENT_READ)
                        while True:
                            remaining=stop-time.monotonic()
                            if remaining<=0: timed_out=True; break
                            if not sel.select(timeout=min(.5,remaining)): continue
                            chunk=os.read(proc.stdout.fileno(),65536)
                            if not chunk: break
                            buffer+=chunk
                            while b'\n' in buffer:
                                line,buffer=buffer.split(b'\n',1); consume(line)
                    if buffer and not timed_out: consume(buffer)
                    if not timed_out:
                        try: proc.wait(timeout=max(.01,stop-time.monotonic()))
                        except subprocess.TimeoutExpired: timed_out=True
                finally:
                    if proc.poll() is None: proc.kill()
                    proc.wait(); proc.stdout.close()
                error=proc.returncode!=0 and not timed_out
                if error:
                    err.seek(0,os.SEEK_END); err.seek(max(0,err.tell()-1500)); report['error']=err.read().decode('utf-8',errors='replace')[-500:]
            return finish('budget_reached' if timed_out else 'runtime_error' if error else 'completed' if report['completed']==len(files) else 'incomplete')
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        report['error']=str(exc)[:500]; return finish('runtime_error')


def contents_title_keys(value):
    """Normalize punctuation and a clearly hyphenated single-letter prefix without dropping sequel data."""
    raw=region_text(str(value or '')).strip(); keys={' '.join(tokens(raw))}
    m=re.match(r'^\s*([A-Za-z])\s*[-–—]\s*([A-Za-z]{3,})(.*)$',raw)
    if m:keys.add(' '.join(tokens(m.group(1)+m.group(2)+m.group(3))))
    return {k for k in keys if k}


def contents_game_candidates(heading, exact, aliases, subtitle_aliases, year, inherited_platform=None):
    """Resolve an exact TOC title against its printed platform or an explicit parent-section platform."""
    m=re.fullmatch(r'(.+?)\s*\(([^()]+)\)\s*',heading)
    title=m[1].strip() if m else heading.strip()
    platform=PLATFORM_HEADINGS.get(' '.join(tokens(m[2]))) if m else None
    platform=platform or inherited_platform
    if not platform:return title,None,[]
    title=re.sub(r'(?i)^(?:proclassic|proview|prochallenge|protips|review|preview|game review|game preview|game feature|walkthrough|strategy guide|special feature)\s*[:–—-]\s*','',title)
    pk=platform_key(platform); candidates={}
    keys=contents_title_keys(title)
    for key in keys:
        candidates.update({str(g['id']):g for g in exact.get(key,[]) if platform_key(g['platform'])==pk})
    if not candidates:
        for key in keys:
            candidates.update({str(g['id']):g for g,kind in aliases.get(key,[]) if platform_key(g['platform'])==pk})
    if not candidates:
        for key in keys | set().union(*(subtitle_root_keys(k) for k in keys)):
            for g in subtitle_aliases.get((key,pk),{}).values():
                candidates[str(g['id'])]=dict(g,article_subtitle_candidate=True,match_method='subtitle_root_abbreviation')
    return title,platform,[dict(g,chronology=chronology(g,year)) for g in candidates.values()]


def choose_contents_game(viable,corroborated,platform,subtitle_candidate=False,scope_conflict=False):
    """Promote only unique, context-compatible titles; abbreviated roots always require human review."""
    if scope_conflict:return None
    if platform and len(viable)==1:return viable[0]
    if not platform and len(corroborated)==1:return corroborated[0]
    if not platform and len(viable)==1 and not subtitle_candidate:return viable[0]
    return None


def build_contents_mention_trie(catalog,deadline):
    """Index complete catalog titles and explicit aliases for mentions in TOC article headings and blurbs."""
    trie={}; common={'about','action','adventure','baseball','computer','football','game','games','guide','power','quest','review','reviews','sports','strategy','super','tips','video','world'}
    for row in catalog:
        if time.monotonic()>=deadline:raise TimeoutError('Budget expired building contents game index')
        variants=[row['title']]
        for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
            values=row.get(field,[]);values=[values] if isinstance(values,str) else values
            if isinstance(values,list):
                for value in values:
                    if isinstance(value,dict):value=value.get('title') or value.get('name')
                    if isinstance(value,str):variants.append(value)
        for raw in list(variants):
            # OCR often loses apostrophes in possessive game titles. Preserve the
            # original variant as well, and leave collisions for review.
            if re.search(r"(?<=\w)['’](?=\w)",raw):variants.append(re.sub(r"(?<=\w)['’](?=\w)",'',raw))
        for raw in variants:
            key=' '.join(tokens(raw));parts=key.split()
            if not key or (len(parts)==1 and (len(parts[0])<4 or parts[0] in common)):continue
            node=trie
            for token in parts:node=node.setdefault(token,{})
            terminal=node.setdefault(None,[]);info=game_info(row)
            if not any(g['id']==info['id'] for g in terminal):terminal.append(info)
    return trie


def opening_editorial_title_platform(heading, pages, contents_pages):
    """Title-specific platform evidence from an opening editorial, not brand inference.

    Require an explicit hardware noun and the complete title in the same sentence.
    This is a tentative local hint, not proof of an exclusive issue audience.
    """
    key=region_key(heading)
    if len(key.split())<2:return None,[]
    evidence=[]
    aliases=sorted(PLATFORM_HEADINGS.items(),key=lambda x:len(x[0]),reverse=True)
    for p in pages:
        if not 1<p['page']<=10 or p['page'] in contents_pages or strong_promotion(p):continue
        raw=region_text(p.get('text',''))
        if not re.search(r'(?i)\b(?:in this issue|this issue of|feature stories|in our next issue|welcome to (?:our|this))\b',raw):continue
        for sentence in re.split(r'(?<=[.!?])\s+',raw):
            ts=region_key(sentence)
            if len(tokens(ts))>100 or not re.search(r'(?<!\w)'+re.escape(key)+r'(?!\w)',ts):continue
            # Require an explicit system label, never a bare manufacturer name.
            for alias,platform in aliases:
                if alias in ('nintendo','sega','arcade'):continue
                a=region_key(alias)
                if re.search(r'(?<!\w)'+re.escape(a)+r' (?:controls?|controllers?|system|console|owners|players)\b',ts):
                    # Avoid interpreting NES within Super NES as a second system.
                    if a=='nes' and re.search(r'\bsuper nes (?:controls?|controllers?|system|console|owners|players)\b',ts):continue
                    evidence.append({'platform':platform,'digital_page':p['page'],'source':'opening_editorial','quote':sentence[:800]})
    found={e['platform'] for e in evidence}
    return (next(iter(found)) if len(found)==1 else None),evidence


def region_mention_destination(entry, contents, page_map, contexts, hit, viable, deadline=None):
    """Corroborate a TOC synopsis lead on a bounded, mapped article range.

    Only a full title plus its adjacent explicit platform can resolve a port.
    Do not use the next section's pages or infer missing pagination.
    """
    if not entry.get('region_structure') or not viable:return None
    start=entry.get('digital_start',{}).get('digital'); folio=entry.get('printed_start')
    if not start or type(folio)!=int:return None
    later=[r for r in contents if type(r.get('printed_start'))==int and r['printed_start']>folio]
    if not later:return None
    next_folio=min(r['printed_start'] for r in later)
    ends={r.get('digital_start',{}).get('digital') for r in later if r['printed_start']==next_folio}
    if len(ends)!=1 or None in ends:return None
    end=next(iter(ends))
    if not start<end or end-start>32:return None
    keys={hit['key'],*(region_key(c['title']) for c in viable)}
    matches=[]
    for n in range(start,end):
        if deadline is not None and time.monotonic()>=deadline:return None
        p=page_map.get(n)
        if not p or contexts.get(n,{}).get('kind') in ('advertisement','contents','cover','directory','checklist','scoreboard') or strong_promotion(p):continue
        # Join only adjacent, similarly sized and horizontally aligned title rows.
        augmented=dict(p)
        for field in ('layout_lines','cached_vision_lines'):
            rows=[r for r in p.get(field,[]) if coords(r)]; extra=[]
            for r in rows:
                prefix=region_key(r[0])
                if not prefix or not any(k.startswith(prefix+' ') for k in keys):continue
                for q in rows:
                    if not (r[4]*.65<=q[4]<=r[4]*1.5 and 0<=q[2]-r[2]-r[4]<=r[4]*1.2):continue
                    if abs(q[1]+q[3]/2-r[1]-r[3]/2)>max(r[3],q[3])*.2:continue
                    if region_key(r[0]+' '+q[0]) in keys:
                        x=min(r[1],q[1]); extra.append([r[0]+' '+q[0],x,q[2],max(r[1]+r[3],q[1]+q[3])-x,q[4]])
            augmented[field]=rows+extra
        platform,ev=article_platform_hint({'title_key':hit['key'],'matched_alias_keys':list(keys)},augmented)
        if platform:
            for c in viable:
                if platform_key(c['platform'])==platform_key(platform):matches.append((c,n,ev))
        elif ev:return None  # conflicting local platform labels
    if len({c['id'] for c,n,ev in matches})!=1:return None
    c,n,ev=min(matches,key=lambda m:m[1]);return c,n,ev


def digest_article_matches(entry,pages,contexts,trie,year,deadline):
    """Match a digest synopsis to individual articles, not every title to one page.

    Require a full display heading and independent local review/tips evidence.
    Preserve competing editions; a CD label must never silently select a HuCard.
    """
    if not entry.get('unnumbered_summary') or entry.get('coverage_role') not in ('Game review','Game preview','Strategy guide'):return []
    hits=list(find_matches(entry.get('description_text',''),trie,deadline)); results=[]
    for hit in hits:
        key=hit['key']; occurrences=[]
        for p in pages:
            if time.monotonic()>=deadline:raise TimeoutError('Digest article matching budget expired')
            if p['page']<=entry['contents_digital_page'] or contexts.get(p['page'],{}).get('kind') in ('advertisement','contents','cover','directory','checklist','scoreboard') or strong_promotion(p):continue
            height=(p.get('layout_size') or [0,0])[1]
            if not height:continue
            rows=[r for r in p.get('layout_lines',[]) if coords(r)]; display=[r for r in rows if r[4]>=height*.013 and r[2]<height*.87 and len(tokens(r[0]))<=12]
            options=[(r,r[0]) for r in display]
            for r in display:
                # Two adjacent, centered lines can be one complete title.
                for q in display:
                    if 0<q[2]-r[2]<=r[4]*1.8 and abs(q[1]+q[3]/2-r[1]-r[3]/2)<max(r[3],q[3])*.25 and .65*r[4]<=q[4]<=1.5*r[4]:
                        options.append((r,r[0]+' '+q[0]))
            for r,title in options:
                if region_key(title)!=key:continue
                y=r[2];x=r[1];w=r[3]; local=[q[0] for q in rows if y<q[2]<min(height*.92,y+height*.32) and min(x+w,q[1]+q[3])>max(x,q[1])]
                body=' '.join(local); normalized=' '.join(tokens(body)); role=entry['coverage_role']
                ratings=sum(bool(re.search(r'\b'+k+r'\b',normalized)) for k in ('playability','overall','graphics','music'))
                tips=bool(re.search(r'\b(?:press|hold|button|password|code|secret|tip|trick)\b',normalized))
                if len(tokens(body))<12 or (role=='Game review' and ratings<2) or (role=='Strategy guide' and not tips) or role=='Game preview':continue
                # Use only explicit media/platform labels near the review heading.
                nearby=' '.join(q[0] for q in rows if y<=q[2]<=y+height*.10 and min(x+w,q[1]+q[3])>max(x,q[1]))
                platform=None
                if re.search(r'(?i)\bturbo\s*chip\b',nearby):platform='NEC TurboGrafx-16'
                elif re.search(r'(?i)\b(?:super\s+)?c\s*d[\s—_-]*rom\b',nearby) and re.search(r'(?i)\b(?:tg-16|turbografx|turbochip)\b',entry.get('description_text','')):platform='NEC TurboGrafx-CD'
                occurrences.append((p['page'],title,platform,nearby));break
        if len(occurrences)!=1:continue
        n,title,platform,quote=occurrences[0]
        results.append(dict(hit=hit,digital_page=n,title=title,platform=platform,platform_quote=quote))
    return results


def locate_mixed_contents_article(entry,pages,contexts,trie,year,platform,deadline):
    """Suggest a digital destination without manufacturing a printed locator.

    Require multiple distinct TOC titles also observed in display-sized rows
    on a unique article page. Use catalog chronology and scope only to filter
    possible titles, not to fabricate an OCR reading.
    """
    if not entry.get('mixed_row_recovery') or entry.get('section_role')!='article' or entry.get('printed_start') is not None or not trie:return
    keys=set()
    for hit in find_matches(entry.get('description_text',''),trie,deadline):
        if any(chronology(g,year) not in ('release_later_than_issue','platform_later_era') and (not platform or platform_key(g['platform'])==platform_key(platform)) for g in hit['games']):keys.add(hit['key'])
    if len(keys)<2:return
    scored=[]
    for p in pages:
        if time.monotonic()>=deadline:return
        if p['page']<=entry['contents_digital_page'] or contexts.get(p['page'],{}).get('kind') in ('advertisement','contents','cover','checklist','scoreboard') or strong_promotion(p):continue
        h=(p.get('layout_size') or [0,0])[1]
        if not h:continue
        lines=[r[0] for r in p.get('layout_lines',[]) if coords(r) and r[4]>=h*.014 and len(tokens(r[0]))<=14 and r[2]<h*.9]
        matched={k for k in keys if any(re.search(r'(?<!\w)'+re.escape(k)+r'(?!\w)',' '.join(tokens(line))) for line in lines)}
        if len(matched)>=2:scored.append((len(matched),p['page'],sorted(matched)))
    scored.sort(reverse=True)
    if not scored or (len(scored)>1 and scored[0][0]<=scored[1][0]):return
    _,n,matched=scored[0]
    entry['digital_start']={'digital':n,'method':'corroborated_toc_article_titles','support':[{'digital':n,'title_keys':matched}]}


def toc_row_reading(text):
    """Read a single cropped row, keeping the title and folio separate."""
    text=' '.join(text.split()).strip()
    m=re.search(r'(?:\s|[.·…-])(\d{1,3})\s*$',text)
    if not m:return None
    prefix=text[:m.start()].strip()
    leader=re.search(r'(?:[.·…]\s*){2,}',prefix)
    if not leader:return None
    title=prefix[:leader.start()].strip(' .:;–—-')
    if not re.search(r'[A-Za-z]{3}',title) or len(tokens(title))>12:return None
    return title,int(m[1])


def toc_repair_rows(contents,pages,contexts,exact,year,platform,crop_report,deadline):
    """Repair individual rows, not the validated TOC hierarchy or original OCR."""
    def compact(s):return ''.join(tokens(s))
    def body_match(p,title):
        words=' '.join(tokens(title)); body=' '.join(tokens(p.get('text','')))
        if not words:return False
        pattern=r'(?<!\w)'+r'\s*'.join(map(re.escape,words.split()))+r'(?!\w)'
        # Also permit OCR word splitting in a title (e.g. Break Point).
        if re.search(pattern,body):return True
        needle=compact(title)
        ws=body.split()
        return len(needle)>=8 and any(''.join(ws[i:i+k])==needle for k in range(1,min(8,len(words.split())+2)+1) for i in range(max(0,len(ws)-k+1)))
    def good_page(n):
        p=pages.get(n)
        return p if p and contexts.get(n,{}).get('kind') not in ('advertisement','contents','cover','directory','checklist','scoreboard') and not strong_promotion(p) else None
    def same_lane(a,b):return a.get('contents_digital_page')==b.get('contents_digital_page') and a.get('parent_section_id')==b.get('parent_section_id')
    crops={(o.get('page'),tuple(o.get('box',[]))):o for o in crop_report.get('attempts',[]) if o.get('status')=='read'}
    for r in contents:
        if time.monotonic()>=deadline:break
        if r.get('source')=='independent_layout_ocr':continue  # unresolved structural readings remain independent
        if not r.get('numbered_structure') or r.get('section_role')=='category' or not (r.get('heading_unverified') or r.get('printed_start') is None):continue
        original=r['heading']; n=r.get('printed_start'); start=r['digital_start'].get('digital')
        hint=r.get('section_platform_hint') or platform
        neighbors=[q for q in contents if q is not r and same_lane(r,q) and q.get('printed_start') is not None and q['digital_start'].get('digital') is not None]
        left=[q for q in neighbors if q['box'][1]<r['box'][1]]; right=[q for q in neighbors if q['box'][1]>r['box'][1]]
        before=max(left,key=lambda q:q['box'][1],default=None); after=min(right,key=lambda q:q['box'][1],default=None)
        # Offset mapping requires existing independently corroborated anchors on the same TOC.
        anchors=[q for q in contents if q.get('contents_digital_page')==r['contents_digital_page'] and q.get('printed_start') is not None and q.get('digital_start',{}).get('digital') is not None and q['digital_start'].get('method') in ('corroborated_toc_title_offset','corroborated_footer_offset')]
        offsets=Counter(q['digital_start']['digital']-q['printed_start'] for q in anchors)
        off=next(iter(offsets)) if len(offsets)==1 and len(anchors)>=5 else None
        crop=crops.get((r['contents_digital_page'],tuple(r['box'])))
        reading=toc_row_reading(crop.get('text','')) if crop else None
        if reading:
            title,folio=reading
            if n is not None and n!=folio:reading=None
            elif n is None and (not before or not after or not before['printed_start']<folio<after['printed_start']):reading=None
            elif not 1<=folio<=len(pages)*2+8:reading=None
        if reading:
            title,folio=reading
            # A shorter crop can omit a meaningful prefix (e.g. a sequel).
            # Preserve an independently corroborated original title before catalog lookup.
            prefix=original.split(':',1)[0].strip() if ':' in original else ''
            full,short=compact(prefix),compact(title)
            recovery_method='targeted_row_ocr'
            if len(short)>=4 and len(full)>len(short) and full.endswith(short):
                if start and good_page(start) and body_match(good_page(start),prefix):
                    title=prefix
                    recovery_method='original_prefix_corroborated_on_article'
                else:
                    r['row_recovery_conflict']={'original':original,'crop':crop.get('text',''),'reason':'possible_title_prefix_loss'}
                    continue
            # A clean independent row reading is navigation evidence, not a catalog match.
            r['original_heading_ocr']=original;r['heading']=title;r['heading_unverified']=False;r['title_recovery']=recovery_method;r['row_recovery_evidence']=crop
            if n is None:r['printed_start']=n=folio;r['printed_locator_recovery']='targeted_row_ocr'
            if start is None and off is not None and good_page(n+off) and before and after and before['printed_start']<=n<=after['printed_start']:
                start=n+off;r['digital_start']={'digital':start,'method':'recovered_row_corroborated_offset','support':[{'printed':q['printed_start'],'digital':q['digital_start']['digital']} for q in anchors]}
            # Existing early/late rows with a readable printed folio can be mapped using the same stable offset only inside the supported span.
            if start is None and off is not None and min(q['printed_start'] for q in anchors)<=n<=max(q['printed_start'] for q in anchors) and good_page(n+off):
                start=n+off;r['digital_start']={'digital':start,'method':'recovered_row_corroborated_offset','support':[{'printed':q['printed_start'],'digital':q['digital_start']['digital']} for q in anchors]}
        # A readable row with an unmapped folio can use a matching footer at
        # the independently predicted digital page, even outside the anchor span.
        if n is not None and r['digital_start'].get('digital') is None and off is not None:
            p=good_page(n+off)
            h=(p.get('layout_size') or [0,0])[1] if p else 0
            if h and any(coords(q) and q[2]>=h*.90 and re.search(r'(?<!\d)'+str(n)+r'(?!\d)',q[0]) and len(tokens(q[0]))<=8 for q in p.get('layout_lines',[])):
                start=n+off;r['digital_start']={'digital':start,'method':'recovered_row_offset_with_footer','support':[{'printed':n,'digital':start}]}
        if r.get('section_role')!='article':continue
        # A cropped title may still contain a single OCR character error. Only
        # consider full catalog titles recurring on the destination article;
        # a different explicit numeral or ambiguous repair is never selected.
        if reading and start and hint:
            from difflib import SequenceMatcher
            actual=compact(r['heading']); repair={}
            has_exact=any(platform_key(g['platform'])==platform_key(hint) for g in exact.get(region_key(r['heading']),[]))
            if not has_exact and len(actual)>=7:
                for k,gs in exact.items():
                    if time.monotonic()>=deadline:break
                    candidate=compact(k)
                    if abs(len(candidate)-len(actual))>2 or SequenceMatcher(None,actual,candidate).ratio()<.82:continue
                    nums=lambda t:re.findall(r'\d+',t)
                    # If both readings contain numerals, require the same digits.
                    if nums(actual)!=nums(candidate) and (nums(actual) or len(actual)!=len(candidate)):continue
                    if not any(good_page(d) and body_match(good_page(d),k) for d in range(start,min(start+3,after['digital_start']['digital'] if after else start+3))):continue
                    for g in gs:
                        if platform_key(g['platform'])==platform_key(hint) and chronology(g,year) not in ('release_later_than_issue','platform_later_era'):repair[g['id']]=g
                if len(repair)==1:
                    r['heading']=next(iter(repair.values()))['title'];r['title_recovery']='targeted_row_ocr_and_destination_title'
                elif len(repair)>1:r['heading_unverified']=True
        # Existing title prefix plus exact destination text can repair OCR junk without image inference.
        if r.get('heading_unverified') and start and hint and good_page(start):
            prefix=re.split(r'[:.\s]+(?=[^A-Za-z0-9]|$)',original,maxsplit=1)[0]
            prefix=original.split(':',1)[0].strip() if ':' in original else prefix
            # Restrict to a complete title before an explicit colon separator.
            if ':' in original and len(compact(prefix))>=6:
                candidates={g['id']:g for k,gs in exact.items() if compact(k)==compact(prefix) for g in gs if platform_key(g['platform'])==platform_key(hint) and chronology(g,year) not in ('release_later_than_issue','platform_later_era') and body_match(good_page(start),prefix)}
                if len(candidates)==1:
                    r['original_heading_ocr']=original;r['heading']=next(iter(candidates.values()))['title'];r['heading_unverified']=False;r['title_recovery']='destination_full_title_prefix'
        # Missing folio: infer a digital destination only if the title is uniquely
        # present within a bounded gap. Never manufacture a printed page number.
        if r['digital_start'].get('digital') is None and not r.get('heading_unverified') and before and after:
            lo=before['digital_start']['digital']+1;hi=after['digital_start']['digital']
            if 0<hi-lo<=5 and len(compact(r['heading']))>=8:
                hits=[d for d in range(lo,hi) if good_page(d) and body_match(good_page(d),r['heading'])]
                if len(hits)==1:r['digital_start']={'digital':hits[0],'method':'unique_title_between_mapped_neighbors','support':[{'digital':lo-1},{'digital':hi},{'digital':hits[0],'title_evidence':r['heading']}]}


def targeted_toc_rows(a,out,baseline):
    """Bounded single-line Tesseract retries for damaged validated TOC rows."""
    import subprocess
    rows=[r for r in baseline.get('printed_contents',[]) if r.get('source')!='independent_layout_ocr' and r.get('numbered_structure') and r.get('section_role')!='category' and (r.get('heading_unverified') or r.get('printed_start') is None)]
    rows.sort(key=lambda r:r.get('section_role')!='article')
    rows=rows[:16]
    report=dict(source_fingerprint=baseline['source_fingerprint'],engine='Tesseract PSM 7 row crop',status='not_needed',planned=len(rows),attempts=[])
    dest=out/'toc-row-recovery.json'
    def finish(status):
        report['status']=status;save(dest,report);return report
    if not rows:return finish('not_needed')
    stop=min(a.deadline-18,time.monotonic()+22)
    if stop-time.monotonic()<3:return finish('insufficient_budget')
    pages={p['page']:p for p in read(out/'magazine-evidence.json')['source_pages']}
    try:
        from PIL import ImageOps, ImageStat
        get,close=source_reader(a.source,baseline['total_pages'])
        try:
            images={}
            with tempfile.TemporaryDirectory(prefix='gv-toc-row-') as tmp:
                for r in rows:
                    if stop-time.monotonic()<1:break
                    n=r['contents_digital_page']; box=r['box']; attempt=dict(page=n,box=box,status='error')
                    try:
                        if n not in images:images[n]=get(n)[0]
                        im=images[n];w,h=pages[n]['layout_size'][:2];x,y,bw,bh=box
                        if not all(isinstance(v,(int,float)) and v>0 for v in (w,h,bw,bh)):raise ValueError('Invalid index geometry')
                        if abs((im.width/im.height)/(w/h)-1)>.06:raise ValueError('Page geometry differs from index')
                        # Keep the folio, but exclude neighboring rows; OCR at original resolution.
                        crop=im.crop((max(0,int((x-bh*.14)*im.width/w)),max(0,int((y-bh*.22)*im.height/h)),min(im.width,int((x+bw+bh*.2)*im.width/w)),min(im.height,int((y+bh*.95)*im.height/h))))
                        if crop.width<10 or crop.height<8:raise ValueError('Invalid row crop')
                        crop=crop.convert('L')
                        if crop.height<90:crop=crop.resize((int(crop.width*90/crop.height),90))
                        if ImageStat.Stat(crop).median[0]<128:crop=ImageOps.invert(crop)
                        crop=ImageOps.autocontrast(crop).point(lambda v:255 if v>130 else 0)
                        crop=ImageOps.expand(crop,border=12,fill=255)
                        path=Path(tmp)/'row.png';crop.save(path)
                        res=subprocess.run(['tesseract',str(path),'stdout','-l','eng','--psm','7'],capture_output=True,text=True,encoding='utf-8',errors='replace',check=True,timeout=max(.1,min(3,stop-time.monotonic())))
                        attempt.update(status='read',text=res.stdout.strip())
                    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:attempt['error']=str(exc)[:180]
                    report['attempts'].append(attempt);save(dest,report)
                    print(f"{len(report['attempts'])}/{len(rows)} page {n}: TOC row recovery",flush=True)
        finally:close()
    except (ImportError,OSError,ValueError,subprocess.SubprocessError) as exc:report['error']=str(exc)[:200];return finish('runtime_error')
    return finish('completed' if len(report['attempts'])==len(rows) else 'budget_reached')


def department_tip_leads(contents,pages,contexts,exact,aliases,year,platform):
    """Read game-led tip subheadings inside a mapped, bounded tips department."""
    leads=[]
    for i,r in enumerate(contents):
        if r.get('heading_unverified') or r.get('section_role')!='department' or not re.search(r'(?i)\b(?:tips|cheats|codes|hints|secrets|tricks|passwords)\b',r['heading']):continue
        start=r.get('digital_start',{}).get('digital'); hint=r.get('section_platform_hint') or platform
        if not start or not hint:continue
        later=[q['digital_start']['digital'] for q in contents if q.get('digital_start',{}).get('digital') and q['digital_start']['digital']>start]
        # The next printed department boundary can limit the scan even if it
        # has no digital destination; never extend beyond four digital pages.
        folio=r.get('printed_start'); following=[q['printed_start'] for q in contents if folio is not None and q.get('printed_start') is not None and q['printed_start']>folio]
        end=min([start+4,*later,*([start+min(following)-folio] if following and folio is not None else [])])
        for n in range(start,end):
            p=pages.get(n)
            if not p or contexts.get(n,{}).get('kind') in ('advertisement','contents','cover','directory','checklist','scoreboard') or strong_promotion(p):continue
            local_platform,local_evidence=page_platform_hint(p)
            if local_platform and platform_key(local_platform)!=platform_key(hint) or len({platform_key(e['platform']) for e in local_evidence})>1:continue
            size=p.get('layout_size') or [0,0]
            if len(size)<2:continue
            w,h=size[:2]
            if not w or not h:continue
            rows=[q for q in p.get('layout_lines',[]) if coords(q) and q[3]>q[4] and q[2]<h*.94]
            if not rows:continue
            median=statistics.median(q[4] for q in rows)
            heads=[]
            for q in rows:
                if q[4]<max(h*.014,median*1.15) or len(tokens(q[0]))>9:continue
                key=region_key(q[0]); cs=exact.get(key,[])
                if not cs:cs=[g for g,kind in aliases.get(key,[]) if kind=='catalog_alias']
                if cs:heads.append((q,cs))
            for q,cs in heads:
                x,y,bw,bh=q[1:5]
                next_heads=[a[2] for a,_ in heads if a[2]>y and abs(a[1]-x)<w*.10]
                stop=min([y+h*.15,*next_heads])
                local=[a for a in rows if y+bh*.65<=a[2]<stop and abs(a[1]-x)<w*.10 and a[4]<=bh*1.1 and len(tokens(a[0]))<=12]
                proof=next((a[0] for a in sorted(local,key=lambda a:a[2]) if re.search(r'(?i)\b(?:play as|level (?:skip|select|pass\s*codes?)|(?:game|additional|secret|invincib\w*|cheat|pass)\s*codes?|\d+\s+continues|defeating the|unlock|secret teams|create player tip|wireframe mode|unlimited (?:lives|bullets|ammo)|view fmv)\b',a[0])),None)
                if not proof:continue
                candidates=[dict(g,chronology=chronology(g,year)) for g in cs]
                viable={g['id']:g for g in candidates if platform_key(g['platform'])==platform_key(hint) and g['chronology'] not in ('release_later_than_issue','platform_later_era')}
                if len(viable)!=1:continue
                chosen=next(iter(viable.values()))
                leads.append((i,n,q[0],candidates,chosen,{'collection':'mapped_tips_department','department':r['heading'],'article_platform_hint':hint,'context_compatible_catalog_ids':[chosen['id']],'identity_method':'exact_game_heading_and_local_tip_label','quotes':[{'source':'layout_lines','quote':q[0],'page':n},{'source':'layout_lines','quote':proof,'page':n}]}))
    return leads


def unified_review(out, document_key=None, catalog_path=None):
    """Create a read-only review contract; never promote a candidate into a relationship."""
    out=Path(out)
    base=read(out/'content-candidates.json')
    fp=base['source_fingerprint']; total=base['total_pages']
    # Keep the validated document identity independent of per-title lookup keys.
    report_document_key=document_key or base.get('document_key')
    if report_document_key and (not re.fullmatch(r'[0-9a-f]{64}/[0-9a-f]{64}',report_document_key) or report_document_key.split('/')[-1]!=fp):
        raise ValueError('Document key does not match report fingerprint')
    def optional(name):
        p=out/name
        if not p.exists(): return None
        d=read(p)
        if d.get('source_fingerprint')!=fp: raise ValueError('Fingerprint mismatch in '+name)
        return d
    profiles=optional('profile-leads.json') or {}
    visual=optional('visual-profile-resolved.json') or {}
    raw=optional('visual-profile-results.json') or {}
    indexed=optional('review-queue.json') or {}
    article_vision=optional('article-vision.json') or {}
    article_by_index={r['record_index']:r for r in article_vision.get('records',[])}
    sections=optional('section-leads.json') or {}
    page_evidence=optional('magazine-evidence.json') or {}
    # Scope must be explicitly stated in editorial/cover audience wording,
    # not inferred from a magazine name, release date, or catalog majority.
    # A single-platform issue hint is still tentative for any individual article.
    scope_patterns=[('Nintendo Entertainment System',r'(?:nintendo entertainment system|nes)'),
                    ('Super Nintendo Entertainment System',r'(?:super nintendo entertainment system|super nintendo|snes)'),
                    ('Sega Genesis',r'(?:sega genesis|genesis|mega drive)'),
                    ('Sega Game Gear',r'(?:sega game gear|game gear)'),
                    ('Sega Master System',r'(?:sega master system|master system)'),
                    ('Sega CD',r'(?:sega cd|mega cd)'),
                    ('NEC TurboGrafx-16',r'(?:turbografx[ -]?16|turbo grafx[ -]?16|tg[ -]?16)')]
    scope_evidence=[]
    for p in page_evidence.get('source_pages',[]):
        if not 1<=p['page']<=3 or strong_promotion(p): continue
        for source,raw_text in [('ocr',p.get('text','')),('cached_vision_lines','\n'.join(x[0] for x in p.get('cached_vision_lines',[])))]:
            text=re.sub(r'(?<=\w)-\s*\n\s*(?=\w)','',raw_text)
            text=' '.join(text.split())
            for platform,pattern in scope_patterns:
                for m in re.finditer(r'(?i)\b(?:games you play on your|source for|official magazine (?:for|of)|magazine (?:for|dedicated to)|guide (?:for|to)|welcome to the exciting world of)\s+(?:the\s+)?'+pattern+r'\b(?:\s+(?:players|owners|games|system)\b)?',text):
                    # Avoid treating one member of a listed set as exclusive.
                    tail=text[m.end():]
                    issue_clause=re.match(r'\s+and\s+the\s+(.*?)\b(?:first|next|new|latest|current|premiere)\s+issue\b',tail[:85],re.I)
                    editorial_tail=bool(issue_clause and (not tokens(issue_clause[1]) or (mixed_contents_entries(p, page_evidence.get('total_pages',total)) and all(len(t)<=2 for t in tokens(issue_clause[1])))))
                    if re.match(r'\s*(?:,|/|&|and\b|or\b)',tail,re.I) and not editorial_tail: continue
                    scope_evidence.append({'platform':platform,'digital_page':p['page'],'source':source,'quote':m.group()})
    scope_platforms={r['platform'] for r in scope_evidence}
    issue_scope=next(iter(scope_platforms)) if len(scope_platforms)==1 else None
    metadata_platform=base.get('publication_platform_hint','')
    if not isinstance(metadata_platform,str) or not metadata_platform.strip() or re.search(r'(?i)multi[ -]?platform|unknown|various',metadata_platform):metadata_platform=None
    games={}; unresolved=[]; consumed=set(); navigation=[]
    page_map={p['page']:p for p in page_evidence.get('source_pages',[])}
    genre_context=base['label']+' '+ ' '.join(p.get('text','') for n,p in page_map.items() if n<=3)
    suppressed=list(base.get('suppressed_evidence',[]))
    title_counts=Counter(r['page'] for r in base.get('candidates',[]))
    indexed_by_page=defaultdict(list)
    for r in indexed.get('records',[]): indexed_by_page[r['page']].append(r)
    contexts={n:directory_context(p,indexed_by_page[n],page_context(p,title_counts[n])) for n,p in page_map.items()}
    front=optional('front-matter.json')
    contents=front['records'] if front is not None else printed_contents(list(page_map.values()),base['label'],base.get('issue_year'),total)
    layout_discovery=optional('layout-discovery.json') or {}
    if front is None and not contents and layout_discovery.get('status')=='recovered':
        contents=layout_discovery.get('records',[])
    toc_recovery=optional('toc-recovery.json') or {}
    visual_toc=optional('visual-toc.json') or {}
    if front is None and not contents and visual_toc.get('status')=='recovered' and visual_toc.get('pages'):
        contents=visual_contents(list(page_map.values()),visual_toc['pages'],base['label'],base.get('issue_year'),total)
    if front is None and not contents and toc_recovery.get('status')=='recovered' and toc_recovery.get('pages'):
        contents=contents_with_recovery(list(page_map.values()),toc_recovery['pages'],base['label'],base.get('issue_year'),total)
    # Immutable structural observation before any catalog-guided title repair.
    structural_contents=json.loads(json.dumps(contents))
    for n in {r['contents_digital_page'] for r in contents}:
        if contexts[n]['kind']!='advertisement': contexts[n]={'kind':'contents','signals':['validated editorial contents layout']}
    scheduled=set(base.get('reading_plan',{}).get('selected_pages',page_map))
    regions, inferred_platform, inferred_scope=region_leads([p for n,p in page_map.items() if n in scheduled],base.get('candidates',[]),contexts,base.get('issue_year'),issue_scope)
    save(out/'region-leads.json',{'revision':REV,'source_fingerprint':fp,'records':regions,'inferred_platform':inferred_platform,'inferred_platform_evidence':inferred_scope})
    deferred=[]
    # Do not re-interpret crowded profile blocks as heading-only articles;
    # the existing visual/profile resolver owns those blocks.
    profile_pages={r.get('digital_page') for r in profiles.get('profiles',[])+profiles.get('unresolved_profiles',[])+visual.get('records',[])}
    assistance_issue=bool(re.search(r'\b(?:secret (?:w|vv)eapons and tactics|(?:cheats|tips|strategy|walkthroughs?) (?:guide|magazine)|guide to (?:cheats|tips|strategies|secrets))\b',genre_context,re.I))
    def page(n):
        if type(n)!=int or not 1<=n<=total: raise ValueError('Invalid digital page: '+str(n))
        return n
    def add(source, index, n, title, kind, candidates, selected, confidence, evidence, status):
        n=page(n)
        ref={'file':source,'record_index':index}
        if contexts.get(n,{}).get('kind')=='advertisement':
            suppressed.append({'reason':'commercial_advertisement','source_ref':ref,'digital_page':n,'printed_title':title,'catalog_candidates':candidates,'signals':contexts[n]['signals'],'evidence':evidence})
            return
        if source in ('profile-leads.json','visual-profile-resolved.json'):
            commercial=commercial_region_signals(str(evidence.get('description_ocr') or ''))
            if commercial:
                suppressed.append({'reason':'commercial_article_region','source_ref':ref,'digital_page':n,'printed_title':title,'catalog_candidates':candidates,'signals':commercial,'evidence':evidence})
                return
        explicit=evidence.get('article_platform_hint')
        if explicit:
            prior_ids=evidence.get('context_compatible_catalog_ids')
            compatible=[c['id'] for c in candidates if platform_key(c['platform'])==platform_key(explicit) and (prior_ids is None or c['id'] in prior_ids)]
            evidence=dict(evidence,context_compatible_catalog_ids=compatible)
            if selected and selected['id'] not in compatible:
                selected=None;confidence='unresolved'
        item={'digital_page':n,'printed_title':title,'content_kind':kind,'confidence':confidence,
              'source_status':status,'evidence':evidence,'source_ref':ref,'catalog_candidates':candidates,
              'coverage_status':'unverified', 'viable_catalog_candidates':[c for c in candidates if eligible(c) and (evidence.get('context_compatible_catalog_ids') is None or c.get('id') in evidence['context_compatible_catalog_ids'])]}
        if selected is None:
            vs=item['viable_catalog_candidates']; ids={c.get('id') for c in vs}
            item['resolution_reason']=('Printed platform has no compatible catalog candidate' if evidence.get('article_platform_hint') and not ids else
                'Subtitle / edition verification required' if any(c.get('article_subtitle_candidate') for c in vs) else
                'Conflicting platform evidence' if evidence.get('platform_conflict') else
                'Incomplete title or sequel evidence' if evidence.get('fragmented_heading') else
                'Printed page not yet mapped to a digital page' if status=='unverified_contents_pagination' else
                'No compatible catalog candidate' if not ids else
                'Platform selection required' if len({c.get('platform') for c in vs})>1 else
                'Multiple catalog editions' if len(ids)>1 else
                'Catalog candidate found; coverage or title needs review')
            unresolved.append(item); return
        gid=selected.get('id')
        if not gid or not any(x.get('id')==gid for x in candidates): raise ValueError('Selected game missing from candidate set')
        g=games.setdefault(gid,{'game_id':gid,'title':selected['title'],'platform':selected['platform'],
                                'review_status':'pending_review','evidence':[]})
        if (g['title'],g['platform'])!=(selected['title'],selected['platform']): raise ValueError('Inconsistent catalog identity '+gid)
        g['evidence'].append(item)
    def eligible(c):
        return c.get('chronology') not in ('release_later_than_issue','platform_later_era') and not c.get('platform_conflict',False)
    kind='Game profile / catalog description'
    prior=profiles.get('unresolved_profiles',[])
    rawmap={r['sample']:r for r in raw.get('records',[])}
    if len(rawmap)!=len(raw.get('records',[])): raise ValueError('Duplicate visual sample numbers')
    for i,r in enumerate(visual.get('records',[])):
        sample=r['sample']; original=rawmap.get(sample)
        if not original or original['digital_page']!=r['digital_page']: raise ValueError('Visual report sample mismatch')
        # Associate only the exact source block: a sample number by itself is not sufficient.
        if 1<=sample<=len(prior):
            p=prior[sample-1]
            if (p['digital_page'],p['description_ocr'],p['publisher_text'])==(original['digital_page'],original.get('description_ocr'),original.get('publisher')):
                consumed.add(sample-1)
        direct=[g for g in r.get('eligible_catalog_candidates',[]) if eligible(g)]
        tentative=[g for g in r.get('section_compatible_candidates',[]) if eligible(g)]
        selected=None; confidence='unresolved'
        if r['status']=='unique_review_lead' and len(direct)==1 and r.get('platform_hints') and not r.get('source_ocr_truncated'):
            selected=direct[0]; confidence='platform_supported_review'
        elif r.get('section_review_status')=='tentative_unique_review_lead' and len(tentative)==1 and not r.get('source_ocr_truncated'):
            selected=tentative[0]; confidence='section_inferred_review'
        add('visual-profile-resolved.json',i,r['digital_page'],r.get('title'),kind,r.get('catalog_candidates',[]),selected,confidence,
            {'heading_lines':r.get('title_lines',[]),'platform_hints':r.get('platform_hints',[]),'platform_evidence_scope':r.get('platform_evidence_scope'),
             'platform_evidence':r.get('platform_evidence',[]),'section_platform_hint':r.get('section_platform_hint'),
             'description_ocr':original.get('description_ocr'),'publisher':original.get('publisher'),'sample':sample,
             'source_entry':original.get('source_entry'),'crop_box_original_pixels':original.get('crop_box_original_pixels'),
             'source_ocr_truncated':r.get('source_ocr_truncated',False)},r['status'])
    for i,r in enumerate(profiles.get('profiles',[])):
        supported=[g for g in r.get('platform_supported_catalog_candidates',[]) if eligible(g)]
        selected=supported[0] if r.get('identity_status')=='platform_supported_unique' and len(supported)==1 else None
        add('profile-leads.json',i,r['digital_page'],r.get('heading_text'),kind,r.get('catalog_candidates',[]),selected,
            'platform_supported_review' if selected else 'unresolved',{'collection':'profiles','description_ocr':r.get('description_ocr'),
            'publisher':r.get('publisher_text'),'heading_box':r.get('heading_box'),'description_boxes':r.get('description_boxes'),
            'platform_hints':r.get('platform_hints',[]),'platform_evidence_scope':r.get('platform_evidence_scope')},r['identity_status'])
    for i,r in enumerate(prior):
        if i in consumed: continue
        add('profile-leads.json',i,r['digital_page'],None,kind,[],None,'unresolved',{'collection':'unresolved_profiles',
            'description_ocr':r.get('description_ocr'),'publisher':r.get('publisher_text'),'heading_ocr':r.get('heading_ocr',[])},r['reason'])
    for i,r in enumerate(indexed.get('records',[])):
        p=page_map.get(r['page'])
        if contexts.get(r['page'],{}).get('kind')=='advertisement':
            suppressed.append({'reason':'commercial_advertisement','source_ref':{'file':'review-queue.json','record_index':i},'digital_page':r['page'],'signals':contexts[r['page']]['signals'],'record':r}); continue
        reason='publication_masthead' if masthead_collision(r,p,base['label']) else ('unsupported_single_word_alias' if weak_alias(r) else None)
        if reason:
            suppressed.append({'reason':reason,'source_ref':{'file':'review-queue.json','record_index':i},'record':r}); continue
        # Only a canonical full heading + local gameplay evidence
        # and a unique context-compatible catalog ID can become a tentative review entry.
        candidates=r.get('catalog_candidates',[])
        headings=r.get('heading_evidence',[])
        exact=any(title_line_match(r['title_key'],h[0]) for h in headings)
        article_platform,article_platform_evidence=article_platform_hint(r,p or {})
        local_platform,local_platform_evidence=page_platform_hint(p)
        if article_platform:
            local_platform=article_platform; local_platform_evidence=article_platform_evidence
        context=local_platform or issue_scope
        toc_supported=[c for c in r.get('platform_supported_catalog_candidates',[]) if eligible(c) and (not article_platform or platform_key(c['platform'])==platform_key(article_platform))]
        # If independent platform signals disagree, leave the record unresolved.
        local_conflict=bool(local_platform and issue_scope and platform_key(local_platform)!=platform_key(issue_scope)) or len({platform_key(x['platform']) for x in article_platform_evidence})>1
        # Multiple page-level headings on a multi-system page establish no exclusive
        # context; only contradictory specific evidence is a conflict.
        toc_conflict=bool(context and toc_supported and any(platform_key(c['platform'])!=platform_key(context) for c in toc_supported))
        supported=[c for c in candidates if eligible(c) and context and platform_key(c['platform'])==platform_key(context)]
        if not context: supported=toc_supported
        selected=None
        pc=contexts.get(r['page'],{'kind':'unclassified','signals':[]})
        gameplay=bool(r.get('nearby_gameplay_text') or r.get('kind_evidence'))
        if (r['page']>1 and exact and len(tokens(r['title_key']))>=2 and not local_conflict and not toc_conflict
            and r.get('review_tier') in ('priority_review','review') and not r.get('promotion_signals') and not r.get('platform_conflict')
            and pc['kind'] not in ('cover','checklist','advertisement','contents','scoreboard','directory') and gameplay and not fragmented_heading(r['title_key'],p) and len({c['id'] for c in supported})==1):
            selected=supported[0]
        viable=[c for c in candidates if eligible(c)]
        # Without platform evidence, a unique date-compatible catalog candidate is
        # a tentative identity only, and only on an explicitly labelled review
        # with a prominent full title and repeated body mentions.
        full_review=(pc['kind'] in ('review','preview') and context_title_heading(r,p) and not local_conflict and not toc_conflict
                     and not r.get('platform_conflict') and not r.get('promotion_signals'))
        if full_review:
            options=supported if context or toc_supported else viable
            if len({c['id'] for c in options})==1: selected=options[0]
        kinds=sorted({e['kind_hint'] for e in r.get('kind_evidence',[]) if e.get('kind_hint')})
        kind=r.get('kind') or descriptive_coverage(r,p,selected)
        if full_review: kind='Game review (explicit heading)' if pc['kind']=='review' else 'Game preview (explicit heading)'
        elif pc['kind']=='cover': kind='Cover mention'
        elif pc['kind']=='checklist': kind='Catalog / checklist reference'
        elif pc['kind']=='directory': kind='Game directory reference'
        elif pc['kind']=='advertisement': kind='Possible advertisement'
        elif pc['kind']=='scoreboard': kind='High-score / competition reference'
        elif pc['kind']=='contents': kind='Contents reference'
        if pc['kind'] not in ('cover','checklist','advertisement','contents','scoreboard','directory') and gameplay and kind in ('Game heading reference','Game title heading (coverage unverified)','Brief Mention'):
            kind='Gameplay information (review lead)'
        kind=assistance_coverage(r,kind,genre_context)
        # Substantive coverage plus a credible title and one eligible catalog ID
        # is sufficient for a *probable* lead, even on a multi-platform issue.
        probable=False
        alias_keys={r['title_key'],*r.get('matched_alias_keys',[])}
        alias_keys.update(region_key(e['printed_title']) for e in r.get('evidence',[]) if e.get('printed_title') and e.get('match_method')=='catalog_alias' and len(tokens(e['printed_title']))>=2)
        full_heading=any(title_line_match(k,h[0]) for k in alias_keys for h in headings)
        fragment=any(fragmented_heading(k,p) for k in alias_keys)
        # Refine already associates nearby gameplay evidence with a title line.
        # Accept its recorded title evidence even if a platform suffix or OCR
        # punctuation prevents the stricter standalone-heading comparison.
        title_anchor=bool(headings)  # refine() already validates title lines, including platform suffixes
        safe_heading=not fragment and (full_heading or (title_anchor and gameplay and 'high_collision_title' not in r.get('review_signals',[])))
        options=supported if context or toc_supported else viable
        if (selected is None and r['page']>1 and safe_heading and substantive_kind(kind)
            and r.get('review_tier') in ('priority_review','review') and not r.get('promotion_signals')
            and not (local_conflict or toc_conflict or r.get('platform_conflict'))
            and pc['kind'] not in ('cover','checklist','advertisement','contents','scoreboard','directory')
            and len({c['id'] for c in options})==1
            and (len(tokens(r['title_key']))>=2 or (len(r['title_key'])>=4 and gameplay))):
            selected=options[0]; probable=True
        # A credible full title heading is an identity lead even if its article
        # type is unknown. Heading-only pages require explicit manual coverage
        # classification before a relationship may be saved.
        heading_only=False; local_article=''
        if (r['page']>1 and kind in ('Game heading reference','Game title heading (coverage unverified)','Classification Pending','Brief Mention')
            and pc['kind'] not in ('cover','checklist','advertisement','contents','scoreboard','directory')
            and r['page'] not in profile_pages and len(indexed_by_page[r['page']])<=12
            and full_heading and not fragment and not (local_conflict or toc_conflict or r.get('platform_conflict') or r.get('promotion_signals'))
            and r.get('review_tier') in ('priority_review','review') and 'high_collision_title' not in r.get('review_signals',[])):
            detected,local_article=heading_assistance(r,p,indexed_by_page[r['page']])
            if detected: kind=detected
            # Do not treat an ordinary one-word heading as a match without
            # instruction evidence; full multiword headings can be reviewed.
            if selected is None and len({c['id'] for c in options})==1 and (detected or (assistance_issue and len(tokens(r['title_key']))>=2 and len(tokens(local_article))>=12)):
                selected=options[0]; probable=True; heading_only=not bool(detected)
                if heading_only: kind='Game heading reference'
        visual_article=article_by_index.get(i)
        if (selected is None and visual_article and visual_article.get('digital_page')==r['page'] and visual_article.get('title_key')==r['title_key']
            and not fragment and not (local_conflict or toc_conflict or r.get('platform_conflict') or r.get('promotion_signals'))
            and r['page']>1 and pc['kind'] in ('unclassified','review','preview') and r['page'] not in profile_pages
            and r.get('review_tier') in ('priority_review','review') and 'high_collision_title' not in r.get('review_signals',[])
            and substantive_kind(visual_article.get('content_kind'))):
            kind=visual_article['content_kind']; local_article=visual_article['article_text']
            if len({c['id'] for c in options})==1: selected=options[0]; probable=True; heading_only=False
        # Subtitle editions are manual candidates, never automatically selected.
        if selected and selected.get('article_subtitle_candidate'): selected=None; probable=False
        evidence={'article_platform_hint':article_platform,'article_platform_evidence':article_platform_evidence,'review_tier':r.get('review_tier'),'flags':r.get('flags',[]),'quotes':r.get('evidence',[]),'heading_evidence':headings,
             'nearby_gameplay_text':r.get('nearby_gameplay_text',[]),'kind_evidence':r.get('kind_evidence',[]),
             'issue_platform_scope':issue_scope,'issue_platform_evidence':scope_evidence,'page_platform_evidence':local_platform_evidence,
             'contents_platform_hints':r.get('contents_platform_hints',[]),'fragmented_heading':fragmented_heading(r['title_key'],p),'platform_conflict':local_conflict or toc_conflict or r.get('platform_conflict',False),
             'page_context':pc,'context_compatible_catalog_ids':[c['id'] for c in supported] if article_platform or ((context or toc_supported) and not (local_conflict or toc_conflict or r.get('platform_conflict'))) else None,'local_article_text':local_article[:1600], 'identity_method':'unique_catalog_heading_coverage_pending' if heading_only else 'unique_catalog_with_local_coverage' if probable else 'chronology_only_tentative' if selected and full_review and not context and not toc_supported else 'context_supported' if selected else None}
        if visual_article: evidence['article_vision']=visual_article
        if article_platform and pc['kind'] not in ('cover','checklist','contents','scoreboard','directory','advertisement'):
            local_kind,local_body=heading_assistance(r,p,indexed_by_page[r['page']])
            if local_kind:
                kind=local_kind; local_article=local_body; evidence['local_article_text']=local_body[:1600]
            if selected is None and local_kind and len({c['id'] for c in supported})==1 and not supported[0].get('article_subtitle_candidate') and not (fragment or local_conflict or toc_conflict or r.get('platform_conflict') or r.get('promotion_signals')) and r.get('review_tier') in ('priority_review','review'):
                selected=supported[0]; probable=True
        title=next((e['printed_title'] for e in r.get('evidence',[]) if e.get('printed_title') and e.get('source') in ('layout_lines','cached_vision_lines')),r['title_key'])
        if pc['kind'] not in ('cover','checklist','contents','scoreboard','directory','advertisement'):
            kind=kind if local_article else scoped_assistance_label(r,kind,p,indexed_by_page[r['page']],genre_context)
        if pc['kind'] in ('unclassified','review','preview'):
            scoped=local_article or bounded_article_text(r,p,indexed_by_page[r['page']])
            local_promo=commercial_region_signals(scoped)
            if local_promo:
                suppressed.append({'reason':'commercial_article_region','source_ref':{'file':'review-queue.json','record_index':i},'digital_page':r['page'],'printed_title':title,'signals':local_promo,'evidence':evidence})
                continue
            # Exact identity and substantive local evidence are separate requirements.
            # A substring or a neighbouring game's instructions cannot establish coverage.
            if heading_only:
                selected=None; probable=False; kind='Game heading reference'
                evidence['identity_method']=None
                evidence['editorial_gate']='Heading only; verify article before matching'
            elif selected or substantive_kind(kind):
                scoped_kind=classify_region_article([[scoped]],pc['kind']) if scoped else None
                visual_kind=visual_article and substantive_kind(visual_article.get('content_kind'))
                if not full_heading or not (scoped_kind or visual_kind):
                    selected=None; probable=False; kind='Game heading reference' if full_heading else 'Brief Mention'
                    evidence['identity_method']=None
                    evidence['editorial_gate']='Insufficient exact heading or bounded editorial evidence'
        if metadata_platform and not issue_scope and not local_platform and not selected and not full_heading and not r.get('heading_evidence') and not any(platform_key(c.get('platform',''))==platform_key(metadata_platform) for c in candidates):
            suppressed.append({'reason':'unanchored_cross_platform_mention','digital_page':r['page'],'source_ref':{'file':'review-queue.json','record_index':i},'printed_title':title,'evidence':evidence});continue
        if pc['kind'] in ('cover','checklist','contents','scoreboard','directory'):
            # These references never create a game lead. Link to an existing lead
            # only when the same full title resolves to one compatible ID.
            keys={r['title_key'],*r.get('matched_alias_keys',[])}
            exact_ref=any(title_line_match(k,h[0]) for k in keys for h in headings) and not any(fragmented_heading(k,p) for k in keys)
            if pc['kind']=='scoreboard':
                # Score rows are prefixed by a numeric score, not a title heading.
                exact_ref=any((m:=re.match(r'^\s*[0-9][0-9, .]*\s+(.+)$',region_text(e.get('quote','')))) and region_key(m.group(1)) in keys for e in r.get('evidence',[]) if e.get('source')=='layout_lines')
            deferred.append((i,r,title,kind,candidates,(supported if context or toc_supported else viable) if exact_ref and not evidence['platform_conflict'] else [],evidence))
        else:
            add('review-queue.json',i,r['page'],title,kind,candidates,selected,'probable_review' if probable else 'section_inferred_review' if selected else 'unresolved',evidence,r['status'])
    for i,r in enumerate(sections.get('sections',[])):
        nav={'source_ref':{'file':'section-leads.json','record_index':i},**r}
        navigation.append(nav)
        start=r.get('digital_start',{}).get('digital')
        options=r.get('title_options',[])
        if not start or not options: continue
        # Keep the complete navigation lead, and only propose game identities
        # supported by an in-section mention and a stated platform scope.
        # Never select one game if competing title options exist.
        if len(options)!=1: continue
        opt=options[0]
        if opt.get('method') not in ('exact_heading_or_catalog_alias','shared_distinctive_word_near_section_start_review_only'): continue
        local=opt.get('title_mention_digital_pages',[])
        if not local: continue
        candidates=opt.get('catalog_candidates',[])
        supported=[c for c in candidates if eligible(c) and issue_scope and platform_key(c.get('platform',''))==platform_key(issue_scope)]
        selected=supported[0] if len({c['id'] for c in supported})==1 else None
        if not selected: continue
        # A table of contents names a feature, not necessarily a walkthrough.
        # A compound or contextual heading can represent only part of it.
        contextual=opt['method']!='exact_heading_or_catalog_alias'
        compound=bool(re.search(r'\s(?:&|and|/|vs\.?)\s',r['heading'],re.I))
        add('section-leads.json',i,start,r['heading'],'Game feature / article (TOC lead)',candidates,selected,'section_inferred_review',
            {'collection':'sections','identity_method':opt['method'],'identity_scope':'partial_or_contextual' if contextual or compound else 'exact_heading_or_alias',
             'title_mention_digital_pages':local,'issue_platform_scope':issue_scope,'issue_platform_evidence':scope_evidence,
             'contents_observations':r.get('contents_observations',[]),'printed_start':r.get('printed_start'),
             'digital_start_mapping':r.get('digital_start'),'digital_end_upper_bound':r.get('digital_end_upper_bound'),
             'possible_digital_pages':r.get('possible_digital_pages',[]),'no_readable_text_pages':r.get('no_readable_text_pages',[]),
             'range_status':'unverified_navigation_upper_bound'},'unverified_section_lead')
        nav['related_review_game_ids']=[selected['id']]

    # Use the same real contents entries displayed in Sections, not the older
    # experimental section parser. A unique exact/explicit alias + printed
    # platform + mapped article destination is strong feature evidence.
    exact=defaultdict(list); aliases={}; subtitle_aliases=defaultdict(dict); mention_trie={}
    if catalog_path is not None and contents:
        catalog=catalog_rows(read(Path(catalog_path)))
        for row in catalog: exact[' '.join(tokens(row['title']))].append(game_info(row))
        # Scope aliases to the printed platform: an arcade exact title must not
        # suppress a legitimate subtitle abbreviation for a console release.
        by_platform=defaultdict(list); alias_deadline=time.monotonic()+15
        for row in catalog: by_platform[platform_key(row['platform'])].append(row)
        for rows in by_platform.values():
            for alias,values in build_aliases(rows,alias_deadline).items():aliases.setdefault(alias,[]).extend(values)
        for row in catalog:
            variants=[row['title']]
            for field in ('alternateTitles','alternateNames','aliases','alternativeTitles'):
                vals=row.get(field,[]);vals=[vals] if isinstance(vals,str) else vals
                if isinstance(vals,list):
                    variants.extend(v if isinstance(v,str) else (v.get('title') or v.get('name') or '') for v in vals if isinstance(v,(str,dict)))
            for variant in variants:
                roots=[variant];parts=re.split(r':|\s[-–—]\s',variant,maxsplit=1)
                if len(parts)==2:roots.append(parts[0])
                for root in roots:
                    for alias_key in subtitle_root_keys(root):
                        if len(alias_key.replace(' ',''))>=4:subtitle_aliases[(alias_key,platform_key(row['platform']))][str(row['id'])]=game_info(row)
        try:mention_trie=build_contents_mention_trie(catalog,time.monotonic()+15)
        except TimeoutError:mention_trie={}
    row_recovery=optional('toc-row-recovery.json') or {}
    toc_repair_rows(contents,page_map,contexts,exact,base.get('issue_year'),issue_scope or metadata_platform,row_recovery,time.monotonic()+4)
    mapping_deadline=time.monotonic()+5
    for r in contents:
        try:locate_mixed_contents_article(r,list(page_map.values()),contexts,mention_trie,base.get('issue_year'),r.get('section_platform_hint') or issue_scope,mapping_deadline)
        except TimeoutError:break
    for i,r in enumerate(contents):
        r['game_mentions']=[]; r['related_review_game_ids']=[]
        if r.get('unnumbered_summary'):continue
        if r.get('region_structure') and r.get('coverage_role') in ('department','editorial','reference'):continue
        if r.get('numbered_structure') and (r.get('section_role')!='article' or re.fullmatch(r'(?i)(?:reviews?|previews?|features?)\s+(?:intro|introduction|index)',r['heading'])):continue
        start=r.get('digital_start',{}).get('digital')
        page_platform=None;page_platform_evidence=[]
        if start and not r.get('section_platform_hint') and page_map.get(start):
            page_platform,page_platform_evidence=page_platform_hint(page_map[start])
        lookup_heading=r.get('game_title_hint') or r['heading']
        editorial_platform=None; editorial_platform_evidence=[]
        if r.get('region_structure') and not (r.get('section_platform_hint') or page_platform or issue_scope or metadata_platform):
            editorial_platform,editorial_platform_evidence=opening_editorial_title_platform(lookup_heading,page_map.values(),{q['contents_digital_page'] for q in contents})
        inherited_platform=r.get('section_platform_hint') or page_platform or issue_scope or metadata_platform or editorial_platform
        # Repair only very constrained OCR variants with independent article text.
        # Never shorten an unknown sequel or replace a garbled title wholesale.
        if r.get('numbered_structure') and r.get('source')!='independent_layout_ocr' and start and inherited_platform:
            local=' '.join(tokens(' '.join(page_map[n].get('text','') for n in (start,start+1) if n in page_map and contexts.get(n,{}).get('kind')!='advertisement')))
            title_lookup_key=' '.join(tokens(lookup_heading)); variants=set()
            if ' and ' in title_lookup_key:variants.add(title_lookup_key.replace(' and ',' '))
            if len(title_lookup_key.split())>=2 and title_lookup_key.endswith('s') and len(title_lookup_key.split()[-1])>=5:variants.add(title_lookup_key[:-1])
            if r.get('heading_unverified'):
                prefix=re.match(r'^(.{4,70}?):\s',lookup_heading)
                variants={' '.join(tokens(prefix[1]))} if prefix else set()
            repaired={}
            for variant in variants:
                # Conjunction variant can be corroborated by the printed wording
                # or the normalized catalog title. Plural repair requires exact body wording.
                if not (re.search(r'(?<!\w)'+re.escape(variant)+r'(?!\w)',local) or (' and ' in title_lookup_key and variant==title_lookup_key.replace(' and ',' ') and re.search(r'(?<!\w)'+re.escape(title_lookup_key)+r'(?!\w)',local))):continue
                for g in exact.get(variant,[]):
                    if platform_key(g['platform'])==platform_key(inherited_platform) and eligible(dict(g,chronology=chronology(g,base.get('issue_year')))):repaired[g['id']]=g
            # Preserve a valid original exact identity rather than 'correcting' it.
            original=any(platform_key(g['platform'])==platform_key(inherited_platform) for g in exact.get(title_lookup_key,[]))
            if not original and len(repaired)==1:
                g=next(iter(repaired.values()));r['original_heading_ocr']=r['heading'];r['heading']=g['title'];r['heading_unverified']=False;r['title_recovery']='catalog_variant_corroborated_on_article';lookup_heading=g['title']
        if r.get('numbered_structure') and r.get('heading_unverified'):continue
        title,platform,candidates=contents_game_candidates(lookup_heading,exact,aliases,subtitle_aliases,base.get('issue_year'),inherited_platform)
        if not platform:
            if r.get('section_role')!='article' or r.get('coverage_role') in ('coverdisk','editorial','department'):continue
            title=r['heading']; keys=contents_title_keys(title); raw_candidates={}
            for title_lookup_key in keys:
                raw_candidates.update({str(g['id']):g for g in exact.get(title_lookup_key,[])})
            if not raw_candidates:
                for title_lookup_key in keys:
                    raw_candidates.update({str(g['id']):dict(g,match_method='catalog_alias') for g,kind in aliases.get(title_lookup_key,[])})
            if not raw_candidates:
                for title_lookup_key in keys | set().union(*(subtitle_root_keys(k) for k in keys)):
                    for (alias_key,pk),values in subtitle_aliases.items():
                        if alias_key==title_lookup_key:
                            for g in values.values():raw_candidates[str(g['id'])]=dict(g,article_subtitle_candidate=True,match_method='subtitle_root_abbreviation')
            candidates=[dict(g,chronology=chronology(g,base.get('issue_year'))) for g in raw_candidates.values()]
            if not candidates and not (r.get('parent_heading') and r.get('coverage_role') in ('Strategy guide','Walkthrough','Game review','Game preview','Game feature / article')):continue
        start=r['digital_start'].get('digital'); viable=[c for c in candidates if eligible(c)]
        r['catalog_candidates']=viable
        if not start and candidates:
            r['match_needs_review']=True
            r['match_review_reason']='Printed destination not mapped; identity retained for review'
        if not start or start==r['contents_digital_page'] or not page_map.get(start) or contexts.get(start,{}).get('kind')=='advertisement':
            if not start and viable and r.get('section_role')=='article':
                add('printed-contents.json',i,r['contents_digital_page'],title,'Contents reference',candidates,None,'unresolved',
                    {'collection':'printed_contents_heading','printed_start':r['printed_start'],'digital_start_mapping':r['digital_start'],'contents_digital_page':r['contents_digital_page'],'context_compatible_catalog_ids':[c['id'] for c in viable],'quote':r['heading'],'article_platform_hint':platform,'article_platform_evidence':editorial_platform_evidence},'unverified_contents_pagination')
            continue
        corroborated=[c for c in viable if c['id'] in games and any(e['digital_page']==start and substantive_kind(e['content_kind']) for e in games[c['id']]['evidence'])]
        subtitle_candidate=any(c.get('article_subtitle_candidate') for c in viable)
        explicit_match=re.fullmatch(r'.+?\s*\(([^()]+)\)\s*',r['heading'])
        explicit_platform=PLATFORM_HEADINGS.get(' '.join(tokens(explicit_match[1]))) if explicit_match else None
        scope_conflict=bool((explicit_platform and r.get('section_platform_hint') and platform_key(explicit_platform)!=platform_key(r['section_platform_hint'])) or (page_platform and r.get('section_platform_hint') and platform_key(page_platform)!=platform_key(r['section_platform_hint'])) or (explicit_platform and page_platform and platform_key(explicit_platform)!=platform_key(page_platform)))
        r['platform_scope_conflict']=scope_conflict
        r['platform_scope_source']='printed_heading' if explicit_platform else 'parent_section' if r.get('section_platform_hint') else 'article_page' if page_platform else 'issue_editorial' if issue_scope else 'library_metadata' if metadata_platform else 'opening_editorial' if editorial_platform else None
        chosen=choose_contents_game(viable,corroborated,platform,subtitle_candidate,scope_conflict)
        if (r.get('numbered_structure') or r.get('region_structure')) and subtitle_candidate:chosen=None
        r['related_review_game_ids']=[chosen['id']] if chosen else []
        if not chosen and candidates:
            r['match_needs_review']=True
            r['match_review_reason']='Multiple or conflicting catalog editions' if viable else 'Catalog edition excluded by date or platform evidence'
        r['article_platform_hint']=platform
        r['article_platform_evidence']=page_platform_evidence or editorial_platform_evidence
        r['game_mentions']=[]
        if not candidates and not contents_category(r['heading']) and r.get('section_role')=='article':
            # A named strategy/feature heading is editorial evidence even if the
            # catalog has no compatible edition. Preserve excluded identities
            # for diagnostics; never select a different platform to fill a gap.
            if r.get('parent_heading') or r.get('coverage_role') in ('Strategy guide','Walkthrough'):
                raw_candidates={}
                for k in contents_title_keys(title):
                    for g in exact.get(k,[]):raw_candidates[str(g['id'])]=g
                    for g,_ in aliases.get(k,[]):raw_candidates[str(g['id'])]=g
                candidates=[dict(g,chronology=chronology(g,base.get('issue_year'))) for g in raw_candidates.values()]
                r['catalog_candidates']=candidates
                r['match_needs_review']=True
                r['match_review_reason']='No compatible catalog edition' if candidates else 'No catalog title found'
        if not candidates and not r.get('match_needs_review'):continue
        strong_platform_scope=r.get('platform_scope_source') in ('printed_heading','parent_section')
        add('printed-contents.json',i,start,title,r.get('coverage_role') if r.get('coverage_role') in ('Game review','Game preview','Strategy guide','Walkthrough','Game feature / article') else 'Game feature / article (TOC lead)',candidates,chosen,
            'section_inferred_review' if chosen and (subtitle_candidate or not strong_platform_scope) else 'platform_supported_review' if chosen and platform else 'section_inferred_review' if chosen else 'unresolved',
            {'collection':'printed_contents','identity_method':'platform_qualified_subtitle_root_candidate' if subtitle_candidate else 'explicit_contents_title_and_platform' if strong_platform_scope else 'library_metadata_platform_hint' if r.get('platform_scope_source')=='library_metadata' else 'opening_editorial_title_platform' if editorial_platform else 'article_page_platform_context' if platform else 'unique_unqualified_catalog_title' if chosen else 'contents_title_platform_unverified',
             'article_platform_hint':platform,'article_platform_evidence':page_platform_evidence or editorial_platform_evidence,'platform_conflict':scope_conflict,
             'context_compatible_catalog_ids':[c['id'] for c in viable],
             'contents_observations':[r['locator_evidence']], 'title_recovery':r.get('title_recovery'),'row_recovery_evidence':r.get('row_recovery_evidence'),'contents_digital_page':r['contents_digital_page'],
             'printed_start':r['printed_start'],'digital_start_mapping':r['digital_start'],
             'quotes':[{'quote':r['heading'],'source':'contents heading'}]},'unverified_section_lead')
    mention_index=0;seen_toc_mentions=set();mention_deadline=time.monotonic()+15
    if mention_trie:
        for r in contents:
            if time.monotonic()>=mention_deadline:break
            if r.get('numbered_structure'):continue  # exact full-title path owns these rows
            if r.get('unnumbered_summary'):
                try: matches=digest_article_matches(r,list(page_map.values()),contexts,mention_trie,base.get('issue_year'),mention_deadline)
                except TimeoutError:break
                if matches:
                    r['digital_start']={'digital':min(m['digital_page'] for m in matches),'method':'first_corroborated_editorial_article','support':[{'digital':m['digital_page'],'title':m['title']} for m in matches]}
                for m in matches:
                    hit=m['hit']; n=m['digital_page']; hint=m['platform'] or issue_scope
                    candidates=[dict(g,chronology=chronology(g,base.get('issue_year'))) for g in hit['games']]
                    viable=[g for g in candidates if eligible(g) and (not hint or platform_key(g['platform'])==platform_key(hint))]
                    selected=viable[0] if len(viable)==1 else None
                    evidence={'collection':'editorial_digest_article','article_heading':r['heading'],'contents_digital_page':r['contents_digital_page'],'printed_start':None,'article_platform_hint':hint,'context_compatible_catalog_ids':[g['id'] for g in viable],'identity_method':'exact_digest_title_and_editorial_heading','quotes':[{'quote':hit['printed_title'],'source':'contents synopsis'},{'quote':m['title'],'source':'article heading'},{'quote':m['platform_quote'],'source':'nearby article labels'}]}
                    add('printed-contents-mentions.json',mention_index,n,hit['printed_title'],r['coverage_role'],candidates,selected,'section_inferred_review' if selected else 'unresolved',evidence,'unverified_contents_article_mention')
                    r['game_mentions'].append({'title':hit['printed_title'],'game_id':selected['id'] if selected else None,'candidates':[{'id':g['id'],'title':g['title'],'platform':g['platform']} for g in viable],'digital_page':n})
                    if selected and selected['id'] not in r['related_review_game_ids']:r['related_review_game_ids'].append(selected['id'])
                    mention_index+=1
                matched_keys={m['hit']['key'] for m in matches}
                # Keep literal, title-cased multiword leads visible when a damaged
                # article heading prevents independent verification. Never promote
                # an uncorroborated synopsis match into the magazine metadata.
                try: remaining=list(find_matches(r.get('description_text',''),mention_trie,mention_deadline)) if r['coverage_role'] in ('Game review','Strategy guide','Game preview') else []
                except TimeoutError:remaining=[]
                for hit in remaining:
                    words=hit['printed_title'].split()
                    if hit['key'] in matched_keys or len(words)<2 or not words[0][:1].isupper() or not words[-1][:1].isupper():continue
                    matched_keys.add(hit['key'])
                    candidates=[dict(g,chronology=chronology(g,base.get('issue_year'))) for g in hit['games']]
                    viable=[g for g in candidates if eligible(g) and (not issue_scope or platform_key(g['platform'])==platform_key(issue_scope))]
                    if not viable:continue
                    add('printed-contents-mentions.json',mention_index,r['contents_digital_page'],hit['printed_title'],'Contents reference',candidates,None,'unresolved',{'collection':'editorial_digest_article','article_heading':r['heading'],'contents_digital_page':r['contents_digital_page'],'printed_start':None,'context_compatible_catalog_ids':[g['id'] for g in viable],'quotes':[{'quote':hit['printed_title'],'source':'contents synopsis'}]},'unverified_contents_pagination')
                    r['game_mentions'].append({'title':hit['printed_title'],'game_id':None,'candidates':[{'id':g['id'],'title':g['title'],'platform':g['platform']} for g in viable],'digital_page':None})
                    mention_index+=1
                continue
            start=r.get('digital_start',{}).get('digital');description=r.get('description_text','')
            source_text=' '.join(x for x in (r.get('heading',''),description) if x)
            if (start and contexts.get(start,{}).get('kind')=='advertisement') or not source_text or r.get('section_role') in ('category','reference') or r.get('coverage_role') in ('department','editorial','coverdisk','reference'):continue
            hint=None if r.get('platform_scope_conflict') else (r.get('section_platform_hint') or r.get('article_platform_hint') or issue_scope)
            kind=r.get('coverage_role') if r.get('coverage_role') in ('Game review','Game preview','Strategy guide','Walkthrough','Game feature / article') else 'Game feature / article'
            try:hits=list(find_matches(source_text,mention_trie,mention_deadline))
            except TimeoutError:break
            for hit in hits:
                if r.get('region_structure') and len(hit['printed_title'].split())==1 and not hit['printed_title'][:1].isupper():continue
                ids=tuple(sorted(str(g['id']) for g in hit['games']));marker=(ids,start,r['contents_digital_page'] if not start else None,r['printed_start'] if not start else None)
                if marker in seen_toc_mentions or region_key(hit['printed_title'])==region_key(r['heading']):continue
                seen_toc_mentions.add(marker)
                all_candidates=[dict(g,chronology=chronology(g,base.get('issue_year'))) for g in hit['games']]
                viable=[g for g in all_candidates if eligible(g) and (not hint or platform_key(g['platform'])==platform_key(hint))]
                if not viable:continue
                selected=viable[0] if len(viable)==1 else None
                evidence={'collection':'printed_contents_description','article_heading':r['heading'],'parent_heading':r.get('parent_heading'),
                    'description_ocr':description,'article_text':source_text,'catalog_mention':hit['printed_title'],'quote':hit['quote'],'contents_digital_page':r['contents_digital_page'],
                    'printed_start':r['printed_start'],'digital_start_mapping':r['digital_start'],'article_platform_hint':hint,
                    'context_compatible_catalog_ids':[g['id'] for g in viable],'identity_method':'catalog_title_in_toc_heading_or_description',
                    'layout_strategy':r.get('layout_strategy'),'source_ocr_truncated':False}
                destination=start
                local=region_mention_destination(r,contents,page_map,contexts,hit,viable,mention_deadline)
                if local:
                    selected,destination,local_evidence=local
                    evidence.update(article_platform_hint=selected['platform'],article_platform_evidence=local_evidence,context_compatible_catalog_ids=[selected['id']],identity_method='toc_description_and_local_title_platform')
                if not start: selected=None
                # A character returning in another adventure is not evidence for the base game.
                if r.get('region_structure') and not local and re.search(r'(?i)\b'+re.escape(hit['printed_title'])+r'\s+is back in (?:his|her|its|their) (?:second|third|new|next)\b',source_text):
                    selected=None; evidence['identity_method']='possible_character_or_sequel_reference'
                add('printed-contents-mentions.json',mention_index,destination or r['contents_digital_page'],hit['printed_title'],kind if destination else 'Contents reference',all_candidates,selected,
                    'section_inferred_review' if selected else 'unresolved',evidence,'unverified_contents_article_mention' if start else 'unverified_contents_pagination')
                r['game_mentions'].append({'title':hit['printed_title'],'game_id':selected['id'] if selected else None,
                    'candidates':[{'id':g['id'],'title':g['title'],'platform':g['platform']} for g in viable],'digital_page':destination})
                if selected and selected['id'] not in r['related_review_game_ids']:r['related_review_game_ids'].append(selected['id'])
                mention_index+=1
    for i,n,title,candidates,chosen,evidence in department_tip_leads(contents,page_map,contexts,exact,aliases,base.get('issue_year'),issue_scope or metadata_platform):
        add('printed-contents.json',i,n,title,'Tips & Tricks',candidates,chosen,'section_inferred_review',evidence,'unverified_section_lead')
        related=contents[i]['related_review_game_ids']
        if chosen['id'] not in related:related.append(chosen['id'])
    save(out/'printed-contents.json',{'source_fingerprint':fp,'records':contents})

    for i,r in enumerate(regions):
        selected=r['selected']
        if selected:
            # Replace only the same full title/page unresolved observation; preserve all original reports.
            unresolved[:]=[e for e in unresolved if not (e['digital_page']==r['digital_page'] and any(c['id']==selected['id'] for c in e['catalog_candidates']) and region_key(e['printed_title'] or '') in (region_key(r['printed_title']),region_key(selected['title'])))]
        add('region-leads.json',i,r['digital_page'],r['printed_title'],r['content_kind'],r['catalog_candidates'],selected,'section_inferred_review' if selected else 'unresolved',r['evidence'],'unverified_region_lead')
    for i,r,title,kind,candidates,viable,evidence in deferred:
        if inferred_platform and not evidence.get('platform_conflict') and (not evidence.get('issue_platform_scope') or platform_key(evidence['issue_platform_scope'])==platform_key(inferred_platform)) and viable:
            filtered=[c for c in viable if platform_key(c['platform'])==platform_key(inferred_platform)]
            viable=filtered; evidence['context_compatible_catalog_ids']=[c['id'] for c in viable]; evidence['issue_platform_scope']=inferred_platform; evidence['issue_platform_evidence']=inferred_scope
        selected=viable[0] if len(viable)==1 and viable[0]['id'] in games else None
        add('review-queue.json',i,r['page'],title,kind,candidates,selected,'section_inferred_review' if selected else 'unresolved',evidence,r['status'])
    # Reconcile a recovered review/preview block with exact, display-sized
    # game headings on its independently mapped destination. Do not sweep
    # arbitrary mentions or adjacent pages into the section.
    for i,r in enumerate(contents):
        start=r.get('digital_start',{}).get('digital'); role=r.get('coverage_role')
        if not (r.get('mixed_row_recovery') and r.get('section_role')=='article' and contents_category(r['heading']) and role in ('Game review','Game preview') and start and not r.get('platform_scope_conflict')):continue
        if sum(q.get('digital_start',{}).get('digital')==start and q.get('section_role')=='article' for q in contents)!=1:continue
        p=page_map.get(start); hint=r.get('section_platform_hint') or r.get('article_platform_hint') or issue_scope
        if not p or not hint or contexts.get(start,{}).get('kind') in ('advertisement','contents','cover','directory','checklist','scoreboard'):continue
        size=p.get('layout_size') or [0,0];height=size[1]
        if not height:continue
        related=r['related_review_game_ids']
        if len(related)<2:continue
        for row in p.get('layout_lines',[]):
            if not coords(row) or row[4]<height*.014 or row[2]>height*.9 or len(tokens(row[0]))>8:continue
            heading_text=row[0]; title,platform,candidates=contents_game_candidates(heading_text,exact,aliases,subtitle_aliases,base.get('issue_year'),hint)
            viable=[c for c in candidates if eligible(c) and not c.get('article_subtitle_candidate')]
            if len({c['id'] for c in viable})!=1:continue
            chosen=viable[0];gid=chosen['id']
            if gid in related:continue
            # Exact catalog display headings are review evidence, not approval.
            if not (contents_title_keys(heading_text) & contents_title_keys(title)):continue
            add('printed-contents.json',i,start,title,role,candidates,chosen,'section_inferred_review',
                {'collection':'printed_contents_article_reconciliation','article_heading':r['heading'],'article_platform_hint':hint,'context_compatible_catalog_ids':[gid],
                 'contents_digital_page':r['contents_digital_page'],'digital_start_mapping':r['digital_start'],'identity_method':'exact_destination_article_heading',
                 'quotes':[{'quote':heading_text,'source':'layout_lines'}]},'unverified_section_lead')
            related.append(gid)
    for i,n,title,candidates,chosen,evidence in department_tip_leads(contents,page_map,contexts,exact,aliases,base.get('issue_year'),issue_scope or metadata_platform):
        add('printed-contents.json',i,n,title,'Tips & Tricks',candidates,chosen,'section_inferred_review',evidence,'unverified_section_lead')
        related=contents[i]['related_review_game_ids']
        if chosen['id'] not in related:related.append(chosen['id'])
    save(out/'printed-contents.json',{'source_fingerprint':fp,'records':contents})
    # Attach weak secondary heading evidence only to an already independently
    # matched identity, with a unique compatible ID and no conflicting title/platform.
    # This does not make the secondary page substantive or create a new relationship.
    for item in list(unresolved):
        ev=item['evidence']; cs=item['viable_catalog_candidates']; ids={c['id'] for c in cs}
        if item['content_kind']!='Game heading reference' or len(ids)!=1 or ev.get('platform_conflict') or ev.get('fragmented_heading'): continue
        gid=next(iter(ids))
        if gid not in games or not ev.get('heading_evidence'): continue
        if not any(title_line_match(region_key(item['printed_title'] or ''),h[0]) for h in ev['heading_evidence']) and ev.get('review_tier') not in ('priority_review','review'): continue
        item['confidence']='unresolved'; item['resolution_reason']='Secondary title heading; coverage needs review'
        games[gid]['evidence'].append(item); unresolved.remove(item)
    # Consolidate duplicate unresolved observations only when the full printed
    # title, platform-compatible identity and already matched page agree.
    # Retain the weaker record and its uncertainty as secondary evidence.
    for item in list(unresolved):
        ev=item['evidence']; key=region_key(item.get('printed_title') or '')
        if not key or ev.get('platform_conflict') or ev.get('fragmented_heading') or ev.get('article_platform_hint') and metadata_platform and platform_key(ev['article_platform_hint'])!=platform_key(metadata_platform):continue
        hint=ev.get('article_platform_hint') or issue_scope or metadata_platform
        candidates=[c for c in item['viable_catalog_candidates'] if region_key(c['title'])==key and (not hint or platform_key(c['platform'])==platform_key(hint))]
        if len({c['id'] for c in candidates})!=1:continue
        gid=candidates[0]['id']
        if gid not in games:continue
        g=games[gid]
        same_page=any(e['digital_page']==item['digital_page'] for e in g['evidence'])
        same_toc=any(gid in r.get('related_review_game_ids',[]) and r['contents_digital_page']==item['digital_page'] and region_key(r['heading'])==key for r in contents)
        if not (same_page or same_toc):continue
        # No new substantive coverage or approval is created by consolidation.
        if substantive_kind(item['content_kind']):continue
        item['resolution_reason']='Secondary observation of an independently matched title';g['evidence'].append(item);unresolved.remove(item)
    # Only exact matching ID and page can cross-reference existing weaker mentions; never merge on title alone.
    by_game_page={(gid,e['digital_page']) for gid,g in games.items() for e in g['evidence']}
    for r in unresolved:
        r['related_review_game_ids']=sorted({c['id'] for c in r['catalog_candidates'] if (c.get('id'),r['digital_page']) in by_game_page})
    for g in games.values():
        g['digital_pages']=sorted({e['digital_page'] for e in g['evidence']})
        def priority(e):
            k=e['content_kind'].casefold()
            if e.get('source_ref',{}).get('file')=='printed-contents.json': return -1
            if 'review' in k: return 0
            if any(term in k for term in ('game feature','cheat','guide','tips','password','walkthrough','gameplay coverage','map','boss','level')): return 1
            if any(term in k for term in ('profile','preview','retrospective','interview','spotlight','reader q&a')): return 2
            if 'cover' in k or 'checklist' in k or 'directory reference' in k or 'contents reference' in k or 'high-score' in k: return 4
            if 'gameplay information' in k: return 1
            return 3
        g['primary_digital_page']=min(g['evidence'],key=lambda e:(0 if substantive_kind(e['content_kind']) else 1 if e['content_kind']=='Game heading reference' else 2,priority(e),e['digital_page']))['digital_page']
        g['coverage_pages']=sorted({e['digital_page'] for e in g['evidence'] if substantive_kind(e['content_kind'])})
        g['coverage_review_pages']=sorted({e['digital_page'] for e in g['evidence'] if e['content_kind']=='Game heading reference'}-set(g['coverage_pages']))
        g['reference_pages']=sorted(set(g['digital_pages'])-set(g['coverage_pages'])-set(g['coverage_review_pages']))
        g['content_kinds']=sorted({e['content_kind'] for e in g['evidence']})
        g['confidence']='platform_supported_review' if any(e['confidence']=='platform_supported_review' for e in g['evidence']) else 'section_inferred_review' if any(e['confidence']=='section_inferred_review' and substantive_kind(e['content_kind']) for e in g['evidence']) else 'probable_review'
    ordered=sorted(games.values(),key=lambda g:(g['confidence']!='platform_supported_review',g['title'].casefold(),g['platform'],g['game_id']))
    report={'revision':'unified-magazine-review-v1','document_key':report_document_key,'source_fingerprint':fp,'label':base['label'],
            'source':raw.get('source'),'issue_year':base.get('issue_year'),'total_pages':total,
            'issue_platform_scope':issue_scope,'issue_platform_evidence':scope_evidence,'publication_platform_hint':metadata_platform,
            'complete_index_discovery':base.get('complete_discovery',False),'complete_planned_discovery':base.get('complete_planned_discovery',False) and base.get('refinement_complete',False),'validated_index_pages':base.get('validated_index_pages',0),'reading_plan':base.get('reading_plan',{}),'searched_pages':base.get('scanned_pages',[]),'front_matter':{k:v for k,v in (front or {}).items() if k!='records'},'visual_status':raw.get('status','not_requested'),
            'visual_resolution_status':raw.get('resolution_status','not_requested'),'games':ordered,'unresolved_evidence':unresolved,'navigation_leads':navigation,
            'printed_contents':contents,'structural_contents':structural_contents,
            'layout_discovery':{k:v for k,v in layout_discovery.items() if k not in ('records','observations')},
            'toc_recovery':{k:v for k,v in toc_recovery.items() if k!='pages'},
            'visual_toc':{k:v for k,v in visual_toc.items() if k not in ('pages','observations')},
            'toc_row_recovery':row_recovery,
            'suppressed_evidence':suppressed,'overview_discovery':overview_discovery(ordered,unresolved,issue_scope or inferred_platform,contents),
            'article_vision':{k:v for k,v in article_vision.items() if k not in ('records','attempts')},'engine_revision':REV,'inferred_platform_scope':inferred_platform,'inferred_platform_evidence':inferred_scope,'page_contexts':[{ 'digital_page':n,**c} for n,c in sorted(contexts.items()) if c['kind']!='unclassified'],
            'summary':{'region_review_observations':len(regions),'suppressed_evidence':len(suppressed),'distinct_game_review_rows':len(ordered),'platform_supported_review':sum(g['confidence']=='platform_supported_review' for g in ordered),
                       'section_inferred_review':sum(g['confidence']=='section_inferred_review' for g in ordered),'probable_review':sum(g['confidence']=='probable_review' for g in ordered),'unresolved_evidence':len(unresolved),
                       'indexed_review_observations':len(indexed.get('records',[])),'visual_records':len(visual.get('records',[])),
                       'original_profile_blocks_reused':len(consumed),'navigation_leads':len(navigation),
                       'section_article_review_entries':sum(any(e['source_ref']['file']=='section-leads.json' for e in g['evidence']) for g in ordered)},
            'note':'Read-only review contract. No confirmed relationships or verified content coverage. Game IDs are grouped only when a report supplies a unique platform-supported, tentative section, or substantive full-title candidate. Older contextual article leads require in-section title evidence and explicit issue platform scope; explicit contents title/platform leads use mapped starts. TOC boundaries are unverified upper bounds, not confirmed article lengths. Original evidence remains in the source reports. Record indices are zero-based.'}
    save(out/'magazine-review.json',report)
    print('Magazine review:',json.dumps(report['summary']),flush=True)
    return report


def independent_layout_recovery(a,out,baseline):
    import layout_discovery as ld
    import subprocess
    pages=read(out/'magazine-evidence.json')['source_pages']; by={p['page']:p for p in pages}
    candidates=[n for n in dict.fromkeys([*getattr(a,'quality_recovery_pages',[]),*ld.candidate_pages(pages)]) if n in by and not strong_promotion(by[n])][:4]
    report=dict(source_fingerprint=baseline['source_fingerprint'],engine='Independent locator-column OCR',status='not_needed',candidates=candidates,attempts=[],observations=[],records=[])
    dest=out/'layout-discovery.json'
    def finish(status):
        report['status']=status;save(dest,report);return status=='recovered'
    stop=min(a.deadline-25,time.monotonic()+40)
    if stop-time.monotonic()<5:return finish('insufficient_budget')
    try:
        get,close=source_reader(a.source,baseline['total_pages'])
        try:
            with tempfile.TemporaryDirectory(prefix='gv-layout-') as tmp:
                for n in candidates:
                    if stop-time.monotonic()<2:break
                    try:
                        im,_=get(n); target=by[n].get('layout_size') or []
                        if len(target)<2 or min(target[:2])<=0 or abs((im.width/im.height)/(target[0]/target[1])-1)>.06:raise ValueError('Source/index geometry mismatch')
                        regions=ld.discover_page(im,n,target[:2],baseline['total_pages'],tmp,stop)
                        report['observations'].append(dict(page=n,regions=regions));report['attempts'].append(dict(page=n,status='read',regions=len(regions),rows=sum(len(r['rows']) for r in regions)))
                        rows=ld.corroborate(ld.validated_columns(report['observations']),pages,baseline['total_pages'])
                        if rows:
                            report['records']=rows;return finish('recovered')
                    except (OSError,ValueError,TimeoutError,subprocess.SubprocessError) as exc:report['attempts'].append(dict(page=n,status='error',error=str(exc)[:200]))
                    save(dest,report)
                    print(f"{len(report['attempts'])}/{len(candidates)} page {n}: independent layout discovery",flush=True)
        finally:close()
    except (ImportError,OSError,ValueError,subprocess.SubprocessError) as exc:
        report['error']=str(exc)[:200];return finish('runtime_error')
    return finish('budget_reached' if time.monotonic()>=stop-2 else 'not_recovered')


def automatic_contents_recovery(a,out,key,catalog,baseline):
    """Always run inexpensive source OCR when possible; Florence stays optional."""
    fp=baseline['source_fingerprint']
    def status(name,engine,reason):
        save(out/name,{'source_fingerprint':fp,'engine':engine,'status':reason,'attempts':[]})
    available=bool(a.source and not a.reuse_report and baseline.get('complete_index_discovery'))
    reason='reused_report' if a.reuse_report else 'source_unavailable' if not a.source else 'incomplete_index'
    if not available:
        status('layout-discovery.json','Independent locator-column OCR',reason)
        status('toc-recovery.json','Tesseract PSM 11',reason)
        status('toc-row-recovery.json','Tesseract PSM 7 row crop',reason)
        status('visual-toc.json','Florence-2 regional OCR','not_requested' if not a.visual else reason)
    else:
        if not baseline.get('printed_contents'):
            if independent_layout_recovery(a,out,baseline):
                baseline=unified_review(out,key,catalog)
        else:status('layout-discovery.json','Independent locator-column OCR','not_needed')
        if not baseline.get('printed_contents'):
            if targeted_toc_recovery(a,out,baseline):
                baseline=unified_review(out,key,catalog)
        else:status('toc-recovery.json','Tesseract PSM 11','not_needed')
        if a.visual and not baseline.get('printed_contents'):
            if targeted_visual_toc(a,out,baseline):
                baseline=unified_review(out,key,catalog)
        else:status('visual-toc.json','Florence-2 regional OCR','not_needed' if a.visual else 'not_requested')
        if baseline.get('printed_contents'):
            rows=targeted_toc_rows(a,out,baseline)
            if any(r.get('status')=='read' for r in rows.get('attempts',[])):
                baseline=unified_review(out,key,catalog)
        else:status('toc-row-recovery.json','Tesseract PSM 7 row crop','no_validated_toc')
    # Always publish the reason for a skipped/failed pass, even if no OCR changed.
    for field,name in [('layout_discovery','layout-discovery.json'),('toc_recovery','toc-recovery.json'),('visual_toc','visual-toc.json'),('toc_row_recovery','toc-row-recovery.json')]:
        report=read(out/name)
        baseline[field]={k:v for k,v in report.items() if k not in ('pages','records','observations')}
    save(out/'magazine-review.json',baseline)
    return baseline


def merge_editorial_region_vision(original,fresh):
    """Never replace a printed folio or verified heading with a conflicting reading.
    Only extend exact block descriptions or add nonconflicting observed rows.
    """
    from editorial_regions import STAFF
    result=list(original)
    for r in fresh:
        page=r['contents_digital_page']; folio=r.get('printed_start'); key=' '.join(tokens(r['heading']))
        same=[(i,q) for i,q in enumerate(result) if q['contents_digital_page']==page and ' '.join(tokens(q['heading']))==key]
        if same:
            i,q=same[0]
            if q.get('region_structure') and q.get('printed_start')==folio and len(r.get('description_text',''))>len(q.get('description_text','')) and not STAFF.search(r.get('description_text','')):
                result[i]={**q,'description_text':r['description_text'],'description_evidence':r.get('description_evidence',[]),'description_recovery_engine':'Florence-2 regional OCR'}
        elif r.get('region_structure') and folio is not None and not any(q['contents_digital_page']==page and q.get('printed_start')==folio for q in result):
            result.append(r)
    return sorted(result,key=lambda r:(r['contents_digital_page'],r['box'][1],r['box'][0]))


def front_matter_discovery(options,out,pages,fp,label,year):
    """Cover and opening-page discovery before loading the game catalog."""
    from types import SimpleNamespace
    from reading_plan import plan_reading
    total=len(pages)
    opening=set(range(1,min(total,10)+1))
    print('Front matter: Reading cover and opening contents pages',flush=True)
    legacy=printed_contents(pages,label,year,total,search_pages=opening)
    contents=editorial_region_contents(pages,label,year,total,legacy)
    method='editorial_regions' if any(r.get('region_structure') for r in contents) else 'opening_index' if contents else 'not_found'
    if not contents:
        contents=printed_contents(pages,label,year,total)
        if contents:method='expanded_index'
    from editorial_regions import quality_gate
    contents,initial_quality=quality_gate(contents,pages,total)
    quality_attempts=[]
    # Reserve at least 30 seconds for matching and final report publication.
    # The outer watchdog still owns the overall deadline.
    worker=SimpleNamespace(**vars(options));worker.deadline=min(options.deadline-30,time.monotonic()+(80 if options.visual else 60))
    baseline={'source_fingerprint':fp,'total_pages':total,'label':label,'issue_year':year,'printed_contents':contents,'complete_index_discovery':True}
    def status(name,engine,reason):
        save(out/name,dict(source_fingerprint=fp,engine=engine,status=reason,attempts=[]))
    for name,engine in [('layout-discovery.json','Independent locator-column OCR'),('toc-recovery.json','Tesseract PSM 11'),('visual-toc.json','Florence-2 regional OCR'),('toc-row-recovery.json','Tesseract PSM 7 row crop')]:
        status(name,engine,'source_unavailable' if not options.source else 'not_needed')
    if not options.visual:status('visual-toc.json','Florence-2 regional OCR','not_requested')
    short_direct=not contents and total<=10 and all(len(tokens(p.get('text','')))>=20 for p in pages) and not any(explicit_contents_heading(p) for p in pages)
    if short_direct:
        method='direct_short_publication'
        for name,engine in [('layout-discovery.json','Independent locator-column OCR'),('toc-recovery.json','Tesseract PSM 11'),('visual-toc.json','Florence-2 regional OCR'),('toc-row-recovery.json','Tesseract PSM 7 row crop')]:
            status(name,engine,'skipped_readable_short_publication')
    # Recover suspect pages before relying on their destinations. Keep clean
    # rows from other pages; a failed recovery cannot restore quarantined rows.
    unresolved_quality=set(initial_quality['weak_pages']+initial_quality['continuation_candidates'])
    def incorporate(fresh, engine):
        nonlocal contents, method
        clean, quality=quality_gate(fresh,pages,total)
        changed=False
        for n in sorted({r['contents_digital_page'] for r in clean}):
            incoming=[r for r in clean if r['contents_digital_page']==n]
            existing=[r for r in contents if r['contents_digital_page']==n]
            # Do not replace clean geometry merely because another parser
            # returned more rows. On a weak page retain existing clean rows,
            # and only add nonconflicting observations with direct locators.
            added=False
            if not existing:
                contents.extend(incoming);changed=True;added=True
            elif n in unresolved_quality:
                for r in incoming:
                    if r.get('printed_start') is None:continue
                    if any(q.get('printed_start')==r['printed_start'] or tokens(q['heading'])==tokens(r['heading']) for q in existing):continue
                    contents.append(r);existing.append(r);changed=True;added=True
            if added and n not in quality['weak_pages'] and any(r.get('printed_start') is not None for r in incoming):
                unresolved_quality.discard(n)
        quality_attempts.append(dict(engine=engine,quality=quality,changed=changed))
        if changed:method=engine
        baseline['printed_contents']=contents
    if options.source and not short_direct:
        worker.quality_recovery_pages=sorted(unresolved_quality)
        # Corrupted merged lines need new segmentation first, not more
        # interpretations of the same flattened text.
        if unresolved_quality:
            if targeted_toc_recovery(worker,out,baseline):
                incorporate(contents_with_recovery(pages,read(out/'toc-recovery.json')['pages'],label,year,total),'alternate_ocr')
        if not contents or unresolved_quality:
            worker.quality_recovery_pages=sorted(unresolved_quality)
            if independent_layout_recovery(worker,out,baseline):
                incorporate(read(out/'layout-discovery.json')['records'],'independent_layout')
        if not contents and not initial_quality['weak_pages'] and not initial_quality['continuation_candidates']:
            if targeted_toc_recovery(worker,out,baseline):
                incorporate(contents_with_recovery(pages,read(out/'toc-recovery.json')['pages'],label,year,total),'alternate_ocr')
        if options.visual and (not contents or unresolved_quality):
            worker.region_visual_candidates=sorted(unresolved_quality)
            if targeted_visual_toc(worker,out,baseline):
                incorporate(visual_contents(pages,read(out/'visual-toc.json')['pages'],label,year,total),'florence_regions')
        weak=sorted({r['contents_digital_page'] for r in contents if r.get('layout_method') in ('embedded_editorial_locator','wide_locator_baseline')})
        if weak and options.visual and method!='florence_regions' and not unresolved_quality and worker.deadline-time.monotonic()>35 and not quality_attempts:
            worker.region_visual_candidates=weak
            baseline['printed_contents']=contents
            if targeted_visual_toc(worker,out,baseline):
                fresh=visual_contents(pages,read(out/'visual-toc.json')['pages'],label,year,total)
                contents=merge_editorial_region_vision(contents,quality_gate(fresh,pages,total)[0])
        if contents:
            baseline['printed_contents']=contents
            targeted_toc_rows(worker,out,baseline)
        else:status('toc-row-recovery.json','Tesseract PSM 7 row crop','no_validated_toc')
    contents,final_quality=quality_gate(contents,pages,total)
    if not contents and not short_direct:method='quality_rejected' if initial_quality['rejected_records'] else 'not_found'
    unresolved_quality.update(final_quality['weak_pages']+final_quality['continuation_candidates'])
    contents.sort(key=lambda r:(r['contents_digital_page'],r['box'][1],r['box'][0]))
    for row in contents:
        if row.get('region_structure'):
            row['section_platform_hint']=contents_section_platform(row['heading'])
    plan=plan_reading(contents,total)
    if (unresolved_quality or initial_quality['rejected_records'] or initial_quality['continuation_candidates']) and plan['deferred_pages']:
        # Unresolved navigation cannot safely suppress unseen editorial pages.
        for interval in plan['ranges']:
            interval.update(strategy='deep_section',pages=list(range(interval['start'],interval['end_exclusive'])))
        plan.update(selected_pages=plan['selected_pages']+plan['deferred_pages'],deferred_pages=[],exhaustive_page_search=True,mode='quality_fallback')
    if short_direct:plan['mode']='direct_short_publication'
    cover=pages[0] if pages else {}
    save(out/'front-matter.json',dict(source_fingerprint=fp,status='partial_quality' if unresolved_quality else 'recognized' if contents else 'direct_reading' if short_direct else 'not_recovered',method=method,
        quality=dict(initial=initial_quality,attempts=quality_attempts,final=final_quality,unresolved_pages=sorted(unresolved_quality)),
        cover=dict(digital_page=1,source=cover.get('source'),has_text=bool(cover.get('text')),cached_visual_lines=len(cover.get('cached_vision_lines',[]))),
        opening_pages=sorted(opening),records=contents,contents_pages=plan['contents_pages']))
    save(out/'reading-plan.json',dict(source_fingerprint=fp,**plan))
    print(f"Reading plan: {len(plan['selected_pages'])}/{total} pages scheduled; {len(contents)} TOC records; {len(plan['deferred_pages'])} review continuation pages deferred",flush=True)
    return plan


def entry():
    started=time.monotonic()
    import subprocess, signal
    ap=argparse.ArgumentParser(add_help=False)
    ap.add_argument('--review-results',type=Path,help='Build unified review from existing reports only')
    ap.add_argument('--document-key',help='Optional exact document/fingerprint for review export')
    ap.add_argument('--visual',action='store_true')
    ap.add_argument('--source',type=Path)
    ap.add_argument('--reuse-report',type=Path)
    ap.add_argument('--retry-rails',action='store_true')
    ap.add_argument('--save-crops',action='store_true')
    ap.add_argument('--limit',type=int,default=165)
    ap.add_argument('--internal-run',action='store_true',help=argparse.SUPPRESS)
    ap.add_argument('--absolute-deadline',type=float,help=argparse.SUPPRESS)
    a,rest=ap.parse_known_args()
    if a.review_results and not a.internal_run:
        if rest or a.visual or a.source or a.reuse_report or a.retry_rails or a.save_crops: ap.error('--review-results is a standalone cached export')
        unified_review(a.review_results,a.document_key); return 0
    if '--help' in rest or '-h' in rest:
        print("Source OCR: --source /library/...cbz | Optional vision: --visual --source /library/...cbz | --visual --reuse-report /data/.../visual-profile-results.json [--retry-rails] [--limit 165] [--save-crops]")
        sys.argv=[sys.argv[0],*rest]; discovery_main(); return 0
    if not 1<=a.limit<=165: ap.error('--limit must be 1–165')
    if a.visual and not (a.source or a.reuse_report): ap.error('--visual requires --source or --reuse-report')
    if not a.visual and (a.reuse_report or a.retry_rails or a.save_crops): ap.error('Visual options require --visual')
    if a.source and '--list' in rest: ap.error('--source requires a magazine selection, not --list')
    if a.retry_rails and not a.reuse_report: ap.error('--retry-rails requires --reuse-report')
    if a.visual and '--list' in rest: ap.error('--visual requires a magazine selection, not --list')
    helper=argparse.ArgumentParser(add_help=False)
    helper.add_argument('--budget-seconds',type=int,default=120)
    helper.add_argument('--catalog',type=Path,default=DATA/'config/launchbox.integration.json')
    b,_=helper.parse_known_args(rest)
    if not 1<=b.budget_seconds<=360: ap.error('Budget must be 1–360 seconds')
    if not a.internal_run:
        deadline=started+b.budget_seconds
        proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:],'--internal-run','--absolute-deadline',str(deadline)],start_new_session=True)
        try:
            rc=proc.wait(timeout=max(.01,deadline-time.monotonic()-.25))
            print(f'Total processing: {time.monotonic()-started:.2f}s / {b.budget_seconds}s. No metadata changed.',flush=True)
            return rc
        except (subprocess.TimeoutExpired,KeyboardInterrupt) as exc:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            proc.wait()
            print('Stopped at time budget or cancellation. Completed atomic reports retained; interrupted stage may be incomplete. No metadata changed.',flush=True)
            return 2
    a.deadline=a.absolute_deadline
    # Discovery uses its original cooperative timer, bounded by the outer process watchdog.
    sys.argv=[sys.argv[0],*rest]
    out=discovery_main(a)
    if out is None: return 0
    if (out/'visual-comprehension.json').exists() and (out/'magazine-review.json').exists(): return 0
    key=a.document_key or next((rest[i+1] for i,v in enumerate(rest[:-1]) if v=='--select' and re.fullmatch(r'[0-9a-f]{64}/[0-9a-f]{64}',rest[i+1])),None)
    report=read(out/'content-candidates.json')
    profiles=read(out/'profile-leads.json')
    a.fingerprint=report['source_fingerprint']
    a.year=report.get('issue_year')
    a.results=out
    a.catalog=b.catalog
    a.cached_only=bool(a.reuse_report and not a.retry_rails)
    a.visual_deadline=a.deadline-5
    # Baseline layout recognition is independent of the optional vision model.
    baseline=unified_review(out,key,b.catalog)
    if not (out/'front-matter.json').exists():
        baseline=automatic_contents_recovery(a,out,key,b.catalog,baseline)
    if not a.visual:
        baseline['analysis_seconds']=round(time.monotonic()-started,2)
        save(out/'magazine-review.json',baseline)
        return 0
    if a.year is None:
        print('Profile visual stage skipped: issue year unknown.',flush=True)
    elif profiles.get('unresolved_profiles') and time.monotonic()<a.visual_deadline:
        rc=visual_pipeline(a,out)
        if rc: return rc  # preserve existing profile pass failure contract
    else:
        print('Profile visual stage skipped: no unresolved profile regions or insufficient budget.',flush=True)
    baseline=unified_review(out,key,b.catalog)
    if a.source and not a.reuse_report and a.year is not None and (baseline.get('complete_index_discovery') or baseline.get('complete_planned_discovery')):
        targeted_article_vision(a,out,baseline)
        article=read(out/'article-vision.json')
        if article.get('records'): baseline=unified_review(out,key,b.catalog)
        else:
            baseline['article_vision']={k:v for k,v in article.items() if k not in ('records','attempts')}
            save(out/'magazine-review.json',baseline)
    baseline['analysis_seconds']=round(time.monotonic()-started,2)
    save(out/'magazine-review.json',baseline)
    return 0

if __name__=='__main__':
    try: sys.exit(entry())
    except (OSError,ValueError,KeyError,TypeError,TimeoutError) as e:
        print(f'ERROR: {e}',file=sys.stderr); sys.exit(1)
