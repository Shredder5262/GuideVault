"""Create a deterministic release image from the existing GuideVault wordmark."""
from pathlib import Path
import argparse
import re
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / 'src/Guidevault.Web/wwwroot/assets/guidevault-wordmark.png'
SIZE = (1200, 628)
TAG = re.compile(r'v?(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\Z')


def font(size, bold=False):
    names = ['DejaVuSans-Bold.ttf', 'C:/Windows/Fonts/segoeuib.ttf'] if bold else ['DejaVuSans.ttf', 'C:/Windows/Fonts/segoeui.ttf']
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    raise RuntimeError('A supported banner font was not found.')


def generate_banner(tag, output):
    if not TAG.fullmatch(tag):
        raise ValueError('Banner requires a numeric stable release tag.')
    version = 'v' + tag.removeprefix('v')
    # Work at 2x for crisp text and linework after resampling.
    w, h = (v * 2 for v in SIZE)
    # Brand palette: near-black navy with a diffuse blue center glow.
    canvas = Image.new('RGB', (600, 314))
    pixels = canvas.load()
    for y in range(314):
        for x in range(600):
            glow = max(0, 1 - (((x-300)/420)**2 + ((y-143)/240)**2)**0.5)
            glow = glow ** 1.8
            pixels[x, y] = (int(6+6*glow), int(13+25*glow), int(26+59*glow))
    canvas = canvas.resize((w, h), Image.Resampling.BICUBIC).convert('RGBA')
    d = ImageDraw.Draw(canvas, 'RGBA')
    # Subtle angled framing, outside the logo's reading area.
    for i in range(4):
        offset = 36*i
        d.line([(0, 112+offset), (390+offset, 0)], fill=(51,124,207,35), width=2)
        d.line([(w, h-112-offset), (w-390-offset,h)], fill=(51,124,207,35), width=2)
    d.rounded_rectangle((42,42,w-42,h-42), radius=40, outline=(69,134,209,145), width=2)
    # Existing wordmark: trim transparent padding, preserve the exact proportions.
    with Image.open(LOGO) as im:
        logo = im.convert('RGBA')
    bounds = logo.getchannel('A').getbbox()
    if not bounds:
        raise RuntimeError('GuideVault wordmark is empty.')
    logo = logo.crop(bounds)
    width = 2040
    logo = logo.resize((width, round(logo.height*width/logo.width)), Image.Resampling.LANCZOS)
    canvas.alpha_composite(logo, ((w-logo.width)//2, 342-logo.height//2))
    d = ImageDraw.Draw(canvas)
    d.line((w//2-110, 565, w//2+110, 565), fill=(70,171,255), width=6)
    # Only essential copy; the release post carries the release notes.
    vf = font(120, True)
    while d.textlength(version, font=vf) > w-300:
        vf = font(vf.size-6, True)
    d.text((w//2, 713), version, font=vf, anchor='mm', fill='#F1F6FF')
    d.text((w//2, 850), 'NOW AVAILABLE', font=font(48, True), anchor='mm', fill='#8BC5FF')
    d.text((w//2, 1058), 'guidevault.net', font=font(48), anchor='mm', fill='#C4D5E9')
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert('RGB').resize(SIZE, Image.Resampling.LANCZOS).save(output, 'PNG', optimize=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('--output', default='guidevault-release-banner.png')
    args = parser.parse_args()
    print(generate_banner(args.tag, args.output))
