/* 零外部 CDN 依赖的本地 Mermaid 流程图/架构图 SVG 渲染器，与研舟学术配色一致。 */
function extractMermaidCode(text) {
  const raw = String(text || '').trim();
  if (!raw) return '';
  const fenced = raw.match(/```(?:mermaid)?\s*\n([\s\S]*?)```/i);
  if (fenced) return fenced[1].trim();
  if (/^\s*(?:flowchart|graph)\s+(?:TD|TB|LR|RL|BT)\b/i.test(raw)) return raw;
  return '';
}

function parseMermaidFlow(code) {
  const lines = code.replace(/\r/g, '').split('\n').map(l => l.trim()).filter(l => l && !l.startsWith('%%'));
  if (!lines.length) return null;
  const header = lines[0].match(/^(?:flowchart|graph)\s+(TD|TB|LR|RL|BT)\b/i);
  if (!header) return null;
  const dir = header[1].toUpperCase();
  const nodes = new Map();
  const edges = [];
  const groups = [];
  const groupStack = [];

  const cleanText = s => String(s || '').replace(/^["']|["']$/g, '').replace(/<br\s*\/?>/gi, '\n').trim();

  function upsertNode(token) {
    const trimmed = token.trim();
    if (!trimmed) return null;
    let id = trimmed, label = trimmed, shape = 'rect';
    const patterns = [
      [/^([A-Za-z0-9_\-]+)\[\((.+)\)\]$/, 'db'],
      [/^([A-Za-z0-9_\-]+)\[\[(.+)\]\]$/, 'sub'],
      [/^([A-Za-z0-9_\-]+)\(\((.+)\)\)$/, 'circle'],
      [/^([A-Za-z0-9_\-]+)\[(.+)\]$/, 'rect'],
      [/^([A-Za-z0-9_\-]+)\((.+)\)$/, 'round'],
      [/^([A-Za-z0-9_\-]+)\{(.+)\}$/, 'diamond'],
    ];
    for (const [re, kind] of patterns) {
      const m = trimmed.match(re);
      if (m) {
        id = m[1];
        label = cleanText(m[2]);
        shape = kind;
        break;
      }
    }
    if (!/^[A-Za-z0-9_\-]+$/.test(id)) return null;
    const prev = nodes.get(id);
    const groupId = groupStack.length ? groupStack[groupStack.length - 1].id : (prev?.groupId || null);
    if (!prev) {
      nodes.set(id, { id, label, shape, groupId });
    } else {
      if (label !== id) { prev.label = label; prev.shape = shape; }
      if (groupId && !prev.groupId) prev.groupId = groupId;
    }
    return id;
  }

  const edgeRe = /\s*(==>|-\.->|-->|---)\s*(?:\|([^|]+)\|)?\s*/;
  const labeledEdgeRe = /\s*--\s+([^->\n]+?)\s+-->\s*/;

  for (let i = 1; i < lines.length; i++) {
    const line = lines[i].replace(/;$/, '').trim();
    if (!line || /^(?:classDef|class|style|linkStyle|click)\b/i.test(line)) continue;
    const sg = line.match(/^subgraph\s+(.+)$/i);
    if (sg) {
      const rawTitle = sg[1].trim();
      const titled = rawTitle.match(/^([A-Za-z0-9_\-]+)\s*\[(.+)\]$/);
      const grp = { id: 'g' + groups.length, title: cleanText(titled ? titled[2] : rawTitle) };
      groups.push(grp);
      groupStack.push(grp);
      continue;
    }
    if (/^end$/i.test(line)) {
      groupStack.pop();
      continue;
    }
    // 解析链式边与简单边
    let rest = line;
    let foundEdge = false;
    while (true) {
      const mLabel = rest.match(labeledEdgeRe);
      const mBasic = rest.match(edgeRe);
      let m = null, style = 'solid', edgeLabel = '';
      if (mLabel && (!mBasic || mLabel.index <= mBasic.index)) {
        m = mLabel; edgeLabel = cleanText(m[1]); style = 'solid';
      } else if (mBasic) {
        m = mBasic;
        style = m[1] === '-.->' ? 'dashed' : m[1] === '==>' ? 'thick' : 'solid';
        edgeLabel = cleanText(m[2] || '');
      }
      if (!m) break;
      foundEdge = true;
      const leftPart = rest.slice(0, m.index).trim();
      const after = rest.slice(m.index + m[0].length).trim();
      const nextLabel = after.match(labeledEdgeRe);
      const nextBasic = after.match(edgeRe);
      let nextIdx = -1;
      if (nextLabel) nextIdx = nextLabel.index;
      if (nextBasic && (nextIdx === -1 || nextBasic.index < nextIdx)) nextIdx = nextBasic.index;
      const rightPart = (nextIdx >= 0 ? after.slice(0, nextIdx) : after).trim();
      const leftIds = leftPart.split('&').map(upsertNode).filter(Boolean);
      const rightIds = rightPart.split('&').map(upsertNode).filter(Boolean);
      for (const s of leftIds) for (const t of rightIds) edges.push({ source: s, target: t, label: edgeLabel, style });
      if (nextIdx >= 0) rest = rightPart + ' ' + after.slice(nextIdx);
      else break;
    }
    if (!foundEdge) upsertNode(line);
  }
  if (!nodes.size) return null;
  return { dir, nodes: [...nodes.values()], edges, groups };
}

function renderMermaidSVG(code) {
  const parsed = parseMermaidFlow(code);
  if (!parsed) return '';
  const { dir, nodes, edges, groups } = parsed;
  const horizontal = dir === 'LR' || dir === 'RL';
  const reversed = dir === 'RL' || dir === 'BT';

  // 计算拓扑层级
  const indeg = new Map(nodes.map(n => [n.id, 0]));
  const adj = new Map(nodes.map(n => [n.id, []]));
  for (const e of edges) {
    if (e.source === e.target) continue;
    adj.get(e.source)?.push(e.target);
    indeg.set(e.target, (indeg.get(e.target) || 0) + 1);
  }
  const rank = new Map(nodes.map(n => [n.id, 0]));
  const queue = nodes.filter(n => indeg.get(n.id) === 0).map(n => n.id);
  const visited = new Set();
  while (queue.length) {
    const u = queue.shift();
    if (visited.has(u)) continue;
    visited.add(u);
    for (const v of adj.get(u) || []) {
      rank.set(v, Math.max(rank.get(v), rank.get(u) + 1));
      indeg.set(v, indeg.get(v) - 1);
      if (indeg.get(v) <= 0) queue.push(v);
    }
  }
  for (const n of nodes) {
    if (!visited.has(n.id)) {
      const parentRanks = edges.filter(e => e.target === n.id && visited.has(e.source)).map(e => rank.get(e.source));
      rank.set(n.id, parentRanks.length ? Math.max(...parentRanks) + 1 : 0);
    }
  }

  const maxRank = Math.max(0, ...rank.values());
  if (reversed) {
    for (const [id, r] of rank) rank.set(id, maxRank - r);
  }

  const layers = new Map();
  for (const n of nodes) {
    const r = rank.get(n.id);
    if (!layers.has(r)) layers.set(r, []);
    layers.get(r).push(n);
  }

  const nodeW = 166, nodeH = 54, gapMain = 76, gapCross = 38, pad = 42;
  const maxPerLayer = Math.max(1, ...[...layers.values()].map(l => l.length));
  const layerCount = maxRank + 1;
  const width = horizontal
    ? pad * 2 + layerCount * nodeW + Math.max(0, layerCount - 1) * gapMain
    : pad * 2 + maxPerLayer * nodeW + Math.max(0, maxPerLayer - 1) * gapCross;
  const height = horizontal
    ? pad * 2 + maxPerLayer * nodeH + Math.max(0, maxPerLayer - 1) * gapCross
    : pad * 2 + layerCount * nodeH + Math.max(0, layerCount - 1) * gapMain;

  const pos = new Map();
  for (let r = 0; r <= maxRank; r++) {
    const list = layers.get(r) || [];
    const totalCross = list.length * (horizontal ? nodeH : nodeW) + Math.max(0, list.length - 1) * gapCross;
    const startCross = ((horizontal ? height : width) - totalCross) / 2;
    list.forEach((n, idx) => {
      const mainCoord = pad + r * ((horizontal ? nodeW : nodeH) + gapMain);
      const crossCoord = startCross + idx * ((horizontal ? nodeH : nodeW) + gapCross);
      const x = horizontal ? mainCoord : crossCoord;
      const y = horizontal ? crossCoord : mainCoord;
      pos.set(n.id, { x, y, cx: x + nodeW / 2, cy: y + nodeH / 2, w: nodeW, h: nodeH, node: n });
    });
  }

  const groupRects = groups.map(g => {
    const members = nodes.filter(n => n.groupId === g.id).map(n => pos.get(n.id)).filter(Boolean);
    if (!members.length) return '';
    const minX = Math.min(...members.map(m => m.x)) - 16;
    const minY = Math.min(...members.map(m => m.y)) - 28;
    const maxX = Math.max(...members.map(m => m.x + m.w)) + 16;
    const maxY = Math.max(...members.map(m => m.y + m.h)) + 16;
    return `<g class="mm-group"><rect x="${minX}" y="${minY}" width="${maxX - minX}" height="${maxY - minY}" rx="12" fill="#f2f7f1" stroke="#b9ccb8" stroke-dasharray="5 4" stroke-width="1.2"/><text x="${minX + 12}" y="${minY + 18}" font-size="11.5" font-weight="600" fill="#2b5540">${esc(g.title)}</text></g>`;
  }).join('');

  const edgePaths = edges.map(e => {
    const a = pos.get(e.source), b = pos.get(e.target);
    if (!a || !b) return '';
    let x1, y1, x2, y2, d, lx, ly;
    if (horizontal) {
      const forward = b.cx >= a.cx;
      x1 = forward ? a.x + a.w : a.x; y1 = a.cy;
      x2 = forward ? b.x : b.x + b.w; y2 = b.cy;
      const dx = Math.max(28, Math.abs(x2 - x1) * 0.45) * (forward ? 1 : -1);
      d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
      lx = (x1 + x2) / 2; ly = (y1 + y2) / 2 - 8;
    } else {
      const forward = b.cy >= a.cy;
      x1 = a.cx; y1 = forward ? a.y + a.h : a.y;
      x2 = b.cx; y2 = forward ? b.y : b.y + b.h;
      const dy = Math.max(26, Math.abs(y2 - y1) * 0.45) * (forward ? 1 : -1);
      d = `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`;
      lx = (x1 + x2) / 2; ly = (y1 + y2) / 2 - 6;
    }
    const dash = e.style === 'dashed' ? ' stroke-dasharray="5 4"' : '';
    const sw = e.style === 'thick' ? '2.4' : '1.5';
    const labelSvg = e.label
      ? `<g><rect x="${lx - Math.min(80, e.label.length * 5.5 + 10)}" y="${ly - 10}" width="${Math.min(160, e.label.length * 11 + 20)}" height="18" rx="9" fill="#ffffff" stroke="#d5e2d4"/><text x="${lx}" y="${ly + 3}" text-anchor="middle" font-size="10.5" fill="#3b5a47">${esc(e.label.slice(0, 24))}</text></g>`
      : '';
    return `<path d="${d}" fill="none" stroke="#5b826a" stroke-width="${sw}"${dash} marker-end="url(#mm-arrow)"/>${labelSvg}`;
  }).join('');

  const nodeSvgs = nodes.map(n => {
    const p = pos.get(n.id);
    const lines = n.label.split('\n').flatMap(seg => seg.length > 18 ? [seg.slice(0, 17), seg.slice(17, 34) + (seg.length > 34 ? '…' : '')] : [seg]).slice(0, 2);
    let shapeSvg = `<rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="${n.shape === 'round' ? 22 : 8}" fill="#ffffff" stroke="#245c44" stroke-width="1.6"/>`;
    if (n.shape === 'diamond') {
      shapeSvg = `<polygon points="${p.cx},${p.y - 4} ${p.x + p.w + 4},${p.cy} ${p.cx},${p.y + p.h + 4} ${p.x - 4},${p.cy}" fill="#fdf9ef" stroke="#c97a2b" stroke-width="1.6"/>`;
    } else if (n.shape === 'db') {
      shapeSvg = `<rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="12" fill="#eef6f0" stroke="#1d5c42" stroke-width="1.8"/><ellipse cx="${p.cx}" cy="${p.y + 8}" rx="${p.w / 2 - 4}" ry="6" fill="#dfeee4" stroke="#1d5c42" stroke-width="1.2"/>`;
    } else if (n.shape === 'sub') {
      shapeSvg = `<rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="8" fill="#f5faf6" stroke="#1d5c42" stroke-width="1.6"/><line x1="${p.x + 10}" y1="${p.y}" x2="${p.x + 10}" y2="${p.y + p.h}" stroke="#1d5c42" stroke-width="1.2"/><line x1="${p.x + p.w - 10}" y1="${p.y}" x2="${p.x + p.w - 10}" y2="${p.y + p.h}" stroke="#1d5c42" stroke-width="1.2"/>`;
    }
    const textY = lines.length === 1 ? p.cy + 4 : p.cy - 4;
    const textSvg = lines.map((ln, idx) => `<text x="${p.cx}" y="${textY + idx * 16}" text-anchor="middle" font-size="12" font-weight="500" fill="#173829">${esc(ln)}</text>`).join('');
    return `<g class="mm-node">${shapeSvg}${textSvg}</g>`;
  }).join('');

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${Math.ceil(width)} ${Math.ceil(height)}" width="${Math.ceil(width)}" height="${Math.ceil(height)}" style="max-width:100%;height:auto;background:#ffffff;border-radius:8px;font-family:'Microsoft YaHei',sans-serif"><defs><marker id="mm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#5b826a"/></marker></defs>${groupRects}${edgePaths}${nodeSvgs}</svg>`;
}
