"""Move a table prepared for the legacy PAD.Controller to this app's own.

Tables prepared before the app had its own controller name create
PAD.Controller, which Windows gives to whichever app registered it last (see
controller_id.py). Play moves such a table to this app's controller where it
is, once, so it never has to be prepared again from its download:

- a scripted table (vpxshadow) creates the controller in its own script, which
  is rewritten and the table re-signed;
- a ROM table loads PADSPIKE2.vbs from its folder, which is replaced with this
  app's copy (preparing a table already does that).
"""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil

import controller_id

try:
    from pywintypes import com_error
except ImportError:
    com_error = OSError

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = "PADSPIKE2.vbs"
BATCH_RETRY = "controller: batched script upgrade deferred for"

#: The legacy name where a script creates the controller or names it in the
#: message shown when that fails. Other mentions (comments) are left as they are.
_LEGACY = re.compile(r'(CreateObject\(\s*"|Can\'t load )%s\b' % re.escape(controller_id.LEGACY_PROGID),
                     re.I)


def moved(script):
    """Apply compatibility fixes to the prepared table script."""
    script = _LEGACY.sub(lambda m: m.group(1) + controller_id.PROGID, script)
    return beatles_player_script(metallica_lamp_script(shadow_dof_script(script)))


def legacy(script):
    return bool(_LEGACY.search(script))


def beatles_player_script(script):
    """Pass the playfield handle before VPX 10.8 makes that window visible."""
    if "'==== PAD: the Spike 2 emulator drives this table (patch_beatles.py)" not in script:
        return script

    init = re.search(r"(?ims)^[ \t]*(?:(?:Public|Private)[ \t]+)?Sub[ \t]+Table1_Init\b[^\r\n]*\r?\n"
                     r"(.*?)^[ \t]*End[ \t]+Sub\b", script)
    if not init:
        return script

    body = []
    receivers = []
    for line in init[1].splitlines(keepends=True):
        statement = line.split("'", 1)[0].strip()
        if with_block := re.fullmatch(r"With[ \t]+(.+)", statement, re.I):
            receivers.append(with_block[1].casefold())
        elif receivers and re.fullmatch(r"End[ \t]+With", statement, re.I):
            receivers.pop()
        else:
            receiver = r"(?:Controller)?" if receivers and receivers[-1] == "controller" else "Controller"
            line = re.sub(rf"(?i)^([ \t]*{receiver}\.Run)(?=[ \t]*(?:[':]|\r?$))",
                          r"\1 GetPlayerHWnd", line)
        body.append(line)
    return script[:init.start(1)] + "".join(body) + script[init.end(1):]


def metallica_lamp_script(script):
    """Remove cabinet-only lamps that an older Metallica patch emitted as VPX objects."""
    marker = "'---- PAD: the machine's lamps (metallica_spike.vpxmap.json `lamps`): number"
    _, found, generated = script.partition(marker)
    if not found:
        return script
    block = re.search(r"(?ms)^Sub PadLampsInit\r?\n(.*?)^End Sub\r?$", generated)
    if block is None:
        return script
    obsolete = {f'\tPadLamps.Add "{1946 + offset}", Array(l{901 + offset})' for offset in range(9)}
    lamps = "".join(line for line in block[1].splitlines(keepends=True) if line.rstrip("\r\n") not in obsolete)
    start = len(script) - len(generated)
    return script[:start + block.start(1)] + lamps + generated[block.end(1):]


