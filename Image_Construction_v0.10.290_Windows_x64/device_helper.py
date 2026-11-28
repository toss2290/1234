"""Own an isolated headless browser process, never the user's browser profile."""
import os, signal, subprocess, sys
from pathlib import Path

def browser_candidates():
    if sys.platform == 'darwin':
        apps = ('Google Chrome.app/Contents/MacOS/Google Chrome',
                'Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
                'Chromium.app/Contents/MacOS/Chromium')
        return [root / app for root in (Path('/Applications'), Path.home() / 'Applications') for app in apps]
    roots = [os.environ.get('PROGRAMFILES', ''), os.environ.get('PROGRAMFILES(X86)', ''), os.environ.get('LOCALAPPDATA', '')]
    return [Path(root) / suffix for root in roots if root for suffix in ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe')]

def launch(url, folder):
    executable = next((path for path in browser_candidates() if path.is_file()), None)
    if executable is None:
        raise RuntimeError('Device transfer needs Microsoft Edge or Google Chrome installed on this computer')
    profile = Path(folder) / 'connection_profile'
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if sys.platform == 'win32':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    else:
        kwargs['start_new_session'] = True
    return subprocess.Popen([str(executable), '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--user-data-dir=' + str(profile), url], **kwargs)

def close(process):
    if process is None or process.poll() is not None:
        return
    if sys.platform == 'win32':
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=10)
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
    except ProcessLookupError:
        pass
