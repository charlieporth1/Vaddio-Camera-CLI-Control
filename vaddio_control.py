#!/usr/bin/env python3
"""
Vaddio ConferenceSHOT AV CLI Controller

Connects to a Vaddio ConferenceSHOT AV camera over Telnet (port 23) and
automatically makes it face forward (wakes from standby + moves to home).

Usage:
    ./vaddio_control.py                  # Wake camera and face forward (home)
    ./vaddio_control.py forward          # Same as above
    ./vaddio_control.py center           # Wake camera and set pan=0, tilt=0
    ./vaddio_control.py left             # Pan left briefly (or --degrees / --duration)
    ./vaddio_control.py right            # Pan right briefly (or --degrees / --duration)
    ./vaddio_control.py sweep            # Pan left and right automatically
    ./vaddio_control.py stop             # Stop camera pan movement
    ./vaddio_control.py stream           # Toggle IP streaming on/off
    ./vaddio_control.py stream on|off    # Turn IP streaming on or off
    ./vaddio_control.py standby on       # Put camera into standby (privacy/parked)
    ./vaddio_control.py standby off      # Wake camera from standby
    ./vaddio_control.py status           # Show standby, pan, tilt, zoom status
    ./vaddio_control.py preset 1         # Recall camera preset 1
    ./vaddio_control.py cmd "camera home"# Send any raw Vaddio CLI command
"""

import argparse
import getpass
import os
import re
import select
import socket
import sys
import time
from typing import List, Optional, Tuple

# =============================================================================
# CONFIGURATION — Enter your Vaddio camera credentials here if desired.
# You can also override these via environment variables (VADDIO_HOST,
# VADDIO_USER, VADDIO_PASS) or CLI flags (--host, --username, --password).
# =============================================================================
CAMERA_HOST = "vaddio-conferenceshot-av-d8-80-39-a9-68-08.lan"
CAMERA_PORT = 23
USERNAME = "admin"
PASSWORD = "password"  # <-- Enter your camera password here (leave blank to be prompted)
# =============================================================================

# Telnet protocol bytes
IAC = 255
DONT = 254
DO = 253
WONT = 252
WILL = 251
SB = 250
SE = 240

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class VaddioTelnetError(Exception):
    """Raised when communication or authentication with the camera fails."""


