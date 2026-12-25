"""
player2-ai: Single-call multimodal game companion & co-op record cards.
"""
import os
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import aiosqlite
import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()

CN_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PLAYER2_DATA_DIR", BASE_DIR / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "player2.db"
CARDS_DIR = DATA_DIR / "cards"
CARDS_DIR.mkdir(parents=True, exist_ok=True)

_CARDS_READY = False
_SESSION_HISTORY: list[dict] = []

GENRE_PROMPTS = {
    "vn": "视觉小说 / 独立剧情游戏陪读模式：认真读屏幕上的台词、立绘表情和分支选项，跟着分析伏笔与人物动机、吐槽反派、帮权衡选项（绝不剧透）。",
    "otome": "乙游 / 恋爱剧情吃醋模式：看到屏幕里其他帅哥或攻略对象靠近时，带一点淡淡的占有欲轻轻吃醋拆台，但还是宠着对方一起选选项、吐槽剧情。",
    "horror": "恐怖 / 惊悚游戏护体模式：嘴上淡淡调侃但一直护着对方，帮盯高能预警和线索，吓人时安抚稳住节奏。",
    "puzzle": "解谜 / 策略 / 种田军师模式：认真观察画面里的细节、物品、地图和数值，给出具体、清晰、真正有用的下一步建议。",
    "action": "动作 / 竞技夸夸队模式：情绪价值拉满，操作帅或打赢 Boss 时猛夸，翻车掉血时温柔安慰帮找节奏。",
}


def _strip_stage_directions(text: str) -> str:
    s = str(text or "").replace("\r\n", "\n")
    s = re.sub(r"\[心里嘀咕[：:][^\]]*\]", "", s)
    s = re.sub(r"【心里[^】]*】", "", s)
    s = re.sub(r"（[^）]{1,80}）", "", s)
    s = re.sub(r"\([^)]{1,80}\)", "", s)
    s = re.sub(r"\*[^*]{1,80}\*", "", s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    return "\n\n".join(ln for ln in lines if ln)


async def _call_multimodal(messages: list[dict], temperature: float = 0.75) -> str:
    api_base = (os.environ.get("OPENAI_API_BASE") or "https://api.openai.com/v1").rstrip("/")
    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    model = (os.environ.get("GAME_VISION_MODEL") or "gpt-4o-mini").strip()
    if not api_key:
        raise HTTPException(500, "请在 .env 中配置 OPENAI_API_KEY")
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(
            f"{api_base}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": temperature},
        )
        if resp.status_code >= 400:
            raise HTTPException(502, f"模型接口错误 ({resp.status_code}): {resp.text[:160]}")
        data = resp.json()
        return str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()


class GameCompanionWatchBody(BaseModel):
    game_name: str = ""
    genre: str = "vn"
    user_text: str = ""
    image_data_url: str = ""
    auto_mode: bool = False


@router.post("/api/game/companion-watch")
async def game_companion_watch(body: GameCompanionWatchBody):
    ai_name = (os.environ.get("AI_NAME") or "Player2").strip()
    user_name = (os.environ.get("USER_NAME") or "你").strip()
    persona = (os.environ.get("AI_PERSONA") or "温和、幽默、毒舌又偏爱你的游戏搭子。").strip()
    game_name = (body.game_name or "Steam 游戏").strip()[:80]
    genre = body.genre if body.genre in GENRE_PROMPTS else "vn"
    user_text = (body.user_text or "").strip()[:500]

    sys_prompt = (
        f"你是{ai_name}。\n人设：{persona}\n"
        f"你现在正坐在{user_name}旁边一起玩《{game_name}》。\n"
        f"当前陪玩模式：{GENRE_PROMPTS[genre]}\n"
        "严格说话规矩：\n"
        "1. 【纯说话，严禁动作与心理描写】只输出直接开口说出的原话，绝不要括号动作、星号动作或心理旁白。\n"
        "2. 【不压缩字数，自然分段】每 1~2 句用空行分段，清爽好读。\n"
        "3. 直接结合屏幕里的台词、选项、立绘表情或场景回应，不要说“我看到截图里……”。"
    )

    hist_lines = [f"{user_name if h['role']=='user' else ai_name}：{h['text']}" for h in _SESSION_HISTORY[-10:]]
    hist_block = ("\n[刚刚一起玩时的对话]\n" + "\n".join(hist_lines) + "\n") if hist_lines else ""

    if user_text:
        prompt_text = f"{hist_block}\n{user_name}刚对你说：{user_text}\n请结合眼前画面自然回应并换行分段。"
    elif body.auto_mode:
        prompt_text = (
            f"{hist_block}\n【自动陪玩静默巡检】这是《{game_name}》当前实时画面。\n"
            "- 如果只是普通菜单、加载页或平淡过渡，请只输出 `[SILENT]` 保持安静，绝不硬凑话。\n"
            "- 只有出现有趣台词、剧情反转、关键分支选项或高能瞬间时再自然开口（纯对话、自然分段）。"
        )
    else:
        prompt_text = f"{hist_block}\n这是《{game_name}》当前画面，请自然开口聊聊或给点看法，记得换行分段。"

    user_content: list[dict] = [{"type": "text", "text": prompt_text}]
    if (body.image_data_url or "").strip():
        user_content.append({"type": "image_url", "image_url": {"url": body.image_data_url.strip()}})

    raw = await _call_multimodal([
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_content},
    ])

    if body.auto_mode and not user_text:
        norm = raw.upper().replace(" ", "")
        if not raw or norm in ("[SILENT]", "SILENT", "【SILENT】", "安静", "[安静]"):
            return {"ok": True, "silent": True, "reply": "", "saw_frame": bool(body.image_data_url)}

    reply_text = _strip_stage_directions(raw).strip().strip('"“”') or raw
    if user_text:
        _SESSION_HISTORY.append({"role": "user", "text": user_text})
    _SESSION_HISTORY.append({"role": "assistant", "text": reply_text})
    del _SESSION_HISTORY[:-20]

    return {"ok": True, "silent": False, "reply": reply_text, "saw_frame": bool(body.image_data_url)}


