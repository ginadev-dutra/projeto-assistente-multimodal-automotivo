"""Gera as imagens sintéticas dos casos de teste multimodais.

Uso: python -m tests.gerar_imagens_casos
"""
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'dados' / 'exemplos' / 'casos'
OUT.mkdir(parents=True, exist_ok=True)
RED, AMBER = (230, 40, 40), (255, 176, 0)
W, H = 640, 400
random.seed(7)


def font(size):
    for n in ('arialbd.ttf', 'arial.ttf'):
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            pass
    return ImageFont.load_default()


def base():
    im = Image.new('RGB', (W, H), (14, 16, 20))
    d = ImageDraw.Draw(im)
    d.ellipse((20, 120, 260, 360), outline=(70, 75, 85), width=6)   # velocimetro
    d.ellipse((380, 120, 620, 360), outline=(70, 75, 85), width=6)  # tacometro
    d.line((140, 240, 190, 175), fill=(220, 220, 220), width=4)
    d.line((500, 240, 450, 290), fill=(220, 220, 220), width=4)
    return im, d


def center(d, color, w=5):
    return dict(cx=320, cy=240, r=45, color=color, w=w)


def oil(d, c):  # lata de oleo com gota
    x, y, col = c['cx'], c['cy'], c['color']
    d.polygon([(x-45, y-5), (x-25, y-25), (x+25, y-25), (x+25, y+20), (x-35, y+20), (x-45, y+10)], outline=col, width=6)
    d.line((x-25, y-25, x-45, y-40), fill=col, width=6)
    d.line((x+25, y-10, x+50, y-35), fill=col, width=6)
    d.ellipse((x+38, y+8, x+58, y+34), outline=col, width=5)


def brake(d, c):  # (!) dentro de circulo com parenteses
    x, y, col = c['cx'], c['cy'], c['color']
    d.ellipse((x-35, y-35, x+35, y+35), outline=col, width=6)
    d.arc((x-58, y-45, x-28, y+45), 110, 250, fill=col, width=6)
    d.arc((x+28, y-45, x+58, y+45), -70, 70, fill=col, width=6)
    d.rectangle((x-4, y-20, x+4, y+5), fill=col)
    d.ellipse((x-5, y+12, x+5, y+22), fill=col)


def temp(d, c):  # termometro sobre ondas
    x, y, col = c['cx'], c['cy'], c['color']
    d.rounded_rectangle((x-8, y-45, x+8, y+10), radius=8, outline=col, width=6)
    d.ellipse((x-18, y+5, x+18, y+40), outline=col, width=6)
    for k in (0, 1):
        d.arc((x+14, y-25+k*22, x+54, y-5+k*22), 180, 360, fill=col, width=5)
        d.arc((x+34, y-25+k*22, x+74, y-5+k*22), 0, 180, fill=col, width=5)


def battery(d, c):
    x, y, col = c['cx'], c['cy'], c['color']
    d.rectangle((x-50, y-25, x+50, y+30), outline=col, width=6)
    d.rectangle((x-38, y-38, x-22, y-25), fill=col)
    d.rectangle((x+22, y-38, x+38, y-25), fill=col)
    d.line((x-35, y+2, x-15, y+2), fill=col, width=5)
    d.line((x+15, y+2, x+35, y+2), fill=col, width=5)
    d.line((x+25, y-8, x+25, y+12), fill=col, width=5)


def abs_(d, c):
    x, y, col = c['cx'], c['cy'], c['color']
    d.ellipse((x-38, y-38, x+38, y+38), outline=col, width=6)
    d.arc((x-62, y-48, x-30, y+48), 110, 250, fill=col, width=6)
    d.arc((x+30, y-48, x+62, y+48), -70, 70, fill=col, width=6)
    d.text((x, y), 'ABS', fill=col, font=font(26), anchor='mm')


def tpms(d, c):  # pneu em corte com (!)
    x, y, col = c['cx'], c['cy'], c['color']
    d.arc((x-50, y-45, x+50, y+45), 200, 340, fill=col, width=6)
    d.arc((x-50, y-45, x+50, y+45), 20, 160, fill=col, width=6)
    d.line((x-48, y+10, x-30, y+40), fill=col, width=6)
    d.line((x+48, y+10, x+30, y+40), fill=col, width=6)
    d.rectangle((x-4, y-20, x+4, y+8), fill=col)
    d.ellipse((x-5, y+14, x+5, y+24), fill=col)


SPECS = {
    'oleo.png': (oil, RED), 'freio.png': (brake, RED), 'temperatura.png': (temp, RED),
    'bateria.png': (battery, RED), 'abs.png': (abs_, AMBER), 'pneus.png': (tpms, AMBER),
}
for name, (fn, color) in SPECS.items():
    im, d = base()
    fn(d, center(d, color))
    d.rectangle((0, 0, W - 1, H - 1), outline=(40, 44, 52), width=2)
    im.save(OUT / name)

# imagem borrada/escura: painel com ruido e desfoque forte
im, d = base()
oil(d, center(d, RED))
im = im.filter(ImageFilter.GaussianBlur(28))
px = im.load()
for _ in range(9000):
    px[random.randrange(W), random.randrange(H)] = (random.randrange(60), random.randrange(60), random.randrange(60))
im = Image.eval(im, lambda v: int(v * 0.35))
im.save(OUT / 'borrada.png')
print(sorted(p.name for p in OUT.iterdir()))

