"""Private, reversible 60-day inspiration signals for the personal Explore feed.
Only bookmarked post metadata is stored, never Instagram credentials or downloaded media.
"""
import io, json, math, re, time, zipfile
from urllib.parse import urlsplit
from . import db, content_formats

WINDOW = 60 * 86400
SAVES = 'explore_saves'
DISMISSED = 'explore_dismissed'
DEFAULT_TERMS = ('buildinginpublic','aiautomation','entrepreneurlife','selfimprovement','intentionalliving','cinematicreels')
MAX_IMPORT = 1500
MAX_LOOKUPS = 20
META_BUDGET = 0.10
META_STATE = 'explore_metadata_scan'

class ExploreError(ValueError):
    pass

def permalink(value):
    """Normalise public post permalinks only. Never fetch arbitrary user URLs."""
    try:
        u=urlsplit(str(value).strip())
        if u.scheme!='https' or u.hostname not in ('instagram.com','www.instagram.com','m.instagram.com','instagr.am') or u.username or u.password or u.port not in (None,443): return None
        m=re.fullmatch(r'/(?:[A-Za-z0-9._]+/)?(reel|reels|p|tv)/([A-Za-z0-9_-]{1,30})/?',u.path)
        if not m or m[2]=='audio': return None
        kind='p' if m[1]=='p' else 'reel'
        return m[2],f'https://www.instagram.com/{kind}/{m[2]}/'
    except ValueError: return None

def _owner(s):
    v=str(s or '').strip().lstrip('@')
    return v.lower() if re.fullmatch(r'[A-Za-z0-9._]{1,30}',v) else ''

def _time(v):
    try:
        n=float(v)
        if math.isfinite(n) and n>0: return n/1000 if n>1e11 else n
    except (ValueError,TypeError): pass
    return None

def _export_text(value):
    """Meta exports sometimes encode UTF-8 bytes as Latin-1 JSON escapes."""
    if not isinstance(value,str): return ''
    try: return value.encode('latin-1').decode('utf-8').strip()
    except UnicodeError: return value.strip()

def _export_values(entry):
    """Support newer localized label_values exports as well as legacy saves.
    Only inspect the top-level post URL, not links embedded in captions or bios.
    """
    labels=entry.get('label_values')
    if not isinstance(labels,list):
        values=entry.get('string_list_data')
        return values if isinstance(values,list) and values else [entry], {}
    values=[]; meta={}; tags=[]
    for field in labels:
        if not isinstance(field,dict): continue
        label=str(field.get('label') or '').strip().casefold()
        title=str(field.get('title') or '').strip().casefold()
        if label in ('url','link','permalink') and permalink(field.get('href') or field.get('value')):
            values.append({'href':field.get('href') or field.get('value')})
        elif label in ('caption','onderschrift','bijschrift','description','beschrijving'):
            caption=_export_text(field.get('value'))
            if caption and not meta.get('caption'): meta['caption']=caption[:600]
        elif title in ('owner','eigenaar','author','auteur','hashtags','hashtag'):
            groups=field.get('dict')
            for group in groups if isinstance(groups,list) else []:
                if not isinstance(group,dict): continue
                items=group.get('dict')
                for item in items if isinstance(items,list) else [group]:
                    if not isinstance(item,dict): continue
                    key=str(item.get('label') or '').strip().casefold()
                    if title in ('hashtags','hashtag') and key in ('name','naam','hashtag'):
                        tag=_export_text(item.get('value')).lstrip('#').lower()
                        if tag and len(tag)<=100 and tag not in tags: tags.append(tag)
                    elif key in ('username','gebruikersnaam','user name'):
                        owner=_owner(item.get('value'))
                        if owner: meta['owner']=owner
    if tags: meta['tags']=tags[:50]
    return values,meta

