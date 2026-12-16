import math

from PIL import Image, ImageDraw


def make_tray_icon(*, active: bool = False, error: bool = False) -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if error:
        accent = (255, 79, 103, 255)
    elif active:
        accent = (62, 231, 202, 255)
    else:
        accent = (170, 181, 194, 255)

    draw.ellipse((8, 8, 56, 56), fill=(17, 23, 31, 255), outline=accent, width=3)
    draw.rounded_rectangle((25, 16, 39, 38), radius=7, fill=accent)
    draw.arc((19, 23, 45, 47), start=0, end=180, fill=accent, width=4)
    draw.line((32, 45, 32, 51), fill=accent, width=4)
    draw.line((24, 51, 40, 51), fill=accent, width=4)
    return image


def render_voice_orb(
    *, level: float, phase: float, size: int = 132, supersampling: int = 4
) -> Image.Image:
    """Render one smooth transparent orb frame using supersampling."""
    scale = max(2, supersampling)
    high_size = size * scale
    image = Image.new("RGBA", (high_size, high_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, "RGBA")
    center = high_size / 2
    pulse = max(0.0, min(1.0, level))
    outer = (36 + pulse * 20 + math.sin(phase) * pulse * 3) * scale
    middle = (29 + pulse * 8) * scale

    def circle(radius: float) -> tuple[float, float, float, float]:
        return (center - radius, center - radius, center + radius, center + radius)

    draw.ellipse(circle(outer), outline=(62, 231, 202, 196), width=2 * scale)
    draw.ellipse(
        circle(middle),
        fill=(16, 24, 32, 244),
        outline=(62, 231, 202, 255),
        width=3 * scale,
    )

    bar_width = 6 * scale
    for index, offset in enumerate((-18, -9, 0, 9, 18)):
        wave = 0.62 + 0.38 * math.sin(phase + index * 0.9)
        height = (9 + pulse * 31 * wave) * scale
        x = center + offset * scale
        color = (118, 255, 232, 255) if index == 2 else (62, 231, 202, 255)
        draw.rounded_rectangle(
            (x - bar_width / 2, center - height / 2, x + bar_width / 2, center + height / 2),
            radius=bar_width / 2,
            fill=color,
        )
    dot = 3 * scale
    draw.ellipse(circle(dot), fill=(239, 255, 251, 255))
    return image.resize((size, size), Image.Resampling.LANCZOS)
