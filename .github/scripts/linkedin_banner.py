"""Create a reusable GuideVault logo wallpaper for stable release posts."""
from pathlib import Path
import argparse
import re
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / 'src/Guidevault.Web/wwwroot/assets/guidevault-wordmark.png'
SIZE = (1200, 628)
TAG = re.compile(r'v?(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\Z')


def generate_banner(tag, output):
    # Retain the existing call/CLI contract and stable-tag validation. The tag
    # deliberately never becomes part of the artwork or PNG metadata.
    if not TAG.fullmatch(tag):
        raise ValueError('Banner requires a numeric stable release tag.')
    w, h = (v * 2 for v in SIZE)
    # Dark navy with diffuse center lighting and restrained diagonal blue bands.
    canvas = Image.new('RGB', (600, 314))
    pixels = canvas.load()
    for y in range(314):
        for x in range(600):
            glow = max(0, 1 - (((x-315)/365)**2 + ((y-157)/205)**2)**0.5) ** 1.55
            band = max(0, 1 - abs(x + 1.55*y - 550)/240) ** 2
            pixels[x, y] = (int(5+9*glow+3*band), int(10+25*glow+12*band), int(22+58*glow+29*band))
    canvas = canvas.resize((w, h), Image.Resampling.BICUBIC).convert('RGBA')
    # Alpha-composite decorative strokes instead of allowing them to obscure the logo.
    accents = Image.new('RGBA', (w, h))
    d = ImageDraw.Draw(accents)
    for i, alpha in enumerate((16, 34, 70, 35, 17)):
        offset = 38*i
        d.line([(0, 270+offset), (620+offset, 0)], fill=(38,132,254,alpha), width=3)
        d.line([(w, h-270-offset), (w-620-offset,h)], fill=(38,132,254,alpha), width=3)
    canvas = Image.alpha_composite(canvas, accents)
    with Image.open(LOGO) as im:
        logo = im.convert('RGBA')
    bounds = logo.getchannel('A').getbbox()
    if not bounds:
        raise RuntimeError('GuideVault wordmark is empty.')
    logo = logo.crop(bounds)
    width = 2040
    logo = logo.resize((width, round(logo.height*width/logo.width)), Image.Resampling.LANCZOS)
    x, y = (w-logo.width)//2, (h-logo.height)//2
    # Soft shadow, preserving the original wordmark without changing its colors.
    mask = Image.new('L', (w,h))
    mask.paste(logo.getchannel('A'), (x,y+16))
    shadow = Image.new('RGBA', (w,h), (0,0,0,0))
    shadow.putalpha(mask.filter(ImageFilter.GaussianBlur(22)).point(lambda a: int(a*.6)))
    canvas = Image.alpha_composite(canvas, shadow)
    canvas.alpha_composite(logo, (x,y))
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS).save(output, 'PNG', optimize=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag', help='Numeric stable release tag; artwork is identical for every tag.')
    parser.add_argument('--output', default='guidevault-release-banner.png')
    args = parser.parse_args()
    print(generate_banner(args.tag, args.output))
