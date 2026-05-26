import aiosqlite
import json
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "applications.db"


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                location TEXT,
                salary TEXT,
                job_url TEXT,
                apply_url TEXT,
                description TEXT,
                cover_letter TEXT,
                status TEXT DEFAULT 'pending',
                applied_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                error_message TEXT
            )
        """)
        await db.commit()


async def job_already_applied(job_id: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT 1 FROM applications WHERE job_id = ? AND status IN ('applied', 'pending_review')",
            (job_id,),
        )
        return await cursor.fetchone() is not None


async def save_job(job: dict):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT OR IGNORE INTO applications
               (job_id, title, company, location, salary, job_url, apply_url, description)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job["job_id"],
                job["title"],
                job["company"],
                job.get("location", ""),
                job.get("salary", ""),
                job.get("job_url", ""),
                job.get("apply_url", ""),
                job.get("description", ""),
            ),
        )
        await db.commit()


async def update_cover_letter(job_id: str, cover_letter: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET cover_letter = ?, status = 'ready' WHERE job_id = ?",
            (cover_letter, job_id),
        )
        await db.commit()


async def mark_applied(job_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET status = 'applied', applied_at = ? WHERE job_id = ?",
            (datetime.now().isoformat(), job_id),
        )
        await db.commit()


async def mark_pending_review(job_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET status = 'pending_review' WHERE job_id = ?",
            (job_id,),
        )
        await db.commit()


async def mark_failed(job_id: str, error: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE applications SET status = 'failed', error_message = ? WHERE job_id = ?",
            (error, job_id),
        )
        await db.commit()


async def get_ready_jobs() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM applications WHERE status = 'ready' ORDER BY created_at"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_pending_jobs() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM applications WHERE status = 'pending' ORDER BY created_at"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def get_session_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        stats = {}
        for status in ["pending", "ready", "applied", "pending_review", "failed"]:
            cursor = await db.execute(
                "SELECT COUNT(*) FROM applications WHERE status = ?", (status,)
            )
            row = await cursor.fetchone()
            stats[status] = row[0]
        cursor = await db.execute("SELECT COUNT(*) FROM applications")
        row = await cursor.fetchone()
        stats["total"] = row[0]
        return stats


async def get_applied_jobs() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM applications WHERE status = 'applied' ORDER BY applied_at DESC"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
