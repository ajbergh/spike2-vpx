"""Sort a native engine log's noise from what needs attention."""

from collections import Counter
import re

# Lines the emulator prints during normal bring-up; counted, never reported as faults.
EXPECTED = (
    ("node-board probing", re.compile(r"ExchangeData: read failed|\[nbsilent\]")),
    ("GStreamer plugin scan", re.compile(r"GStreamer-WARNING|GLib-GObject-WARNING|GLib-CRITICAL|GStreamer-CRITICAL")),
)
VPU_FIRMWARE = re.compile(r"Error in opening firmware binary file|VPU_FW_PATH")
SWAP = re.compile(r"\[eglshim\] \d+ frames in \d+ ms = ([\d.]+) fps")
GAP = re.compile(r"worst gap (\d+) ?ms")
LOW_FPS = 24.0
LONG_GAP_MS = 100


def dof_hints(text):
    """Setup hints from a controller log; desktop play is not blocked by them."""
    hints = []
    if "No Cabinet.xml detected" in text:
        hints.append("DOF: no Cabinet.xml was found, so strips stay off. Desktop play works; "
                     "on a cabinet, connect DOF or browse to Cabinet.xml in the DOF page.")
    return hints


def summarize(text):
    """Return short human-readable findings for a native engine log."""
    counts = Counter()
    fps = []
    long_gaps = 0
    vpu = False
    for line in text.splitlines():
        # Probe noise can be interleaved ahead of a stats line, so read stats first.
        if match := SWAP.search(line):
            fps.append(float(match[1]))
        elif "[vid]" in line and (gap := GAP.search(line)) and int(gap[1]) >= LONG_GAP_MS:
            long_gaps += 1
        if VPU_FIRMWARE.search(line):
            vpu = True
            continue
        for name, pattern in EXPECTED:
            if pattern.search(line):
                counts[name] += 1
                break
    findings = []
    if counts["node-board probing"]:
        findings.append(f"Expected: {counts['node-board probing']} node-board probe line(s) during startup.")
    if counts["GStreamer plugin scan"]:
        findings.append(f"Expected: {counts['GStreamer plugin scan']} GStreamer plugin-scan warning(s).")
    if vpu:
        findings.append("Notice: the guest VPU firmware file was not found. Video still plays through the "
                        "host decoder; report it only if the LCD video is missing.")
    steady = [value for value in fps if value >= 10]  # Startup frames count slowly.
    if steady and min(steady) < LOW_FPS:
        findings.append(f"Attention: LCD frame rate dropped to {min(steady):.1f} fps. "
                        "Close other GPU-heavy programs or try the DirectX 9 player.")
    if long_gaps:
        findings.append(f"Attention: {long_gaps} video interval(s) had a gap of {LONG_GAP_MS} ms or more.")
    return findings
