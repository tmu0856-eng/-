"""段落翻译接口、缓存与导出的离线验证。"""
import json

import pytest
from fastapi.testclient import TestClient

from backend import db, llm
from backend.app import app


@pytest.fixture
def reader(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DATA', tmp_path)
    monkeypatch.setenv('LLM_MODEL', 'test')
    db.init()
    blocks = [{'text': 'Calculate $v_1 = 3$ using `x=5` at [1, 2].', 'bbox': [10, 20, 60, 30]},
              {'text': 'Accuracy reached 94.6% across 3 datasets.', 'bbox': [10, 40, 80, 50]},
              {'text': 'Following the same approach.', 'bbox': []}]
    db.execute("INSERT INTO papers(id,title,status,page_count) VALUES('x','Test','ready',1)")
    db.execute("INSERT INTO pages VALUES('x',1,?,?,100,100)", ('Example', db.encode(blocks)))
    calls = []

    def translate(prompt, payload, structured):
        assert structured
        rows = json.loads(payload)['blocks']
        calls.append(rows)
        return {'blocks': [{'id': row['id'], 'text': '译文 ' + row['text']} for row in reversed(rows)]}

    monkeypatch.setattr(llm, 'complete', translate)
    return TestClient(app), calls


URL = '/api/papers/x/parallel'


def test_partial_cache_restores_protected_text_and_exports_in_order(reader, monkeypatch):
    client, calls = reader
    first = client.post(URL, json={'block_index': 0}).json()
    assert '⟦K2⟧' in calls[0][0]['text'] and '[1, 2]' not in calls[0][0]['text']
    assert '$v_1 = 3$ using `x=5` at [1, 2]' in first['blocks'][0]['text']
    assert client.get('/api/papers/x/translations.md').status_code == 404
    full = client.post(URL, json={}).json()
    assert [r['id'] for r in calls[1]] == [1, 2]
    assert [r['index'] for r in full['blocks']] == [0, 1, 2]
    assert full['blocks'][1]['bbox'] == [10, 40, 80, 50]
    assert client.post(URL, json={}).json()['cached'] and len(calls) == 2
    text = client.get('/api/papers/x/translations.md').text
    assert text.index('Calculate') < text.index('94.6%') < text.index('Following')
    monkeypatch.setenv('LLM_MODEL', 'changed')
    assert not client.post(URL, json={}).json()['cached']
    db.execute("UPDATE pages SET blocks='[]' WHERE paper_id='x'")
    assert client.post(URL, json={}).json()['blocks'][0]['text'] == '译文 Example'
    db.execute("DELETE FROM papers WHERE id='x'")
    assert not db.rows('SELECT * FROM block_translations')


@pytest.mark.parametrize('bad', [-1, 3, True, '0'])
def test_invalid_index(reader, bad):
    client, calls = reader
    assert client.post(URL, json={'block_index': bad}).status_code == 422
    assert not calls


@pytest.mark.parametrize('bad', ['duplicate', 'number', 'percent', 'placeholder', 'missing'])
def test_bad_batch_is_not_saved(reader, monkeypatch, bad):
    client, _ = reader

    def corrupt(prompt, payload, structured):
        rows = json.loads(payload)['blocks']
        if bad == 'duplicate':
            rows[2]['id'] = 1
        elif bad == 'number':
            rows[1]['text'] = rows[1]['text'].replace('94.6', '94.7')
        elif bad == 'percent':
            rows[1]['text'] = rows[1]['text'].replace('%', '')
        elif bad == 'placeholder':
            rows[0]['text'] = rows[0]['text'].replace('⟦K0⟧', '⟦K1⟧')
        else:
            rows.pop()
        return {'blocks': rows}

    monkeypatch.setattr(llm, 'complete', corrupt)
    assert client.post(URL, json={}).status_code == 503
    assert not db.rows('SELECT * FROM block_translations')
    assert not db.rows('SELECT * FROM translations')
