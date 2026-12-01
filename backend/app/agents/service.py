"""Runs investigation workflows in background threads and resumes them after review.

Checkpoints go to SQLite (data/agent_checkpoints.db), so a run paused for approval
survives an API restart and resumes from exactly where it stopped.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import Workflow
from app.agents.llm import LLMProvider, get_provider, mode_label
from app.core.config import BACKEND_DIR
from app.core.errors import ConflictError, NotFoundError
from app.database.session import utcnow
from app.models import AgentExecution, AgentMessage, Alert, Machine, User
from app.rag.index import KnowledgeIndex
from app.services.settings import get_setting
from app.telemetry.profiles import EquipmentType

logger = logging.getLogger("maintainx.agents")
CHECKPOINT_PATH = BACKEND_DIR / "data" / "agent_checkpoints.db"
ACTIVE = ("queued", "running", "awaiting_approval")


def _sqlite_checkpointer(path: Path):  # type: ignore[no-untyped-def]
    from langgraph.checkpoint.sqlite import SqliteSaver

    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(str(path), check_same_thread=False))


def memory_checkpointer():  # type: ignore[no-untyped-def]
    try:
        from langgraph.checkpoint.memory import InMemorySaver
    except ImportError:  # older langgraph
        from langgraph.checkpoint.memory import MemorySaver as InMemorySaver
    return InMemorySaver()


class AgentService:
    def __init__(self, session_factory: Callable[[], Session], index: KnowledgeIndex,
                 provider: LLMProvider | None = None, checkpointer=None, workers: int = 2) -> None:  # type: ignore[no-untyped-def]
        self.session_factory = session_factory
        self.provider = provider or get_provider()
        self.graph = Workflow(session_factory, index, self.provider).build(checkpointer or _sqlite_checkpointer(CHECKPOINT_PATH))
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent")
        self._lock = threading.Lock()

    # ---------- start ----------

    def start(self, organization_id: int, machine_id: int, *, alert_id: int | None = None, trigger: str = "alert",
              user_id: int | None = None) -> tuple[int, Future]:
        with self._lock, self.session_factory() as db:
            machine = db.get(Machine, machine_id)
            if machine is None or machine.organization_id != organization_id:
                raise NotFoundError("Machine was not found")
            if machine.equipment_type == EquipmentType.TURBOFAN.value:
                raise ConflictError("Turbofans replay benchmark data and have no manuals in the knowledge base, so they cannot be investigated")
            if alert_id:
                running = db.scalar(select(AgentExecution).where(AgentExecution.alert_id == alert_id, AgentExecution.status.in_(ACTIVE)))
                if running:
                    raise ConflictError(f"Investigation #{running.id} for this alert is already {running.status.replace('_', ' ')}")
            execution = AgentExecution(organization_id=organization_id, alert_id=alert_id, machine_id=machine_id,
                                       thread_id=str(uuid.uuid4()), status="queued", current_stage="queued",
                                       llm_mode=mode_label(self.provider), trigger=trigger, requested_by_user_id=user_id)
            db.add(execution)
            db.commit()
            execution_id, thread_id = execution.id, execution.thread_id
        initial = {"execution_id": execution_id, "organization_id": organization_id, "machine_id": machine_id,
                   "alert_id": alert_id, "revision": 0, "feedback": None}
        return execution_id, self._pool.submit(self._run, execution_id, thread_id, initial)

    def trigger_for_alerts(self, alert_ids: list[int]) -> list[int]:
        """Called by the telemetry runtime for new alerts; starts runs per org settings."""
        started = []
        for alert_id in alert_ids:
            with self.session_factory() as db:
                alert = db.get(Alert, alert_id)
                if alert is None or alert.category == "machine_failure":
                    continue
                severities = get_setting(db, alert.organization_id, "agents.auto_trigger_severities")
                if alert.severity not in severities:
                    continue
                org_id, machine_id = alert.organization_id, alert.machine_id
            try:
                started.append(self.start(org_id, machine_id, alert_id=alert_id, trigger="alert")[0])
            except (ConflictError, NotFoundError) as error:
                logger.info("Not starting investigation for alert %s: %s", alert_id, error.message)
        return started

    # ---------- review ----------

    def review(self, execution_id: int, organization_id: int, user: User, decision: str,
               comment: str | None = None, edits: dict | None = None) -> Future:
        with self._lock, self.session_factory() as db:
            execution = db.get(AgentExecution, execution_id)
            if execution is None or execution.organization_id != organization_id:
                raise NotFoundError("Investigation was not found")
            if execution.status != "awaiting_approval":
                raise ConflictError(f"Investigation #{execution_id} is {execution.status.replace('_', ' ')}, not awaiting review")
            execution.status = "running"  # claim it so a double click cannot resume twice
            db.commit()
            thread_id = execution.thread_id
        payload = {"decision": decision, "comment": comment, "edits": edits or {}, "user_id": user.id, "user_name": user.full_name}
        return self._pool.submit(self._run, execution_id, thread_id, Command(resume=payload))

    # ---------- execution ----------

    def _run(self, execution_id: int, thread_id: str, payload) -> str:  # type: ignore[no-untyped-def]
        config = {"configurable": {"thread_id": thread_id}}
        try:
            with self.session_factory() as db:
                execution = db.get(AgentExecution, execution_id)
                if execution.status == "queued":
                    execution.status = "running"
                    db.commit()
            self.graph.invoke(payload, config)
            snapshot = self.graph.get_state(config)
            with self.session_factory() as db:
                execution = db.get(AgentExecution, execution_id)
                if snapshot.next and execution.status != "awaiting_approval":
                    execution.status = "awaiting_approval"
                    db.commit()
                return execution.status
        except Exception as error:  # noqa: BLE001 - record the failure on the execution
            logger.exception("Investigation %s failed", execution_id)
            with self.session_factory() as db:
                execution = db.get(AgentExecution, execution_id)
                execution.status, execution.error, execution.finished_at = "failed", str(error)[:1000], utcnow()
                db.add(AgentMessage(execution_id=execution_id, agent=execution.current_stage or "workflow", kind="error",
                                    content=f"The workflow stopped with an error: {error}"))
                db.commit()
            return "failed"

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


_service: AgentService | None = None


def get_agent_service() -> AgentService:
    global _service
    if _service is None:
        from app.database.session import SessionLocal
        from app.rag.index import get_index

        _service = AgentService(SessionLocal, get_index())
    return _service


def set_agent_service(service: AgentService | None) -> None:
    global _service
    _service = service
