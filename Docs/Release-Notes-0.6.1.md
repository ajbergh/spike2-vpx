# SPIKE 2 VPX 0.6.1 release notes

SPIKE 2 VPX 0.6.1 fixes the `[Errno 36] Resource deadlock avoided` error when the
app saves settings with its window open. This restores choosing the VPX folder,
running Setup repairs, and registering the controller from the app. You can
install 0.6.1 over 0.6.0 to keep your existing settings.

Thanks to @tonyrobots for fixing the settings lock conflict and adding a Windows
regression test. [PR #22](https://github.com/ajbergh/spike2-vpx/pull/22)