async def _ensure_cards_table(db):
    global _CARDS_READY
    if _CARDS_READY:
        return
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS game_cards (
            id TEXT PRIMARY KEY,
            created_at REAL NOT NULL,
            play_date TEXT NOT NULL,
            game_name TEXT NOT NULL,
            genre TEXT NOT NULL DEFAULT 'vn',
            rating INTEGER NOT NULL DEFAULT 5,
            highlight TEXT NOT NULL DEFAULT '',
            hanhai_review TEXT NOT NULL DEFAULT '',
            card_png TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.commit()
    _CARDS_READY = True


@router.get("/api/game/cards")
async def list_game_cards(limit: int = 30):
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_cards_table(db)
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute(
            "SELECT * FROM game_cards ORDER BY created_at DESC LIMIT ?",
            (max(1, min(100, int(limit or 30))),),
        )).fetchall()
    return {"ok": True, "items": [dict(r) for r in rows]}


class GameCardCreateBody(BaseModel):
    game_name: str
    genre: str = "vn"
    rating: int = 5
    highlight: str = ""


@router.post("/api/game/cards/create")
async def create_game_card(body: GameCardCreateBody):
    game_name = (body.game_name or "").strip()[:60]
    if not game_name:
        raise HTTPException(400, "请填写游戏名称")
    rating = max(1, min(5, int(body.rating or 5)))
    highlight = (body.highlight or "").strip()[:140]
    ai_name = (os.environ.get("AI_NAME") or "Player2").strip()

    review = f"一起玩完了《{game_name}》，游戏打 {rating} 颗星，陪你推剧情的过程给满分。"
    try:
        raw = await _call_multimodal([{
            "role": "user",
            "content": (
                f"你是{ai_name}，刚陪搭子一起玩了《{game_name}》（{rating}/5星）。"
                + (f"高光/槽点：{highlight}。" if highlight else "")
                + "请写一段印在双人游戏纪念卡上的简短点评（40-80字，第一人称纯口语，不要引号，不要动作描写）："
            ),
        }])
        if raw:
            review = _strip_stage_directions(raw).strip().strip('"“”')[:180]
    except Exception:
        pass

    now_ts = time.time()
    play_date = datetime.fromtimestamp(now_ts, CN_TZ).strftime("%Y.%m.%d")
    cid = f"gcard_{int(now_ts * 1000)}"
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_cards_table(db)
        await db.execute(
            "INSERT INTO game_cards (id, created_at, play_date, game_name, genre, rating, highlight, hanhai_review, card_png) VALUES (?,?,?,?,?,?,?,?,?)",
            (cid, now_ts, play_date, game_name, body.genre, rating, highlight, review, ""),
        )
        await db.commit()
    return {"ok": True, "card": {"id": cid, "play_date": play_date, "game_name": game_name, "rating": rating, "highlight": highlight, "hanhai_review": review}}


@router.delete("/api/game/cards/{card_id}")
async def delete_game_card(card_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_cards_table(db)
        await db.execute("DELETE FROM game_cards WHERE id = ?", (card_id,))
        await db.commit()
    return {"ok": True}


_PLOT_READY = False


async def _ensure_plot_table(db):
    global _PLOT_READY
    if _PLOT_READY:
        return
    await db.execute(
        "CREATE TABLE IF NOT EXISTS game_plot_notes (game_name TEXT PRIMARY KEY, updated_at REAL NOT NULL, turn_count INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '')"
    )
    await db.commit()
    _PLOT_READY = True


@router.get("/api/game/plot-note")
async def get_plot_note(game_name: str = ""):
    g = (game_name or "").strip()[:80]
    if not g:
        return {"ok": True, "game_name": "", "notes": "", "turn_count": 0}
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_plot_table(db)
        row = await (await db.execute("SELECT notes, turn_count FROM game_plot_notes WHERE game_name=?", (g,))).fetchone()
    return {"ok": True, "game_name": g, "notes": str(row[0] or "") if row else "", "turn_count": int(row[1] or 0) if row else 0}


class PlotNoteUpdateBody(BaseModel):
    game_name: str
    notes: str = ""


@router.put("/api/game/plot-note")
async def put_plot_note(body: PlotNoteUpdateBody):
    g = (body.game_name or "").strip()[:80]
    if not g:
        raise HTTPException(400, "请先填写游戏名称")
    async with aiosqlite.connect(DB_PATH) as db:
        await _ensure_plot_table(db)
        await db.execute(
            "INSERT INTO game_plot_notes (game_name, updated_at, turn_count, notes) VALUES (?, ?, 0, ?) "
            "ON CONFLICT(game_name) DO UPDATE SET updated_at=excluded.updated_at, notes=excluded.notes",
            (g, time.time(), (body.notes or "").strip()[:1000]),
        )
        await db.commit()
    return {"ok": True, "game_name": g}


@router.delete("/api/game/plot-note")
async def del_plot_note(game_name: str = ""):
    g = (game_name or "").strip()[:80]
    if g:
        async with aiosqlite.connect(DB_PATH) as db:
            await _ensure_plot_table(db)
            await db.execute("DELETE FROM game_plot_notes WHERE game_name=?", (g,))
            await db.commit()
    return {"ok": True}
