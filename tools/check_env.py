"""环境检查脚本 —— 验证 PyQt5 和宠物窗口是否能正常创建"""

import sys
import os
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    try:
        print("step1: imports...")
        from PyQt5.QtWidgets import QApplication
        from PyQt5.QtCore import Qt

        print("step2: app...")
        app = QApplication(sys.argv)

        print("step3: PetWindow...")
        from pet_window import PetWindow

        print("step4: creating...")
        pet = PetWindow()
        print(f"窗口: {pet.width()}x{pet.height()}")

        print("step5: done ✅ — 环境正常")
        pet.close()
    except Exception:
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
