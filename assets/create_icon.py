from pathlib import Path
from PIL import Image, ImageDraw

SIZE = 512
SCALE = 3
canvas = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
d = ImageDraw.Draw(canvas)

def p(points):
    return [(int(x * SCALE), int(y * SCALE)) for x, y in points]

def rounded(box, radius, fill, outline=None, width=1):
    b = tuple(int(v * SCALE) for v in box)
    d.rounded_rectangle(b, radius=int(radius * SCALE), fill=fill, outline=outline,
                        width=max(1, int(width * SCALE)))

# Fundo azul-marinho, com margem para o recorte do ícone do Windows.
rounded((18, 18, 494, 494), 104, "#17243A")
# Prancheta de chamada/lista ao fundo.
rounded((292, 62, 432, 270), 24, "#F8F7F1", outline="#D9DFE8", width=5)
rounded((328, 48, 396, 82), 13, "#D6A84B")
d.line(p([(322, 112), (403, 112)]), fill="#D6A84B", width=7*SCALE)
for y in (151, 194, 237):
    rounded((316, y-12, 340, y+12), 6, "#E7C36E")
    d.line(p([(321, y), (328, y+7), (338, y-7)]), fill="#17243A", width=5*SCALE)
    d.line(p([(352, y), (405, y)]), fill="#AAB4C2", width=6*SCALE)

# Livro aberto: duas páginas claras, com contorno azul profundo.
d.polygon(p([(72, 250), (205, 220), (255, 246), (255, 420), (202, 388), (72, 414)]),
          fill="#F8F7F1")
d.polygon(p([(255, 246), (306, 220), (440, 250), (440, 414), (308, 388), (255, 420)]),
          fill="#FFFFFF")
d.line(p([(72, 250), (205, 220), (255, 246), (306, 220), (440, 250)]),
       fill="#D6A84B", width=9*SCALE, joint="curve")
d.line(p([(72, 414), (202, 388), (255, 420), (308, 388), (440, 414)]),
       fill="#D6A84B", width=9*SCALE, joint="curve")
d.line(p([(255, 246), (255, 420)]), fill="#D6A84B", width=8*SCALE)
# Linhas discretas nas páginas.
for y, x1, x2 in [(292, 104, 211), (326, 100, 214), (360, 96, 218)]:
    d.line(p([(x1, y), (x2, y-17)]), fill="#B8C2CF", width=5*SCALE)
for y, x1, x2 in [(292, 299, 407), (326, 296, 410), (360, 292, 414)]:
    d.line(p([(x1, y-17), (x2, y)]), fill="#B8C2CF", width=5*SCALE)

# Lápis dourado em diagonal, com ponta escura e borracha.
d.polygon(p([(96, 180), (126, 151), (366, 391), (336, 421)]), fill="#D6A84B")
d.polygon(p([(96, 180), (126, 151), (145, 170), (115, 200)]), fill="#F0D18A")
d.polygon(p([(96, 180), (115, 200), (83, 213)]), fill="#F3E6C7")
d.polygon(p([(83, 213), (96, 180), (115, 200)]), fill="#17243A")
d.polygon(p([(336, 421), (366, 391), (382, 407), (352, 437)]), fill="#F3E6C7")
d.line(p([(126, 151), (366, 391)]), fill="#FFF0C9", width=5*SCALE)

# Redimensionamento com antialias e geração do ICO em vários tamanhos.
canvas = canvas.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
out = Path(__file__).with_name("profcontrol.ico")
canvas.save(out, format="ICO", sizes=[(256,256), (128,128), (64,64), (48,48), (32,32), (16,16)])
print(f"Ícone Prof.Control criado: {out}")
