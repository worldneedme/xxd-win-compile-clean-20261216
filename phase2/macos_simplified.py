"""Hosted macOS screenshot handoff: fixed coordinate clicks only."""
import argparse, json, subprocess, time
from pathlib import Path
import pyautogui

def click(x, y):
    pyautogui.click(x, y); time.sleep(2)

def shot(path):
    subprocess.run(["screencapture", "-x", str(path)], check=True)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--url", required=True)
    args=ap.parse_args(); out=Path(args.out); out.mkdir(parents=True, exist_ok=True)
    w,h=pyautogui.size(); x=w//2
    time.sleep(8); shot(out/"startup.png")
    click(x, int(h*.82)); click(x, int(h*.42)); click(x, int(h*.52)); click(x, int(h*.45))
    pyautogui.write(args.url, interval=0.001); click(int(w*.72), int(h*.70)); time.sleep(20)
    for dark,name in ((False,"light"),(True,"dark")):
        subprocess.run(["osascript","-e",f'tell application "System Events" to tell appearance preferences to set dark mode to {str(dark).lower()}'],check=False)
        time.sleep(3); shot(out/f"{name}-idle.png"); click(int(w*.78),int(h*.48)); time.sleep(12)
        shot(out/f"{name}-running.png"); click(int(w*.78),int(h*.48));
        trace=subprocess.run(["curl","-sS","--max-time","25","-x","http://127.0.0.1:7890","https://www.cloudflare.com/cdn-cgi/trace"],capture_output=True,text=True,check=False).stdout
        country=next((line.split("=",1)[1] for line in trace.splitlines() if line.startswith("loc=")),"unknown")
        (out/f"{name}-country.json").write_text(json.dumps({"theme":name,"exit_country":country.upper()}))

if __name__ == "__main__": main()
