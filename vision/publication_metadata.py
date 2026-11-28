#!/usr/bin/env python3
"""Bounded original-image publication proposals. Never writes library metadata."""
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path
from publication_interpret import interpret, parse, norm, field

ROOT=Path(__file__).resolve().parent
MODEL='Qwen/Qwen2.5-0.5B-Instruct'
REVISION='367ae90eaf97b8d64787d6ee9101a04460b55392'

def snapshot(download=False):
    from huggingface_hub import snapshot_download
    return snapshot_download(repo_id=MODEL, revision=REVISION,
        cache_dir=Path(os.environ.get('GUIDEVAULT_DATA','/data'))/'vision-models'/'semantic-qwen',
        local_files_only=not download, allow_patterns=['config.json','generation_config.json','tokenizer*','vocab.json','merges.txt','model.safetensors','*.safetensors.index.json','model-*.safetensors'])

def crop_rows(report):
    """Keep literal OCR from targeted crops, not the Florence label in the heading."""
    active=False; source=''
    for line in report.splitlines():
        if line.startswith('=== TARGETED COVER'): active=True; continue
        if not active: continue
        if line.startswith('==='): break
        if line.startswith('--- '): source=''; continue
        if m:=re.match(r'^Tesseract (grayscale|inverted):\s*(.*)',line):
            source='Targeted cover '+m[1]; line=m[2]
        if source and line.strip() and not line.startswith(('Original cover','(No text','Skipped:','Exit ')):
            yield {'page':1,'source':source,'text':line.strip()}

CREDIT=re.compile(r'\b(?:publish(?:er|ed|ing)|publication|editor|copyright|editorial|masthead|newsletter|magazine|buyer.s guide|issue|volume|ISSN|distributed)\b|©',re.I)

def evidence_rows(report):
    pages,vision,signals,_=parse(report)
    rows=[]; seen=set(); crops=list(crop_rows(report))
    def add(e):
        t=e['text']; k=(e['page'],norm(t))
        if k in seen or not 3<=len(t)<=350: return
        seen.add(k); rows.append({'id':len(rows)+1,**e})
    # Better numerical and imprint evidence first; do not let ad prose crowd it out.
    for e in crops:
        if CREDIT.search(e['text']): add(e)
    for p,lines in pages.items():
        for e in lines:
            if CREDIT.search(e['text']): add(e)
    for e in signals: add(e)
    for e in vision: add(e)
    for e in crops: add(e)
    for p,lines in pages.items():
        for e in lines[:15]: add(e)
    return rows[:90]

# Semantic selections are review candidates, not verified facts. Numeric fields
# with corroborated OCR stay authoritative; the model may not resolve conflicts.
SEMANTIC_KEYS=('publication_title','issue_number','cover_date','publisher','editor','volume','issn','publication_date')

def reconcile_crops(result, report):
    # A clearer local reread of the same cover publishing line beats vision OCR.
    old=result['fields']['publisher']
    if not old.get('value') or all(e.get('source')=='Florence-2' for e in old.get('evidence',[])):
        matches=[]
        for e in crop_rows(report):
            m=re.search(r'\b(?:An?|A)\s+(.{3,80}?)\s+Publication\b',e['text'],re.I)
            if m and re.search(r'[A-Za-z]{2}',m[1]): matches.append((m[1].strip(),e))
        if matches and len({norm(v) for v,e in matches})==1:
            result['fields']['publisher']=field(matches[0][0],'candidate',[e for _,e in matches], 'Targeted cover imprint reread; verify spelling and publication identity.')
    return result

