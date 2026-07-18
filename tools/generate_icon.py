"""从 resources/body.png 生成多尺寸 resources/icon.ico（构建时运行一次）"""
import os
import sys

def generate_icon():
    # 将项目根目录加入 sys.path
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)

    from PIL import Image
    from utils import resource_path

    body_path = resource_path("resources/body.png")
    ico_path = resource_path("resources/icon.ico")

    img = Image.open(body_path)
    if img.mode != "RGBA":
        img = img.convert("RGBA")

    # 标准 Windows 图标尺寸
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

    img.save(ico_path, format="ICO", sizes=sizes)
    print(f"✓ 生成 {ico_path}")
    print(f"  尺寸: {', '.join(f'{w}×{h}' for w, h in sizes)}")


if __name__ == "__main__":
    generate_icon()
