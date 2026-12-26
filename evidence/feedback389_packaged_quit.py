"""Disposable packaged UI Quit acceptance; never signals processes for success."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request

W = Path(__file__).resolve().parents[1]
E = W / 'evidence' / 'feedback389-packaged'
E.mkdir(exist_ok=True)
APP = W / 'src-tauri/target/debug/bundle/macos/ATC.app/Contents/MacOS/atc'
CONFIG = Path('/Users/mcole_studio/AI_Stack/agents/stack_overflow/evidence/restore-webview/custom-cmdq/fresh-home2/config.local.yaml')

def run(*args):
    return subprocess.run(args, capture_output=True, text=True)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def ax(code):
    r = run('/usr/bin/osascript', '-e', 'tell application "System Events" to tell process "atc"', '-e', code, '-e', 'end tell')
    if r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout

route = os.environ.get('QUIT_ROUTE', 'cmdq')
label = os.environ.get('QUIT_LABEL', route)
h = E / (label + '-home')
h.mkdir(exist_ok=False)
(h / 'config.local.yaml').write_bytes(CONFIG.read_bytes())
(h / 'user-data.txt').write_text('Disposable user data must survive ordinary Quit.\n')
before = {str(p): sha(p) for p in [h / 'config.local.yaml', h / 'user-data.txt']}
t = Path('/tmp/atc389-finish-' + label)
t.mkdir(exist_ok=False)
for _ in range(120):
    with socket.socket() as s:
        try:
            s.bind(('127.0.0.1', 8420))
            break
        except OSError:
            time.sleep(.25)
else:
    raise RuntimeError('port not bindable before launch')
p = subprocess.Popen([str(APP)], cwd='/', env={'HOME': str(h), 'ATC_HOME': str(h), 'TMUX_TMPDIR': str(t), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'}, stdout=(E / (label + '-native.log')).open('w'), stderr=subprocess.STDOUT)
state = {'route': route, 'pid': p.pid, 'home': str(h), 'tmux': str(t), 'app': str(APP), 'before': before}
(E / (label + '-state.json')).write_text(json.dumps(state, indent=2))
for _ in range(150):
    try:
        health = json.load(urllib.request.urlopen('http://127.0.0.1:8420/api/health', timeout=1))
        status = json.load(urllib.request.urlopen('http://127.0.0.1:8420/api/tower/status', timeout=1))
        assert status['auto_start_allowed'] is False
        break
    except OSError:
        if p.poll() is not None:
            raise RuntimeError('native exited before readiness')
        time.sleep(.2)
else:
    raise RuntimeError('readiness timeout')
time.sleep(float(os.environ.get('DASHBOARD_WAIT', '12')))
if os.environ.get('CAPTURE_AX'):
    (E / (label + '-ax.txt')).write_text(ax('get entire contents of front window'))
ps = run('ps', '-axo', 'pid,ppid,command').stdout
(E / (label + '-before-ps.txt')).write_text(ps)
children = []
parents = {p.pid}
for _ in range(3):
    for line in ps.splitlines()[1:]:
        fields = line.strip().split(None, 2)
        if len(fields) == 3 and int(fields[1]) in parents and int(fields[0]) not in parents:
            children.append(int(fields[0])); parents.add(int(fields[0]))
state['children'] = children
backend_log = h / '.atc/logs/desktop-backend.log'
log_before = backend_log.read_text()
state['dashboard_websocket_open'] = '"WebSocket /ws" [accepted]' in log_before and 'connection closed' not in log_before
(E / (label + '-backend-before.log')).write_text(log_before)
state['health'] = health
state['tmux_before'] = run('/opt/homebrew/bin/tmux', '-S', str(t / 'tmux-501/default'), 'list-panes', '-a', '-F', '#{pid}|#{pane_pid}|#{socket_path}').stdout
(E / (label + '-sockets.txt')).write_text(run('/usr/sbin/lsof', '-nP', '-iTCP:8420').stdout)
(E / (label + '-state.json')).write_text(json.dumps(state, indent=2))
print('READY', json.dumps(state), flush=True)
# Genuine native keyboard/menu events; no backend shutdown endpoint or invoke helper.
if route == 'cmdq':
    action = ax('set frontmost to true\ndelay 0.3\nkeystroke "q" using command down')
else:
    action = ax('set frontmost to true\nclick menu item "Quit ATC" of menu "ATC" of menu bar item "ATC" of menu bar 1')
(E / (label + '-action.txt')).write_text(action)
try:
    rc = p.wait(timeout=30)
except subprocess.TimeoutExpired:
    rc = None
alive = [pid for pid in [p.pid] + children if run('kill', '-0', str(pid)).returncode == 0]
listener = run('/usr/sbin/lsof', '-nP', '-iTCP:8420', '-sTCP:LISTEN').stdout
tmux = run('/opt/homebrew/bin/tmux', '-S', str(t / 'tmux-501/default'), 'list-panes', '-a')
after = {path: sha(Path(path)) for path in before}
verdict = {'route': route, 'returncode': rc, 'alive': alive, 'listener': listener, 'tmux_returncode': tmux.returncode, 'tmux_stdout': tmux.stdout, 'tmux_stderr': tmux.stderr, 'data_unchanged': before == after, 'database_retained': (h / 'atc.db').exists(), 'pass': rc == 0 and not alive and not listener and tmux.returncode != 0 and before == after}
verdict['dashboard_websocket_open'] = state['dashboard_websocket_open']
verdict['pass'] = verdict['pass'] and state['dashboard_websocket_open']
(E / (label + '-verdict.json')).write_text(json.dumps(verdict, indent=2))
print(json.dumps(verdict, indent=2), flush=True)
assert verdict['pass'], verdict
