"""将题名、arXiv 编号和常见中文主题转换为可复用的检索词。"""
import re
import unicodedata
from urllib.parse import unquote, urlsplit

ARXIV_ID = re.compile(r'^(?:\d{4}\.\d{4,5}|[a-zA-Z][a-zA-Z.\-]*/\d{7})(?:v\d+)?$')
ADVANCED = re.compile(r'\b(?:ti|au|abs|all|cat|id|co|jr|doi|rn|submittedDate|lastUpdatedDate):')
HAN = re.compile(r'[\u3400-\u9fff]')
TERMS = {
    '检索增强生成': 'retrieval augmented generation', '检索增强': 'retrieval augmented',
    '大语言模型': 'large language models', '语言大模型': 'large language models',
    '大模型': 'large language models', '语言模型': 'language models',
    '多头注意力': 'multi-head attention', '自注意力': 'self-attention',
    '注意力机制': 'attention mechanism', '注意力': 'attention',
    '图神经网络': 'graph neural networks', '卷积神经网络': 'convolutional neural networks',
    '神经网络': 'neural networks', '多模态': 'multimodal', '智能体': 'agents',
    '深度学习': 'deep learning', '机器学习': 'machine learning', '强化学习': 'reinforcement learning',
    '目标检测': 'object detection', '图像分割': 'image segmentation', '扩散模型': 'diffusion models',
    '视觉定位': 'visual grounding', '视觉指代定位': 'visual grounding', '视觉问答': 'visual question answering',
    '计算机视觉': 'computer vision', '自然语言处理': 'natural language processing',
    '推荐系统': 'recommender systems', '知识图谱': 'knowledge graph', '对比学习': 'contrastive learning',
    '故障诊断': 'fault diagnosis', '剩余寿命预测': 'remaining useful life prediction',
    '时间序列预测': 'time series forecasting', '向量检索': 'vector search',
    '提示工程': 'prompt engineering', '微调': 'fine tuning', '综述': 'survey', '幻觉': 'hallucination',
}
TERMS_RE = re.compile('|'.join(sorted(TERMS, key=len, reverse=True)))
HYPHENS = str.maketrans('‐‑‒–—−“”', '------""')
CVF_NAME = re.compile(
    r"[^_/\\]+_(?P<title>.+)_(?:CVPR|ICCV|WACV)(?:W)?(?:_?20\d{2})?"
    r"(?:_paper|_supplemental)?(?: \(\d+\))?(?:\.pdf|\.html)?$", re.I,
)


def filename_title(text):
    """只解析文件名。CVF 文件名可能省去题名末尾，不能把作者和会名当作题名词。"""
    name = text
    if '://' in text:
        try:
            url = urlsplit(text)
        except ValueError:
            return None
        if url.hostname != 'openaccess.thecvf.com' or url.scheme not in ('https', 'http'):
            return None
        name = unquote(url.path.rsplit('/', 1)[-1])
    elif text.lower().endswith('.pdf'):
        name = re.split(r'[/\\]', text)[-1]
    match = CVF_NAME.fullmatch(name)
    if match:
        title = match['title'].replace('_', ' ')
        return re.sub(r'\s+(?:and|for|via|the|of|to|with|in|on|a|an)$', '', title, flags=re.I)
    if '://' not in text and name.lower().endswith('.pdf'):
        return name[:-4].replace('_', ' ')
    if name.count('_') >= 2 and '://' not in text and '/' not in name and '\\' not in name:
        return name.replace('_', ' ')
    return None


def identifier(text):
    """只取可信输入中的标识，不访问粘贴的网址。"""
    raw = text.strip().strip('<>[]').rstrip('.,。')
    if re.match(r'https?://', raw, re.I):
        try:
            url = urlsplit(raw)
        except ValueError:
            return None
        path = unquote(url.path).rstrip('/')
        if url.hostname in ('arxiv.org', 'www.arxiv.org', 'export.arxiv.org'):
            raw = re.sub(r'^/(?:abs|pdf|html)/', '', path)
        elif url.hostname in ('doi.org', 'dx.doi.org'):
            raw = path.lstrip('/')
        else:
            return None
    raw = re.sub(r'^(?:doi:\s*)?10\.48550/arxiv\.', '', raw, flags=re.I)
    raw = re.sub(r'^arxiv\s*[:：]?\s*', '', raw, flags=re.I)
    raw = re.sub(r'\.pdf$', '', raw, flags=re.I)
    raw = re.sub(r'V(?=\d+$)', 'v', raw)
    return raw if ARXIV_ID.fullmatch(raw) else None


