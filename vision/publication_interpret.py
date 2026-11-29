#!/usr/bin/env python3
"""Read-only publication metadata interpretation of saved v3 probe reports.
No OCR, model, network, archive filename matching, or GuideVault access.
Python 3.9+ standard library only. Input: UTF-8 or PowerShell UTF-16 reports.
"""
import argparse
import calendar
import collections
import difflib
import json
import re
import unicodedata
from pathlib import Path

MONTHS = {name.lower(): name for name in list(calendar.month_name)[1:]}
MONTHS.update({name.lower(): calendar.month_name[i] for i, name in enumerate(calendar.month_abbr) if i})
MONTHS.update({'sept':'September', **{s.lower():s for s in ('Spring','Summer','Fall','Autumn','Winter')}})
M = r'(?:'+'|'.join(sorted(MONTHS, key=len, reverse=True))+r')\.?'
DATE = re.compile(r'(?<!\w)('+M+r')(?:\s*[/–-]\s*('+M+r'))?(?:\s+(\d{1,2})(?:st|nd|rd|th)?)?\s*,?\s*((?:18|19|20)\d{2})(?!\d)',re.I)
ISSUE = re.compile(r'\b(?:issue|number|no\.)\s*[:#.]?\s*(\d{1,4})\b|(?<!\w)#\s*(\d{1,4})\b',re.I)
VOL = re.compile(r'\bvol(?:ume)?\.?\s*[:#.]?\s*(\d{1,4})\b',re.I)
BAD_DATE = re.compile(r'\b(?:available|release[ds]?|coming|copyright|display\s+until|next\s+issue|expires?|subscription|on\s+sale)\b',re.I)

def read_report(p):
    b=p.read_bytes()
    return b.decode('utf-16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')

def norm(s):
    s=unicodedata.normalize('NFKC',s).casefold().replace('’',"'")
    s=re.sub(r'(?<=\b[a-z])\.(?=[a-z]\b)','',s)
    return ' '.join(re.findall(r'[a-z0-9]+',s))

def clean(s):
    return ' '.join(s.replace('’',"'").split()).strip(' |_*~—–')

def evidence(page,source,text,**extra):
    return {'page':page,'source':source,'text':clean(text),**extra}

def field(value=None,status='unknown',ev=(),note=None):
    x={'value':value,'status':status,'evidence':list(ev)}
    if note: x['note']=note
    return x

def parse(s):
    pages=collections.defaultdict(list); vis=[]; signals=[]; page=0; mode=''; zone=''; n=None
    for l in s.splitlines():
        if m:=re.match(r'^Digital images: (\d+)',l): n=int(m[1])
        if m:=re.match(r'^=== DIGITAL PAGE (\d+) ===',l): page=int(m[1]); zone='ocr'; continue
        if l.startswith('=== FLORENCE-2:'): zone='vision'; continue
        if l.startswith('=== TARGETED COVER'): zone='crop'; continue
        if l.startswith('=== POSSIBLE ISSUE'): zone='signals'; continue
        if l.startswith('Elapsed:'): zone=''; continue
        if zone=='ocr':
            if m:=re.match(r'^--- (Tesseract PSM \d+) ---',l): mode=m[1]
            elif mode and l.strip() and not l.startswith(('Image:','Skipped:','Image decode failed:','Exit ')): pages[page].append(evidence(page,mode,l))
        elif zone=='vision':
            if m:=re.match(r'^\[(\d+),(\d+)\]\s*(.+)',l): vis.append(evidence(1,'Florence-2',m[3],x=int(m[1]),y=int(m[2])))
        elif zone=='signals':
            if m:=re.match(r'^Page (\d+) \| (.+?) \| (.+?) \| (.*)$',l): signals.append(evidence(int(m[1]),m[2],m[4],kind=m[3]))
    if not pages or 'DIRECT CBZ PUBLICATION PROBE v3' not in s: raise ValueError('Expected a saved v3 probe report containing page OCR.')
    return pages,vis,signals,n

def family(e):
    src=e['source']
    if src.startswith('Crop'): return re.sub(r'\s+(grayscale|inverted).*','',src)
    if src.startswith('Tesseract'): return 'full-page Tesseract'
    return src

