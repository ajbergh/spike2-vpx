' A -2 timer runs on each VPX pass. Defer normal controller work until
' the third pass, away from the start of the frame. Keep core.vbs in
' charge of dispatching lamps, solenoids and DOF.
Const PadVrIdlePass = 3, PadVrMaxGapMs = 16, PadVrFlipWaitMs = 40
Dim PadVrStarted, PadVrFrame, PadVrPass, PadVrAsked, PadVrLast
Dim PadVrHeld(1), PadVrUntil(1)

Sub PadInitVrPolling
    If VersionMajor <> 10 Or VersionMinor <> 9 Then Exit Sub
    If RenderingMode = 2 And PadBatchApi Then PadVrPoll.Enabled = True
End Sub

Sub PadVrButton(ByVal side, ByVal down)
    If Not PadVrPoll.Enabled Then Exit Sub
    PadVrHeld(side) = down
    PadVrUntil(side) = GameTime + PadVrFlipWaitMs
End Sub

Sub PadVrCoil(ByVal side, ByVal down)
    If CBool(down) = CBool(PadVrHeld(side)) Then PadVrUntil(side) = 0
End Sub

Sub PadVrPoll_Timer
    Dim frame, ms, due
    frame = FrameIndex
    ms = GameTime
    If Not PadVrStarted Then
        ' core.vbs can enable its timer after Table1_Init. Take over
        ' only once VPX has actually called the replacement timer.
        PinMAMETimer.Enabled = False
        PadVrStarted = True
        PadVrFrame = frame
        PadVrLast = ms
    End If
    due = False
    If frame <> PadVrFrame Then
        ' With fewer than three passes per frame, poll on the first
        ' pass of the next frame. Never dispatch twice on one pass.
        due = (PadVrPass < PadVrIdlePass)
        PadVrFrame = frame
        PadVrPass = 0
        PadVrAsked = False
    End If
    If PadVrPass < PadVrIdlePass Then PadVrPass = PadVrPass + 1
    If Not PadVrAsked And PadVrPass = PadVrIdlePass Then due = True
    If ms < PadVrUntil(0) Or ms < PadVrUntil(1) Then due = True
    If ms - PadVrLast >= PadVrMaxGapMs Then due = True
    If due Then
        PadVrAsked = True
        PadVrLast = ms
        PinMAMETimer_Timer
    End If
End Sub
