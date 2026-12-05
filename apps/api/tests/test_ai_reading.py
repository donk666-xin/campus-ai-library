import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.schemas import Invocation
from app.ai_reading.api import ReadingResponse, reading_events, session_factory
from app.ai_reading.context import build_context, cost
from app.ai_reading.models import ReadingTurn
from app.ai_reading.schemas import ReadingRequest
from app.documents.models import DocumentChunk, DocumentSection
from app.models import AuditLog, UserPermission
from tests.conftest import login
from tests.test_ai import KEY, config
from tests.test_ai import ai as ai_fixture
from tests.test_search_stars import catalog as catalog_fixture
from tests.test_search_stars import document

ai = ai_fixture
catalog = catalog_fixture


@pytest.fixture
def reading(client, db, ai, catalog):
    doc, chunk = document(db, catalog, body="能量守恒 energy conservation 😀", sha256="a" * 64)
    configuration = config(client)
    # Streaming uses a fresh session after the request dependency closes, on the test transaction.
    connection = db.get_bind()

    def factory():
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    client.app.dependency_overrides[session_factory] = lambda: factory
    response = client.post(f"/api/v1/documents/{doc.id}/ai/conversations")
    assert response.status_code == 201, response.text
    conversation = response.json()["id"]
    anchor = client.get(f"/api/v1/documents/{doc.id}/reader/location/{chunk.id}").json()["anchor"]
    return doc, configuration, conversation, anchor, factory


def create(client, reading, **changes):
    _, configuration, conversation, _, _ = reading
    response = client.post(
        f"/api/v1/ai/conversations/{conversation}/turns",
        json={
            "config_id": configuration["id"],
            "page_number": 3,
            "question": "什么是能量守恒？",
            **changes,
        },
    )
    return response


def stream(client, turn):
    return client.post(f"/api/v1/ai/reading/turns/{turn['id']}/stream")


def history(client, reading):
    return client.get(f"/api/v1/ai/conversations/{reading[2]}/turns").json()["items"]


@pytest.mark.parametrize(
    "operation,expected",
    [("explain", "解释"), ("translate", "English"), ("summarize", "总结"), ("chat", "回答问题")],
)
def test_explain_translate_summary_document_qa(client, reading, ai, operation, expected):
    response = create(
        client,
        reading,
        operation=operation,
        language="English",
        scope="document" if operation == "chat" else "selection",
        selection=reading[3] if operation != "chat" else None,
    )
    assert response.status_code == 201, response.text
    turn = response.json()
    response = stream(client, turn)
    assert response.status_code == 200 and '"type": "delta"' in response.text
    assert '"type": "done"' in response.text
    sent = ai.calls[-1][3]["messages"][0]["content"]
    assert expected in sent and "energy conservation" in sent
    assert "数据结构" in sent and "学习资料" in sent
    assert cost(sent) + turn["context"]["output_tokens"] + 512 <= turn["context"]["token_budget"]
    saved = history(client, reading)[-1]
    assert saved["answer"] == "hello world" and saved["status"] == "COMPLETE"
    assert "invocation" not in saved and "request_data" not in saved
    assert stream(client, turn).status_code == 409


@pytest.mark.parametrize("other", ["other", "admin", "owner"])
def test_private_history_even_owner(client, reading, other):
    turn = create(client, reading).json()
    client.post("/api/v1/auth/logout")
    login(client, other)
    assert client.get(f"/api/v1/documents/{reading[0].id}/ai/conversations").json()["items"] == []
    base = f"/api/v1/ai/conversations/{reading[2]}/turns"
    assert client.get(base).status_code == 404
    assert create(client, reading).status_code == 404
    assert stream(client, turn).status_code == 404
    assert client.post(f"/api/v1/ai/reading/turns/{turn['id']}/stop").status_code == 404


@pytest.mark.parametrize(
    "change,code",
    [
        ({"page_number": 2}, 422),
        ({"scope": "future_scope"}, 422),
        ({"scope": "selection"}, 422),
        ({"config_id": str(uuid.uuid4())}, 404),
        ({"scope": "section", "section_start": 1, "section_end": 3}, 422),
        ({"scope": "section", "section_start": 4, "section_end": 3}, 422),
        ({"token_budget": 100000}, 422),
        ({"question": ""}, 422),
    ],
)
def test_invalid_context_and_configuration(client, reading, change, code):
    assert create(client, reading, **change).status_code == code


def test_locations_cannot_cross_document(client, reading):
    anchor = {**reading[3], "document_id": str(uuid.uuid4())}
    assert create(client, reading, scope="selection", selection=anchor).status_code == 422
    anchor = {**reading[3], "quote": "伪造内容"}
    assert create(client, reading, scope="selection", selection=anchor).status_code == 422


