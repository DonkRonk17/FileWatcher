#!/usr/bin/env python3
"""
filewatcher.py
==============
FileWatcher v1.0.0 — Real-time file system event monitor

Watches directories for file changes (create/modify/delete) using the
Delta Change Detection Philosophy: stat() polling + SHA-256 hashing.
Zero external dependencies. Cross-platform. CI/CD friendly.

Usage:
    python filewatcher.py watch src/ --pattern "*.py" --command "pytest {path}"
    python filewatcher.py once . --format json
    python filewatcher.py history src/main.py
    python filewatcher.py list

Credits:
    Builder:   ATLAS (Team Brain Implementation Lead — Claude Sonnet 4.5)
    Owner:     Logan Smith / Metaphy LLC
    Date:      March 12, 2026
    Tool #:    100 (Milestone Build!)
    Protocol:  BUILD_PROTOCOL_V1.md — All 9 phases
    Motto:     Quality is not an act, it is a habit! ⚛️⚔️
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import io
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────

VERSION = "1.0.0"
TOOL_NAME = "FileWatcher"
AUTHOR = "ATLAS (Team Brain) | Logan Smith / Metaphy LLC"
DB_DEFAULT = Path.home() / ".filewatcher" / "events.db"

DEFAULT_IGNORE_PATTERNS: list[str] = [
    "**/.git/**", "**/__pycache__/**", "**/*.pyc", "**/*.pyo",
    "**/.DS_Store", "**/Thumbs.db", "**/*.tmp", "**/*.swp",
    "**/*~", "**/.pytest_cache/**", "**/node_modules/**",
    "**/.venv/**", "**/venv/**", "**/.mypy_cache/**",
    "**/*.egg-info/**", "**/.tox/**",
]

BANNER = f"""
╔══════════════════════════════════════════════════════╗
║         FileWatcher v{VERSION} - Team Brain Tool #100      ║
║   Real-time File System Event Monitor                ║
║   Delta Change Detection | Zero Dependencies         ║
╚══════════════════════════════════════════════════════╝
""".strip()


# ─────────────────────────────────────────────
# Data Models
# ─────────────────────────────────────────────

class EventType(str, Enum):
    CREATED  = "created"
    MODIFIED = "modified"
    DELETED  = "deleted"


@dataclass
class FileState:
    """Snapshot of a single file at a point in time."""
    path: str
    mtime: float
    size: int
    sha256: str = ""

    def compute_hash(self) -> str:
        """Compute SHA-256 hash of file content."""
        h = hashlib.sha256()
        try:
            with open(self.path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        except (OSError, PermissionError):
            return ""


@dataclass
class FileEvent:
    """A single file system event."""
    event_type: EventType
    path: str
    state: FileState
    session_id: str
    previous_state: Optional[FileState] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def filename(self) -> str:
        return Path(self.path).name

    @property
    def dirname(self) -> str:
        return str(Path(self.path).parent)

    @property
    def ext(self) -> str:
        return Path(self.path).suffix

    def format_text(self, watch_root: str = "") -> str:
        ts = datetime.fromisoformat(self.timestamp).strftime("%H:%M:%S")
        etype = self.event_type.value.upper().ljust(8)
        rel = os.path.relpath(self.path, watch_root) if watch_root else self.path
        size_str = f"  ({self._fmt_size(self.state.size)})" if self.event_type != EventType.DELETED else ""
        return f"[{ts}] {etype}  {rel}{size_str}"

    def format_json(self, watch_root: str = "") -> str:
        rel = os.path.relpath(self.path, watch_root) if watch_root else self.path
        return json.dumps({
            "event_id":   self.event_id,
            "event_type": self.event_type.value,
            "path":       self.path,
            "relpath":    rel,
            "filename":   self.filename,
            "ext":        self.ext,
            "size":       self.state.size,
            "hash":       self.state.sha256,
            "timestamp":  self.timestamp,
            "session_id": self.session_id,
        })

    def format_csv_row(self, watch_root: str = "") -> list:
        rel = os.path.relpath(self.path, watch_root) if watch_root else self.path
        return [
            self.timestamp, self.event_type.value, self.path, rel,
            self.filename, self.ext, self.state.size, self.state.sha256, self.session_id,
        ]

    @staticmethod
    def _fmt_size(size: int) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024:
                return f"{size:.0f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"


# ─────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────

@dataclass
class WatchConfig:
    watch_path: Path
    interval_ms: int = 500
    patterns: list[str] = field(default_factory=lambda: ["*"])
    ignore_patterns: list[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_PATTERNS))
    recursive: bool = True
    max_depth: int = 10
    debounce_ms: int = 200
    command: Optional[str] = None
    command_timeout: int = 30
    event_types: set[str] = field(default_factory=lambda: {"created", "modified", "deleted"})
    log_file: Optional[Path] = None
    output_format: str = "text"
    synapse_notify: bool = False
    max_events: int = 0
    once: bool = False
    db_path: Path = field(default_factory=lambda: DB_DEFAULT)
    quiet: bool = False
    no_banner: bool = False
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


# ─────────────────────────────────────────────
# Pattern Filter
# ─────────────────────────────────────────────

class PatternFilter:
    """Apply include/exclude glob patterns to file paths."""

    def __init__(self, include: list[str], ignore: list[str]):
        self.include = include
        self.ignore = ignore

    def matches(self, path: str) -> bool:
        name = Path(path).name
        # Exclude check (any ignore match → skip)
        for pat in self.ignore:
            # Check both full path segments and filename
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(path, pat):
                return False
            # Handle ** patterns by checking any path component
            simple_pat = pat.replace("**/", "").replace("/**", "")
            if simple_pat and fnmatch.fnmatch(name, simple_pat):
                return False
        # Include check
        for pat in self.include:
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(path, pat):
                return True
        return len(self.include) == 0 or self.include == ["*"]


# ─────────────────────────────────────────────
# Debouncer
# ─────────────────────────────────────────────

class Debouncer:
    """Suppress duplicate events within a configurable time window."""

    def __init__(self, window_ms: int):
        self.window = window_ms / 1000.0
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def is_duplicate(self, event: FileEvent) -> bool:
        key = f"{event.path}:{event.event_type.value}"
        now = time.monotonic()
        with self._lock:
            last = self._seen.get(key, 0.0)
            if (now - last) < self.window:
                return True
            self._seen[key] = now
            return False

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


# ─────────────────────────────────────────────
# SQLite Store
# ─────────────────────────────────────────────

class SQLiteStore:
    """Persist event history and session state."""

    DDL = """
    CREATE TABLE IF NOT EXISTS sessions (
        session_id  TEXT PRIMARY KEY,
        watch_path  TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        ended_at    TEXT,
        config_json TEXT,
        event_count INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS events (
        event_id    TEXT PRIMARY KEY,
        session_id  TEXT NOT NULL,
        event_type  TEXT NOT NULL,
        file_path   TEXT NOT NULL,
        file_size   INTEGER,
        file_hash   TEXT,
        detected_at TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES sessions(session_id)
    );
    CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
    CREATE INDEX IF NOT EXISTS idx_events_path    ON events(file_path);
    CREATE INDEX IF NOT EXISTS idx_events_type    ON events(event_type);
    """

    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.executescript(self.DDL)
            conn.commit()
            conn.close()

    def create_session(self, config: WatchConfig) -> None:
        cfg_json = json.dumps({
            "watch_path":   str(config.watch_path),
            "interval_ms":  config.interval_ms,
            "patterns":     config.patterns,
            "recursive":    config.recursive,
            "event_types":  list(config.event_types),
        })
        with self._lock:
            conn = self._connect()
            conn.execute(
                "INSERT OR REPLACE INTO sessions (session_id, watch_path, started_at, config_json) VALUES (?,?,?,?)",
                (config.session_id, str(config.watch_path), datetime.now().isoformat(), cfg_json)
            )
            conn.commit()
            conn.close()

    def end_session(self, session_id: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE sessions SET ended_at=? WHERE session_id=?",
                (datetime.now().isoformat(), session_id)
            )
            conn.commit()
            conn.close()

    def save_event(self, event: FileEvent) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO events (event_id,session_id,event_type,file_path,file_size,file_hash,detected_at) VALUES (?,?,?,?,?,?,?)",
                    (event.event_id, event.session_id, event.event_type.value,
                     event.path, event.state.size, event.state.sha256, event.timestamp)
                )
                conn.execute(
                    "UPDATE sessions SET event_count = event_count + 1 WHERE session_id = ?",
                    (event.session_id,)
                )
                conn.commit()
            except sqlite3.IntegrityError:
                pass
            finally:
                conn.close()

    def get_sessions(self) -> list[dict]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT session_id, watch_path, started_at, ended_at, event_count FROM sessions ORDER BY started_at DESC LIMIT 50"
            ).fetchall()
            conn.close()
            return [dict(r) for r in rows]

    def get_events(self, path_filter: Optional[str] = None, session_id: Optional[str] = None,
                   limit: int = 100) -> list[dict]:
        clauses, params = [], []
        if path_filter:
            clauses.append("file_path LIKE ?")
            params.append(f"%{path_filter}%")
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                f"SELECT * FROM events {where} ORDER BY detected_at DESC LIMIT ?",
                params + [limit]
            ).fetchall()
            conn.close()
            return [dict(r) for r in rows]

    def clear_events(self, path_filter: Optional[str] = None) -> int:
        with self._lock:
            conn = self._connect()
            if path_filter:
                cur = conn.execute("DELETE FROM events WHERE file_path LIKE ?", (f"%{path_filter}%",))
            else:
                cur = conn.execute("DELETE FROM events")
            conn.commit()
            count = cur.rowcount
            conn.close()
            return count


# ─────────────────────────────────────────────
# Event Handlers
# ─────────────────────────────────────────────

class EventHandler:
    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        raise NotImplementedError


class ConsoleHandler(EventHandler):
    def __init__(self):
        self._csv_writer: Optional[csv.writer] = None
        self._csv_buf: Optional[io.StringIO] = None
        self._first = True

    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        if config.quiet:
            return
        root = str(config.watch_path)
        if config.output_format == "json":
            print(event.format_json(root), flush=True)
        elif config.output_format == "csv":
            if self._first:
                print("timestamp,event_type,path,relpath,filename,ext,size,hash,session_id")
                self._first = False
            print(",".join(str(x) for x in event.format_csv_row(root)), flush=True)
        else:
            print(event.format_text(root), flush=True)


class FileLogHandler(EventHandler):
    def __init__(self, log_file: Path):
        self.log_file = log_file
        log_file.parent.mkdir(parents=True, exist_ok=True)

    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(event.format_json(str(config.watch_path)) + "\n")
        except OSError as e:
            print(f"[FileWatcher] Log write error: {e}", file=sys.stderr)


class CommandHandler(EventHandler):
    """Execute shell command with event variable substitution."""

    VARS = {
        "{path}":      lambda e, r: e.path,
        "{filename}":  lambda e, r: e.filename,
        "{dirname}":   lambda e, r: e.dirname,
        "{event}":     lambda e, r: e.event_type.value,
        "{timestamp}": lambda e, r: e.timestamp,
        "{size}":      lambda e, r: str(e.state.size),
        "{ext}":       lambda e, r: e.ext,
        "{relpath}":   lambda e, r: os.path.relpath(e.path, r),
        "{hash}":      lambda e, r: e.state.sha256,
        "{event_id}":  lambda e, r: e.event_id,
    }

    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        cmd = config.command or ""
        root = str(config.watch_path)
        for var, fn in self.VARS.items():
            cmd = cmd.replace(var, fn(event, root))
        try:
            result = subprocess.run(
                cmd, shell=True, timeout=config.command_timeout,
                capture_output=True, text=True
            )
            if result.stdout:
                print(result.stdout.rstrip(), flush=True)
            if result.returncode != 0 and result.stderr:
                print(f"[cmd stderr] {result.stderr.rstrip()}", file=sys.stderr, flush=True)
        except subprocess.TimeoutExpired:
            print(f"[FileWatcher] Command timed out ({config.command_timeout}s): {cmd[:80]}", file=sys.stderr)
        except Exception as e:
            print(f"[FileWatcher] Command error: {e}", file=sys.stderr)


class SynapseHandler(EventHandler):
    """Send notification to SynapseLink on critical events."""

    def __init__(self):
        self._synapse_path = self._find_synapse()

    def _find_synapse(self) -> Optional[Path]:
        candidates = [
            Path(r"D:\BEACON_HQ\MEMORY_CORE_V2\03_INTER_AI_COMMS\THE_SYNAPSE\active"),
        ]
        for c in candidates:
            if c.exists():
                return c
        return None

    def handle(self, event: FileEvent, config: WatchConfig) -> None:
        if not self._synapse_path:
            return
        msg = {
            "from": "FileWatcher",
            "type": "file_event",
            "timestamp": event.timestamp,
            "event_type": event.event_type.value,
            "path": event.path,
            "session_id": event.session_id,
        }
        out_file = self._synapse_path / f"FILEWATCHER_{event.event_id}.json"
        try:
            out_file.write_text(json.dumps(msg, indent=2), encoding="utf-8")
        except OSError:
            pass


# ─────────────────────────────────────────────
# Delta Scanner
# ─────────────────────────────────────────────

class DeltaScanner:
    """
    Snapshot directory state and compute delta events.
    Core of the Delta Change Detection Philosophy.
    """

    def __init__(self, config: WatchConfig):
        self.config = config
        self.filter = PatternFilter(config.patterns, config.ignore_patterns)
        self._last_snapshot: dict[str, FileState] = {}

    def snapshot(self) -> dict[str, FileState]:
        """Walk directory and build {path -> FileState} snapshot."""
        result: dict[str, FileState] = {}
        root = str(self.config.watch_path)
        try:
            if self.config.recursive:
                for dirpath, dirs, files in os.walk(root):
                    # Enforce depth limit
                    depth = len(Path(dirpath).relative_to(root).parts)
                    if depth >= self.config.max_depth:
                        dirs.clear()
                        continue
                    # Prune ignored directories
                    dirs[:] = [d for d in dirs if self.filter.matches(os.path.join(dirpath, d))]
                    for fname in files:
                        fpath = os.path.join(dirpath, fname)
                        state = self._stat_file(fpath)
                        if state and self.filter.matches(fpath):
                            result[fpath] = state
            else:
                for entry in os.scandir(root):
                    if entry.is_file() and self.filter.matches(entry.path):
                        state = self._stat_file(entry.path)
                        if state:
                            result[entry.path] = state
        except PermissionError as e:
            print(f"[FileWatcher] Permission denied: {e}", file=sys.stderr)
        return result

    def _stat_file(self, path: str) -> Optional[FileState]:
        try:
            st = os.stat(path)
            state = FileState(path=path, mtime=st.st_mtime, size=st.st_size)
            return state
        except (OSError, FileNotFoundError):
            return None

    def diff(self, old: dict[str, FileState], new: dict[str, FileState],
             session_id: str) -> list[FileEvent]:
        """Compute FileEvent list from two snapshots."""
        events: list[FileEvent] = []
        old_paths = set(old.keys())
        new_paths = set(new.keys())

        # CREATED: in new but not in old
        for path in new_paths - old_paths:
            state = new[path]
            state.sha256 = state.compute_hash()
            if "created" in self.config.event_types:
                events.append(FileEvent(
                    event_type=EventType.CREATED,
                    path=path, state=state, session_id=session_id
                ))

        # DELETED: in old but not in new
        for path in old_paths - new_paths:
            if "deleted" in self.config.event_types:
                events.append(FileEvent(
                    event_type=EventType.DELETED,
                    path=path, state=old[path], session_id=session_id
                ))

        # MODIFIED: in both, check if changed
        for path in old_paths & new_paths:
            old_s = old[path]
            new_s = new[path]
            # Fast check: mtime OR size changed → compute hash
            if old_s.mtime != new_s.mtime or old_s.size != new_s.size:
                new_s.sha256 = new_s.compute_hash()
                old_hash = old_s.sha256 or old_s.compute_hash()
                if new_s.sha256 != old_hash and new_s.sha256:  # empty hash = unreadable
                    if "modified" in self.config.event_types:
                        events.append(FileEvent(
                            event_type=EventType.MODIFIED,
                            path=path, state=new_s,
                            previous_state=old_s,
                            session_id=session_id
                        ))

        return events


# ─────────────────────────────────────────────
# Event Dispatcher
# ─────────────────────────────────────────────

class EventDispatcher:
    def __init__(self, config: WatchConfig):
        self.config = config
        self.handlers: list[EventHandler] = self._build_handlers()
        self.store = SQLiteStore(config.db_path)

    def _build_handlers(self) -> list[EventHandler]:
        handlers: list[EventHandler] = [ConsoleHandler()]
        if self.config.log_file:
            handlers.append(FileLogHandler(self.config.log_file))
        if self.config.command:
            handlers.append(CommandHandler())
        if self.config.synapse_notify:
            handlers.append(SynapseHandler())
        return handlers

    def dispatch(self, event: FileEvent) -> None:
        self.store.save_event(event)
        for handler in self.handlers:
            try:
                handler.handle(event, self.config)
            except Exception as e:
                print(f"[FileWatcher] Handler {type(handler).__name__} error: {e}", file=sys.stderr)


# ─────────────────────────────────────────────
# Watch Engine
# ─────────────────────────────────────────────

class WatchEngine:
    """
    Main watch loop. Runs in a background daemon thread.
    Uses Delta Change Detection to emit FileEvents.
    """

    def __init__(self, config: WatchConfig):
        self.config = config
        self.scanner = DeltaScanner(config)
        self.dispatcher = EventDispatcher(config)
        self.debouncer = Debouncer(config.debounce_ms)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._event_count = 0
        self._lock = threading.Lock()

    @property
    def event_count(self) -> int:
        with self._lock:
            return self._event_count

    def start(self) -> None:
        self.dispatcher.store.create_session(self.config)
        self._thread = threading.Thread(target=self._run, daemon=True, name="filewatcher")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.dispatcher.store.end_session(self.config.session_id)

    def _run(self) -> None:
        snapshot = self.scanner.snapshot()
        interval = self.config.interval_ms / 1000.0

        while not self._stop_event.is_set():
            time.sleep(interval)
            new_snapshot = self.scanner.snapshot()
            events = self.scanner.diff(snapshot, new_snapshot, self.config.session_id)

            for event in events:
                if not self.debouncer.is_duplicate(event):
                    self.dispatcher.dispatch(event)
                    with self._lock:
                        self._event_count += 1
                    if self.config.max_events > 0 and self._event_count >= self.config.max_events:
                        self._stop_event.set()
                        return

            snapshot = new_snapshot

    def run_once(self) -> list[FileEvent]:
        """Single scan: compare against last known state, return events."""
        self.dispatcher.store.create_session(self.config)
        try:
            # Load last snapshot from DB if available
            past_events = self.dispatcher.store.get_events(
                path_filter=str(self.config.watch_path), limit=10000
            )
            # Build a synthetic "old" snapshot from DB events
            old_snapshot: dict[str, FileState] = {}
            for ev in past_events:
                if ev["event_type"] != "deleted":
                    old_snapshot[ev["file_path"]] = FileState(
                        path=ev["file_path"],
                        mtime=0.0,
                        size=ev.get("file_size") or 0,
                        sha256=ev.get("file_hash") or "",
                    )

            new_snapshot = self.scanner.snapshot()
            # Compute hashes for new snapshot for accurate comparison
            for state in new_snapshot.values():
                state.sha256 = state.compute_hash()

            events = self.scanner.diff(old_snapshot, new_snapshot, self.config.session_id)
            for event in events:
                self.dispatcher.dispatch(event)
            return events
        finally:
            self.dispatcher.store.end_session(self.config.session_id)


# ─────────────────────────────────────────────
# CLI Commands
# ─────────────────────────────────────────────

def cmd_watch(args: argparse.Namespace) -> int:
    """Start watching a directory."""
    watch_path = Path(args.path).resolve()
    if not watch_path.exists():
        print(f"Error: Watch path does not exist: {watch_path}", file=sys.stderr)
        return 1
    if not watch_path.is_dir():
        print(f"Error: Watch path must be a directory: {watch_path}", file=sys.stderr)
        return 1

    event_types: set[str] = set()
    if hasattr(args, "event") and args.event:
        for e in args.event:
            if e == "all":
                event_types = {"created", "modified", "deleted"}
                break
            event_types.add(e)
    if not event_types:
        event_types = {"created", "modified", "deleted"}

    patterns = args.pattern if hasattr(args, "pattern") and args.pattern else ["*"]
    ignore = args.ignore if hasattr(args, "ignore") and args.ignore else list(DEFAULT_IGNORE_PATTERNS)

    config = WatchConfig(
        watch_path=watch_path,
        interval_ms=getattr(args, "interval", 500),
        patterns=patterns,
        ignore_patterns=ignore,
        recursive=not getattr(args, "no_recursive", False),
        max_depth=getattr(args, "depth", 10),
        debounce_ms=getattr(args, "debounce", 200),
        command=getattr(args, "command", None),
        command_timeout=getattr(args, "command_timeout", 30),
        event_types=event_types,
        log_file=Path(args.log_file) if getattr(args, "log_file", None) else None,
        output_format=getattr(args, "format", "text"),
        synapse_notify=getattr(args, "synapse", False),
        max_events=getattr(args, "max_events", 0),
        once=getattr(args, "once", False),
        db_path=Path(args.db) if getattr(args, "db", None) else DB_DEFAULT,
        quiet=getattr(args, "quiet", False),
        no_banner=getattr(args, "no_banner", False),
    )

    if not config.no_banner and config.output_format == "text":
        print(BANNER)
        print(f"Watching: {watch_path}")
        print(f"Patterns: {', '.join(config.patterns)} | Interval: {config.interval_ms}ms | Recursive: {config.recursive}")
        if config.command:
            print(f"Command:  {config.command}")
        print("-" * 54)

    if config.once:
        return _run_once(config)

    engine = WatchEngine(config)
    engine.start()

    if not config.no_banner and config.output_format == "text":
        print("Press Ctrl+C to stop watching.\n", flush=True)

    try:
        while not engine._stop_event.is_set():
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        if not config.quiet and config.output_format == "text":
            print(f"\n[FileWatcher] Stopped. Events detected: {engine.event_count}", flush=True)

    return 0


def _run_once(config: WatchConfig) -> int:
    """Single-scan mode."""
    engine = WatchEngine(config)
    events = engine.run_once()
    if not config.quiet and config.output_format == "text":
        if not events:
            print("No changes detected.")
    return 0


def cmd_once(args: argparse.Namespace) -> int:
    """Alias: single-scan mode."""
    args.once = True
    return cmd_watch(args)


def cmd_list(args: argparse.Namespace) -> int:
    """List watch sessions."""
    db_path = Path(args.db) if getattr(args, "db", None) else DB_DEFAULT
    if not db_path.exists():
        print("No watch history found (database not yet created).")
        return 0
    store = SQLiteStore(db_path)
    sessions = store.get_sessions()
    if not sessions:
        print("No sessions found.")
        return 0
    print(f"{'Session ID':<14}  {'Watch Path':<40}  {'Started':<20}  {'Events':>6}")
    print("-" * 90)
    for s in sessions:
        ended = "running" if not s["ended_at"] else "done"
        print(f"{s['session_id']:<14}  {s['watch_path'][:38]:<40}  {s['started_at'][:19]:<20}  {s['event_count']:>6}")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Show event history for a path."""
    db_path = Path(args.db) if getattr(args, "db", None) else DB_DEFAULT
    if not db_path.exists():
        print("No watch history found.")
        return 0
    store = SQLiteStore(db_path)
    path_filter = getattr(args, "path", None)
    limit = getattr(args, "limit", 50)
    events = store.get_events(path_filter=path_filter, limit=limit)
    if not events:
        print(f"No events found{' for: ' + path_filter if path_filter else ''}.")
        return 0

    fmt = getattr(args, "format", "text")
    if fmt == "json":
        print(json.dumps(events, indent=2))
    elif fmt == "csv":
        if events:
            print(",".join(events[0].keys()))
            for ev in events:
                print(",".join(str(v) for v in ev.values()))
    else:
        print(f"{'Time':<20}  {'Type':<10}  {'File'}")
        print("-" * 80)
        for ev in events:
            ts = ev["detected_at"][:19]
            print(f"{ts:<20}  {ev['event_type']:<10}  {ev['file_path']}")
    return 0


def cmd_clear(args: argparse.Namespace) -> int:
    """Clear event history."""
    db_path = Path(args.db) if getattr(args, "db", None) else DB_DEFAULT
    if not db_path.exists():
        print("No history to clear.")
        return 0
    store = SQLiteStore(db_path)
    path_filter = getattr(args, "path", None)
    count = store.clear_events(path_filter=path_filter)
    print(f"Cleared {count} events{' for: ' + path_filter if path_filter else ''}.")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    """Run a quick demo — watch a temp directory."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmpdir:
        print(f"[Demo] Watching temp directory: {tmpdir}")
        print("[Demo] Creating test files in 2 seconds...\n")

        config = WatchConfig(
            watch_path=Path(tmpdir),
            interval_ms=200,
            patterns=["*"],
            debounce_ms=100,
            max_events=4,
            no_banner=True,
        )
        engine = WatchEngine(config)
        engine.start()

        time.sleep(0.5)

        # Create events
        test_file = Path(tmpdir) / "hello.txt"
        test_file.write_text("Hello, FileWatcher!")
        time.sleep(0.5)
        test_file.write_text("Hello, FileWatcher! (modified)")
        time.sleep(0.5)
        (Path(tmpdir) / "world.py").write_text("print('world')")
        time.sleep(0.5)
        test_file.unlink()
        time.sleep(0.5)

        engine.stop()
        print(f"\n[Demo] Complete! Detected {engine.event_count} events.")
    return 0


# ─────────────────────────────────────────────
# CLI Parser
# ─────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="filewatcher",
        description=f"FileWatcher v{VERSION} — Real-time file system event monitor (zero dependencies)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  filewatcher watch src/             # Watch src/ for all changes
  filewatcher watch . --pattern "*.py" --command "pytest {path}"
  filewatcher watch logs/ --event modified --log-file events.log
  filewatcher once . --format json   # Single scan, JSON output
  filewatcher list                   # List sessions
  filewatcher history src/main.py    # Show event history
  filewatcher demo                   # Quick demo
        """
    )
    parser.add_argument("--version", action="version", version=f"FileWatcher v{VERSION}")

    # Shared db argument applied to all subcommands via a parent parser
    db_parent = argparse.ArgumentParser(add_help=False)
    db_parent.add_argument("--db", metavar="PATH",
                           help="SQLite database path (default: ~/.filewatcher/events.db)")

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # ── watch ──
    p_watch = sub.add_parser("watch", help="Start watching a directory for changes",
                             parents=[db_parent])
    p_watch.add_argument("path", help="Directory to watch")
    p_watch.add_argument("--interval", type=int, default=500, metavar="MS",
                         help="Poll interval in milliseconds (default: 500)")
    p_watch.add_argument("--pattern", action="append", default=None, metavar="GLOB",
                         help="File pattern to watch (default: *). Repeatable: --pattern '*.py' --pattern '*.json'")
    p_watch.add_argument("--ignore", action="append", default=None, metavar="GLOB",
                         help="Pattern to ignore. Repeatable.")
    p_watch.add_argument("--no-recursive", action="store_true",
                         help="Watch top-level directory only (not subdirectories)")
    p_watch.add_argument("--depth", type=int, default=10, metavar="N",
                         help="Max recursion depth (default: 10)")
    p_watch.add_argument("--debounce", type=int, default=200, metavar="MS",
                         help="Suppress duplicate events within N ms (default: 200)")
    p_watch.add_argument("--command", metavar="CMD",
                         help="Shell command to run on event. Use {path}, {event}, {filename}, {relpath}, {size}, {ext}, {hash}")
    p_watch.add_argument("--command-timeout", type=int, default=30, metavar="SEC",
                         help="Command timeout in seconds (default: 30)")
    p_watch.add_argument("--event", action="append", choices=["created", "modified", "deleted", "all"],
                         metavar="TYPE", help="Event types to watch: created, modified, deleted, all (default: all)")
    p_watch.add_argument("--log-file", metavar="PATH",
                         help="Write events to log file (JSON format, one per line)")
    p_watch.add_argument("--format", choices=["text", "json", "csv"], default="text",
                         help="Output format (default: text)")
    p_watch.add_argument("--synapse", action="store_true",
                         help="Send Synapse notification on events")
    p_watch.add_argument("--max-events", type=int, default=0, metavar="N",
                         help="Stop after N events (default: unlimited)")
    p_watch.add_argument("--once", action="store_true",
                         help="Single scan pass then exit")
    p_watch.add_argument("--quiet", action="store_true",
                         help="Suppress console output (useful with --command or --log-file)")
    p_watch.add_argument("--no-banner", action="store_true",
                         help="Suppress startup banner")
    p_watch.set_defaults(func=cmd_watch)

    # ── once ──
    p_once = sub.add_parser("once", help="Single scan: detect changes since last run, then exit",
                            parents=[db_parent])
    p_once.add_argument("path", help="Directory to scan")
    p_once.add_argument("--pattern", action="append", default=None, metavar="GLOB")
    p_once.add_argument("--ignore", action="append", default=None, metavar="GLOB")
    p_once.add_argument("--no-recursive", action="store_true")
    p_once.add_argument("--format", choices=["text", "json", "csv"], default="text")
    p_once.add_argument("--quiet", action="store_true")
    p_once.add_argument("--no-banner", action="store_true", default=True)
    p_once.set_defaults(func=cmd_once)

    # ── list ──
    p_list = sub.add_parser("list", help="List watch sessions", parents=[db_parent])
    p_list.set_defaults(func=cmd_list)

    # ── history ──
    p_hist = sub.add_parser("history", help="Show event history", parents=[db_parent])
    p_hist.add_argument("path", nargs="?", default=None, help="Filter by file path (optional)")
    p_hist.add_argument("--limit", type=int, default=50, help="Max events to show (default: 50)")
    p_hist.add_argument("--format", choices=["text", "json", "csv"], default="text")
    p_hist.set_defaults(func=cmd_history)

    # ── clear ──
    p_clear = sub.add_parser("clear", help="Clear event history", parents=[db_parent])
    p_clear.add_argument("path", nargs="?", default=None, help="Filter by path (default: clear all)")
    p_clear.set_defaults(func=cmd_clear)

    # ── demo ──
    p_demo = sub.add_parser("demo", help="Run a quick demonstration")
    p_demo.set_defaults(func=cmd_demo)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not hasattr(args, "func"):
        parser.print_help()
        return 0

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
