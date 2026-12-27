"""按公开题名或编号补查 arXiv 的 DOI 登记记录。"""
import re

import httpx

from .arxiv_query import ARXIV_ID, identifier, title_key

ENDPOINT = 'https://api.datacite.org/dois'
PREFIX = '10.48550/arxiv.'


def _paper(record, requested_id):
    att = record['attributes']
    doi = record['id'].casefold()
    if not doi.startswith(PREFIX):
        return None
    base = identifier(att['url'])
    if not base or doi != PREFIX + base.casefold():
        return None
    version = str(att.get('version') or '')
    paper_id = base + ('v' + version if re.fullmatch(r'[1-9]\d*', version) else '')
    if requested_id and requested_id not in (base, paper_id):
        return None
    title = ' '.join(att['titles'][0]['title'].split())
    if not title:
        return None
    authors = []
    for person in att.get('creators') or []:
        name = ' '.join(filter(None, [person.get('givenName'), person.get('familyName')])) or person.get('name')
        if name:
            authors.append(name)
    abstract = next((d['description'] for d in att.get('descriptions') or []
                     if d.get('descriptionType') == 'Abstract'), '')
    date = next((d['date'] for d in att.get('dates') or [] if d.get('dateType') == 'Submitted'),
                str(att.get('publicationYear') or ''))
    return {'id': paper_id, 'title': title, 'summary': ' '.join(abstract.split()),
            'authors': authors, 'published': date, 'url': 'https://arxiv.org/abs/' + paper_id,
            'code_url': '', 'catalog': 'datacite'}


def search(query, count):
    requested_id = query if ARXIV_ID.fullmatch(query) else None
    use_name = False
    if requested_id:
        url = ENDPOINT + '/' + PREFIX + re.sub(r'v\d+$', '', requested_id)
        params = {}
    else:
        url = ENDPOINT
        # 只检索题名，不转发路径、网址、查询表达式或上下文。
        phrase = title_key(query)
        if not phrase:
            return []
        # 文件名末尾常被截断。带独特缩写的题名先查缩写，再逐词校验题名。
        name = query.split()[0].rstrip(':')
        use_name = (len(phrase.split()) >= 5 and re.fullmatch(r'[A-Za-z][A-Za-z0-9-]{2,30}', name)
                    and sum(c.isupper() for c in name) >= 2 and not name.isupper())
        lookup = title_key(name) if use_name else phrase
        params = {'prefix': '10.48550', 'query': f'titles.title:"{lookup}"',
                  'page[size]': max(count, 32)}
        if ' ' not in lookup and sum(c.isupper() for c in query) >= 2:
            params['sort'] = 'name'
    with httpx.Client(timeout=httpx.Timeout(8, connect=4), trust_env=False, follow_redirects=False) as client:
        response = client.get(url, params=params, headers={'User-Agent': 'ResearchDock/0.1 (academic research)'})
        if response.status_code == 404 and requested_id:
            return []
        response.raise_for_status()
        records = response.json()['data']
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        raise ValueError('DataCite 返回格式异常')
    entries = []
    for record in records:
        try:
            item = _paper(record, requested_id)
        except (KeyError, TypeError, AttributeError, IndexError, ValueError):
            continue
        if item and use_name and not (title_key(item['title']) + ' ').startswith(phrase + ' '):
            continue
        if item:
            entries.append(item)
    return entries
