#!/usr/bin/env python3
"""Standalone CBZ image evidence probe. No GuideVault API/index/catalog access."""
import argparse, json, os, re, subprocess, tempfile, time, zipfile
from pathlib import Path, PurePosixPath
from PIL import Image, ImageOps

EXTS={'.jpg','.jpeg','.png','.webp','.tif','.tiff','.bmp','.gif'}
MONTHS=r'January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|Jul\.?|Aug\.?|Sept?\.?|Oct\.?|Nov\.?|Dec\.?|Spring|Summer|Fall|Autumn|Winter'
DATE=re.compile(r'\b(?:'+MONTHS+r')(?:\s*[/–-]\s*(?:'+MONTHS+r'))?(?:\s+\d{1,2}(?:st|nd|rd|th)?)?\s*[,./-]?\s*(?:19|20)\d{2}\b',re.I)
ISSUE=re.compile(r'\b(?:issue|no\.?|number|vol(?:ume)?\.?)\s*[:#.]?\s*\d{1,4}\b|(?<!\w)#\s*\d{1,4}\b',re.I)

def natural(s):
    return tuple((0,int(x)) if x.isdigit() else (1,x.casefold()) for x in re.split(r'(\d+)',s))

def members(z):
    return sorted((i for i in z.infolist() if not i.is_dir() and PurePosixPath(i.filename).suffix.lower() in EXTS and not any(p.startswith('.') or p=='__MACOSX' for p in PurePosixPath(i.filename).parts)),key=lambda i:natural(i.filename))

