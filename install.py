"""One-command installer to mount player2-ai into an existing FastAPI project."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    if len(sys.argv) < 2:
        print("用法: python install.py <你的宿主 FastAPI 项目路径>")
        sys.exit(1)
    target = Path(sys.argv[1]).expanduser().resolve()
    if not target.is_dir():
        print(f"目标目录不存在: {target}")
        sys.exit(1)

    (target / "routes").mkdir(parents=True, exist_ok=True)
    (target / "static").mkdir(parents=True, exist_ok=True)

    shutil.copy2(ROOT / "routes" / "game_companion.py", target / "routes" / "game_companion.py")
    shutil.copy2(ROOT / "static" / "game.html", target / "static" / "game.html")

    print("✓ 已复制 routes/game_companion.py 与 static/game.html")
    print("\n最后一步：在你的宿主 main.py 中挂上路由即可：")
    print("  from routes.game_companion import router as player2_router")
    print("  app.include_router(player2_router)")


if __name__ == "__main__":
    main()
