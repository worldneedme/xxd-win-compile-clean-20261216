"""Hosted Windows arm64 screenshot handoff: fixed coordinate clicks only."""
import argparse, time
from pathlib import Path
import pyautogui

def click(x,y): pyautogui.click(x,y); time.sleep(2)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--url',required=True); ap.add_argument('--out',required=True)
    args=ap.parse_args(); out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    w,h=pyautogui.size(); x=w//2; time.sleep(10)
    click(x,int(h*.86)); click(x,int(h*.38)); click(x,int(h*.47)); click(x,int(h*.52))
    pyautogui.write(args.url, interval=.001); click(int(w*.72),int(h*.70)); time.sleep(20)
    for dark,name in ((False,'light'),(True,'dark')):
        click(int(w*.94),int(h*.94)); click(int(w*.78),int(h*.32)); click(int(w*.50),int(h*.86)); time.sleep(4)
        pyautogui.screenshot(str(out/f'{name}-idle.png')); click(int(w*.78),int(h*.48)); time.sleep(12)
        pyautogui.screenshot(str(out/f'{name}-running.png')); click(int(w*.78),int(h*.48)); time.sleep(4)
    (out/'README.txt').write_text('Win arm64 package; fixed-coordinate screenshots; no OCR or semantic gate.\n')

if __name__=='__main__': main()
