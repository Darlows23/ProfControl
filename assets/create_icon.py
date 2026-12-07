from pathlib import Path
from PIL import Image

SIZE = 256
assets = Path(__file__).resolve().parent
source = assets / "profcontrol_original.webp"
if not source.exists():
    raise FileNotFoundError(f"Arte original do Prof.Control não encontrada: {source}")

# A arte oficial enviada pelo usuário é a única fonte. Não redesenhar nem recortar.
original = Image.open(source).convert("RGBA")
if original.width != original.height:
    raise ValueError("A arte original do Prof.Control precisa ser quadrada.")
icon = original.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
icon.save(assets / "profcontrol.png", optimize=True)
icon.save(
    assets / "profcontrol.ico",
    format="ICO",
    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
)

# Marca d'água: mesma arte integral, mesmas cores e proporções; apenas alfa reduzido.
watermark = icon.copy()
alpha = watermark.getchannel("A").point(lambda value: round(value * 0.22))
watermark.putalpha(alpha)
watermark.save(assets / "profcontrol_watermark.png", optimize=True)

# Verificações de fidelidade e transparência.
assert Image.open(assets / "profcontrol.png").size == (SIZE, SIZE)
assert Image.open(assets / "profcontrol.ico").size == (SIZE, SIZE)
wm_check = Image.open(assets / "profcontrol_watermark.png").convert("RGBA")
assert wm_check.getpixel((0, 0))[3] == 0, "Transparência externa perdida."
assert max(wm_check.getchannel("A").getdata()) <= 56, "Marca d'água está opaca demais."
print("Arte original Prof.Control validada; PNG, ICO e marca d'água gerados.")
