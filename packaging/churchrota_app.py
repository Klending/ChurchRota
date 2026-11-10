"""PyInstaller's entry script for the packaged app (see ChurchRota.spec)."""

import multiprocessing
import sys

if __name__ == "__main__":
    # Must come first: the native window runs in a child process started by
    # multiprocessing, which re-runs this program.
    multiprocessing.freeze_support()
    from churchrota.desktop import main

    sys.exit(main())
