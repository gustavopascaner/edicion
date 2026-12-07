#!/usr/bin/env python3
"""Biblioteca local de Envato (música y b-roll ya licenciados y bajados, ver indice.csv).
La usa envato.py: `search` busca acá por defecto; `--envato` busca en Envato Elements.
Ruta: $BIBLIOTECA_ENVATO o ~/Documents/Mister Robot/Biblioteca Envato. Mismo archivo en /edicion y /motion."""
import csv,json,os,re,shutil,subprocess,time
LIB=os.path.expanduser(os.environ.get('BIBLIOTECA_ENVATO','~/Documents/Mister Robot/Biblioteca Envato'))
IDX=os.path.join(LIB,'indice.csv');CACHE=os.path.expanduser('~/.cache/biblioteca_envato_probe.json')
STOP=set('a an and the of in on at to with for from by or is are its it this that de la el los las y en con para por un una del al se sin'.split())
# mood de Envato → categorías de música de la biblioteca (los temas bajados en bloque no tienen mood)
MOOD_CAT={'upbeat':['energica'],'happy':['energica','divertida','corporativa'],'funny':['divertida'],'chill':['lofi-chill'],
          'relaxing':['ambiente-calma','piano','lofi-chill'],'inspiring':['piano','corporativa','acustica','emotiva'],
          'dramatic':['emotiva','tension-emotiva'],'sad':['emotiva','tension-emotiva'],'dark':['tension','tension-emotiva'],
          'epic':['emotiva','energica'],'romantic':['piano','acustica'],'angry':['tension']}
MOOD_ALIAS={'calm':'relaxing','calma':'relaxing','peaceful':'relaxing','soft':'relaxing','warm':'inspiring','hopeful':'inspiring','uplifting':'inspiring',
            'motivational':'inspiring','emotional':'dramatic','energetic':'upbeat','positive':'happy','playful':'funny','lofi':'chill','tense':'dark','suspense':'dark','powerful':'epic'}
GENRE_CAT={'latin':['latina'],'lofi':['lofi-chill'],'corporate':['corporativa'],'ambient':['ambiente-calma'],'cinematic':['emotiva','tension'],'acoustic':['acustica'],'piano':['piano']}
words=lambda s:[w for w in re.findall(r'[a-z0-9áéíóúñ]+',(s or '').lower()) if len(w)>2 and w not in STOP]
TIPO={'video':'Video','music':'Musica'}

def rows():
    if not os.path.exists(IDX): raise SystemExit(f'No encuentro la biblioteca: {IDX} (definir BIBLIOTECA_ENVATO)')
    return list(csv.DictReader(open(IDX,encoding='utf-8')))
def _cache():
    try: return json.load(open(CACHE))
    except Exception: return {}
def probe(path,probe_fn,cache):
    k=f'{path}|{os.path.getsize(path)}'
    if k not in cache: cache[k]=probe_fn(path)
    return dict(cache[k])
def _tempo_bucket(t):
    m=re.search(r'\d+',t or '');return None if not m else int(m.group())
def score(r,terms,o):
    tw=words(terms);en=set(words(r['titulo']+' '+r['busqueda']));es=set(words(r['etiquetas']+' '+r['categoria'].replace('-',' ')+' '+os.path.basename(r['archivo']).replace('_',' ').replace('-',' ')))
    s=0.0
    for w in tw:
        if w in en: s+=2
        elif any(x.startswith(w) or w.startswith(x) for x in en if len(x)>3 and len(w)>3): s+=1.2
        if w in es: s+=1.5
        elif any(x.startswith(w) or w.startswith(x) for x in es if len(x)>3 and len(w)>3): s+=1
    if r['tipo']=='Musica':
        mood=(o.get('mood') or '').lower().strip();mood=MOOD_ALIAS.get(mood,mood)
        if mood:
            if r['mood'].lower()==mood: s+=3
            elif r['categoria'] in MOOD_CAT.get(mood,[]): s+=2
        g=(o.get('genre') or '').lower()
        if g and r['categoria'] in GENRE_CAT.get(g,[g]): s+=2
        bt=_tempo_bucket(o.get('tempo'));br=_tempo_bucket(r['tempo'])
        if o.get('tempo') and r['tempo'] and (r['tempo'].lower().startswith(o['tempo'].lower()[:4]) or (bt and br and abs(bt-br)<20)): s+=1.5
    return s

def find(kind,terms,o,probe_fn):
    """Candidatos de la biblioteca, mejor puntaje primero (a igual puntaje, el menos usado)."""
    n=int(o.get('n',8 if kind=='video' else 6));cache=_cache();out=[]
    cands=[(score(r,terms,o),r) for r in rows() if r['tipo']==TIPO[kind]]
    cands=[x for x in cands if x[0]>0];cands.sort(key=lambda x:(-x[0],int(x[1]['usos'] or 0),x[1]['titulo']))
    for s,r in cands:
        p=os.path.join(LIB,r['archivo'])
        if not os.path.isfile(p): continue
        try: q=probe(p,probe_fn,cache)
        except Exception: continue
        if kind=='video':
            if o.get('vertical') and not q.get('h',0)>q.get('w',1): continue
            if 'min' in o and q['dur']<float(o['min']): continue
            if 'max' in o and q['dur']>float(o['max'])*1.5: continue
        out.append(dict(n=len(out)+1,title=r['titulo'].strip(),author='biblioteca/'+r['categoria'],item_url=r['url_envato'],preview=p,lib=r['archivo'],
                        usos=int(r['usos'] or 0),score=round(s,1),categoria=r['categoria'],**q))
        if len(out)>=n: break
    os.makedirs(os.path.dirname(CACHE),exist_ok=True);json.dump(cache,open(CACHE,'w'))
    return out

def take(it,dst_dir,key,slug):
    """Copia (clon APFS, no ocupa lugar) el archivo de la biblioteca a Assets/Envato y suma un uso en indice.csv."""
    os.makedirs(dst_dir,exist_ok=True);src=it['preview']
    out=os.path.join(dst_dir,f"{key}_{slug(it['title'])}{os.path.splitext(src)[1].lower()}")
    if os.path.exists(out): os.remove(out)
    if subprocess.run(['cp','-c',src,out],capture_output=True).returncode!=0: shutil.copyfile(src,out)
    rs=rows();f=list(rs[0].keys())
    for r in rs:
        if r['archivo']==it['lib']: r['usos']=str(int(r['usos'] or 0)+1)
    tmp=IDX+'.tmp'
    with open(tmp,'w',newline='',encoding='utf-8') as fh: w=csv.DictWriter(fh,fieldnames=f);w.writeheader();w.writerows(rs)
    os.replace(tmp,IDX);return out
