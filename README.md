# Vaddio ConferenceSHOT AV CLI Control

A zero-dependency Python CLI script to control your **Vaddio ConferenceSHOT AV** camera (`vaddio-conferenceshot-av-d8-80-39-a9-68-08.lan`) over Telnet (port 23) and automatically make it face forward.

## Setup

Open `vaddio_control.py` and enter your camera credentials near the top of the file:

```python
CAMERA_HOST = "vaddio-conferenceshot-av-d8-80-39-a9-68-08.lan"
CAMERA_PORT = 23
USERNAME = "admin"
PASSWORD = "your-password-here"
```

*(If you leave `PASSWORD` blank, the script will prompt you securely at runtime, or you can pass `VADDIO_USER`/`VADDIO_PASS` environment variables or `-u`/`-p` flags.)*

## Usage

```bash
# Default: wake from standby and face forward (camera standby off + camera home)
./vaddio_control.py

# Explicitly center to pan=0, tilt=0 instead of the saved home preset
./vaddio_control.py center

# Pan left or right (defaults to 0.5s at speed 12)
./vaddio_control.py left
./vaddio_control.py right

# Pan left/right with custom duration, speed (1-24), or relative degrees
./vaddio_control.py left --duration 1.5 --speed 15
./vaddio_control.py right --degrees 30

# Sweep automatically left and right, then return forward
./vaddio_control.py sweep
./vaddio_control.py sweep --angle 60 --speed 10 --pause 1.5 --cycles 3
./vaddio_control.py sweep --cycles 0   # Loop until Ctrl+C

# Stop any ongoing pan movement
./vaddio_control.py stop

# Toggle IP streaming on/off (default), or set/inspect it explicitly
./vaddio_control.py stream
./vaddio_control.py stream on
./vaddio_control.py stream off
./vaddio_control.py stream get
./vaddio_control.py stream settings

# Put camera into standby (parked/privacy position) or wake it
./vaddio_control.py standby on
./vaddio_control.py standby off

# Check current standby, pan, tilt, and zoom
./vaddio_control.py status

# Recall a saved preset (e.g. preset 1)
./vaddio_control.py preset 1

# Run any raw Vaddio CLI command
./vaddio_control.py cmd "camera home"
```

Add `-v` / `--verbose` before the subcommand to inspect raw Telnet traffic if you need to troubleshoot.
