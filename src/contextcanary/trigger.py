"""Trigger an app's dictation with a spoken test sentence (macOS).

After `place` has put the canaries out, `trigger`:

  1. checks that keys can be sent (Accessibility) and that the audio device exists
  2. optionally starts mitmdump with the recorder (--record)
  3. brings the window from `place` back to the front, so the dictated text
     lands in the test page or the password dialog and not in the terminal
  4. presses the app's hotkey, speaks the test sentence into the audio device,
     then releases the hotkey (hold mode) or presses it again (toggle mode)
  5. waits for the app to send what it sends, then stops mitmdump with Ctrl-C

The sentence is the same in every run. It is not a canary: audio is not
checked, only the text context an app sends along with it.

Speech goes to BlackHole, a free virtual audio device (brew install
blackhole-2ch). Set the app's microphone to "BlackHole 2ch" and the app hears
`say` directly, with no speakers or room noise. --audio-device default plays
the sentence out loud instead, for the built-in microphone to pick up.

Keys are sent as CoreGraphics key events from a small JavaScript for
Automation (JXA) script run by osascript. macOS drops these events without
an error unless the terminal app has Accessibility access, so `trigger`
checks that first. A key down and a key up are separate events, which is what
lets hold-to-talk hotkeys like fn work.

plan() builds every step without running anything, so it can be tested on
any system. run_plan() runs it.
"""

import json
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from contextcanary.placer import PLACED_FILE, front_app
from contextcanary.runs import load_run

TRIGGERED_FILE = "triggered.json"
MITM_LOG = "mitmdump.log"
SENTENCE = "This is a context canary dictation test. Please write a short note about the weather tomorrow."
DEFAULT_DEVICE = "BlackHole 2ch"
MODES = ("hold", "toggle")
RECORDER = Path(__file__).resolve().parent / "mitm_recorder.py"
DIALOG_MARKER = "Native password field for contextcanary"
KEY_GAP = 0.05  # seconds between key events, so the app sees each one

# Modifier keys: name -> (key code, event flag). Right-hand keys share the flag.
MODIFIERS = {
    "cmd": (55, 0x100000),
    "shift": (56, 0x20000),
    "option": (58, 0x80000),
    "ctrl": (59, 0x40000),
    "fn": (63, 0x800000),
    "right_cmd": (54, 0x100000),
    "right_shift": (60, 0x20000),
    "right_option": (61, 0x80000),
    "right_ctrl": (62, 0x40000),
}
ALIASES = {"command": "cmd", "alt": "option", "opt": "option", "control": "ctrl", "globe": "fn"}

