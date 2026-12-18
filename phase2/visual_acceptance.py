import os, time, json, subprocess as sp, sqlite3, ctypes, re, ipaddress
from pathlib import Path
from datetime import datetime, timezone
import win32gui as gui, win32ui, win32clipboard as cb, win32con as wc
import cv2, numpy as np, pytesseract as tess, psutil
from PIL import Image, ImageDraw
from pywinauto import Desktop
import pyautogui as mouse
from time import sleep

url=os.environ.pop('SUBSCRIPTION_URL').strip()
out=Path('evidence')
out.mkdir(exist_ok=True)
root=Path(os.environ['RUNNER_TEMP'])/'covered'
report={}
user=ctypes.windll.user32
tess.pytesseract.tesseract_cmd=r'C:\Program Files\Tesseract-OCR\tesseract.exe'
def log(k,v):
    report[k]=v
    print(k,json.dumps(v,ensure_ascii=True))
def stamp():
    return datetime.now(timezone.utc).isoformat()
def check(cond,code):
    if not cond: raise RuntimeError(code)
def frame():
    check(gui.GetForegroundWindow()==hwnd,'focus')
    dc=gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    dst=src.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src,1280,800)
    dst.SelectObject(bmp)
    try:
        check(user.PrintWindow(hwnd,dst.GetSafeHdc(),2),'PrintWindow')
        return Image.frombuffer('RGB',(1280,800),bmp.GetBitmapBits(True),'raw','BGRX',0,1).copy()
    finally:
        gui.DeleteObject(bmp.GetHandle())
        dst.DeleteDC()
        src.DeleteDC()
        gui.ReleaseDC(hwnd,dc)
def capture(label,mask=None):
    im=frame()
    safe=im.copy()
    if mask:
        ImageDraw.Draw(safe).rectangle(mask,fill='black')
    safe.save(out/(label+'.png'))
    return im
def words(im):
    data=tess.image_to_data(im.resize((2560,1600)),lang='chi_sim+eng',config='--psm 11',output_type=tess.Output.DICT)
    return [(s.lower(),int((data['left'][i]+data['width'][i]/2)/2),int((data['top'][i]+data['height'][i]/2)/2)) for i,s in enumerate(data['text']) if s.strip()]
def target(im,regex,box):
    l,t,r,b=box
    for s,x,y in words(im):
        if l<x<r and t<y<b and re.fullmatch(regex,s): return x,y
    raise RuntimeError('ocr_missing')
def click(im,pos):
    x,y=pos
    a=np.array(im)[y-12:y+12,x-22:x+22]
    b=np.array(frame())[y-16:y+16,x-26:x+26]
    score=cv2.minMaxLoc(cv2.matchTemplate(b,a,cv2.TM_CCOEFF_NORMED))[1]
    check(a.std()>6 and score>.88,'template')
    mouse.click(x,y)
    mouse.moveTo(10,10)
    sleep(1)
    check(np.abs(np.array(im,dtype=float)-np.array(frame())).sum()>30000,'unchanged')