def shadow_dof_script(script):
    """Enable the shared DOF host for existing and newly prepared shadow scripts."""
    if "Sub PadSendShadowDOF(" not in script or "PadShadowNativeDOF" in script:
        return script
    old = "PadManagedB2SDOF = CBool(Controller.PadManagedB2SDOF)"
    newline = "\r\n" if "\r\n" in script else "\n"
    route = '\tPadB2SText = re.Replace(t, "PadSendShadowDOF ")'
    script = script.replace(route, newline.join((
        '\tt = re.Replace(t, "PadSendShadowDOF ")',
        '\tre.Pattern = ' r'"(\bSub[ \t]+DOF[ \t]*\([ \t]*DOFevent[ \t]*,[ \t]*State'
        r'[ \t]*\)[ \t]*\r?\n[ \t]*If[ \t]+)B2SOn([ \t]+Then\b)"',
        '\tPadB2SText = re.Replace(t, "$1(B2SOn Or PadShadowDOFOn)$2")',
    )), 1)
    old_init = ('PadShadowDOFOn = CBool(Controller.PadShadowDOFInit('
                'padNativeRun, (VersionMajor = 10 And VersionMinor = 8)))')
    init = (newline + '\t').join((
        'Dim padShadowRom : padShadowRom = Eval("cGameName")',
        'PadShadowDOFOn = CBool(Controller.PadShadowDOFInit(padNativeRun, '
        '(VersionMajor = 10 And VersionMinor = 8), padShadowRom))',
    ))
    if "Controller.PadShadowDOFInit" in script:
        return script.replace(old_init, init, 1)
    setup = (newline + "\t").join((
        'Dim padNativeRun : padNativeRun = CreateObject("WScript.Shell").ExpandEnvironmentStrings("%PAD_NATIVE_SESSION%")',
        'If padNativeRun = "%PAD_NATIVE_SESSION%" Then padNativeRun = ""',
        init,
        'Err.Clear',
        old,
    ))
    if old not in script:
        return script
    return script.replace(old, setup, 1).replace(
        "Dim PadB2S, PadManagedB2SDOF, PadB2SAttached",
        "Dim PadB2S, PadManagedB2SDOF, PadB2SAttached, PadShadowDOFOn",
        1,
    ).replace(
        "If PadB2SAttached Then Controller.PadB2SDOF eventNumber, level",
        "If PadB2SAttached Or PadShadowDOFOn Then Controller.PadB2SDOF eventNumber, level",
    ).replace(
        "\tController.PadB2SFinish", "\tController.PadDOFFinish" + newline + "\tController.PadB2SFinish", 1,
    )


_FRAME_SCRIPT = """
' SPIKE 2 VPX batched state
Dim PadBatchApi, PadFrameMechs, PadFrameAt
Sub PadInitFrame(lights, callbacks)
	PadBatchApi = False
	On Error Resume Next
	Err.Clear
	PadBatchApi = (Controller.PadBatchVersion >= 1)
	If PadBatchApi Then
		Controller.PadFrameLamps lights.Keys, callbacks.Keys
		Set PadFrameMechs = CreateObject("Scripting.Dictionary")
	End If
	If Err.Number <> 0 Then PadBatchApi = False
	Err.Clear
	On Error Goto 0
End Sub
Function PadReadLampFrame()
	Dim frame, i, k
	If Not PadBatchApi Then
		PadReadLampFrame = Controller.ChangedLamps
		Exit Function
	End If
	frame = Controller.PadLampFrame
	PadFrameAt = GameTime
	If IsArray(frame) Then
		For i = 0 To UBound(frame)
			k = CStr(frame(i, 0))
			If Left(k, 5) = "mech:" Then PadFrameMechs(k) = frame(i, 1)
		Next
	End If
	PadReadLampFrame = frame
End Function
Function PadReadMech(n, maxAge)
	If PadBatchApi And (GameTime - PadFrameAt < maxAge) Then
		If PadFrameMechs.Exists("mech:" & n) Then
			PadReadMech = PadFrameMechs("mech:" & n)
			Exit Function
		End If
	End If
	PadReadMech = Controller.GetMech(n)
End Function
"""


_METALLICA_SYNC = re.compile(
    r"(?m)^Sub PadSync\n\tDim i\n"
    r"\tController\.Switch\(1070\) = 1 : Controller\.Switch\(1071\) = 1 : Controller\.Switch\(1076\) = 0\n"
    r"\tController\.Switch\(1075\) = \(sw21\.BallCntOver > 0\)\n"
    r"\tController\.Switch\(1074\) = \(sw20\.BallCntOver > 0\)\n"
    r"\tController\.Switch\(1073\) = \(sw19\.BallCntOver > 0\)\n"
    r"\tController\.Switch\(1072\) = \(sw18\.BallCntOver > 0\)\n"
    r"\tFor i = 0 To UBound\(DTArray\)\n"
    r"\t\tController\.Switch\(DTArray\(i\)\.sw\) = DTArray\(i\)\.isDropped[ \t]*(?:'[^\n]*)?\n"
    r"\tNext\n"
    r"\tController\.Switch\(1093\) = \(CrossPos >= CrossMax\)\n"
    r"\tController\.Switch\(1092\) = \(CrossPos <= CrossMin\)\nEnd Sub$")

