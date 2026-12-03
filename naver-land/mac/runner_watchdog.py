#!/usr/bin/env python3
"""Event-driven local GitHub Actions runner supervisor; Python 3.9+, macOS."""
import datetime
import fcntl
import os
import re
import queue
import signal
import subprocess
import sys
import time
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOG = Path.home() / "HITEL-NaverLand" / "runner_watchdog.log"
EXPIRED = re.compile(r"Runner connect error:.*(?:the token expired|token has expired)", re.I)
JOB_START = re.compile(r"\bRunning job:", re.I)
JOB_END = re.compile(r"\bJob .+ completed with result:", re.I)
REGISTRATION_LOST = re.compile(r"runner registration has been deleted|runner is not configured|not configured. run config", re.I)


def event(name, detail=""):
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    line = f"{stamp} [{name}] {detail}".rstrip()
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(LOG), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def process_table():
    return subprocess.check_output(["ps", "-axo", "pid=,pgid=,command="], text=True)


def existing_listener():
    target = str(BASE / "bin" / "Runner.Listener")
    for row in process_table().splitlines():
        parts = row.strip().split(None, 2)
        if len(parts) == 3 and parts[2].startswith(target) and (
            len(parts[2]) == len(target) or parts[2][len(target)] == " "
        ):
            return int(parts[0])
    return None


def worker_in_group(pgid):
    for row in process_table().splitlines():
        parts = row.strip().split(None, 2)
        if len(parts) != 3 or parts[1] != str(pgid):
            continue
        if re.search(r"(?:^|/)Runner\.Worker(?:\s|$)", parts[2]):
            return True
    return False


class State:
    def __init__(self):
        self.active = False
        self.expired = False
        self.registration_lost = False

    def feed(self, line):
        if JOB_START.search(line):
            self.active = True
        if JOB_END.search(line):
            self.active = False
        if EXPIRED.search(line):
            self.expired = True
        if REGISTRATION_LOST.search(line):
            self.registration_lost = True
        if "Listening for Jobs" in line or "Runner reconnected" in line:
            self.expired = False

    def restart_safe(self, worker_present):
        return self.expired and not self.active and not worker_present


def stop_child(child):
    if child.poll() is not None:
        return
    for sig, timeout in ((signal.SIGINT, 15), (signal.SIGTERM, 10)):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            break
        try:
            child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            continue
        break
    if child.poll() is None:
        raise RuntimeError("Runner did not shut down safely; manual intervention required")


def supervisor():
    if not (BASE / "run.sh").is_file():
        raise RuntimeError("Place this file in the existing actions-runner-naverland directory.")
    with (BASE / ".hitel_watchdog.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            event("ALREADY_RUNNING")
            return 2
        child = None
        delay = 5
        try:
            while True:
                existing = existing_listener()
                if existing:
                    event("EXISTING_LISTENER", f"pid={existing}; stop the old runner first")
                    return 2
                state = State()
                start = time.monotonic()
                event("RUNNER_START")
                child = subprocess.Popen(
                    ["/bin/bash", str(BASE / "run.sh")], cwd=str(BASE),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, errors="replace", bufsize=1, start_new_session=True,
                )
                assert child.stdout is not None
                lines = queue.Queue()
                def read_output(stream, output):
                    try:
                        for line in stream:
                            output.put(line)
                    finally:
                        output.put(None)
                threading.Thread(target=read_output, args=(child.stdout, lines), daemon=True).start()
                deferred = False
                while True:
                    try:
                        line = lines.get(timeout=1)
                    except queue.Empty:
                        line = ""
                    if line is None:
                        break
                    if line:
                        print(line, end="", flush=True)
                        state.feed(line)
                    if state.registration_lost and not state.active and not worker_in_group(child.pid):
                        event("REGISTRATION_LOST", "stop and check GitHub runner registration")
                        stop_child(child)
                        return 3
                    if state.expired:
                        if state.restart_safe(worker_in_group(child.pid)):
                            event("TOKEN_EXPIRED_RESTART", "no active job")
                            stop_child(child)
                            break
                        if not deferred:
                            event("RECOVERY_DEFERRED", "job still active")
                            deferred = True
                    else:
                        deferred = False
                child.wait()
                child = None
                if time.monotonic() - start > 600:
                    delay = 5
                event("RUNNER_RESTART_WAIT", f"seconds={delay}")
                time.sleep(delay)
                delay = min(delay * 2, 60)
        except KeyboardInterrupt:
            event("WATCHDOG_STOP", "manual interrupt")
            return 0
        finally:
            if child is not None:
                stop_child(child)


def self_test():
    s = State()
    s.feed("2026-12-03 15:09:32Z: Runner connect error: The token expired on 12/03/2026 15:14:32. Retrying until reconnected.")
    assert s.restart_safe(False)
    assert not s.restart_safe(True)
    s.feed("2026-12-03 15:10:00Z: Running job: verify")
    assert not s.restart_safe(False)
    s.feed("Job verify completed with result: Succeeded")
    assert s.restart_safe(False)
    s.feed("Listening for Jobs")
    assert not s.restart_safe(False)
    s.feed("Runner registration has been deleted from the server")
    assert s.registration_lost
    print("SELF_TEST_OK: expired/idle, worker guard, active job guard, recovered, missing registration")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        sys.exit(supervisor())