def choose(groups, note=None):
    if not groups: return field(note=note)
    # Repeated grayscale/inverted readings of the same crop are not independent votes.
    def rank(es):
        fam={family(e) for e in es}
        return sum(3 if x.startswith('Crop') else 2 if x=='full-page Tesseract' else 1 for x in fam)
    ranked=sorted(groups.items(),key=lambda p:rank(p[1]),reverse=True)
    value,es=ranked[0]; score=rank(es); rivals=[{'value':v,'evidence':ev} for v,ev in ranked[1:]]
    if rivals and (score-rank(ranked[1][1])<2 or any(any(family(e)!='Florence-2' for e in ev) for _,ev in ranked[1:])):
        return {**field(status='conflicting',ev=es,note='Competing readings; verify printed image.'),'candidates':[{'value':v,'evidence':e} for v,e in ranked]}
    x=field(value,'detected' if score>=3 else 'candidate',es,note)
    if rivals: x['alternatives']=rivals
    return x

def dates(signals, display=False):
    groups=collections.defaultdict(list)
    for e in signals:
        if e['page']!=1: continue  # game release dates on interior pages are not cover dates
        text=e['text']; disp=bool(re.search(r'display\s+until',text+' '+e['source'],re.I))
        if display!=disp or ('invalid date' in e.get('kind','')): continue
        if not display and BAD_DATE.search(text): continue
        for m in DATE.finditer(text):
            mon=MONTHS[m[1].lower().rstrip('.')]; second=MONTHS[m[2].lower().rstrip('.')] if m[2] else None
            day=int(m[3]) if m[3] else None; year=int(m[4]);
            if day and (mon not in list(calendar.month_name) or day>calendar.monthrange(year,list(calendar.month_name).index(mon))[1] or day<1): continue
            value=f'{mon}{"/"+second if second else ""}{" "+str(day)+"," if day else ""} {year}'
            if e not in groups[value]: groups[value].append(e)
    return choose(groups, 'Printed cover date, separate from display-until and game release dates.' if not display else 'Retail display-until date, not publication date.')

# Layout-only title candidates. Generic promotional/administrative lines are not mastheads.
PROMO=re.compile(r"\b(?:the only|the uk|the first|see |order form|exposed|line.up|special|preview|review|strategies|passwords|tips|tricks|publication|newsletter|inside|price|give away|secret weapons|in this issue|technology|online gaming|monthly|free|contest|display until)\b",re.I)

def title(pages,vis):
    if not vis: return field(note='No usable cover vision regions.')
    top=max(r['y'] for r in vis)*.27
    eligible=[r for r in vis if r['y']<=top and 1<=len(norm(r['text']).split())<=5 and len(norm(r['text']))>=3 and not (PROMO.search(r['text']) or DATE.search(r['text']) or ISSUE.search(r['text']) or re.search(r'\d|[!:£$]',r['text'])) and norm(r['text']) not in ('tm','inc','ltd')]
    # Adjacent stacked cover labels can form a masthead; no fixed publication names.
    candidates=[]
    for i,r in enumerate(eligible):
        candidates.append((clean(r['text']),[r]))
        if i+1<len(eligible):
            q=eligible[i+1]
            if q['y']-r['y']<=max(60,top*.68) and q['y']>r['y'] and abs(q['x']-r['x'])<max(320,max(x['x'] for x in vis)*.3):
                candidates.append((clean(r['text']+' '+q['text']),[r,q]))
    # Compare to interior running titles/mentions, using contiguous word spans.
    scored=[]
    for value,ev in candidates:
        v=norm(value); words=v.split(); best=[]; best_val=value
        token_count=len(re.findall(r"(?:[A-Za-z]\.){2,}[A-Za-z]?\.?|[A-Za-z0-9]+(?:['’][A-Za-z]+)?",value))
        for p,lines in pages.items():
            if p==1: continue
            for r in lines:
                tokens=list(re.finditer(r"(?:[A-Za-z]\.){2,}[A-Za-z]?\.?|[A-Za-z0-9]+(?:['’][A-Za-z]+)?",r['text']))
                for i in range(len(tokens)):
                    for k in {max(1,token_count-1),token_count,token_count+1}:
                        if i+k>len(tokens): continue
                        raw=r['text'][tokens[i].start():tokens[i+k-1].end()]; nv=norm(raw)
                        sim=difflib.SequenceMatcher(None,v,nv).ratio()
                        if sim>=.88 and (nv==v or len(words)>1): best.append((sim,raw,r))
        if best:
            best.sort(key=lambda t:(t[0], len(t[1]) if len(words)==1 else 0),reverse=True)
            best_val=best[0][1]; corrobor=[x[2] for x in best if norm(x[1])==norm(best_val)]; corrobor=list({(r['page'],r['text']):r for r in corrobor}.values())[:5]
            score=4+min(3,len(corrobor))+.8*(len(words)-1)+best[0][0]+(.5 if len(ev)>1 else 0)
        else:
            corrobor=[]; score=1+(.5 if len(ev)>1 else 0)
        scored.append((score,best_val,ev,corrobor))
    if not scored: return field(note='No plausible masthead candidate.')
    scored.sort(key=lambda t:t[0],reverse=True); score,val,ev,corrobor=scored[0]
    if val.isupper() and len(val)>5: val=val.title()  # display only; preserve exact source in evidence
    # A single-word brand may not establish full bibliographic title.
    status='detected' if corrobor and (len(norm(val).split())>1 or re.search(r'(?:[A-Za-z]\.){2,}',val)) else 'candidate'
    return field(val,status,ev+corrobor,'Masthead candidate compared with interior text; full bibliographic title may differ.')