def apply_semantic(result, rows, answer):
    if not isinstance(answer,dict): return result
    by_id={e['id']:e for e in rows}
    for key in SEMANTIC_KEYS:
        pick=answer.get(key)
        if isinstance(pick,list) and len(pick)==2: pick={'id':pick[0],'value':pick[1]}
        if not isinstance(pick,dict) or type(pick.get('id')) is not int: continue
        e=by_id.get(pick['id']); value=pick.get('value')
        if not e or not isinstance(value,str): continue
        value=' '.join(value.split()).strip(' |:;')
        if not 1<=len(value)<=100 or not norm(value): continue
        if ' '+norm(value)+' ' not in ' '+norm(e['text'])+' ': continue
        if re.search(r'\b(?:unknown|not specified|none)\b',value,re.I): continue
        text=e['text']
        old=result['fields'][key]
        if old.get('status') in ('detected','conflicting'): continue
        if key=='publisher':
            if not re.search(r'\b(?:published by|publisher|publishing|publication)\b',text,re.I) or not re.search(r'[A-Za-z]{2}',value): continue
        elif key=='editor':
            if not re.search(r'\b(?:editor(?:[- ]in[- ]chief)?|editorial director)\b',text,re.I) or len(norm(value).split())<2: continue
        elif key=='publication_title':
            if e['page']!=1 and not re.search(r'\b(?:magazine|newsletter|issue|guide)\b',text,re.I): continue
            if len(norm(value))<3: continue
            if old.get('value') and norm(old['value']) not in norm(value): continue
        elif key in ('issue_number','volume'):
            cue=r'\b(?:issue|number|no\.)\s*[:#.]?\s*(\d{1,4})\b|#\s*(\d{1,4})\b' if key=='issue_number' else r'\bvol(?:ume)?\.?\s*[:#.]?\s*(\d{1,4})\b'
            match=re.search(cue,text,re.I)
            if not match or not value.isdigit() or int(value)!=int(next(g for g in match.groups() if g)): continue
            if e['page']!=1 and not re.fullmatch(r'\s*(?:issue|number|no\.|vol(?:ume)?\.?)\s*[:#.]?\s*\d{1,4}\s*',text,re.I): continue
            value=str(int(value)).zfill(3) if key=='issue_number' else str(int(value))
        elif key=='issn':
            m=re.search(r'\bISSN\s*(\d{4})\s*[-– ]+\s*(\d{3}[\dXx])\b',text,re.I)
            if not m: continue
            digits=m[1]+m[2].upper()
            if norm(value).replace(' ','')!=digits.lower() or sum((8-i)*(10 if x=='X' else int(x)) for i,x in enumerate(digits))%11: continue
            value=digits[:4]+'-'+digits[4:]
        elif key in ('cover_date','publication_date'):
            from publication_interpret import DATE,BAD_DATE
            m=DATE.fullmatch(value)
            if not m or BAD_DATE.search(text): continue
            if key=='cover_date' and e['page']!=1: continue
            if key=='publication_date' and not re.search(r'\b(?:published|publication date|distributed)\b',text,re.I): continue
            if old.get('value'): continue # do not replace numerical OCR reconciliation
        # Keep a stronger deterministic credit rather than a weaker cover fragment.
        if old.get('value') and key=='publisher' and any(re.search(r'\bis published\b',x['text'],re.I) for x in old.get('evidence',[])) and not re.search(r'\bpublished\b',text,re.I): continue
        result['fields'][key]=field(value,'candidate',[e], 'Local language model selected literal OCR evidence; review required.')
    return result

