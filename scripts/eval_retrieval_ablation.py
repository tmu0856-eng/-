"""本地检索消融量化评测脚本：对比纯词项(BM25+TF-IDF)、BGE-M3混合召回、与 bge-reranker-v2-m3 两阶段精排。"""
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / '.env')

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from backend import db, retrieval

# 20 道面向真实在库经典论文的学术检索题（覆盖中文意译、硬件/超参数细节、核心机制与指标）
BENCHMARK = [
    {
        'id': 'Q01', 'category': '硬件与超参数',
        'query': 'Transformer 训练使用了多少张什么型号的显卡，耗时多久？',
        'target_title': 'Attention Is All You Need',
        'must_match': [r'P100', r'8\s+(?:NVIDIA|P100)'],
    },
    {
        'id': 'Q02', 'category': '硬件与超参数',
        'query': 'Attention Is All You Need 中 Adam 优化器的 beta1、beta2 和 epsilon 是多少？',
        'target_title': 'Attention Is All You Need',
        'must_match': [r'0\.98', r'10\s*[\^−-]?\s*9|1e-9'],
    },
    {
        'id': 'Q03', 'category': '跨语言概念',
        'query': '为什么缩放点积注意力要除以根号 dk？',
        'target_title': 'Attention Is All You Need',
        'must_match': [r'softmax', r'large\s+values|gradients|sqrt|d_k'],
    },
    {
        'id': 'Q04', 'category': '核心机制',
        'query': 'BERT 预训练时的两个无监督任务是什么？遮蔽比例怎么分配？',
        'target_title': 'BERT: Pre-training',
        'must_match': [r'Masked\s+LM|MLM|NSP|Next\s+Sentence', r'15%|80%'],
    },
    {
        'id': 'Q05', 'category': '硬件与超参数',
        'query': 'BERT Base 和 BERT Large 的层数、隐藏维度和注意力头数分别是多少？',
        'target_title': 'BERT: Pre-training',
        'must_match': [r'768|1024', r'12|24'],
    },
    {
        'id': 'Q06', 'category': '跨语言概念',
        'query': 'RoBERTa 相比 BERT 做了哪些关键训练改进？为什么移除了下一句预测任务？',
        'target_title': 'RoBERTa',
        'must_match': [r'NSP|Next\s+Sentence|dynamic\s+masking|longer|bigger\s+batches'],
    },
    {
        'id': 'Q07', 'category': '硬件与超参数',
        'query': 'GPT-3 最大模型的参数量是多少？上下文窗口长度是多少？',
        'target_title': 'Language Models are Few-Shot Learners',
        'must_match': [r'175\s*(?:billion|B)|175B', r'2048|context'],
    },
    {
        'id': 'Q08', 'category': '核心机制',
        'query': 'T5 如何将所有自然语言处理任务统一成文本到文本格式？使用了什么预训练语料？',
        'target_title': 'Exploring the Limits of Transfer Learning',
        'must_match': [r'text-to-text|C4|Colossal\s+Clean\s+Crawled\s+Corpus'],
    },
    {
        'id': 'Q09', 'category': '硬件与超参数',
        'query': 'Adam 优化算法论文推荐的默认超参数 alpha、beta1、beta2、epsilon 是多少？',
        'target_title': 'Adam: A Method for Stochastic Optimization',
        'must_match': [r'0\.001|0\.999', r'10[\^−-]?8|1e-8'],
    },
    {
        'id': 'Q10', 'category': '跨语言概念',
        'query': '深度残差网络 ResNet 如何通过恒等快捷连接缓解深层网络退化问题？',
        'target_title': 'Deep Residual Learning',
        'must_match': [r'degradation|shortcut|identity\s+mapping|F\(x\)\s*\+\s*x'],
    },
    {
        'id': 'Q11', 'category': '跨语言概念',
        'query': 'Layer Normalization 相比 Batch Normalization 对循环神经网络和小批次训练有什么优势？',
        'target_title': 'Layer Normalization',
        'must_match': [r'batch\s+size|recurrent|RNN|mean\s+and\s+variance'],
    },
    {
        'id': 'Q12', 'category': '核心机制',
        'query': 'ELMo 词向量如何通过双向语言模型各层线性组合捕捉上下文多义性？',
        'target_title': 'Deep contextualized word representations',
        'must_match': [r'biLM|bidirectional|linear\s+combination|task-specific'],
    },
    {
        'id': 'Q13', 'category': '核心机制',
        'query': 'Transformer-XL 如何利用段级循环机制和相对位置编码突破固定上下文长度限制？',
        'target_title': 'Transformer-XL',
        'must_match': [r'segment-level\s+recurrence|relative\s+positional|fragmentation'],
    },
    {
        'id': 'Q14', 'category': '跨语言概念',
        'query': 'XLNet 提出的排列语言建模如何克服 BERT 掩码预训练与微调不一致的问题？',
        'target_title': 'XLNet',
        'must_match': [r'permutation|pretrain-finetune\s+discrepancy|\[MASK\]|two-stream'],
    },
    {
        'id': 'Q15', 'category': '核心机制',
        'query': 'ALBERT 通过哪两种参数缩减技术大幅降低 BERT 的显存占用？',
        'target_title': 'ALBERT',
        'must_match': [r'factorized\s+embedding|cross-layer\s+parameter\s+sharing|SOP'],
    },
    {
        'id': 'Q16', 'category': '核心机制',
        'query': 'ELECTRA 的替换词检测任务为什么比 MLM 样本效率更高？',
        'target_title': 'ELECTRA',
        'must_match': [r'replaced\s+token\s+detection|discriminator|generator|all\s+input\s+tokens'],
    },
    {
        'id': 'Q17', 'category': '硬件与超参数',
        'query': 'CLIP 在多少图文对上进行对比预训练以实现零样本图像分类？',
        'target_title': 'Learning Transferable Visual Models',
        'must_match': [r'400\s*million|400M|contrastive|zero-shot'],
    },
    {
        'id': 'Q18', 'category': '核心机制',
        'query': 'PPO 近端策略优化的裁剪替代目标函数是如何限制策略更新幅度的？',
        'target_title': 'Proximal Policy Optimization',
        'must_match': [r'clip|surrogate|epsilon|TRPO|probability\s+ratio'],
    },
    {
        'id': 'Q19', 'category': '基准与数据集',
        'query': 'SQuAD 阅读理解数据集包含多少问答对，来源于多少篇维基百科文章？',
        'target_title': 'SQuAD',
        'must_match': [r'100,000|107,785|536|Wikipedia'],
    },
    {
        'id': 'Q20', 'category': '跨语言概念',
        'query': 'M3-Embedding 如何在一个模型中同时支持稠密、稀疏和多向量检索以及多语言长文本？',
        'target_title': 'M3-Embedding',
        'must_match': [r'稠密|稀疏|多向量|自知识蒸馏|8192|dense|sparse'],
    },
]