def issue(pages,signals,title_field,cover_date):
    groups=collections.defaultdict(list)
    for e in signals:
        # Interior issue labels only when standalone (not “next issue” or article text).
        if e['page']!=1 and not re.fullmatch(r'\s*(?:issue|no\.)\s*\d{1,4}\s*',e['text'],re.I): continue
        if BAD_DATE.search(e['text']): continue
        for m in ISSUE.finditer(e['text']):
            n=int(m[1] or m[2]);
            if n: groups[str(n).zfill(3)].append(e)
    f=choose(groups)
    if f['status']!='unknown': return f
    t=norm(title_field['value'] or '')
    for p,lines in pages.items():
        if p==1: continue
        for e in lines:
            if t and re.search(r'\b(?:this is|welcome to)\s+(?:our|the)\s+(?:premier|premiere|first|inaugural)\s+issue\s+of\b',e['text'],re.I) and t in norm(e['text']):
                return field('001','inferred',[e],'Opening editorial explicitly identifies this as the first issue.')
    return field(note='No issue number read independently; filenames and barcode supplements are excluded.')

def publisher(pages,vis,title_field):
    for p,lines in pages.items():
        if p==1: continue
        for e in lines:
            m=re.search(r'\bis published\s+(?:(?:monthly|weekly|quarterly|bi.?monthly|annually)\s+)?by\s+(.+?)(?=,\s*\d+\s|\s+\d+\s+[A-Za-z]|$)',e['text'],re.I)
            if m:
                val=re.sub(r'\s*/\s*','/',m[1]).strip(' ,')
                return field(val,'candidate',[e],'Explicit publishing statement; verify that the named publication is this issue rather than its parent magazine.')
    for e in vis:
        m=re.fullmatch(r'(?:An?|A)\s+(.+?)\s+Publication',e['text'],re.I)
        if m: return field(m[1],'candidate',[e],'Cover publishing line; OCR spelling needs review.')
    return field(note='No explicit publishing statement in sampled pages; copyright alone does not establish publisher.')

def supplementary(pages,vis,t):
    all_lines=[e for p,ls in pages.items() if p!=1 for e in ls]
    category=field(); country=field(); language=field()
    for e in vis+all_lines:
        text=e['text']
        if re.search(r"\breview magazine\b|\bvideo game magazine\b",text,re.I):
            category=field('Video game magazine','detected',[e]); break
        if re.search(r"\b(?:team|club|game)\b.{0,35}\bnewsletter\b",text,re.I):
            category=field('Newsletter','detected',[e]); break
    if not category['value'] and re.search(r"buyer.s guide",t['value'] or '',re.I):
        category=field("Buyer's guide",'inferred',t['evidence'],'Classification based on publication title.')
    # Geographic evidence refers to the publication or its office, not game makers or readers.
    for e in all_lines:
        if re.search(r'\b(?:editorial|production offices?|change of address|published|postmaster)\b',e['text'],re.I) and re.search(r'\b(?:CA|NY|NH|WA|IL|IA|TX|FL|MA|NJ|PA|OH|MI|GA|CO|VA|MD)\s+\d{5}\b',e['text']):
            country=field('United States','inferred',[e],'Publication/administrative address; country of printing is not established.'); break
    if not country['value']:
        for e in vis:
            if re.search(r"\b(?:UK|United Kingdom)(?:'S|’S)?\b",e['text'],re.I):
                country=field('United Kingdom','candidate',[e],'Explicit target market, not a verified publication address.'); break
    # OCR was configured for English; label inference rather than claiming independent language detection.
    common={'the','and','you','your','with','for','this','that','from','are','will','have','can','our','is','of','to','in'}
    scored=[]
    for e in all_lines:
        words=norm(e['text']).split(); count=sum(w in common for w in words)
        if len(words)>=6 and count>=3: scored.append((count,e))
    if len(scored)>=5:
        scored.sort(key=lambda x:x[0],reverse=True)
        language=field('English','inferred',[e for _,e in scored[:3]],'English prose in sampled OCR; not a multilingual language classifier.')
    return {'magazine_category':category,'country':country,'language':language}