class VaddioTelnetClient:
    """Minimal pure-stdlib Telnet client for Vaddio ConferenceSHOT AV cameras."""

    def __init__(self, host: str, port: int = 23, timeout: float = 10.0, verbose: bool = False):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.verbose = verbose
        self.sock: Optional[socket.socket] = None
        self._buffer = ""

    def connect(self) -> None:
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            self.sock.setblocking(False)
        except OSError as exc:
            raise VaddioTelnetError(
                f"Could not connect to {self.host}:{self.port}: {exc}"
            ) from exc

    def close(self) -> None:
        if self.sock is not None:
            try:
                self._send_raw(b"exit\r\n")
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def __enter__(self) -> "VaddioTelnetClient":
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _send_raw(self, data: bytes) -> None:
        if self.sock is None:
            raise VaddioTelnetError("Not connected to camera.")
        self.sock.sendall(data)

    def _process_telnet_bytes(self, data: bytes) -> str:
        """Strip Telnet IAC negotiation bytes and politely refuse options."""
        out = bytearray()
        reply = bytearray()
        i = 0
        n = len(data)

        while i < n:
            b = data[i]
            if b == IAC and i + 1 < n:
                cmd = data[i + 1]
                if cmd == IAC:
                    out.append(IAC)
                    i += 2
                elif cmd in (DO, DONT, WILL, WONT) and i + 2 < n:
                    opt = data[i + 2]
                    if cmd == DO:
                        reply.extend((IAC, WONT, opt))
                    elif cmd == WILL:
                        reply.extend((IAC, DONT, opt))
                    i += 3
                elif cmd == SB:
                    # Skip subnegotiation until IAC SE
                    i += 2
                    while i + 1 < n and not (data[i] == IAC and data[i + 1] == SE):
                        i += 1
                    i += 2
                else:
                    i += 2
            else:
                out.append(b)
                i += 1

        if reply:
            self._send_raw(bytes(reply))

        text = out.decode("utf-8", errors="replace")
        return ANSI_ESCAPE_RE.sub("", text)

    def _read_until(self, patterns: List[re.Pattern], timeout: Optional[float] = None) -> Tuple[int, str]:
        """Read from the socket until one of `patterns` matches the buffer."""
        if self.sock is None:
            raise VaddioTelnetError("Not connected to camera.")

        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)

        while True:
            for idx, pat in enumerate(patterns):
                match = pat.search(self._buffer)
                if match:
                    matched_text = self._buffer[: match.end()]
                    self._buffer = self._buffer[match.end() :]
                    if self.verbose:
                        print(f"[RECV] {matched_text!r}", file=sys.stderr)
                    return idx, matched_text

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise VaddioTelnetError(
                    f"Timed out waiting for camera response. Buffer so far: {self._buffer!r}"
                )

            ready, _, _ = select.select([self.sock], [], [], min(remaining, 0.25))
            if not ready:
                continue

            chunk = self.sock.recv(4096)
            if not chunk:
                raise VaddioTelnetError(
                    f"Connection closed unexpectedly by camera. Buffer so far: {self._buffer!r}"
                )
            self._buffer += self._process_telnet_bytes(chunk)

    def login(self, username: str, password: str) -> None:
        """Authenticate to the Vaddio Telnet CLI."""
        login_pat = re.compile(r"login:\s*$", re.IGNORECASE)
        password_pat = re.compile(r"password:\s*$", re.IGNORECASE)
        prompt_pat = re.compile(r"(?:^|\r|\n)[^\r\n]*>\s*$")
        fail_pat = re.compile(r"(?:login incorrect|authentication failed|invalid)", re.IGNORECASE)

        # Wait for initial login or password prompt
        idx, _ = self._read_until([login_pat, password_pat, prompt_pat])

        if idx == 0:
            self._send_raw(f"{username}\r\n".encode("utf-8"))
            idx, _ = self._read_until([password_pat, prompt_pat, fail_pat])
            if idx == 2:
                raise VaddioTelnetError("Camera rejected the username.")
            if idx == 0:
                self._send_raw(f"{password}\r\n".encode("utf-8"))
                idx, text = self._read_until([prompt_pat, fail_pat, login_pat])
                if idx != 0:
                    raise VaddioTelnetError(
                        "Authentication failed. Please check your username and password."
                    )
        elif idx == 1:
            self._send_raw(f"{password}\r\n".encode("utf-8"))
            idx, _ = self._read_until([prompt_pat, fail_pat, password_pat])
            if idx != 0:
                raise VaddioTelnetError(
                    "Authentication failed. Please check your password."
                )

    def send_command(self, command: str, timeout: Optional[float] = None) -> str:
        """Send a single CLI command and return the cleaned response."""
        prompt_pat = re.compile(r"(?:^|\r|\n)[^\r\n]*>\s*$")
        if self.verbose:
            print(f"[SEND] {command}", file=sys.stderr)
        self._send_raw(f"{command}\r\n".encode("utf-8"))
        _, raw_output = self._read_until([prompt_pat], timeout=timeout)

        # Clean echoed command and trailing prompt line
        lines = [line.strip() for line in raw_output.replace("\r", "").splitlines()]
        cleaned: List[str] = []
        for i, line in enumerate(lines):
            if i == 0 and line == command.strip():
                continue
            if i == len(lines) - 1 and line.endswith(">"):
                continue
            if line:
                cleaned.append(line)

        result = "\n".join(cleaned)
        if any(line.upper().startswith("ERROR") for line in cleaned):
            raise VaddioTelnetError(f"Camera returned error for '{command}': {result}")
        return result


