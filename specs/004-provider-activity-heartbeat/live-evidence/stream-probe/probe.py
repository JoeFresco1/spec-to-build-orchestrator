from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

workdir = Path(__file__).resolve().parent / "work"
workdir.mkdir(exist_ok=True)
prompt = (
    "Run exactly this command with the bash tool: "
    "powershell -NoProfile -Command \"Start-Sleep -Seconds 25; Write-Output PROBE_DONE\". "
    "Then return exactly this JSON object and nothing else: "
    '{"schemaVersion":1,"summary":"probe","changedFiles":[],"testsRun":[],"blockedReason":null}'
)
binary = shutil.which("opencode") or "opencode"
print("binary:", binary, flush=True)
argv = [
    binary,
    "run",
    "--standalone",
    "--format",
    "json",
    "--model",
    "opencode-go/deepseek-v4.1-flash",
    "--agent",
    "build",
    "--auto",
    "--archived",
    "--title",
    "diagnostic stream probe",
]
start = time.monotonic()
events: list[tuple[float, str, str]] = []
lock = threading.Lock()


def read(pipe, stream: str) -> None:
    for raw in pipe:
        when = time.monotonic() - start
        with lock:
            events.append((when, stream, raw.rstrip("\n")))
            print(f"{when:8.3f}s {stream} {len(raw):5d} {raw[:200].rstrip()}", flush=True)
    pipe.close()


proc = subprocess.Popen(
    argv,
    cwd=str(workdir),
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    bufsize=1,
)
assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
threads = [
    threading.Thread(target=read, args=(proc.stdout, "OUT"), daemon=True),
    threading.Thread(target=read, args=(proc.stderr, "ERR"), daemon=True),
]
for thread in threads:
    thread.start()
proc.stdin.write(prompt)
proc.stdin.close()
deadline = start + 300
while proc.poll() is None and time.monotonic() < deadline:
    time.sleep(0.1)
if proc.poll() is None:
    print("WALL TIMEOUT; terminating", flush=True)
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
for thread in threads:
    thread.join(5)
print(json.dumps({"exit": proc.returncode, "elapsed": time.monotonic() - start, "lines": len(events)}, indent=2))
Path(__file__).resolve().parent.joinpath("timeline.json").write_text(
    json.dumps([{"t": when, "stream": stream, "line": line} for when, stream, line in events], indent=2),
    encoding="utf-8",
)
