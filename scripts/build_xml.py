#!/usr/bin/env python3
"""Paso 6: XML FCP7 (xmeml v4) para Premiere y para DaVinci Resolve. uso: python3 -I build_xml.py <workdir>
Pistas: V1 video (alterna push-in 100→106% / punch-in 118%) · V2 b-roll · V3 subtítulos · V4 ov · V5 ov2 · V6 fs
        A1 diálogo · A2+ SFX/música.  Todo con rutas absolutas (file://localhost/...).
config.nle = ["resolve"] (default; ["premiere","resolve"] para sumar Premiere) → <NAME>_v<N>_resolve.xml
Resolve no lee bien los keyframes de Audio Levels ni los timebase fraccionarios (23.976): su XML lleva
  · SFX y música YA procesados (recorte, nivel y fades grabados en Assets/Audio_Resolve/*.wav, a nivel 1.0)
  · voz: crossfade de 2 fotogramas en cada corte real (en vez del fade de 1 fotograma por keyframes)
  · rate de cada archivo como timebase entero + ntsc (23.976 → 24 NTSC)
"""
import os as _o,sys as _s,subprocess as _sp
if _o.name=='nt' and __name__=='__main__' and not _s.flags.utf8_mode: _s.exit(_sp.run([_s.executable,'-X','utf8','-I',_o.path.abspath(__file__),*_s.argv[1:]]).returncode)  # Windows: acentos en UTF-8
import json,os,re,shutil,sys,subprocess,time,urllib.parse
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)));import timing;T0=time.time()
from xml.sax.saxutils import escape
W=sys.argv[1];cfg=json.load(open(os.path.join(W,'config.json')))
_pend=[k for k,b in list((cfg.get('broll') or {}).items())+[('music',cfg.get('music'))] if isinstance(b,dict) and not b.get('path') and b.get('envato')]
if _pend: sys.exit(f"⚠️  Envato sin descargar: {', '.join(_pend)} → licenciar/descargar y correr envato.py collect (o use --preview)")
EDIT=cfg['edit_dir'];SRC=cfg['src'];FPS=cfg.get('fps',30);NAME=cfg['name'];VER=cfg.get('version',1)
NLE=cfg.get('nle') or ['resolve'];NLE=[NLE] if isinstance(NLE,str) else NLE
edl=json.load(open(os.path.join(W,'edl.json')));jobs=json.load(open(os.path.join(W,'jobs.json')));br=json.load(open(os.path.join(W,'broll.json')))
RATE=f'<rate><timebase>{FPS}</timebase><ntsc>FALSE</ntsc></rate>'
RES=False   # True mientras se arma el XML de Resolve
def rate_el(r):
    # Premiere acepta <timebase>23.976</timebase>; Resolve quiere timebase entero + ntsc (23.976 → 24 NTSC, 29.97 → 30 NTSC)
    if RES:
        nt=abs(r-round(r))>1e-3;return f'<rate><timebase>{int(round(r))}</timebase><ntsc>{"TRUE" if nt else "FALSE"}</ntsc></rate>'
    return f'<rate><timebase>{r}</timebase><ntsc>FALSE</ntsc></rate>'
def url(p):   # macOS: file://localhost/Users/... · Windows: file://localhost/C%3a/Users/...
    p=os.path.abspath(p).replace('\\','/')
    if re.match(r'^[A-Za-z]:/',p): p='/'+p
    return 'file://localhost'+urllib.parse.quote(p,safe='/')
