# SPIKE 2 VPX 0.7.3 release notes

SPIKE 2 VPX 0.7.3 adds a support report that players can save and attach to a
bug report, so problems can be diagnosed without screenshots and follow-up
questions.

## Save a support report

- **Save support report…** under **Library and support** on the **Settings**
  tab shows the whole report, then saves it as
  `SPIKE2-VPX-support-report-<date and time>.txt` in the logs folder and opens
  that folder with the file selected.
- The report holds the app and runtime versions, every setup check, the
  app's settings and library, the VPX player and build, and VPX's own display
  settings: which screens show the backglass, ScoreView and topper, and which
  plugins are enabled.
- It lists the last three launches: the VPX player, VR and native LCD
  settings, the screen given each role, every startup step with its time, and
  how the launch ended, including whether play began.
- It includes recent errors and the last game's controller and game logs,
  condensed: switch and coil changes become one table, repeated lines are
  counted, and a trough line compares the balls in the trough with the
  table's ball count.
- The Windows user name, profile folder and email addresses are taken out.
  When VPX exits with an error, the app points to the report.

## Install or upgrade

- Download `SPIKE2-VPX-Setup-0.7.3-x64.exe` and its matching `.sha256` file
  from the release assets.
- Close the app and VPX before running the installer over an earlier 0.7 or
  0.6.1 installation.
- Setup preserves registered WSL runtimes and saved settings.

## Contributors

Thanks to:

- Tony Zito ([@tonyrobots](https://github.com/tonyrobots)) for
  [PR #39](https://github.com/ajbergh/spike2-vpx/pull/39), adding the support
  report and per-launch logging.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.7.2...v0.7.3)
