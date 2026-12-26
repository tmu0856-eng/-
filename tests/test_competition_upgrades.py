"""针对图谱跨版本归并、Agent 跨模块工具、远程精排 API 与评审一键体验的测试。"""
import json
import pytest

from fastapi.testclient import TestClient

from backend import agent, app as app_module, db, reranker, research, visual


def _init_temp_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db, 'DATA', tmp_path)
    db.init()


def _seed_paper(pid, title, *, arxiv_id='', version=None, year='', refs_text=''):
    meta = {'publication': {'date': f'{year}-06-01'}} if year else {}
    db.execute(
        'INSERT INTO papers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (pid, f'{pid}.pdf', title, 'Author A', 'Abstract', f'sha-{pid}', version,
         arxiv_id, 2, 'ready', '', f'2026-01-01T00:00:0{version or 1}+00:00', json.dumps(meta)),
    )
    db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?)', (pid, 1, title, '[]', 600, 800))
    db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?)', (pid, 2, f'References\n{refs_text}', '[]', 600, 800))


def test_graph_uses_only_selected_versions_and_original_page(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    for version in (1, 7):
        _seed_paper(f'v{version}', 'An Example Research Paper', arxiv_id='2002.12345', version=version,
                    refs_text='[1] Doe. Previously Published Results. 2017.' if version == 1 else '')
    _seed_paper('target', 'Previously Published Results', arxiv_id='1702.12345')
    session = agent.Session(['v7', 'target'], False)
    detail = session.execute('query_citation_graph', '{"paper_id":"v7"}')[0]
    assert not detail['cites'] and detail['paper']['out_degree'] == 0
    for scope in (['v1', 'target'], None):
        session = agent.Session(scope, False)
        detail = session.execute('query_citation_graph', '{"paper_id":"target"}')[0]
        assert detail['sources'][0]['paper_id'] == 'v1' and detail['sources'][0]['page'] == 2
        if scope:
            assert detail['cited_by'][0]['paper_id'] == 'v1'
    diff = session.execute('compare_paper_versions', '{"left_paper_id":"v1","right_paper_id":"v7"}')[0]
    assert [(s['paper_id'], s['page']) for s in diff['sources']] == [('v1', 2)]
    assert not diff['changes'][0]['after_parts']


@pytest.mark.parametrize('label,value,quote', [
    ('Base','99.9','Base 27.3'), ('Other','27.3','Base 27.3'),
    ('Base','7.3','Base 27.3'), ('Base','27.3','Base 27.3 invented'),
])
def test_tables_reject_unverified_rows(monkeypatch, tmp_path, label, value, quote):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('p', 'Training results')
    session = agent.Session(None, False)
    session.remember([{'chunk_id':'c', 'paper_id':'p', 'title':'Training results',
                       'text':'Base 27.3', 'page':2}])
    payload = {'title':'Scores', 'columns':['Model', 'BLEU'], 'rows':[[label, value]],
               'row_sources':[{'source_id':'S1','quote':quote}]}
    assert session.execute('build_comparison_table', json.dumps(payload))[3] == 'rejected'
    assert not session.tables


def test_no_chart_without_real_source(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('p', 'Example')
    session = agent.Session(None, False)
    args = {'labels':['Base','Big'], 'series':{'BLEU':[27.3,28.4]},
            'row_sources':[{'source_id':'S1','quote':q} for q in ('Base 27.3','Big 28.4')]}
    assert session.execute('generate_chart', json.dumps(args))[3] == 'rejected'
    assert not session.charts and not list((tmp_path/'charts').iterdir())


def test_citation_graph_merges_versions(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('p-v1', 'Attention Is All You Need', arxiv_id='1706.03762', version=1, year='2017')
    _seed_paper('p-v7', 'Attention Is All You Need', arxiv_id='1706.03762', version=7, year='2017')
    _seed_paper('p-scan', 'Attention Is All You Need', arxiv_id='', version=None, year='')
    _seed_paper(
        'p-bert',
        'BERT: Pre-training of Deep Bidirectional Transformers',
        arxiv_id='1810.04805',
        version=2,
        year='2018',
        refs_text='[1] Vaswani et al. Attention Is All You Need. arXiv:1706.03762, 2017.',
    )

    graph = research.citation_graph()
    assert len(graph['nodes']) == 2
    assert graph['merged_duplicates'] == 2
    assert len(graph['edges']) == 1

    attn = next(n for n in graph['nodes'] if 'Attention' in n['title'])
    assert attn['id'] == 'p-v7'
    assert attn['version_count'] == 3
    assert set(attn['version_ids']) == {'p-v1', 'p-v7', 'p-scan'}
    assert attn['year'] == '2017'
    assert attn['in_degree'] == 1
    assert graph['edges'][0]['source'] == 'p-bert'
    assert graph['edges'][0]['target'] == 'p-v7'


def test_agent_graph_and_chart_tools(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('p-v7', 'Attention Is All You Need', arxiv_id='1706.03762', version=7, year='2017')
    _seed_paper(
        'p-bert',
        'BERT: Pre-training of Deep Bidirectional Transformers',
        arxiv_id='1810.04805',
        version=2,
        year='2018',
        refs_text='[1] Vaswani et al. Attention Is All You Need. 2017.',
    )

    session = agent.Session(None, external=False)
    out, _, note, state = session.execute('query_citation_graph', json.dumps({'limit': 5}))
    assert state == 'done'
    assert out['total_papers'] == 2
    assert out['total_edges'] == 1
    assert '引用图谱' in note
    assert len(session.sources) >= 1

    detail, _, _, detail_state = session.execute('query_citation_graph', json.dumps({'paper_id': 'p-v7', 'limit': 5}))
    assert detail_state == 'done'
    assert len(detail['cited_by']) == 1
    assert detail['cited_by'][0]['paper_id'] == 'p-bert'

    bad_chart, _, _, bad_state = session.execute(
        'generate_chart',
        json.dumps({'kind': 'bar', 'x_label': 'Model', 'labels': ['Base', 'Big'], 'series': {'BLEU': [27.3]}}),
    )
    assert bad_state == 'rejected'
    assert 'error' in bad_chart

    db.execute('INSERT INTO chunks VALUES(?,?,?,?,?,?)',
               ('scores', 'p-v7', 1, 'BLEU: Base 27.3, Big 28.4.', '[]', None))
    source = session.execute('read_page', json.dumps({'paper_id': 'p-v7', 'page': 1}))[0]['sources'][0]
    refs = [{'source_id': source['source_id'], 'quote': q} for q in ('Base 27.3', 'Big 28.4')]
    swapped = {'labels':['Base','Big'], 'series':{'BLEU':[28.4,27.3]},
               'row_sources':[{'source_id':source['source_id'],'quote':source['text']}] * 2}
    assert session.execute('generate_chart', json.dumps(swapped))[3] == 'rejected'
    assert not session.charts
    chart_out, _, chart_note, chart_state = session.execute(
        'generate_chart',
        json.dumps({'kind': 'bar', 'x_label': 'Model', 'labels': ['Base', 'Big'], 'series': {'BLEU': [27.3, 28.4]},
                    'row_sources': refs}),
    )
    assert chart_state == 'done'
    assert '对比图表' in chart_note
    assert len(session.charts) == 1
    assert chart_out['image'].endswith('.png')
    assert (tmp_path / 'charts' / f"{chart_out['chart_id']}.png").is_file()


def test_agent_version_diff_visual_and_table_tools(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('p-v1', 'Attention Is All You Need', arxiv_id='1706.03762', version=1, year='2017')
    _seed_paper('p-v7', 'Attention Is All You Need', arxiv_id='1706.03762', version=7, year='2017')
    db.execute('UPDATE pages SET text=? WHERE paper_id=? AND page=1', ('We train on 8 P100 GPUs.\nOriginal sentence.', 'p-v1'))
    db.execute('UPDATE pages SET text=? WHERE paper_id=? AND page=1', ('We train on 8 P100 GPUs.\nRevised sentence in v7.', 'p-v7'))

    # 写入一条缓存的视觉公式识别结果，供 Agent 直接零费用读取
    monkeypatch.setenv('LLM_MODEL', 'test-vision')
    key = visual._VERSION + ':test-vision:sha-p-v7'
    vis_payload = {
        'page': 1,
        'formulas': [{'label': '(1)', 'latex': r'\mathrm{Attention}(Q,K,V)=\mathrm{softmax}(QK^T/\sqrt{d_k})V', 'uncertainty': ''}],
        'tables': [{'caption': 'Table 1', 'rows': [['Model', 'BLEU'], ['Base', '27.3']]}],
        'figures': [],
    }
    db.execute('INSERT INTO visual_pages VALUES(?,?,?,?)', ('p-v7', 1, key, json.dumps(vis_payload)))

    session = agent.Session(None, external=False)

    # 1. compare_paper_versions
    diff_out, _, diff_note, diff_state = session.execute(
        'compare_paper_versions',
        json.dumps({'left_paper_id': 'p-v1', 'right_paper_id': 'p-v7', 'max_changes': 5}),
    )
    assert diff_state == 'done'
    assert diff_out['change_count'] >= 1
    assert '版本对比' in diff_note

    # 2. inspect_page_visual (复用缓存)
    vis_out, _, vis_note, vis_state = session.execute(
        'inspect_page_visual',
        json.dumps({'paper_id': 'p-v7', 'page': 1, 'parse_if_missing': False}),
    )
    assert vis_state == 'done'
    assert vis_out['cached'] is True
    assert len(vis_out['formulas']) == 1
    assert len(session.visuals) == 1
    assert '公式 1 条' in vis_note

    # 3. build_comparison_table
    bad_tbl, _, _, bad_tbl_state = session.execute(
        'build_comparison_table',
        json.dumps({'title': '对比表', 'columns': ['模型', 'BLEU'], 'rows': [['Base']]}),
    )
    assert bad_tbl_state == 'rejected'
    assert 'error' in bad_tbl

    tbl_out, _, tbl_note, tbl_state = session.execute(
        'build_comparison_table',
        json.dumps({'title': 'Transformer 版本对比', 'columns': ['版本', '改动说明'],
                    'rows': [['v1', 'Original sentence'], ['v7', 'Revised sentence']],
                    'row_sources': [{'source_id': s['source_id'], 'quote': s['text']} for s in diff_out['sources']]}),
    )
    assert tbl_state == 'done'
    assert tbl_out['row_count'] == 2
    assert len(session.tables) == 1
    assert '结构化对比表' in tbl_note


def test_reranker_api_provider(monkeypatch):
    monkeypatch.setenv('RERANKER_PROVIDER', 'api')
    monkeypatch.setenv('RERANKER_MODEL', 'BAAI/bge-reranker-v2-m3')
    monkeypatch.setenv('RERANKER_BASE_URL', 'https://api.example.com/v1')
    monkeypatch.setenv('RERANKER_API_KEY', 'sk-test')

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {'results': [{'index': 1, 'relevance_score': 0.92}, {'index': 0, 'relevance_score': 0.31}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None, headers=None):
            captured['url'] = url
            captured['payload'] = json
            captured['headers'] = headers
            return FakeResponse()

    monkeypatch.setattr(reranker.httpx, 'Client', FakeClient)

    assert reranker.configured() is True
    info = reranker.status()
    assert info['provider'] == 'api'
    assert info['revision'] == 'api:BAAI/bge-reranker-v2-m3'

    ranked = reranker.rerank('optimizer', [{'chunk_id': 'c0', 'text': 'low'}, {'chunk_id': 'c1', 'text': 'high'}])
    assert captured['url'] == 'https://api.example.com/v1/rerank'
    assert [c['chunk_id'] for c in ranked] == ['c1', 'c0']
    assert ranked[0]['rerank_score'] == 0.92


def test_quick_login_toggle(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    monkeypatch.setenv('DEMO_PASSWORD', 'StrongDemoPass123!')
    monkeypatch.setenv('DEMO_QUICK_LOGIN', '0')
    client = TestClient(app_module.app)

    status_off = client.get('/api/auth/status').json()
    assert status_off['enabled'] is True
    assert status_off['quick_login'] is False
    assert client.post('/api/auth/quick-login').status_code == 403

    monkeypatch.setenv('DEMO_QUICK_LOGIN', '1')
    status_on = client.get('/api/auth/status').json()
    assert status_on['quick_login'] is True
    res = client.post('/api/auth/quick-login')
    assert res.status_code == 200
    assert client.get('/api/auth/status').json()['authenticated'] is True


def test_lineage_includes_only_strict_chronology(monkeypatch, tmp_path):
    _init_temp_db(monkeypatch, tmp_path)
    _seed_paper('a', 'Learning On Small Sample Sizes', year=2018)
    _seed_paper('b', 'Generalization For Long Range Models', year=2020,
                refs_text='[1] Doe. Learning On Small Sample Sizes. 2018.')
    _seed_paper('c', 'Evaluating Independent Methods', year=2023,
                refs_text='[1] Doe. Generalization For Long Range Models. 2020.')
    graph = research.citation_graph()
    assert graph['lineages']['b'] == ['a', 'b', 'c']
    assert all(e['chronological'] and e['page'] == 2 and e['evidence'] for e in graph['edges'])
    db.execute("UPDATE papers SET metadata='{}' WHERE id='b'")
    graph = research.citation_graph()
    assert len(graph['edges']) == 2
    assert graph['lineages']['b'] == ['b']
