# SPIKE 2 VPX 0.7.4 release notes

SPIKE 2 VPX 0.7.4 fixes VPX losing the focus to the Stern LCD window when
playing VPX 10.9 in VR.

## VPX 10.9 in VR keeps the focus

- When a game starts, the Stern LCD window can take the focus from VPX. The
  controller hands it straight back, but in VR it did not recognise VPX 10.9's
  window, so the focus stayed with the LCD window.
- Key presses then went to the LCD window instead of the game: the plunger key
  could open the emulator's debug window, and the game only responded after
  the LCD window was minimized.
- Buttons VPX reads directly, such as an Open Pinball Device (Pinscape) or the
  VR controllers, were not affected. Keyboards and keyboard encoders were.

## Install or upgrade

- Download `SPIKE2-VPX-Setup-0.7.4-x64.exe` and its matching `.sha256` file
  from the release assets.
- Close the app and VPX before running the installer over an earlier 0.7 or
  0.6.1 installation.
- Setup preserves registered WSL runtimes and saved settings.

## Contributors

Thanks to:

- [@tonyrobots](https://github.com/tonyrobots) for
  [PR #41](https://github.com/ajbergh/spike2-vpx/pull/41), handing the focus
  back to VPX in 10.9 VR.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.7.3...v0.7.4)