_METALLICA_BATCH = """Sub PadSync
	Dim edges, i, at
	edges = Array(1070, 1, 1071, 1, 1076, 0, _
		1075, sw21.BallCntOver > 0, 1074, sw20.BallCntOver > 0, _
		1073, sw19.BallCntOver > 0, 1072, sw18.BallCntOver > 0)
	at = UBound(edges) + 1
	ReDim Preserve edges(at + 2 * (UBound(DTArray) + 1) + 3)
	For i = 0 To UBound(DTArray)
		edges(at) = DTArray(i).sw
		edges(at + 1) = DTArray(i).isDropped
		at = at + 2
	Next
	edges(at) = 1093 : edges(at + 1) = (CrossPos >= CrossMax)
	edges(at + 2) = 1092 : edges(at + 3) = (CrossPos <= CrossMin)
	If PadBatchApi Then
		Controller.PadSwitchBatch edges
	Else
		For i = 0 To UBound(edges) Step 2
			Controller.Switch(edges(i)) = edges(i + 1)
		Next
	End If
End Sub"""


def batch_table_script(script):
    """Upgrade the generated lamp loop and its known mechanism polling sites."""
    marker = "' SPIKE 2 VPX batched state"
    if marker in script or "\tchg = Controller.ChangedLamps" not in script:
        return script
    newline = "\r\n" if "\r\n" in script else "\n"
    # Work on the generated routines only. Custom scripts may use the same
    # controller while consuming ChangedLamps in a different way.
    def add_frame(match):
        init = match[0]
        if '\tSet PadCalls = CreateObject("Scripting.Dictionary")' in init:
            return init + "\tPadInitFrame PadLamps, PadCalls\n"
        if 'Dim PadFlash : Set PadFlash = CreateObject("Scripting.Dictionary")' in text:
            return init + "\tPadInitFrame PadLamps, PadFlash\n"
        return init

    text = script.replace("\r\n", "\n")
    text = re.sub(r"(?m)^Sub PadLampsInit\n(?:(?!^End Sub$).*\n)*?(?=^End Sub\nSub PadUpdateLamps$)",
                  add_frame, text, count=1)
    if "PadInitFrame PadLamps," not in text:
        return script
    text = re.sub(r"(?m)(^Sub PadUpdateLamps\n\tDim [^\n]+\n)\tchg = Controller\.ChangedLamps$",
                  r"\1\tchg = PadReadLampFrame()", text, count=1)
    if "\tchg = PadReadLampFrame()" not in text:
        return script
    text = _METALLICA_SYNC.sub(_METALLICA_BATCH, text, count=1)
    text = re.sub(r"(?m)^(Sub PadMagnetTimer_Timer\(\)\n\tIf Not IsObject\(HMag\) Then Exit Sub\n"
                  r"\tDim mode, grabbing, grabbed, ball, dx, dy\n\tmode = )Controller\.GetMech\((\d+)\)$",
                  r"\1PadReadMech(\2, 1)", text, count=1)
    text = text.replace("Sub PadDrumClockTimer_Timer\n\tDim m, h, f\n\tm = -CLng(Controller.GetMech(0))",
                        "Sub PadDrumClockTimer_Timer\n\tDim m, h, f\n\tm = -CLng(PadReadMech(0, 100))", 1)
    if "\tIf PadSw(1077) Then want = kTT_TV" in text and "\t\tIf PadSw(1087 - i) Then" in text:
        text = text.replace("\tIf PadSw(1077) Then", "\tPadReadBatmanSwitches\n\tIf PadSw(1077) Then", 1)
        text = text.replace("\tPadSw = CBool(Controller.Switch(n + 0))", """	If IsArray(PadBatmanSwitches) Then
		If (n >= 1077 And n <= 1079) Or (n >= 1082 And n <= 1087) Then
			PadSw = CBool(PadBatmanSwitches(n - 1077))
			Exit Function
		End If
	End If
	PadSw = CBool(Controller.Switch(n + 0))""", 1)
        text += """
Dim PadBatmanSwitches
Sub PadReadBatmanSwitches
	PadBatmanSwitches = Empty
	If PadBatchApi Then PadBatmanSwitches = Controller.PadGetSwitches(Array(1077, 1078, 1079, _
		0, 0, 1082, 1083, 1084, 1085, 1086, 1087))
End Sub
"""
    return (text + "\n" + _FRAME_SCRIPT).replace("\n", newline)