def resolve_credentials(args: argparse.Namespace) -> Tuple[str, str]:
    username = args.username or os.environ.get("VADDIO_USER") or USERNAME
    password = args.password if args.password is not None else (os.environ.get("VADDIO_PASS") or PASSWORD)

    if not username:
        username = input("Vaddio username [admin]: ").strip() or "admin"
    if not password:
        password = getpass.getpass(f"Vaddio password for {username}@{args.host}: ")
    return username, password


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="CLI control for Vaddio ConferenceSHOT AV (defaults to facing forward)."
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("VADDIO_HOST", CAMERA_HOST),
        help=f"Camera hostname or IP (default: {CAMERA_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=CAMERA_PORT,
        help=f"Telnet port (default: {CAMERA_PORT})",
    )
    parser.add_argument(
        "-u",
        "--username",
        default=None,
        help="Camera username (overrides USERNAME in script / VADDIO_USER)",
    )
    parser.add_argument(
        "-p",
        "--password",
        default=None,
        help="Camera password (overrides PASSWORD in script / VADDIO_PASS)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Command/connection timeout in seconds (default: 15)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show raw Telnet traffic for debugging",
    )

    subparsers = parser.add_subparsers(dest="action")

    subparsers.add_parser(
        "forward",
        aliases=["home"],
        help="Wake camera from standby and move to home/forward position (default)",
    )
    subparsers.add_parser(
        "center",
        help="Wake camera from standby and move to pan=0, tilt=0",
    )

    for direction in ("left", "right"):
        dir_p = subparsers.add_parser(
            direction,
            help=f"Pan camera {direction}",
        )
        dir_p.add_argument(
            "-s",
            "--speed",
            type=int,
            default=12,
            help="Pan speed 1-24 (default: 12)",
        )
        dir_p.add_argument(
            "-d",
            "--duration",
            type=float,
            default=0.5,
            help="Seconds to pan before stopping (default: 0.5; ignored if --degrees or --continuous)",
        )
        dir_p.add_argument(
            "--degrees",
            type=float,
            default=None,
            help="Move by a relative number of degrees instead of timed panning",
        )
        dir_p.add_argument(
            "--continuous",
            action="store_true",
            help="Start panning and leave moving until 'stop' is run",
        )

    sweep_p = subparsers.add_parser(
        "sweep",
        help="Automatically pan back and forth (left and right)",
    )
    sweep_p.add_argument(
        "-a",
        "--angle",
        type=float,
        default=45.0,
        help="Degrees to pan left and right from center (default: 45)",
    )
    sweep_p.add_argument(
        "-s",
        "--speed",
        type=int,
        default=12,
        help="Pan speed 1-24 (default: 12)",
    )
    sweep_p.add_argument(
        "--pause",
        type=float,
        default=1.0,
        help="Seconds to pause at each end (default: 1.0)",
    )
    sweep_p.add_argument(
        "-c",
        "--cycles",
        type=int,
        default=1,
        help="Number of left-right cycles (0 = loop until Ctrl+C; default: 1)",
    )

    subparsers.add_parser("stop", help="Stop any ongoing pan movement")

    stream_p = subparsers.add_parser(
        "stream",
        aliases=["streaming"],
        help="Toggle, enable, disable, or inspect IP streaming (default: toggle)",
    )
    stream_p.add_argument(
        "state",
        nargs="?",
        choices=["toggle", "on", "off", "get", "settings"],
        default="toggle",
        help="Streaming action (default: toggle)",
    )

    standby_p = subparsers.add_parser("standby", help="Control or check standby mode")
    standby_p.add_argument(
        "state",
        nargs="?",
        choices=["on", "off", "toggle", "get"],
        default="get",
        help="Standby state (default: get)",
    )

    subparsers.add_parser("status", help="Show standby, pan, tilt, and zoom status")

    preset_p = subparsers.add_parser("preset", help="Recall a saved camera preset")
    preset_p.add_argument("number", type=int, help="Preset number to recall")

    cmd_p = subparsers.add_parser("cmd", help="Send a raw Vaddio Telnet command")
    cmd_p.add_argument("command", nargs="+", help="Raw command string to execute")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    action = args.action or "forward"

    username, password = resolve_credentials(args)

    try:
        with VaddioTelnetClient(
            host=args.host,
            port=args.port,
            timeout=args.timeout,
            verbose=args.verbose,
        ) as cam:
            cam.login(username, password)

            if action in ("forward", "home"):
                print(f"Waking {args.host} and facing forward...")
                cam.send_command("camera standby off")
                cam.send_command("camera home")
                print("Done: camera is awake and facing forward.")

            elif action == "center":
                print(f"Waking {args.host} and centering (pan=0, tilt=0)...")
                cam.send_command("camera standby off")
                cam.send_command("camera pan set 0")
                cam.send_command("camera tilt set 0")
                print("Done: camera is awake and centered.")

            elif action in ("left", "right"):
                speed = max(1, min(24, args.speed))
                cam.send_command("camera standby off")
                if args.degrees is not None:
                    pan_out = cam.send_command("camera pan get")
                    match = re.search(r"[-+]?\d+(?:\.\d+)?", pan_out)
                    if not match:
                        raise VaddioTelnetError(f"Could not parse current pan position: {pan_out!r}")
                    current_pan = float(match.group(0))
                    delta = -abs(args.degrees) if action == "left" else abs(args.degrees)
                    target = max(-160.0, min(160.0, current_pan + delta))
                    print(f"Panning {action} to {target:.1f}° (speed {speed})...")
                    cam.send_command(f"camera pan set {target:.2f} {speed}")
                    print(f"Done: pan is now at {target:.1f}°.")
                elif args.continuous:
                    print(f"Panning {action} continuously (speed {speed}). Run 'stop' to halt.")
                    cam.send_command(f"camera pan {action} {speed}")
                else:
                    print(f"Panning {action} for {args.duration}s (speed {speed})...")
                    cam.send_command(f"camera pan {action} {speed}")
                    try:
                        time.sleep(max(0.05, args.duration))
                    finally:
                        cam.send_command("camera pan stop")
                    print("Done.")

            elif action == "sweep":
                speed = max(1, min(24, args.speed))
                angle = max(1.0, min(160.0, abs(args.angle)))
                cycles = args.cycles
                cam.send_command("camera standby off")
                print(
                    f"Sweeping left (-{angle:.1f}°) and right (+{angle:.1f}°) "
                    f"at speed {speed} "
                    f"({'looping until Ctrl+C' if cycles == 0 else f'{cycles} cycle(s)'})..."
                )
                count = 0
                try:
                    while cycles == 0 or count < cycles:
                        count += 1
                        cam.send_command(f"camera pan set {-angle:.2f} {speed}")
                        if args.pause > 0:
                            time.sleep(args.pause)
                        cam.send_command(f"camera pan set {angle:.2f} {speed}")
                        if args.pause > 0:
                            time.sleep(args.pause)
                except KeyboardInterrupt:
                    print("\nStopping sweep...")
                    cam.send_command("camera pan stop")
                    return 130
                cam.send_command("camera home")
                print("Done: returned to forward/home position.")

            elif action == "stop":
                cam.send_command("camera pan stop")
                print("Stopped camera pan.")

            elif action in ("stream", "streaming"):
                if args.state == "settings":
                    out = cam.send_command("streaming settings get")
                    print(out or "OK")
                else:
                    out = cam.send_command(f"streaming ip enable {args.state}")
                    if args.state == "toggle":
                        status_out = cam.send_command("streaming ip enable get")
                        lines = [l for l in status_out.splitlines() if l.upper() != "OK"]
                        print("\n".join(lines) if lines else (out or "OK"))
                    else:
                        print(out or "OK")

            elif action == "standby":
                out = cam.send_command(f"camera standby {args.state}")
                print(out or "OK")

            elif action == "status":
                for query in (
                    "camera standby get",
                    "streaming ip enable get",
                    "camera pan get",
                    "camera tilt get",
                    "camera zoom get",
                ):
                    out = cam.send_command(query)
                    for line in out.splitlines():
                        if line.upper() != "OK":
                            print(line)

            elif action == "preset":
                cam.send_command("camera standby off")
                out = cam.send_command(f"camera preset recall {args.number}")
                print(out or f"Recalled preset {args.number}.")

            elif action == "cmd":
                raw_cmd = " ".join(args.command)
                out = cam.send_command(raw_cmd)
                print(out or "OK")

    except VaddioTelnetError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130

    return 0


if __name__ == "__main__":
    sys.exit(main())
