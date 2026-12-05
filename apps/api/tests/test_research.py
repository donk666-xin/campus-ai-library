import asyncio
import json
import math
import os
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_reading.api import research_events, session_factory
from app.ai_reading.context import cost
from app.ai_reading.models import ReadingTurn
from app.ai_reading.schemas import ReadingRequest
from app.documents.models import DocumentChunk
from app.models import UserPermission
from app.research.embedding import EmbeddingError, LocalEmbedder, get_embedder, normalized
from app.research.models import ChunkEmbedding, EmbeddingJob
from app.research.rag import INSUFFICIENT, build_research, validate_answer
from app.research.worker import enqueue, run_one
from app.search.service import PostgresSearchService, SearchQuery
from tests.conftest import login
from tests.test_ai import KEY, config
from tests.test_ai import ai as ai_fixture
from tests.test_search_stars import catalog as catalog_fixture
from tests.test_search_stars import document

ai = ai_fixture
catalog = catalog_fixture
BODY = "TCP 三次握手用于建立可靠连接，双方交换初始序列号并确认收发能力。"


class Encoder:
    model_key = "test-space-v1"

    def encode(self, texts, *, query=False):
        return [
            [1.0, 0.0] + [0.0] * 510
            if any(w in t for w in ("握手", "连接", "TCP"))
            else [0.0, 1.0] + [0.0] * 510
            for t in texts
        ]


@pytest.fixture
def indexed(db, catalog, client, monkeypatch):
    doc, chunk = document(db, catalog, body=BODY, sha256="a" * 64)
    encoder = Encoder()
    connection = db.get_bind()

    def factory():
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    assert run_one(factory, encoder)
    db.expire_all()
    assert db.get(EmbeddingJob, doc.id).status == "READY"
    client.app.dependency_overrides[get_embedder] = lambda: encoder
    client.app.dependency_overrides[session_factory] = lambda: factory
    monkeypatch.setattr("app.research.rag.get_embedder", lambda: encoder)
    return doc, chunk, encoder, factory


def retrieve(db, indexed, **kwargs):
    return PostgresSearchService().retrieve(
        db, SearchQuery(q="如何建立可靠连接", **kwargs), encoder=indexed[2]
    )


def test_semantic_pgvector_location_and_filters(db, indexed):
    result = retrieve(db, indexed)
    item = result["items"][0]
    assert item["chunk_id"] == str(indexed[1].id)
    assert item["page_number"] == 3 and item["snippet"] == BODY
    assert item["document_title"] == indexed[0].title
    assert item["location"]["text_range"]["source"] == "section_text"
    assert "&page=3" in item["href"]
    assert item["semantic_similarity"] == pytest.approx(1)
    assert retrieve(db, indexed, course_id=uuid.uuid4())["items"] == []
    assert retrieve(db, indexed, year=2020)["items"] == []
    assert retrieve(db, indexed, file_type="txt")["items"] == []
    assert retrieve(db, indexed, uploader_id=uuid.uuid4())["items"] == []
    assert retrieve(db, indexed, resource_type_id=uuid.uuid4())["items"] == []


def test_no_key_search_permission_rate_limit(client, indexed, db, accounts):
    login(client, "student")
    for _ in range(30):
        response = client.get("/api/v1/search/semantic", params={"q": "连接"})
        assert response.status_code == 200, response.text
    assert response.json()["items"]
    assert client.get("/api/v1/search/semantic?q=连接").status_code == 429
    db.add(
        UserPermission(
            user_id=accounts["student"].id, permission_code="document.view", allowed=False
        )
    )
    db.commit()
    assert client.get("/api/v1/search/semantic?q=连接").status_code == 403
    assert client.get("/api/v1/admin/embeddings").status_code == 403


@pytest.mark.parametrize("state", ["PENDING_REVIEW", "REJECTED", "FAILED", "UPLOADING"])
def test_only_published_even_owner(client, db, indexed, state):
    indexed[0].status = state
    db.commit()
    login(client, "owner")
    response = client.get("/api/v1/search/semantic?q=连接")
    assert response.status_code == 200 and response.json()["items"] == []


