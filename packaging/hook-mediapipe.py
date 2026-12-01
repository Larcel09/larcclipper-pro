"""PyInstaller hook for MediaPipe 1.1+ Tasks API + OpenCV Haar cascades."""

from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = collect_all("mediapipe")
