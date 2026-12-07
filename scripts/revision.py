#!/usr/bin/env python3
"""Controles de revisión sobre el video COMPUESTO (aprendizajes del playbook de Nate Herk, SKILL.md paso 5).
uso: python3 -I revision.py <workdir>      (después del render final de MG y subtítulos: lee Assets/MG y Assets/Subtitulos)
Arma en una sola pasada de ffmpeg una composición liviana (360×640) de toda la línea de tiempo —cámara con su reencuadre,
b-roll, subtítulos y MG, como preview.py pero sin audio ni MP4— y extrae solo los cuadros que hacen falta:
  · TIRAS en cada corte y transición: 10 cuadros antes y 10 después (fila por corte; columna 11 = primer cuadro después).
    Encuentran lo que una captura suelta no ve: un cuadro vacío, un subtítulo que salta sobre el plano equivocado, un MG que
    sale un cuadro tarde → revision/cortes_NN.jpg
  · PRIMEROS 2,5 s cuadro por cuadro (ahí se decide si la persona es real: nada sobre la boca) → revision/gancho.jpg
  · PRIMER CUADRO de cada plano de cara (cada clip y cada vuelta de una pantalla completa o b-roll) → revision/vuelta_a_cara.jpg
    En esos dos juegos se mide además si un subtítulo o MG pisa la BOCA (config.face, con el zoom del clip) → ⚠️
  · CONTRASTE detrás de cada subtítulo: compara el color del texto con lo que tiene detrás (su caja, su borde o el video: el
    percentil 75 más parecido al texto) en el centro de cada grupo. «Nunca blanco sobre claro» → ⚠️ con la relación de contraste
    (mín. 3:1 sin caja; 1,5:1 con sombra o halo, que ya separa la letra; 3:1 texto contra su caja)
Escribe revision/revision.md. Sale con 0 siempre: los ⚠️ se miran en las imágenes y se corrigen (posición, caja, color), no bloquean.
"""
import os as _o,sys as _s,subprocess as _sp
if _o.name=='nt' and __name__=='__main__' and not _s.flags.utf8_mode: _s.exit(_sp.run([_s.executable,'-X','utf8','-I',_o.path.abspath(__file__),*_s.argv[1:]]).returncode)  # Windows: acentos en UTF-8
import json,os,sys,subprocess,shutil,glob,array
W=sys.argv[1];cfg=json.load(open(os.path.join(W,'config.json')))
import atexit,time;sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)));import timing;_t0=time.time();atexit.register(lambda:timing.log(W,'Revisión (tiras, gancho, contraste)',time.time()-_t0))
EDIT=cfg['edit_dir'];SRC=cfg['src'];FPS=cfg.get('fps',30)
E=json.load(open(os.path.join(W,'edl.json')));JOBS=json.load(open(os.path.join(W,'jobs.json')));BR=json.load(open(os.path.join(W,'broll.json')))
FR={f['i']:f for f in json.load(open(os.path.join(W,'framing.json')))} if os.path.exists(os.path.join(W,'framing.json')) else {}
try: BANDS=json.load(open(os.path.join(W,'cap_bands.json')))
except Exception: BANDS={}
OW,OH=360,640;K=OW/1080;NF=E['total']
OUT=os.path.join(W,'revision');shutil.rmtree(OUT,ignore_errors=True);os.makedirs(OUT);TMP=os.path.join(OUT,'_tmp');os.makedirs(TMP)
fr=lambda x:int(round(x*FPS))
asset=lambda j:os.path.join(EDIT,'Assets','Subtitulos' if j['track']=='cap' else 'MG',j['id']+'.mov')
jobs=[j for j in JOBS if os.path.exists(asset(j))]
falt=[j['id'] for j in JOBS if not os.path.exists(asset(j))]
if falt: print(f'⚠️  faltan {len(falt)} .mov (¿render final?): {", ".join(falt[:8])}{"…" if len(falt)>8 else ""}')
fsj=[j for j in jobs if j['track']=='fs'];BRL=BR['broll']
covered=lambda t:any(j['start']<=t<j['end'] for j in fsj) or any(b.get('fx')!='pip' and b['start']<=t<b['start']+b['dur'] for b in BRL)
# ── cuadros a revisar ──
trans=sorted({c['tl_in'] for c in E['clips'][1:] if c.get('fade_in',True)}|{fr(x) for j in fsj for x in (j['start'],j['end'])}|{fr(x) for b in BRL for x in (b['start'],b['start']+b['dur'])})
trans=[t for t in trans if 0<t<NF]
_tr=[]
for t in trans:   # dos transiciones a menos de 10 cuadros salen en la misma fila
    if not _tr or t-_tr[-1]>=10: _tr.append(t)
