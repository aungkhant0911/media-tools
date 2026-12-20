# Media Tools

Media Tools is a small Windows desktop app for quick image and video work. It has two tabs — one for resizing and cropping images, and one for trimming video clips — with drag-and-drop support and a live preview for both.

## Screenshots

**Image tab** — resize with a slider, lock to a target resolution, and lasso crop.

![Media Tools Image tab](screenshots/image-tab.png)

**Video tab** — play, seek, set the trim points, and export the clip.

![Media Tools Video tab](screenshots/video-tab.png)

## Features

### Image

- Open an image with the file picker or drag and drop it onto the preview.
- Resize from 1% to 300% with a slider, with the output dimensions shown as you go.
- Lock to a target resolution so every image you open is automatically scaled to fit it.
- Lasso crop: draw a freehand selection and keep only what's inside it, or remove what's inside it. The rest becomes transparent.
- Export as JPG, PNG, or WebP, keeping the source format where possible.

### Video

- Open a video with the file picker or drag and drop it onto the player.
- Play and seek through the video in the app.
- Set the start and end points with sliders or from the current playhead position, with preview frames for both ends of the clip.
- Export the trimmed clip as an MP4 (H.264 video with AAC audio).

### Both tabs

- Choose your own output folder and file name, or use the defaults (`Image Output` / `Video Output` next to the app).
- Exports never overwrite an existing file — a number is added to the name instead.
- Save Settings remembers your output folders, resize scale, locked resolution, and last video trim between sessions.

## Requirements

- Windows
- Python 3.13 or newer, with Tkinter
- [FFmpeg](https://ffmpeg.org/) — both `ffmpeg` and `ffprobe` need to be on your `PATH`. Use a standard build with `libx264` and `libwebp` included, like the gyan.dev or BtbN builds.

There are no Python packages to install; everything else uses the standard library.

## Running it

Double-click **Open Media Tools.cmd**, or run:

```text
pythonw app.pyw
```

## Project layout

| File | What it does |
| --- | --- |
| `app.pyw` | The main window and the Image / Video tabs |
| `media.py` | FFmpeg probing, previews, and image/clip export |
| `image_crop.py` | The lasso crop |
| `windows_drop.py` | Drag-and-drop support on Windows |
| `windows_player.py` | In-app video playback on Windows |
| `Open Media Tools.cmd` | Launcher |

Settings are stored in `settings.json` next to the app, created when you press **Save Settings**.
