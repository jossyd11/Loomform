"""Upload and prompt validation. Images are decoded, checked, and re-encoded as PNG
so metadata (EXIF, GPS) is dropped and only pixels reach the models."""
import io
import re

from PIL import Image, UnidentifiedImageError

from .config import Settings

SIGNATURES = {
    "png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
}
ALLOWED_PIL_FORMATS = {"PNG", "JPEG", "WEBP"}


class ValidationFailed(ValueError):
    pass


def validate_image(data: bytes, settings: Settings) -> tuple[bytes, int, int]:
    """Return (normalised_png_bytes, width, height) or raise ValidationFailed."""
    if not data:
        raise ValidationFailed("The file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise ValidationFailed(f"The file is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.")
    if not any(check(data[:16]) for check in SIGNATURES.values()):
        raise ValidationFailed("Only PNG, JPEG and WebP images are accepted.")
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in ALLOWED_PIL_FORMATS:
                raise ValidationFailed("Only PNG, JPEG and WebP images are accepted.")
            w, h = probe.size
            if getattr(probe, "n_frames", 1) > 1:
                raise ValidationFailed("Animated images are not accepted.")
            if min(w, h) < settings.min_image_side:
                raise ValidationFailed(f"The image must be at least {settings.min_image_side} pixels on each side.")
            if w * h > settings.max_image_pixels:
                raise ValidationFailed("The image has too many pixels.")
            probe.load()
            img = probe.convert("RGBA")
    except ValidationFailed:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as e:
        raise ValidationFailed("The image could not be read.") from e
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), w, h


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_prompt(text: str, settings: Settings) -> str:
    text = _CONTROL.sub("", text).strip()
    if not text:
        raise ValidationFailed("The prompt is empty.")
    if len(text) > settings.max_prompt_chars:
        raise ValidationFailed(f"The prompt is longer than {settings.max_prompt_chars} characters.")
    return text
