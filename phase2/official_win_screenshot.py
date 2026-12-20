"""Official FlClash visual reference: fixed-coordinate clicks only."""
import argparse, json, subprocess, time
from pathlib import Path
import pyautogui
import pyperclip

def click(x, y):
    pyautogui.click(x, y); time.sleep(2)

def theme(dark):
    value = 0 if dark else 1
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' AppsUseLightTheme {value}; Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' SystemUsesLightTheme {value}"], check=False)
    time.sleep(4)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--url',required=True); ap.add_argument('--out',required=True)
    args=ap.parse_args(); out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    w,h=pyautogui.size(); x=w//2
    time.sleep(10)
    click(int(w*.81), int(h*.84))  # Disclaimer: Agree (1024x768 hosted template)
    # The official build opens a second confirmation sheet before entering the dashboard.
    statement = ("The Software itself does not provide any proxy server, node, subscription, "
                 "or network access service, and has no partnership, agency, or guarantee "
                 "relationship with any provider of such services.")
    click(int(w*.50), int(h*.62)); pyautogui.hotkey('ctrl', 'a'); pyperclip.copy(statement); pyautogui.hotkey('ctrl', 'v')
    click(int(w*.58), int(h*.80)); time.sleep(3)
    click(int(w*.81), int(h*.84)); time.sleep(5)  # Disclaimer: Agree after the restatement is confirmed
    time.sleep(5)
    # Dashboard / Profiles / Add profile / Link / URL / Submit.
    click(x, int(h*.86)); click(x, int(h*.38)); click(x, int(h*.47)); click(x, int(h*.52))
    pyautogui.write(args.url, interval=0.001); click(int(w*.72), int(h*.70)); time.sleep(20)
    for dark,name in ((False,'light'),(True,'dark')):
        theme(dark)
        pyautogui.screenshot(str(out/f'{name}-idle.png'))
        click(int(w*.85), int(h*.315)); time.sleep(12)  # Dashboard power button
        pyautogui.screenshot(str(out/f'{name}-running.png'))
        click(int(w*.85), int(h*.315)); time.sleep(4)
    (out/'README.txt').write_text('Official concord-net/FlClash v0.9.6 Windows amd64 Release; fixed-coordinate screenshots; no OCR or gates.\n')

if __name__ == '__main__': main()