trans=_tr
A=[(t,[k for k in range(t-10,t+10)]) for t in trans]
B=list(range(0,min(NF,fr(2.5))))
C=sorted({c['tl_in'] for c in E['clips'] if not covered(c['tl_in']/FPS+0.01)}|{min(NF-1,fr(x)+1) for j in fsj for x in [j['end']]}|{min(NF-1,fr(b['start']+b['dur'])+1) for b in BRL})
C=[k for k in C if k<NF and not covered(k/FPS+0.001)]
caps=[j for j in jobs if j['track']=='cap']
D=[]   # (frame, job, tiempo local, texto)
for j in caps:
    for g in (j['p'].get('groups') or [{'s':0,'e':j['end']-j['start'],'t':''}]):
        t=j['start']+(g['s']+g['e'])/2
        if t<j['end'] and not any(o['track']!='cap' and o['start']<=t<o['end'] for o in jobs): D.append((fr(t),j,t-j['start'],g.get('t') or g.get('text') or ' '.join(w.get('w','') for w in g.get('words',[]))))
D=[d for d in D if 0<=d[0]<NF]
SJ=sorted({k for _,ks in A for k in ks if 0<=k<NF}|set(B)|set(C)|{d[0] for d in D})
SR=sorted(set(B)|set(C));SD=sorted({d[0] for d in D})
sel=lambda ks:'+'.join(f'between(n\\,{a}\\,{b})' for a,b in _ranges(ks)) or '0'
def _ranges(ks):
    out=[]
    for k in ks:
        if out and k==out[-1][1]+1: out[-1][1]=k
        else: out.append([k,k])
    return out
# ── grafo de composición (como preview.py, en 360×640) ──
inputs=['-i',SRC];fc=[]
for c in E['clips']:
    i=c['i'];a=c['src_in']/FPS;b=c['src_out']/FPS;sc=FR.get(i,{}).get('s1',100)
    fc.append(f"[0:v]trim=start={a:.4f}:end={b:.4f},setpts=PTS-STARTPTS,fps={FPS},scale={round(OW*sc/100)//2*2}:-2,crop={OW}:{OH},setsar=1,format=yuv420p[v{i}]")
N=len(E['clips']);fc.append(''.join(f'[v{i}]' for i in range(N))+f'concat=n={N}:v=1:a=0,split=2[cam][base]')
last='base';k=1
for b in BRL:
    m=cfg['broll'][b['src']]
    if not os.path.exists(m.get('path','')): continue
    if m.get('still'):
        inputs+=['-loop','1','-t',str(b['dur']),'-i',m['path']]
        fc.append(f"[{k}:v]scale={OW}:{OH}:force_original_aspect_ratio=increase,crop={OW}:{OH},setsar=1,fps={FPS},format=yuv420p,setpts=PTS-STARTPTS+{fr(b['start'])}/{FPS}/TB[o{k}]")
    else:
        inputs+=['-i',m['path']]
        fc.append(f"[{k}:v]trim=start={b.get('sin',0)}:duration={b['dur']},setpts=PTS-STARTPTS,fps={FPS},scale={OW}:{OH}:force_original_aspect_ratio=increase,crop={OW}:{OH},setsar=1,setpts=PTS+{fr(b['start'])}/{FPS}/TB[o{k}]")
    fc.append(f"[{last}][o{k}]overlay=eof_action=pass[m{k}]");last=f'm{k}';k+=1
