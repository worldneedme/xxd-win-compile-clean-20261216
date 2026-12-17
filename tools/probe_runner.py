import argparse,json,time
from pathlib import Path
from pywinauto import Desktop
from PIL import ImageGrab
p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();o=Path(a.out);o.mkdir(parents=True,exist_ok=True)
for _ in range(60):
 w=[x for x in Desktop(backend='uia').windows() if 'WONDERX' in (x.window_text() or '').upper() or 'FLCLASH' in (x.window_text() or '').upper()]
 if w:break
 time.sleep(1)
if not w: raise SystemExit('WONDERX window not found')
win=w[0];win.move_window(0,0,1280,800);win.set_focus();ImageGrab.grab().save(o/'probe-home.png')
tree=[]
for c in win.descendants():
 r=c.rectangle();tree.append({'name':c.window_text(),'control_type':c.element_info.control_type,'automation_id':c.element_info.automation_id,'rect':[r.left,r.top,r.right,r.bottom]})
(o/'uia-tree.json').write_text(json.dumps(tree,indent=2,ensure_ascii=False));(o/'probe-meta.json').write_text(json.dumps({'window':win.window_text(),'size':[1280,800],'dpi':100}))
