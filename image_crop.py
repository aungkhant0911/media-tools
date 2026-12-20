import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

from media import MediaInfo, preview, run_tool


@dataclass
class CroppedImage:
    workspace: tempfile.TemporaryDirectory
    path: Path
    info: MediaInfo
    thumbnail: bytes
    canvas_size: tuple[int, int]
    points: tuple[tuple[float, float], ...]


def lasso_spans(edges, row, left, right):
    center_y = row + 0.5
    intersections = sorted(x + (center_y - top) * slope for x, top, bottom, slope in edges
                           if top <= center_y < bottom)
    for first, last in zip(intersections[::2], intersections[1::2]):
        start = max(left, math.ceil(first - 0.5))
        end = min(right, math.ceil(last - 0.5))
        if start < end:
            yield 4 * (start - left), 4 * (end - left)


def mask_pixels(path, points, bounds, keep):
    left, top, right, bottom = bounds
    edges = []
    for first, second in zip(points, points[1:] + points[:1]):
        (x1, y1), (x2, y2) = sorted((first, second), key=lambda point: point[1])
        if y1 < y2:
            edges.append((x1, y1, y2, (x2 - x1) / (y2 - y1)))

    stride = (right - left) * 4
    transparent = bytes(stride)
    selected_pixels = False
    with path.open("r+b") as stream:
        for row in range(top, bottom):
            pixels = stream.read(stride)
            if len(pixels) != stride:
                raise RuntimeError("Could not read the resized image.")
            spans = list(lasso_spans(edges, row, left, right))
            if spans:
                selected_pixels = True
            if keep or spans:
                edited = bytearray(transparent if keep else pixels)
                for start, end in spans:
                    edited[start:end] = pixels[start:end] if keep else transparent[start:end]
                stream.seek(-stride, 1)
                stream.write(edited)
    if not selected_pixels:
        raise ValueError("Draw a selection that covers at least one image pixel.")


def crop_image(source, size, points, keep):
    if len(points) < 3:
        raise ValueError("Draw a selection that covers at least one image pixel.")
    width, height = size
    xs, ys = zip(*points)
    bounds = (0, 0, width, height)
    if keep:
        bounds = (max(0, math.floor(min(xs))), max(0, math.floor(min(ys))),
                  min(width, math.ceil(max(xs))), min(height, math.ceil(max(ys))))
    left, top, right, bottom = bounds
    result_width, result_height = right - left, bottom - top
    if min(result_width, result_height) < 1:
        raise ValueError("Draw a selection that covers at least one image pixel.")

    workspace = tempfile.TemporaryDirectory(prefix="media-tools-crop-")
    folder = Path(workspace.name)
    data = folder / "pixels.rgba"
    output = folder / "Crop.png"
    try:
        filters = f"scale={width}:{height}:flags=lanczos,setsar=1,format=rgba"
        if keep:
            filters += f",crop={result_width}:{result_height}:{left}:{top}:exact=1"
        run_tool("ffmpeg", "-v", "error", "-nostdin", "-i", source, "-map", "0:V:0", "-frames:v", "1",
                 "-vf", filters, "-pix_fmt", "rgba", "-threads", "1", "-f", "rawvideo", data)
        mask_pixels(data, points, bounds, keep)
        run_tool("ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pixel_format", "rgba",
                 "-video_size", f"{result_width}x{result_height}", "-i", data, "-frames:v", "1", "-threads", "1",
                 "-update", "1", output)
        data.unlink()
        thumbnail = preview(output, 860, 460)
    except Exception:
        workspace.cleanup()
        raise
    return CroppedImage(workspace, output, MediaInfo(result_width, result_height), thumbnail, size, tuple(points))
