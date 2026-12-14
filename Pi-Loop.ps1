<#
.SYNOPSIS
ChannelBox Raspberry Pi Zero 2 W feedback-loop and deployment helper.

.DESCRIPTION
Inspects live logs, environment settings, decoder/memory telemetry, and service
status on the production Pi, or builds, tests, and deploys channelbox-standalone.tar.gz.
Credentials are never stored in this script; pass $env:CHANNELBOX_PI_PASS or enter
the password interactively when prompted.
#>
[CmdletBinding()]
param(
    [ValidateSet('status', 'logs', 'env', 'deploy', 'restart', 'run')]
    [string]$Action = 'status',
    [string]$Pi = 'channelbox.local',
    [string]$User = 'channelbox',
    [string]$Password = $env:CHANNELBOX_PI_PASS,
    [int]$Lines = 100,
    [string]$Command = '',
    [switch]$SkipTests,
    [switch]$AcceptHostKey
)

$ErrorActionPreference = 'Stop'

if ($Pi -notmatch '^[a-zA-Z0-9.-]+$') {
    throw 'Invalid Pi hostname or IP address.'
}
if ($User -notmatch '^[a-z_][a-z0-9_-]*$') {
    throw 'Invalid Pi username.'
}
if ($Lines -lt 1 -or $Lines -gt 5000) {
    throw 'Lines must be between 1 and 5000.'
}
if ($Action -eq 'run' -and [string]::IsNullOrWhiteSpace($Command)) {
    throw 'Provide a non-empty -Command when using -Action run.'
}

function Resolve-PuttyTool {
    param([string]$Name)
    $defaultPath = Join-Path 'C:\Program Files\PuTTY' $Name
    if (Test-Path -LiteralPath $defaultPath) {
        return $defaultPath
    }
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    throw "Required PuTTY tool '$Name' was not found. Install PuTTY or add it to PATH."
}

function Resolve-PythonTool {
    $freecadPython = 'C:\Program Files\FreeCAD 1.0\bin\python.exe'
    if (Test-Path -LiteralPath $freecadPython) {
        return $freecadPython
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*\WindowsApps\python.exe') {
        return $cmd.Source
    }
    throw "Real Python executable not found (checked '$freecadPython' and PATH)."
}

function Get-PlainPassword {
    param([string]$Value)
    if (-not [string]::IsNullOrEmpty($Value)) {
        return $Value
    }
    $secure = Read-Host "Enter SSH password for ${User}@${Pi}" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

$plink = Resolve-PuttyTool 'plink.exe'
$pscp = Resolve-PuttyTool 'pscp.exe'
$plainPassword = Get-PlainPassword -Value $Password

if ($AcceptHostKey) {
    'y' | & $plink -pw $plainPassword "${User}@${Pi}" 'true' 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Could not verify SSH login or host key for ${User}@${Pi}."
    }
}

function Invoke-PiBash {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ScriptBody
    )
    $pwB64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($plainPassword))
    $preamble = @"
