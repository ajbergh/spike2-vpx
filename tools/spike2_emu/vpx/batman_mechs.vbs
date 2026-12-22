'---- PAD: Batman 66's mechs follow the machine
Dim PadNoteLast, PadGateA, PadGateB, PadTTWant, PadCraneWant, PadDiscLast
PadGateA = False : PadGateB = False : PadTTWant = 0 : PadCraneWant = -1 : PadDiscLast = 0
Sub PadAutoPlunge(e)
	If CBool(e) Then
		plungerIM.AutoFire
	End If
End Sub
Sub PadMagnet(e)
	mMagnaSave.MagnetOn = CBool(e)
End Sub
Sub PadControlGate(e)
	PadGateB = CBool(e)
	PadApplyGate
End Sub
Sub PadDiverterPower(e)
	PadGateA = CBool(e)
	PadApplyGate
End Sub
Sub PadApplyGate   ' held where the machine has them
	' PAD-1120: DIVERTER POWER is the turntable diverter, the tribute's OpenPFAGate (WallDoor1 open sends the orbit ball to the lock behind the turntable)
	' the lane behind the turntable leads somewhere at two faces only: the lock at the TV, and on through the Batcave (the tribute drops its lane wall there;
	' the game holds 7 with the lock release there for many seconds). At the Phone, or turning, an open door drops the ball behind the turntable for good
	Dim o
	o = PadGateA
	If o Then o = (CurMechPos = kTT_TV Or CurMechPos = kTT_Batcave) And Not tmrTurntable.Enabled And Not UpdatePFA.Enabled
	If WallDoor1.Collidable <> o Then
		WallDoor1.Collidable = o
		WallDoor1.Visible = o
		WallDoor2.Collidable = Not o
		WallDoor2.Visible = Not o
	End If
	' CONTROL GATE is the LEFT control gate at the top of the orbit, the tribute's Gate002 (open lets a right loop ball on round to the left loop)
	If Gate002.Open <> PadGateB Then Gate002.Open = PadGateB
End Sub
Function PadSw(n)   ' the machine's switch plane; False when the controller cannot say
	PadSw = False
	On Error Resume Next
	PadSw = CBool(Controller.Switch(n + 0))
End Function
Sub PadNote(what)   ' PAD-1251: a call of the tribute's that failed under On Error Resume Next, into the controller log once per error
	If Err.Number = 0 Then Exit Sub
	Dim d : d = what & ": VBScript error " & Err.Number & " (" & Err.Description & ")"
	Err.Clear
	If d = PadNoteLast Then Exit Sub
	PadNoteLast = d
	Controller.PadNote = d
	Err.Clear
