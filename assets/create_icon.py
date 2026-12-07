from pathlib import Path
from PIL import Image, ImageDraw

SIZE = 768
SCALE = 3
canvas = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
d = ImageDraw.Draw(canvas)

def box(values):
    return tuple(int(v * SCALE) for v in values)

def polygon(points, fill):
    d.polygon([(int(x*SCALE), int(y*SCALE)) for x,y in points], fill=fill)

def rounded(values, radius, fill):
    d.rounded_rectangle(box(values), radius=int(radius*SCALE), fill=fill)

NAVY = "#071A52"
BLUE = "#1689F5"
WHITE = "#F7FAFF"
# Rounded navy tile with restrained blue depth.
rounded((12, 12, 756, 756), 150, NAVY)
# Monogram P: solid white letterform, with a clean navy counter.
rounded((250, 150, 570, 435), 105, WHITE)
rounded((250, 150, 365, 610), 18, WHITE)
rounded((350, 245, 480, 350), 45, NAVY)
# Three compact performance bars inside the P.
rounded((368, 290, 395, 337), 7, BLUE)
rounded((407, 265, 434, 337), 7, BLUE)
rounded((446, 238, 473, 337), 7, BLUE)
# Open book, layered over the lower stem of the P.
polygon([(115, 445), (230, 420), (380, 490), (380, 625), (230, 570), (115, 595)], WHITE)
polygon([(380, 490), (535, 420), (653, 445), (653, 595), (535, 570), (380, 625)], WHITE)
# Subtle page folds and the central binding.
polygon([(115, 445), (230, 420), (380, 490), (380, 515), (230, 465), (115, 480)], "#DCE8F8")
polygon([(380, 490), (535, 420), (653, 445), (653, 480), (535, 465), (380, 515)], "#EAF1FC")
d.line([(380*SCALE, 490*SCALE), (380*SCALE, 625*SCALE)], fill="#B9D0F0", width=7*SCALE)
# Blue lower edge and bookmark.
polygon([(105, 600), (230, 580), (380, 630), (530, 580), (663, 600), (663, 625), (530, 608), (380, 660), (230, 608), (105, 625)], BLUE)
polygon([(355, 635), (405, 635), (405, 700), (380, 680), (355, 700)], BLUE)

# Export crisp PNG and multi-resolution Windows icon.
icon = canvas.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
assets = Path(__file__).resolve().parent
icon.save(assets / "profcontrol.png", optimize=True)
icon.save(assets / "profcontrol.ico", format="ICO",
          sizes=[(256,256), (128,128), (64,64), (48,48), (32,32), (16,16)])
print("Ícone monograma Prof.Control criado: profcontrol.ico e profcontrol.png")
