"""Check V1's own macOS window and persisted import on a hosted desktop."""
import io
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import time
import urllib.parse

import AppKit
import Quartz
import pyautogui
from PIL import Image
from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue

Path = pathlib.Path
out = Path('evidence')
safe = out / 'verified'
safe.mkdir(parents=True, exist_ok=True)
app = Path(os.environ['APP_BUNDLE']).resolve()


def call(args, **kwargs):
    return subprocess.run(args, capture_output=True, timeout=40, **kwargs)


def find_window():
    for p in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        if not p.bundleURL() or Path(p.bundleURL().path()).resolve() != app:
            continue
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
        for w in windows or []:
            if w.get('kCGWindowOwnerPID') != p.processIdentifier() or w.get('kCGWindowLayer') != 0:
                continue
            rect = w['kCGWindowBounds']
            if rect['Width'] >= 550 and rect['Height'] >= 300:
                return p, int(w['kCGWindowNumber']), rect


def snapshot(tag):
    found = find_window()
    if not found:
        raise RuntimeError('missing application window')
    proc, number, r = found
    proc.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
    file = out / (tag + '.png')
    if call(['screencapture', '-x', '-o', '-l', str(number), str(file)]).returncode:
        raise RuntimeError('window capture failed')
    with Image.open(file) as im:
        kx, ky = r['Width']/im.width, r['Height']/im.height
    words = {}
    for mode in ('11', '6'):
        ocr = call(['tesseract', str(file), 'stdout', '--psm', mode, 'tsv'])
        if ocr.returncode:
            raise RuntimeError('window recognition failed')
        for line in ocr.stdout.decode(errors='replace').splitlines()[1:]:
            fields = line.split('\t')
            if len(fields) != 12:
                continue
            x, y, w, h = map(int, fields[6:10])
            word = fields[-1].strip().lower()
            if word:
                words[word] = (round(r['X']+(x+w/2)*kx), round(r['Y']+(y+h/2)*ky))
    allowed = {'confirm','profile','profiles','add','cancel','dashboard','proxies','start',
               'running','retry','stop','rule','error','startup','failed','update','direct','global'}
    print(tag, 'window', int(r['Width']), int(r['Height']), 'labels', sorted(allowed & words.keys()),flush=True)
    return words, r


def stored():
    for root in [Path.home()/'Library/Application Support', Path.home()/'Library/Containers']:
        for db in root.rglob('database.sqlite'):
            if not any(f.stat().st_size for f in (db.parent/'profiles').glob('*.yaml')):
                continue
            try:
                with sqlite3.connect(db.as_uri()+'?mode=ro', uri=True) as conn:
                    if conn.execute('SELECT count(*) FROM profiles').fetchone()[0] > 0:
                        return db
            except sqlite3.Error:
                pass


def main():
    url = os.environ['SUBSCRIPTION_URL'].strip()
    if not url:
        raise RuntimeError('missing input')
    for _ in range(45):
        found = find_window()
        if found:
            break
        time.sleep(1)
    if not found:
        raise RuntimeError('V1 window did not appear')
    proc = found[0]
    root = AXUIElementCreateApplication(proc.processIdentifier())
    for attr in ('AXManualAccessibility','AXEnhancedUserInterface'):
        AXUIElementSetAttributeValue(root, attr, True)
    time.sleep(5)
    snapshot('startup')
    if stored():
        raise RuntimeError('pre-existing profile on test runner')
    link = 'clash://install-config?' + urllib.parse.urlencode({'url':url})
    result = call(['open', '-a', str(app), link])
    if result.returncode:
        raise RuntimeError('macOS URL dispatch failed')
    clicked = False
    for n in range(9):
        time.sleep(4)
        if stored():
            break
        words, r = snapshot('confirm')
        if not clicked and {'confirm','cancel'}.issubset(words):
            pyautogui.click(*words['confirm'])
            clicked = True
    db = stored()
    if not db:
        raise RuntimeError('application did not commit the imported profile')
    print('profile file and database row verified', flush=True)
    words, r = snapshot('imported')
    if 'dashboard' in words:
        pyautogui.click(*words['dashboard'])
        time.sleep(3)
    words, r = snapshot('idle')
    if 'dashboard' not in words or 'confirm' in words:
        raise RuntimeError('dashboard not ready')
    pyautogui.click(*(words.get('start') or (r['X']+r['Width']*.89, r['Y']+r['Height']*.29)))
    for _ in range(10):
        time.sleep(4)
        result = call(['curl','-fsS','--max-time','8','--noproxy','','-x','http://127.0.0.1:7890',
                       'https://www.cloudflare.com/cdn-cgi/trace'])
        code=re.search(rb'(?m)^loc=([A-Z]{2})\s*$',result.stdout)
        if not result.returncode and code:
            break
    words, r = snapshot('started')
    if not code or result.returncode or 'failed' in words:
        raise RuntimeError('active proxy exit could not be verified')
    for _ in range(3):
        result=call(['curl','-fsS','--max-time','18','--noproxy','','-x','http://127.0.0.1:7890',
                     '-o','/dev/null','-w','%{http_code}','https://www.gstatic.com/generate_204'])
        if result.returncode or result.stdout != b'204':
            raise RuntimeError('three proxied HTTP 204 responses required')
    (safe/'exit.json').write_text(json.dumps(dict(exit_country=code[1].decode(),responses=3)))
    print('macOS live proxy triplet verified',flush=True)


if __name__ == '__main__':
    main()
