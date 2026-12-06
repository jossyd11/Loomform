"""Deterministic placeholder pictures for tests and demos. They are not AI images: four
simple shapes whose colours and sizes come from a hash of the prompt and the seed."""
import hashlib
import io

from PIL import Image, ImageDraw


def concept_images(prompt: str, seed: int, n: int = 4, size: int = 512) -> list[bytes]:
    out = []
    for i in range(n):
        h = hashlib.sha256(f"{prompt}|{seed}|{i}".encode()).digest()
        bg = (236, 236, 232)
        img = Image.new("RGB", (size, size), bg)
        d = ImageDraw.Draw(img)
        col = (40 + h[0] % 180, 40 + h[1] % 180, 40 + h[2] % 180)
        edge = tuple(max(0, c - 50) for c in col)
        w = int(size * (0.35 + (h[3] % 30) / 100))
        t = int(size * (0.3 + (h[4] % 40) / 100))
        x0, y0 = (size - w) // 2, (size - t) // 2
        shape = i % 4
        if shape == 0:
            d.rectangle([x0, y0, x0 + w, y0 + t], fill=col, outline=edge, width=6)
        elif shape == 1:
            d.ellipse([x0, y0, x0 + w, y0 + t], fill=col, outline=edge, width=6)
        elif shape == 2:
            d.polygon([(size // 2, y0), (x0 + w, y0 + t), (x0, y0 + t)], fill=col, outline=edge)
        else:
            d.rounded_rectangle([x0, y0, x0 + w, y0 + t], radius=size // 8, fill=col, outline=edge, width=6)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        out.append(buf.getvalue())
    return out