fc.append(f"[{last}]split=2[bg][pre]");last='pre'
order={'cap':0,'ov':1,'ov2':2,'fs':3}
for j in sorted(jobs,key=lambda j:(order[j['track']],j['start'])):
    inputs+=['-i',asset(j)];y=round((BANDS.get(j['id']) or [0])[0]*K) if j['track']=='cap' else 0
    fc.append(f"[{k}:v]scale={OW}:-2,setpts=PTS+{fr(j['start'])}/{FPS}/TB[o{k}]");fc.append(f"[{last}][o{k}]overlay=x=0:y={y}:eof_action=pass:format=auto[m{k}]");last=f'm{k}';k+=1
fc.append(f"[{last}]format=yuv420p,split=2[fa][fb]")
fc.append(f"[fa]select='{sel(SJ)}'[oj]");fc.append(f"[fb]select='{sel(SR)}',format=rgb24[or]")
fc.append(f"[cam]select='{sel(SR)}',format=rgb24[oc]");fc.append(f"[bg]select='{sel(SD)}',format=rgb24[ob]")
scp=os.path.join(TMP,'fc.txt');open(scp,'w').write(';\n'.join(fc))
RF,RC,RB=(os.path.join(TMP,x) for x in ('full.rgb','cam.rgb','bg.rgb'))
t1=time.time()
r=subprocess.run(['ffmpeg','-v','error','-y']+inputs+['-/filter_complex',scp,
    '-map','[oj]','-fps_mode','passthrough','-q:v','4',os.path.join(TMP,'j%05d.jpg'),
    '-map','[or]','-fps_mode','passthrough','-f','rawvideo',RF,'-map','[oc]','-fps_mode','passthrough','-f','rawvideo',RC,
    '-map','[ob]','-fps_mode','passthrough','-f','rawvideo',RB],capture_output=True,text=True)
if r.returncode: print(r.stderr[-1500:]);sys.exit(1)
print(f'composición: {len(SJ)} cuadros en {time.time()-t1:.0f} s')
JPG={n:os.path.join(TMP,f'j{i+1:05d}.jpg') for i,n in enumerate(SJ)}
FS=OW*OH*3
def frame(f,idx):
    with open(f,'rb') as h: h.seek(idx*FS);return h.read(FS)
black=os.path.join(TMP,'black.jpg');subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i',f'color=black:s={OW}x{OH}','-frames:v','1',black])
def sheet(frames,cols,tw,th,out):
    d=os.path.join(TMP,'s_'+os.path.basename(out));os.makedirs(d,exist_ok=True)
    for i,n in enumerate(frames): shutil.copy(JPG.get(n,black) if n is not None else black,os.path.join(d,f'{i:04d}.jpg'))
    rows=(len(frames)+cols-1)//cols
    subprocess.run(['ffmpeg','-v','error','-y','-i',os.path.join(d,'%04d.jpg'),'-vf',f'scale={tw}:{th},tile={cols}x{rows}:padding=2:color=0x222222','-frames:v','1','-q:v','3',out])
    return out
md=['# Revisión del video compuesto','',f'Composición liviana (360×640) de {NF/FPS:.1f} s · {len(trans)} cortes/transiciones · {len(D)} grupos de subtítulos medidos.','']
warn=[]
# ── tiras de cortes ──
md+=['## Tiras en cada corte (10 cuadros antes · 10 después; la columna 11 es el primer cuadro después)']
PER=5
for s in range(0,len(A),PER):
    grp=A[s:s+PER];fl=[n if 0<=n<NF else None for _,ks in grp for n in ks]
    p=sheet(fl,20,108,192,os.path.join(OUT,f'cortes_{s//PER:02d}.jpg'))
    md.append(f'- {os.path.basename(p)}: '+' · '.join(f'fila {i+1} = {t/FPS:.2f}s' for i,(t,_) in enumerate(grp)))