def cached_worker(worker, temporary):
    # Resolve the pinned snapshot in the existing persistent cache. Some
    # Transformers tokenizer loaders treat a repo ID as a local path offline.
    # Execute a temporary copy of the worker with a concrete local model path.
    source=worker.read_text(encoding='utf-8')
    model=re.search(r'^MODEL\s*=\s*["\']([^"\']+)["\']',source,re.M)
    revision=re.search(r'^REVISION\s*=\s*["\']([^"\']+)["\']',source,re.M)
    if not model or not revision:
        raise RuntimeError('Cannot identify installed worker model and revision.')
    root=Path(os.environ.get('GUIDEVAULT_DATA','/data'))/'vision-models'/'florence2'/('models--'+model.group(1).replace('/','--'))
    pinned=revision.group(1)
    ref=root/'refs'/pinned
    commit=ref.read_text().strip() if ref.is_file() else pinned
    snapshots=root/'snapshots'
    candidates=[p for p in snapshots.glob(commit+'*') if p.is_dir() and (p/'config.json').is_file()]
    if len(candidates)!=1:
        raise RuntimeError(f'Expected one cached snapshot for {model.group(1)} revision {pinned}; found {len(candidates)} under {snapshots}. No download attempted.')
    snapshot=candidates[0]
    if not ((snapshot/'model.safetensors').is_file() or (snapshot/'model.safetensors.index.json').is_file()):
        raise RuntimeError(f'Cached snapshot lacks model weights: {snapshot}')
    if not any((snapshot/f).is_file() for f in ('tokenizer.json','vocab.json','tokenizer.model')):
        raise RuntimeError(f'Cached snapshot lacks tokenizer files: {snapshot}')
    source=source[:model.start()]+ 'MODEL = '+repr(str(snapshot))+source[model.end():]
    local=Path(temporary)/'cover_ocr_local.py'
    local.write_text(source,encoding='utf-8')
    return local,snapshot

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('cbz',type=Path); ap.add_argument('--pages',type=int,default=4); ap.add_argument('--budget',type=int,default=120); ap.add_argument('--vision',action='store_true')
    a=ap.parse_args(); started=time.monotonic(); deadline=started+min(120,max(1,a.budget)); env=dict(os.environ,OMP_THREAD_LIMIT='2',PYTHONIOENCODING='utf-8')
    def run(args,cap=None,extra=None):
        remaining=deadline-time.monotonic()
        if remaining<1: return None,'Budget exhausted'
        try:
            p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',errors='replace',timeout=min(remaining,cap or remaining),env={**env,**(extra or {})})
            return (p.stdout,None) if p.returncode==0 else (None,f'Exit {p.returncode}: {p.stderr[-400:]}')
        except subprocess.TimeoutExpired: return None,'OCR time limit reached'
        except OSError as e: return None,str(e)
    print('DIRECT CBZ PUBLICATION PROBE v3 - image evidence only',flush=True)
    print('Archive image ordering: natural filename sort. Page 1 is a cover candidate, not a verified cover.',flush=True)
    with zipfile.ZipFile(a.cbz) as z, tempfile.TemporaryDirectory(prefix='gv-publication-probe-') as tmp:
        imgs=members(z); print(f'Digital images: {len(imgs)} (not physical page count)',flush=True)
        if not imgs: raise SystemExit('No supported images found.')
        cover=None; cover_entry=None; signals=[]; vision_data=None
        for idx,entry in enumerate(imgs[:max(1,min(a.pages,10))],1):
            if deadline-time.monotonic()<1: break
            print(f'\n=== DIGITAL PAGE {idx} ===\nImage: {entry.filename}',flush=True)
            if entry.file_size>100*1024*1024: print('Skipped: image exceeds 100 MiB'); continue
            try:
                with z.open(entry) as f, Image.open(f) as src:
                    img=ImageOps.exif_transpose(src).convert('RGB'); img.thumbnail((2400,2400))
                p=Path(tmp)/f'page-{idx:02}.png'; img.save(p)
                if idx==1: cover=p; cover_entry=entry
            except Exception as e: print(f'Image decode failed: {e}',flush=True); continue
            modes=[11,6] if idx==1 else [3]
            for mode in modes:
                text,error=run(['tesseract',str(p),'stdout','-l','eng','--psm',str(mode)],cap=20)
                print(f'--- Tesseract PSM {mode} ---',flush=True)
                if error: print(error,flush=True); continue
                print(text.strip() or '(No text recognized)',flush=True)
                for line in text.splitlines():
                    if DATE.search(line) or ISSUE.search(line): signals.append((idx,f'Tesseract PSM {mode}',line.strip()))
        if a.vision and cover:
            print('\n=== FLORENCE-2: COVER ONLY ===',flush=True)
            worker=Path('/opt/guidevault-vision/cover_ocr.py'); python=Path('/opt/guidevault-vision/bin/python')
            if not worker.exists() or not python.exists(): print('Existing GuideVault vision worker unavailable.',flush=True)
            else:
                try:
                    local,snapshot=cached_worker(worker,tmp)
                    print(f'Cached model: {snapshot}',flush=True)
                    result,error=run([str(python),str(local),str(cover)],extra={'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'})
                except (OSError,RuntimeError) as e:
                    result,error=None,str(e)
                if error: print(error,flush=True)
                else:
                    try:
                        data=json.loads(result)
                        vision_data=data
                        for r in data.get('regions',[]):
                            t=str(r.get('text','')).strip()
                            if not t: continue
                            print(f'[{r.get("x")},{r.get("y")}] {t}',flush=True)
                            if DATE.search(t) or ISSUE.search(t): signals.append((1,'Florence-2',t))
                        if data.get('truncated'): print('Warning: Florence output truncated.',flush=True)
                    except (ValueError,AttributeError): print('Unexpected vision worker output:',result[:3000],flush=True)
        # Cross-read the original pixels, not the downscaled Florence image.
        if cover_entry is not None and deadline-time.monotonic()>2:
            print('\n=== TARGETED COVER RE-READ (ORIGINAL IMAGE) ===',flush=True)
            with z.open(cover_entry) as f, Image.open(f) as src:
                original=ImageOps.exif_transpose(src).convert('RGB')
            w,h=original.size
            print(f'Original cover dimensions: {w} x {h}',flush=True)
            regions=[]
            if isinstance(vision_data,dict):
                vw,vh=vision_data.get('width',0),vision_data.get('height',0)
                if isinstance(vw,(int,float)) and isinstance(vh,(int,float)) and vw>0 and vh>0:
                    for r in vision_data.get('regions',[]):
                        t=str(r.get('text','')).strip()
                        if not (DATE.search(t) or ISSUE.search(t)): continue
                        try:
                            x,y,rw,rh=(float(r[k]) for k in ('x','y','width','height'))
                        except (KeyError,ValueError,TypeError): continue
                        if not (0<=x<vw and 0<=y<vh and rw>0 and rh>0): continue
                        # Padding keeps punctuation and neighboring issue labels.
                        dx=max(rh*.7,4); dy=max(rh*.35,3)
                        b=(max(0,int((x-dx)*w/vw)),max(0,int((y-dy)*h/vh)),min(w,int((x+rw+dx)*w/vw)+1),min(h,int((y+rh+dy)*h/vh)+1))
                        if b[2]>b[0] and b[3]>b[1]: regions.append((f'Vision date/issue region: {t}',b,True))
            # Publication-independent zones: masthead and small-print corners.
            regions=regions[:6]+[
                ('Upper masthead band',(0,0,w,max(1,int(h*.24))),False),
                ('Lower left small-print zone',(0,int(h*.72),max(1,int(w*.55)),h),False),
                ('Lower right small-print zone',(int(w*.45),int(h*.72),w,h),False),
                ('Upper left small-print zone',(0,int(h*.15),max(1,int(w*.55)),int(h*.42)),False),
                ('Upper right small-print zone',(int(w*.45),int(h*.15),w,int(h*.42)),False)]
            for n,(label,b,tight) in enumerate(regions):
                if deadline-time.monotonic()<2: print('Remaining crops skipped: run budget reached.'); break
                print(f'\n--- {label} | original-pixel box {b} ---',flush=True)
                crop=original.crop(b)
                if tight and crop.height<180:
                    factor=min(4,180/max(1,crop.height))
                    crop=crop.resize((max(1,round(crop.width*factor)),max(1,round(crop.height*factor))),Image.Resampling.LANCZOS)
                crop.thumbnail((2800,1800))
                gray=ImageOps.autocontrast(ImageOps.grayscale(crop),cutoff=1)
                for variant,im,mode in [('grayscale',gray,7 if tight else 11),('inverted',ImageOps.invert(gray),7 if tight else 11)]:
                    if deadline-time.monotonic()<1: break
                    cp=Path(tmp)/f'cover-crop-{n}-{variant}.png'
                    im=ImageOps.expand(im,border=12,fill=255); im.save(cp)
                    text,error=run(['tesseract',str(cp),'stdout','-l','eng','--psm',str(mode)],cap=8)
                    print(f'Tesseract {variant}: {error or text.strip() or "(No text recognized)"}',flush=True)
                    if text:
                        for line in text.splitlines():
                            if DATE.search(line) or ISSUE.search(line): signals.append((1,f'Crop {n+1} {variant} ({label})',line.strip()))
        print('\n=== POSSIBLE ISSUE / DATE EVIDENCE (NOT VERIFIED) ===',flush=True)
        for page,engine,line in dict.fromkeys(signals):
            kind='display-until date (not cover date)' if re.search(r'display\s+until',line+' '+engine,re.I) else 'date/issue candidate'
            for match in DATE.finditer(line):
                day=re.search(r'\s(\d{1,2})(?:st|nd|rd|th)?\s*[,./-]?\s*(?:19|20)\d{2}$',match.group(),re.I)
                if day and not 1<=int(day.group(1))<=31: kind='invalid date candidate — verify image'
            print(f'Page {page} | {engine} | {kind} | {line}',flush=True)
        if not signals: print('No explicit issue/date patterns found. Inspect raw text above.')
        print(f'\nElapsed: {time.monotonic()-started:.1f}s / {min(120,max(1,a.budget))}s budget. No metadata or game links changed.',flush=True)

if __name__=='__main__': main()
