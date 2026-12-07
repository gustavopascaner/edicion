#!/usr/bin/env python3
"""Segunda pasada del corte: saca el AIRE que quedó (pausas) y las MULETILLAS, sobre el corte ya armado y verificado.
uso: python3 -I aire.py <workdir> [--report]      (lo llama edl.py después de align.py; necesita cut.wav, edl.json, words.json, tight.json)
Por qué: tighten.py corta sobre la energía del crudo con un umbral fijo y pausas ≥ 0,25 s; las respiraciones y los «eh…/mmm» tienen
energía (no son silencio) y Whisper no los transcribe, así que quedaban adentro del corte (GUION3 30/10/2026: una muletilla de 2 s
después de «un montón de cosas» y 8–19 pausas de 0,3–0,7 s por video). Acá se trabaja sobre el CORTE con las palabras que Whisper
oyó clip por clip (tiempos fiables a ±0,1 s, align.py):
  · PAUSA: tramo por debajo del nivel de habla (relativo: p70 − 14 dB) de ≥ config.pause_max (0,30 s) → se achica a ~0,2 s
  · VALLE: tramo bastante por debajo del habla (p70 − config.valle_db, 7 dB; suavizado 50 ms) de ≥ config.valle_min (0,40 s) que
    no llega al umbral de pausa: aire, respiración larga o ruido de sala por encima del piso. Se transcribe SOLO con Whisper (sin prompt):
    si no oye nada o solo una alucinación conocida («Gracias», «CC por…») es una pausa; si oye una palabra, no se toca. No depende de
    los tiempos por palabra: Whisper estira una palabra sobre el silencio que la sigue («prejuicios» 1,26 s en GUION3, 31/10/2026:
    quedaba 1,4 s de aire a −27 dB, 10 dB sobre el piso y 2 dB sobre el umbral de pausa, y aire.py informaba «0 pausas»)
  · MULETILLA: tramo con voz (> p70 − 12 dB) donde Whisper no oyó NINGUNA palabra, ≥ config.filler_min (0,22 s), lejos de una palabra
    del guion que falte (si falta una palabra al lado, puede ser esa palabra mal oída: no se toca)
  · PALABRA FUERA DEL GUION: lo que Whisper oyó y no está en el subtítulo (eh, este, bueno, una palabra repetida), aislado de sus
    vecinas ≥ 0,15 s (o un «eh/mmm/este» conocido) y sin palabras del guion faltando cerca
Cada hueco se pasa a tiempos del crudo y se aplica en tight.json (se parte o recorta la frase; el texto se reparte por las palabras oídas);
después edl.py vuelve a armar el corte y lo verifica. Con --report no cambia nada: informa el aire que queda (⚠️ si supera los umbrales).
PAUSA NATURAL (aprendizaje del playbook de Nate Herk): la pausa después de una coma, «:», «?» o un marcador de lista («primero,»)
se respeta hasta config.beat_max (0,45 s); si es más larga queda en config.beat (0,30 s). MULETILLA PEGADA: una muletilla que corre
sin bache hasta la palabra de al lado (nada ≥ config.filler_dip_db, 10 dB, por debajo del habla) se queda si dura < config.filler_glued_max
(0,8 s): sacarla recorta la palabra vecina y suena mordida («cortar entre frases, nunca dentro»). Las largas (el «eeeh» de 2 s) salen igual.
Sale con 3 si cambió tight.json (edl.py hace la segunda pasada), 0 si no había nada que sacar. config: "aire": false lo desactiva.
"""
import os as _o,sys as _s,subprocess as _sp
if _o.name=='nt' and __name__=='__main__' and not _s.flags.utf8_mode: _s.exit(_sp.run([_s.executable,'-X','utf8','-I',_o.path.abspath(__file__),*_s.argv[1:]]).returncode)  # Windows: acentos en UTF-8
import json,os,sys,wave,struct,math,re,unicodedata
W=sys.argv[1];REPORT='--report' in sys.argv
cfg=json.load(open(os.path.join(W,'config.json')));FPS=cfg.get('fps',30)
import atexit,time;sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)));import timing;_t0=time.time();atexit.register(lambda:timing.log(W,'Aire y muletillas',time.time()-_t0))
E=json.load(open(os.path.join(W,'edl.json')));P=json.load(open(os.path.join(W,'tight.json')))
WORDS=json.load(open(os.path.join(W,'words.json')))
try: QA=json.load(open(os.path.join(W,'qa_words.json')))
except Exception: QA=[]
PAUSE_MAX=cfg.get('pause_max',0.30);FILL_MIN=cfg.get('filler_min',0.22)
PRE=0.04;POST=cfg.get('post_pad',0.08);POST_END=cfg.get('post_pad_end',0.14);TAIL=cfg.get('tail',1.2)
PAD_PRE=cfg.get('aire_pre',0.02);PAD_POST=cfg.get('aire_post',0.04)   # márgenes de los empalmes que aire.py apretó (queda ≈ 0,1–0,15 s de aire con el redondeo a frames)
norm=lambda s:re.sub(r'[^a-z0-9ñ]','',unicodedata.normalize('NFD',s.lower().replace('ñ','\0')).encode('ascii','ignore').decode().replace('\0','ñ'))
FILLERS={'eh','ehh','ehhh','ehm','em','emm','emmm','mm','mmm','mmmm','hmm','hm','ah','ahh','ahhh','este','esteee','bueno','osea','digamos','viste','tipo','aver','a','e','o','y'}
# --- energía del corte (dB RMS, ventana 20 ms cada 10 ms) ---
w=wave.open(os.path.join(W,'cut.wav'));SR=w.getframerate();raw=w.readframes(w.getnframes());S=struct.unpack('<%dh'%(len(raw)//2),raw)
HOP=0.01;N=int(SR*HOP)
def db(i):
    seg=S[i*N:i*N+2*N]
    return 20*math.log10(max(1,math.sqrt(sum(x*x for x in seg)/len(seg)))/32768) if seg else -99
ENV=[db(i) for i in range(len(S)//N)];SRT=sorted(ENV);n=len(ENV)
SP=SRT[int(n*.7)];FL=SRT[int(n*.05)]
TH_LOW=max(FL+6,SP-14);TH_VOICE=SP-12
DUR=n*HOP
def runs(pred,minD,lo=0,hi=None):
    hi=n if hi is None else min(n,hi);st=None;out=[]
    for i in range(lo,hi+1):
        q=pred(i) if i<hi else False
        if q and st is None: st=i
        if not q and st is not None:
            if (i-st)*HOP>=minD: out.append([st*HOP,i*HOP])
            st=None
    return out
# --- palabras oídas (todas) y del guion (emparejadas) ---
heard=[x for x in WORDS if x.get('e',0)>x.get('s',0)]
matched=[x for x in heard if not x.get('x')]
cov=[False]*n   # cubierto por CUALQUIER palabra oída (las que sobran se tratan aparte)
for x in heard:
    for i in range(max(0,int(x['s']/HOP)),min(n,int(math.ceil(x['e']/HOP)))): cov[i]=True
last_voice=max([x['e'] for x in matched] or [DUR]);tail_from=min(DUR,last_voice+POST_END+0.05)   # la cola final (config.tail) se deja a propósito
falta=[x['t'] for x in QA if x.get('tipo')=='falta']
near_falta=lambda a,b:any(a-0.45<=t<=b+0.45 for t in falta)
clip_at=lambda t:next((c for c in E['clips'] if c['tl_in']/FPS<=t<c['tl_out']/FPS),E['clips'][-1] if E['clips'] else None)
def ctx(a,b):
    pv=[x['w'] for x in heard if x['e']<=a+0.05][-2:];nx=[x['w'] for x in heard if x['s']>=b-0.05][:2]
    return f"…{' '.join(pv)} | {' '.join(nx)}…"
holes=[]   # [a, b, tipo, detalle]  en segundos de la línea de tiempo
BEAT=cfg.get('beat',0.30) or 0;BEAT_MAX=cfg.get('beat_max',0.45);DIP=cfg.get('filler_dip_db',10);GLUED_MAX=cfg.get('filler_glued_max',0.8)
MARCAS={'primero','segundo','tercero','cuarto','quinto','despues','ultimo','finalmente'}
beat_ends=[]   # fin (s, línea de tiempo) de cada palabra del subtítulo que pide pausa natural
for cp in E['caps']:
    for wd in cp['words']:
        t=wd['w'].rstrip()
        if t.endswith((',',';',':','?','…')) or (norm(t) in MARCAS and not t.endswith(('.','!'))): beat_ends.append(wd['e']/FPS)
es_beat=lambda a:BEAT and any(a-0.35<=e<=a+0.3 for e in beat_ends)   # la pausa medida arranca después de la cola de la palabra
BEATS=[];PEGADAS=[]
def bache(t0,t1):   # ¿hay un bache real (≥ DIP dB bajo el habla) entre t0 y t1? sin bache la muletilla está pegada a la palabra
    return min(ENV[max(0,int(t0/HOP)):max(int(t0/HOP)+1,min(n,int(math.ceil(t1/HOP))))] or [-99])<=SP-DIP
# 1 · pausas largas → dejar KEEP de aire en el medio (más los márgenes que agrega edl.py: ≈ 0,2 s en total)
pauses=runs(lambda i:ENV[i]<=TH_LOW,PAUSE_MAX,0,int(tail_from/HOP))
for a,b in pauses:
    if es_beat(a):
        if b-a<=BEAT_MAX: BEATS.append((a,b));continue
        holes.append([a+BEAT-0.1,b-0.02,'pausa',f'{b-a:.2f} s · natural → {BEAT:.2f} s']);continue
    holes.append([a+0.02,b-0.02,'pausa',f'{b-a:.2f} s'])   # edl.py vuelve a poner sus márgenes (≈ 0,12 s) al rearmar: queda ≈ 0,2 s de aire
# 1b · valles: por debajo del habla pero sobre el umbral de pausa (aire, ruido de sala) → solo si Whisper, oyendo ese tramo SOLO, no oye nada
VALLE_DB=cfg.get('valle_db',7);VALLE_MIN=cfg.get('valle_min',0.40)
SM=[sum(ENV[max(0,i-2):i+3])/len(ENV[max(0,i-2):i+3]) for i in range(n)]
HALLU={norm(x) for x in ('Gracias','¡Gracias!','Gracias por ver el video','CC por Antarctica Films Argentina','Subtítulos realizados por la comunidad de Amara.org','Suscríbete al canal','Subtítulos por la comunidad de Amara.org')}
VACIO={'eh','ehh','ehhh','ehm','em','emm','mm','mmm','mmmm','hmm','hm','ah','ahh','ahhh'}   # sin «y», «a», «o»: en un valle pueden ser palabras de verdad
CTX=0.8   # contexto a cada lado para la prueba con/sin
def _oye(f):
    import subprocess,whisperlib as WL
    if WL.liviano(W): return WL.text(f,W)
    cli=os.environ.get('WHISPER_CLI') or __import__('shutil').which('whisper-cli') or os.path.join(os.environ.get('LOCALAPPDATA',''),'whisper-cpp','whisper-cli.exe')
    return ' '.join(subprocess.run([cli,'-m',os.path.expanduser('~/.cache/whisper-cpp/ggml-large-v3-turbo.bin'),'-f',f,'-l','es','-np','-nt'],capture_output=True,text=True).stdout.split())
def _palabras(t):
    t=re.sub(r'\[[^\]]*\]|\([^)]*\)','',t)   # [música], (risas)
    w=[norm(x) for x in t.split() if norm(x)]
    return [] if norm(t) in HALLU else [x for x in w if x not in VACIO]
def _sobra(a,b):
    """¿El tramo [a,b] del corte es aire? Se transcribe con contexto CON y SIN el tramo: si al sacarlo no se pierde ninguna palabra, sobra.
    (Whisper sobre el tramo solo no sirve: a una palabra dicha bajito le dice «¿Qué?», y al ruido también: GUION3 «existen» a −25 dB.)"""
    import subprocess,difflib
    l0,r1=max(0,a-CTX),min(DUR,b+CTX);cw=os.path.join(W,'cut.wav');f1,f2=os.path.join(W,'t.wav'),os.path.join(W,'t2.wav')
    subprocess.run(['ffmpeg','-v','error','-y','-ss',f'{l0:.3f}','-to',f'{r1:.3f}','-i',cw,f1])
    subprocess.run(['ffmpeg','-v','error','-y','-i',cw,'-filter_complex',f'[0]atrim={l0:.3f}:{a:.3f},asetpts=PTS-STARTPTS[x];[0]atrim={b:.3f}:{r1:.3f},asetpts=PTS-STARTPTS[y];[x][y]concat=n=2:v=0:a=1',f2])
    t1,t2=_oye(f1),_oye(f2);w1,w2=_palabras(t1),_palabras(t2)
    perdidas=[x for op,i0,i1,_,_ in difflib.SequenceMatcher(None,w1,w2).get_opcodes() if op in('delete','replace') for x in w1[i0:i1]]
    return not perdidas,t1,t2,perdidas
valles=[];VDESC=[]
try: PROT=json.load(open(os.path.join(W,'aire_protect.json')))   # valles que edl.py devolvió porque al sacarlos align.py dejó de oír una palabra
except Exception: PROT=[]
_src=lambda t:(lambda c:c['src_in']/FPS+(t-c['tl_in']/FPS))(clip_at(t))
for a,b in runs(lambda i:SM[i]<=SP-VALLE_DB,VALLE_MIN,0,int(tail_from/HOP)):
    if sum(max(0,min(b,pb)-max(a,pa)) for pa,pb in pauses)>=0.8*(b-a): continue   # ya es (casi todo) una pausa
    sa,sb=_src(a),_src(b-0.001)
    if any(p0<sb+0.1 and p1>sa-0.1 for p0,p1 in PROT): VDESC.append(f'- valle {a:.2f}s ({b-a:.2f} s) se queda: protegido (sacarlo se comía una palabra según align.py)');continue
    if es_beat(a):
        if b-a<=BEAT_MAX: BEATS.append((a,b));continue
        a=a+BEAT-0.12
    ok,t1,t2,perd=_sobra(a,b);pk=max(ENV[int(a/HOP):int(b/HOP)] or [-99])
    if not ok: VDESC.append(f'- valle {a:.2f}s ({b-a:.2f} s, máx {pk:.0f} dB) se queda: sin él se pierde «{" ".join(perd)}» (con: «{t1}» · sin: «{t2}»)');continue
    valles.append((a,b));holes.append([a+0.02,b-0.02,'pausa',f'valle {b-a:.2f} s · máx {pk:.0f} dB · sin él Whisper oye lo mismo'])
# 2 · voz sin ninguna palabra (muletilla, risa, chasquido, respiración fuerte)
for a,b in runs(lambda i:ENV[i]>TH_LOW and not cov[i],FILL_MIN):   # tramo sin palabra por encima del nivel de pausa (incluye la zona gris entre dos «eh»)
    pk=max(ENV[int(a/HOP):int(b/HOP)] or [-99])
    if pk<=TH_VOICE or near_falta(a,b): continue   # sin pico de voz = cola/ruido (lo trata la regla de pausas); con una palabra del guion faltando al lado, no se toca
    i0=int(a/HOP);i1=int(b/HOP)   # extender hacia el silencio vecino no cubierto (hasta 60 ms), sin pisar palabras
    while i0>0 and not cov[i0-1] and (a-i0*HOP)<0.06: i0-=1
    while i1<n and not cov[i1] and (i1*HOP-b)<0.06: i1+=1
    h0,h1=i0*HOP,i1*HOP
    gl=(i0>0 and cov[i0-1] and not bache(i0*HOP,(i0+16)*HOP)) or (i1<n and cov[i1] and not bache((i1-16)*HOP,i1*HOP))
    if gl and b-a<GLUED_MAX: PEGADAS.append((a,b,f'voz sin palabra {b-a:.2f} s'));continue   # pegada a una palabra: cortarla la recorta
    if i0>0 and cov[i0-1]:   # pega a una palabra sin pausa en el medio (los tiempos de Whisper son ±0,1 s): cortar en el punto más callado de los
        j=min(range(i0+2,min(i1,i0+16)),key=lambda k:ENV[k],default=i0+5);h0=j*HOP   # 150 ms siguientes (la transición «s → eh» suele tener un bache)
    if i1<n and cov[i1]:
        j=min(range(max(i0,i1-16),i1-2),key=lambda k:ENV[k],default=i1-5);h1=j*HOP
    if h1-h0>=0.1: holes.append([h0,h1,'muletilla',f'voz sin palabra {b-a:.2f} s · pico {pk:.0f} dB'])
# 3 · palabras oídas que no están en el guion (eh, este, bueno, repetidas) → grupos consecutivos del mismo clip
k=0
while k<len(heard):
    if not heard[k].get('x'): k+=1;continue
    g=[heard[k]];k+=1
    while k<len(heard) and heard[k].get('x') and heard[k]['clip']==g[0]['clip'] and heard[k]['s']-g[-1]['e']<0.3: g.append(heard[k]);k+=1
    a,b=g[0]['s'],g[-1]['e'];c=g[0]['clip']
    if near_falta(a,b) or b-a<0.1: continue
    pv=[x for x in matched if x['clip']==c and x['e']<=a+0.02];nx=[x for x in matched if x['clip']==c and x['s']>=b-0.02]
    gp=a-pv[-1]['e'] if pv else None;gn=nx[0]['s']-b if nx else None
    thr=0.05 if all(norm(x['w']) in FILLERS for x in g) else 0.15   # «eh/este/bueno» conocidos: alcanza con no pisar a las vecinas; lo demás, bien aislado
    if (gp is not None and gp<thr) or (gn is not None and gn<thr): continue
    if (gp is not None and gp<0.15 and not bache(pv[-1]['e'],a)) or (gn is not None and gn<0.15 and not bache(b,nx[0]['s'])):
        if b-a<GLUED_MAX: PEGADAS.append((a,b,'«'+' '.join(x['w'] for x in g)+'»'));continue
    lo=pv[-1]['e'] if pv else a-0.03;hi=nx[0]['s'] if nx else b+0.03
    holes.append([max(lo,a-0.03),min(hi,b+0.03),'fuera de guion','«'+' '.join(x['w'] for x in g)+'»'])
holes=[h for h in holes if h[1]-h[0]>=0.06];holes.sort()
merged=[]
for h in holes:
    if merged and h[0]<=merged[-1][1]+0.02: merged[-1][1]=max(merged[-1][1],h[1]);merged[-1][2]=merged[-1][2] if merged[-1][2]==h[2] else merged[-1][2]+'+'+h[2]
    else: merged.append(list(h))
holes=merged
# --- informe ---
tot=sum(h[1]-h[0] for h in holes)
md0=[f'- pausa natural de {b-a:.2f} s en {a:.2f}s {ctx(a,b)} (después de coma / marcador): se queda' for a,b in BEATS]+[f'- muletilla pegada en {a:.2f}s ({d}) {ctx(a,b)}: se queda (sacarla recorta la palabra vecina)' for a,b,d in PEGADAS]
md=['# Aire y muletillas',f'nivel de habla (p70) {SP:.0f} dB · pausa ≤ {TH_LOW:.0f} dB · valle ≤ {SP-VALLE_DB:.0f} dB (confirmado con Whisper) · voz > {TH_VOICE:.0f} dB · pausas de ≥ {PAUSE_MAX:.2f} s: {len(pauses)} · valles: {len(valles)} · huecos: {len(holes)} ({tot:.2f} s)','']
if VDESC and not REPORT: md+=['## Valles que se quedan (sacarlos se come una palabra)']+VDESC+['']
if md0: md+=['## Se quedan a propósito (cortar entre frases, nunca dentro)']+md0+['']
if REPORT:
    rest_p=sorted([(a,b) for a,b in pauses if (a,b) not in BEATS]+valles);rest_f=[h for h in holes if h[2]!='pausa']
    md+=['## Lo que queda después de la segunda pasada']+[f'- ⚠️ pausa de {b-a:.2f} s en {a:.2f}s {ctx(a,b)}' for a,b in rest_p]+[f'- ⚠️ {h[2]} en {h[0]:.2f}s ({h[3]}) {ctx(h[0],h[1])}' for h in rest_f]
    if not rest_p and not rest_f: md.append('- sin pausas de ≥ %.2f s ni muletillas detectables ✓'%PAUSE_MAX)
    prev=open(os.path.join(W,'aire.md')).read() if os.path.exists(os.path.join(W,'aire.md')) and '## Lo que queda' not in open(os.path.join(W,'aire.md')).read() else ''
    open(os.path.join(W,'aire.md'),'w').write(prev+('\n' if prev else '')+'\n'.join(md[2:] if prev else md)+'\n')   # la tabla de huecos de la primera pasada + lo que queda
    if BEATS or PEGADAS: print(f'  se quedan a propósito: {len(BEATS)} pausa(s) natural(es) · {len(PEGADAS)} muletilla(s) pegada(s)')
    print(f'aire restante: {len(rest_p)} pausa(s) de ≥ {PAUSE_MAX:.2f} s · {len(rest_f)} muletilla(s)/fuera de guion (umbral habla {SP:.0f} dB)')
    for a,b in rest_p: print(f'  ⚠️  pausa de {b-a:.2f} s en {a:.2f}s {ctx(a,b)} → check.py en el crudo y, si es real, bajar pause_max o tocar segs.json')
    for h in rest_f: print(f'  ⚠️  {h[2]} en {h[0]:.2f}s ({h[3]}) {ctx(h[0],h[1])} → confirmar con check.py')
    sys.exit(0)
md+=['| en el corte | dur | tipo | detalle | contexto | en el crudo |','|---|---|---|---|---|---|']
# --- aplicar en tight.json: hueco de la línea de tiempo → tramo del crudo → recortar / partir la frase ---
def to_src(t,c): return c['src_in']/FPS+(t-c['tl_in']/FPS)
caps_pi={}
for cp in E['caps']:
    for wd in cp['words']: caps_pi.setdefault(cp.get('pi'),[]).append(wd)
pieces=[dict(p,_k=i) for i,p in enumerate(P)]   # _k = índice original (para el texto)
def split_text(p,s0,s1,c):
    """Reparte el texto de la frase p entre lo que queda antes y después del hueco: cada lado se transcribe SOLO (en el crudo) y las
    palabras del guion se emparejan con lo oído (WL.assign, como tighten.py). Los tiempos por palabra del corte no sirven para esto:
    Whisper estira la palabra sobre el silencio y caía del lado equivocado (GUION3: «existen» y «significa» quedaban a la izquierda
    de un valle que en realidad las precedía, y align.py bloqueaba el corte)."""
    import subprocess,whisperlib as WL
    words=p['t'].split();rs=[[p['a'],s0],[s1,p['b']]];hs=[]
    for a,b in rs:
        f=os.path.join(W,'t.wav');subprocess.run(['ffmpeg','-v','error','-y','-ss',f'{max(0,a-0.03):.3f}','-to',f'{b+0.03:.3f}','-i',os.path.join(W,'audio16k.wav'),f])
        hs.append(_oye(f) if b-a>=0.12 else '')
    ws=[dict(t=t,a=r[0]+0.001) for r,h in zip(rs,hs) for t in h.split()]
    if ws:
        l,r=WL.assign(ws,rs,p['t'])
        if l.split()+r.split()==words: return l,r
    wds=caps_pi.get(p['_k'],[])   # sin nada oído: por los tiempos del corte, como antes
    if len(wds)!=len(words) or not wds: return None
    left=[wd for wd,x in zip(words,wds) if to_src(x['s']/FPS,c)<(s0+s1)/2]
    return ' '.join(left),' '.join(words[len(left):])
changed=0;VSRC=[]
for h0,h1,tipo,det in holes:
    for c in E['clips']:
        ca,cb=c['tl_in']/FPS,c['tl_out']/FPS
        a,b=max(h0,ca),min(h1,cb)
        if b-a<0.04: continue
        s0,s1=to_src(a,c),to_src(b,c)
        if det.startswith('valle'): VSRC.append([round(s0,3),round(s1,3)])
        md.append(f'| {h0:.2f}s | {h1-h0:.2f} | {tipo} | {det} | {ctx(h0,h1)} | {s0:.2f}–{s1:.2f}s |')
        for pi in c.get('pieces',[]):
            p=next((q for q in pieces if q['_k']==pi and not q.get('_drop')),None)
            if p is None: continue
            pa,pb=p['a'],p['b']
            if tipo.startswith('pausa') and 'natural' in det and (pb-0.01<=s0<=pb+POST_END+0.08+BEAT or pa-PRE-0.08<=s1<=pa+0.01):   # pausa natural larga en el empalme:
                if s0>=pb-0.01:                                                                                                  # se achica el margen solo lo que sobra
                    nv=round(max(PAD_POST,(BEAT-0.1)-(h1-h0-0.08)),3)
                    if p.get('post',9)>nv: p['post']=nv;changed+=1
                continue
            if tipo.startswith('pausa'):   # el aire de un empalme vive en los márgenes que agrega edl.py (0,04 antes / 0,08–0,14 después) + redondeo:
                if pb-0.01<=s0<=pb+POST_END+0.08 and s1>=pb:
                    if p.get('post',9)>PAD_POST: p['post']=PAD_POST;changed+=1
                    continue    # la pausa arranca en la cola de esta frase → margen mínimo
                if pa-PRE-0.08<=s1<=pa+0.01 and s0<=pa:
                    if p.get('pre',9)>PAD_PRE: p['pre']=PAD_PRE;changed+=1
                    continue           # la pausa termina en el arranque de esta frase
            if s1<=pa+0.01 or s0>=pb-0.01: continue
            if s0<=pa+0.01 and s1>=pb-0.01:   # el hueco tapa la frase entera: solo si no tiene palabras del guion oídas adentro
                if not any(to_src(x['s']/FPS,c)>=pa-0.05 and to_src(x['s']/FPS,c)<=pb+0.05 for x in matched if x['clip']==c['i']): p['_drop']=True;changed+=1
                continue
            if s0<=pa+0.01: p['a']=round(s1,3);p['pre']=PAD_PRE;changed+=1;continue    # recorta el arranque
            if s1>=pb-0.01: p['b']=round(s0,3);p['post']=PAD_POST;changed+=1;continue    # recorta la cola
            st=split_text(p,s0,s1,c)
            if st is None: continue
            l,r=st
            if l and r:
                new=dict(p,a=round(s1,3),t=r,_k=p['_k'],pre=PAD_PRE);new.pop('post',None);p['b']=round(s0,3);p['t']=l;p['post']=PAD_POST
                pieces.insert(pieces.index(p)+1,new);changed+=1
            elif l: p['b']=round(s0,3);p['post']=PAD_POST;changed+=1    # lo que sigue al hueco no tiene palabras del guion → se va
            elif r: p['a']=round(s1,3);p['pre']=PAD_PRE;changed+=1
def _heard_src(p):   # tiempos en el crudo donde se oyeron las palabras del guion de la frase p
    wds=caps_pi.get(p['_k'],[]);c=next((c for c in E['clips'] if p['_k'] in c.get('pieces',[])),None)
    return [to_src(x['s']/FPS,c) for x in wds if x.get('real')] if c else []
live=[p for p in pieces if not p.get('_drop') and p['b']-p['a']>=0.08]
for p in list(live):
    hs=_heard_src(p)
    if not hs or any(p['a']-0.08<=t<=p['b']+0.08 for t in hs): continue   # alguna de sus palabras suena adentro: está bien
    q=next((q for q in live if q is not p and q['seg']==p['seg'] and sum(q['a']-0.08<=t<=q['b']+0.08 for t in hs)>=len(hs)/2),None)
    if q is None: continue
    if q['a']<p['a']: q['t']=(q['t']+' '+p['t']).strip()
    else: q['t']=(p['t']+' '+q['t']).strip()
    p['_drop']=True;changed+=1;md.append(f'| — | {p["b"]-p["a"]:.2f} | texto huérfano | «{p["t"]}» se oye en otra frase: pasa allí y la región sale | | {p["a"]:.2f}–{p["b"]:.2f}s |')
out=[]
for p in pieces:
    if p.get('_drop') or p['b']-p['a']<0.08: continue
    out.append(dict(seg=p['seg'],a=p['a'],b=p['b'],t=p['t'],**{k:p[k] for k in('pre','post') if k in p}))
open(os.path.join(W,'aire.md'),'w').write('\n'.join(md)+'\n')
json.dump(VSRC if changed else [],open(os.path.join(W,'aire_valles.json'),'w'))   # edl.py los devuelve si la segunda pasada pierde una palabra al lado
if not changed:
    print(f'aire: nada que sacar (pausas de ≥ {PAUSE_MAX:.2f} s: 0 · valles: 0 · muletillas: 0 · umbral habla {SP:.0f} dB)');sys.exit(0)
import shutil;shutil.copy(os.path.join(W,'tight.json'),os.path.join(W,'tight_pre_aire.json'))
json.dump(out,open(os.path.join(W,'tight.json'),'w'),ensure_ascii=False,indent=1)
print(f'aire: {len(holes)} hueco(s), {tot:.2f} s sacados ('+' · '.join(f'{t}: {sum(1 for h in holes if h[2]==t)}' for t in dict.fromkeys(h[2] for h in holes))+f') → tight.json ({len(P)} → {len(out)} frases); el corte se vuelve a armar')
for h0,h1,tipo,det in holes: print(f'  − {h0:7.2f}s {h1-h0:.2f}s {tipo:14s} {det}  {ctx(h0,h1)}')
sys.exit(3)
