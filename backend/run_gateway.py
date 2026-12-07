#!/usr/bin/env python3
"""Bounded local MIDAS gateway for one trusted operator; never expose its socket publicly."""
import argparse,fcntl,json,os,pathlib,stat,time
import gateway as g
def key_file(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:raise RuntimeError("Private credential required")
        return f.read(1024).strip()
def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--authorized-key-file",type=pathlib.Path,required=True)
    p.add_argument("--state-dir",type=pathlib.Path,required=True)
    p.add_argument("--confirm-authorized",action="store_true",required=True)
    p.add_argument("--seconds",type=int,default=600)
    a=p.parse_args()
    if not 1<=a.seconds<=900:p.error("Session must be bounded to 900 seconds")
    root=g.private_root(a.state_dir)
    with (root/"one_shot.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        gate=g.Gate(g.Ledger(root/"request_ledger.sqlite3"),mode="live",upstream=g.authorized_transport(key_file(a.authorized_key_file)),approved=True)
        s=g.LocalServer(root,gate);s.timeout=1
        print("Private local gateway ready. Use the state directory's gateway.sock.",flush=True)
        end=time.monotonic()+a.seconds
        try:
            while time.monotonic()<end:s.handle_request()
        except KeyboardInterrupt:pass
        finally:s.server_close();print(json.dumps(gate.status(),indent=2))
if __name__=="__main__":
    try:main()
    except Exception as e:raise SystemExit("Stopped safely ("+type(e).__name__+")")
