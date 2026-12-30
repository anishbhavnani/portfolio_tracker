"""Human check for login and sign-up: an add / subtract question drawn as a distorted picture.

The question never appears as text in the page (no label, no alt text), only as a PNG with per-character rotation,
jitter, colours, crossing lines and noise, so a bot can't simply read it from the HTML. The expected answer stays
server-side (Streamlit session state). A fresh challenge is issued after every attempt, so an answer can't be reused.
"""
import io
import os
import secrets

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_FONT_CANDIDATES = ["arialbd.ttf", "verdanab.ttf", "georgiab.ttf", "DejaVuSans-Bold.ttf",
                    "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf"]
_rng = secrets.SystemRandom()


def new_challenge():
    """Returns {"id": "9f2c1a7b", "question": "7 + 5", "answer": 12}. Subtraction never goes negative.
    The id gives each challenge its own input widget, so a new question always starts with an empty box."""
    a, b, cid = secrets.randbelow(20) + 1, secrets.randbelow(20) + 1, secrets.token_hex(4)
    if secrets.randbelow(2):
        return {"id": cid, "question": f"{a} + {b}", "answer": a + b}
    a, b = max(a, b), min(a, b)
    return {"id": cid, "question": f"{a} − {b}", "answer": a - b}


def is_correct(given, challenge) -> bool:
    try:
        return challenge is not None and int(str(given).strip()) == challenge["answer"]
    except (TypeError, ValueError):
        return False


def _font(size):
    for name in _FONT_CANDIDATES:
        try:
            if os.path.isabs(name) and not os.path.exists(name):
                continue
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)  # Pillow's bundled font: always available


def _ink():
    return (_rng.randint(10, 110), _rng.randint(10, 110), _rng.randint(60, 160))


def challenge_image(challenge, width=340, height=84) -> bytes:
    """PNG of "a + b = ?" with each character rotated, shifted and coloured at random, plus lines and noise."""
    img = Image.new("RGB", (width, height), (_rng.randint(232, 246), _rng.randint(236, 248), 250))
    draw = ImageDraw.Draw(img)
    for _ in range(width * height // 18):  # speckle noise
        draw.point((_rng.randrange(width), _rng.randrange(height)), fill=(_rng.randint(120, 220),) * 3)
    for _ in range(5):  # faint background arcs
        x0, y0 = _rng.randint(-40, width // 2), _rng.randint(-30, height // 2)
        draw.arc((x0, y0, x0 + _rng.randint(80, 220), y0 + _rng.randint(40, 120)), _rng.randint(0, 180), _rng.randint(180, 360),
                 fill=(_rng.randint(150, 210),) * 3, width=2)

    text = challenge["question"].replace("−", "-") + " = ?"
    x = _rng.randint(8, 18)
    for ch in text:
        if ch == " ":
            x += _rng.randint(6, 11); continue
        op = ch in "+-="  # operators stay near upright and large, so "+" never reads as "×" and "-" stays visible
        f = _font(_rng.randint(42, 48) if op else _rng.randint(34, 42))
        box = f.getbbox(ch); cw, chh = box[2] - box[0] + 10, box[3] - box[1] + 14
        layer = Image.new("RGBA", (cw, chh), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((5 - box[0], 7 - box[1]), ch, font=f, fill=_ink() + (255,))
        layer = layer.rotate(_rng.uniform(-6, 6) if op else _rng.uniform(-28, 28), resample=Image.BICUBIC, expand=True)
        y = (height - layer.height) // 2 + (_rng.randint(-3, 3) if op else _rng.randint(-9, 9))
        img.paste(layer, (x, y), layer)
        x += layer.width - _rng.randint(1, 5)

    for _ in range(3):  # lines across the characters
        pts = [(_rng.randint(0, width // 3), _rng.randint(10, height - 10)), (_rng.randint(width // 3, 2 * width // 3), _rng.randint(10, height - 10)),
               (_rng.randint(2 * width // 3, width), _rng.randint(10, height - 10))]
        draw.line(pts, fill=_ink(), width=_rng.randint(1, 2))
    img = img.filter(ImageFilter.SMOOTH)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return buf.getvalue()
