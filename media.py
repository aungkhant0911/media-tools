import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


@dataclass(frozen=True)
class MediaInfo:
    width: int
    height: int
    duration: float = 0.0
    frame_time: float = 1 / 30


def tool_command(tool, arguments):
    executable = shutil.which(tool)
    if executable is None:
        raise RuntimeError(f"{tool} is unavailable. Install FFmpeg and add its bin folder to PATH.")
    return [executable, *map(str, arguments)]


def run_tool(tool, *arguments, timeout=None):
    result = subprocess.run(
        tool_command(tool, arguments),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        timeout=timeout,
    )
    if result.returncode:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        raise RuntimeError("\n".join(lines[-6:]) or f"{tool} could not process the file.")
    return result.stdout


def probe(path, *, video=False):
    entries = "stream=width,height,duration,avg_frame_rate:stream_side_data=rotation:format=duration"
    image_options = () if video else ("-read_intervals", "%+#1", "-show_frames")
    if not video:
        entries += ":frame=width,height:frame_side_data=rotation"
    data = json.loads(run_tool(
        "ffprobe", "-v", "error", "-select_streams", "V:0", *image_options,
        "-show_entries", entries, "-of", "json", path, timeout=30,
    ))
    streams = data.get("streams", [])
    if not streams:
        raise ValueError("No readable image or video stream was found.")
    stream = streams[0]
    frame = next(iter(data.get("frames", [])), stream)
    width, height = frame.get("width", 0), frame.get("height", 0)
    if min(width, height) <= 0:
        raise ValueError("Could not read the media resolution.")
    side_data = frame.get("side_data_list", []) + stream.get("side_data_list", [])
    rotation = next((float(entry["rotation"]) for entry in side_data if "rotation" in entry), 0)
    if round(rotation) % 180 == 90:
        width, height = height, width
    if not video:
        return MediaInfo(width, height)

    for value in (stream.get("duration"), data.get("format", {}).get("duration")):
        try:
            duration = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(duration) and duration > 0:
            break
    else:
        raise ValueError("Could not read the video duration.")
    try:
        rate = float(Fraction(stream.get("avg_frame_rate", "0/1")))
    except (ValueError, ZeroDivisionError):
        rate = 0
    return MediaInfo(width, height, duration, 1 / rate if rate > 0 else 1 / 30)


def scaled_size(info, percent):
    return tuple(max(1, round(length * percent / 100)) for length in (info.width, info.height))


def preview(path, width, height, *, position=None, exact=False):
    seek = () if position is None else ("-ss", f"{position:.6f}")
    scale = f"scale={width}:{height}"
    if not exact:
        scale += ":force_original_aspect_ratio=decrease"
    png = run_tool(
        "ffmpeg", "-v", "error", "-nostdin", *seek, "-i", path, "-map", "0:V:0",
        "-frames:v", "1", "-vf", scale,
        "-pix_fmt", "rgba", "-threads", "1", "-c:v", "png", "-f", "image2pipe", "pipe:1", timeout=30,
    )
    if not png:
        raise ValueError("No frame is available at this time.")
    return png


def image_extension(source):
    suffix = source.suffix.lower()
    return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp"} else ".png"


def image_stem(source, width, height):
    return f"{source.stem[:100]}_{width}x{height}"


def save_image(source, folder, width, height, name=""):
    suffix = image_extension(source)
    stem = export_stem(name, suffix, image_stem(source, width, height))
    options = {
        ".jpg": ("-q:v", "2"),
        ".jpeg": ("-q:v", "2"),
        ".webp": ("-c:v", "libwebp", "-lossless", "1"),
    }.get(suffix, ())
    arguments = (
        "-i", source, "-map", "0:V:0", "-frames:v", "1",
        "-vf", f"scale={width}:{height}:flags=lanczos,setsar=1",
        "-f", "image2", "-update", "1", *options,
    )
    return export_file(folder, stem, suffix, arguments)


def export_stem(name, suffix, default):
    filename = name.strip()
    if not filename:
        return default
    if filename.lower().endswith(suffix):
        filename = filename[:-len(suffix)]
    if not filename or filename in {".", ".."} or "/" in filename or "\\" in filename or os.path.isreserved(filename):
        raise ValueError("Enter a valid Windows file name. Use the output folder control to choose where it goes.")
    return filename


def clip_stem(source, name=""):
    return export_stem(name, ".mp4", f"{source.stem[:100]}_clip")


def save_clip(source, folder, start, end, name=""):
    if not 0 <= start < end:
        raise ValueError("The end time must be after the start time.")
    stem = clip_stem(source, name)
    arguments = (
        "-ss", f"{start:.6f}", "-i", source, "-t", f"{end - start:.6f}",
        "-map", "0:V:0", "-map", "0:a?", "-map_chapters", "-1",
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "fast",
        "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
    )
    return export_file(folder, stem, ".mp4", arguments)


def start_playback_copy(source, destination):
    arguments = (
        "-v", "error", "-nostdin", "-i", source, "-map", "0:V:0", "-map", "0:a:0?",
        "-vf", "scale=w='min(iw,960)':h='min(ih,540)':force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-movflags", "+faststart", destination,
    )
    return subprocess.Popen(tool_command("ffmpeg", arguments), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def export_file(folder, stem, suffix, arguments):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=folder) as temporary:
        staged = Path(temporary) / f"export{suffix}"
        run_tool("ffmpeg", "-v", "error", "-nostdin", *arguments, staged)
        if not staged.is_file() or staged.stat().st_size == 0:
            raise RuntimeError("The selected media did not produce an output file.")
        if suffix == ".mp4":
            probe(staged, video=True)
        index = 1
        while True:
            ending = "" if index == 1 else f" ({index})"
            destination = folder / f"{stem}{ending}{suffix}"
            try:
                # Windows rename fails if the destination already exists.
                staged.rename(destination)
            except FileExistsError:
                index += 1
            else:
                return destination


def read_settings(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_settings(path, settings):
    with tempfile.TemporaryDirectory(prefix=".settings-", dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        staged.replace(path)