# ── boca: subtítulo o MG encima en los primeros 2,5 s y en el primer cuadro de cada plano de cara ──
F=cfg.get('face') or {}
def mouth(n):
    if F.get('bottom') is None: return None
    c=next((c for c in E['clips'] if c['tl_in']<=n<c['tl_out']),E['clips'][-1]);s=FR.get(c['i'],{}).get('s1',100)/100
    h=F['bottom']-F['top'];w=F['right']-F['left']
    y0,y1=F['top']+.72*h,F['top']+.95*h;x0,x1=F['left']+.3*w,F['left']+.7*w
    z=lambda v:.5+(v-.5)*s
    return [int(max(0,z(x0))*OW),int(max(0,z(y0))*OH),int(min(1,z(x1))*OW),int(min(1,z(y1))*OH)]
def tapada(n):
    bx=mouth(n)
    if not bx or covered(n/FPS+0.001): return 0
    i=SR.index(n);fa,ca=frame(RF,i),frame(RC,i);x0,y0,x1,y1=bx;tot=dif=0
    for y in range(y0,y1,2):
        for x in range(x0,x1,2):
            o=(y*OW+x)*3;tot+=1
            if abs(fa[o]-ca[o])+abs(fa[o+1]-ca[o+1])+abs(fa[o+2]-ca[o+2])>60: dif+=1
    return dif/max(1,tot)
bocaB=[(n,tapada(n)) for n in B];bocaC=[(n,tapada(n)) for n in C]
mal=[(n,v) for n,v in bocaB+bocaC if v>0.12]
sheet(B,15,144,256,os.path.join(OUT,'gancho.jpg'));sheet(C,10,144,256,os.path.join(OUT,'vuelta_a_cara.jpg'))
md+=['','## Primeros 2,5 s y vuelta a la cara','- gancho.jpg: los primeros 2,5 s cuadro por cuadro (15 por fila) · vuelta_a_cara.jpg: el primer cuadro de cada plano de cara',
     f'- boca medida con config.face y el zoom de cada clip ({"sin config.face: no se midió" if not F.get("bottom") else f"{len(bocaB)+len(bocaC)} cuadros"})']
if mal:
    for n,v in mal: warn.append(f'Algo tapa la BOCA en {n/FPS:.2f}s ({v*100:.0f} % de la zona de la boca): mover el subtítulo o el MG (ver {"gancho" if n in B else "vuelta_a_cara"}.jpg).')
# ── contraste de los subtítulos ──
def lin(c):
    c/=255;return c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4
def lum(r,g,b): return .2126*lin(r)+.7152*lin(g)+.0722*lin(b)
LUT=[lin(i) for i in range(256)]
def L(r,g,b): return .2126*LUT[r]+.7152*LUT[g]+.0722*LUT[b]
ratio=lambda a,b:(max(a,b)+.05)/(min(a,b)+.05)
def pct(v,p):
    v=sorted(v);return v[min(len(v)-1,int(p*(len(v)-1)))] if v else 0
def kmeans2(v):
    a,b=min(v),max(v)
    for _ in range(8):
        A_=[x for x in v if abs(x-a)<=abs(x-b)];B_=[x for x in v if abs(x-a)>abs(x-b)]
        if not A_ or not B_: break
        a,b=sum(A_)/len(A_),sum(B_)/len(B_)
    A_=[x for x in v if abs(x-a)<=abs(x-b)];B_=[x for x in v if abs(x-a)>abs(x-b)]
    return (a,len(A_)),(b,len(B_))
