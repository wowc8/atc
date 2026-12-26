#!/usr/bin/env python3
"""Opt-in disposable Wry/registered-IPC acceptance variant; never production enablement.

Generated source only is modified. Requires explicit prior artifact, provenance,
existing authorized signer custody, and private/reusable unoccupied Cargo cache.
"""
from __future__ import annotations
import argparse
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = '9.0.0'

def snapshot(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}

def run(args, **kw):
    return subprocess.run([str(a) for a in args], check=True, **kw)

def replace(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1, (path, old)
    path.write_text(text.replace(old, new))

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--frontend-dist', type=Path)
    p.add_argument('--app', type=Path, required=True)
    p.add_argument('--provenance', type=Path, required=True)
    p.add_argument('--target', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--custody', type=Path, required=True)
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--run', action='store_true')
    p.add_argument('--rollback', action='store_true', help='Inject candidate generation-2 startup refusal in generated acceptance source only')
    a = p.parse_args()
    # Cross-checkout acceptance serialization; a bind probe alone is not a lock.
    import fcntl
    exclusive = open('/private/tmp/atc-packaged-update-8420.acceptance.lock', 'a')
    fcntl.flock(exclusive.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    a.output.mkdir(parents=True, exist_ok=True)
    assert snapshot(a.app) == json.loads(a.provenance.read_text()), 'prior artifact mismatch'
    production = ROOT / 'src-tauri/src/signed_update.rs'
    production_before = production.read_bytes()
    assert b'const SIGNED_FIXTURE_ACCEPTED: bool = false;' in production_before
    for name, mode in [('', 0o700), ('updater.key', 0o600), ('password', 0o600), ('updater.key.pub', 0o600)]:
        f = a.custody / name
        assert not f.is_symlink() and f.stat().st_uid == os.getuid()
        assert stat.S_IMODE(f.stat().st_mode) == mode
    # Refuse a competing backend; never stop another owner.
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', 8420))
    work = Path(tempfile.mkdtemp(prefix='atc-pu-', dir='/private/tmp')).resolve()
    result = {'production_gate': False, 'work': str(work), 'source_head': subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(), 'prior_app': str(a.app), 'prior_manifest_verified': True, 'complete': False}
    (a.output / 'result.json').write_text(json.dumps(result, indent=2))
    source = work / 'source'
    source.mkdir()
    # Copy only native sources; no edits or mutable cache links to the author checkout.
    shutil.copytree(ROOT / 'src-tauri', source / 'src-tauri', ignore=shutil.ignore_patterns('target', 'binaries'))
    cfgpath = source / 'src-tauri/tauri.conf.json'
    cfg = json.loads(cfgpath.read_text())
    assert cfg['plugins']['updater']['pubkey'].strip() == (a.custody / 'updater.key.pub').read_text().strip()
    dist = a.frontend_dist or a.app.parents[5] / 'frontend/dist'
    assert dist.is_dir(), dist
    cfg['build']['frontendDist'] = str(dist)
    cfg['bundle']['externalBin'] = []
    cfg['bundle']['active'] = False
    cfg['plugins']['updater']['dangerousInsecureTransportProtocol'] = True
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), lambda *args, **kw: http.server.SimpleHTTPRequestHandler(*args, directory=str(work), **kw))
    url = f'http://127.0.0.1:{server.server_port}'
    cfg['plugins']['updater']['endpoints'] = [url + '/feed.json']
    cfgpath.write_text(json.dumps(cfg, indent=2))
    su = source / 'src-tauri/src/signed_update.rs'
    # The false production constant remains present even in generated source.
    replace(su, 'SIGNED_FIXTURE_ACCEPTED && cfg!', 'true && cfg!')
    text = su.read_text().replace('!SIGNED_FIXTURE_ACCEPTED || !cfg!', 'false || !cfg!')
    text = text.replace('update.download_url.scheme() != "https"', 'update.download_url.scheme() != "http" || update.download_url.host_str() != Some("127.0.0.1")')
    text = text.replace('.https_only(true)', '.https_only(false)')
    text = text.replace('.map_err(|_| "updater_configuration_invalid")?', '.map_err(|e| { eprintln!("fixture updater builder: {e}"); "updater_configuration_invalid" })?')
    text = text.replace('.map_err(|_| "signed_install_failed")', '.map_err(|_| "signed_install_failed").inspect(|_| { if let Ok(home) = std::env::var("ATC_HOME") { let _ = std::fs::write(std::path::Path::new(&home).join(".atc/fixture-signed-installed"), b"verified installer returned success"); } })')
    su.write_text(text)
    lib = source / 'src-tauri/src/lib.rs'
    replace(lib, 'pub fn run() {', '''pub fn run() {''')
    # Actual Wry page invokes existing registered commands, not direct Rust calls.
    js = r'''if (!window.__ATC_ACCEPTANCE_STARTED__) { window.__ATC_ACCEPTANCE_STARTED__ = true; setTimeout(async () => {
      const invoke = window.__TAURI_INTERNALS__.invoke;
      const record = async (stage, value) => invoke('acceptance_record', {stage, value: JSON.stringify(value)});
      try {
        await record('startup_error', await invoke('backend_startup_error'));
        let baseline = null;
        for (let n = 0; n < 60; n++) {
          try { baseline = await invoke('acceptance_baseline'); break; }
          catch(e) { if(n === 59) throw e; await new Promise(r => setTimeout(r, 500)); }
        }
        await record('baseline_ready', baseline);
        if (window.__ATC_RESTART_ONLY__) { await record('restart_ready', baseline); return; }
        const prepared = await invoke('updater_prepare'); await record('prepared', prepared);
        try { await invoke('updater_install_confirmed', {confirmed:false,candidateId:prepared.candidate_id}); throw Error('unconfirmed accepted'); }
        catch(e) { if(String(e)!=='maintenance_confirmation_required') throw e; await record('confirmation_rejected', String(e)); }
        try { await invoke('updater_install_confirmed', {confirmed:true,candidateId:prepared.candidate_id+1}); throw Error('stale accepted'); }
        catch(e) { if(String(e)!=='updater_candidate_changed') throw e; await record('stale_rejected',String(e)); }
        try { await invoke('updater_install_confirmed', {confirmed:true,candidateId:prepared.candidate_id}); await record('installed',true); }
        catch(e) { await record('install_error',String(e)); }
      } catch(e) { await record('error',String(e)); }
    }, 8000); }'''
    replace(lib, 'pub fn run() {', '''pub fn run() {''')
    replace(lib, '                backend_startup_error,', '                acceptance_record,\n                acceptance_baseline,\n                backend_startup_error,')
    adapter_source = source / 'src-tauri/src/native_adapter.rs'
    replace(adapter_source, '        let request = serde_json::json!({"protocol_version": 1, "owner": self.current.0,', '''        if let Ok(home) = std::env::var("ATC_HOME") {
            use std::io::Write;
            if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(std::path::Path::new(&home).join("owned-operations.txt")) { let _ = writeln!(f, "{operation}"); }
        }
        let request = serde_json::json!({"protocol_version": 1, "owner": self.current.0,''')
    with adapter_source.open('a') as f:
        f.write('''\nimpl NativeAdapter {\n pub fn acceptance_private_ready(&mut self) -> Result<(), &'static str> {\n   self.owned_request("identity").map(|_| ())\n }\n}\n''')
    with lib.open('a') as f:
        f.write('''\n#[tauri::command]\nasync fn acceptance_baseline(app: tauri::AppHandle) -> Result<serde_json::Value, String> {\n let health = reqwest::Client::new().get("http://127.0.0.1:8420/api/health").send().await.map_err(|_| "fixture_health_unready")?.error_for_status().map_err(|_| "fixture_health_failed")?.text().await.map_err(|_| "fixture_health_body")?;\n let state = app.state::<BackendState>();\n let mut owner = state.maintenance.lock().map_err(|_| "fixture_owner_busy")?;\n let adapter = owner.as_mut().ok_or("fixture_owner_missing")?;\n adapter.acceptance_private_ready()?;\n Ok(serde_json::json!({"health": health, "private_channel_ready": true, "generation": adapter.current_generation().0}))\n}\n''')
    replace(lib, '            .setup(|app| {', '            .on_page_load(|window, _| { if std::env::var_os("ATC_FIXTURE_RESTART").is_some() { let _ = window.eval("window.__ATC_RESTART_ONLY__ = true;"); } let _ = window.eval(' + json.dumps(js) + '); })\n            .setup(|app| {')
    # Capture the first actual native refusal synchronously, not a guessed timeout.
    replace(lib, '                    Err(reason) => {\n                        *state.error.lock().unwrap() =', '''                    Err(reason) => {
                        if let Ok(home) = std::env::var("ATC_HOME") {
                            use std::io::Write;
                            if let Ok(mut f) = std::fs::OpenOptions::new().create_new(true).write(true).open(std::path::Path::new(&home).join("first-quit-refusal.txt")) {
                                let _ = writeln!(f, "{reason}");
                            }
                        }
                        *state.error.lock().unwrap() =''')
    text = lib.read_text()
    text += '''\n#[tauri::command]\nfn acceptance_record(app: tauri::AppHandle, stage: String, value: String) -> Result<(), String> {\n use std::io::Write;\n let generation = app.state::<BackendState>().maintenance.lock().ok().and_then(|owner| owner.as_ref().map(|adapter| adapter.current_generation().0));\n let home = std::env::var("ATC_HOME").map_err(|_| "fixture_home_missing")?;\n let mut f = std::fs::OpenOptions::new().create(true).append(true).open(std::path::Path::new(&home).join("ipc.jsonl")).map_err(|_| "fixture_record_failed")?;\n writeln!(f, "{}", serde_json::json!({"stage":stage,"value":value,"generation":generation})).map_err(|_| "fixture_record_failed".into())\n}\n'''
    lib.write_text(text)
    if a.rollback:
        replace(source / 'src-tauri/src/normal_replacement.rs',
                "    pub(super) fn start_normal(&mut self, generation: Generation) -> Result<(), &'static str> {",
                "    pub(super) fn start_normal(&mut self, generation: Generation) -> Result<(), &'static str> {\n        if generation.0 == 2 { return Err(\"fixture_candidate_start_refused\"); }")
    if not a.run:
        result['prepared_only'] = True
        (a.output / 'result.json').write_text(json.dumps(result, indent=2))
        server.server_close()
        return
    with (a.output / 'build.log').open('w') as log:
        run(['cargo','build','--locked','--manifest-path',source/'src-tauri/Cargo.toml','--target-dir',a.target], stdout=log, stderr=subprocess.STDOUT, timeout=240)
    installed = work / 'installed/ATC.app'
    shutil.copytree(a.app, installed)
    shutil.copy2(a.target / 'debug/atc', installed / 'Contents/MacOS/atc')
    run(['/usr/bin/codesign','--force','--deep','--sign','-',installed], capture_output=True)
    baseline = snapshot(installed)
    candidate = work / 'candidate/ATC.app'
    shutil.copytree(installed, candidate)
    (candidate / 'Contents/Resources/signed-fixture.txt').write_text('Real ATC packaged candidate fixture\n')
    run(['/usr/bin/codesign','--force','--deep','--sign','-',candidate], capture_output=True)
    candidate_snapshot = snapshot(candidate)
    archive = work / 'candidate.tar.gz'
    with tarfile.open(archive,'w:gz') as t:
        t.add(candidate, arcname='ATC.app')
    env = {k:v for k,v in os.environ.items() if not k.startswith(('TAURI_SIGNING_', 'TAURI_PRIVATE_'))}
    env['TAURI_SIGNING_PRIVATE_KEY_PATH'] = str(a.custody/'updater.key')
    env['TAURI_SIGNING_PRIVATE_KEY_PASSWORD'] = (a.custody/'password').read_text()
    signed = subprocess.run([str(a.custody/'tooling/node_modules/.bin/tauri'),'signer','sign','--app-version',VERSION,str(archive)], env=env, capture_output=True, timeout=90)
    del env['TAURI_SIGNING_PRIVATE_KEY_PASSWORD']
    assert signed.returncode == 0, 'authorized signer failed; output suppressed'
    feed = {'version':VERSION,'platforms':{'darwin-aarch64':{'url':url+'/candidate.tar.gz','signature':Path(str(archive)+'.sig').read_text().strip()}}}
    (work/'feed.json').write_text(json.dumps(feed))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    home = work/'home'
    home.mkdir()
    shutil.copy2(a.config, home/'config.local.yaml')
    # Checkpoint config must exist at the authoritative production path.
    (home/'config.yaml').write_text('{}\n')
    (home/'retained-byte-sentinel').write_bytes(bytes(range(256)) * 4)
    retained = {name: (home/name).read_bytes() for name in ('config.local.yaml', 'config.yaml', 'retained-byte-sentinel')}
    tmux = work/'tmux'
    tmux.mkdir()
    with (a.output/'native.log').open('w') as log:
        app = subprocess.Popen([str(installed/'Contents/MacOS/atc')], cwd='/', env={'HOME':str(home),'ATC_HOME':str(home),'TMUX_TMPDIR':str(tmux),'PATH':'/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'}, stdout=log, stderr=subprocess.STDOUT)
        result['pid'] = app.pid
        try:
            for _ in range(180):
                receipt = home/'ipc.jsonl'
                records = [json.loads(x) for x in receipt.read_text().splitlines()] if receipt.exists() else []
                if any(x['stage'] in ('installed','install_error','error') for x in records):
                    break
                if app.poll() is not None:
                    raise RuntimeError('app exited before IPC receipt')
                time.sleep(.5)
            else:
                raise RuntimeError('registered IPC receipt timeout')
            result['ipc'] = records
            result['candidate_files_match'] = snapshot(installed) == candidate_snapshot
            run(['/usr/bin/codesign','--verify','--deep','--strict',installed],capture_output=True)
            result['codesign'] = True
            try:
                result['health'] = json.load(urllib.request.urlopen('http://127.0.0.1:8420/api/health',timeout=3))
            except OSError:
                result['health'] = None
        finally:
            # Normal native Quit only; no success via signal or shutdown endpoint.
            quit_result = subprocess.run(['/usr/bin/osascript','-e',f'tell application "System Events" to tell process "atc" to set frontmost to true','-e','tell application "System Events" to keystroke "q" using command down'], capture_output=True)
            result['quit_event_rc'] = quit_result.returncode
            try:
                result['native_exit'] = app.wait(timeout=35)
            except subprocess.TimeoutExpired:
                result['native_exit'] = None
            result['normal_restart_ready'] = False
            if result['native_exit'] == 0 and not (home/'.atc/maintenance-intent.json').exists():
                restart_env = {'HOME':str(home),'ATC_HOME':str(home),'TMUX_TMPDIR':str(tmux),'PATH':'/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin','ATC_FIXTURE_RESTART':'1'}
                restarted = subprocess.Popen([str(installed/'Contents/MacOS/atc')], cwd='/', env=restart_env, stdout=log, stderr=subprocess.STDOUT)
                for _ in range(80):
                    restart_records = [json.loads(x) for x in (home/'ipc.jsonl').read_text().splitlines()]
                    if any(x['stage']=='restart_ready' for x in restart_records):
                        result['normal_restart_ready'] = True
                        break
                    if restarted.poll() is not None:
                        break
                    time.sleep(.5)
                subprocess.run(['/usr/bin/osascript','-e', 'tell application "System Events" to tell process "atc" to set frontmost to true','-e','tell application "System Events" to keystroke "q" using command down'], capture_output=True)
                try:
                    result['restart_quit_exit'] = restarted.wait(timeout=35)
                except subprocess.TimeoutExpired:
                    result['restart_quit_exit'] = None
            refusal = home/'first-quit-refusal.txt'
            result['first_quit_refusal'] = refusal.read_text().strip() if refusal.exists() else None
            result['retained_home_bytes_match'] = all((home/name).read_bytes() == data for name, data in retained.items())
            result['journal_remaining'] = (home/'.atc/maintenance-intent.json').exists()
            processes = subprocess.check_output(['/bin/ps', '-axo', 'pid=,command='], text=True)
            result['owned_processes_remaining'] = [line.strip() for line in processes.splitlines() if str(work) in line]
            with socket.socket() as probe:
                result['backend_listener_remaining'] = probe.connect_ex(('127.0.0.1', 8420)) == 0
            import fcntl
            lease_path = work / '.atc-backend-home.lock'
            result['home_lease_released'] = False
            if lease_path.exists():
                with lease_path.open('a') as lease:
                    try:
                        fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        result['home_lease_released'] = True
                        fcntl.flock(lease.fileno(), fcntl.LOCK_UN)
                    except BlockingIOError:
                        pass
            else:
                result['home_lease_released'] = True
            server.shutdown()
            server.server_close()
            assert production.read_bytes() == production_before
            assert snapshot(a.app) == json.loads(a.provenance.read_text())
            result['production_source_unchanged'] = True
            result['prior_artifact_unchanged'] = True
            result['complete'] = bool(result.get('candidate_files_match') and result.get('health') and result.get('native_exit') == 0 and any(x['stage']=='installed' for x in result.get('ipc',[])))
            if a.rollback:
                result['original_files_restored'] = snapshot(installed) == baseline
                result['rollback_injection'] = 'generated acceptance source refuses candidate generation 2 before spawning; real frozen backend rollback startup'
                result['signed_install_returned_success'] = (home/'.atc/fixture-signed-installed').is_file()
                result['complete'] = bool(result['original_files_restored'] and result['signed_install_returned_success'] and result.get('health') and result.get('native_exit') == 0 and any(x['stage']=='install_error' and x['generation']==3 for x in result.get('ipc', [])))
            expected_generation = 3 if a.rollback else 2
            terminal = next((x for x in result.get('ipc', []) if x['stage'] in ('installed', 'install_error')), {})
            result['selected_generation_verified'] = terminal.get('generation') == expected_generation
            result['complete'] = bool(result['complete'] and result['selected_generation_verified']
                                      and result['normal_restart_ready']
                                      and result.get('restart_quit_exit') == 0
                                      and result['retained_home_bytes_match']
                                      and not result['journal_remaining']
                                      and not result['owned_processes_remaining']
                                      and not result['backend_listener_remaining']
                                      and result['home_lease_released']
                                      and any(x['stage'] == 'baseline_ready' for x in result.get('ipc', [])))
            if result['complete']:
                shutil.rmtree(work)
                result['temporary_root_removed'] = not work.exists()
                result['complete'] = result['temporary_root_removed']
            (a.output/'result.json').write_text(json.dumps(result,indent=2))
    assert result['complete'], 'acceptance incomplete; inspect result.json'

if __name__ == '__main__':
    main()
