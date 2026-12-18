import argparse,json,os,subprocess,time,socket
from pathlib import Path
import numpy as np,requests,yaml,pytesseract
from PIL import Image,ImageGrab
from pywinauto import Desktop
from skimage.metrics import structural_similarity
FRAME=(0,0,1280,800)
def snap(p): ImageGrab.grab(bbox=FRAME).save(p)
def ocr_pos(text):
 d=pytesseract.image_to_data(np.array(ImageGrab.grab()),output_type=pytesseract.Output.DICT)
 for i,t in enumerate(d['text']):
  if text.lower() in t.lower() and d['width'][i]>0:return [d['left'][i]+d['width'][i]//2,d['top'][i]+d['height'][i]//2]
 raise RuntimeError('OCR target not found: '+text)
def click_at(pos):
 import pyautogui;pyautogui.click(*pos);time.sleep(2)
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
 (o/'uia-tree.json').write_text(json.dumps(r,indent=2,ensure_ascii=False))
def install(i,d):
 subprocess.run([i,'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR='+str(d)],check=True);return next(d.rglob('WONDERX-V1.exe'))
def state_summary(o,t):
 fields=[]
 for r in (Path(os.environ.get('APPDATA',''))/'WONDERX',Path(os.environ.get('APPDATA',''))/'fl_clash',Path(os.environ.get('LOCALAPPDATA',''))/'WONDERX'):
  if r.exists():fields += [str(x.relative_to(r)).replace('\\','/') for x in r.rglob('*') if x.is_file()]
 (o/(t+'-state-fields.json')).write_text(json.dumps(sorted(set(fields)),indent=2));return set(fields)
def pipe_inventory(d):
 ps="Get-Process | Where-Object {$_.ProcessName -match 'wonderx|flclash|sing|mihomo|concord'} | Select-Object ProcessName,Id,Path | ConvertTo-Json -Compress"
 pipes=subprocess.run(['powershell','-NoProfile','-Command',"Get-ChildItem '\\\\.\\pipe\\' | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress"],capture_output=True,text=True).stdout
 procs=subprocess.run(['powershell','-NoProfile','-Command',ps],capture_output=True,text=True).stdout
 return {'processes':procs,'pipes':pipes,'install_files':[str(x.relative_to(d)).replace('\\','/') for x in d.rglob('*') if x.is_file()]}
def tcp_probe(nodes):
 out=[]
 for idx,n in enumerate(nodes,1):
  if not n.get('server') or not n.get('port'):continue
  for rnd in (1,2,3):
   t=time.time();result='ok'
   try:s=socket.create_connection((n['server'],int(n['port'])),timeout=5);s.close()
   except Exception as ex:result=type(ex).__name__
   out.append({'node_index':idx,'protocol':n.get('type'),'kernel':'pipe-client-unavailable','round':rnd,'ms':round((time.time()-t)*1000,1),'result':result})
 return out
def main(a):
 o=Path(a.out);o.mkdir(parents=True,exist_ok=True);d=Path(os.environ['RUNNER_TEMP'])/'covered';d.mkdir(exist_ok=True)
 try:ip=requests.get('https://api.ipify.org',timeout=10).text.strip()
 except Exception:ip='unavailable'
 (o/'runner-window.json').write_text(json.dumps({'runner_ip':ip,'window_start_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'path':'/api/v1/client/subscribe'},indent=2))
 try:subprocess.Popen(['Narrator.exe'])
 except OSError as ex:(o/'narrator-error.txt').write_text(str(ex))
 r2=install(a.r2,d);p=subprocess.Popen([str(r2)]);time.sleep(8);w=win();w.set_focus();dump(w,o);snap(o/'r2-home.png');r2state=state_summary(o,'r2');(o/'pipe-r2.json').write_text(json.dumps(pipe_inventory(d),indent=2));positions={}
 for label in ('Settings','Proxy'):
  try:positions[label]=ocr_pos(label);click_at(positions[label]);snap(o/f'r2-{label}.png')
  except Exception as ex:(o/'ocr-error.txt').write_text(str(ex))
 p.terminate();p.wait(timeout=10);new=install(a.new,d);p=subprocess.Popen([str(new)]);time.sleep(8);w=win();w.set_focus();snap(o/'new-home.png');newstate=state_summary(o,'new');(o/'pipe-new.json').write_text(json.dumps(pipe_inventory(d),indent=2))
 for label,pos in positions.items():
  try:click_at(pos);snap(o/f'new-{label}.png')
  except Exception as ex:(o/'ocr-error.txt').write_text(str(ex))
 pairs=[]
 for label in ('home','Settings','Proxy'):
  rp=o/f'r2-{label}.png';npth=o/f'new-{label}.png'
  if rp.exists() and npth.exists():
   x=np.array(Image.open(rp).convert('RGB'));y=np.array(Image.open(npth).convert('RGB'));score=float(structural_similarity(x,y,channel_axis=2,data_range=255));pairs.append({'screen':label,'ssim':score,'pass':score>=.995})
  else:pairs.append({'screen':label,'ssim':None,'pass':False,'error':'coordinate screenshot unavailable'})
 (o/'visual-summary.json').write_text(json.dumps({'threshold':.995,'screens':pairs,'pass':all(x['pass'] for x in pairs)},indent=2));p.terminate();p.wait(timeout=10);(o/'state-summary.json').write_text(json.dumps({'before_count':len(r2state),'after_count':len(newstate),'same_field_set':r2state==newstate},indent=2))
 doc=yaml.safe_load(requests.get(a.subscription,timeout=20).text) or {}; (o/'protocol-probe.json').write_text(json.dumps(tcp_probe(doc.get('proxies',[])),indent=2,ensure_ascii=False));(o/'protocol-matrix.json').write_text(json.dumps({'executed':False,'reason':'pipe inventory captured; no approved pipe client executable was present in either install directory'},indent=2));raise RuntimeError('protocol matrix did not execute; pipe client unavailable')
p=argparse.ArgumentParser();p.add_argument('--r2');p.add_argument('--new');p.add_argument('--subscription');p.add_argument('--out');main(p.parse_args())