capfr={}
for j in caps:   # cuadros RGBA de cada .mov de subtítulos en los tiempos medidos (una llamada por .mov)
    ts=[(n,tl) for n,jj,tl,_ in D if jj is j]
    if not ts: continue
    raw=os.path.join(TMP,j['id']+'.rgba');lf=[min(fr(tl),fr(j['end']-j['start'])-1) for _,tl in ts]
    subprocess.run(['ffmpeg','-v','error','-y','-i',asset(j),'-vf',f"select='{sel(sorted(set(lf)))}',scale={OW}:-2,format=rgba",'-fps_mode','passthrough','-f','rawvideo',raw])
    ch=round(int(subprocess.run(['ffprobe','-v','error','-select_streams','v','-show_entries','stream=height,width','-of','csv=p=0',asset(j)],capture_output=True,text=True).stdout.split(',')[1])*K/2)*2
    data=open(raw,'rb').read();sz=OW*ch*4;order_=sorted(set(lf))
    for (n,tl),l in zip(ts,lf): capfr[(j['id'],n)]=(data[order_.index(l)*sz:(order_.index(l)+1)*sz],ch,round((BANDS.get(j['id']) or [0])[0]*K))
md+=['','## Contraste de los subtítulos (texto vs. lo que tiene detrás)']
peor=[]
for n,j,tl,txt in D:
    got=capfr.get((j['id'],n))
    if not got or len(got[0])<OW*got[1]*4: continue
    cap,ch,yo=got;bg=frame(RB,SD.index(n))
    op=[];bgL=[];area=0;back=0;xs=[];ys=[];semi=[]
    for y in range(0,ch,2):
        for x in range(0,OW,2):
            o=(y*OW+x)*4;a=cap[o+3]
            if a>=30: xs.append(x);ys.append(y)
    if not xs: continue
    x0,x1,y0,y1=min(xs),max(xs),min(ys),max(ys)
    for y in range(y0,y1+1,2):
        for x in range(x0,x1+1,2):
            o=(y*OW+x)*4;a=cap[o+3];area+=1
            if a>=150: back+=1
            if a>=200: op.append(L(cap[o],cap[o+1],cap[o+2]))
            elif a>=30: semi.append(L(cap[o],cap[o+1],cap[o+2]))
            elif a<30 and 0<=y+yo<OH:
                p=((y+yo)*OW+x)*3;bgL.append(L(bg[p],bg[p+1],bg[p+2]))
    if len(op)<20: continue
    (c1,n1),(c2,n2)=kmeans2(op);bf=back/max(1,area)
    if bf>=0.55:   # caja: el texto (cluster minoritario) contra la caja (mayoritario)
        tx,bk=(c1,c2) if n1<n2 else (c2,c1);r=ratio(tx,bk);lim=3.0;modo='caja'
    else:   # color principal del texto: el cluster más grande; si los dos son parecidos en tamaño (palabra de acento), el más claro
        tx=max(c1,c2) if min(n1,n2)>=.5*max(n1,n2) else (c1 if n1>=n2 else c2)
        sombra=len(semi)>=.3*len(op) and (sum(semi)/len(semi)<.12 if tx>.18 else sum(semi)/len(semi)>.4)   # sombra o halo oscuro (claro si el texto es oscuro)
        bl=pct(bgL,.75 if tx>.18 else .25) if bgL else (1-tx);r=ratio(tx,bl);lim=1.5 if sombra else 3.0;modo='con sombra' if sombra else 'sin caja ni sombra'
    peor.append((r,n,txt,modo,lim))
    if r<lim: warn.append(f'Subtítulo «{txt.strip()[:40]}» en {n/FPS:.2f}s: contraste {r:.1f}:1 ({modo}; mínimo {lim}:1) — texto claro sobre fondo claro o al revés: caja, borde, otro color o mover la franja.');shutil.copy(JPG[n],os.path.join(OUT,f'contraste_{n/FPS:06.2f}s.jpg'))
if peor:
    peor.sort();md.append(f'- {len(peor)} grupos medidos · el peor: {peor[0][0]:.1f}:1 en {peor[0][1]/FPS:.2f}s («{peor[0][2].strip()[:40]}», {peor[0][3]})')
md+=['','## Para corregir',*([f'- ⚠️ {w}' for w in warn] or ['- Nada: ningún subtítulo con poco contraste y nada sobre la boca. Igual MIRAR las tiras de cortes.']),'']
open(os.path.join(OUT,'revision.md'),'w').write('\n'.join(md))
shutil.rmtree(TMP,ignore_errors=True)
print('\n'.join(md));print('imágenes en',OUT)