def start(tag):
    global hwnd
    sp.run([str(Path(tag+'.exe').resolve()),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR='+str(root)],check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    exe=next(root.rglob('WONDERX-V1.exe'))
    p=sp.Popen([str(exe)],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    sleep(10)
    w=next(w for w in Desktop(backend='win32').windows() if w.process_id()==p.pid and w.rectangle().width()>400)
    w.set_focus()
    hwnd=w.handle
    gui.SetWindowPos(hwnd,-1,0,0,1280,800,64)
    sleep(3)
    log(tag+'_geometry',[gui.GetWindowRect(hwnd),user.GetDpiForWindow(hwnd),mouse.size()])
    check(gui.GetWindowRect(hwnd)==(0,0,1280,800) and user.GetDpiForWindow(hwnd)==96,'geometry')
    log(tag+'_uia',[c.element_info.control_type for c in Desktop(backend='uia').window(handle=hwnd).descendants()][:40])
    return p
def profile():
    for f in Path(os.environ['APPDATA']).rglob('database.sqlite'):
        try:
            with sqlite3.connect(f.as_uri()+'?mode=ro',uri=True) as db:
                row=db.execute('select id,selected_map,current_group_name,last_update_date from profiles where url=?',(url,)).fetchone()
                if row: return f,row
        except sqlite3.Error: pass
def paste():
    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        cb.SetClipboardText(url,wc.CF_UNICODETEXT)
    finally: cb.CloseClipboard()
    mouse.hotkey('ctrl','v',interval=.15)
    sleep(.7)
    cb.OpenClipboard()
    cb.EmptyClipboard()
    cb.CloseClipboard()
    mouse.hotkey('ctrl','a',interval=.12)
    mouse.hotkey('ctrl','c',interval=.12)
    sleep(.5)
    cb.OpenClipboard()
    try:
        matched=bool(cb.IsClipboardFormatAvailable(wc.CF_UNICODETEXT)) and cb.GetClipboardData(wc.CF_UNICODETEXT)==url
        cb.EmptyClipboard()
    finally: cb.CloseClipboard()
    log('paste_roundtrip',matched)
    if not matched:
        mouse.hotkey('ctrl','a',interval=.15)
        from pywinauto.keyboard import send_keys
        send_keys(url,pause=.035,vk_packet=True)
    mouse.press('end')
def inventory(tag):
    files=[str(x.relative_to(root)) for x in root.rglob('*') if x.is_file()]
    procs=[p.name() for p in psutil.process_iter() if re.fullmatch(r'(?i)(?:FlClashCore|WONDERX-V1|FlClashHelper)\.exe',p.name())]
    pipes=[s for s in os.listdir('\\\\.\\pipe\\') if s.startswith('FlClashCore_')]
    report[tag+'_inventory']=[files,procs,pipes]
    log(tag+'_processes',procs)
    return next(root.rglob('FlClashCore.exe'))

def nav(tag,label,regex,expected):
    im=frame()
    pos=target(im,regex,(25,65,210,410))
    log(tag+'_'+label,list(pos))
    click(im,pos)
    after=capture(tag+'_'+label,(228,107,1279,799))
    check(any(re.fullmatch(expected,s) and x>225 and y<120 for s,x,y in words(after)),'page_title')
    return after

def probe_pages(tag):
    sleep(3)
    capture(tag+'_home',(228,100,1279,799))
    try:
        nav(tag,'tools','tools','tools')
        home_copy(tag,nav(tag,'home','dashboard','dashboard'))
        im=nav(tag,'proxies','proxies','proxies')
        def inspect_page(step):
            snap=frame()
            tree=[]
            for c in Desktop(backend='uia').window(handle=hwnd).descendants():
                q=c.rectangle()
                if q.left<230 or q.top<100: continue
                name=c.window_text().lower()
                role=next((s for s in ['delay test','show more','show less','scroll to selected','selector','urltest','auto select'] if s in name),'')
                if c.element_info.control_type=='Button' or role:
                    tree.append([role,q.left,q.top,q.right,q.bottom])
            report[tag+step+'_buttons']=tree[:55]
            for x,y,r,b in [(228,100,1099,799),(1099,180,1279,799)]:
                ImageDraw.Draw(snap).rectangle((x,y,r,b),fill='black')
            snap.save(out/(tag+step+'.png'))
        inspect_page('collapsed')
        click(im,(1226,148))
        inspect_page('expanded')
        im=frame()
        log(tag+'_proxy_words',[[s,x,y] for s,x,y in words(im) if s in ['trojan','juicity','vless','hysteria2','selector','urltest','anytls','mieru','nowhere','ss']][:25])
        d=ImageDraw.Draw(im)
        d.rectangle((228,105,1100,799),fill='black')
        d.rectangle((1100,180,1279,799),fill='black')
        im.save(out/(tag+'_layout.png'))
    except Exception as e: log(tag+'_nav_error',type(e).__name__)

def state():
    item=profile()
    check(item,'missing_profile')
    f,(key,selection,group,updated)=item
    pref=json.loads((f.parent/'shared_preferences.json').read_text(encoding='utf-8'))
    configs=[json.loads(v) for v in pref.values() if isinstance(v,str) and 'appSettingProps' in v and v.startswith('{')]
    check(configs,'settings_missing')
    cfg=configs[0]
    choice=json.loads(selection)
    return {'subscription':(key,url),'selected':choice,'groups':(group,sorted(choice)),
            'appSettingProps':cfg['appSettingProps'],'themeProps':cfg['themeProps']}

def compare_state(before,tag):
    after=state()
    checks={k:before[k]==v and bool(v) for k,v in after.items()}
    log(tag+'_state',checks)
    return all(checks.values())

def paired(label,baseline,current,masks):
    from skimage.metrics import structural_similarity
    a,b=baseline.copy(),current.copy()
    for region in masks:
        for im in (a,b): ImageDraw.Draw(im).rectangle(region,fill='black')
    score=float(structural_similarity(np.asarray(a),np.asarray(b),channel_axis=2,data_range=255))
    log(label+'_ssim',score)
    return score>=.995

def quit_app(p):
    # Flutter tray plugin's right click event, then inspect the native menu.
    gui.SetWindowPos(hwnd,-2,0,0,1280,800,64)
    mouse.moveTo(820,720)
    gui.PostMessage(hwnd,wc.WM_USER+1,1,wc.WM_RBUTTONUP)
    sleep(1)
    menu=gui.FindWindow('#32768',None)
    check(menu,'tray_menu')
    for c in Desktop(backend='uia').window(handle=menu).descendants():
        if c.window_text().strip().lower() in ('exit','quit','退出'):
            c.click_input()
            check(p.wait(15)==0,'exit_status')
            return
    handle=gui.SendMessage(menu,0x01e1,0,0)
    count=user.GetMenuItemCount(handle)
    for idx in range(count):
        title=ctypes.create_unicode_buffer(512)
        user.GetMenuStringW(handle,idx,title,512,0x400)
        if title.value.strip().lower().split('\t')[0] in ('exit','quit','退出'):
            import ctypes.wintypes as wt
            rect=wt.RECT()
            check(user.GetMenuItemRect(0,handle,idx,ctypes.byref(rect)),'tray_rect')
            mouse.click((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
            check(p.wait(15)==0,'exit_status')
            return
    raise RuntimeError('tray_exit')

def refresh_new():
    im=nav('covered','profiles','profiles','profiles')
    previous=profile()[1][3]
    log('update_start',stamp())
    mouse.click(1134,69)
    for _ in range(20):
        sleep(1)
        if profile() and profile()[1][3]!=previous: break
    log('update_end',stamp())
    log('last_update_changed',bool(profile() and profile()[1][3]!=previous))
    capture('updated',(228,105,1279,799))

templates={}
def replay(tag,action,im,point):
    if tag=='r2':
        x,y=point
        templates[action]=(point,np.asarray(im)[y-12:y+12,x-20:x+20].copy())
    (x,y),ref=templates[action]
    check(abs(point[0]-x)<4 and abs(point[1]-y)<4,'coordinate')
    score=cv2.minMaxLoc(cv2.matchTemplate(np.asarray(im)[y-16:y+16,x-24:x+24],ref,cv2.TM_CCOEFF_NORMED))[1]
    log(tag+'_'+action+'_match',round(score,4))
    check(score>.88 and ref.std()>5,'r2_template')
    click(im,(x,y))

def visit(tag,page,title):
    im=frame()
    pt=target(im,page,(24,85,210,350))
    replay(tag,page,im,pt)
    after=frame()
    check(any(re.fullmatch(title,s) and 229<x<600 and y<103 for s,x,y in words(after)),'header')
    return after

def home_copy(tag,im):
    safe=im.copy()
    for box in [(235,151,733,230),(236,439,738,545),(753,405,1255,549),(232,711,1279,799)]:
        ImageDraw.Draw(safe).rectangle(box,fill='black')
    safe.save(out/(tag+'_dashboard.png'))

def page_evidence(tag,name,im):
    if name=='home':
        home_copy(tag,im)
        return
    safe=im.copy()
    if name!='settings':
        ImageDraw.Draw(safe).rectangle((228,104,1279,799),fill='black')
    safe.save(out/(tag+'_'+name+'.png'))

def dynamic_regions(name,im):
    # Mask dynamic text only. Evidence redaction is separate from scoring.
    masks=[]
    for text,x,y in words(im):
        if x<230 or y<105: continue
        if re.fullmatch(r'\d+(?:\.\d+)?\s*ms|ms|timeout',text):
            masks.append((x-44,y-11,x+27,y+11))
        elif name=='home' and re.fullmatch(r'\d+:\d+(?::\d+)?|[\d.]+[kmgb]*/s|\d+[smh]',text):
            masks.append((x-49,y-16,x+49,y+16))
        elif re.fullmatch(r'(?:v)?0\.9\.[56]',text):
            masks.append((x-24,y-11,x+24,y+11))
    return masks

def pages(tag):
    frames={}
    for key,button in [('settings','tools'),('home','dashboard'),('proxy','proxies')]:
        try:
            im=visit(tag,button,button)
            if key=='settings':
                check(any(s in ('settings','general','theme') and x>228 for s,x,y in words(im)),'settings')
            if key=='home':
                check(any(s=='profile' and x>230 for s,x,y in words(im)),'profile_card')
            page_evidence(tag,key,im)
            frames[key]=im
        except Exception as e:
            log(tag+'_'+key+'_error',str(e) if type(e)==RuntimeError else type(e).__name__)
            capture(tag+'_failed_'+key,(228,100,1279,799))
    return frames

def evaluate_frames(a,b):
    valid=True
    for label in ['home','proxy','settings','speed']:
        if label not in a or label not in b:
            log(label+'_unavailable',True)
            valid=False
            continue
        masks=dynamic_regions(label,a[label])+dynamic_regions(label,b[label])
        report[label+'_masks']=masks
        valid=paired(label,a[label],b[label],masks) and valid
    return valid

def controls():
    return Desktop(backend='uia').window(handle=hwnd).descendants()

def choose_node(nodes):
    im=nav('select','proxies','proxies','proxies')
    target(im,'selector',(580,113,740,175))
    click(im,(716,147))
    sleep(1)
    capture('selector_open',(228,106,1279,799))
    previous=json.loads(profile()[1][1])
    candidates=[]
    for c in controls():
        r=c.rectangle()
        if r.left>=240 and r.right<750 and 170<r.top<710 and 180<r.width()<250:
            for i,n in enumerate(nodes,1):
                if n['name'] in c.window_text() and n['type'] in ('juicity','vless','hysteria2'):
                    candidates.append((i,(r.left+60,r.top+24)))
    log('selection_candidates',len(candidates))
    for i,pos in candidates+[(0,(560,408)),(0,(345,498)),(0,(560,312))]:
        im=frame()
        mouse.click(*pos)
        mouse.moveTo(10,10)
        sleep(2)
        current=json.loads(profile()[1][1])
        for key,value in current.items():
            if previous.get(key)==value: continue
            for j,n in enumerate(nodes,1):
                if value!=n['name']: continue
                check(i in (0,j),'other_node')
                check(np.abs(np.asarray(frame(),dtype=float)-np.asarray(im)).sum()>50000,'selection_frame')
                log('selected_index',j)
                log('selection_changed',True)
                return
    raise RuntimeError('selection')

def test_speed(tag,frames):
    try:
        im=frame()
        buttons=[c.rectangle() for c in controls() if 'delay test' in c.window_text().lower() and c.rectangle().left<740 and 120<c.rectangle().top<170]
        if not buttons and any(s=='selector' and y<170 for s,x,y in words(im)):
            click(im,(716,147))
            im=frame()
        pos=(678,147)
        if buttons:
            r=buttons[0]
            pos=((r.left+r.right)//2,(r.top+r.bottom)//2)
        log(tag+'_delay_button',pos)
        replay(tag,'delay',im,pos)
        sleep(11)
        after=frame()
        matches=[]
        for s,x,y in words(after):
            if 230<x<750 and y>178 and re.fullmatch(r'\d+ms|ms',s):
                crop=after.crop((x-55,y-13,x+25,y+13)).resize((320,104))
                result=tess.image_to_string(crop,lang='eng',config='--psm 7 -c tessedit_char_whitelist=0123456789ms')
                if re.search(r'[1-9]\d*\s*ms',result): matches.append((x,y))
        log(tag+'_speed_results',len(matches))
        safe=after.copy()
        ImageDraw.Draw(safe).rectangle((228,105,1279,799),fill='black')
        safe.paste(after.crop((628,115,743,170)),(628,115))
        for x,y in matches:
            safe.paste(after.crop((x-38,y-10,x+13,y+10)),(x-38,y-10))
        safe.save(out/(tag+'_delay.png'))
        check(matches,'delay_ocr')
        frames['speed']=after
    except Exception as e:
        log(tag+'_speed_error',str(e) if type(e)==RuntimeError else type(e).__name__)

def both(p):
    import requests,yaml,matrix,hashlib
    full=os.environ['MODE']=='formal'
    baseline={}
    covered={}
    retained=False
    before=None
    core=inventory('go')
    f,row=profile()
    src=next(f.parent.rglob(str(row[0])+'.yaml'))
    nodes=yaml.safe_load(src.read_bytes())['proxies']
    check(len(nodes)>0,'empty_nodes')
    log('count',len(nodes))
    digest=lambda e:hashlib.sha256(e.read_bytes()).hexdigest()
    old=digest(core)
    log('go_core',old)
    try: matrix.exercise(core,'go',nodes,log)
    except Exception as e: log('go_error',[type(e).__name__,getattr(e,'winerror',None),e.__traceback__.tb_next.tb_lineno])
    if full:
        try:
            choose_node(nodes)
        except Exception as e:
            log('selection_error',type(e).__name__)
        baseline=pages('r2')
        test_speed('r2',baseline)
        try: before=state()
        except Exception as e: log('state_error',type(e).__name__)
    try:
        quit_app(p)
        log('tray_exit',True)
    except Exception as ex:
        log('tray_failure',str(ex) if type(ex)==RuntimeError else type(ex).__name__)
        if p.poll() is None:
            p.terminate()
            p.wait(15)
    sleep(3)
    p=start('new')
    sleep(4)
    log('new_profile',bool(profile()))
    if full and before:
        try: retained=compare_state(before,'covered')
        except Exception as e: log('retention_error',type(e).__name__)
    try:
        refresh_new()
        f,row=profile()
        revised=yaml.safe_load(next(f.parent.rglob(str(row[0])+'.yaml')).read_bytes())['proxies']
        log('refresh_same_nodes',nodes==revised)
        log('updated_count',len(revised))
        log('updated_missing',[k for k in ['trusttunnel','naive'] if not any(n['type']==k for n in revised)])
    except Exception as e: log('update_error',type(e).__name__)
    if not full: probe_pages('rust')
    core=inventory('rust')
    log('rust_core',digest(core))
    check(digest(core)!=old,'same_core')
    try: matrix.exercise(core,'rust',nodes,log)
    except Exception as e: log('rust_error',[type(e).__name__,getattr(e,'winerror',None),e.__traceback__.tb_next.tb_lineno])
    if full:
        covered=pages('new')
        test_speed('new',covered)
        log('visual_ok',evaluate_frames(baseline,covered))
        log('preserved',retained)
    validate_matrix()
    if full:
        check(report.get('tray_exit') and report.get('visual_ok') and retained and report.get('selection_changed') and report.get('last_update_changed'),'formal')

def validate_matrix():
    needed=set('nowhere juicity trusttunnel mieru naive anytls trojan vless hysteria2'.split())
    groups=[]
    for tag in ['go','rust']:
        rows=report.get(tag+'_matrix',[])
        triples={(r['node_index'],{'naiveproxy':'naive','hy2':'hysteria2'}.get(r['protocol'],r['protocol']),r['round']) for r in rows}
        groups.append(triples)
        missing=needed-{k for _,k,_ in triples}
        log(tag+'_missing',sorted(missing))
        check(not missing and len(rows)==len(triples) and all({j for i,k,j in triples if i==idx}=={1,2,3} for idx,_,_ in triples),'coverage')
        check(all(r.get('http')==204 and type(r.get('delay')) is int and r['delay']>0 for r in rows),'matrix')
    check(groups[0]==groups[1],'different_nodes')

def run():
    check(url.startswith('https://'),'secret')
    log('egress',str(ipaddress.ip_address(sp.check_output(['curl.exe','-fsS','--retry','3','https://api.ipify.org']).decode().strip())))
    try:
        narrator=sp.Popen(['Narrator.exe'])
        sleep(2)
        narrator.terminate()
    except OSError as e: log('narrator',e.winerror)
    p=start('r2')
    home=capture('empty')
    check(not profile(),'dirty')
    pos=target(home,'add|profile',(240,440,620,490))
    log('add',pos)
    click(home,pos)
    dialog=capture('dialog')
    button=dialog.crop((810,515,900,550)).convert('L').resize((360,140))
    label=tess.image_to_string(button.point(lambda x:0 if x>185 else 255),lang='eng',config='--psm 7').strip().lower()
    check('submit' in label or ('import' in tess.image_to_string(dialog.crop((680,269,828,307)).resize((592,152)),config='--psm 7').lower() and dialog.getpixel((786,530))[2]>230 and dialog.getpixel((786,530))[0]<40),'submit')
    ok=(854,533)
    sleep(.5)
    log('confirm',ok)
    log('import_start',stamp())
    paste()
    mouse.moveTo(*ok,duration=.4)
    mouse.mouseDown()
    sleep(.2)
    mouse.mouseUp()
    sleep(2)
    submitted=frame()
    terms={'submit','required','invalid','error','empty','link','profiles','failed','timeout','certificate','exception','format','network','import','loading','allowed','connection','handshake','unsupported','must','please'}
    log('feedback',sorted({s for s,x,y in words(submitted) if s in terms and x>230}))
    for area in [(228,100,1279,799)]:
        ImageDraw.Draw(submitted).rectangle(area,fill='black')
    submitted.save(out/'submitted.png')
    for _ in range(30):
        sleep(1)
        if profile(): break
    log('import_end',stamp())
    im=frame()
    if profile():
        for box in [(228,100,1279,799)]:
            ImageDraw.Draw(im).rectangle(box,fill='black')
    else:
        ImageDraw.Draw(im).rectangle((215,100,1279,800),fill='black')
    im.save(out/'after.png')
    log('db_count',len(list(Path(os.environ['APPDATA']).rglob('database.sqlite'))))
    check(profile(),'no_profile')
    log('imported',True)
    if os.environ['MODE']=='matrix':
        probe_pages('go')
        both(p)
    elif os.environ['MODE']=='formal': both(p)
try:
    run()
except Exception as exc:
    import traceback
    log('failure',[type(exc).__name__,str(exc) if type(exc)==RuntimeError and re.fullmatch('[a-zA-Z_]+',str(exc)) else '',[x.lineno for x in traceback.extract_tb(exc.__traceback__) if x.filename==__file__]])
    raise SystemExit(1)
finally:
    (out/'summary.json').write_text(json.dumps(report,indent=2))
