# Standalone SPIKE 2 tools

The Windows application uses the [native engine](../native-engine/README.md).
This directory also contains the standalone Linux rig and shared table and card
readers. In the Linux rig, `rootfs.sh` reads the guest filesystem from the card
image, `watch.sh` starts the game and its LCD and audio helpers, and
`cardmount.sh` handles read-only card mounts and the optional cache.
`riglock.sh` manages run slots. `padlink.py` implements the former VPX link
protocol and can still be run independently.

See the [VPX kit](vpx/README.md) for table preparation and the
[project README](../../README.md) for setup and launch.