set -u
CB_SUDO_PW=`$(printf '%s' '$pwB64' | base64 -d)
cb_sudo() {
  printf '%s\n' "`$CB_SUDO_PW" | sudo -S -p '' "`$@"
}
"@
    $fullScript = ($preamble + "`n" + $ScriptBody) -replace "`r`n", "`n"
    $scriptB64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($fullScript))
    & $plink -batch -pw $plainPassword "${User}@${Pi}" "printf '%s' '$scriptB64' | base64 -d | bash"
    if ($LASTEXITCODE -ne 0) {
        throw "Remote command failed with exit code $LASTEXITCODE."
    }
}

switch ($Action) {
    'status' {
        $script = @'
echo '=== SYSTEM ==='
uptime
free -h
vcgencmd measure_temp 2>/dev/null || true
vcgencmd get_throttled 2>/dev/null || true
grep -E 'pswpin|pswpout|pgmajfault' /proc/vmstat

echo '=== HEALTH ==='
curl -sS --max-time 8 http://127.0.0.1:8779/api/health || true
echo ''
curl -sS --max-time 8 http://127.0.0.1:8778/agent/status || true
echo ''

echo '=== COORDINATOR STATUS ==='
python3 - <<'PY'
import json, urllib.request
try:
    with urllib.request.urlopen('http://127.0.0.1:8779/api/status', timeout=10) as r:
        s = json.load(r)
    scan = s.get('scan') or {}
    summary = {
        'version': s.get('version'),
        'power': s.get('power'),
        'selected': s.get('selected'),
        'mediaCount': s.get('mediaCount'),
        'approvedCount': s.get('approvedCount'),
        'rejectedCount': s.get('rejectedCount'),
        'error': s.get('error'),
        'player': s.get('player'),
        'scan': {
            'running': scan.get('running'),
            'checked': scan.get('checked'),
            'skipped': scan.get('skipped'),
            'current': scan.get('current'),
            'errors_count': len(scan.get('errors') or []),
        },
        'current': s.get('current'),
    }
    print(json.dumps(summary, indent=2))
except Exception as e:
    print('Coordinator status error:', e)
PY

echo '=== MPV LIVE PROPS ==='
python3 - <<'PY'
import json, socket
props = [
    'mpv-version', 'video-codec', 'hwdec', 'hwdec-current', 'current-vo',
    'video-params', 'estimated-vf-fps', 'display-fps', 'frame-drop-count',
    'decoder-frame-drop-count', 'paused-for-cache', 'demuxer-cache-duration',
    'core-idle', 'time-pos', 'video-bitrate'
]
try:
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(3)
    s.connect('/run/channelbox-client/mpv.sock')
    out = {}
    for i, p in enumerate(props, 1):
        s.sendall((json.dumps({'command': ['get_property', p], 'request_id': i}) + '\n').encode())
        buf = b''
        while p not in out:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b'\n' in buf:
                line, buf = buf.split(b'\n', 1)
                d = json.loads(line)
                if d.get('request_id') == i:
                    out[p] = d.get('data') if d.get('error') == 'success' else d.get('error')
                    break
    print(json.dumps(out, indent=2))
except Exception as e:
    print('MPV IPC error:', e)
PY

echo '=== PROCESS MEMORY (VmRSS + VmSwap kB) ==='
for p in /proc/[0-9]*; do
    pid=${p#/proc/}
    awk '/^Name:|^VmRSS:|^VmSwap:|^Threads:/{printf "%s %s ", $1, $2} END{printf "PID=%s\n", "'"$pid"'"}' "$p/status" 2>/dev/null
done | grep -E 'VmSwap: [1-9]|Name: (mpv|node|python3|rclone|ffprobe)\b' | sort -k4 -nr | head -n 15

echo '=== CHANNELBOX PROCESSES CPU & AGE ==='
ps -eo pid,ppid,stat,ni,pcpu,pmem,rss,etimes,comm --sort=-pcpu | grep -E 'PID|mpv|node|python3|rclone|ffprobe' | head -n 15
'@
        Invoke-PiBash -ScriptBody $script
    }

    'logs' {
        $script = @"
echo '=== SERVICE OUTPUT CONFIG ==='
systemctl show channelbox-client -p StandardOutput -p StandardError -p NRestarts -p MainPID
systemctl show channelbox -p StandardOutput -p StandardError -p NRestarts -p MainPID

echo '=== JOURNAL (last $Lines lines) ==='
cb_sudo journalctl -u channelbox -u channelbox-client -n $Lines --no-pager

APID=`$(pgrep -f '/opt/channelbox/pi/agent.py' | head -n 1)
if [ -n "`$APID" ]; then
    echo "=== AGENT JOURNAL (PID `$APID, last $Lines lines) ==="
    cb_sudo journalctl -b _PID="`$APID" -n $Lines --no-pager
fi

