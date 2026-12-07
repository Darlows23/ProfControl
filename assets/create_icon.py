from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

SIZE = 512
SCALE = 3
canvas = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
d = ImageDraw.Draw(canvas)

def pts(values):
    return [(int(x * SCALE), int(y * SCALE)) for x, y in values]

def rounded(box, radius, fill, outline=None, width=1):
    box = tuple(int(v * SCALE) for v in box)
    d.rounded_rectangle(box, radius=int(radius * SCALE), fill=fill, outline=outline,
                        width=max(1, int(width * SCALE)))

def line(values, fill, width):
    d.line(pts(values), fill=fill, width=width * SCALE, joint="curve")

# Base: dark navy tile with a warm gold frame.
rounded((13, 13, 499, 499), 108, "#101D33")
rounded((20, 20, 492, 492), 99, None, "#E5AE36", 7)
rounded((29, 29, 483, 483), 88, None, "#F8D77B", 2)

# Clipboard behind the book.
rounded((151, 55, 405, 335), 28, "#C68A19", outline="#F2C65E", width=5)
rounded((164, 70, 392, 326), 20, "#F7F2E7", outline="#D8DCE1", width=4)
rounded((231, 43, 326, 91), 17, "#E6A91D", outline="#FFD978", width=4)
rounded((255, 54, 302, 68), 7, "#8D5B12")

# Checklist rows and green ticks.
for y in (139, 204, 269):
    rounded((187, y-15, 222, y+20), 7, "#FFFFFF", outline="#17243A", width=5)
    line([(194, y+1), (204, y+11), (221, y-11)], "#16834D", 7)
    rounded((242, y-8, 365, y+1), 4, "#17243A")
    rounded((242, y+8, 329, y+15), 3, "#AAB4C2")

# Open book: layered gold cover and two cream pages.
d.polygon(pts([(46, 259), (190, 226), (256, 257), (256, 444), (190, 409), (46, 437)]),
          fill="#C68A19")
d.polygon(pts([(256, 257), (322, 226), (466, 259), (466, 437), (322, 409), (256, 444)]),
          fill="#E3A92F")
d.polygon(pts([(58, 267), (190, 239), (249, 267), (249, 426), (190, 397), (58, 421)]),
          fill="#FFFDF5")
d.polygon(pts([(263, 267), (322, 239), (454, 267), (454, 421), (322, 397), (263, 426)]),
          fill="#F8F5EC")
line([(58, 267), (190, 239), (256, 267), (322, 239), (454, 267)], "#F6D36E", 7)
line([(58, 421), (190, 397), (256, 426), (322, 397), (454, 421)], "#B87912", 7)
line([(256, 267), (256, 426)], "#D6A13A", 7)

# Subtle page lines.
for y, x1, x2 in [(310, 92, 211), (346, 87, 216), (382, 82, 220)]:
    line([(x1, y), (x2, y-18)], "#C5CBD3", 4)
for y, x1, x2 in [(310, 301, 420), (346, 296, 425), (382, 292, 430)]:
    line([(x1, y-18), (x2, y)], "#C5CBD3", 4)

# Gold pencil diagonally across the book.
d.polygon(pts([(93, 166), (124, 135), (383, 394), (352, 425)]), fill="#D99A18")
d.polygon(pts([(93, 166), (124, 135), (145, 156), (114, 187)]), fill="#FFE08A")
d.polygon(pts([(93, 166), (114, 187), (75, 205)]), fill="#F2E4C6")
d.polygon(pts([(75, 205), (93, 166), (114, 187)]), fill="#17243A")
d.polygon(pts([(352, 425), (383, 394), (402, 413), (371, 444)]), fill="#F5E8D0")
line([(124, 135), (383, 394)], "#FFF0BC", 5)
line([(141, 153), (369, 381)], "#A9680C", 3)

# A restrained highlight gives the mark a polished, legible finish at small sizes.
canvas = canvas.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
out = Path(__file__).with_name("profcontrol.ico")
canvas.save(out, format="ICO", sizes=[(256,256), (128,128), (64,64), (48,48), (32,32), (16,16)])
print(f"Ícone Prof.Control criado: {out}")
