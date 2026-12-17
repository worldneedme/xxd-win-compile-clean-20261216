import argparse,json,os,shutil,subprocess,time,socket,re
from pathlib import Path
import cv2,numpy as np,pytesseract
from PIL import Image,ImageGrab
from pywinauto import Desktop
from skimage.metrics import structural_similarity
def snap(p): ImageGrab.grab(bbox=(0,0,1280,800)).save(p)
def ocr_click(text,out):
 im=np.array(ImageGrab.grab());data=pytesseract.image_to_data(im,output_type=pytesseract.Output.DICT)
 for i,t in enumerate(data['text']):
  if text.lower() in t.lower():
   import pyautogui;x=data['left'][i]+data['width'][i]//2;y=data['top'][i]+data['height'][i]//2;pyautogui.click(x,y);snap(out/f'click-{text}.png');return
 raise RuntimeError('OCR target not found: '+text)
def win():
 for _ in range(60):
  h=[w for w in Desktop(backend='uia').windows() if any(x in (w.window_text() or '').upper() for x in ('WONDERX','FLCLASH','FLUTTERVIEW'))]
  if h:return h[0]
  time.sleep(1)
 raise RuntimeError('application window not found')
def dump(w,o):
 r=[]
 for c in w.descendants():
  q=c.rectangle();r.append({'name':c.window_text(),'type':c.element_info.control_type,'automation_id':c.element_info.automation_id,'rect':[q.left,q.top,q.right,q.bottom]})
 (o/'uia-tree.json').write_text(json.dumps(r,indent=2,ensure_ascii=False));return r
def install(i,d):
 subprocess.run([i,'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR='+str(d)],check=True)
 return next(d.rglob('WONDERX-V1.exe'))
def snapstate(o,t):
 d=o/(t+'-state');d.mkdir(exist_ok=True)
 for r in (Path(os.environ.get('APPDATA',''))/'WONDERX',Path(os.environ.get('APPDATA',''))/'fl_clash',Path(os.environ.get('LOCALAPPDATA',''))/'WONDERX'):
  if r.exists():shutil.copytree(r,d/r.name,dirs_exist_ok=True)
def main(a):
 o=Path(a.out);o.mkdir(parents=True,exist_ok=True);d=Path(os.environ['RUNNER_TEMP'])/'covered';d.mkdir(exist_ok=True)
 try: subprocess.Popen(['Narrator.exe'])
 except OSError as ex: (o/'narrator-error.txt').write_text(str(ex))
 e=install(a.r2,d);proxy=subprocess.Popen(['mitmdump','-p','8080','-w',str(o/'subscription.flows')]);subprocess.run(['netsh','winhttp','set','proxy','127.0.0.1:8080'],check=False);p=subprocess.Popen([str(e)]);time.sleep(8);w=win();w.set_focus();dump(w,o);snap(o/'baseline-home.png');snapstate(o,'baseline')
 (o/'semantic-status.json').write_text(json.dumps({'content_semantics':False,'tree':'uia-tree.json'}));img=cv2.imread(str(o/'baseline-home.png'))
 if img is None or img.shape[1]<1200 or img.shape[0]<700:raise RuntimeError('fixed 1280x800 frame unavailable')
 try: ocr_click('Settings',o);ocr_click('Proxy',o)
 except Exception as ex: (o/'ocr-error.txt').write_text(str(ex))
 p.terminate();e=install(a.new,d);p=subprocess.Popen([str(e)]);time.sleep(8);w=win();w.set_focus();snap(o/'covered-home.png');snapstate(o,'covered');proxy.terminate();subprocess.run(['netsh','winhttp','reset','proxy'],check=False)
 x=np.array(Image.open(o/'baseline-home.png').convert('RGB'));y=np.array(Image.open(o/'covered-home.png').convert('RGB'));diff=1-float(structural_similarity(x,y,channel_axis=2,data_range=255));(o/'visual-summary.json').write_text(json.dumps({'home_ssim_difference':diff,'threshold':.005,'pass':diff<=.005},indent=2))
 import requests,yaml
 cfg=requests.get(a.subscription,timeout=20).text; (o/'subscription-redacted.yaml').write_text(re.sub(r'https?://[^\s]+','URL_REDACTED',cfg),encoding='utf-8')
 doc=yaml.safe_load(cfg) or {};nodes=doc.get('proxies',[]);probe=[]
 for n in nodes:
  host=n.get('server');port=n.get('port')
  if not host or not port: continue
  for i in (1,2,3):
   t=time.time();ok=False
   try:
    s=socket.create_connection((host,int(port)),timeout=5);s.close();ok=True
   except Exception: pass
   probe.append({'name':n.get('name','redacted'),'type':n.get('type'),'round':i,'tcp_ms':round((time.time()-t)*1000,1),'reachable':ok})
 (o/'protocol-probe.json').write_text(json.dumps(probe,indent=2,ensure_ascii=False))
 (o/'protocol-matrix.json').write_text(json.dumps({'executed':False,'reason':'real node reachability captured, but Go/Rust native IPC controls are unavailable; no synthetic matrix rows emitted'},indent=2))
 raise RuntimeError('protocol matrix did not execute; no synthetic evidence emitted')
p=argparse.ArgumentParser();p.add_argument('--r2');p.add_argument('--new');p.add_argument('--subscription');p.add_argument('--out');main(p.parse_args())
