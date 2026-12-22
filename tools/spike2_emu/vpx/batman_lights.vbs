Dim PadFilaments, PadGlows, PadBases
Sub PadInitBulbs
	PadFilaments = Array(Empty, pFiliment80, pFiliment81, pFiliment82, pFiliment83, pFiliment84, pFiliment85, pFiliment7, pFiliment8, pFiliment9, pFiliment10, pFiliment11, pFiliment12)
	PadGlows = Array(Empty, l80, l81, l82, l83, l84, l85, l7, l8, l9, l10, l11, l12)
	PadBases = Array(Empty, pFBase80, pFBase81, pFBase82, pFBase83, pFBase84, pFBase85, pFBase7, pFBase8, pFBase9, pFBase10, pFBase11, pFBase12)
End Sub

Sub PadLightBulb(ByVal i, ByVal v)
	If Not PadFilaments(i).Visible Then PadFilaments(i).Visible = True
	If Not PadGlows(i).Visible Then PadGlows(i).Visible = True
	If Not PadBases(i).Visible Then PadBases(i).Visible = True
	Lampz.state(i) = Abs(v <> 0)
End Sub

' The three channels are three single-colour lamps on each billboard.
Sub PadBillboard(ByVal first, ByVal v)
	PadLightBulb first, (v And 255)
	PadLightBulb first + 1, (v And 65280)
	PadLightBulb first + 2, (v And 16711680)
End Sub

' Each small signal follows its own top-lane output.
' The optional beacon and the panel flash share the only large VPX signal.
Dim PadPanelState(5), PadPanelSeen(5)
Sub PadPanel(ByVal n, ByVal value)
	PadPanelSeen(n) = True
	PadPanelState(n) = (value <> 0)
	PadShowPanel n
End Sub

Sub PadShowPanel(ByVal n)
	Dim target, lit, art
	lit = PadPanelState(n)
	Select Case n
		Case 0
			art = "B66_BackwallGIOFF"
			If lit Then art = "B66_BackwallGION"
			If BackwallArt.Image <> art Then BackwallArt.Image = art
			Exit Sub
		Case 1
			Set target = flshBat1
		Case 2
			Set target = flshBat2
		Case 3
			Set target = flshBat3
		Case 4, 5
			lit = CBool(PadPanelState(4)) Or CBool(PadPanelState(5))
			Set target = flshBatSignal
		Case Else
			Exit Sub
	End Select
	If target.TimerEnabled Then target.TimerEnabled = False
	If target.Visible <> lit Then target.Visible = lit
End Sub

Sub PadRefreshPanel
	Dim n
	For n = 0 To 4
		If PadPanelSeen(n) Then PadShowPanel n
	Next
	If PadPanelSeen(5) And Not PadPanelSeen(4) Then PadShowPanel 5
End Sub