def fr(x): return int(round(x*FPS))
def probe_frames(p): return int(round(float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',p],capture_output=True,text=True).stdout)*FPS))
SRC_FRAMES=probe_frames(SRC)
uid=[0]
def nid(p): uid[0]+=1; return f'{p}-{uid[0]}'
def file_tc(path,tb):
    # timecode de arranque embebido (Envato/cámaras lo traen, ej. 00:03:34:15). Premiere lo ignora; DaVinci lo lee y,
    # si el XML dice 00:00:00:00, marca "sin superposición de códigos de tiempo" y deja el clip mal vinculado.
    try:
        o=subprocess.run(['ffprobe','-v','error','-show_entries','stream_tags=timecode:format_tags=timecode','-of','csv=p=0',path],capture_output=True,text=True).stdout
        m=re.search(r'(\d\d):(\d\d):(\d\d)[:;](\d\d)',o)
        if m:
            h,mi,se,fx=map(int,m.groups())
            return f'{h:02d}:{mi:02d}:{se:02d}:{fx:02d}',((h*60+mi)*60+se)*int(round(tb) if RES else tb)+fx
    except Exception: pass
    return '00:00:00:00',0
done=set()
def file_el(fid,path,frames,video=True,audio=False,w=1080,h=1920,ch=2,rate=None):
    if fid in done: return f'<file id="{fid}"/>'
    done.add(fid);m='<media>'
    if video: m+=f'<video><samplecharacteristics>{RATE}<width>{w}</width><height>{h}</height><anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics></video>'
    if audio: m+=f'<audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics><channelcount>{ch}</channelcount></audio>'
    m+='</media>';FR=rate_el(rate) if rate else RATE
    tcs,tcf=file_tc(path,rate or FPS)
    return (f'<file id="{fid}"><name>{escape(os.path.basename(path))}</name><pathurl>{url(path)}</pathurl>{FR}<duration>{frames}</duration>'
            f'<timecode>{FR}<string>{tcs}</string><frame>{tcf}</frame><displayformat>NDF</displayformat></timecode>{m}</file>')
def motion(scale,kf=None):
    v=f'<value>{scale}</value>'+(''.join(f'<keyframe><when>{w}</when><value>{s}</value></keyframe>' for w,s in kf) if kf else '')
    return ('<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion</effectcategory><effecttype>motion</effecttype><mediatype>video</mediatype>'
            f'<parameter authoringApp="PremierePro"><parameterid>scale</parameterid><name>Scale</name><valuemin>0</valuemin><valuemax>1000</valuemax>{v}</parameter></effect></filter>')
def level(g):
    return ('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype><mediatype>audio</mediatype>'
            f'<parameter><parameterid>level</parameterid><name>Level</name><valuemin>0.00001</valuemin><valuemax>31.6228</valuemax><value>{g}</value></parameter></effect></filter>')
def level_kf(g,cin,cout,fi,fo,vmin=0.00001):
    # fade de 1 fotograma (33 ms) SOLO en cortes reales, dentro del margen de silencio que deja edl.py: saca el clic del empalme sin tocar la voz
    pts=[(cin,vmin if fi else g)]+([(cin+1,g)] if fi and cout-cin>3 else [])+([(cout-1,g)] if fo and cout-cin>3 else [])+[(cout,vmin if fo else g)]
    return ('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype><mediatype>audio</mediatype>'
            f'<parameter><parameterid>level</parameterid><name>Level</name><valuemin>0.00001</valuemin><valuemax>31.6228</valuemax><value>{g}</value>'
            +''.join(f'<keyframe><when>{w}</when><value>{v}</value></keyframe>' for w,v in pts)+'</parameter></effect></filter>')
def xfade(t):
    # Resolve: crossfade de 2 fotogramas centrado en el corte (usa 1 fotograma de cola de cada lado, que build verifica en silencio)
    return (f'<transitionitem>{RATE}<start>{t-1}</start><end>{t+1}</end><alignment>center</alignment>'
            '<effect><name>Cross Fade (0dB)</name><effectid>KGAudioTransCrossFade0dB</effectid><effectcategory>audiotransition</effectcategory>'
            '<effecttype>transition</effecttype><mediatype>audio</mediatype></effect></transitionitem>')
def clip(cid,name,fx,start,end,cin,cout,dur,extra='',srctrack=None):
    st=f'<sourcetrack><mediatype>audio</mediatype><trackindex>{srctrack}</trackindex></sourcetrack>' if srctrack else ''
    return (f'<clipitem id="{cid}"><name>{escape(name)}</name><enabled>TRUE</enabled><duration>{dur}</duration>{RATE}'
            f'<start>{start}</start><end>{end}</end><in>{cin}</in><out>{cout}</out>{fx}{st}{extra}</clipitem>')
def track(items): return '<track>'+''.join(items)+'<enabled>TRUE</enabled><locked>FALSE</locked></track>'
AR=os.path.join(EDIT,'Assets','Audio_Resolve')
def bake(src,name,ss,n,gain,fi=0,fo=0):
    # Resolve: el sonido ya recortado (ss..ss+n fotogramas del archivo), con su nivel y sus fades grabados → en el XML va a nivel 1.0, sin keyframes
    out=os.path.join(AR,name);d=n/FPS
    af=[f'apad=whole_dur={d:.4f}',f'volume={gain}']+([f'afade=t=in:st=0:d={fi/FPS:.4f}'] if fi else [])+([f'afade=t=out:st={max(0,d-fo/FPS):.4f}:d={fo/FPS:.4f}'] if fo else [])
    subprocess.run(['ffmpeg','-v','error','-y','-ss',f'{ss/FPS:.4f}','-i',src,'-af',','.join(af),'-t',f'{d:.4f}','-ar','48000','-ac','2','-c:a','pcm_s16le',out],check=True)
    return out
_quiet=[]
def handle_quiet():
    # ¿el fotograma de cola a cada lado del corte está en silencio? (mismo umbral que qa_cut.py, sobre la copia de análisis)
    if _quiet: return _quiet[0]
    p=os.path.join(W,'audio16k.wav');f=None
    if os.path.exists(p):
        import wave,struct,math
        w=wave.open(p);SR=w.getframerate();raw=w.readframes(w.getnframes());S=struct.unpack('<%dh'%(len(raw)//2),raw);N=int(SR/FPS)
        ENV=[20*math.log10(max(1,math.sqrt(sum(x*x for x in S[k*N:(k+1)*N])/N))/32768) for k in range(len(S)//N)]
        FLOOR=sorted(ENV)[len(ENV)//10];QUIET=max(min(max(FLOOR+20,-46),-34),FLOOR+8)
        f=lambda k:0<=k<len(ENV) and ENV[k]<=QUIET+3
    _quiet.append(f);return f
FRAMING={f['i']:f for f in json.load(open(os.path.join(W,'framing.json')))} if os.path.exists(os.path.join(W,'framing.json')) else {}
# Crudo en partes (join.py): por defecto V1/A1 usan el crudo unido (join.py corrige los huecos de audio de WhatsApp).
# config.use_parts=true → V1/A1 apuntan a cada FRAGMENTO original (solo si los fragmentos no tienen huecos de audio).
PARTS=[]
if os.path.exists(os.path.join(W,'parts.json')) and cfg.get('use_parts'):
    for p in json.load(open(os.path.join(W,'parts.json')))['parts']:
        o=json.loads(subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height:stream_side_data=rotation:stream_tags=rotate','-of','json',p['path']],capture_output=True,text=True).stdout)['streams'][0]
        rot=abs(int(float((o.get('side_data_list') or [{}])[0].get('rotation',0) or (o.get('tags') or {}).get('rotate',0))))%180
        w,h=(o['height'],o['width']) if rot==90 else (o['width'],o['height'])
        PARTS.append(dict(path=p['path'],f0=fr(p['start']),frames=probe_frames(p['path']),w=w,h=h,k=max(1080/w,1920/h)))
def part_of(c):
    for j,p in enumerate(PARTS):
        if p['f0']<=c['src_in']<p['f0']+p['frames']+1: return j,p
    return None,None
# SFX de la librería (resueltos por render.js en sfx.json): se copian a Assets/SFX para que el proyecto sea autónomo
LIB=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','assets','sfx')
sfx=json.load(open(os.path.join(W,'sfx.json'))) if os.path.exists(os.path.join(W,'sfx.json')) else []
os.makedirs(os.path.join(EDIT,'Assets','SFX'),exist_ok=True)
sfx=[x for x in sfx if os.path.exists(os.path.join(LIB,x['file'])) or print('⚠️  falta el sonido',x['id'],'(se omite)')]
for x in {x['id']:x for x in sfx}.values(): shutil.copyfile(os.path.join(LIB,x['file']),os.path.join(EDIT,'Assets','SFX',x['id']+'.wav'))
def sfx_level(g,cin,cout,fi,fo):
    # Audio Levels con fade-in/fade-out cortos (keyframes en fotogramas del ARCHIVO fuente, como la música/V1): sin clic al cortar un sonido antes de su final o arrancarlo adentro
    n=cout-cin;fi=min(fi,max(0,n//2));fo=min(fo,max(0,n//2));v0='0.00001'
    pts=([(cin,v0),(cin+fi,g)] if fi else [])+([(cout-fo,g),(cout,v0)] if fo else [])
    if not pts: return level(g)
    return ('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype><mediatype>audio</mediatype>'
            f'<parameter><parameterid>level</parameterid><name>Level</name><valuemin>0.00001</valuemin><valuemax>31.6228</valuemax><value>{g}</value>'
            +''.join(f'<keyframe><when>{w}</when><value>{v}</value></keyframe>' for w,v in pts)+'</parameter></effect></filter>')
info={}
def build():
    v1=[];a1=[];XF=[0,0]
    for c in edl['clips']:
        i=c['i'];vid=f'v1-{i}';aid=f'a1-{i}';c0=c
        j,P=part_of(c) if PARTS else (None,None)
        if P:  # in/out locales del fragmento + escala para llenar 1080×1920
            k=P['k'];c=dict(c,src_in=c['src_in']-P['f0'],src_out=min(c['src_out']-P['f0'],P['frames']))
            fel=lambda: file_el(f'file-part{j+1}',P['path'],P['frames'],True,True,P['w'],P['h']);FR_=P['frames']
        else:
            k=1;fel=lambda: file_el('file-src',SRC,SRC_FRAMES,True,True);FR_=SRC_FRAMES
        S_=lambda s:round(s*k,1)
        f=FRAMING.get(i)
        if not f: mot=motion(S_(100),[(c['src_in'],S_(100)),(c['src_out'],S_(106))]) if i%2==0 else motion(S_(118))
        elif f['s0']==f['s1']: mot=motion(S_(f['s0']))
        elif f.get('ramp'):
            r0=min(c['src_out']-2,c['src_in']+fr(f.get('ramp_at') or 0));r=min(c['src_out']-1,r0+fr(f['ramp']))   # ramp_at: el zoom arranca en la primera palabra fuerte
            mot=motion(S_(f['s0']),([(c['src_in'],S_(f['s0']))] if r0>c['src_in'] else [])+[(r0,S_(f['s0'])),(r,S_(f['s1'])),(c['src_out'],S_(f['s1']+1))])
        else: mot=motion(S_(f['s0']),[(c['src_in'],S_(f['s0'])),(c['src_out'],S_(f['s1']))])
        link=(f'<link><linkclipref>{vid}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex><clipindex>{i+1}</clipindex></link>'
              f'<link><linkclipref>{aid}</linkclipref><mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>{i+1}</clipindex><groupindex>1</groupindex></link>')
        nm=f'{i:02d} · '+c['text'][:40]
        v1.append(clip(vid,nm,fel(),c['tl_in'],c['tl_out'],c['src_in'],c['src_out'],FR_,mot+link))
        # config.voice_gain_db: ganancia de la voz del crudo (crudos grabados muy bajos)
        gdb=round(10**(cfg['voice_gain_db']/20),4) if cfg.get('voice_gain_db') else 1
        if RES:   # crossfade de 2 fotogramas con el clip anterior si es un corte real y las colas están en silencio
            pv=edl['clips'][i-1] if i else None;hq=handle_quiet()
            if pv and pv['tl_out']==c['tl_in'] and pv.get('fade_out',True) and c.get('fade_in',True):
                if hq and hq(pv['src_out']) and hq(c0['src_in']-1): a1.append(xfade(c['tl_in']));XF[0]+=1
                else: XF[1]+=1
            vg=level(gdb)
        else: vg=level_kf(gdb,c['src_in'],c['src_out'],c.get('fade_in',True),c.get('fade_out',True))
        a1.append(clip(aid,nm,fel(),c['tl_in'],c['tl_out'],c['src_in'],c['src_out'],FR_,link+vg,srctrack=1))
    v2=[]
    for b in br['broll']:
        m=cfg['broll'][b['src']];p=m['path'];s=fr(b['start']);n=fr(b['dur'])
        # tratamientos (render.js → b.fx/b.box): el b-roll llena el agujero box=[x,y,w,h] del marco (o la ventanita pip) con Basic Motion: escala + centro
        # (centro de FCP7 = desplazamiento normalizado desde el medio del cuadro: x/1080, y/1920). Sin box = pantalla completa, como siempre.
        BX=b.get('box');bw,bh=(BX[2],BX[3]) if BX else (1080,1920)
        CEN=(f'<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name><value><horiz>{round((BX[0]+bw/2-540)/1080,4)}</horiz><vert>{round((BX[1]+bh/2-960)/1920,4)}</vert></value></parameter>') if BX else ''
        mo=lambda sc,kf=None: motion(sc,kf).replace('</effect></filter>',CEN+'</effect></filter>')
        if m.get('still'):
            base=round(max(bw/m['w'],bh/m['h'])*100,1);k0,k1=b.get('kb') or [100,100]
            v2.append(clip(nid('still'),os.path.basename(p),file_el(f"f-{b['src']}-{s}",p,n,True,False,m['w'],m['h']),s,s+n,0,n,n,
                           mo(round(base*k0/100,1),[(0,round(base*k0/100,1)),(n,round(base*k1/100,1))])))
        else:
            r=m.get('rate',FPS);nf=m['frames'];cin=fr(b['sin']);sc=round(max(bw/m['w'],bh/m['h'])*100+0.3,1)
            kv=b.get('kb') if b.get('fx') else None   # Ken Burns en video solo con fx ('push' o marcos): los proyectos viejos quedan igual
            v2.append(clip(nid('broll'),('PREVIEW_' if (m.get('envato') or {}).get('status')=='preview' else '')+os.path.basename(p),file_el('f-'+b['src'],p,nf,True,False,m['w'],m['h'],rate=r),s,s+n,cin,cin+n,round(nf*FPS/r),
                           mo(round(sc*kv[0]/100,1),[(cin,round(sc*kv[0]/100,1)),(cin+n,round(sc*kv[1]/100,1))]) if kv else mo(sc)))
    # subtítulos recortados (render.js → cap_bands.json {id:[y,alto]}): el .mov mide 1080×alto y se ubica con Basic Motion (escala 100 + centro)
    try: BANDS=json.load(open(os.path.join(W,'cap_bands.json')))
    except Exception: BANDS={}
    def band_fx(j):
        y,hh=BANDS[j['id']]
        return motion(100).replace('</effect></filter>',f'<parameter authoringApp="PremierePro"><parameterid>center</parameterid><name>Center</name><value><horiz>0</horiz><vert>{round((y+hh/2-960)/1920,4)}</vert></value></parameter></effect></filter>')
    def place(flt,folder):
        tracks=[]
        for j in sorted([j for j in jobs if flt(j)],key=lambda j:j['start']):
            s=fr(j['start']);n=fr(j['end']-j['start']);e=s+n;path=os.path.join(EDIT,'Assets',folder,j['id']+'.mov')
            for t in tracks:
                if t['end']<=s: break
            else: t={'end':0,'items':[]};tracks.append(t)
            bd=folder=='Subtitulos' and bool(BANDS.get(j['id'])) and os.path.exists(path)
            t['items'].append(clip(nid('mg'),j['id'],file_el('f-'+j['id'],path,n,h=BANDS[j['id']][1] if bd else 1920),s,e,0,n,n,band_fx(j) if bd else ''));t['end']=e
        return [t['items'] for t in tracks]
    vtracks=[v1]+([v2] if v2 else [])+place(lambda j:j['track']=='cap','Subtitulos')+place(lambda j:j['track']=='ov','MG')+place(lambda j:j['track']=='ov2','MG')+place(lambda j:j['track']=='fs','MG')
    st=[]
    def put(item,s,e):
        for t in st:
            if t['end']<=s: break
        else: t={'end':0,'items':[]};st.append(t)
        t['items'].append(item);t['end']=e
    for x in sfx:
        p=os.path.join(EDIT,'Assets','SFX',x['id']+'.wav');n=max(1,fr(x['dur']));cin=fr(x['sin']);fd=max(fr(x['fdur']),cin+n)
        # el golpe (anchor) cae en el fotograma del evento: se redondea el inicio DESPUÉS de fijar el punto de entrada (error ≤ medio fotograma)
        s=max(0,int(round((x['at']-x['anchor']+cin/FPS)*FPS))) if 'anchor' in x and 'at' in x else fr(x['start'])
        fi=max(1,fr(x.get('fade_in',0))) if x.get('fade_in') else 0;fo=max(2,fr(x.get('fade_out',0))) if x.get('fade_out') else 0
        if RES:
            q=bake(p,f"{x['id']}_{s}.wav",cin,n,x['gain'],min(fi,n//2),min(fo,n//2))
            put(clip(nid('sfx'),x['id'],file_el(f"f-r-sfx-{x['id']}-{s}",q,n,False,True),s,s+n,0,n,n,srctrack=1),s,s+n)
        else: put(clip(nid('sfx'),x['id'],file_el('f-sfx-'+x['id'],p,fd,False,True),s,s+n,cin,cin+n,fd,sfx_level(x['gain'],cin,cin+n,fi,fo),srctrack=1),s,s+n)
    for x in br['extraSfx']:
        p=x['file'];s=fr(x['start']);n=fr(x['dur']);cin=fr(x['sin'])
        if RES:
            q=bake(p,f"x_{s}_{os.path.splitext(os.path.basename(p))[0]}.wav",cin,n,x['gain'])
            put(clip(nid('sfx'),os.path.basename(p),file_el(f'f-r-x-{s}',q,n,False,True),s,s+n,0,n,n,srctrack=1),s,s+n)
        else: fd=probe_frames(p);put(clip(nid('sfx'),os.path.basename(p),file_el('f-x-'+p,p,fd,False,True),s,s+n,cin,cin+n,fd,level(x['gain']),srctrack=1),s,s+n)
    # Música (config.music = {path, dur, bed_gain, offset}): volumen PAREJO todo el video (pedido del usuario: ni más alta al principio ni al final), solo fade-out final
    mtrack=[];M=cfg.get('music')
    if isinstance(M,dict) and M.get('path'):
        MP=M.get('bed') if M.get('bed') and os.path.exists(M['bed']) else M['path']   # mix.py deja una cama ya recortada, con EQ y al nivel justo (voz − 18 LU): nivel 1.0 y sin offset
        BED=MP!=M['path']
        tot=edl['total'];mf=fr(probe_frames(MP)/FPS) if BED else fr(M.get('dur') or probe_frames(M['path'])/FPS);off=0 if BED else fr(M.get('offset',0));n=min(tot,mf-off)
        bg=1.0 if BED else M.get('bed_gain',.08)
        if ('hook_gain' in M or 'outro_gain' in M) and FIRST: print('ℹ️  hook_gain/outro_gain se ignoran: la música va pareja en bed_gain todo el video')
        nm=('PREVIEW_' if (M.get('envato') or {}).get('status')=='preview' else '')+os.path.basename(MP)
        if RES:   # música recortada, a su nivel y con el fade-out final grabados
            q=bake(MP,f'{NAME}_v{VER}_musica.wav',off,n,bg,0,min(fr(.8),n))
            mtrack=[clip(nid('music'),nm,file_el('f-r-music',q,n,False,True),0,n,0,n,n,srctrack=1)]
        else:
            kf=[(0,bg),(max(0,n-fr(.8)),bg),(n,0.0001)]
            kf=[(w,g) for k,(w,g) in enumerate(kf) if k==0 or w>kf[k-1][0]]
            lv=('<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype><mediatype>audio</mediatype>'
                '<parameter><parameterid>level</parameterid><name>Level</name><valuemin>0.00001</valuemin><valuemax>31.6228</valuemax><value>'+str(bg)+'</value>'
                +''.join(f'<keyframe><when>{off+w}</when><value>{g}</value></keyframe>' for w,g in kf)+'</parameter></effect></filter>')
            mtrack=[clip(nid('music'),nm,file_el('f-music',MP,mf,False,True),0,n,off,off+n,mf,lv,srctrack=1)]
        if mf-off<tot and FIRST: print(f'⚠️  la música dura menos que el video ({(mf-off)/FPS:.1f}s < {tot/FPS:.1f}s)')
    SG=lambda i:next((c['tl_in'] for c in edl['clips'] if c['seg']==i),None) if isinstance(i,int) else None
    _mk=lambda i:SG(i) if SG(i) is not None else min(edl['total']-1,max(0,round(float(i)*FPS)))   # marcador = índice de segmento; si no hay tal segmento se toma como segundos de la línea de tiempo
    mk=''.join(f'<marker><comment></comment><name>{escape(n)}</name><in>{_mk(sg)}</in><out>-1</out></marker>' for n,sg in cfg.get('markers',[]))
    vfmt=f'<format><samplecharacteristics>{RATE}<width>1080</width><height>1920</height><anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance><colordepth>24</colordepth></samplecharacteristics></format>'
    afmt='<format><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics></format>'
    seq=(f'<sequence id="seq-1"><name>{NAME}_EDIT_v{VER}</name><duration>{edl["total"]}</duration>{RATE}'
         f'<timecode>{RATE}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>'
         f'<media><video>{vfmt}'+''.join(track(t) for t in vtracks if t)+'</video>'
         f'<audio><numOutputChannels>2</numOutputChannels>{afmt}'+track(a1)+''.join(track(t['items']) for t in st)+(track(mtrack) if mtrack else '')+f'</audio></media>{mk}</sequence>')
    info.update(vt=len([t for t in vtracks if t]),st=len(st),xf=XF)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'+seq+'</xmeml>\n'
import xml.dom.minidom
outs=[]
for nle in ('premiere','resolve'):
    out=os.path.join(EDIT,f'{NAME}_v{VER}_{nle}.xml')
    if nle not in NLE:
        if os.path.exists(out): os.remove(out)   # que sync_check no audite un XML viejo
        continue
    RES=nle=='resolve';FIRST=not outs;done.clear();uid[0]=0
    if RES:
        os.makedirs(AR,exist_ok=True)
        for f in os.listdir(AR):
            if f.endswith('.wav'): os.remove(os.path.join(AR,f))
    open(out,'w',encoding='utf-8').write(build())
    xml.dom.minidom.parse(out)   # valida que el XML esté bien formado
    outs.append(out);print(f'XML {nle}:',out,'· pistas de video',info['vt'],'· pistas SFX',info['st'],'· duración %.1fs'%(edl['total']/FPS)
        +(f" · voz: {info['xf'][0]} crossfades de 2 fotogramas"+(f", {info['xf'][1]} cortes sin crossfade (voz en la cola)" if info['xf'][1] else '') if RES else ''))
# SRT para subtítulos nativos
def tc(f):
    ms=round(f/FPS*1000);return f'{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}'
os.makedirs(os.path.join(EDIT,'Assets','Subtitulos'),exist_ok=True)
open(os.path.join(EDIT,'Assets','Subtitulos',f'{NAME}_v{VER}_subtitulos.srt'),'w').write('\n'.join(f"{k}\n{tc(c['tl_in'])} --> {tc(c['tl_out'])}\n{c['text']}\n" for k,c in enumerate(edl['caps'],1)))
_r=subprocess.run([sys.executable,'-X','utf8','-I',os.path.join(os.path.dirname(os.path.abspath(__file__)),'sync_check.py'),W]);print()
if _r.returncode: sys.exit('✗ La auditoría de sincronía falló: NO entregar este XML hasta resolverlo (ver arriba)')
print('XML listos:',' · '.join(os.path.basename(o) for o in outs))
timing.log(W,'XML (Premiere + Resolve)' if len(outs)>1 else 'XML para '+NLE[0].capitalize(),time.time()-T0)
subprocess.run([sys.executable,'-X','utf8','-I',os.path.join(os.path.dirname(os.path.abspath(__file__)),'reporte.py'),W,'edicion'])   # reporte diario; nunca frena la entrega