def normalize(text):
    text = unicodedata.normalize('NFKC', text).translate(HYPHENS)
    text = ' '.join(text.split())
    if ADVANCED.search(text) and '://' not in text and not re.match(r'doi:\s*10\.48550/', text, re.I):
        return text
    if HAN.search(text):
        text = re.sub(r'^(?:请|帮我|给我|麻烦|在arXiv上|搜索|搜一下|搜|查找|查一下|找一下|找|有关|关于|\s)+', '', text)
        text = re.sub(r'(?:的|相关|论文|文章|文献|研究|[。?？]|\s)+$', '', text)
        text = TERMS_RE.sub(lambda m: ' '+TERMS[m[0]]+' ', text)
        text = ' '.join(text.split())
    text = text.strip('《》')
    paper_id = identifier(text)
    if paper_id:
        return paper_id
    title = filename_title(text)
    if title is not None:
        text = ' '.join(title.split())
    if '://' in text or re.match(r'(?:doi:\s*)?10\.\d{4,9}/', text, re.I):
        raise ValueError('请粘贴 arXiv 编号或链接、CVF 论文链接，其他来源请按英文题名检索。')
    text = re.sub(r'\s*\([^()]*\b(?:19|20)\d{2}[a-z]?\)\.?$', '', text).strip()
    if len(text) < 2:
        raise ValueError('请补充具体的研究主题、论文题名或编号。')
    return text


def title_key(text):
    return ' '.join(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold()))


def lookup_request(question):
    """只处理明确的编号、链接或会议文件名查找，涉及内容的提问交给原文核读。"""
    with_name = re.search(r'https?://[^\s，。]+|[\w.\-]+_(?:CVPR|ICCV|WACV)W?(?:_?20\d{2})?(?:_paper)?(?:\.pdf)?'
                          r'|(?:arxiv\s*[:：]?\s*)?\d{4}\.\d{4,5}(?:v\d+)?', question, re.I)
    if not with_name:
        return None
    raw = with_name[0]
    if not identifier(raw) and not filename_title(raw):
        return None
    rest = question[:with_name.start()] + ' ' + question[with_name.end():]
    rest = re.sub(r'联网|搜索|查找|搜一下|找一下|查一下|检索|帮我|给出|给我|这篇|的|论文|和|并|'
                  r'标题|题名|链接|地址|编号|请|在|上|arxiv|[\s，。！？、,:：?！!]', '', rest, flags=re.I)
    return raw if not rest and len(raw) <= 300 else None


def title_priority(query, title):
    key = title_key(query)
    if not key:
        return 0
    if title_key(title) == key:
        return 3
    if ':' in title and title_key(title.split(':', 1)[0]) == key:
        return 2
    if ' ' + key + ' ' in ' ' + title_key(title) + ' ':
        return 1
    return 0


def title_rank(query, title):
    # 同名缩写优先大小写完全相同的主标题，如 VGent 和 Vgent。
    return title_priority(query, title), title.split(':', 1)[0].strip() == query


def fallback_terms(query):
    """原题名检索为空时，去掉标点、虚词并保留有辨识度的词。"""
    if ADVANCED.search(query) or '"' in query or ARXIV_ID.fullmatch(query):
        return None
    words = title_key(query).split()
    stop = set('a an the is are on to of in and with for using from by at via based'.split())
    kept = list(dict.fromkeys(w for w in words if w not in stop and len(w) >= 2))
    if len(kept) < 2 or len(words) < 3:
        return None
    if len(kept) > 5:
        selected = set(sorted(kept, key=len, reverse=True)[:5])
        kept = [word for word in kept if word in selected]
    simpler = ' '.join(kept)
    return simpler if simpler != query.casefold() else None