# Publication-only evidence: keep game release dates and cover expiry dates separate.
def editorial_metadata(pages, vis, cover):
    import datetime
    result={}
    months=r'(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)'
    dates_found=collections.defaultdict(list)
    for page, rows in pages.items():
        for e in rows:
            m=re.search(r'\b(?:publication date|published on|date of publication)\s*[:–-]?\s*('+months+r'\.?\s+(?:\d{1,2},?\s+)?(?:19|20)\d{2}|(?:19|20)\d{2})\b',e['text'],re.I)
            if not m: continue
            raw=m[1].replace('.','').replace(',',''); parts=raw.split()
            try:
                if len(parts)==3: val=datetime.datetime.strptime(' '.join(parts), '%B %d %Y').strftime('%B %d, %Y').replace(' 0',' ')
                elif len(parts)==2: val=datetime.datetime.strptime(' '.join(parts), '%B %Y').strftime('%B %Y')
                else: val=raw
            except ValueError:
                try: val=datetime.datetime.strptime(' '.join(parts), '%b %d %Y' if len(parts)==3 else '%b %Y').strftime('%B %d, %Y' if len(parts)==3 else '%B %Y').replace(' 0',' ')
                except ValueError: continue
            dates_found[val].append(e)
    if dates_found:
        best=max(len(v.split()) for v in dates_found)
        # Conflicting years or equally precise dates must remain unresolved.
        if len({v[-4:] for v in dates_found})==1:
            choices={v:e for v,e in dates_found.items() if len(v.split())==best}
            result['publication_date']=field(next(iter(choices)),'detected',next(iter(choices.values())),'Explicit publication date statement.') if len(choices)==1 else field(None,'conflicting',[e for rows in choices.values() for e in rows],'Conflicting explicit dates.')
        else: result['publication_date']=field(note='Conflicting printed publication dates.')
    elif cover.get('value') and cover['status']=='detected':
        val=cover['value']; m=re.fullmatch(months+r'\s+(?:19|20)\d{2}',val,re.I)
        result['publication_date']=field(val if m else val[-4:],'inferred',cover['evidence'],'Cover date used as estimated publication period; actual release date not established.')
    # Explicit main-cover story cue, not the complete list of cover callouts.
    subject=[]
    for i,e in enumerate(vis):
        m=re.fullmatch(r'(?:special feature|cover story|main feature|main story)\s*[:!–-]?\s*(.*)',e['text'],re.I)
        if not m: continue
        next_e=vis[i+1] if i+1<len(vis) else None
        val=m[1].strip()
        if not val and next_e and abs(next_e.get('x',0)-e.get('x',0))<180 and 0<next_e.get('y',0)-e.get('y',0)<180: val=next_e['text']
        val=val.strip(' !:™®')
        if 3<=len(val)<=90 and not re.search(r'^(?:see|page|inside|more|tips|strategies|in.depth)\b',val,re.I):
            subject.append((val,[e]+([next_e] if next_e and not m[1].strip() else [])))
    if len({norm(v) for v,_ in subject})==1 and subject:
        result['cover_game_subject']=field(subject[0][0],'detected',subject[0][1],'Explicit main feature label on cover; review before applying.')
    # Actual short named TOC headings, including subcategories. Require a contents
    # marker or multiple distinct heading cues plus an editorial imprint on the page.
    sections=[]
    heading=re.compile(r'^(?:letter from|(?:surprise[.!… ]+)?more\s+|classic\s+|sports\s+|[\w.]+(?:[ \w.]+){0,4}\s+(?:mailbag|spotlight|journal|achievers|proview|maps|corner|scoreboard|roundup|review|preview|central)|puzzle page|index|tech talk|tips from|challenge the|subscriptions|next issue|next month|features|departments|reviews|previews|news|classified information|pak watch|mailbox|top \d+)',re.I)
    for page,rows in pages.items():
        if page==1: continue
        candidates=[]
        for e in rows:
            text=e['text'].strip(' |_'); text=re.sub(r'\s*[.·…]{2,}\s*\d*\s*$','',text).strip()
            text=re.sub(r'^NEW!\s*','',text,flags=re.I)
            text=re.sub(r'(?<!\w)[$§](?=\.[A-Z]\.)','S',text)
            text=re.sub(r'\s+\d{1,3}$','',text).strip(' :;_') if not re.search(r'\btop\s+\d+$',text,re.I) else text
            if not 4<=len(text)<=75 or len(text.split())>10 or not (heading.search(text) or re.fullmatch(r'(?:[A-Z]\.){2,}[A-Z]\.?\s*\([A-Za-z ]{5,65}\)',text)) or ('“' in text and '”' not in text) or re.search(r'[.!?]\s+\w+|\b(?:see page|published by|copyright|check out|try out|get up|we |you |your )\b',text,re.I): continue
            candidates.append((text,e))
        flat=' '.join(e['text'] for e in rows)
        toc=any(re.fullmatch(r'\s*\|?\s*(?:table of )?contents\s*[:|]?\s*',e['text'],re.I) for e in rows)
        if toc or (len({norm(v) for v,e in candidates})>=3 and re.search(r'\b(?:ISSN|all rights reserved|published monthly|copyright)\b|©',flat,re.I)):
            sections.extend(candidates)
    unique={}
    for v,e in sections: unique.setdefault(norm(v),(v,e))
    if unique:
        result['sections_and_departments']=field([v for v,e in unique.values()],'candidate',[e for v,e in unique.values()],'Named headings on a likely table of contents; partial extraction, review required.')
    return result

