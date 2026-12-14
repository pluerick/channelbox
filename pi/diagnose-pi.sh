#!/usr/bin/env bash
set -u
hostname -I
systemctl status channelbox channelbox-client --no-pager -l
journalctl -u channelbox -u channelbox-client -n 60 --no-pager
python3 - <<'PY'
import json,urllib.request
for port,path in [(8779,'/api/health'),(8778,'/agent/status')]:
 try:
  with urllib.request.urlopen(f'http://127.0.0.1:{port}{path}',timeout=3) as r:print(json.dumps(json.load(r)))
 except OSError as e:print(str(e))
PY
