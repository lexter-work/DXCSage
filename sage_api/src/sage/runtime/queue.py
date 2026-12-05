"""Requests that wait for the active run of their chat. Stored, so they survive a page reload and a restart.

The next one starts when a run ends well. A run that fails or is stopped pauses the queue, so a queued "yes, apply" never runs
after something went wrong. "Run now" puts one request first and cancels the active run."""
import asyncio
import json
import logging

from pydantic import ValidationError

from sage.util import iso

log = logging.getLogger("sage.queue")

LIMIT = 20
ACTIVE = "SELECT * FROM runs WHERE chat_id=? AND status IN ('running','waiting')"


class QueueError(Exception):
    pass


class RequestQueue:
    def __init__(self, db, audit, agent, workflows, autostart=True):
        self._db, self._audit, self._agent, self._workflows, self._autostart = db, audit, agent, workflows, autostart
        self._lock = asyncio.Lock()          # one start at a time: a finished run and a new request must not take the same item

    async def state(self, chat_id) -> dict:
        chat = await self._db.fetchone("SELECT queue_paused FROM chats WHERE id=?", (chat_id,))
        rows = await self._db.fetchall("SELECT id,kind,body FROM queued_requests WHERE chat_id=? ORDER BY urgent DESC, id", (chat_id,))
        return {"paused": chat["queue_paused"], "items": [{"id": r["id"], "kind": r["kind"], **json.loads(r["body"])} for r in rows]}

    async def add(self, chat_id, user, kind: str, body: dict) -> int | None:
        """Queue a request. Returns the run id when nothing was in the way and it started at once."""
        if (await self._db.fetchone("SELECT COUNT(*) AS n FROM queued_requests WHERE chat_id=?", (chat_id,)))["n"] >= LIMIT:
            raise QueueError(f"The queue is full ({LIMIT} requests).")
        item = await self._db.execute("INSERT INTO queued_requests(chat_id,user_id,kind,body,created_at) VALUES(?,?,?,?,?)",
                                      (chat_id, user["id"], kind, json.dumps(body), iso(self._agent._clock())))
        await self._audit.write("queue.add", user["username"], detail={"chat_id": chat_id, "queue_id": item, "kind": kind})
        return await self.advance(chat_id)

    async def remove(self, chat_id, item_id, actor) -> bool:
        async with self._lock:
            if not await self._db.fetchone("SELECT id FROM queued_requests WHERE id=? AND chat_id=?", (item_id, chat_id)):
                return False
            await self._db.execute("DELETE FROM queued_requests WHERE id=?", (item_id,))
            await self._unpause_if_empty(chat_id)
        await self._audit.write("queue.remove", actor, detail={"chat_id": chat_id, "queue_id": item_id})
        return True

    async def resume(self, chat_id) -> int | None:
        await self._db.execute("UPDATE chats SET queue_paused='' WHERE id=?", (chat_id,))
        return await self.advance(chat_id)

    async def run_now(self, chat_id, item_id, user, confirmed=False) -> dict:
        if not await self._db.fetchone("SELECT id FROM queued_requests WHERE id=? AND chat_id=?", (item_id, chat_id)):
            raise LookupError("queue")
        active = await self._db.fetchone(ACTIVE, (chat_id,))
        if active and not confirmed and await self._changes_sap(active):
            return {"needs_confirm": True, "run_id": None}
        await self._db.execute("UPDATE queued_requests SET urgent=(id=?) WHERE chat_id=?", (item_id, chat_id))
        await self._db.execute("UPDATE chats SET queue_paused='' WHERE id=?", (chat_id,))
        await self._audit.write("queue.run_now", user["username"], active["id"] if active else None, {"chat_id": chat_id, "queue_id": item_id})
        if active:
            await self._agent.cancel(active["id"], user["username"])       # the item starts when the cancelled run has ended
            return {"needs_confirm": False, "run_id": None}
        return {"needs_confirm": False, "run_id": await self.advance(chat_id)}

    async def _changes_sap(self, run) -> bool:
        names = [r["workflow"] for r in await self._db.fetchall("SELECT workflow FROM tool_calls WHERE run_id=?", (run["id"],))]
        if run["provider"] == "command":
            first = await self._db.fetchone("SELECT content FROM messages WHERE run_id=? ORDER BY id LIMIT 1", (run["id"],))
            names.append(json.loads(first["content"])[0]["name"])
        return any(getattr(self._workflows.get(n), "slash_review", None) for n in names)

    async def run_finished(self, run, status: str):
        urgent = await self._db.fetchone("SELECT id FROM queued_requests WHERE chat_id=? AND urgent=1", (run["chat_id"],))
        if status != "done" and not urgent:
            reason = "The last run was stopped." if status == "cancelled" else "The last run failed."
            await self._db.execute("UPDATE chats SET queue_paused=? WHERE id=? AND EXISTS(SELECT 1 FROM queued_requests WHERE chat_id=?)",
                                   (reason, run["chat_id"], run["chat_id"]))
            return
        await self.advance(run["chat_id"])

    async def advance_all(self):
        """Catches a queue whose start was lost, for example to a restart between two runs."""
        for r in await self._db.fetchall("SELECT DISTINCT q.chat_id FROM queued_requests q JOIN chats c ON c.id=q.chat_id WHERE c.queue_paused=''"):
            await self.advance(r["chat_id"])

    async def advance(self, chat_id) -> int | None:
        async with self._lock:
            chat = await self._db.fetchone("SELECT queue_paused FROM chats WHERE id=? AND deleted_at IS NULL", (chat_id,))
            if not chat or chat["queue_paused"] or await self._db.fetchone(ACTIVE, (chat_id,)):
                return None
            item = await self._db.fetchone("SELECT * FROM queued_requests WHERE chat_id=? ORDER BY urgent DESC, id LIMIT 1", (chat_id,))
            if not item:
                return None
            try:
                run_id = await self._start(item, json.loads(item["body"]))
            except Exception as e:  # noqa: BLE001 - the item stays, the user reads why and removes or resumes it
                if not isinstance(e, (LookupError, RuntimeError, ValidationError, QueueError)) and type(e).__name__ != "AccessError":
                    log.exception("could not start queued request %s", item["id"])
                why = {"command": "Unknown or unavailable slash command.", "file": "The attached file is gone."}.get(str(e), str(e))
                await self._db.execute("UPDATE queued_requests SET urgent=0 WHERE id=?", (item["id"],))
                await self._db.execute("UPDATE chats SET queue_paused=? WHERE id=?", (f"The next request could not start: {why}"[:500], chat_id))
                return None
            await self._db.execute("DELETE FROM queued_requests WHERE id=?", (item["id"],))
            await self._unpause_if_empty(chat_id)
        if self._autostart:
            self._agent.launch(run_id)
        return run_id

    async def _start(self, item, body) -> int:
        user = await self._db.fetchone("SELECT * FROM users WHERE id=? AND disabled=0", (item["user_id"],))
        if not user:
            raise QueueError("The user is disabled.")
        if item["kind"] == "run":
            return await self._agent.create_run(item["chat_id"], user, body["text"], body.get("files", []))
        return await self._agent.start_command(item["chat_id"], user, body["workflow"], body["params"])

    async def _unpause_if_empty(self, chat_id):
        await self._db.execute("UPDATE chats SET queue_paused='' WHERE id=? AND NOT EXISTS(SELECT 1 FROM queued_requests WHERE chat_id=?)",
                               (chat_id, chat_id))
