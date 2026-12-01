"""PyInstaller standalone entrypoint for larcclipper-sidecar.exe."""

from __future__ import annotations

import multiprocessing
import sys

from larcclipper_core.sidecar import run_stdio_loop


def main() -> int:
    multiprocessing.freeze_support()
    return run_stdio_loop()


if __name__ == "__main__":
    sys.exit(main())
