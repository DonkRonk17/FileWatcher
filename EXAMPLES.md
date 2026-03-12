# FileWatcher — Working Examples

**10+ working examples with expected output**

---

## Example 1: Basic Watch — All Changes

Watch a directory for any file change.

```bash
python filewatcher.py watch src/
```

**Expected output:**
```
╔══════════════════════════════════════════════════════╗
║         FileWatcher v1.0.0 - Team Brain Tool #100      ║
║   Real-time File System Event Monitor                ║
║   Delta Change Detection | Zero Dependencies         ║
╚══════════════════════════════════════════════════════╝
Watching: /home/user/project/src
Patterns: * | Interval: 500ms | Recursive: True
──────────────────────────────────────────────────────
Press Ctrl+C to stop watching.

[11:23:45] CREATED   utils.py            (2.1 KB)
[11:23:47] MODIFIED  main.py             (5.3 KB)
[11:23:48] DELETED   old_module.py
```

---

## Example 2: Auto-Test on Python Changes

Run pytest automatically when Python source files change.

```bash
python filewatcher.py watch src/ \
  --pattern "*.py" \
  --event modified \
  --command "python -m pytest --tb=short -q"
```

**Expected output:**
```
Watching: /home/user/project/src
Patterns: *.py | Interval: 500ms | Recursive: True
Command:  python -m pytest --tb=short -q
──────────────────────────────────────────────────────

[11:24:01] MODIFIED  utils.py            (2.8 KB)
.....
5 passed in 0.42s

[11:24:15] MODIFIED  main.py             (5.5 KB)
......
6 passed in 0.51s
```

---

## Example 3: Watch Single File

Watch only a specific file by combining path + exact pattern.

```bash
python filewatcher.py watch /etc/nginx/nginx.conf/ \
  --pattern "nginx.conf" \
  --command "nginx -t && systemctl reload nginx"
```

**Expected output:**
```
Watching: /etc/nginx
Patterns: nginx.conf | Interval: 500ms | Recursive: True
Command:  nginx -t && systemctl reload nginx
──────────────────────────────────────────────────────

[11:30:22] MODIFIED  nginx.conf          (4.2 KB)
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
```

---

## Example 4: JSON Output for Scripting

Stream file events as JSON to pipe to other tools.

```bash
python filewatcher.py watch src/ --format json --no-banner
```

**Expected output:**
```json
{"event_id":"a3f78c2b","event_type":"created","path":"/home/user/src/new_file.py","relpath":"new_file.py","filename":"new_file.py","ext":".py","size":0,"hash":"e3b0c44298...","timestamp":"2026-03-12T11:23:45","session_id":"4a5b6c7d8e9f"}
{"event_id":"b4e89d3c","event_type":"modified","path":"/home/user/src/main.py","relpath":"main.py","filename":"main.py","ext":".py","size":5421,"hash":"abc123...","timestamp":"2026-03-12T11:23:47","session_id":"4a5b6c7d8e9f"}
```

---

## Example 5: CSV Output for Logging

Write events to a CSV file for spreadsheet analysis.

```bash
python filewatcher.py watch /app/ \
  --format csv \
  --quiet \
  --log-file /var/log/filewatcher.csv
```

**Expected log file content:**
```csv
timestamp,event_type,path,relpath,filename,ext,size,hash,session_id
2026-03-12T11:23:45,created,/app/new.py,new.py,new.py,.py,0,e3b0c442...,sess01
2026-03-12T11:23:47,modified,/app/main.py,main.py,main.py,.py,5421,abc123...,sess01
```

---

## Example 6: Single Scan (Once Mode)

Detect all changes since the last time you ran `once`, then exit.

```bash
python filewatcher.py once src/
```

**First run (no history):**
```
No changes detected.
```

**After creating files:**
```
[11:25:00] CREATED   src/new_feature.py  (0 B)
[11:25:00] CREATED   src/helpers.py      (1.2 KB)
```

---

## Example 7: Watch Multiple File Types

Watch Python, JSON, and YAML files but ignore test files.

```bash
python filewatcher.py watch . \
  --pattern "*.py" \
  --pattern "*.json" \
  --pattern "*.yaml" \
  --ignore "test_*.py" \
  --ignore "*_test.py"
```

**Expected output:**
```
Watching: /home/user/project
Patterns: *.py, *.json, *.yaml | Interval: 500ms | Recursive: True
──────────────────────────────────────────────────────

[11:26:10] MODIFIED  config.json         (512 B)
[11:26:15] MODIFIED  app.py              (3.2 KB)
# test_utils.py change is NOT shown (ignored)
```

