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
DISPLAY_FPS = re.compile(r"\[display\] ([\d.]+) fps \(\d+ frames\)")
GAP = re.compile(r"worst gap (\d+) ?ms")
VIDEO_HW_FAIL = re.compile(r"\[video\] ch\d+ GPU decoding failed \(([^)]+)\)")
VIDEO_SW_FALLBACK = re.compile(r"\[video\] decoder: software \(([^)]+)\)")
LOW_FPS = 24.0
LONG_GAP_MS = 100


def dof_hints(text):
    """Setup hints from a controller log; desktop play is not blocked by them."""
    hints = []
    if "No Cabinet.xml detected" in text:
        hints.append("DOF: no Cabinet.xml was found, so strips stay off. Desktop play works; "
                     "on a cabinet, connect DOF or browse to Cabinet.xml in the DOF page.")
    return hints


def summarize(text, *, vr=False):
    """Return short human-readable findings for a native engine log."""
    counts = Counter()
    fps = []
    long_gaps = 0
    vpu = False
    video_hw_fails = 0
    video_sw_reason = ""
    for line in text.splitlines():
        # Probe noise can be interleaved ahead of a stats line, so read stats first.
        if match := SWAP.search(line) or DISPLAY_FPS.search(line):
            fps.append(float(match[1]))
        elif "[vid]" in line and (gap := GAP.search(line)) and int(gap[1]) >= LONG_GAP_MS:
            long_gaps += 1
        elif VIDEO_HW_FAIL.search(line):
            video_hw_fails += 1
        elif match := VIDEO_SW_FALLBACK.search(line):
            video_sw_reason = match[1]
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
    if video_sw_reason and video_sw_reason != "UNSPIKE_VIDEO_HW=0":
        findings.append(f"Notice: video decoding used software ({video_sw_reason}).")
    if video_hw_fails:
        findings.append(f"Attention: GPU video decoding failed {video_hw_fails} time(s) and fell back to "
                        "software. If video stutters, turn off Hardware video decoding in Settings.")
    steady = [value for value in fps if value >= 10]  # Startup frames count slowly.
    if steady and min(steady) < LOW_FPS:
        advice = ("Close other GPU-heavy programs." if vr
                  else "Close other GPU-heavy programs or try the DirectX 9 player.")
        findings.append(f"Attention: LCD frame rate dropped to {min(steady):.1f} fps. {advice}")
    if long_gaps:
        findings.append(f"Attention: {long_gaps} video interval(s) had a gap of {LONG_GAP_MS} ms or more.")
    return findings
