"""player2-ai standalone FastAPI entry point."""
import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PLAYER2_DATA_DIR", BASE_DIR / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)

from routes.game_companion import router as game_router

app = FastAPI(title="player2-ai")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(game_router)


@app.get("/")
@app.get("/game")
async def game_page():
    return FileResponse(BASE_DIR / "static" / "game.html")
