#!/usr/bin/env python3
"""L4D2 Mod Manager entry point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from l4d2_manager.core import ModManager


def main() -> int:
    parser = argparse.ArgumentParser(description="L4D2 Mod Manager (求生之路2 模组管理器)")
    parser.add_argument("--data-dir", default=None, help="仓库/配置数据目录（默认 manager/data）")
    parser.add_argument("--game-root", default=None, help="left4dead2 目录")
    parser.add_argument("--pack-root", default=None, help="整合包目录（用于导入按钮默认路径）")
    parser.add_argument("--import-pack", action="store_true", help="启动时导入 --pack-root / 自动检测的整合包")
    parser.add_argument("--version", action="store_true", help="显示版本")
    args = parser.parse_args()

    if args.version:
        print("L4D2 Mod Manager 1.0.0")
        return 0

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("缺少 PySide6，请先运行: pip install -r requirements.txt", file=sys.stderr)
        return 2

    manager = ModManager(data_dir=args.data_dir)
    if args.game_root:
        manager.config.set_game_root(args.game_root)
        manager.refresh()
    if args.pack_root:
        manager.config.set_pack_root(args.pack_root)
    if args.import_pack:
        pack = args.pack_root or (str(manager.config.pack_root) if manager.config.pack_root else None)
        if not pack or not Path(pack).is_dir():
            print("未找到整合包目录，请使用 --pack-root 指定", file=sys.stderr)
            return 2
        res = manager.import_pack(pack, progress=None)
        print(f"导入完成: {res}")

    from l4d2_manager.gui import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("L4D2 Mod Manager")
    win = MainWindow(manager)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
