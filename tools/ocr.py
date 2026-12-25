#!/usr/bin/env python3
"""Read text from saved DS screen PNGs with macOS Vision (on-device).

Usage: python3 tools/ocr.py [PNG ...]   (defaults to tools/.mcp_images/get_state_{top,bottom}.png)
Needs: pip install pillow pyobjc-framework-Vision
"""
import io
import re
import sys
from pathlib import Path

MIN_CONFIDENCE = 0.25
UPSCALE_BELOW = 512
DEFAULT_IMAGES = [
    Path(__file__).resolve().parent / ".mcp_images" / "get_state_top.png",
    Path(__file__).resolve().parent / ".mcp_images" / "get_state_bottom.png",
]
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def clean_text(value):
    text = " ".join(str(value).replace("\x00", " ").split())
    return re.sub(r"\s+([,.;:!?])", r"\1", text).strip()


def cg_image(image):
    _legacy_disabled()
    import Quartz
    from Foundation import NSData

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    payload = buffer.getvalue()
    data = NSData.dataWithBytes_length_(payload, len(payload))
    source = Quartz.CGImageSourceCreateWithData(data, None)
    return Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)


def read_text(image, min_confidence=MIN_CONFIDENCE):
    _legacy_disabled()
    from PIL import Image
    import Vision

    source = image.convert("RGB")
    if source.width < UPSCALE_BELOW:
        source = source.resize((source.width * 2, source.height * 2), Image.LANCZOS)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    level = getattr(Vision, "VNRequestTextRecognitionLevelAccurate", 1)
    request.setRecognitionLevel_(level)
    request.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image(source), None)
    outcome = handler.performRequests_error_([request], None)
    ok = outcome[0] if isinstance(outcome, tuple) else bool(outcome)
    if not ok:
        raise RuntimeError(f"Vision refused the frame: {outcome}")
    lines = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        best = candidates[0]
        if float(best.confidence()) < min_confidence:
            continue
        text = clean_text(str(best.string()))
        if text:
            lines.append(text)
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    paths = [Path(p) for p in sys.argv[1:]] or DEFAULT_IMAGES
    for path in paths:
        print(f"== {path}")
        print(read_text(Image.open(path)))