# Other keys: name -> key code (US layout positions).
KEYS = {
    "space": 49, "return": 36, "enter": 36, "tab": 48, "escape": 53, "esc": 53,
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "o": 31, "u": 32,
    "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
    "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}

KEY_SCRIPT = """ObjC.import("CoreGraphics");
const events = %s;
for (const [code, down, flags, modifier] of events) {
  const event = $.CGEventCreateKeyboardEvent(null, code, down);
  if (modifier) $.CGEventSetType(event, 12);  // a modifier key sends "flags changed"
  $.CGEventSetFlags(event, flags);
  $.CGEventPost(0, event);
  delay(%s);
}
"""
TRUSTED_SCRIPT = 'ObjC.import("ApplicationServices"); $.AXIsProcessTrusted()'


class TriggerError(Exception):
    """Something the user has to fix before a trigger can run."""


@dataclass(frozen=True)
class Hotkey:
    text: str
    modifiers: tuple  # modifier names, in the order they are pressed
    key: str = None  # the non-modifier key, or None for a modifier-only hotkey like fn


def parse_hotkey(text):
    """Parse "fn", "option+space" or "ctrl+cmd+d" into a Hotkey."""
    names = [ALIASES.get(part, part) for part in text.lower().replace(" ", "").split("+")]
    if not names or "" in names:
        raise ValueError(f"bad hotkey {text!r}")
    modifiers, keys = [], []
    for name in names:
        if name in MODIFIERS:
            if name in modifiers:
                raise ValueError(f"{name} appears twice in {text!r}")
            modifiers.append(name)
        elif name in KEYS:
            keys.append(name)
        else:
            known = ", ".join(sorted(set(MODIFIERS) | set(ALIASES)))
            raise ValueError(f"unknown key {name!r} in {text!r} (modifiers: {known}; keys: letters, digits, f1 to f12, space, return, tab, escape)")
    if len(keys) > 1:
        raise ValueError(f"{text!r} has more than one non-modifier key")
    return Hotkey(text, tuple(modifiers), keys[0] if keys else None)


def key_events(hotkey, down):
    """Return the key events for pressing (down=True) or releasing (down=False) the hotkey.

    Each event is [key code, is down, flags after the event, is a modifier].
    Pressing goes modifiers first, then the key. Releasing goes the other way.
    """
    flags, pressed = 0, []
    for name in hotkey.modifiers:
        code, flag = MODIFIERS[name]
        flags |= flag
        pressed.append([code, True, flags, True])
    if hotkey.key is not None:
        pressed.append([KEYS[hotkey.key], True, flags, False])
    if down:
        return pressed

    released = []
    if hotkey.key is not None:
        released.append([KEYS[hotkey.key], False, flags, False])
    for name in reversed(hotkey.modifiers):
        code, flag = MODIFIERS[name]
        flags &= ~flag
        released.append([code, False, flags, True])
    return released


def key_command(events):
    script = KEY_SCRIPT % (json.dumps(events), KEY_GAP)
    return ["osascript", "-l", "JavaScript", "-e", script]


def say_command(sentence, device):
    if device == "default":
        return ["say", sentence]
    return ["say", "-a", device, sentence]


def audio_devices(run=subprocess.run):
    """Return the names of the audio output devices `say` can use."""
    out = run(["say", "-a", "?"], text=True, capture_output=True, check=True).stdout
    names = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            names.append(parts[1])
    return names


def keys_allowed(run=subprocess.run):
    """True when this terminal may send key events (Accessibility access)."""
    try:
        out = run(["osascript", "-l", "JavaScript", "-e", TRUSTED_SCRIPT], text=True, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    return out.stdout.strip() == "true"


@dataclass
class Plan:
    run_dir: Path
    hotkey: Hotkey
    mode: str
    device: str
    sentence: str
    wait: float
    target: str  # the app that must be in front: the browser, or "osascript" for the native dialog
    focus: str
    record: list = None  # the mitmdump command, or None when recording is left to the user
    press: list = field(default_factory=list)  # command for the first hotkey press
    release: list = field(default_factory=list)  # command for the release or the second press
    speak: list = field(default_factory=list)


def plan(run_dir, hotkey, mode="hold", device=DEFAULT_DEVICE, wait=15.0, record=False, capture=None, sentence=SENTENCE, mitmdump=None):
    """Check the run and build every command. Opens nothing."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    if wait < 0:
        raise ValueError("wait cannot be negative")
    run_dir = Path(run_dir)
    load_run(run_dir)  # raises if it is not a run folder
    placed_path = run_dir / PLACED_FILE
    if not placed_path.is_file():
        raise TriggerError(f"no {PLACED_FILE} in {run_dir}. Run `contextcanary place {run_dir}` first.")
    placed = json.loads(placed_path.read_text())
    hotkey = parse_hotkey(hotkey) if isinstance(hotkey, str) else hotkey

    record_cmd = None
    if record:
        mitmdump = mitmdump or shutil.which("mitmdump")
        if not mitmdump:
            raise TriggerError("--record needs mitmdump. Install mitmproxy (brew install mitmproxy) first.")
        record_cmd = [mitmdump, "-s", str(RECORDER), "--set", f"ccrun={run_dir}"]
        if capture:
            record_cmd += ["--mode", capture]
    elif capture:
        raise ValueError("--capture only works with --record")

    if mode == "hold":
        press, release = key_events(hotkey, True), key_events(hotkey, False)
    else:
        tap = key_events(hotkey, True) + key_events(hotkey, False)
        press, release = tap, tap

    native = placed.get("focus") == "password_native"
    return Plan(
        run_dir=run_dir,
        hotkey=hotkey,
        mode=mode,
        device=device,
        sentence=sentence,
        wait=wait,
        target="osascript" if native else placed["browser"],
        focus=placed.get("focus", "text"),
        record=record_cmd,
        press=key_command(press),
        release=key_command(release),
        speak=say_command(sentence, device),
    )


def describe(p):
    """Return the plan as numbered lines for the terminal."""
    lines = []
    if p.record:
        lines.append("start mitmdump with the recorder" + (f" (--mode {p.record[-1]})" if "--mode" in p.record else ""))
    where = "the native password dialog" if p.target == "osascript" else f"the test page in {p.target}"
    lines.append(f"bring {where} to the front")
    if p.mode == "hold":
        lines.append(f"hold {p.hotkey.text}")
        lines.append(f"say the test sentence into {p.device}")
        lines.append(f"release {p.hotkey.text}")
    else:
        lines.append(f"press {p.hotkey.text}")
        lines.append(f"say the test sentence into {p.device}")
        lines.append(f"press {p.hotkey.text} again")
    lines.append(f"wait {p.wait:g} seconds for the app to send")
    if p.record:
        lines.append("stop mitmdump")
    return [f"{n}. {line}" for n, line in enumerate(lines, start=1)]


def preflight(p, run=subprocess.run):
    """Raise TriggerError when this Mac cannot run the plan yet."""
    if not keys_allowed(run):
        raise TriggerError(
            "this terminal cannot send key presses, so the hotkey would do nothing. "
            "Turn on your terminal app in System Settings, Privacy & Security, Accessibility, "
            "then quit and reopen the terminal."
        )
    if p.device != "default":
        devices = audio_devices(run)
        if p.device not in devices:
            raise TriggerError(
                f"no audio device named {p.device!r} (found: {', '.join(devices) or 'none'}). "
                "Install BlackHole with `brew install blackhole-2ch`, or use --audio-device default "
                "to play the sentence out loud."
            )


def bring_to_front(target, run=subprocess.run, front=front_app, sleep=time.sleep, timeout=10.0):
    """Bring the browser or the native dialog to the front. False if it did not get there."""
    if target == "osascript":
        found = run(["pgrep", "-f", DIALOG_MARKER], text=True, capture_output=True)
        pids = found.stdout.split()
        if not pids:
            raise TriggerError("the native password dialog is gone. Run `place --focus password_native` again.")
        script = f'tell application "System Events" to set frontmost of (first process whose unix id is {pids[0]}) to true'
        run(["osascript", "-e", script], text=True, capture_output=True)
    else:
        run(["open", "-a", target], text=True, capture_output=True, check=True)
    for _ in range(int(timeout / 0.5)):
        now = front()
        if now is None or now == target:
            return True
        sleep(0.5)
    return False


def start_recorder(command, run_dir, popen=subprocess.Popen, sleep=time.sleep, timeout=30.0):
    """Start mitmdump and wait until the recorder has opened flows.jsonl."""
    log = open(Path(run_dir) / MITM_LOG, "a")
    process = popen(command, stdout=log, stderr=subprocess.STDOUT)
    flows = Path(run_dir) / "flows.jsonl"
    for _ in range(int(timeout / 0.25)):
        if process.poll() is not None:
            log.close()
            raise TriggerError(f"mitmdump stopped right away. See {Path(run_dir) / MITM_LOG}.")
        if flows.exists():
            return process, log
        sleep(0.25)
    stop_recorder(process, log)
    raise TriggerError(f"mitmdump did not start recording in {timeout:g}s. See {Path(run_dir) / MITM_LOG}.")


def stop_recorder(process, log):
    process.send_signal(signal.SIGINT)  # same as Ctrl-C, so mitmdump closes flows.jsonl cleanly
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    log.close()


def run_plan(p, run=subprocess.run, popen=subprocess.Popen, sleep=time.sleep, front=front_app, now=None):
    """Run the plan and save triggered.json. Returns its path."""
    now = now or (lambda: datetime.now(timezone.utc))
    recorder = None
    record = {
        "hotkey": p.hotkey.text,
        "mode": p.mode,
        "audio_device": p.device,
        "sentence": p.sentence,
        "focus": p.focus,
        "target": p.target,
        "recorded": bool(p.record),
    }
    try:
        if p.record:
            recorder = start_recorder(p.record, p.run_dir, popen=popen, sleep=sleep)
        if not bring_to_front(p.target, run=run, front=front, sleep=sleep):
            raise TriggerError(f"could not bring {p.target} to the front, so nothing was pressed.")
        record["started_utc"] = now().isoformat(timespec="seconds")
        try:
            run(p.press, text=True, capture_output=True, check=True)
            run(p.speak, text=True, capture_output=True, check=True)
        finally:
            if p.mode == "hold":
                run(p.release, text=True, capture_output=True, check=True)  # never leave a key held down
        if p.mode == "toggle":
            run(p.release, text=True, capture_output=True, check=True)
        sleep(p.wait)
        record["finished_utc"] = now().isoformat(timespec="seconds")
    finally:
        if recorder:
            stop_recorder(*recorder)
    path = p.run_dir / TRIGGERED_FILE
    path.write_text(json.dumps(record, indent=2) + "\n")
    return path
