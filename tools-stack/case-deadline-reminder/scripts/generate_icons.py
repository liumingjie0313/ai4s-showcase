#!/usr/bin/env python3
"""生成 CaseDeadlineReminder 应用图标与界面线性图标（可重复运行）。

用法（在项目根目录）：
    .venv/bin/python scripts/generate_icons.py

产物：
    assets/app.png                 1024×1024 高清主图标（透明圆角外）
    assets/app.ico                 Windows 多尺寸图标（16–256）
    assets/app.icns                macOS 应用图标（iconutil 生成，失败时回退 Pillow）
    assets/icons/*.svg             界面线性图标（currentColor，随主题着色）

设计说明：
    - 图形：圆角日历外框 + 简洁时钟/提醒节点（极简几何，无天平/法槌等复杂装饰）；
    - 配色：浅银白微渐变圆角底座 + 司法蓝 #2563EB 主体 + 暖琥珀 #F59E0B 提醒圆点。
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICONS = ASSETS / "icons"

# 品牌与设计 Token
BLUE = (37, 99, 235, 255)        # #2563EB 司法蓝
BLUE_DARK = (29, 78, 216, 255)   # #1D4ED8
AMBER = (245, 158, 11, 255)      # #F59E0B 暖琥珀
BASE_TOP = (255, 255, 255)
BASE_BOTTOM = (231, 236, 243)
BASE_BORDER = (211, 218, 229, 255)


def _rrect_mask(size: int, box: tuple[int, int, int, int], radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    return mask


def _vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    grad = Image.new("RGBA", (1, size))
    px = grad.load()
    for y in range(size):
        t = y / max(1, size - 1)
        px[0, y] = (
            round(top[0] + (bottom[0] - top[0]) * t),
            round(top[1] + (bottom[1] - top[1]) * t),
            round(top[2] + (bottom[2] - top[2]) * t),
            255,
        )
    return grad.resize((size, size))


def _round_line(draw: ImageDraw.ImageDraw, p1: tuple[float, float], p2: tuple[float, float], width: int, fill) -> None:
    draw.line([p1, p2], fill=fill, width=width)
    r = width / 2
    for x, y in (p1, p2):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)


def render_master(scale: int = 2) -> Image.Image:
    """按 1024 设计稿绘制主图标，默认 2 倍超采样后缩小。"""
    S = 1024 * scale
    k = S / 1024.0

    def v(x: float) -> float:
        return x * k

    # ---------- 底座（轻微投影，保持原生桌面质感） ----------
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([v(72), v(86), v(952), v(966)], radius=v(212), fill=(15, 23, 42, 46))
    shadow = shadow.filter(ImageFilter.GaussianBlur(v(22)))

    base_box = (int(v(60)), int(v(54)), int(v(964)), int(v(958)))
    base_mask = _rrect_mask(S, base_box, int(v(212)))
    base_layer = _vertical_gradient(S, BASE_TOP, BASE_BOTTOM)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.alpha_composite(shadow)
    base_rgba = base_layer.copy()
    base_rgba.putalpha(base_mask)
    img.alpha_composite(base_rgba)

    draw = ImageDraw.Draw(img)
    # 外描边 + 顶部内高光，模拟轻盈的原生卡片边缘
    draw.rounded_rectangle(base_box, radius=int(v(212)), outline=BASE_BORDER, width=max(2, int(v(4))))
    draw.rounded_rectangle(
        (int(v(76)), int(v(70)), int(v(948)), int(v(942))),
        radius=int(v(198)),
        outline=(255, 255, 255, 170),
        width=max(1, int(v(2))),
    )

    # ---------- 日历外框 ----------
    cal_box = (int(v(238)), int(v(282)), int(v(786)), int(v(806)))
    cal_radius = int(v(66))
    cal_mask = _rrect_mask(S, cal_box, cal_radius)

    # 蓝色顶栏（用日历圆角裁剪，底边保持平直）
    header = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(header).rectangle(
        [cal_box[0], cal_box[1], cal_box[2], int(v(436))], fill=BLUE
    )
    header.putalpha(Image.composite(header.getchannel("A"), Image.new("L", (S, S), 0), cal_mask))
    img.alpha_composite(header)

    draw = ImageDraw.Draw(img)
    # 日历主体描边（圆角矩形）
    stroke = int(v(34))
    draw.rounded_rectangle(cal_box, radius=cal_radius, outline=BLUE, width=stroke)

    # 顶栏与内容区之间的细分隔线（白色半透明，增加层次）
    draw.line(
        [(cal_box[0] + stroke // 2, int(v(436))), (cal_box[2] - stroke // 2, int(v(436)))],
        fill=(255, 255, 255, 72),
        width=max(1, int(v(4))),
    )

    # 装订环（两个短竖条，压在顶栏上方）
    ring_w = int(v(34))
    for cx in (int(v(372)), int(v(652))):
        _round_line(draw, (cx, v(214)), (cx, v(342)), ring_w, BLUE_DARK)

    # ---------- 时钟（简洁圆环 + 两根指针） ----------
    cx, cy, cr = v(512), v(614), v(122)
    clock_w = int(v(34))
    draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], outline=BLUE, width=clock_w)
    _round_line(draw, (cx, cy), (cx, cy - v(70)), clock_w, BLUE)
    _round_line(draw, (cx, cy), (cx + v(58), cy + v(18)), clock_w, BLUE)
    # 中心节点
    dot_r = clock_w * 0.68
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=BLUE)

    # ---------- 右上角暖琥珀提醒圆点（白色描边隔离） ----------
    ax, ay, ar = v(774), v(278), v(46)
    ring = v(16)
    draw.ellipse([ax - ar - ring, ay - ar - ring, ax + ar + ring, ay + ar + ring], fill=(255, 255, 255, 255))
    draw.ellipse([ax - ar, ay - ar, ax + ar, ay + ar], fill=AMBER)

    return img.resize((1024, 1024), Image.LANCZOS)


SVG_ICONS: dict[str, str] = {
    "upload": (
        '<path d="M12 15.5V4.5"/>'
        '<path d="m6.8 9.6 5.2-5.2 5.2 5.2"/>'
        '<path d="M4 16.2v1.9A1.9 1.9 0 0 0 5.9 20h12.2a1.9 1.9 0 0 0 1.9-1.9v-1.9"/>'
    ),
    "import-check": (
        '<rect x="5" y="4.8" width="14" height="15.7" rx="2.6"/>'
        '<path d="M9 4.8V3.9A1.3 1.3 0 0 1 10.3 2.6h3.4A1.3 1.3 0 0 1 15 3.9v.9"/>'
        '<path d="m8.8 12.7 2.3 2.3 4.1-4.3"/>'
    ),
    "board": (
        '<rect x="3.8" y="4.6" width="4.9" height="14.8" rx="1.6"/>'
        '<rect x="9.6" y="4.6" width="4.9" height="10.2" rx="1.6"/>'
        '<rect x="15.4" y="4.6" width="4.8" height="12.6" rx="1.6"/>'
    ),
    "settings": (
        '<path d="M4 7h7.8M17 7h3M4 12h3M11 12h9M4 17h7.8M17 17h3"/>'
        '<circle cx="14.9" cy="7" r="2.1"/>'
        '<circle cx="9" cy="12" r="2.1"/>'
        '<circle cx="14.9" cy="17" r="2.1"/>'
    ),
    "delete": '<path d="M6.2 6.2 17.8 17.8M17.8 6.2 6.2 17.8"/>',
    "clear": (
        '<path d="M4 7h16"/>'
        '<path d="M9.4 7V5.3A1.3 1.3 0 0 1 10.7 4h2.6a1.3 1.3 0 0 1 1.3 1.3V7"/>'
        '<path d="m6.5 7 .9 11.1A1.5 1.5 0 0 0 8.9 19.5h6.2a1.5 1.5 0 0 0 1.5-1.4L17.5 7"/>'
        '<path d="M10.2 11v4.4M13.8 11v4.4"/>'
    ),
    "search": (
        '<circle cx="10.8" cy="10.8" r="6.3"/>'
        '<path d="m15.6 15.6 4.4 4.4"/>'
    ),
    "calendar": (
        '<rect x="3.8" y="5.2" width="16.4" height="15.2" rx="2.6"/>'
        '<path d="M3.8 10h16.4"/>'
        '<path d="M8 3.2v4M16 3.2v4"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="8.4"/>'
        '<path d="M12 7.4V12l3.1 1.9"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2.8v2.1M12 19.1v2.1M2.8 12h2.1M19.1 12h2.1"/>'
        '<path d="m5.5 5.5 1.5 1.5M17 17l1.5 1.5M18.5 5.5 17 7M7 17l-1.5 1.5"/>'
    ),
    "moon": '<path d="M20.4 14.4A8.6 8.6 0 0 1 9.6 3.6a8.6 8.6 0 1 0 10.8 10.8Z"/>',
    "tray": (
        '<rect x="4" y="5.6" width="16" height="14.2" rx="2.6"/>'
        '<path d="M4 10.1h16"/>'
        '<path d="M8 3.6v3.4M16 3.6v3.4"/>'
        '<circle cx="12" cy="14.8" r="2.7"/>'
        '<path d="M12 13.5v1.4l1 .6"/>'
    ),
    "check": '<path d="m5.2 12.6 4.3 4.3 9.3-10"/>',
    "chevron-left": '<path d="m14.5 5.5-6.5 6.5 6.5 6.5"/>',
    "chevron-right": '<path d="m9.5 5.5 6.5 6.5-6.5 6.5"/>',
    "chevron-down": '<path d="m5.5 9.5 6.5 6.5 6.5-6.5"/>',
    "eye": (
        '<path d="M2.8 12s3.4-6 9.2-6 9.2 6 9.2 6-3.4 6-9.2 6-9.2-6-9.2-6Z"/>'
        '<circle cx="12" cy="12" r="2.6"/>'
    ),
    "copy": (
        '<rect x="8.6" y="8.6" width="11.2" height="11.2" rx="2.4"/>'
        '<path d="M15.4 8.6V6.8a2.4 2.4 0 0 0-2.4-2.4H6.6a2.4 2.4 0 0 0-2.4 2.4v6.4a2.4 2.4 0 0 0 2.4 2.4h1.8"/>'
    ),
    "open-external": (
        '<path d="M13.6 4.4h6v6"/>'
        '<path d="M19.6 4.4 10.8 13.2"/>'
        '<path d="M18.4 14.2v3.6a2.2 2.2 0 0 1-2.2 2.2H6.2A2.2 2.2 0 0 1 4 17.8V7.8a2.2 2.2 0 0 1 2.2-2.2h3.6"/>'
    ),
}


def write_svgs() -> None:
    ICONS.mkdir(parents=True, exist_ok=True)
    for name, body in SVG_ICONS.items():
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="1.5" '
            'stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>\n"
        )
        (ICONS / f"{name}.svg").write_text(svg, encoding="utf-8")
    # 复选框选中态专用（固定白色，绘制在强调色底上）
    white_check = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
        'fill="none" stroke="#FFFFFF" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{SVG_ICONS['check']}</svg>\n"
    )
    (ICONS / "check-white.svg").write_text(white_check, encoding="utf-8")
    # 深色强调色底上的勾选图标（雾蓝底 + 深蓝勾）
    dark_check = white_check.replace('stroke="#FFFFFF"', 'stroke="#062E6F"')
    (ICONS / "check-dark.svg").write_text(dark_check, encoding="utf-8")
    # 日期输入框右侧日历图标：按浅 / 深主题预着色，供 QSS down-arrow 使用
    for suffix, color in (("light", "#444746"), ("dark", "#C4C7C5")):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="' + color + '" stroke-width="1.5" '
            'stroke-linecap="round" stroke-linejoin="round">'
            f"{SVG_ICONS['calendar']}</svg>\n"
        )
        (ICONS / f"calendar-{suffix}.svg").write_text(svg, encoding="utf-8")


def export_app_icons(master: Image.Image) -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    png_path = ASSETS / "app.png"
    master.save(png_path, format="PNG")

    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    master.save(ASSETS / "app.ico", format="ICO", sizes=[(s, s) for s in ico_sizes])

    # macOS .icns：优先 iconutil（完整尺寸），不可用时回退 Pillow 直接写出
    icns_path = ASSETS / "app.icns"
    made = False
    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory(prefix="cdr-iconset-") as tmp:
            iconset = Path(tmp) / "app.iconset"
            iconset.mkdir()
            specs = [
                (16, "icon_16x16.png"),
                (32, "icon_16x16@2x.png"),
                (32, "icon_32x32.png"),
                (64, "icon_32x32@2x.png"),
                (128, "icon_128x128.png"),
                (256, "icon_128x128@2x.png"),
                (256, "icon_256x256.png"),
                (512, "icon_256x256@2x.png"),
                (512, "icon_512x512.png"),
                (1024, "icon_512x512@2x.png"),
            ]
            for size, filename in specs:
                master.resize((size, size), Image.LANCZOS).save(iconset / filename, format="PNG")
            proc = subprocess.run(
                ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
                capture_output=True,
                text=True,
            )
            made = proc.returncode == 0 and icns_path.exists()
    if not made:
        try:
            master.save(icns_path, format="ICNS")
        except Exception:  # noqa: BLE001
            master.resize((512, 512), Image.LANCZOS).save(icns_path, format="ICNS")


def main() -> int:
    master = render_master()
    export_app_icons(master)
    write_svgs()
    print("已生成：")
    for path in sorted(ASSETS.rglob("*")):
        if path.is_file() and path.parent.name in ("assets", "icons"):
            print(f"  {path.relative_to(ROOT)}  ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