def interpret(s):
    pages,vis,sig,n=parse(s); t=title(pages,vis); d=dates(sig); disp=dates(sig,True)
    i=issue(pages,sig,t,d); pub=publisher(pages,vis,t)
    f={'publication_title':t,'issue_number':i,'cover_date':d,'publication_year':field(note='No reliable cover year.'),'display_until':disp,'publisher':pub}
    if d['value']: f['publication_year']=field(int(d['value'][-4:]),'inferred',d['evidence'],'Year printed in cover date; not independent evidence of distribution year.')
    vol=collections.defaultdict(list)
    for e in sig:
        if e['page']==1:
            for m in VOL.finditer(e['text']): vol[str(int(m[1]))].append(e)
    f['volume']=choose(vol)
    for p,lines in pages.items():
        for e in lines:
            if m:=re.search(r'\bISSN\s*(\d{4})\s*[-– ]+\s*(\d{3}[\dXx])\b',e['text'],re.I):
                val=m[1]+'-'+m[2].upper(); digits=val.replace('-',''); valid=sum((8-j)*(10 if x=='X' else int(x)) for j,x in enumerate(digits))%11==0
                f['issn']=field(val,'candidate' if valid else 'conflicting',[e],'Checksum '+('valid' if valid else 'invalid')+'; verify publication named in statement.')
                break
        if 'issn' in f: break
    f.setdefault('issn',field())
    f['physical_page_count']=field(note=f'{n} archive images are not a verified physical page count.')
    f['publication_date']=field(note='No explicit distribution/publication date extracted; not copied from cover date.')
    f.update(supplementary(pages,vis,t))
    for key in ('cover_game_subject','description','editor','barcode_upc','sections_and_departments','primary_system','featured_platforms','featured_games','mentioned_games'):
        f[key]=field(note='No supported evidence extracted.')
    f.update(editorial_metadata(pages,vis,d))
    return {'schema':'publication-probe-v4','digital_image_count':n,'fields':f,'notes':['Only raw report evidence is used; archive filenames and existing metadata are ignored.','Candidates are not approved metadata; no changes are written to GuideVault.']}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('reports',nargs='+',type=Path); ap.add_argument('--output',type=Path,help='Write JSON results to a new file (refuses overwrite).')
    a=ap.parse_args(); results=[]
    for p in a.reports:
        result=interpret(read_report(p)); result['report']=p.name; results.append(result)
    out=json.dumps(results,ensure_ascii=False,indent=2)
    if a.output:
        with a.output.open('x',encoding='utf-8') as f: f.write(out+'\n')
    for r in results:
        print('\n'+r['report'])
        for k in ('publication_title','issue_number','cover_date','publication_year','display_until','publisher','volume','issn','physical_page_count'):
            f=r['fields'][k]; print(f"  {k:22} {str(f['value'] or '—'):40} {f['status']}")
    if not a.output: print('\n'+out)
    else: print('\nJSON evidence written to '+str(a.output))

if __name__=='__main__': main()
