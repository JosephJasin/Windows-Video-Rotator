# Video Rotator

A simple Windows desktop app to browse and rotate MP4 videos without quality loss. Features thumbnail previews, adjustable zoom, and lossless re-encoding using FFmpeg.

## Requirements

- Python (https://www.python.org/downloads/)
- FFmpeg — install via: `winget install ffmpeg`

Pillow is installed automatically on first launch.

## Usage

Double-click `run.pyw` to launch.

1. Click **Open Folder** to browse to a folder containing videos
2. Click a video to select it
3. Click **Rotate 90° Clockwise** or **Rotate 90° Counter-Clockwise**

The video is rotated in place — same filename, original timestamps preserved.

## Shortcuts

| Shortcut | Action |
|---|---|
| Ctrl + | Zoom in thumbnails |
| Ctrl - | Zoom out thumbnails |
| Double-click | Open video in default player |

## Notes

- Supports: `.mp4` `.mov` `.avi` `.mkv` `.wmv` `.m4v` `.webm`
- Re-encodes using H.264 at CRF 18 (visually lossless)
- Last opened folder and zoom level are remembered between sessions
