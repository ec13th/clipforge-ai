"""
ClipForge AI — Background Service Runner
=========================================
This script runs ClipForge as a persistent background service that:
  - Runs without a visible console window (when launched with pythonw.exe)
  - Auto-restarts on crash (up to 10 times per hour)
  - Writes a PID file for easy stopping
  - Logs all output to clipforge.log

Usage:
  Start:  pythonw.exe run_service.py       (no console window)
  Start:  python run_service.py            (with console for debugging)
  Stop:   python run_service.py --stop
"""

import os
import sys
import time
import signal
import subprocess
import argparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PID_FILE = os.path.join(BASE_DIR, "clipforge.pid")
LOG_FILE = os.path.join(BASE_DIR, "clipforge.log")
APP_FILE = os.path.join(BASE_DIR, "app.py")

MAX_RESTARTS_PER_HOUR = 10


def write_pid():
    """Write our PID to a file so stop_background.bat or --stop can find us."""
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))


def remove_pid():
    """Clean up PID file on exit."""
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
    except OSError:
        pass


def stop_service():
    """Stop a running ClipForge service by reading its PID file."""
    if not os.path.exists(PID_FILE):
        print("[ClipForge] No PID file found. Service may not be running.")
        return

    with open(PID_FILE, "r") as f:
        pid = int(f.read().strip())

    print(f"[ClipForge] Stopping service (PID: {pid})...")
    try:
        os.kill(pid, signal.SIGTERM)
        print("[ClipForge] Service stopped.")
    except ProcessLookupError:
        print("[ClipForge] Process not found — it may have already stopped.")
    except PermissionError:
        print("[ClipForge] Permission denied. Try running as Administrator.")
        # Fallback: use taskkill on Windows
        os.system(f"taskkill /PID {pid} /T /F")

    remove_pid()


def run_service():
    """Run the Flask app with auto-restart on crash."""
    write_pid()

    restart_times = []
    python = sys.executable

    print(f"[ClipForge] Service starting (PID: {os.getpid()})")
    print(f"[ClipForge] App: {APP_FILE}")
    print(f"[ClipForge] Log: {LOG_FILE}")
    print(f"[ClipForge] Python: {python}")

    try:
        while True:
            # Check restart rate limiting
            now = time.time()
            restart_times = [t for t in restart_times if now - t < 3600]
            if len(restart_times) >= MAX_RESTARTS_PER_HOUR:
                msg = f"[ClipForge] Too many restarts ({MAX_RESTARTS_PER_HOUR}/hour). Waiting 10 minutes..."
                print(msg)
                with open(LOG_FILE, "a") as lf:
                    lf.write(msg + "\n")
                time.sleep(600)
                restart_times.clear()

            restart_times.append(time.time())

            # Start the Flask app as a subprocess
            with open(LOG_FILE, "a") as log_out:
                log_out.write(f"\n{'='*60}\n")
                log_out.write(f"[Service] Starting ClipForge at {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                log_out.write(f"{'='*60}\n")
                log_out.flush()

                proc = subprocess.Popen(
                    [python, APP_FILE],
                    stdout=log_out,
                    stderr=log_out,
                    cwd=BASE_DIR,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )

            print(f"[ClipForge] App started (subprocess PID: {proc.pid})")

            # Wait for the subprocess to exit
            exit_code = proc.wait()

            if exit_code == 0:
                print("[ClipForge] App exited cleanly (code 0). Stopping service.")
                break
            else:
                msg = f"[ClipForge] App crashed (exit code: {exit_code}). Restarting in 5 seconds..."
                print(msg)
                with open(LOG_FILE, "a") as lf:
                    lf.write(msg + "\n")
                time.sleep(5)

    except KeyboardInterrupt:
        print("\n[ClipForge] Service interrupted by user.")
    finally:
        remove_pid()
        print("[ClipForge] Service stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ClipForge AI Background Service")
    parser.add_argument("--stop", action="store_true", help="Stop the running service")
    args = parser.parse_args()

    if args.stop:
        stop_service()
    else:
        run_service()
