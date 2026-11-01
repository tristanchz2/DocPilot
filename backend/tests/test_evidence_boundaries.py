"""API/database/agent regressions with scripted models, not model-quality scores."""
import io
import json

import pytest

from app.services.llm.model_errors import ModelServiceError


@pytest.fixture(autouse=True)
def evidence_config(monkeypatch):
    for flag, value in {"AGENTS_ENABLED": "true", "VERIFICATION_ENABLED": "true",
                        "QUERY_EXPANSION_ENABLED": "false", "RETRIEVAL_GRADER_ENABLED": "false",
                        "VERIFICATION_MAX_REVISIONS": "1"}.items():
        monkeypatch.setenv(flag, value)


def project(client, documents=()):
    response = client.post('/api/projects', json={'title': 'Evidence boundaries', 'expert': 'basic'})
    assert response.status_code == 201, response.text
    project_id = response.json()['id']
    for filename, text in documents:
        uploaded = client.post(f'/api/projects/{project_id}/documents', files={
            'file': (filename, io.BytesIO(text.encode()), 'text/markdown')})
        assert uploaded.status_code == 201, uploaded.text
        document_id = uploaded.json()['document']['id']
        saved = client.get(f'/api/projects/{project_id}/documents/{document_id}').json()
        assert saved['status'] == 'ready' and saved['processing_stage'] == 'completed'
    return project_id


def answer_model(monkeypatch, answer):
    observed = []
    def respond(ctx, messages, tools):
        observed.append(list(ctx.sources.values()))
        return {'role': 'assistant', 'content': answer}
    monkeypatch.setattr('app.agents.graph.invoke_model', respond)
    return observed


def reviewer(monkeypatch, replies):
    observed = []
    replies = iter(replies)
    def review(ctx, messages, tools):
        observed.append((ctx.phase, messages))
        result = next(replies)
        if isinstance(result, Exception):
            raise result
        return {'role': 'assistant', 'content': json.dumps(result)}
    monkeypatch.setattr('app.agents.verification.invoke_model', review)
    return observed


def ask(client, project_id, question):
    response = client.post(f'/api/projects/{project_id}/chat', json={'query': question, 'mode': 'sparse'})
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_retrieval_stays_unverifiable_without_revision(signed_in, monkeypatch):
    project_id = project(signed_in)
    answer_model(monkeypatch, 'No supporting project passages were retrieved for taxi reimbursement.')
    calls = reviewer(monkeypatch, [{'classification': 'insufficient', 'reason': 'No passages were retrieved.'}])
    result = ask(signed_in, project_id, 'What is the taxi reimbursement limit?')
    assert result['sources'] == []
    report = result['verification']
    assert report['classification'] == 'insufficient'
    assert report['status'] == 'unverifiable'
    assert report['termination_reason'] == 'insufficient_evidence'
    assert report['revision_count'] == 0 and len(calls) == 1


def test_related_passage_does_not_make_unsupported_amount_verified(signed_in, monkeypatch):
    project_id = project(signed_in, [('policy.md', '# Travel\nTrain reimbursement is AUD 40 per trip.')])
    observed = answer_model(monkeypatch, 'Taxi reimbursement is AUD 40 [policy.md | Chunk #0].')
    reviewer(monkeypatch, [{'classification': 'insufficient', 'reason': 'The policy states a train limit, not a taxi limit.'}])
    result = ask(signed_in, project_id, 'What is the taxi reimbursement limit?')
    assert observed[0] and 'Train reimbursement' in observed[0][0].content
    assert result['sources'][0]['filename'] == 'policy.md'
    assert result['verification']['status'] == 'unverifiable'
    assert result['verification']['classification'] == 'insufficient'
    # The API retains the reviewed answer; its report must not falsely certify it.
    assert result['verification']['rounds'][0]['answer'] == result['answer']


