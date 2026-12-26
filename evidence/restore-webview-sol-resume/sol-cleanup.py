import pathlib,subprocess,time,socket,json,os
E=pathlib.Path(__file__).parent
pids=[83912,83913,83917,83919,84233,84235]
def alive(p):
 r=subprocess.run(['ps','-p',str(p),'-o','pid='],capture_output=True,text=True)
 return bool(r.stdout.strip())
(E/'stop').touch()
for _ in range(35):
 if not alive(83913):break
 time.sleep(.3)
normal={str(p):alive(p) for p in pids}
manual=False
if alive(84233):
 env=subprocess.run(['ps','eww','-p','84233','-o','command='],capture_output=True,text=True).stdout
 assert 'TMUX_TMPDIR=/tmp/atc389-path-fixed' in env and 'HOME='+str(E/'home') in env
 socket_path='/private/tmp/atc389-path-fixed/tmux-501/default'
 r=subprocess.run(['/opt/homebrew/bin/tmux','-S',socket_path,'kill-server'],capture_output=True,text=True)
 manual=r.returncode==0
for _ in range(20):
 if not any(alive(p) for p in pids):break
 time.sleep(.2)
final={str(p):alive(p) for p in pids}
with socket.socket() as s:free=s.connect_ex(('127.0.0.1',8420))!=0
report={'normal_quit_remaining':normal,'manual_owned_tmux_cleanup':manual,'final_alive':final,'port8420_free':free,'normal_quit_full_lifecycle_pass':not any(normal.values())}
(E/'sol-cleanup.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
assert not any(final.values()) and free