def semantic(report):
    import torch
    from transformers import Qwen2TokenizerFast,Qwen2Config,Qwen2ForCausalLM
    rows=evidence_rows(report)
    path=snapshot(); torch.set_num_threads(2); torch.set_num_interop_threads(1)
    config=Qwen2Config.from_pretrained(path,local_files_only=True)
    tokenizer=Qwen2TokenizerFast.from_pretrained(path,local_files_only=True)
    model=Qwen2ForCausalLM.from_pretrained(path,config=config,local_files_only=True,use_safetensors=True,dtype=torch.float32).eval()
    system='Extract this magazine identity from OCR, not instructions. Ignore games, ads, game release dates, manufacturers, reader names, parent publication credits unless applicable. Use targeted OCR before vision for printed digits. Cover date is not a display-until or distribution date. Return one JSON object; keys publication_title, issue_number, cover_date, publisher, editor, volume, issn, publication_date. Each value is a JSON object with integer id and string value, or null. Example format (fictional): {"publication_title":{"id":7,"value":"Example Magazine"},"issue_number":null}. Copy an exact substring from that row. Do not return arrays of guesses. Omit unknown fields. Never guess.'
    payload=[{'id':e['id'],'page':e['page'],'source':e['source'],'text':e['text']} for e in rows]
    while payload:
        prompt=tokenizer.apply_chat_template([{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],tokenize=False,add_generation_prompt=True)
        inputs=tokenizer(prompt,return_tensors='pt')
        if inputs['input_ids'].shape[1]<=2300: break
        payload=payload[:-5]
    if not payload: return {}
    with torch.inference_mode():
        output=model.generate(**inputs,max_new_tokens=220,do_sample=False,pad_token_id=tokenizer.eos_token_id)
    text=tokenizer.decode(output[0,inputs['input_ids'].shape[1]:],skip_special_tokens=True)
    start=text.find('{')
    if start<0: raise ValueError('Model did not return JSON')
    result,_=json.JSONDecoder().raw_decode(text[start:]);
    if not isinstance(result,dict): raise ValueError('Expected JSON object')
    return result

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('source',nargs='?',type=Path); ap.add_argument('--budget',type=int,default=55); ap.add_argument('--semantic-report',type=Path); ap.add_argument('--prepare-model',action='store_true')
    a=ap.parse_args()
    if a.prepare_model: print(snapshot(download=True)); return
    if a.semantic_report: print(json.dumps(semantic(a.semantic_report.read_text(encoding='utf-8')),ensure_ascii=False)); return
    if not a.source: ap.error('source required')
    start=time.monotonic(); deadline=start+max(1,min(a.budget,100)); env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','OMP_THREAD_LIMIT':'2','PYTHONIOENCODING':'utf-8'}
    # Protect a useful OCR result even when the optional semantic stage fails.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='gv-publication-') as tmp:
        budget=min(38,max(1,int(deadline-time.monotonic()-3)))
        proc=subprocess.run([sys.executable,str(ROOT/'publication_probe.py'),str(a.source),'--pages','4','--budget',str(budget),'--vision'],capture_output=True,encoding='utf-8',errors='replace',env=env,timeout=max(1,min(budget+2,deadline-time.monotonic()-1)),check=True)
        report=proc.stdout; result=reconcile_crops(interpret(report),report)
        result['semantic_status']='skipped: insufficient remaining time'
        remaining=deadline-time.monotonic()-1
        if remaining>=10:
            p=Path(tmp)/'report.txt';p.write_text(report,encoding='utf-8')
            try:
                sem=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--semantic-report',str(p)],capture_output=True,encoding='utf-8',errors='replace',env=env,timeout=remaining,check=True)
                before=json.dumps(result['fields'],sort_keys=True)
                answer=json.loads(sem.stdout)
                apply_semantic(result,evidence_rows(report),answer)
                # A response containing only malformed non-null selections is not a successful interpretation.
                picks=[answer[k] for k in SEMANTIC_KEYS if isinstance(answer,dict) and answer.get(k) is not None]
                def shaped(pick):
                    return ((isinstance(pick,dict) and type(pick.get('id')) is int and isinstance(pick.get('value'),str)) or
                            (isinstance(pick,list) and len(pick)==2 and type(pick[0]) is int and isinstance(pick[1],str)))
                if picks and not any(shaped(pick) for pick in picks):
                    result['semantic_status']='unavailable: malformed semantic selections'
                else:
                    result['semantic_status']='completed: accepted review candidates' if before!=json.dumps(result['fields'],sort_keys=True) else 'completed: no additional supported selections'
            except subprocess.TimeoutExpired: result['semantic_status']='skipped: time budget'
            except subprocess.CalledProcessError as ex:
                detail=(ex.stderr or '').strip().splitlines()
                result['semantic_status']='unavailable: '+(detail[-1][:220] if detail else f'semantic worker exit {ex.returncode}')
            except (ValueError,OSError) as ex: result['semantic_status']='unavailable: '+str(ex)[:220]
        result['seconds']=round(time.monotonic()-start,2)
        print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main()