def test_history_retry_regenerate_model_switch_and_active_guard(client, db, reading, ai):
    turn = create(client, reading).json()
    assert create(client, reading).status_code == 409
    ai.fail = True
    assert '"type": "error"' in stream(client, turn).text
    assert history(client, reading)[-1]["status"] == "FAILED"
    ai.fail = False
    second = config(client, model="second-model")
    retry = create(client, reading, mode="retry", source_turn_id=turn["id"], config_id=second["id"])
    assert retry.status_code == 201, retry.text
    stream(client, retry.json())
    assert ai.calls[-1][3]["model"] == "second-model"
    regen = create(client, reading, mode="regenerate", source_turn_id=retry.json()["id"])
    assert regen.status_code == 201, regen.text
    stream(client, regen.json())
    assert json.loads(ai.calls[-1][3]["messages"][0]["content"])["history"] == []
    followup = create(client, reading, question="再解释一下").json()
    stream(client, followup)
    sent = json.loads(ai.calls[-1][3]["messages"][0]["content"])
    assert len(sent["history"]) == 1
    assert len(history(client, reading)) == 4
    assert create(client, reading, mode="retry", source_turn_id=turn["id"]).status_code == 409


def test_stop_queued_and_stale_recovery(client, db, reading):
    turn = create(client, reading).json()
    assert client.post(f"/api/v1/ai/reading/turns/{turn['id']}/stop").status_code == 204
    assert stream(client, turn).status_code == 409
    assert history(client, reading)[-1]["status"] == "STOPPED"
    retry = create(client, reading, mode="retry", source_turn_id=turn["id"]).json()
    row = db.get(ReadingTurn, uuid.UUID(retry["id"]))
    row.deadline = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert history(client, reading)[-1]["error_code"] == "INTERRUPTED"
    assert create(client, reading).status_code == 201


def test_current_key_never_persisted_or_logged(client, reading, ai, db, caplog):
    turn = create(client, reading, question=KEY).json()
    ai.reflect = True
    response = stream(client, turn)
    assert KEY not in response.text and "***" in response.text
    row = db.get(ReadingTurn, uuid.UUID(turn["id"]))
    assert KEY not in str(row.invocation) + str(row.request_data) + row.answer
    assert KEY not in str(history(client, reading))
    logs = list(db.scalars(select(AuditLog).where(AuditLog.action.like("ai.%"))))
    assert KEY not in str([r.details for r in logs]) + caplog.text
    assert "question" not in str([r.details for r in logs])


def test_revoked_permissions_and_deleted_config_rechecked(client, db, reading, accounts):
    turn = create(client, reading).json()
    db.add(UserPermission(user_id=accounts["student"].id, permission_code="ai.use", allowed=False))
    db.commit()
    assert stream(client, turn).status_code == 403
    assert create(client, reading).status_code == 403
    assert len(history(client, reading)) == 1  # Own old history remains readable.
    assert client.delete(f"/api/v1/ai/configurations/{reading[1]['id']}").status_code == 204
    assert stream(client, turn).status_code == 409


def test_unpublished_document_permission_rechecked(client, db, reading):
    turn = create(client, reading).json()
    reading[0].status = "REJECTED"
    db.commit()
    assert stream(client, turn).status_code == 404
    assert client.get(f"/api/v1/ai/conversations/{reading[2]}/turns").status_code == 404


def add_page(db, doc, page, text):
    section = DocumentSection(
        document_id=doc.id,
        ordinal=page,
        title=f"Page {page}",
        kind="PAGE",
        page_number=page,
        text_content=text,
    )
    db.add(section)
    db.flush()
    db.add(
        DocumentChunk(
            document_id=doc.id,
            section_id=section.id,
            ordinal=page,
            page_number=page,
            start_offset=0,
            end_offset=len(text),
            text_content=text,
        )
    )
    db.flush()


def test_budget_long_pdf_relevant_late_page_and_section_bounds(client, db, reading, ai):
    doc = reading[0]
    for page in range(4, 24):
        add_page(
            db,
            doc,
            page,
            ("ordinary text 中文 😀 " * 5000) if page != 23 else "unique_term quantum entanglement",
        )
    db.commit()
    turn = create(client, reading, scope="document", question="unique_term").json()
    stream(client, turn)
    sent = ai.calls[-1][3]["messages"][0]["content"]
    assert "unique_term quantum" in sent and '"page_number": 23' in sent
    assert cost(sent) < 8192 - 1024 - 512
    summary = create(client, reading, scope="document", operation="summarize", question="").json()
    stream(client, summary)
    assert summary["context"]["partial_document"] and summary["context"]["truncated"]
    section = create(client, reading, scope="section", section_start=3, section_end=5).json()
    stream(client, section)
    assert set(section["context"]["pages"]) <= {3, 4, 5}
    assert "unique_term quantum" not in ai.calls[-1][3]["messages"][0]["content"]