def parse_import(raw, now=None):
    """Instagram saved_posts JSON or manually pasted canonical post links.
    Refuse unrelated account export sections and do not invent dates for historical records.
    """
    now=time.time() if now is None else now
    if not isinstance(raw,str) or len(raw)>2_000_000: raise ExploreError('Choose the saved posts JSON file (maximum 2 MB).')
    rows=[]; old=invalid=0
    if raw.lstrip().startswith(('{','[')):
        try: obj=json.loads(raw)
        except ValueError: raise ExploreError('Invalid JSON. Choose the saved posts JSON file from your Instagram export.')
        if isinstance(obj,dict):
            groups=[obj[k] for k in ('saved_saved_media','saved_media','saved_posts') if isinstance(obj.get(k),list)]
            if not groups: raise ExploreError('This is not a saved-posts export. Choose saved_posts.json from your Instagram information.')
            records=[r for group in groups for r in group]
        elif isinstance(obj,list): records=obj
        else: raise ExploreError('This is not a saved-posts export.')
        for entry in records[:MAX_IMPORT*2]:
            if not isinstance(entry,dict): invalid+=1; continue
            values,meta=_export_values(entry)
            if not values: invalid+=1; continue
            for value in values:
                if not isinstance(value,dict): invalid+=1; continue
                href=value.get('href') or value.get('url')
                row=permalink(href)
                at=_time(value.get('timestamp') or entry.get('timestamp'))
                if not row or at is None or at>now+86400: invalid+=1; continue
                if at<now-WINDOW: old+=1; continue
                rows.append({'code':row[0],'url':row[1],'saved_at':min(at,now),'owner':_owner(entry.get('title') or entry.get('owner')),'origin':'instagram',**meta})
    else:
        for href in re.findall(r'https://[^\s,<>"]+',raw)[:MAX_IMPORT*2]:
            row=permalink(href.rstrip(').;'))
            if not row: invalid+=1; continue
            rows.append({'code':row[0],'url':row[1],'saved_at':now,'origin':'postmade'})
    unique={}
    for row in rows:
        prev=unique.get(row['code'])
        if not prev or prev['saved_at']<row['saved_at']: unique[row['code']]=row
    return sorted(unique.values(),key=lambda x:-x['saved_at'])[:MAX_IMPORT],old,invalid

def import_file(filename,data):
    if len(data)>5_000_000: raise ExploreError('Export exceeds 5 MB. Choose only Saved in Instagram or upload the saved posts JSON.')
    try:
        if filename.lower().endswith('.zip'):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                files=[f for f in archive.infolist() if f.filename.rsplit('/',1)[-1].lower() in ('saved_posts.json','saved_media.json','saved_saved_media.json')]
                if not files: raise ExploreError('No saved-posts JSON in this export. Select Saved and JSON when exporting.')
                if len(files)>10 or sum(f.file_size for f in files)>2_000_000: raise ExploreError('Saved data exceeds 2 MB; export the most recent 60 days.')
                rows=[]
                for f in files:
                    with archive.open(f) as stream:
                        obj=json.loads(stream.read(2_000_001).decode('utf-8-sig'))
                    if isinstance(obj,dict):
                        for k in ('saved_saved_media','saved_media','saved_posts'):
                            if isinstance(obj.get(k),list): rows.extend(obj[k])
                    elif isinstance(obj,list): rows.extend(obj)
                return import_saved(json.dumps(rows,ensure_ascii=False))
        return import_saved(data.decode('utf-8-sig'))
    except (UnicodeError,zipfile.BadZipFile,RuntimeError,ValueError) as e:
        if isinstance(e,ExploreError): raise
        raise ExploreError('Could not read the file. Choose the Saved posts JSON or ZIP export.')

def import_saved(raw):
    rows,old,invalid=parse_import(raw)
    added=0
    for row in rows:
        code=row['code']; previous=db.get(SAVES,code) or {}
        if not previous: added+=1
        db.put(SAVES,code,{**previous,**row,'owner':row.get('owner') or previous.get('owner') or '',
                           'saved_at':max(previous.get('saved_at') or 0,row['saved_at'])})
        db.delete(DISMISSED,code)
    if not rows and not old: raise ExploreError('No valid Instagram post links found. Export Saved posts or paste reel permalinks.')
    return {'added':added,'imported':len(rows),'older':old,'invalid':invalid,**summary()}

