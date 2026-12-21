import gzip, json, os, plistlib, sqlite3, subprocess, tempfile, time, urllib.request, zlib
from pathlib import Path
import pyautogui
URL=os.environ["SUBSCRIPTION_URL"].strip(); APP=Path(os.environ["APP_BUNDLE"]); OUT=Path("screenshots")/("macOS-"+os.environ["WONDERX_ARCH"]); OUT.mkdir(parents=True,exist_ok=True)
info=plistlib.loads((APP/"Contents/Info.plist").read_bytes()); BIN=APP/"Contents/MacOS"/info["CFBundleExecutable"]
def launch(): return subprocess.Popen([str(BIN)],cwd=str(BIN.parent))
def stop(): subprocess.run(["pkill","-f",str(BIN)],capture_output=True); time.sleep(2)
def find_db():
    roots=[Path.home()/"Library/Application Support",Path.home()/"Library/Containers"]
    end=time.time()+30
    while time.time()<end:
        candidates=[]
        for root in roots:
            for db in root.rglob("database.sqlite"):
                try:
                    with sqlite3.connect(str(db),timeout=5) as c:
                        if c.execute("select 1 from sqlite_master where type='table' and name='profiles'").fetchone(): candidates.append(db)
                except Exception: pass
        if candidates: return max(candidates,key=lambda p:p.stat().st_mtime)
        time.sleep(2)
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
swift='''import CoreGraphics
let xs=CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as! [[String:Any]]
var best=0; var area:CGFloat=0
for x in xs { let o=(x[kCGWindowOwnerName as String] as? String ?? "").uppercased(); let n=x[kCGWindowName as String] as? String ?? ""; if o.contains("WONDER") || o.contains("FLCLASH") || n == "V1" { let b=x[kCGWindowBounds as String] as! [String:CGFloat]; let a=(b["Width"] ?? 0)*(b["Height"] ?? 0); if a > area { area=a; best=x[kCGWindowNumber as String] as! Int } } }
if best != 0 { print(best); exit(0) }
exit(1)
'''
def wid():
    d=Path(tempfile.mkdtemp()); s=d/"w.swift"; b=d/"w"; s.write_text(swift); subprocess.run(["swiftc",str(s),"-o",str(b)],check=True); return subprocess.check_output([str(b)],text=True).strip()
def shot(name): subprocess.run(["screencapture","-x","-o","-l",wid(),str(OUT/(name+".png"))],check=True); time.sleep(2)
if not URL: raise RuntimeError("subscription secret missing")
p=launch(); time.sleep(10); db=find_db(); seed(db); p.terminate(); stop(); p=launch(); time.sleep(25); time.sleep(3)
pyautogui.click(930,260); time.sleep(15); shot("light-running"); pyautogui.click(930,260); time.sleep(3); shot("light-idle"); pyautogui.click(650,300); time.sleep(2); pyautogui.click(650,410); time.sleep(4); subprocess.run(["osascript","-e",'tell application "System Events" to tell appearance preferences to set dark mode to true'],check=False); time.sleep(3); shot("dark-idle"); pyautogui.click(930,260); time.sleep(15); shot("dark-running"); stop()