End Sub
Sub PadMechTimer_Timer
	On Error Resume Next
	Dim want, i
	' the lock lane's triggers stay armed (the shadow game only arms them in its own lock mode)
	trgBallLock1.Enabled = True
	trgBallLock2.Enabled = True
	trgBallLock3.Enabled = True
	PadNote "lock lane triggers"
	If PadRiders > 0 And UpdatePFA.Enabled Then
		If RotatingPFAGuard.IsDropped Then
			If Not PadGuardClear() Then RotatingPFAGuard.IsDropped = False
		End If
	End If
	PadCheckExit
	PadLockPostUp
	PadNote "lock exit"
	PadApplyGate
	PadNote "PadApplyGate"
	' the turntable: position #1 home, #2, #3 away -> the tribute's TV, Phone, Batcave faces
	want = 0
	If PadSw(1077) Then want = kTT_TV
	If PadSw(1078) Then want = kTT_Phone
	If PadSw(1079) Then want = kTT_Batcave
	If want <> 0 And want <> PadTTWant Then
		PadTTWant = want
		TurnTable_Goto want
		PadNote "TurnTable_Goto " & want
	End If
	' PAD-971: the tribute's own rules turn it too (ball search, its lock modes); the machine's place wins
	If PadTTWant <> 0 Then
		If tmrTurntable.Enabled Then
			If tmrTurntable.UserValue <> PadTTWant Then tmrTurntable.UserValue = PadTTWant   ' its turn steps to UserValue
		ElseIf CurMechPos <> PadTTWant Then
			TurnTable_Goto PadTTWant
		End If
		PadNote "turntable to " & PadTTWant
	End If
	' the crane: position #1 home (switch 87) .. #6 away (82) -> CraneGoto 0..5
	For i = 0 To 5
		If PadSw(1087 - i) Then
			If i <> PadCraneWant Then
				PadCraneWant = i
				CraneGoto i
				PadNote "CraneGoto " & i
			End If
		End If
	Next
	' PAD-971: the tribute's own rules swing it too (a player's saved state, its ball search); the machine's place wins
	If PadCraneWant >= 0 Then
		If CranePosIdx <> PadCraneWant Then CraneGoto PadCraneWant
		PadNote "crane to " & PadCraneWant
	End If
	' the bat spinner disc: each half turn passes the machine's two optos, in its direction
	If discLastPos <> PadDiscLast Then
		If PadDiscLast <> 0 Then
			If discSpinSpeed > 0 Then
				vpmTimer.PulseSw 1105
				vpmTimer.AddTimer 30, "vpmTimer.PulseSw 1106 '"
			Else
				vpmTimer.PulseSw 1106
				vpmTimer.AddTimer 30, "vpmTimer.PulseSw 1105 '"
			End If
		End If
		PadDiscLast = discLastPos
	End If
	PadNote "bat disc optos"
End Sub

' PAD switches have fixed VPX coordinates. Keep the balls that actually
' entered the three slots on the moving floor until the outlet is aligned.
Dim PadSlotId(3), PadTransport(3), PadInTransit(3), PadRiders
Dim PadExitY(3), PadExitId(3), PadLeaving, PadPostUntil, PadPostHeld
PadRiders = 0 : PadLeaving = 0 : PadPostUntil = 0 : PadPostHeld = False

Sub PadLockEdge(ByVal slot, ByVal down)
	If PadRiders > 0 Then
		If PadRiding(ActiveBall.ID) Then Exit Sub
	End If
	If down Then
		PadSlotId(slot) = ActiveBall.ID
	Else
		If PadSlotId(slot) <> ActiveBall.ID Then Exit Sub
		PadSlotId(slot) = 0
	End If
	Controller.Switch(1099 + slot) = down
End Sub

Sub PadLockRelease(e)
	PadPostHeld = CBool(e)
	If PadPostHeld Then
		PadPostUntil = GameTime + 2000
		RPFA_BallLockPos1.Collidable = False
		RPFA_BallLockPost.Visible = False
	End If
End Sub

' The TV face enables its static stop on arrival. Respect a command
' already received while the mechanism was turning, even with no ball.
Sub PadAlignPost
	RPFA_BallLockPos1.Collidable = (PadPostUntil = 0 And Not PadPostHeld And PadLeaving = 0)
	RPFA_BallLockPost.Visible = RPFA_BallLockPos1.Collidable
End Sub

' Recheck on the existing mechanical timer. Do not close through a ball
' or miss a reset when a timer tick falls just short of two seconds.
Sub PadLockPostUp
	If PadPostUntil = 0 Or PadPostHeld Or PadLeaving > 0 Or PadRiders > 0 Then Exit Sub
	If GameTime < PadPostUntil Then Exit Sub
	If Not PadExitClear() Then Exit Sub
	Dim i
	For i = 1 To 3
		PadExitId(i) = 0
	Next
	PadPostUntil = 0
	If InPos = kTT_TV And Not UpdatePFA.Enabled Then
		RPFA_BallLockPos1.Collidable = True
		RPFA_BallLockPost.Visible = True
	End If
End Sub

' A ball opens its lock switch well before it reaches the post. The post
' waits until every released ball has rolled past it or left the lane.
Function PadExitClear()
	Dim b, i
	PadExitClear = False
	For Each b In GetBalls
		If b.Radius > 23 And b.X > 100 And b.X < 280 And b.Y > 215 And b.Y < RPFA_BallLockPos1.Y + b.Radius + 20 Then
			For i = 1 To 3
				If PadExitId(i) = b.ID Then Exit Function
			Next
		End If
	Next
	PadExitClear = True
End Function

Function PadRiding(ByVal id)
	Dim i
	PadRiding = False
	For i = 1 To 3
		If PadInTransit(i) Then
			If PadTransport(i).ID = id Then PadRiding = True : Exit Function
		End If
	Next
End Function

' The guard occupies the same space as the slots. Keep it up for any
' loose ball. When all the balls are on the disk it just strikes them.
Function PadGuardClear()
	Dim b
	PadGuardClear = False
	If PadRiders = 0 Then Exit Function
	For Each b In GetBalls
		If b.Radius > 23 Then
			If Not PadRiding(b.ID) Then Exit Function
		End If
	Next
	PadGuardClear = True
End Function

Sub PadPickUp
	If InPos <> kTT_Batcave Or PadRiders > 0 Then Exit Sub
	' A previous open pulse at the entrance is not an outlet command.
	If Not PadPostHeld Then PadPostUntil = 0
	Dim b, i, j
	For Each b In GetBalls
		If b.Radius > 23 And b.X > 403 And b.X < 509 And b.Y > 184 And b.Y < 342 Then
			For i = 1 To 3
				If PadSlotId(i) = b.ID And Not PadInTransit(i) Then
					Set PadTransport(i) = b
					PadInTransit(i) = True
					PadRiders = PadRiders + 1
					' A ball can still touch the previous trigger when it
					' enters the next one. Keep only its deepest position.
					For j = i + 1 To 3
						If PadSlotId(j) = b.ID Then
							PadSlotId(j) = 0
							Controller.Switch(1099 + j) = False
						End If
					Next
					Exit For
				End If
			Next
		End If
	Next
End Sub

Sub PadMoveSlot(ByVal i, ByVal dist, ByVal offset)
	If Not PadInTransit(i) Then Exit Sub
	Dim angle
	angle = (InPos + offset) * Pi / 180
	With PadTransport(i)
		.X = RotatingPFA.X - dist * Sin(angle)
		.Y = RotatingPFA.Y + dist * Cos(angle)
		.Z = .Radius
		.VelX = 0 : .VelY = 0 : .VelZ = 0
	End With
End Sub

Sub PadMoveLocks
	If PadRiders = 0 Then Exit Sub
	' Use the table's three slot radii and angular offsets.
	PadMoveSlot 1, 158, 100
	PadMoveSlot 2, 144.5, 82
	PadMoveSlot 3, 150, 60
	If UpdatePFA.Enabled Then Exit Sub
	If InPos <> kTT_TV And InPos <> kTT_Batcave Then Exit Sub
	If InPos = kTT_TV Then
		If RPFA_BallLockPos1.Collidable Then Exit Sub
	End If
	Dim i
	For i = 1 To 3
		If PadInTransit(i) And InPos = kTT_TV Then
			PadExitY(i) = PadTransport(i).Y + PadTransport(i).Radius
			PadExitId(i) = PadTransport(i).ID
			PadSlotId(i) = 0
			PadLeaving = PadLeaving + 1
			' The turn can outlast the command. Time the post from here.
			PadPostUntil = GameTime + 2000
		End If
		PadInTransit(i) = False
		Set PadTransport(i) = Nothing
	Next
	PadRiders = 0
End Sub

' The physical lock switches travel with the balls. The VPX triggers
' stay at the entrance. Clear each switch when the last ball passes it.
Sub PadCheckExit
	If PadLeaving = 0 Then Exit Sub
	Dim i, j, b, lastY
	lastY = 500
	For Each b In GetBalls
		' Real balls only: the bat disc's hidden ball has ID 0, the same
		' as an empty slot, and can rest inside this lane.
		If b.Radius > 23 And b.X > 100 And b.X < 280 And b.Y > 215 And b.Y < lastY Then
			For j = 1 To 3
				If PadExitId(j) = b.ID Then lastY = b.Y
			Next
		End If
	Next
	For i = 1 To 3
		If PadExitY(i) > 0 And lastY > PadExitY(i) Then
			Controller.Switch(1099 + i) = False
			PadExitY(i) = 0
			PadLeaving = PadLeaving - 1
		End If
	Next
End Sub