def test_conflicting_limits_are_revised_with_both_sources(signed_in, monkeypatch):
    project_id = project(signed_in, [
        ('policy-a.md', '# Policy A\nThe train reimbursement limit is AUD 40 per trip.'),
        ('policy-b.md', '# Policy B\nThe train reimbursement limit is AUD 60 per trip.')])
    answer_model(monkeypatch, 'The approved train limit is AUD 40 [policy-a.md | Chunk #0].')
    corrected = ('The sources conflict: Policy A says AUD 40 [policy-a.md | Chunk #0], '
                 'while Policy B says AUD 60 [policy-b.md | Chunk #0]. No precedence is established.')
    calls = reviewer(monkeypatch, [
        {'classification': 'contradicted', 'reason': 'Policy B states AUD 60. Report both limits and the unresolved conflict.'},
        {'answer': corrected, 'changes': ['Reported both limits with their sources and removed unsupported precedence.']},
        {'classification': 'supported', 'reason': 'The answer accurately describes both sources and their unresolved disagreement.',
         'feedback_resolved': True}])
    result = ask(signed_in, project_id, 'What is the approved train reimbursement limit?')
    assert {s['filename'] for s in result['sources']} == {'policy-a.md', 'policy-b.md'}
    assert result['answer'] == corrected
    report = result['verification']
    assert report['status'] == 'pass' and report['revision_count'] == 1
    assert [r['decision']['classification'] for r in report['rounds']] == ['contradicted', 'supported']
    assert len(calls) == 3
    for _, messages in calls:
        text = json.dumps(messages)
        assert 'AUD 40' in text and 'AUD 60' in text


def test_explicit_replacement_evidence_reaches_answer_and_review(signed_in, monkeypatch):
    project_id = project(signed_in, [
        ('policy-a.md', '# Policy A\nThe train reimbursement limit is AUD 40 per trip.'),
        ('policy-c.md', '# Policy C\nPolicy C replaces Policy A for train journeys on or after 2026-02-01. '
                        'The train reimbursement limit is AUD 60 per trip.')])
    observed = answer_model(monkeypatch, 'For 2026-02-10 the limit is AUD 60: Policy C explicitly replaces '
                           'Policy A from 2026-02-01 [policy-c.md | Chunk #0].')
    calls = reviewer(monkeypatch, [{'classification': 'supported', 'reason': 'Policy C explicitly replaces Policy A before the journey date.'}])
    result = ask(signed_in, project_id, 'What train reimbursement limit applies on 2026-02-10?')
    assert len(observed[0]) == 2
    assert 'replaces Policy A' in json.dumps(calls[0][1])
    assert result['verification']['status'] == 'pass'
    assert result['verification']['revision_count'] == 0


def test_review_outage_is_not_missing_evidence(signed_in, monkeypatch):
    project_id = project(signed_in, [('policy.md', '# Travel\nTrain reimbursement is AUD 40 per trip.')])
    answer_model(monkeypatch, 'Train reimbursement is AUD 40 [policy.md | Chunk #0].')
    reviewer(monkeypatch, [ModelServiceError('timeout', code='provider_timeout')])
    result = ask(signed_in, project_id, 'What is the train reimbursement limit?')
    report = result['verification']
    assert result['sources']
    assert report['status'] == 'unavailable' and report['classification'] is None
    assert report['termination_reason'] == 'provider_timeout'


def test_retrieval_failure_does_not_become_no_answer(signed_in, monkeypatch):
    from app.repositories.retrieval import RetrievalSearchError
    project_id = project(signed_in)
    called = answer_model(monkeypatch, 'Must not be generated.')
    def failed_search(*args, **kwargs):
        raise RetrievalSearchError('database unavailable')
    monkeypatch.setattr('app.services.rag.retrieval_service.hybrid_search_chunks', failed_search)
    response = signed_in.post(f'/api/projects/{project_id}/chat', json={'query': 'Train reimbursement?', 'mode': 'sparse'})
    assert response.status_code == 400, response.text
    assert 'answer' not in response.json() and not called
    assert 'retrieval failed' in response.json()['detail'].lower()
