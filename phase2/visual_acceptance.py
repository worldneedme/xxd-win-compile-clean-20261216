import os, time, json, subprocess as sp, sqlite3, ctypes, re, ipaddress
from pathlib import Path
from datetime import datetime, timezone
import win32gui as gui, win32ui, win32clipboard as cb, win32con as wc
import cv2, numpy as np, pytesseract as tess, psutil
from PIL import Image, ImageDraw
from pywinauto import Desktop
import pyautogui as mouse
from time import sleep

url=os.environ.pop('SUBSCRIPTION_URL')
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
    mouse.hotkey('ctrl','v')
    sleep(.7)
    cb.OpenClipboard()
    cb.EmptyClipboard()
    cb.CloseClipboard()
def inventory(tag):
    files=[str(x.relative_to(root)) for x in root.rglob('*') if x.is_file()]
    procs=[p.name() for p in psutil.process_iter() if re.fullmatch(r'(?i)(?:FlClashCore|WONDERX-V1|FlClashHelper)\.exe',p.name())]
    pipes=[s for s in os.listdir('\\\\.\\pipe\\') if s.startswith('FlClashCore_')]
    report[tag+'_inventory']=[files,procs,pipes]
    log(tag+'_processes',procs)
    return next(root.rglob('FlClashCore.exe'))

def both(p):
    import requests,yaml,matrix,hashlib
    core=inventory('go')
    response=requests.get(url,timeout=20)
    response.raise_for_status()
    nodes=yaml.safe_load(response.content)['proxies']
    check(len(nodes)>0,'empty_nodes')
    log('count',len(nodes))
    digest=lambda e:hashlib.sha256(e.read_bytes()).hexdigest()
    old=digest(core)
    log('go_core',old)
    try: matrix.exercise(core,'go',nodes,log)
    except Exception as e: log('go_error',[type(e).__name__,getattr(e,'winerror',None),e.__traceback__.tb_next.tb_lineno])
    p.terminate()
    p.wait(15)
    sleep(3)
    p=start('new')
    core=inventory('rust')
    log('rust_core',digest(core))
    check(digest(core)!=old,'same_core')
    try: matrix.exercise(core,'rust',nodes,log)
    except Exception as e: log('rust_error',[type(e).__name__,getattr(e,'winerror',None),e.__traceback__.tb_next.tb_lineno])
    for tag in ['go','rust']:
        rows=report.get(tag+'_matrix',[])
        check(rows and all(r.get('http')==204 and isinstance(r.get('delay'),int) and r['delay']>0 for r in rows),'matrix')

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
    mouse.click(891,400)
    log('confirm',ok)
    log('import_start',stamp())
    paste()
    mouse.click(*ok)
    for _ in range(30):
        sleep(1)
        if profile(): break
    log('import_end',stamp())
    im=frame()
    if profile():
        for box in [(235,110,743,315),(244,439,738,545),(755,410,1248,548),(235,548,1279,799)]:
            ImageDraw.Draw(im).rectangle(box,fill='black')
    else:
        ImageDraw.Draw(im).rectangle((215,100,1279,800),fill='black')
    im.save(out/'after.png')
    check(profile(),'no_profile')
    log('imported',True)
    if os.environ['MODE']=='matrix': both(p)
    elif os.environ['MODE']=='formal': formal(p)
try:
    run()
except Exception as exc:
    import traceback
    log('failure',[type(exc).__name__,str(exc) if type(exc)==RuntimeError and re.fullmatch('[a-zA-Z_]+',str(exc)) else '',[x.lineno for x in traceback.extract_tb(exc.__traceback__) if x.filename==__file__]])
    raise SystemExit(1)
finally:
    (out/'summary.json').write_text(json.dumps(report,indent=2))
