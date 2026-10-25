import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import database as db
from app.agents.config import AgentConfig
from app.agents.context import AgentContext
from app.core.retrieval_errors import RetrievalUnavailableError
from app.core.strict_json import strict_json_loads
from app.services.llm.llm_json import json_object, JsonReplyError
from app.services.rag import query_expansion_service as expansion
from app.services.rag import retrieval_service as retrieval


def context():
    ctx=AgentContext(3,2,'academic',{},AgentConfig())
    ctx.authorize=Mock();ctx.check=Mock(return_value=180)
    return ctx


@pytest.mark.parametrize('vector',[None,[],[0.,0.],[float('nan'),1.],[True,1.],[1.,0.,0.]])
def test_dense_invalid_embedding_never_calls_sparse_database_search(monkeypatch,vector):
    monkeypatch.setattr(retrieval,'get_user_settings',lambda _: {'embedding_dimension':2})
    monkeypatch.setattr(retrieval,'generate_query_embedding',lambda *a:vector)
    search=Mock();monkeypatch.setattr(retrieval,'hybrid_search_chunks',search)
    with pytest.raises(RetrievalUnavailableError) as error:
        retrieval.retrieve_project_chunks(3,2,'student aid',mode='dense')
    assert error.value.code=='dense_embedding_unavailable'
    search.assert_not_called()


def test_http_dense_failure_is_503_not_a_successful_empty_result(monkeypatch):
    from app.routers import retrieval as routes
    app=FastAPI();app.include_router(routes.router)
    app.dependency_overrides[routes.current_user]=lambda:{'id':2}
    monkeypatch.setattr(routes,'find_project_by_id',lambda *a:{'id':3})
    monkeypatch.setattr(routes,'retrieve_project_chunks',Mock(side_effect=RetrievalUnavailableError('Embedding unavailable','dense_embedding_unavailable')))
    with TestClient(app) as client:
        result=client.post('/api/projects/3/retrieval',json={'query':'student aid','mode':'dense'})
    assert result.status_code==503 and result.json()['detail']['code']=='dense_embedding_unavailable'


def test_dense_sql_failure_propagates_instead_of_becoming_sparse_success(monkeypatch):
    conn=Mock()
    conn.execute.side_effect=[SimpleNamespace(fetchall=lambda:[{'id':1}]),psycopg.OperationalError('mock')]
    monkeypatch.setattr(db,'connect',lambda:nullcontext(conn))
    with pytest.raises(RetrievalUnavailableError) as error:
        db.hybrid_search_chunks(3,2,'student aid',[1.,0.],dense_weight=1,sparse_weight=0)
    assert error.value.code=='dense_search_unavailable'
    assert len(conn.execute.call_args_list)==2
    assert all('ts_rank_cd' not in call.args[0] for call in conn.execute.call_args_list)


@pytest.mark.parametrize('failure',[TimeoutError('private'),psycopg.OperationalError('private'),psycopg.errors.QueryCanceled('private')])
def test_optional_concept_failure_falls_back_once_without_llm(monkeypatch,failure):
    monkeypatch.setattr(expansion,'generate_query_embedding',lambda *a:None)
    lookup=Mock(side_effect=failure);monkeypatch.setattr(db,'list_expansion_concepts',lookup)
    ctx=context();model=Mock()
    assert expansion.expand_query(ctx,'leadership',model)==()
    assert expansion.expand_query(ctx,'leadership',model)==()
    lookup.assert_called_once();model.assert_not_called()


@pytest.mark.parametrize('message',['Agent request cancelled.','Access revoked','Agent request reached its total deadline.'])
def test_concept_timeout_does_not_swallow_cancellation_or_lost_access(monkeypatch,message):
    monkeypatch.setattr(expansion,'generate_query_embedding',lambda *a:None)
    monkeypatch.setattr(db,'list_expansion_concepts',Mock(side_effect=psycopg.errors.QueryCanceled('query stopped')))
    ctx=context();ctx.authorize.side_effect=[None,None,RuntimeError(message)]
    with pytest.raises(RuntimeError,match=message):expansion.expand_query(ctx,'leadership',Mock())


def test_no_budget_skips_embedding_and_concepts_and_model(monkeypatch):
    embed=Mock();lookup=Mock();model=Mock()
    monkeypatch.setattr(expansion,'generate_query_embedding',embed)
    monkeypatch.setattr(db,'list_expansion_concepts',lookup)
    ctx=context();ctx.can_start=Mock(return_value=False)
    assert expansion.expand_query(ctx,'leadership',model)==()
    embed.assert_not_called();lookup.assert_not_called();model.assert_not_called()


@pytest.mark.parametrize('raw',['{"terms":[],"terms":["second"]}','{"nested":{"x":1,"x":2}}',
                               '{"x":NaN}','{"x":Infinity}','{"x":1e999}'])
def test_production_json_rejects_ambiguous_and_nonfinite_values(raw):
    with pytest.raises(ValueError):strict_json_loads(raw)
    with pytest.raises(JsonReplyError):json_object(raw)


def test_expansion_duplicate_keys_fall_back_without_retry(monkeypatch):
    monkeypatch.setattr(expansion,'generate_query_embedding',lambda *a:None)
    monkeypatch.setattr(db,'list_expansion_concepts',lambda *a,**k:[])
    model=Mock(return_value={'content':'{"terms":["first"],"terms":["second"]}'})
    ctx=context()
    assert expansion.expand_query(ctx,'q',model)==()
    assert expansion.expand_query(ctx,'q',model)==()
    model.assert_called_once()


def test_grader_and_verifier_reject_duplicate_verdict_fields():
    from app.schemas.chat import ChatSourceItem
    from app.services.rag.retrieval_grader_service import grade_retrieval
    from app.agents.verification import classify_answer
    ctx=context();ctx.question='q';ctx.validate_sources=Mock()
    ctx.sources[(1,0)]=ChatSourceItem(document_id=1,filename='a.txt',chunk_index=0,content='A fact')
    raw='{"coverage":"insufficient","coverage":"sufficient","summary":"All supported","passages":[{"document_id":1,"chunk_index":0,"relevance":"relevant"}],"missing_aspects":[],"suggested_query":""}'
    model=Mock(return_value={'content':raw})
    assert grade_retrieval(ctx,model)['coverage']=='unavailable'
    model.assert_called_once()
    verdict=Mock(return_value={'content':'{"classification":"contradicted","classification":"supported","reason":"A fact"}'})
    assert classify_answer(ctx,'q','answer',verdict,1).status=='unavailable'
    verdict.assert_called_once()