def _rejected_batch(path, updated, cache_dir):
    """Remember verified rejections for an unchanged table and patcher."""
    if cache_dir is None:
        return None, None
    source = Path(path).resolve()
    info = source.stat()
    signature = sha256(repr((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                            info.st_ctime_ns, updated)).encode("utf-8"))
    signature.update(Path(__file__).with_name("vpxfile.py").read_bytes())
    signature.update(Path(__file__).with_name("vpxole.py").read_bytes())
    key = sha256(os.fsencode(source)).hexdigest()
    return Path(cache_dir) / "script-upgrades" / key, signature.hexdigest()


def controller_in_place(path, script, *, cache_dir=None):
    """Move the table at *path*, whose embedded script is *script*, and its
    helper to this app's controller. Returns report lines, [] when there was
    nothing to do. Raises OSError when the table or its folder cannot be
    written."""
    rep = []
    if moved(script) != script or batch_table_script(script) != script:
        import vpxfile

        # The script as vpxfile reads and writes it, so nothing else in it changes.
        table = vpxfile.VpxTable(path)
        try:
            exact = table.script()
        finally:
            table.ole.close()
        renamed = moved(exact)
        updated = batch_table_script(renamed)
        batch_applied = False
        if updated != renamed:
            rejection, signature = None, None
            previous = None
            try:
                rejection, signature = _rejected_batch(path, updated, cache_dir)
                if rejection is not None:
                    previous = rejection.read_bytes()
            except OSError:
                pass
            label = os.path.basename(path)
            try:
                if signature is not None and previous == signature.encode("ascii"):
                    rep.append(f"controller: {label} uses scalar calls after an earlier verification failure")
                elif vpxfile.patch_in_place(path, script=updated):
                    batch_applied = True
                    rep.append("controller: batched lamp, switch and mechanism calls")
                else:
                    rep.append(f"controller: batched script for {label} did not verify; using scalar calls")
                    if rejection is not None:
                        try:
                            rejection.parent.mkdir(parents=True, exist_ok=True)
                            rejection.write_text(signature, encoding="ascii")
                        except OSError:
                            pass
            except (OSError, ValueError, com_error) as exc:
                rep.append(f"{BATCH_RETRY} {label}; using scalar calls ({exc})")
        if renamed != exact:
            if not batch_applied and not vpxfile.patch_in_place(path, script=renamed):
                raise OSError("The updated script did not verify for %s. "
                              "Choose the original VPX file to prepare a new copy." % os.path.basename(path))
            if legacy(exact):
                rep.append("controller: %s now creates %s" % (os.path.basename(path), controller_id.PROGID))
            else:
                rep.append("controller: updated the prepared script in %s" % os.path.basename(path))
    return rep + companion_in_place(path, script)


def companion_in_place(path, script):
    """Update the companion independently of the embedded VPX script."""
    rep = []
    helper = os.path.join(os.path.dirname(path), HELPER)
    if HELPER.lower() in script.lower() and os.path.isfile(helper):
        with open(helper, "rb") as f:
            existing = f.read()
        with open(os.path.join(HERE, HELPER), "rb") as f:
            current = f.read()
        if existing != current:
            shutil.copyfile(os.path.join(HERE, HELPER), helper)
            rep.append("controller: %s beside it replaced with this app's copy" % HELPER)
    return rep
