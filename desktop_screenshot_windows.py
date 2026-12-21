import ctypes, gzip, json, os, sqlite3, subprocess, time, urllib.request, zlib
from pathlib import Path
from PIL import Image
import pyautogui, win32con, win32gui, win32ui

URL = os.environ["SUBSCRIPTION_URL"].strip()
EXE = Path(os.environ["APP_EXE"])
OUT = Path("screenshots") / ("Win-" + os.environ["WONDERX_ARCH"])
OUT.mkdir(parents=True, exist_ok=True)

def launch(): return subprocess.Popen([str(EXE)], cwd=str(EXE.parent))
def stop(): subprocess.run(["taskkill", "/IM", EXE.name, "/F"], capture_output=True); time.sleep(2)
def find_db():
    candidates=[]
    for root in (Path(os.environ["APPDATA"]), Path(os.environ["LOCALAPPDATA"])):
        for db in root.rglob("database.sqlite"):
            try:
                with sqlite3.connect(str(db),timeout=5) as c:
                    if c.execute("select 1 from sqlite_master where type='table' and name='profiles'").fetchone(): candidates.append(db)
            except Exception: pass
    if candidates: return max(candidates,key=lambda p:p.stat().st_mtime)
    raise RuntimeError("app database was not created")
def seed(db):
    payload=urllib.request.urlopen(urllib.request.Request(URL,headers={"User-Agent":"WONDERX-V1/0.9.7"}),timeout=30).read()
    if payload[:2]==b"\x1f\x8b": payload=gzip.decompress(payload)
    elif payload[:2] in (b"x\x9c",b"x\xda",b"x\x01"):
        try: payload=zlib.decompress(payload)
        except zlib.error: pass
    home=db.parent; pid=1900000000000000999; prof=home/"profiles"; prof.mkdir(parents=True,exist_ok=True); (prof/f"{pid}.yaml").write_bytes(payload)
    with sqlite3.connect(str(db),timeout=20) as c: c.execute("INSERT OR REPLACE INTO profiles (id,type,label,url,extend_type,last_update_date,auto_update_duration_millis,auto_update,selected_map,unfold_set) VALUES (?,?,?,?,?,?,?,?,?,?)",(pid,"url","V1 live",URL,"standard",int(time.time()*1000),86400000,1,"{}","[]")); c.commit()
    prefs=home/"shared_preferences.json"; data={}
    if prefs.exists():
        try: data=json.loads(prefs.read_text())
        except Exception: pass
    data["config"]=json.dumps({"currentProfileId":pid},separators=(",",":")); prefs.write_text(json.dumps(data,separators=(",",":")))
def hwnd():
    found=[]
    def visit(h,_):
        t=win32gui.GetWindowText(h).strip().upper()
        if win32gui.IsWindowVisible(h) and (t=="V1" or "WONDERX" in t): found.append(h)
    win32gui.EnumWindows(visit,None)
    if not found: raise RuntimeError("V1 HWND not found")
    return found[0]
def shot(h,name):
    l,t,r,b=win32gui.GetWindowRect(h); w=max(1,r-l); ht=max(1,b-t); dc=win32gui.GetWindowDC(h); src=win32ui.CreateDCFromHandle(dc); dst=src.CreateCompatibleDC(); bmp=win32ui.CreateBitmap(); bmp.CreateCompatibleBitmap(src,w,ht); dst.SelectObject(bmp)
    try:
        if not ctypes.windll.user32.PrintWindow(h,dst.GetSafeHdc(),2): raise RuntimeError("PrintWindow failed")
        Image.frombuffer("RGB",(w,ht),bmp.GetBitmapBits(True),"raw","BGRX",0,1).copy().save(OUT/(name+".png"))
    finally: win32gui.DeleteObject(bmp.GetHandle()); dst.DeleteDC(); src.DeleteDC(); win32gui.ReleaseDC(h,dc)
def click(x,y): pyautogui.click(x,y); time.sleep(2)
if not URL: raise RuntimeError("subscription secret missing")
p=launch(); time.sleep(10); db=find_db(); seed(db); p.terminate(); stop(); p=launch(); time.sleep(25); h=hwnd(); win32gui.ShowWindow(h,win32con.SW_RESTORE); win32gui.SetWindowPos(h,win32con.HWND_TOP,0,0,1280,800,win32con.SWP_SHOWWINDOW); time.sleep(3)
left,top,right,bottom=win32gui.GetWindowRect(h); play=(left+int((right-left)*.91),top+int((bottom-top)*.27))
shot(h,"light-idle"); click(*play); time.sleep(15); shot(h,"light-running"); click(*play); time.sleep(3); subprocess.run(["powershell","-NoProfile","-Command","Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' AppsUseLightTheme 0; Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' SystemUsesLightTheme 0"],check=False); time.sleep(3); shot(h,"dark-idle"); click(*play); time.sleep(15); shot(h,"dark-running"); stop()
