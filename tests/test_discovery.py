"""检查检索失败、有界重试与真实持久化缓存回退。"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import db, research
from backend.app import app

FEED = b'''<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title>
<summary>A real-format fixture about attention. https://github.com/example/project</summary>
<published>2017-06-12T00:00:00Z</published><author><name>Fixture Author</name></author></entry></feed>'''


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DATA',tmp_path/'data')
    monkeypatch.setattr(research,'_wait_for_arxiv',lambda:None)
    monkeypatch.setattr(research,'ARXIV_RETRY_AT',0.)
    research.CACHE.clear()
    with TestClient(app) as value:
        yield value
    research.CACHE.clear()


def transport(monkeypatch,handler):
    original=httpx.Client
    monkeypatch.setattr(research.httpx,'Client',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))


def seed_cache(minutes=10):
    stamp=(datetime.now(timezone.utc)-timedelta(minutes=minutes)).isoformat()
    db.execute('INSERT OR REPLACE INTO discovery_cache VALUES(?,?,?,?)',(research._search_cache_key('attention'),12,stamp,db.encode(research._parse_arxiv(FEED))))
    return stamp


def test_success_and_persistent_cache_avoid_repeated_network_calls(client,monkeypatch):
    calls=[]
    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    first=client.get('/api/discover',params={'query':'attention'})
    assert first.status_code==200
    assert first.json()[0]['retrieval']['cache_state']=='fresh'
    research.CACHE.clear()  # A new server process can recover from SQLite as well.
    second=client.get('/api/discover',params={'query':'attention'})
    assert len(calls)==1
    assert second.json()[0]['retrieval']['cache_state']=='cached'
    assert second.json()[0]['id']=='1706.03762v7'


@pytest.mark.parametrize('failure',['timeout','http503','invalid_xml'])
def test_retry_once_then_return_verified_feed(client,monkeypatch,failure):
    calls=[]
    def handler(request):
        calls.append(request.url.host)
        if len(calls)==1:
            if failure=='timeout':raise httpx.ReadTimeout('fixture timeout',request=request)
            if failure=='http503':return httpx.Response(503,text='temporarily unavailable')
            return httpx.Response(200,text='<html>not an Atom feed</html>')
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==200
    assert len(response.json())==1
    assert calls==['export.arxiv.org','arxiv.org']


def test_both_hosts_fail_with_actionable_arxiv_error(client,monkeypatch):
    calls=[]
    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(503,text='upstream failed')
    transport(monkeypatch,handler)
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==502
    assert len(calls)==2
    assert response.json()['code']=='arxiv_unavailable'
    assert 'arXiv' in response.json()['detail']
    assert 'PDF' in response.json()['detail']
    assert '未生成虚构结果' not in response.json()['detail']


def test_rate_limit_is_not_retried_immediately(client,monkeypatch):
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(429,headers={'Retry-After':'120'})
    transport(monkeypatch,handler)
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==503
    assert response.json()['code']=='arxiv_rate_limited'
    assert len(calls)==1


def test_outage_can_serve_time_labelled_recent_cache(client,monkeypatch):
    stamp=seed_cache()
    transport(monkeypatch,lambda r:httpx.Response(503))
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==200
    meta=response.json()[0]['retrieval']
    assert meta['cache_state']=='stale'
    assert meta['fetched_at']==stamp


def test_expired_cache_is_not_presented_as_current(client,monkeypatch):
    seed_cache(minutes=25*60)
    transport(monkeypatch,lambda r:httpx.Response(503))
    assert client.get('/api/discover',params={'query':'attention'}).status_code==502


def test_atom_query_error_does_not_look_like_empty_success(client,monkeypatch):
    error=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#incorrect_id_format</id><title>Error</title></entry></feed>'
    transport(monkeypatch,lambda r:httpx.Response(200,content=error))
    response=client.get('/api/discover',params={'query':'incorrect query'})
    assert response.status_code==422
    assert response.json()['code']=='arxiv_invalid_query'


def test_empty_atom_feed_is_a_valid_empty_result(client,monkeypatch):
    transport(monkeypatch,lambda r:httpx.Response(200,content=b'<feed xmlns="http://www.w3.org/2005/Atom"/>'))
    response=client.get('/api/discover',params={'query':'nonexistent fixture'})
    assert response.status_code==200 and response.json()==[]


@pytest.mark.parametrize('query',['1706.03762v7','https://arxiv.org/abs/1706.03762v7'])
def test_identifier_search_uses_id_list(client,monkeypatch,query):
    def handler(request):
        assert request.url.params['id_list']=='1706.03762v7'
        assert 'search_query' not in request.url.params
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    assert client.get('/api/discover',params={'query':query}).json()[0]['id']=='1706.03762v7'


def test_legacy_arxiv_identifier_keeps_category(client,monkeypatch):
    feed=FEED.replace(b'1706.03762v7',b'hep-th/9901001')
    transport(monkeypatch,lambda r:httpx.Response(200,content=feed))
    result=client.get('/api/discover',params={'query':'hep-th/9901001'})
    assert result.json()[0]['id']=='hep-th/9901001'


def test_redirects_never_visit_an_untrusted_host(client,monkeypatch):
    hosts=[]
    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(302,headers={'Location':'https://untrusted.example/api/query'})
    transport(monkeypatch,handler)
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code in (502,504)
    assert hosts==['export.arxiv.org','arxiv.org']


def test_official_redirect_preserves_query(client,monkeypatch):
    calls=[]
    def handler(request):
        calls.append(request)
        if len(calls)==1:return httpx.Response(503)
        if len(calls)==2:return httpx.Response(301,headers={'Location':'https://export.arxiv.org/api/query'})
        assert request.url.params['search_query']=='all:attention'
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==200 and len(calls)==3


def test_feedback_survives_persistent_cache_without_remote_fetch(client,monkeypatch):
    seed_cache(minutes=1)
    def handler(request):raise AssertionError('Fresh cache must not fetch remotely')
    transport(monkeypatch,handler)
    assert client.post('/api/feedback',json={'arxiv_id':'1706.03762v7','value':1}).status_code==200
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.json()[0]['feedback']==1


def test_concurrent_identical_searches_share_one_request(client,monkeypatch):
    calls=[]
    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:research.arxiv_search('attention'),range(2)))
    assert len(calls)==1 and all(len(r)==1 for r in results)


def test_stopword_only_metadata_does_not_crash_ranking(client,monkeypatch):
    db.execute("INSERT INTO papers(id,title,abstract,status) VALUES('fixture','the and','or the','ready')")
    feed=FEED.replace(b'Attention Is All You Need',b'the and').replace(b'A real-format fixture about attention. https://github.com/example/project',b'or the')
    transport(monkeypatch,lambda r:httpx.Response(200,content=feed))
    response=client.get('/api/discover',params={'query':'attention','sort':'recommended'})
    assert response.status_code==200
    assert response.json()[0]['score']==0


def test_invalid_cached_payload_is_refetched(client,monkeypatch):
    stamp=datetime.now(timezone.utc).isoformat()
    db.execute('INSERT INTO discovery_cache VALUES(?,?,?,?)',(research._search_cache_key('attention'),12,stamp,'{"not":"a paper list"}'))
    transport(monkeypatch,lambda r:httpx.Response(200,content=FEED))
    response=client.get('/api/discover',params={'query':'attention'})
    assert response.status_code==200
    assert response.json()[0]['retrieval']['cache_state']=='fresh'


def test_default_requests_relevance_and_keeps_upstream_order(client,monkeypatch):
    db.execute("INSERT INTO papers(id,title,abstract,status) VALUES('local','unrelated hardware','gpu accelerator','ready')")
    extra=b'<entry><id>http://arxiv.org/abs/2601.00001</id><title>GPU accelerator</title><summary>unrelated hardware https://github.com/example/code</summary><published>2026-01-01T00:00:00Z</published></entry>'
    def handler(request):
        assert request.url.params['sortBy']=='relevance'
        return httpx.Response(200,content=FEED.replace(b'</feed>',extra+b'</feed>'))
    transport(monkeypatch,handler)
    result=client.get('/api/discover',params={'query':'attention'}).json()
    assert [p['id'] for p in result]==['1706.03762v7','2601.00001']
    assert result[0]['retrieval']['sort']=='relevance'
    assert '查询相关性' in result[0]['reason']


def test_search_modes_and_fields_have_separate_persistent_caches(client,monkeypatch):
    requests=[]
    def handler(request):
        requests.append(dict(request.url.params))
        return httpx.Response(200,content=FEED)
    transport(monkeypatch,handler)
    for sort,field in [('relevance','all'),('newest','all'),('recommended','all'),('relevance','title')]:
        params={'query':'attention','sort':sort,'field':field}
        value=client.get('/api/discover',params=params).json()[0]
        assert value['retrieval']['sort']==sort and value['retrieval']['field']==field
        research.CACHE.clear()
        assert client.get('/api/discover',params=params).json()[0]['retrieval']['cache_state']=='cached'
    assert len(requests)==4
    assert requests[1]['sortBy']=='submittedDate'
    assert requests[3]['search_query']=='ti:attention'


def test_old_date_sorted_cache_is_not_reused_as_relevance(client,monkeypatch):
    db.execute('INSERT INTO discovery_cache VALUES(?,?,?,?)',('attention',12,datetime.now(timezone.utc).isoformat(),db.encode(research._parse_arxiv(FEED))))
    calls=[]
    transport(monkeypatch,lambda r:(calls.append(r) or httpx.Response(200,content=FEED)))
    assert client.get('/api/discover',params={'query':'attention'}).status_code==200
    assert len(calls)==1


def test_recommendation_mode_can_use_library_without_changing_relevance(client,monkeypatch):
    db.execute("INSERT INTO papers(id,title,abstract,status) VALUES('local','GPU accelerator','hardware gpu accelerator','ready')")
    extra=b'<entry><id>http://arxiv.org/abs/2601.00001</id><title>GPU accelerator</title><summary>hardware gpu accelerator</summary><published>2026-01-01T00:00:00Z</published></entry>'
    transport(monkeypatch,lambda r:httpx.Response(200,content=FEED.replace(b'</feed>',extra+b'</feed>')))
    result=client.get('/api/discover',params={'query':'attention','sort':'recommended'}).json()
    assert result[0]['id']=='2601.00001'
    assert '文献库词频' in result[0]['reason']


@pytest.mark.parametrize('query,field,expected',[
    ('"Attention Is All You Need"','all','all:"Attention Is All You Need"'),
    ('graph "neural networks"','title','ti:graph AND ti:"neural networks"'),
    ('ti:attention AND cat:cs.CL','title','ti:attention AND cat:cs.CL')])
def test_title_and_phrase_queries_preserve_query_structure(query,field,expected):
    assert research._query_params(query,12,field=field)['search_query']==expected


def test_full_title_includes_a_contiguous_phrase_and_escapes_punctuation():
    value=research._query_params('Attention Is All You Need',12,field='title')['search_query']
    assert value.startswith('ti:"Attention Is All You Need" OR (')
    value=research._query_params('BERT: Pre-training',12,field='title')['search_query']
    assert 'ti:"BERT:"' in value and 'ti:"Pre-training"' in value


@pytest.mark.parametrize('params',[{'sort':'invalid'},{'field':'invalid'}])
def test_invalid_search_mode_never_reaches_arxiv(client,monkeypatch,params):
    transport(monkeypatch,lambda r:pytest.fail('无效检索模式不能请求外部服务'))
    assert client.get('/api/discover',params={'query':'attention',**params}).status_code==422


def test_id_variants_share_one_lookup_and_versions_are_strict(client, monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.params['id_list'])
        return httpx.Response(200, content=FEED)
    transport(monkeypatch, handler)
    for query in ('arXiv:1706.03762v7', '1706.03762v7.pdf', 'https://arxiv.org/html/1706.03762v7#s1',
                  'https://arxiv.org/pdf/1706.03762v7.pdf?download=1'):
        item = research.arxiv_search(query)[0]
        assert item['id'] == '1706.03762v7' and '编号匹配' in item['reason']
    assert research.arxiv_search('1706.03762v1') == []
    for query in ('doi:10.48550/arXiv.1706.03762', 'https://doi.org/10.48550/arXiv.1706.03762'):
        assert research.arxiv_search(query)[0]['id'] == '1706.03762v7'
    assert calls == ['1706.03762v7', '1706.03762v1', '1706.03762']


def test_cvf_filename_and_link_find_truncated_title(client, monkeypatch):
    stem = 'Kang_VGent_Visual_Grounding_via_Modular_Design_for_Disentangling_Reasoning_and_CVPR'
    title = 'VGent Visual Grounding via Modular Design for Disentangling Reasoning'
    feed = FEED.replace(b'1706.03762v7', b'2512.11099v1').replace(
        b'Attention Is All You Need', b'VGent: Visual Grounding via Modular Design for Disentangling Reasoning and Prediction')
    requests = []
    def handler(request):
        assert request.url.host == 'export.arxiv.org'
        requests.append(request.url.params['search_query'])
        return httpx.Response(200, content=feed)
    transport(monkeypatch, handler)
    for query in (stem, stem + '_2026_paper.pdf', 'https://openaccess.thecvf.com/content/CVPR2026/papers/'
                  + stem + '_2026_paper.pdf#page=1', stem + '_2026_paper.html'):
        item = client.get('/api/discover', params={'query':query}).json()[0]
        assert item['id'] == '2512.11099v1' and item['retrieval']['query'] == title
    assert len(requests) == 1 and title in requests[0] and 'Kang' not in requests[0] and 'CVPR' not in requests[0]


@pytest.mark.parametrize('query', ['https://example.org/abs/1706.03762', 'https://openaccess.thecvf.com.example.org/Any_CVPR.pdf'])
def test_unrelated_links_not_sent_to_search(client, monkeypatch, query):
    transport(monkeypatch, lambda r:pytest.fail('不应请求外部服务'))
    assert client.get('/api/discover', params={'query':query}).status_code == 422


def test_exact_title_precedes_derivative_but_not_in_date_sort(client, monkeypatch):
    extra = b'<entry><id>http://arxiv.org/abs/2301.00001</id><title>Is Attention Is All You Need Enough?</title></entry>'
    transport(monkeypatch, lambda r:httpx.Response(200,content=FEED.replace(b'<entry>', extra+b'<entry>')))
    result = research.arxiv_search('Attention_Is_All_You_Need.pdf', 1)
    assert result[0]['id'] == '1706.03762v7' and '完整题名' in result[0]['reason']
    assert research.arxiv_search('Attention Is All You Need', sort='newest')[0]['id'] == '2301.00001'
    assert research.arxiv_query.title_priority('VGent', 'VGent: Visual Grounding') == 2


def test_fallback_only_for_plain_queries(client, monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.params['search_query'])
        return httpx.Response(200, content=FEED if len(calls)==2 else b'<feed xmlns="http://www.w3.org/2005/Atom"/>')
    transport(monkeypatch, handler)
    result = research.arxiv_search('models for visual grounding')
    assert result[0]['fallback_terms'] == 'models visual grounding'
    assert research.arxiv_search('"models for visual grounding"') == []
    assert research.arxiv_search('ti:models AND ti:grounding') == []
    assert len(calls) == 4


def test_chinese_topic_and_explicit_keyword_assistance(client, monkeypatch):
    assert research.arxiv_query.normalize('帮我搜一下关于检索增强生成的论文') == 'retrieval augmented generation'
    def extract(prompt, text, json_mode, **kwargs):
        assert json_mode and kwargs['disable_thinking']
        return {'query':'visual grounding' if text == '视觉定位' else 'https://example.org'}
    monkeypatch.setattr(research.llm, 'complete', extract)
    assert client.post('/api/discover/keywords', json={'query':'视觉定位'}).json() == {'query':'visual grounding'}
    assert client.post('/api/discover/keywords', json={'query':'测试'}).status_code == 503


def registered(paper_id='2512.11099', title='VGent: Visual Grounding', version='1'):
    return {'id':'10.48550/arxiv.' + paper_id, 'attributes': {
        'url':'https://arxiv.org/abs/' + paper_id, 'titles':[{'title':title}], 'version':version,
        'creators':[{'givenName':'Weitai', 'familyName':'Kang'}], 'publicationYear':2025}}


def test_datacite_backup_keeps_origin_validates_records_and_respects_cooldown(client, monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.host)
        if request.url.host == 'export.arxiv.org':
            return httpx.Response(429, headers={'Retry-After':'120'})
        assert request.url.host == 'api.datacite.org'
        if request.url.path.endswith('/dois'):
            assert request.url.params['prefix'] == '10.48550'
            assert request.url.params['query'] == 'titles.title:"vgent"'
            bad = registered()
            bad['attributes']['url'] = 'https://example.org/abs/2512.11099'
            return httpx.Response(200, json={'data':[bad, {}, registered('2510.14032','Vgent: Graph'),
                                                      registered(), registered()]})
        return httpx.Response(200, json={'data':registered()})
    transport(monkeypatch, handler)
    response = client.get('/api/discover', params={'query':'VGent', 'backup':True})
    assert response.status_code == 200
    papers = response.json()
    assert [item['id'] for item in papers] == ['2512.11099v1','2510.14032v1']
    assert papers[0]['retrieval']['source'] == 'datacite'
    assert papers[0]['authors'] == ['Weitai Kang'] and papers[0]['published'] == '2025'
    assert research.arxiv_search('VGent', backup=True)[0]['retrieval']['cache_state'] == 'cached'
    assert research.arxiv_search('2512.11099', backup=True)[0]['id'] == '2512.11099v1'
    assert client.get('/api/discover', params={'query':'VGent'}).status_code == 503
    assert calls == ['export.arxiv.org','api.datacite.org']


def test_datacite_does_not_substitute_versions_or_change_advanced_search(client, monkeypatch):
    hosts = []
    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == 'api.datacite.org':
            return httpx.Response(200, json={'data':registered()})
        return httpx.Response(200, content=b'<feed xmlns="http://www.w3.org/2005/Atom"/>')
    transport(monkeypatch, handler)
    assert research.arxiv_search('2512.11099v2', backup=True) == []
    assert research.arxiv_search('ti:VGent', backup=True) == []
    assert research.arxiv_search('VGent', sort='newest', backup=True) == []
    assert hosts.count('api.datacite.org') == 1


def test_cvf_backup_filters_similar_acronym_and_reuses_cache(client, monkeypatch):
    calls = []
    def handler(request):
        calls.append(request.url.host)
        if request.url.host == 'export.arxiv.org':
            raise httpx.ReadTimeout('timeout', request=request)
        assert request.url.params['query'] == 'titles.title:"vgent"'
        return httpx.Response(200, json={'data':[registered('2510.14032','Vgent: Graph'),
                          registered(title='VGent: Visual Grounding via Modular Design for Disentangling Reasoning and Prediction')]})
    transport(monkeypatch, handler)
    query = 'Kang_VGent_Visual_Grounding_via_Modular_Design_for_Disentangling_Reasoning_and_CVPR'
    items = research.arxiv_search(query, backup=True)
    assert [it['id'] for it in items] == ['2512.11099v1']
    assert research.arxiv_search(items[0]['title'], 5, backup=True)[0]['retrieval']['cache_state'] == 'cached'
    assert research.arxiv_search('2512.11099v1', 5, backup=True)[0]['retrieval']['cache_state'] == 'cached'
    assert calls == ['export.arxiv.org', 'api.datacite.org']


def test_cached_original_title_retains_timestamp_on_mixed_search(client, monkeypatch):
    original = FEED.replace(b'Attention Is All You Need', b'ABCD: Example Title')
    derivative = FEED.replace(b'Attention Is All You Need', b'Follow-up on ABCD').replace(b'1706.03762v7', b'2301.00002v1')
    stamp = (datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
    db.execute('INSERT INTO discovery_cache VALUES(?,?,?,?)', (
        research._search_cache_key('ABCD: Example Title'),12,stamp,db.encode(research._parse_arxiv(original))))
    transport(monkeypatch, lambda r:httpx.Response(200,content=derivative))
    monkeypatch.setattr(research.datacite, 'search', lambda *a:[])
    for _ in range(2):
        records = research.arxiv_search('ABCD', backup=True)
        assert [p['id'] for p in records] == ['1706.03762v7', '2301.00002v1']
        assert records[0]['retrieval']['fetched_at'] == stamp and records[0]['cached_title']
        assert records[1]['retrieval']['fetched_at'] != stamp
