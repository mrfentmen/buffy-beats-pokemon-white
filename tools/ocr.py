"""ocr.py — read DS text with macOS Vision, on-device.

The reflex network sees a 32x24 grayscale thumbnail; it cannot read
"FIGHT / BAG / POKEMON" or a badge name. This module is the missing text
channel: the bottom screen at full resolution goes through Apple's Vision
text recognizer, which ships with macOS and never sends the frame anywhere.

Vision needs the pyobjc bridge (`pyobjc-framework-Vision`). If it is
missing, `available()` is False and callers must say so instead of
pretending the screen was empty.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import List, Optional

from PIL import Image

# DS pixel fonts are blocky; Vision's low-confidence guesses are usually
# menu noise rather than text.
MIN_CONFIDENCE = 0.25
UPSCALE_BELOW = 512


class OCRUnavailable(RuntimeError):
    """Vision is not installed or refused the frame."""


@dataclass(frozen=True)
class Line:
    text: str
    confidence: float


def available() -> bool:
    """True when the Vision bridge imports on this machine."""
    try:
        import Vision  # noqa: F401
    except Exception:
        return False
    return True


def clean_text(value: str) -> str:
    """Collapse whitespace and fix the spacing Vision puts before punctuation."""
    text = " ".join(str(value).replace("\x00", " ").split())
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text.strip()


def _cg_image(image: Image.Image):
    """PIL image -> CGImage through an in-memory PNG (no temp files)."""
    try:
        import Quartz
        from Foundation import NSData
    except Exception as exc:  # pragma: no cover - pyobjc absent
        raise OCRUnavailable(f"pyobjc is missing: {exc}") from exc

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    payload = buffer.getvalue()
    data = NSData.dataWithBytes_length_(payload, len(payload))
    source = Quartz.CGImageSourceCreateWithData(data, None)
    if source is None:
        raise OCRUnavailable("could not decode the frame for Vision")
    cg_image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
    if cg_image is None:
        raise OCRUnavailable("could not build a CGImage for Vision")
    return cg_image


def _sorted_results(request) -> list:
    """Vision order is not guaranteed; sort top-to-bottom, left-to-right."""
    results = list(request.results() or [])
    def key(observation):
        box = observation.boundingBox()
        origin = box.origin
        size = box.size
        return (-(float(origin.y) + float(size.height)), float(origin.x))
    return sorted(results, key=key)


def read_lines(
    image: Image.Image, min_confidence: float = MIN_CONFIDENCE
) -> List[Line]:
    """Every recognized text line, in reading order."""
    try:
        import Vision
    except Exception as exc:
        raise OCRUnavailable(
            "macOS Vision is not installed; run "
            "./venv/bin/pip install pyobjc-framework-Vision"
        ) from exc

    source = image.convert("RGB")
    if source.width < UPSCALE_BELOW:
        source = source.resize(
            (source.width * 2, source.height * 2), Image.LANCZOS
        )

    request = Vision.VNRecognizeTextRequest.alloc().init()
    level = getattr(Vision, "VNRequestTextRecognitionLevelAccurate", 1)
    request.setRecognitionLevel_(level)
    request.setUsesLanguageCorrection_(True)

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(
        _cg_image(source), None
    )
    outcome = handler.performRequests_error_([request], None)
    ok = outcome[0] if isinstance(outcome, tuple) else bool(outcome)
    if not ok:
        error = outcome[1] if isinstance(outcome, tuple) else None
        raise OCRUnavailable(f"Vision refused the frame: {error}")

    lines: List[Line] = []
    for observation in _sorted_results(request):
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        best = candidates[0]
        confidence = float(best.confidence())
        if confidence < min_confidence:
            continue
        text = clean_text(str(best.string()))
        if text:
            lines.append(Line(text=text, confidence=confidence))
    return lines


def read_text(image: Image.Image, min_confidence: float = MIN_CONFIDENCE) -> str:
    """The whole screen as newline-separated text ('' when nothing is legible)."""
    return "\n".join(line.text for line in read_lines(image, min_confidence))
