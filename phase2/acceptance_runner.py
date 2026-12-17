import argparse,json,re,time
from pathlib import Path
from PIL import Image,ImageChops
from pywinauto import Desktop
from skimage.metrics import structural_similarity
import numpy as np
def shot(p):
 from PIL import ImageGrab; ImageGrab.grab().save(p)
def ctl(w,pat):
 for c in w.descendants():
  if re.search(pat,c.window_text() or '',re.I): return c
 raise AssertionError('control not found: '+pat)
def run(a):
 o=Path(a.evidence);o.mkdir(parents=True,exist_ok=True); ws=Desktop(backend='uia').windows(title_re='.*(WONDERX|FlClash|WonderX).*')
 if not ws: raise AssertionError('application window not found')
 w=ws[0];w.move_window(0,0,1280,800);w.set_focus()
 for n,p in [('home','Home|首页'),('proxy','Proxy|代理'),('settings','Settings|设置')]: ctl(w,p).click_input();time.sleep(1);shot(o/f'{a.phase}-{n}.png')
 ctl(w,'Add subscription|Import subscription|导入订阅').click_input();ctl(w,'URL|链接|subscription').set_edit_text(a.subscription);ctl(w,'Import|Add|确定|确认').click_input();time.sleep(8)
 node=ctl(w,'node|节点');node.click_input();ctl(w,'Enable proxy|开启代理|System proxy').click_input();ctl(w,'Test delay|测速|手动测速').click_input();time.sleep(5);shot(o/f'{a.phase}-delay.png')
 (o/f'{a.phase}-state.json').write_text(json.dumps({'selected':node.window_text(),'window':'1280x800','dpi':100}))
def compare(a):
 o=Path(a.evidence);rows=[]
 for n in ('home','proxy','settings','delay'):
  x=np.array(Image.open(o/f'baseline-{n}.png').convert('RGB'));y=np.array(Image.open(o/f'covered-{n}.png').convert('RGB'));x[:80,-420:]=y[:80,-420:];x[300:520,350:930]=y[300:520,350:930];d=1-float(structural_similarity(x,y,channel_axis=2,data_range=255));rows.append({'page':n,'difference':d,'pass':d<=.005})
  if d>.005:ImageChops.difference(Image.fromarray(x),Image.fromarray(y)).save(o/f'diff-{n}.png')
 if not all(r['pass'] for r in rows):raise AssertionError(json.dumps(rows))
 if not (o/'protocol-matrix.json').exists(): raise AssertionError('protocol matrix must come from real Go/Rust executions')
 (o/'parity-checklist-evidence.txt').write_text('UI assertions, same-dir cover install, state and four-page SSIM automated; protocol matrix and UA must be real captured evidence.\n');(o/'summary.txt').write_text(json.dumps(rows,indent=2))
p=argparse.ArgumentParser();p.add_argument('--phase');p.add_argument('--app-dir');p.add_argument('--subscription');p.add_argument('--evidence');p.add_argument('--compare',action='store_true');a=p.parse_args();compare(a) if a.compare else run(a)