def saved(now=None):
    now=time.time() if now is None else now
    return sorted([r for r in db.all(SAVES) if now-WINDOW <= (r.get('saved_at') or 0) <= now+60],key=lambda r:-r['saved_at'])

def references(max_items=60):
    out=[]
    for row in saved()[:max_items]:
        p=db.get('inspo',row['code']) or {}
        out.append({**row,'owner':p.get('owner') or row.get('owner') or '',
                    'caption':(p.get('caption') or row.get('caption') or '')[:600],
                    'tags':p.get('tags') or row.get('tags') or [],
                    'thumb':p.get('thumb') or row.get('thumb')})
    return out

def summary():
    rows=references(MAX_IMPORT)
    counts={}
    for r in rows:
        if r.get('owner'): counts[r['owner']]=counts.get(r['owner'],0)+1
    return {'saved_count':len(rows),'known_count':sum(bool(r.get('caption') or r.get('tags')) for r in rows),
            'creators':[u for u,n in sorted(counts.items(), key=lambda x:(-x[1],x[0]))[:8]],
            'saved_ids':[r['code'] for r in rows],
            'dismissed_ids':[d['id'] for d in db.all(DISMISSED) if time.time()-(d.get('at') or 0)<WINDOW]}

def feedback(code,action):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,30}',code): raise ExploreError('Invalid post.')
    if action=='unsave': db.delete(SAVES,code)
    elif action=='undo': db.delete(DISMISSED,code)
    elif action in ('save','dismiss'):
        p=db.get('inspo',code)
        if not p: raise ExploreError('This post is no longer available.')
        if action=='save':
            db.put(SAVES,code,{'code':code,'url':p['url'],'owner':p.get('owner'),'saved_at':time.time(),
                              'caption':p.get('caption'),'tags':p.get('tags') or [],'thumb':p.get('thumb'),'origin':'postmade'})
            db.delete(DISMISSED,code)
        else:
            db.put(DISMISSED,code,{'at':time.time(),'owner':p.get('owner'),'caption':(p.get('caption') or '')[:300]})
    else: raise ExploreError('Unknown action.')
    return summary()

def taste_key():
    # Saved / dismissed feedback invalidates the profile; stable order prevents unnecessary AI work.
    refs=references(MAX_IMPORT)
    hidden=[d for d in db.all(DISMISSED) if time.time()-(d.get('at') or 0)<WINDOW]
    return [[r['code'],int(r['saved_at']),r.get('owner'),bool(r.get('caption'))] for r in refs],sorted(d['id'] for d in hidden)

def taste_rows():
    return [{'creator':r.get('owner'),'caption':r.get('caption'),'tags':r.get('tags'),
             'saved_days_ago':round(max(0,(time.time()-r['saved_at'])/86400),1)} for r in references(60)]

def negative_rows():
    return [{k:d.get(k) for k in ('owner','caption')} for d in db.all(DISMISSED) if time.time()-(d.get('at') or 0)<WINDOW][:20]

def auto_terms():
    d=db.get('settings','discover') or {}; t=(d.get('taste') or {}).get('terms') or []
    return [x for x in t if isinstance(x,str) and re.fullmatch(r'[a-z0-9_]{2,60}',x)][:6] or list(DEFAULT_TERMS)

def enrich_saved(apify):
    """Metadata-only batch of recently saved unknown posts, once per rolling day.
    No video or audio retrieval; regular discovery may continue if this lookup fails.
    """
    now=time.time(); st=db.get('settings',META_STATE) or {}
    if now-(st.get('tried') or 0)<86400: return 0
    todo=[r for r in references(MAX_IMPORT) if not r.get('caption') and now-(r.get('lookup_at') or 0)>7*86400][:MAX_LOOKUPS]
    if not todo: return 0
    db.put('settings',META_STATE,{'tried':now})
    by={r['code']:r for r in todo}
    for r in todo: db.update(SAVES,r['code'],lookup_at=now)
    items=apify([r['url'] for r in todo],'posts',1,budget=META_BUDGET)
    found=0
    for item in items:
        code=str(item.get('shortCode') or '')
        if code not in by or item.get('error'): continue
        db.update(SAVES,code,owner=_owner(item.get('ownerUsername')) or by[code].get('owner'),caption=str(item.get('caption') or '')[:600],
                  tags=[str(x)[:60] for x in (item.get('hashtags') or [])[:12]],metadata_at=now)
        found+=1
    return found

