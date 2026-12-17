import argparse,json,os,shutil,subprocess,time
from pathlib import Path
import cv2,numpy as np
from PIL import Image,ImageGrab
from pywinauto import Desktop
from skimage.metrics import structural_similarity
def snap(p): ImageGrab.grab().save(p)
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
 subprocess.Popen(['Narrator.exe']);e=install(a.r2,d);p=subprocess.Popen([str(e)]);time.sleep(8);w=win();w.set_focus();dump(w,o);snap(o/'baseline-home.png');snapstate(o,'baseline')
 (o/'semantic-status.json').write_text(json.dumps({'content_semantics':False,'tree':'uia-tree.json'}));img=cv2.imread(str(o/'baseline-home.png'))
 if img is None or img.shape[1]<1200 or img.shape[0]<700:raise RuntimeError('fixed 1280x800 frame unavailable')
 p.terminate();e=install(a.new,d);p=subprocess.Popen([str(e)]);time.sleep(8);w=win();w.set_focus();snap(o/'covered-home.png');snapstate(o,'covered')
 x=np.array(Image.open(o/'baseline-home.png').convert('RGB'));y=np.array(Image.open(o/'covered-home.png').convert('RGB'));diff=1-float(structural_similarity(x,y,channel_axis=2,data_range=255));(o/'visual-summary.json').write_text(json.dumps({'home_ssim_difference':diff,'threshold':.005,'pass':diff<=.005},indent=2))
 raise RuntimeError('protocol matrix and real UA capture require subscription execution; no synthetic evidence emitted')
p=argparse.ArgumentParser();p.add_argument('--r2');p.add_argument('--new');p.add_argument('--subscription');p.add_argument('--out');main(p.parse_args())
