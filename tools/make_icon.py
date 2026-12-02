"""Draw an app icon (rounded square + one character) and convert it to .icns with iconutil.
usage: python3 make_icon.py OUT.icns CHAR "#topcolor" "#bottomcolor" """
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

out, ch, c1, c2 = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
S = 1024
rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
grad = Image.new("RGB", (1, S))
for y in range(S):
    t = y / (S - 1)
    grad.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(rgb(c1), rgb(c2))))
grad = grad.resize((S, S))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((100, 100, S - 100, S - 100), radius=185, fill=255)
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
img.paste(grad, (0, 0), mask)
font = None
for path in ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
             "/System/Library/Fonts/Hiragino Sans GB.ttc"):
    try:
        font = ImageFont.truetype(path, 560, index=0)
        break
    except OSError:
        pass
d = ImageDraw.Draw(img)
box = d.textbbox((0, 0), ch, font=font)
d.text(((S - (box[2] - box[0])) / 2 - box[0], (S - (box[3] - box[1])) / 2 - box[1] - 10), ch, font=font, fill="white")
with tempfile.TemporaryDirectory() as tmp:
    iconset = os.path.join(tmp, "icon.iconset")
    os.makedirs(iconset)
    for s in (16, 32, 128, 256, 512):
        img.resize((s, s), Image.LANCZOS).save(os.path.join(iconset, "icon_%dx%d.png" % (s, s)))
        img.resize((2 * s, 2 * s), Image.LANCZOS).save(os.path.join(iconset, "icon_%dx%d@2x.png" % (s, s)))
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