echo '=== DMESG (codec / display / wifi / memory, last $Lines lines) ==='
cb_sudo dmesg | grep -iE 'bcm2835|vchiq|mmal|vc4|v4l2|brcmfmac|mmc1|oom|killed process|cma' | tail -n $Lines
"@
        Invoke-PiBash -ScriptBody $script
    }

    'env' {
        $script = @'
echo '=== OS & FIRMWARE ==='
uname -a
vcgencmd version 2>/dev/null || true
for m in arm gpu malloc malloc_total reloc reloc_total; do
    echo -n "$m: "
    vcgencmd get_mem "$m" 2>/dev/null || echo 'unavailable'
done

echo '=== /boot/firmware/config.txt (active) ==='
grep -vE '^\s*(#|$)' /boot/firmware/config.txt 2>/dev/null || true
echo '=== /boot/firmware/cmdline.txt ==='
cat /boot/firmware/cmdline.txt 2>/dev/null || true

echo '=== MEMORY, SWAP & STORAGE ==='
cat /proc/swaps
echo -n 'vm.swappiness: '
cat /proc/sys/vm/swappiness
grep -iE '^(MemTotal|MemFree|MemAvailable|Buffers|Cached|SwapTotal|SwapFree|CmaTotal|CmaFree|Slab|SReclaimable|SUnreclaim):' /proc/meminfo
df -h / /run /tmp /var/tmp

echo '=== DISPLAY & WIFI ==='
kmsprint 2>/dev/null || true
/usr/sbin/iw dev wlan0 get power_save 2>/dev/null || iw dev wlan0 get power_save 2>/dev/null || true
cat /proc/net/wireless 2>/dev/null || true

echo '=== TOOL VERSIONS ==='
echo -n 'node: '; /opt/channelbox-node/bin/node -v 2>/dev/null || node -v 2>/dev/null || echo 'missing'
mpv --version 2>/dev/null | head -n 2 || true
rclone --version 2>/dev/null | head -n 2 || true
ffmpeg -version 2>/dev/null | head -n 2 || true

echo '=== /etc/channelbox-client/config.json (REDACTED) ==='
python3 - <<'PY'
import json
try:
    with open('/etc/channelbox-client/config.json', encoding='utf-8') as f:
        cfg = json.load(f)
    if 'token' in cfg:
        cfg['token'] = '[REDACTED]'
    print(json.dumps(cfg, indent=2))
except Exception as e:
    print('Config read error:', e)
PY

echo '=== SYSTEMD UNITS ==='
echo '--- channelbox.service ---'
cb_sudo cat /etc/systemd/system/channelbox.service 2>/dev/null || true
echo '--- channelbox-client.service ---'
cb_sudo cat /etc/systemd/system/channelbox-client.service 2>/dev/null || true
echo '--- channelbox-client.service.d ---'
ls -la /etc/systemd/system/channelbox-client.service.d/ 2>/dev/null || true
for f in /etc/systemd/system/channelbox-client.service.d/*; do
    if [ -f "$f" ]; then
        echo ">>> $f"
        cb_sudo cat "$f"
    fi
done
'@
        Invoke-PiBash -ScriptBody $script
    }

    'deploy' {
        $pythonExe = Resolve-PythonTool
        Push-Location $PSScriptRoot
        try {
            if (-not $SkipTests) {
                Write-Host 'Running Node tests...'
                & node --test app/test/*.test.mjs
                if ($LASTEXITCODE -ne 0) { throw 'Node tests failed.' }

                Write-Host 'Building standalone package...'
                & $pythonExe .\build-package.py
                if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }

                Write-Host 'Running Python/package tests...'
                & $pythonExe -m unittest discover -s test -p 'test_*.py'
                if ($LASTEXITCODE -ne 0) { throw 'Python/package tests failed.' }
            }

            $bundle = Join-Path $PSScriptRoot 'channelbox-standalone.tar.gz'
            if (-not (Test-Path -LiteralPath $bundle)) {
                throw "Standalone bundle missing at '$bundle'. Run build-package.py first."
            }

            Write-Host "Copying channelbox-standalone.tar.gz to ${User}@${Pi}..."
            & $pscp -batch -pw $plainPassword $bundle "${User}@${Pi}:channelbox-standalone.tar.gz"
            if ($LASTEXITCODE -ne 0) { throw "pscp failed with exit code $LASTEXITCODE." }

            $deployScript = @'
set -euo pipefail
printf '%s\n' "$CB_SUDO_PW" | sudo -S -p '' -v
umask 077
mkdir -p ~/channelbox-standalone
chmod 700 ~/channelbox-standalone
tar -xzf ~/channelbox-standalone.tar.gz -C ~/channelbox-standalone
bash ~/channelbox-standalone/pi/install-standalone.sh
echo '=== POST-DEPLOY HEALTH ==='
curl -sS --max-time 8 http://127.0.0.1:8779/api/health
echo ''
curl -sS --max-time 8 http://127.0.0.1:8778/agent/status
echo ''
'@
            Write-Host 'Running standalone installer on the Pi...'
            Invoke-PiBash -ScriptBody $deployScript
            Write-Host 'Deployment finished. Confirm actual HDMI playback and guide 042 on the TV separately from web/API health.'
        } finally {
            Pop-Location
        }
    }

    'restart' {
        $script = @'
cb_sudo systemctl restart channelbox channelbox-client
sleep 3
echo '=== POST-RESTART HEALTH ==='
curl -sS --max-time 8 http://127.0.0.1:8779/api/health || true
echo ''
curl -sS --max-time 8 http://127.0.0.1:8778/agent/status || true
echo ''
'@
        Invoke-PiBash -ScriptBody $script
    }

    'run' {
        Invoke-PiBash -ScriptBody $Command
    }
}
