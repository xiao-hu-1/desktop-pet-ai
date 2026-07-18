"""一键打包：python build.py → dist/DesktopPet.exe

依赖: pip install pyinstaller

注意：embed_service/ 作为独立目录打包，运行时由 main.py 的 start_embed_service() 拉起。
"""

import os
import sys
import subprocess


def build():
    python_dir = os.path.dirname(sys.executable)
    pyi = os.path.join(python_dir, "Scripts", "pyinstaller.exe")
    if not os.path.exists(pyi):
        pyi = "pyinstaller"  # fallback to PATH

    project_dir = os.path.dirname(os.path.abspath(__file__))
    resources_dir = os.path.join(project_dir, "resources")
    sep = ";"  # Windows path separator for --add-data

    cmd = [
        pyi,
        "--onefile",
        "--windowed",
        "--clean",
        "--name", "DesktopPet",
        "--icon", os.path.join(resources_dir, "icon.ico"),
        # 图片资源
        "--add-data", f"{os.path.join(resources_dir, 'body.png')}{sep}resources",
        "--add-data", f"{os.path.join(resources_dir, 'lid-left.png')}{sep}resources",
        "--add-data", f"{os.path.join(resources_dir, 'lid-right.png')}{sep}resources",
        "--add-data", f"{os.path.join(resources_dir, 'mask-left.png')}{sep}resources",
        "--add-data", f"{os.path.join(resources_dir, 'mask-right.png')}{sep}resources",
        "--add-data", f"{os.path.join(resources_dir, 'icon.ico')}{sep}resources",
        # 记忆模块（纯 Python，打包进 exe）
        "--hidden-import", "short_memory",
        "--hidden-import", "long_memory",
        # PyQt5
        "--hidden-import", "PyQt5.QtCore",
        "--hidden-import", "PyQt5.QtGui",
        "--hidden-import", "PyQt5.QtWidgets",
        # requests (确保不被 tree-shaking 移除)
        "--hidden-import", "requests",
        # 嵌入服务目录（整体打包）
        "--add-data", f"{os.path.join(project_dir, 'embed_service')}{sep}embed_service",
        # 入口
        os.path.join(project_dir, "main.py"),
    ]

    print("=" * 60)
    print("PyInstaller 打包中…")
    print(f"  输出: {os.path.join(project_dir, 'dist', 'DesktopPet.exe')}")
    print("=" * 60)

    subprocess.run(cmd, check=True, cwd=project_dir)

    print()
    print("✓ 打包完成！")
    print(f"  {os.path.join(project_dir, 'dist', 'DesktopPet.exe')}")
    print()
    print("注意：embed_service/venv/ 不会打包进 exe，需要单独部署。")


if __name__ == "__main__":
    build()