def is_hit(source, item):
    if item['target_title'].lower() not in (source.get('title') or '').lower():
        return False
    text = source.get('text') or ''
    return any(re.search(pat, text, re.I) for pat in item['must_match'])


def run_mode(name, items, *, enable_embedding, enable_reranker):
    old_emb = os.environ.get('EMBEDDING_MODEL')
    old_rerank = os.environ.get('RERANKER_MODEL')
    try:
        if not enable_embedding:
            os.environ['EMBEDDING_MODEL'] = ''
        if not enable_reranker:
            os.environ['RERANKER_MODEL'] = ''
        records = []
        for item in items:
            t0 = time.perf_counter()
            sources, info = retrieval.retrieve(item['query'], None, limit=5, use_reranker=enable_reranker)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            first_rank = next((idx + 1 for idx, s in enumerate(sources) if is_hit(s, item)), None)
            records.append({
                'id': item['id'],
                'category': item['category'],
                'query': item['query'],
                'first_hit_rank': first_rank,
                'hit_at_1': first_rank == 1,
                'hit_at_3': first_rank is not None and first_rank <= 3,
                'hit_at_5': first_rank is not None and first_rank <= 5,
                'rr': round(1.0 / first_rank, 4) if first_rank else 0.0,
                'elapsed_ms': elapsed_ms,
                'retrieval_mode': info.get('mode', ''),
                'reranker_applied': bool(info.get('reranker', {}).get('applied')),
                'top1_title': sources[0]['title'] if sources else '',
            })
        n = max(1, len(records))
        summary = {
            'name': name,
            'questions': len(records),
            'hit_at_1': round(sum(r['hit_at_1'] for r in records) / n, 4),
            'hit_at_3': round(sum(r['hit_at_3'] for r in records) / n, 4),
            'hit_at_5': round(sum(r['hit_at_5'] for r in records) / n, 4),
            'mrr_at_5': round(sum(r['rr'] for r in records) / n, 4),
            'avg_latency_ms': round(sum(r['elapsed_ms'] for r in records) / n, 1),
            'records': records,
        }
        return summary
    finally:
        if old_emb is None:
            os.environ.pop('EMBEDDING_MODEL', None)
        else:
            os.environ['EMBEDDING_MODEL'] = old_emb
        if old_rerank is None:
            os.environ.pop('RERANKER_MODEL', None)
        else:
            os.environ['RERANKER_MODEL'] = old_rerank