def test_disabled_taxonomy_and_changed_model(db, indexed, catalog):
    catalog[0].is_active = False
    db.commit()
    assert retrieve(db, indexed)["items"] == []
    catalog[0].is_active = True
    db.commit()
    indexed[2].model_key = "new-space"
    result = PostgresSearchService().retrieve(
        db, SearchQuery(q="连接"), encoder=indexed[2], mode="semantic"
    )
    assert result["items"] == [] and result["indexed"] is False
    assert run_one(indexed[3], indexed[2])
    assert retrieve(db, indexed)["indexed"] is True


def test_hybrid_dedup_diversity_and_text_fallback(db, indexed):
    for i in range(1, 6):
        chunk = DocumentChunk(
            document_id=indexed[0].id,
            section_id=indexed[1].section_id,
            ordinal=i,
            page_number=3,
            start_offset=0,
            end_offset=len(BODY),
            text_content=BODY,
        )
        db.add(chunk)
    db.commit()
    enqueue(db, indexed[0].id)
    db.commit()
    assert run_one(indexed[3], indexed[2])
    result = PostgresSearchService().retrieve(db, SearchQuery(q="TCP"), encoder=indexed[2])
    assert len(result["items"]) == 3
    assert len({i["chunk_id"] for i in result["items"]}) == 3
    job = db.get(EmbeddingJob, indexed[0].id)
    job.status = "FAILED"
    db.commit()
    result = PostgresSearchService().retrieve(db, SearchQuery(q="TCP"), encoder=indexed[2])
    assert result["items"] and result["indexed"] is False
    assert all(i["semantic_similarity"] is None for i in result["items"])


def test_failed_embedding_retry_and_cascade(client, db, indexed, monkeypatch):
    enqueue(db, indexed[0].id)
    db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(indexed[2], "encode", lambda *a, **k: [[float("nan")] * 512])
        assert run_one(indexed[3], indexed[2])
    db.expire_all()
    assert db.get(EmbeddingJob, indexed[0].id).error_code == "EMBEDDING_FAILED"
    login(client)
    assert client.post(f"/api/v1/admin/embeddings/{indexed[0].id}/retry").status_code == 204
    assert run_one(indexed[3], indexed[2])
    db.delete(indexed[1])
    db.commit()
    assert db.scalar(select(ChunkEmbedding.chunk_id)) is None


@pytest.mark.parametrize("value", [[0.0] * 512, [float("nan")] * 512, [1.0] * 3])
def test_invalid_embedding_vectors(value):
    with pytest.raises(EmbeddingError):
        normalized(value)


@pytest.fixture
def research(client, indexed, ai, monkeypatch):
    configuration = config(client)
    conversation = client.post("/api/v1/research/conversations")
    assert conversation.status_code == 201

    async def respond(base, path, headers, payload):
        ai.calls.append((base, path, headers, payload))
        if ai.before:
            ai.before()
        evidence = json.loads(payload["messages"][0]["content"])["evidence"]
        result = {
            "insufficient": False,
            "statements": [
                {
                    "text": "资料说明握手用于建立可靠连接。",
                    "citations": [{"id": evidence[0]["id"], "quote": evidence[0]["snippet"]}],
                }
            ],
        }
        return {"choices": [{"message": {"content": json.dumps(result)}}]}

    monkeypatch.setattr(ai, "json", respond)
    return configuration, conversation.json()["id"]


def create(client, research, **changes):
    return client.post(
        f"/api/v1/ai/conversations/{research[1]}/turns",
        json={
            "config_id": research[0]["id"],
            "scope": "library",
            "question": "如何建立可靠连接？",
            **changes,
        },
    )


def stream(client, turn):
    return client.post(f"/api/v1/ai/reading/turns/{turn['id']}/stream")


def history(client, research):
    return client.get(f"/api/v1/ai/conversations/{research[1]}/turns")