def test_surrounding_selection_at_end_of_large_page(client, db, reading):
    doc = reading[0]
    page = db.scalar(select(DocumentSection).where(DocumentSection.document_id == doc.id))
    page.text_content = "x" * 30000 + "周边材料 TARGET 最后内容"
    db.commit()
    anchor = {**reading[3], "quote": "TARGET", "text_range": None}
    built = build_context(
        db,
        doc,
        ReadingRequest(
            config_id=reading[1]["id"],
            scope="selection",
            operation="explain",
            page_number=3,
            selection=anchor,
        ),
        [],
        KEY,
    )
    assert "周边材料 TARGET 最后内容" in built.invocation.messages[0].content


def test_unique_active_constraint(client, db, reading):
    turn = create(client, reading).json()
    row = db.get(ReadingTurn, uuid.UUID(turn["id"]))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            ReadingTurn(
                conversation_id=row.conversation_id,
                config_id=row.config_id,
                model=row.model,
                status="RUNNING",
                request_data=row.request_data,
                invocation=row.invocation,
                context_info=row.context_info,
                deadline=row.deadline,
            )
        )
        db.flush()


@pytest.mark.parametrize("cancel", [False, True])
def test_running_stop_or_disconnect_closes_provider_and_saves_partial(client, db, reading, cancel):
    turn = create(client, reading).json()
    row = db.get(ReadingTurn, uuid.UUID(turn["id"]))
    row.status = "RUNNING"
    db.commit()
    closed = []

    class SlowGateway:
        async def stream_chat(self, data):
            try:
                yield "partial answer"
                await asyncio.sleep(30)
            finally:
                closed.append(True)

    async def run():
        events = reading_events(
            SlowGateway(), Invocation.model_validate(row.invocation), reading[4], row.id
        )
        assert "partial answer" in await anext(events)
        pending = asyncio.create_task(anext(events))
        await asyncio.sleep(0.02)
        if cancel:
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            with reading[4]() as session, session.begin():
                session.get(ReadingTurn, row.id).status = "STOPPED"
            assert '"done"' in await asyncio.wait_for(pending, 2)
        await events.aclose()

    asyncio.run(run())
    assert closed
    db.refresh(row)
    assert row.status == "STOPPED" and row.answer == "partial answer"


def test_history_pagination_and_other_document_conversations(client, db, reading, catalog):
    for _ in range(3):
        stream(client, create(client, reading).json())
    page = client.get(f"/api/v1/ai/conversations/{reading[2]}/turns?limit=2").json()
    assert len(page["items"]) == 2 and page["has_more"]
    other, _ = document(db, catalog, title="Other document")
    assert client.get(f"/api/v1/documents/{other.id}/ai/conversations").json()["items"] == []


def test_json_escaped_context_and_history_remain_within_budget(client, db, reading):
    doc = reading[0]
    section = db.scalar(select(DocumentSection).where(DocumentSection.document_id == doc.id))
    section.text_content = '\x01\n\t\\"' * 40000
    db.commit()
    built = build_context(
        db,
        doc,
        ReadingRequest(config_id=reading[1]["id"], page_number=3, operation="summarize"),
        [("old" * 500, "answer" * 10000)] * 30,
        KEY,
    )
    content = built.invocation.messages[0].content
    assert cost(content) <= 8192 - 1024 - 512
    assert json.loads(content)["excerpts"] and built.info["truncated"]
    assert built.info["history_pairs"] <= 4


def test_missing_config_does_not_break_reader_and_history(client, reading):
    assert client.delete(f"/api/v1/ai/configurations/{reading[1]['id']}").status_code == 204
    assert create(client, reading).status_code == 404
    assert client.get(f"/api/v1/documents/{reading[0].id}/reader").status_code == 200
    assert history(client, reading) == []


def test_nonempty_conversations_block_destructive_downgrade(client, db, reading):
    migration = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    migration.attributes["connection"] = db.connection()
    with (
        pytest.raises(SQLAlchemyError, match="Refusing to discard private AI conversations"),
        db.begin_nested(),
    ):
        command.downgrade(migration, "0006_byok")


@pytest.mark.parametrize("spec,broken_socket", [("2.0", False), ("2.4", False), ("2.4", True)])
def test_asgi_disconnect_finalizes_history_without_waiting_for_provider(
    client, db, reading, spec, broken_socket
):
    turn = create(client, reading).json()
    row = db.get(ReadingTurn, uuid.UUID(turn["id"]))
    row.status = "RUNNING"
    db.commit()
    closed = []

    class SlowGateway:
        async def stream_chat(self, data):
            try:
                yield "received before disconnect"
                await asyncio.sleep(30)
            finally:
                closed.append(True)

    async def run():
        disconnected = asyncio.Event()

        async def send(message):
            if message["type"] == "http.response.body":
                if broken_socket:
                    raise OSError("socket closed")
                disconnected.set()

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}

        response = ReadingResponse(
            reading_events(
                SlowGateway(), Invocation.model_validate(row.invocation), reading[4], row.id
            )
        )
        await asyncio.wait_for(
            response({"type": "http", "asgi": {"spec_version": spec}}, receive, send), 2
        )

    asyncio.run(run())
    db.refresh(row)
    assert closed and row.status == "STOPPED"
    assert row.answer == "received before disconnect"