def lift(p):
    """How far above normal: times the maker's own median when that is known; views per follower is only a stand-in, so it never beats a measured outlier."""
    return p['x'] if p.get('x') is not None else min(p.get('vf') or 0, 2)

def rank(posts,mode='for_you'):
    """Rank actual evidence; saved creators are a preference, not the only result source."""
    now=time.time(); sig=summary(); hidden=set(sig['dismissed_ids']); bookmarked=set(sig['saved_ids'])
    creator_counts={}
    terms=set()
    for r in references(MAX_IMPORT):
        if r.get('owner'): creator_counts[r['owner']]=creator_counts.get(r['owner'],0)+1
        terms.update(str(t).lower().lstrip('#') for t in (r.get('tags') or []) if t)
    def score(p):
        age=max(0,(p.get('age_h') or 0)/24)
        reach=max(0,p.get('views') or p.get('likes') or 0)
        up=lift(p)
        if mode=='trending': return math.log10(1+reach)/(1+age/30)
        if mode=='rising': return math.log1p(up)/(1+age/14) + math.log1p(max(0,p.get('per_day') or 0))/15
        affinity=min(3,creator_counts.get(p.get('owner'),0))*0.6
        affinity+=0.35*min(3,len(terms.intersection(str(t).lower().lstrip('#') for t in (p.get('tags') or []))))
        return (p.get('fit') or 4)/2+affinity+math.log1p(up)*0.8+math.log10(1+reach)*0.6-age/25
    candidates=[p for p in posts if p['code'] not in hidden and p['code'] not in bookmarked and not p.get('pinned')]
    if mode=='for_you':
        candidates=[p for p in candidates if (p.get('views') or 0)>=10000 or lift(p)>=2 or (p.get('kind')!='reel' and (p.get('likes') or 0)>=1000)]
    if mode=='following': candidates=[p for p in candidates if p.get('followed')]
    if mode=='trending': candidates=[p for p in candidates if (p.get('views') or 0)>=10000 or (p.get('kind')!='reel' and (p.get('likes') or 0)>=1000)]
    if mode=='rising': candidates=[p for p in candidates if lift(p)>=2]   # the Outliers tab
    out=[]; owner_count={}
    for p in sorted(candidates,key=lambda p:(-score(p),p['code'])):
        owner=p.get('owner') or p['code']
        owner_count[owner]=owner_count.get(owner,0)+1
        if mode!='following' and owner_count[owner]>4: continue
        out.append(p)
    return out

FORMAT_LABELS = {
 **{k: v[0] for k, v in content_formats.STRUCTURES.items()},
 'voiceover_broll':'Voice-over + B-roll','talking_head':'Talking head','text_on_screen':'Text on screen',
 'tutorial':'Tutorial / demo','build_showcase':'Build showcase','storytelling':'Storytelling','before_after':'Before / after',
 'pov':'POV','list':'List / tips','carousel':'Carousel'
}

def format_trends(posts):
    """Recurring format evidence: require at least two distinct creators, not one popular clip."""
    groups={}
    for p in posts:
        if p.get('pinned') or (p.get('age_h') or 0)>30*24: continue
        if not ((p.get('views') or 0)>=10000 or lift(p)>=2): continue
        fmt=p.get('format')
        if fmt not in FORMAT_LABELS: continue
        groups.setdefault(fmt,[]).append(p)
    out=[]
    for fmt,rows in groups.items():
        creators={p.get('owner') for p in rows if p.get('owner')}
        if len(creators)<2: continue
        out.append({'id':fmt,'label':FORMAT_LABELS[fmt],'creators':len(creators),'reels':len(rows),'codes':[p['code'] for p in rows]})
    return sorted(out,key=lambda r:(-r['creators'],-r['reels'],r['id']))[:6]

