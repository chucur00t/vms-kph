import qrcode
from PIL import Image, ImageDraw, ImageFont

URL = "https://tapak.web.id"
OUT = "/home/ubuntu/vms-kph/qrcode_visitor.png"

qr = qrcode.QRCode(
    version=None,
    error_correction=qrcode.constants.ERROR_CORRECT_H,
    box_size=12,
    border=4,
)
qr.add_data(URL)
qr.make(fit=True)

img = qr.make_image(fill_color=(26, 67, 38), back_color="white").convert("RGB")

qr_size = img.size[0]
label_height = 80
total_height = qr_size + label_height
canvas = Image.new("RGB", (qr_size, total_height), "white")
canvas.paste(img, (0, label_height))

draw = ImageDraw.Draw(canvas)
font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
font_sub = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)

title = "UPT KPH WILAYAH SINTANG TIMUR"
sub = "Scan untuk Daftar Kunjungan"

# Center and draw title
tw = draw.textlength(title, font=font_title)
sw = draw.textlength(sub, font=font_sub)
draw.text(((qr_size - tw) // 2, 8), title, fill=(26, 67, 38), font=font_title)
draw.text(((qr_size - sw) // 2, 42), sub, fill=(80, 80, 80), font=font_sub)

# Separator line
draw.line([(40, label_height - 2), (qr_size - 40, label_height - 2)], fill=(26, 67, 38), width=1)

canvas.save(OUT)
print(f"✅ QR Code → {OUT} ({canvas.size[0]}x{canvas.size[1]})")
