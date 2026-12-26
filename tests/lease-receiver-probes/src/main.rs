#[path="../../../src-tauri/src/owned_transport.rs"]
mod owned_transport;
use std::{process::Command,os::unix::fs::MetadataExt};
fn main(){
 for mode in ["normal","wrong-byte","extra-fd","truncated","closed","lost","wrong-inode"] {
 if let Ok(only)=std::env::var("PROBE_ONLY") { if mode!=only {continue;} }
 if std::env::var_os("SKIP_TRUNCATED").is_some() && mode=="truncated" {continue;}
 let root=std::env::temp_dir().join(format!("atc-review380-{}-{mode}",std::process::id()));std::fs::create_dir(&root).unwrap();let root=root.canonicalize().unwrap();
 let lock=root.parent().unwrap().join(format!(".atc-backend-{}.lock",root.file_name().unwrap().to_str().unwrap()));
 let mut transport=owned_transport::OwnedTransport::create().unwrap();
 let script=r#"import socket,sys,os,fcntl,array
s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);s.recv(4096)
f=os.open(sys.argv[2],os.O_CREAT|os.O_RDWR,0o600);fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
s.sendall(b'{}\n');mode=sys.argv[3]
if mode=='lost':s.sendall(b'L')
elif mode!='closed':s.sendmsg([b'X' if mode=='wrong-byte' else b'L'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[f]*(200 if mode=='truncated' else 2 if mode=='extra-fd' else 1)))])
import time; time.sleep(0.2)
s.close();os.close(f)
"#;
 let mut child=Command::new("python3").args(["-c",script,&transport.path(),lock.to_str().unwrap(),mode]).spawn().unwrap();
 transport.exchange(b"{}").unwrap();
 if std::env::var_os("WAIT_BEFORE_RECEIVE").is_some() { child.wait().unwrap(); }
 let info=std::fs::metadata(&lock).unwrap();let result=transport.receive_lease(&root,info.dev(),info.ino()+if mode=="wrong-inode"{1}else{0});child.wait().unwrap();
 println!("received mode={mode} result={result:?}"); assert_eq!(result.is_ok(),mode=="normal");assert_eq!(transport.validate_retained_lease().is_ok(),mode=="normal");
 let retained=!["closed","lost"].contains(&mode);
 let probe=Command::new("python3").args(["-c","import os,fcntl,sys\nf=os.open(sys.argv[1],os.O_RDWR)\ntry:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\nexcept BlockingIOError:sys.exit(42)",lock.to_str().unwrap()]).status().unwrap();assert_eq!(probe.code()==Some(42),retained);
 println!("mode={mode} result={result:?} retained_lock={retained}");drop(transport);std::fs::remove_file(&lock).unwrap();std::fs::remove_dir(&root).unwrap();
 }
}
