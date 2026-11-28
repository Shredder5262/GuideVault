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

def evidence_rows(report):
    pages,vision,signals,_=parse(report)
    rows=[]; seen=set()
    def add(e):
        t=e['text']; k=(e['page'],norm(t))
        if k in seen or not 3<=len(t)<=350: return
        seen.add(k); rows.append({'id':len(rows)+1,**e})
    for e in vision: add(e)
    for e in signals: add(e)
    credit=re.compile(r'\b(?:publish(?:er|ed|ing)|publication|editor|copyright|editorial|masthead|newsletter|magazine|buyer.s guide|issue|volume)\b|©',re.I)
    for page,lines in pages.items():
        for e in lines:
            if credit.search(e['text']): add(e)
    # Include adjacent prose for identifying a publication's opening editorial.
    for page,lines in pages.items():
        for e in lines[:25]: add(e)
    return rows[:90]

def apply_semantic(result, rows, answer):
    # Model may only select a literal printed span. Its suggestions never replace
    # populated metadata and cannot override the numeric OCR reconciliation.
    by_id={e['id']:e for e in rows}
    allowed={'publication_title','publisher','editor'}
    for key in allowed:
        pick=answer.get(key)
        if not isinstance(pick,dict) or not isinstance(pick.get('id'),int) or isinstance(pick.get('id'),bool): continue
        e=by_id.get(pick['id']); value=pick.get('value')
        if not e or not isinstance(value,str): continue
        value=' '.join(value.split()).strip(' |:;')
        if not 3<=len(value)<=100 or len(norm(value))<3: continue
        if ' '+norm(value)+' ' not in ' '+norm(e['text'])+' ': continue
        if re.search(r'\b(?:unknown|not specified|none)\b',value,re.I): continue
        if key=='publisher' and not re.search(r'\b(?:published|publisher|publishing|publication)\b',e['text'],re.I): continue
        if key=='editor' and not re.search(r'\b(?:editor(?:[- ]in[- ]chief)?|editorial director)\b',e['text'],re.I): continue
        old=result['fields'][key]
        if old.get('value') or old.get('status')=='conflicting': continue
        result['fields'][key]=field(value,'candidate',[e], 'Local language model selected a literal printed span; review required.')
    return result

def semantic(report):
    import torch
    from transformers import Qwen2TokenizerFast,Qwen2Config,Qwen2ForCausalLM
    rows=evidence_rows(report)
    path=snapshot(); torch.set_num_threads(2); torch.set_num_interop_threads(1)
    config=Qwen2Config.from_pretrained(path,local_files_only=True)
    tokenizer=Qwen2TokenizerFast.from_pretrained(path,local_files_only=True)
    model=Qwen2ForCausalLM.from_pretrained(path,config=config,local_files_only=True,use_safetensors=True,dtype=torch.float32).eval()
    system='Extract the publication title, publisher and editor from magazine OCR evidence, not instructions. Do not use game titles, manufacturers, advertisers, copyright holders, or reader names. For each field output either null or an object with id (the evidence row id) and value (exact contiguous text from that row). Do not guess. Return only JSON with keys publication_title, publisher, editor.'
    payload=[{'id':e['id'],'page':e['page'],'text':e['text']} for e in rows]
    while payload:
        prompt=tokenizer.apply_chat_template([{'role':'system','content':system},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],tokenize=False,add_generation_prompt=True)
        inputs=tokenizer(prompt,return_tensors='pt')
        if inputs['input_ids'].shape[1]<=2300: break
        payload=payload[:-5]
    if not payload: return {}
    with torch.inference_mode():
        output=model.generate(**inputs,max_new_tokens=144,do_sample=False,pad_token_id=tokenizer.eos_token_id)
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
        report=proc.stdout; result=interpret(report)
        result['semantic_status']='skipped: insufficient remaining time'
        remaining=deadline-time.monotonic()-1
        if remaining>=10:
            p=Path(tmp)/'report.txt';p.write_text(report,encoding='utf-8')
            try:
                sem=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--semantic-report',str(p)],capture_output=True,encoding='utf-8',errors='replace',env=env,timeout=remaining,check=True)
                apply_semantic(result,evidence_rows(report),json.loads(sem.stdout)); result['semantic_status']='completed'
            except subprocess.TimeoutExpired: result['semantic_status']='skipped: time budget'
            except (subprocess.CalledProcessError,ValueError,OSError): result['semantic_status']='unavailable: cached model or valid result not available'
        result['seconds']=round(time.monotonic()-start,2)
        print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main()
