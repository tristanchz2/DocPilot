"""Offline ranking contracts; optional local-model and temporary-table SQL checks."""
import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import database as db
from app.services.rag import reranker_service as rank
from app.services.rag import retrieval_service as retrieval
from app.services.rag.query_expansion_service import expand_query
from app.agents.context import AgentContext
from app.agents.config import AgentConfig
from app.services.llm.cancellable_chat_service import CURRENT_TRANSPORT


def chunks(count=8):
    return [{'id':i,'document_id':1,'project_id':3,'filename':'source.txt','chunk_index':i,
             'content':f'Original passage {i}','token_count':4,'rrf_score':1/(60+i+1)} for i in range(count)]


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('RERANKER_ENABLED','true')
    monkeypatch.setenv('RERANKER_MODEL',rank.DEFAULT_MODEL)


def fake_model(monkeypatch, predict):
    monkeypatch.setattr(rank,'load_ranker',lambda *args:SimpleNamespace(rerank=predict))


def test_candidate_outside_original_top5_can_be_promoted_without_text_mutation(monkeypatch):
    source=chunks(12);seen=[]
    def predict(request):
        seen.append(request.query)
        return [{'id':p['id'],'score':p['id']/20,'text':'UNTRUSTED REPLACEMENT'} for p in request.passages]
    fake_model(monkeypatch,predict)
    result,meta=rank.rerank('original question',source,5)
    assert [p['id'] for p in result]==[11,10,9,8,7]
    assert result[0]['content']=='Original passage 11' and result[0]['rrf_score']==source[11]['rrf_score']
    assert 'rerank_score' not in source[11]
    assert meta['status']=='applied' and seen==['original question']*2


@pytest.mark.parametrize('output',[
    [{'id':0,'score':float('nan')}],
    [{'id':99,'score':.9}],
    [{'id':0,'score':.9},{'id':0,'score':.8}],
    [{'id':0,'score':.9}],
])
def test_invalid_reranker_output_keeps_rrf_order_and_reports_fallback(monkeypatch,output):
    fake_model(monkeypatch,lambda _:output)
    source=chunks(2)
    result,meta=rank.rerank('query',source,1)
    assert result==source[:1] and meta['status']=='unavailable'


def test_disabled_sparse_and_empty_do_not_load_a_model(monkeypatch):
    loader=Mock(side_effect=AssertionError('Must not load'))
    monkeypatch.setattr(rank,'load_ranker',loader)
    assert rank.rerank('q',chunks(),3,mode='sparse')[1]['status']=='disabled'
    assert rank.rerank('q',[],3)[1]['status']=='skipped'
    monkeypatch.setenv('RERANKER_ENABLED','false')
    assert rank.rerank('q',chunks(),3)[1]['status']=='disabled'
    loader.assert_not_called()


def test_missing_weights_do_not_download_during_request(monkeypatch,tmp_path):
    monkeypatch.setenv('RERANKER_CACHE_DIR',str(tmp_path))
    monkeypatch.setattr('flashrank.Ranker',Mock(side_effect=AssertionError('Must not instantiate/download')))
    _,meta=rank.rerank('query',chunks(2),1)
    assert meta['status']=='unavailable'


def test_cancellation_is_not_swallowed_as_rrf_fallback(monkeypatch):
    token=CURRENT_TRANSPORT.set(SimpleNamespace(stopped=SimpleNamespace(is_set=lambda:True)))
    try:
        with pytest.raises(RuntimeError,match='cancelled'):rank.rerank('q',chunks(),5)
    finally:CURRENT_TRANSPORT.reset(token)


def test_retrieval_expands_candidate_pool_but_reranks_original_question(monkeypatch):
    monkeypatch.setattr(retrieval,'get_user_settings',lambda _: {})
    monkeypatch.setattr(retrieval,'generate_query_embedding',lambda *args:[1.,0.])
    search=Mock(return_value=chunks(20));monkeypatch.setattr(retrieval,'hybrid_search_chunks',search)
    seen=[]
    def predict(request):
        seen.append(request.query)
        return [{'id':p['id'],'score':p['id']/30} for p in request.passages]
    fake_model(monkeypatch,predict)
    result=retrieval.retrieve_project_chunks(3,2,'original',top_k=5,document_ids=[1],expansion_terms=('extra',))
    assert search.call_args.kwargs['limit']==20 and search.call_args.kwargs['document_ids']==[1]
    assert all(q=='original' for q in seen)
    assert result.total_retrieved==5 and result.chunks[0].id==19 and result.reranking['status']=='applied'