def plot_ablation(modes, out_path):
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    metrics = [('hit_at_1', 'Hit@1'), ('hit_at_3', 'Hit@3'), ('hit_at_5', 'Hit@5'), ('mrr_at_5', 'MRR@5')]
    x = np.arange(len(metrics))
    width = 0.24
    colors = ['#9db5a4', '#4d8b6f', '#1d5c42']
    fig, ax = plt.subplots(figsize=(9.2, 4.8), dpi=180)
    for idx, mode in enumerate(modes):
        vals = [mode[k] * 100 for k, _ in metrics]
        bars = ax.bar(x + (idx - 1) * width, vals, width=width, label=mode['name'], color=colors[idx % len(colors)], edgecolor='white', linewidth=0.8)
        for bar, v in zip(bars, vals):
            ax.text(bar.get_x() + bar.get_width() / 2, v + 1.4, f'{v:.1f}%', ha='center', va='bottom', fontsize=8.5, color='#1b3b2c', fontweight='bold')
    ax.set_xticks(x, [label for _, label in metrics], fontsize=10)
    ax.set_ylim(0, 112)
    ax.set_ylabel('准确率 / MRR (%)', fontsize=10)
    ax.set_title(f'全库跨语言学术检索消融实验（N = {modes[0]["questions"]} 题）', fontsize=12, fontweight='bold', color='#173829', pad=12)
    ax.spines[['top', 'right']].set_visible(False)
    ax.grid(axis='y', alpha=0.2, linestyle='--')
    ax.legend(frameon=False, loc='upper left', fontsize=9)
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor='white')
    plt.close(fig)


def main():
    papers = db.rows("SELECT id, title FROM papers WHERE status IN ('ready','partial')")
    titles = [p['title'].lower() for p in papers]
    active = [item for item in BENCHMARK if any(item['target_title'].lower() in t for t in titles)]
    if not active:
        print('当前文献库未找到匹配的评测论文。')
        return
    print(f'已匹配 {len(active)}/{len(BENCHMARK)} 道真实在库论文评测题（全库共 {len(papers)} 篇文献）...')
    modes = [
        run_mode('BM25 + TF-IDF（词项基线）', active, enable_embedding=False, enable_reranker=False),
        run_mode('混合检索（+ BGE-M3）', active, enable_embedding=True, enable_reranker=False),
        run_mode('两阶段精排（+ bge-reranker-v2-m3）', active, enable_embedding=True, enable_reranker=True),
    ]
    report = {
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'library_papers': len(papers),
        'evaluated_questions': len(active),
        'modes': modes,
    }
    json_path = ROOT / 'docs' / 'ABLATION_EVAL_REPORT.json'
    md_path = ROOT / 'docs' / 'ABLATION_EVAL_REPORT.md'
    img_path = ROOT / 'docs' / 'screenshots' / 'ablation-comparison.png'
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    plot_ablation(modes, img_path)

    lines = [
        '# 研舟检索消融实验报告',
        '',
        f'- 评测文献库规模：{len(papers)} 篇真实已解析论文（全库无预设范围检索）',
        f'- 评测题量：{len(active)} 道跨语言/超参数/核心机制/指标问答题',
        '- 命中标准：返回片段须同时来自目标论文，且正文匹配关键事实正则。',
        '',
        '| 检索方案 | Hit@1 | Hit@3 | Hit@5 | MRR@5 | 平均耗时 |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    for m in modes:
        lines.append(
            f"| {m['name']} | {m['hit_at_1']*100:.1f}% | {m['hit_at_3']*100:.1f}% | "
            f"{m['hit_at_5']*100:.1f}% | {m['mrr_at_5']*100:.1f}% | {m['avg_latency_ms']:.1f} ms |"
        )
    lines.extend(['', '![检索消融对比图](screenshots/ablation-comparison.png)', ''])
    md_path.write_text('\n'.join(lines), encoding='utf-8')

    print('\n=== 评测汇总 ===')
    for m in modes:
        print(f"{m['name']:34} | Hit@1={m['hit_at_1']*100:5.1f}% | Hit@3={m['hit_at_3']*100:5.1f}% | Hit@5={m['hit_at_5']*100:5.1f}% | MRR@5={m['mrr_at_5']*100:5.1f}% | {m['avg_latency_ms']:6.1f} ms")


if __name__ == '__main__':
    main()