def test_rag_byok_citation_history_regenerate(client, research, indexed, ai):
    response = create(client, research)
    assert response.status_code == 201, response.text
    turn = response.json()
    assert "evidence" not in turn["context"]
    response = stream(client, turn)
    assert response.status_code == 200 and '"type": "done"' in response.text
    saved = history(client, research).json()["items"][-1]
    assert saved["status"] == "COMPLETE" and "[1]" in saved["answer"]
    assert len(saved["context"]["citations"]) == 1
    citation = saved["context"]["citations"][0]
    assert citation["chunk_id"] == str(indexed[1].id)
    location = client.get(f"/api/v1/documents/{indexed[0].id}/reader/location/{indexed[1].id}")
    assert location.status_code == 200 and location.json()["anchor"]["page_number"] == 3
    assert KEY not in history(client, research).text
    assert len(ai.calls) == 1 and ai.calls[0][2]["Authorization"] == "Bearer " + KEY
    again = create(client, research, mode="regenerate", source_turn_id=turn["id"])
    assert again.status_code == 201
    assert stream(client, again.json()).status_code == 200


def test_insufficient_evidence_does_not_call_llm(client, research, ai):
    turn = create(client, research, question="植物如何进行光合作用？").json()
    assert stream(client, turn).status_code == 200
    saved = history(client, research).json()["items"][-1]
    assert saved["answer"] == INSUFFICIENT and saved["context"]["citations"] == []
    assert ai.calls == []


@pytest.mark.parametrize("other", ["other", "admin", "owner"])
def test_research_user_isolation(client, research, other):
    turn = create(client, research).json()
    client.post("/api/v1/auth/logout")
    login(client, other)
    assert client.get("/api/v1/research/conversations").json()["items"] == []
    assert history(client, research).status_code == 404
    assert stream(client, turn).status_code == 404


def test_evidence_revoked_before_send_and_history(client, research, indexed, db, ai):
    turn = create(client, research).json()
    assert stream(client, turn).status_code == 200
    again = create(client, research).json()
    indexed[0].status = "REJECTED"
    db.commit()
    assert stream(client, again).status_code == 409
    saved = history(client, research).json()["items"]
    assert all(not r["context"]["citations"] for r in saved)
    assert all(BODY not in r["answer"] for r in saved)
    assert len(ai.calls) == 1


def test_evidence_revoked_during_inference(client, research, indexed, db, ai):
    turn = create(client, research).json()

    def revoke():
        indexed[0].status = "REJECTED"
        db.commit()

    ai.before = revoke
    response = stream(client, turn)
    assert '"type": "delta"' not in response.text
    saved = history(client, research).json()["items"][-1]
    assert saved["status"] == "FAILED" and not saved["context"]["citations"]


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"insufficient":true}',
        '{"insufficient":false,"statements":[{"text":"虚构","citations":[]}]}',
        '{"insufficient":false,"statements":[{"text":"虚构","citations":[{"id":"E999","quote":"0123456789"}]}]}',
        '{"insufficient":false,"statements":[{"text":"虚构","citations":[{"id":"E1","quote":"伪造的八个以上的字符引用"}]}]}',
    ],
)
def test_citation_fail_closed(raw):
    assert validate_answer(raw, [{"id": "E1", "snippet": BODY}]) == (INSUFFICIENT, [])


def test_budget_and_query_processing(db, indexed):
    data = ReadingRequest(
        config_id=uuid.uuid4(),
        scope="library",
        question="如何连接？",
        token_budget=8192,
        max_tokens=512,
    )
    built = build_research(db, data, KEY, indexed[2])
    assert cost(built.invocation.messages[0].content) + 512 + 512 <= 8192
    assert (
        PostgresSearchService().retrieve(db, SearchQuery(q="  !!!  "), encoder=indexed[2])["items"]
        == []
    )


def test_stop_research_cancels_silent_model(db, indexed, research, client):
    turn = create(client, research).json()
    row = db.get(ReadingTurn, uuid.UUID(turn["id"]))
    row.status = "RUNNING"
    db.commit()
    cancelled = []

    class Silent:
        async def run(self, data):
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.append(True)

    async def scenario():
        from app.ai.schemas import Invocation

        events = research_events(
            Silent(),
            Invocation.model_validate(row.invocation),
            indexed[3],
            row.id,
            row.context_info["evidence"],
        )
        task = asyncio.create_task(anext(events))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await events.aclose()

    asyncio.run(scenario())
    db.expire_all()
    assert cancelled and db.get(ReadingTurn, row.id).status == "STOPPED"


