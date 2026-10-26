"""Request-local activity with bounded public tool input/output previews."""
import asyncio
import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar

from starlette.responses import StreamingResponse

from .llm.cancellable_chat_service import execute_cancellable

CURRENT_PROGRESS = ContextVar("agent_progress", default=None)
logger = logging.getLogger(__name__)


@contextmanager
def progress_step(step_id, stage, tool=None, request=None):
    callback = CURRENT_PROGRESS.get()
    event = {"id": step_id, "stage": stage}
    if tool is not None:
        event["tool"] = tool
    if request is not None:
        event["request"] = preview(request)
    outcome = {"status": "completed"}
    def emit(status):
        if callback is not None:
            callback({**event, **{key: preview(outcome[key]) for key in ("response",) if key in outcome}, "status": status})
    emit("running")
    try:
        yield outcome
    except BaseException:
        emit("failed")
        raise
    else:
        emit(outcome["status"])


def preview(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value if len(value) <= 6000 else value[:6000] + "\n[Preview truncated]"

    # Bound individual fields without cutting JSON in the middle of a source.
    remaining = 4500
    def bounded(item, depth=0):
        nonlocal remaining
        if depth > 8 or remaining <= 0:
            return "[Preview truncated]"
        if isinstance(item, dict):
            return {str(key): bounded(child, depth + 1) for key, child in list(item.items())[:20]}
        if isinstance(item, list):
            result = [bounded(child, depth + 1) for child in item[:10]]
            if len(item) > 10:
                result.append("[Additional items omitted]")
            return result
        if isinstance(item, str):
            limit = min(1200, remaining)
            remaining -= min(len(item), limit)
            return item if len(item) <= limit else item[:limit] + "\n[Preview truncated]"
        return item
    return json.dumps(bounded(value), ensure_ascii=False, default=str)


def progress_response(operation, timeout):
    async def events():
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()

        async def disconnected():
            # StreamingResponse owns disconnect detection and cancels this
            # generator; cancellation below joins the cancellable worker.
            return False

        async def produce():
            token = CURRENT_PROGRESS.set(lambda event: loop.call_soon_threadsafe(
                queue.put_nowait, {"type": "progress", "data": event}))
            try:
                result = await execute_cancellable(operation, disconnected, timeout)
                queue.put_nowait({"type": "result", "data": result.model_dump()})
            except RuntimeError as exc:
                logger.warning("Streaming agent request failed: %s", exc)
                queue.put_nowait({"type": "error", "detail": str(exc)})
            except Exception:
                logger.exception("Unexpected streaming agent failure")
                queue.put_nowait({"type": "error", "detail": "Chat processing failed. Please retry or inspect the server logs."})
            finally:
                CURRENT_PROGRESS.reset(token)

        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=10)
                except TimeoutError:
                    yield '\n'
                    continue
                yield json.dumps(event, ensure_ascii=False) + '\n'
                if event["type"] in ("result", "error"):
                    break
        finally:
            task.cancel()
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