---

## Example 8: Event History Query

View what changed in the last session.

```bash
# View all events
python filewatcher.py history

# Filter by file
python filewatcher.py history main.py

# JSON output for scripting
python filewatcher.py history --format json --limit 10
```

**Expected output (text):**
```
Time                  Type        File
────────────────────────────────────────────────────────────────────────────────
2026-03-12T11:23:47   modified    /home/user/project/src/main.py
2026-03-12T11:23:45   created     /home/user/project/src/utils.py
2026-03-12T11:20:30   deleted     /home/user/project/src/old_module.py
```

---

## Example 9: Run the Demo

See FileWatcher in action with automatic test events.

```bash
python filewatcher.py demo
```

**Expected output:**
```
[Demo] Watching temp directory: /tmp/tmpXXXXXX
[Demo] Creating test files in 2 seconds...

[11:27:01] CREATED   hello.txt           (19 B)
[11:27:02] MODIFIED  hello.txt           (30 B)
[11:27:03] CREATED   world.py            (14 B)
[11:27:04] DELETED   hello.txt

[Demo] Complete! Detected 4 events.
```

---

## Example 10: Quiet Mode with Command

Run commands silently when files change — no console output.

```bash
python filewatcher.py watch src/ \
  --pattern "*.py" \
  --command "python -m pytest --tb=short > /tmp/test_results.txt 2>&1" \
  --quiet
```

**Expected behavior:**
- No console output
- Tests run automatically
- Results saved to `/tmp/test_results.txt`

---

## Example 11: Watch with Synapse Notification

Alert Team Brain when critical files change.

```bash
python filewatcher.py watch D:/BEACON_HQ/ \
  --pattern "*.md" \
  --event modified \
  --synapse \
  --command "echo 'BEACON_HQ updated: {relpath}'"
```

**Expected output:**
```
Watching: D:/BEACON_HQ
Patterns: *.md | Interval: 500ms | Recursive: True
Command:  echo 'BEACON_HQ updated: {relpath}'
──────────────────────────────────────────────────────

[11:28:15] MODIFIED  MR.md               (8.2 KB)
BEACON_HQ updated: MR.md
[Synapse] Event written to active/FILEWATCHER_a3f78c2b.json
```

---

## Example 12: List Sessions

See all past watch sessions.

```bash
python filewatcher.py list
```

**Expected output:**
```
Session ID      Watch Path                               Started               Events
──────────────────────────────────────────────────────────────────────────────────────
4a5b6c7d8e9f    /home/user/project/src                   2026-03-12T11:00:00      142
3b4c5d6e7f8a    /etc/nginx                               2026-03-11T09:15:00       23
2a3b4c5d6e7f    D:/BEACON_HQ                             2026-03-10T14:30:00       89
```

---

## Example 13: High-Frequency Polling

For low-latency event detection (e.g., build triggers).

```bash
python filewatcher.py watch src/ \
  --interval 100 \
  --debounce 500 \
  --pattern "*.py" \
  --command "make build"
```

**Configuration explanation:**
- `--interval 100`: Poll every 100ms (10 times per second)
- `--debounce 500`: But only fire once per 500ms window
- Result: Detect changes within 100ms, but don't spam make

---

## Example 14: Max Events Limit

Stop watching after a fixed number of events (useful for testing/CI).

```bash
# Watch, collect 10 events, then exit
python filewatcher.py watch src/ --max-events 10 --format json > events.json
echo "Collected $(wc -l < events.json) events"
```

---

## Example 15: Python API Usage

Use FileWatcher as a library in your own Python script.

```python
#!/usr/bin/env python3
"""Custom file watcher with business logic."""

from filewatcher import WatchEngine, WatchConfig, FileEvent, WatchConfig
from pathlib import Path
import time

class MyDeployHandler:
    """Deploy when config files change."""
    
    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        if event.filename == "deploy.json":
            print(f"Deploy triggered by: {event.filename}")
            # your deployment logic here

# Configure watcher
config = WatchConfig(
    watch_path=Path("/app/config"),
    interval_ms=500,
    patterns=["*.json"],
    debounce_ms=1000,
)

# Add custom handler
engine = WatchEngine(config)
engine.dispatcher.handlers.append(MyDeployHandler())

# Start watching
engine.start()
print("Watching for deploy triggers...")

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    engine.stop()
    print(f"Done. Detected {engine.event_count} events.")
```

---

*Built by ATLAS | Team Brain | Logan Smith / Metaphy LLC*
*Tool #100 — March 12, 2026*
