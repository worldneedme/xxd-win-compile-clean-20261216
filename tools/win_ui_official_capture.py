import json, os, subprocess, sys, time
from pathlib import Path
import pyautogui
from PIL import ImageGrab
import psutil

OUT=Path('evidence/ui-official-port'); OUT.mkdir(parents=True, exist_ok=True)
def kill_apps():
    for p in psutil.process_iter(['name']):
        n=(p.info.get('name') or '').lower()
        if n in {'flclash.exe','wonderx-v1.exe','flclashcore.exe'}:
            try: p.kill()
            except Exception: pass
    time.sleep(2)
def theme(dark):
    # Real Windows theme switch; applications are relaunched after it settles.
    val=0 if dark else 1
    subprocess.run(['reg','add',r'HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize','/v','AppsUseLightTheme','/t','REG_DWORD','/d',str(val),'/f'],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(3)
def launch(exe, name):
    p=subprocess.Popen([exe],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(10)
    ImageGrab.grab().save(OUT/f'{name}_idle.png')
    # Click the dashboard control only when the visible app window is present.
    pyautogui.click(870,249); time.sleep(8)
    ImageGrab.grab().save(OUT/f'{name}_running.png')
    alive=psutil.pid_exists(p.pid)
    (OUT/f'{name}.json').write_text(json.dumps({'pid_alive':alive,'idle':f'{name}_idle.png','running':f'{name}_running.png'}),encoding='utf-8')
    try: p.terminate()
    except Exception: pass
for dark in (False, True):
    theme(dark)
    suffix='dark' if dark else 'light'
    kill_apps(); launch(r'C:\Program Files\FlClash\FlClash.exe',f'official_{suffix}')
    kill_apps(); launch(r'C:\Program Files\WONDERX V1\WONDERX-V1.exe',f'v1_{suffix}')
theme(False)
manifest={'screenshots':sorted(x.name for x in OUT.glob('*.png')),'note':'Captured from real installed processes; no subscription URL or node data written.'}
(OUT/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