def test_concept_selection_receives_original_query_embedding(monkeypatch):
    from app.services.rag import query_expansion_service as expansion
    embed=Mock(return_value=[1.,0.]);lookup=Mock(return_value=[{'name':'Company','description':'Organization','document_id':1,'filename':'company.txt'}])
    monkeypatch.setattr(expansion,'generate_query_embedding',embed)
    monkeypatch.setattr(db,'list_expansion_concepts',lookup)
    ctx=AgentContext(3,2,'academic',{'embedding_provider':'ollama'},AgentConfig())
    ctx.authorize=Mock();ctx.check=Mock(return_value=180)
    model=Mock(return_value={'content':'{"terms":["departments"]}'})
    expand_query(ctx,'leadership',model)
    embed.assert_called_once_with('leadership',ctx.settings)
    lookup.assert_called_once_with(3,2,query='leadership',query_vector=[1.,0.])
    assert json.loads(model.call_args.args[1][1]['content'])['document_concepts'][0]['name']=='Company'


@pytest.mark.skipif(os.getenv('RANKING_MODEL_TESTS')!='1',reason='Requires preloaded local weights')
def test_real_local_cross_encoder_prefers_answer_evidence():
    source=chunks(2)
    source[0]['content']='Bananas are yellow fruits grown in tropical regions.'
    source[1]['content']='Paris is the capital city of France.'
    result,meta=rank.rerank('What is the capital of France?',source,1)
    assert meta['status']=='applied' and result[0]['id']==1


@pytest.mark.skipif(os.getenv('RANKING_DB_TESTS')!='1',reason='Requires PostgreSQL/pgvector')
def test_real_sql_ranks_late_concepts_and_excludes_other_users_deleted_and_duplicates(monkeypatch):
    # Temporary tables shadow production names only in this connection; no persistent writes.
    with db.connect() as conn:
        conn.execute('CREATE TEMP TABLE projects (id int, user_id int) ON COMMIT DROP')
        conn.execute('CREATE TEMP TABLE concepts (id int, project_id int, name text, description text, embedding vector) ON COMMIT DROP')
        conn.execute('CREATE TEMP TABLE concept_chunks (concept_id int, document_id int) ON COMMIT DROP')
        conn.execute('CREATE TEMP TABLE project_documents (id int, project_id int, filename text, deleted_at timestamp, status text, processing_stage text) ON COMMIT DROP')
        conn.execute("INSERT INTO projects VALUES (1,10),(2,20)")
        conn.execute("INSERT INTO project_documents VALUES (1,1,'valid.txt',NULL,'ready','completed'),(2,1,'deleted.txt',now(),'ready','completed'),(3,2,'private.txt',NULL,'ready','completed'),(4,1,'another.txt',NULL,'ready','completed')")
        conn.execute("INSERT INTO concepts VALUES (1,1,'Cooking','Food','[0,1]'),(100,1,'Company leadership','Departments and roles','[1,0]'),(101,1,'Company leadership deleted','Departments','[1,0]'),(102,2,'Company leadership private','Departments','[1,0]'),(103,1,'Leadership legacy','No vector',NULL),(104,1,'Leadership wrong dimension','Legacy','[1,0,0]')")
        conn.execute('INSERT INTO concept_chunks VALUES (1,1),(100,1),(100,4),(101,2),(102,3),(103,1),(104,1)')
        monkeypatch.setattr(db,'connect',lambda:nullcontext(conn))
        result=db.list_expansion_concepts(1,10,query='company leadership',query_vector=[1.,0.])
        identities=[r['id'] for r in result]
        assert identities[0]==100 and identities.count(100)==1
        assert 101 not in identities and 102 not in identities and 1 not in identities
        assert db.list_expansion_concepts(1,20,query='leadership',query_vector=[1.,0.])==[]
        lexical=db.list_expansion_concepts(1,10,query='leadership')
        assert 103 in [r['id'] for r in lexical]
        invalid_vector=db.list_expansion_concepts(1,10,query='leadership',query_vector=[float('nan'),0.])
        assert [r['id'] for r in invalid_vector]==[r['id'] for r in lexical]
        assert db.list_expansion_concepts(1,10,query='unrelatedzzzz')==[]