def test_real_local_chinese_embeddings():
    directory = os.environ.get("TEST_EMBEDDING_MODEL_DIR")
    if not directory:
        pytest.skip("Set TEST_EMBEDDING_MODEL_DIR for the pinned real-model semantic check")
    encoder = LocalEmbedder(directory, 2)
    question = encoder.encode(["帮我找讲解如何建立网络可靠连接的资料"], query=True)[0]
    relevant, unrelated = encoder.encode([BODY, "植物通过叶绿素吸收太阳光进行光合作用。"])
    assert sum(a * b for a, b in zip(question, relevant, strict=False)) > sum(
        a * b for a, b in zip(question, unrelated, strict=False)
    )
    assert math.isclose(sum(v * v for v in relevant), 1, rel_tol=1e-5)


def test_real_model_pgvector_rag(client, research, indexed, db, monkeypatch):
    directory = os.environ.get("TEST_EMBEDDING_MODEL_DIR")
    if not directory:
        pytest.skip("Set TEST_EMBEDDING_MODEL_DIR for the real model + pgvector + RAG check")
    encoder = LocalEmbedder(directory, 2)
    assert run_one(indexed[3], encoder)
    client.app.dependency_overrides[get_embedder] = lambda: encoder
    monkeypatch.setattr("app.research.rag.get_embedder", lambda: encoder)
    response = client.get(
        "/api/v1/search/semantic",
        params={"q": "帮我找解释 TCP 三次握手比较清楚的资料。", "mode": "semantic"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["chunk_id"] == str(indexed[1].id)
    turn = create(client, research).json()
    assert stream(client, turn).status_code == 200
    saved = history(client, research).json()["items"][-1]
    assert saved["context"]["citations"][0]["snippet"] == BODY


def test_research_ai_permission_and_current_session(
    client, research, indexed, db, accounts, monkeypatch
):
    db.add(UserPermission(user_id=accounts["student"].id, permission_code="ai.use", allowed=False))
    db.commit()
    assert client.post("/api/v1/research/conversations").status_code == 403
    assert create(client, research).status_code == 403
    row = db.scalar(select(UserPermission).where(UserPermission.user_id == accounts["student"].id))
    db.delete(row)
    db.commit()
    original = build_research

    def logout_during_retrieval(*args, **kwargs):
        from sqlalchemy import delete

        from app.models import AuthSession

        built = original(*args, **kwargs)
        db.execute(delete(AuthSession).where(AuthSession.user_id == accounts["student"].id))
        db.commit()
        return built

    monkeypatch.setattr("app.ai_reading.api.build_research", logout_during_retrieval)
    assert create(client, research).status_code == 401


def test_actual_context_truncation(db, indexed, catalog):
    for n in range(6):
        document(db, catalog, body=("连接的过程。" * 200), title=f"长资料{n}")
        assert run_one(indexed[3], indexed[2])
    data = ReadingRequest(config_id=uuid.uuid4(), scope="library", question="如何建立连接")
    built = build_research(db, data, KEY, indexed[2])
    assert built.info["truncated"] is True
    assert built.info["evidence"]
    assert cost(built.invocation.messages[0].content) + data.max_tokens + 512 <= data.token_budget


def test_library_conversation_prevents_destructive_downgrade(db, research):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import SQLAlchemyError

    migration = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    migration.attributes["connection"] = db.connection()
    with (
        pytest.raises(SQLAlchemyError, match="Refusing to discard library research conversations"),
        db.begin_nested(),
    ):
        command.downgrade(migration, "0007_ai_reading")


def test_embedding_retry_rejects_unparsed_or_deleted(client, db, indexed):
    login(client)
    indexed[0].processing_stage = "PARSE"
    db.commit()
    assert client.post(f"/api/v1/admin/embeddings/{indexed[0].id}/retry").status_code == 409
    from app.documents.service import now

    indexed[0].deleted_at = now()
    db.commit()
    assert client.post(f"/api/v1/admin/embeddings/{indexed[0].id}/retry").status_code == 404
