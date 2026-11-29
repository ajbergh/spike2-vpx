"""The COM identity tables use to reach SPIKE 2 VPX's controller.

Pinball Asset Decryptor registers its controller as PAD.Controller. Windows
keeps one registration per name, so if SPIKE 2 VPX used that name too, the
two apps would take it from each other and tables would run whichever copy
was registered last. SPIKE 2 VPX therefore has its own name and class ID.
Everything that registers, checks, creates or patches in the controller takes
them from here (PADSPIKE2.vbs is a static file; a test keeps it in step).
"""

PROGID = "Spike2Vpx.Controller"
CLSID = "{8A4F0C9B-1D04-4224-A053-8A15F625E1CD}"

#: Pinball Asset Decryptor's identity, which earlier versions of this app
#: shared. Tables prepared by them create it, and are moved to PROGID where
#: they are (padmigrate).
LEGACY_PROGID = "PAD.Controller"
LEGACY_CLSID = "{7D5B2A1E-6C3F-4B8A-9E21-5A2F0C7D9B11}"
