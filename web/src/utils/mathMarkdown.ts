import katex from 'katex';
import type { ChatMessage, OfflineSearchHit, PaperDigestEntry } from '../types';

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const KATEX_CACHE_LIMIT = 2000;
const katexHtmlCache = new Map<string, string>();

export function renderLatex(latex: string, displayMode = false): string {
  const cleaned = (latex || '').trim();
  if (!cleaned) return '';
  const cacheKey = `${displayMode ? 'D' : 'I'}:${cleaned}`;
  const cached = katexHtmlCache.get(cacheKey);
  if (cached !== undefined) {
    return cached;
  }
  let html: string;
  try {
    html = katex.renderToString(cleaned, {
      displayMode,
      output: 'html',
      throwOnError: false,
      strict: 'ignore',
      trust: false,
    });
  } catch {
    html = `<code class="katex-fallback">${escapeHtml(cleaned)}</code>`;
  }
  if (katexHtmlCache.size >= KATEX_CACHE_LIMIT) {
    const oldestKey = katexHtmlCache.keys().next().value;
    if (oldestKey !== undefined) {
      katexHtmlCache.delete(oldestKey);
    }
  }
  katexHtmlCache.set(cacheKey, html);
  return html;
}

function sanitizeUrl(url: string): string | null {
  const trimmed = url.trim();
  if (/^(https?:\/\/|mailto:)/i.test(trimmed)) {
    return trimmed.replace(/"/g, '%22');
  }
  return null;
}

function renderInlineMarkdown(raw: string): string {
  if (!raw) return '';

  const tokens: string[] = [];
  const hold = (html: string): string => {
    const idx = tokens.length;
    tokens.push(html);
    return `\u0000TOK${idx}\u0000`;
  };

  let text = raw;

  // 1. Inline code first so $ or * inside code are untouched
  text = text.replace(/`([^`\n]+)`/g, (_m, code: string) =>
    hold(`<code>${escapeHtml(code)}</code>`)
  );

  // 2. Display math inside single line ($$...$$ or \[...\])
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) =>
    hold(`<span class="math-block-inline">${renderLatex(expr, true)}</span>`)
  );
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_m, expr: string) =>
    hold(`<span class="math-block-inline">${renderLatex(expr, true)}</span>`)
  );

  // 3. Inline math: $...$ (avoid matching currency like $5 alone or empty $$) and \(...\)
  text = text.replace(/\\\(([\s\S]+?)\\\)/g, (_m, expr: string) =>
    hold(`<span class="math-inline">${renderLatex(expr, false)}</span>`)
  );
  text = text.replace(/(?<!\\)\$([^\s$][^$\n]*?[^\s$]|[^\s$])\$/g, (_m, expr: string) =>
    hold(`<span class="math-inline">${renderLatex(expr, false)}</span>`)
  );

  // 4. Escape all remaining raw HTML to prevent XSS
  text = escapeHtml(text);

  // 5. Links [label](url)
  text = text.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label: string, url: string) => {
    const safe = sanitizeUrl(url);
    if (!safe) return `${label} (${url})`;
    return hold(
      `<a href="${safe}" target="_blank" rel="noopener noreferrer">${label}</a>`
    );
  });

  // 6. Bold & italic & strikethrough
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  text = text.replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, '<em>$1</em>');
  text = text.replace(/~~([^~]+)~~/g, '<del>$1</del>');

  // 6b. Subtly mute parenthetical English glosses so Chinese reading flow stays primary
  text = text.replace(
    /（([A-Za-z][A-Za-z0-9\s,./+-]{2,48})）/g,
    '<span class="en-gloss">（$1）</span>'
  );
  text = text.replace(
    /\(([A-Za-z][A-Za-z0-9\s,./+-]{3,48})\)/g,
    (m, inner: string) => {
      if (/^(Eq\.|Fig\.|Table|Sec\.|Algorithm|Appendix)/i.test(inner.trim())) {
        return m;
      }
      return `<span class="en-gloss">(${inner})</span>`;
    }
  );

  // 7. Restore tokens
  text = text.replace(/\u0000TOK(\d+)\u0000/g, (_m, i: string) => tokens[Number(i)] ?? '');

  return text;
}

function autoStructureAcademicProse(src: string): string {
  // Only transform non-block-placeholder text so code blocks & $$ math remain untouched
  let text = src;

  // 1. Break inline 【Section】 markers into separate sub-paragraphs
  text = text.replace(/([^\n])\s*(【[^】\n]{2,40}】)/g, '$1\n\n**$2** ');
  text = text.replace(/^(【[^】\n]{2,40}】)/gm, '**$1** ');

  // 2. Split inline "输入：... 输出：..." into structured bullet points
  text = text.replace(/(^|[。；;\n])\s*(输入|输出)\s*[：:]\s*/g, (_m, lead: string, label: string) => {
    const prefix = lead && lead !== '\n' ? `${lead}\n` : lead;
    return `${prefix}- **${label}**：`;
  });

  // 3. Split inline "其一，...；其二，...；其三，..." into clean bullet points
  text = text.replace(
    /(^|[：:。；;\n])\s*(其[一二三四五六])[，,：:]\s*/g,
    (_m, lead: string, label: string) => {
      const prefix = lead && lead !== '\n' ? `${lead}\n` : lead;
      return `${prefix}- **${label}**：`;
    }
  );

  // 4. Split inline numbered enumerations (1)/(2)/(3) or 1）/2） into clean bullets
  text = text.replace(
    /(^|[：:。；;\n])\s*[（(](\d{1,2})[）)]\s*/g,
    (_m, lead: string, num: string) => {
      const prefix = lead && lead !== '\n' ? `${lead}\n` : lead;
      return `${prefix}- **(${num})** `;
    }
  );
  text = text.replace(
    /(^|[：:。；;\n])\s*(\d{1,2})）\s*/g,
    (_m, lead: string, num: string) => {
      const prefix = lead && lead !== '\n' ? `${lead}\n` : lead;
      return `${prefix}- **(${num})** `;
    }
  );

  // 5. Auto-bold short concept titles before "：" at the start of bullet items
  text = text.replace(
    /^(\s*[-*+]\s+)(?!\*\*)([^：:\n*$]{2,24})[：:]\s*(.+)$/gm,
    '$1**$2**：$3'
  );
  text = text.replace(
    /^(\s*[-*+]\s+\*\*\(\d{1,2}\)\*\*\s+)([^：:\n*$]{2,26})[：:]\s*(.+)$/gm,
    '$1**$2**：$3'
  );

  return text;
}

function isTableSeparator(line: string): boolean {
  return /^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/.test(line);
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

export function renderMathMarkdown(markdown: string): string {
  if (!markdown || !markdown.trim()) return '';

  const normalized = markdown.replace(/\r\n/g, '\n');
  const blocks: string[] = [];
  const holdBlock = (html: string): string => {
    const idx = blocks.length;
    blocks.push(html);
    return `\n\u0000BLK${idx}\u0000\n`;
  };

  // Extract fenced code blocks first
  let src = normalized.replace(/```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g, (_m, lang: string, code: string) => {
    const langClass = lang ? ` data-lang="${escapeHtml(lang)}"` : '';
    return holdBlock(
      `<pre class="md-code-block"${langClass}><code>${escapeHtml(code.replace(/\n$/, ''))}</code></pre>`
    );
  });

  // Extract multi-line display math blocks ($$...$$ and \[...\])
  src = src.replace(/\$\$\s*\n?([\s\S]+?)\n?\s*\$\$/g, (_m, expr: string) =>
    holdBlock(`<div class="md-math-block">${renderLatex(expr, true)}</div>`)
  );
  src = src.replace(/\\\[\s*\n?([\s\S]+?)\n?\s*\\\]/g, (_m, expr: string) =>
    holdBlock(`<div class="md-math-block">${renderLatex(expr, true)}</div>`)
  );

  src = autoStructureAcademicProse(src);

  const lines = src.split('\n');
  const out: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Block placeholder
    const blkMatch = trimmed.match(/^\u0000BLK(\d+)\u0000$/);
    if (blkMatch) {
      out.push(blocks[Number(blkMatch[1])] ?? '');
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      out.push('<hr />');
      i += 1;
      continue;
    }

    // Headings
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      out.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`);
      i += 1;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      out.push(
        `<blockquote>${quoteLines.map((q) => `<p>${renderInlineMarkdown(q)}</p>`).join('')}</blockquote>`
      );
      continue;
    }

    // Markdown table
    if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers
        .map((h) => `<th>${renderInlineMarkdown(h)}</th>`)
        .join('')}</tr></thead>`;
      const tbody = `<tbody>${rows
        .map(
          (r) =>
            `<tr>${r.map((c) => `<td>${renderInlineMarkdown(c)}</td>`).join('')}</tr>`
        )
        .join('')}</tbody>`;
      out.push(`<div class="md-table-wrap"><table>${thead}${tbody}</table></div>`);
      continue;
    }

    // Unordered list
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ''));
        i += 1;
      }
      out.push(
        `<ul>${items.map((item) => `<li>${renderInlineMarkdown(item)}</li>`).join('')}</ul>`
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      out.push(
        `<ol>${items.map((item) => `<li>${renderInlineMarkdown(item)}</li>`).join('')}</ol>`
      );
      continue;
    }

    // Paragraph
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\u0000BLK\d+\u0000$/.test(lines[i].trim()) &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith('>') &&
      !/^[-*+]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim()) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    out.push(`<p>${paraLines.map((p) => renderInlineMarkdown(p)).join('<br />')}</p>`);
  }

  return out.join('\n');
}

export function splitStreamingMarkdown(
  content: string,
  targetChunkChars = 1500
): { stableBlocks: string[]; activeTail: string } {
  if (!content) {
    return { stableBlocks: [], activeTail: '' };
  }
  const normalized = content.replace(/\r\n/g, '\n');
  if (normalized.length < targetChunkChars) {
    return { stableBlocks: [], activeTail: normalized };
  }

  const lines = normalized.split('\n');
  let inCodeFence = false;
  let inDollarBlock = false;
  let inBracketBlock = false;

  const safeBoundaries: number[] = [];
  for (let i = 0; i < lines.length; i += 1) {
    const trimmed = lines[i].trim();

    if (/^```/.test(trimmed)) {
      inCodeFence = !inCodeFence;
      continue;
    }
    if (inCodeFence) continue;

    if (!inBracketBlock && /^\$\$/.test(trimmed)) {
      if (trimmed === '$$' || !/\$\$$/.test(trimmed.slice(2))) {
        inDollarBlock = !inDollarBlock;
      }
      continue;
    }
    if (inDollarBlock && /\$\$$/.test(trimmed)) {
      inDollarBlock = false;
      continue;
    }

    if (!inDollarBlock && /^\\\[/.test(trimmed)) {
      if (!/\\\]$/.test(trimmed.slice(2))) {
        inBracketBlock = true;
      }
      continue;
    }
    if (inBracketBlock && /\\\]$/.test(trimmed)) {
      inBracketBlock = false;
      continue;
    }

    if (!inCodeFence && !inDollarBlock && !inBracketBlock && trimmed === '') {
      // Do not split right inside a Markdown table block (empty lines don't occur mid-table anyway)
      const prevTrimmed = i > 0 ? lines[i - 1].trim() : '';
      const nextTrimmed = i + 1 < lines.length ? lines[i + 1].trim() : '';
      if (!prevTrimmed || !nextTrimmed.startsWith('|')) {
        safeBoundaries.push(i);
      }
    }
  }

  if (safeBoundaries.length === 0) {
    return { stableBlocks: [], activeTail: normalized };
  }

  // Keep the last incomplete tail uncommitted unless there is a blank line safely separating finished sections
  const stableBlocks: string[] = [];
  let startLine = 0;
  let currentChars = 0;

  for (let lineIdx = 0; lineIdx < lines.length; lineIdx += 1) {
    currentChars += lines[lineIdx].length + 1;
    if (safeBoundaries.includes(lineIdx) && currentChars >= targetChunkChars) {
      const chunk = lines.slice(startLine, lineIdx).join('\n').trim();
      if (chunk) {
        stableBlocks.push(chunk);
      }
      startLine = lineIdx + 1;
      currentChars = 0;
    }
  }

  const activeTail = lines.slice(startLine).join('\n');
  return { stableBlocks, activeTail };
}

export function formatPaperNumber(indexInDay: number): string {
  return `#${String(indexInDay).padStart(2, '0')}`;
}

export function resolveAssetUrl(url: string): string {
  const trimmed = (url || '').trim();
  if (!trimmed) return '';
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  const base = (import.meta.env.BASE_URL || '/').replace(/\/?$/, '/');
  return `${base}${trimmed.replace(/^\/+/, '')}`;
}

export function buildOfflineSearchResults(
  paper: PaperDigestEntry,
  query: string
): OfflineSearchHit[] {
  const corpus: { moduleLabel: string; fieldLabel: string; text: string }[] = [
    {
      moduleLabel: '模块 1 · TL;DR 与星级',
      fieldLabel: '一句话总结与评分理由',
      text: `${paper.tldr_and_rating.tldr}\n${paper.tldr_and_rating.rating_reason}`,
    },
    {
      moduleLabel: '模块 2 · 元信息与开源状态',
      fieldLabel: '作者/机构/开源说明',
      text: `${paper.metadata.title_en} ${paper.metadata.title_zh}\n${paper.metadata.affiliations.join(', ')}\n${paper.metadata.open_source.status_note}`,
    },
    {
      moduleLabel: '模块 3 · 痛点与 Motivation',
      fieldLabel: '现有痛点',
      text: paper.motivation.pain_points.join('\n'),
    },
    {
      moduleLabel: '模块 3 · 痛点与 Motivation',
      fieldLabel: '核心洞察 (Core Insight)',
      text: paper.motivation.core_insight,
    },
    {
      moduleLabel: '模块 4 · 方法与数据',
      fieldLabel: '方法总览与输入输出',
      text: `${paper.methodology.overview}\n${paper.methodology.io_spec}`,
    },
    {
      moduleLabel: '模块 4 · 方法与数据',
      fieldLabel: '训练机制与数据指标',
      text: `${paper.methodology.training_mechanism}\n${paper.methodology.data_and_metrics}`,
    },
    {
      moduleLabel: '模块 5 · 公式与算法',
      fieldLabel: '关键公式',
      text: paper.formulas_and_algorithm.key_formulas
        .map((f) => `${f.name}: ${f.latex} — ${f.explanation}`)
        .join('\n'),
    },
    {
      moduleLabel: '模块 5 · 公式与目标设计',
      fieldLabel: '奖励/损失设计',
      text: paper.formulas_and_algorithm.reward_or_loss_design,
    },
    {
      moduleLabel: '模块 6 · 实验与消融',
      fieldLabel: '平台与灵巧手型号',
      text: [
        `仿真器: ${paper.experiments.simulators.join(', ')}`,
        `真机平台: ${paper.experiments.real_world_platforms.join(', ')}`,
        `灵巧手型号: ${paper.experiments.hand_models.join(', ')}`,
      ].join('\n'),
    },
    {
      moduleLabel: '模块 6 · 实验与消融',
      fieldLabel: '量化结果与消融',
      text: [
        paper.experiments.key_quantitative_results,
        (paper.experiments.baselines_comparison || []).join('\n'),
        paper.experiments.ablation_findings.join('\n'),
      ].join('\n'),
    },
    {
      moduleLabel: '模块 7 · 局限与灵巧手启发',
      fieldLabel: '局限性',
      text: paper.limitations_and_takeaways.limitations.join('\n'),
    },
    {
      moduleLabel: '模块 7 · 局限与灵巧手启发',
      fieldLabel: '灵巧手迁移启发',
      text: paper.limitations_and_takeaways.dexterous_hand_takeaways.join('\n'),
    },
  ];

  const cleanQuery = query.trim().toLowerCase();
  const terms = cleanQuery
    .split(/[\s,，。？?!！、/]+/)
    .map((t) => t.trim())
    .filter((t) => t.length >= 2);

  // Add Chinese semantic hints for common quick-ask chips
  const expandedTerms = new Set(terms);
  if (cleanQuery.includes('公式') || cleanQuery.includes('推导')) {
    ['公式', '损失', '奖励', 'loss', 'reward', '目标'].forEach((k) => expandedTerms.add(k));
  }
  if (cleanQuery.includes('sota') || cleanQuery.includes('消融') || cleanQuery.includes('对比')) {
    ['baseline', '消融', '实验', '量化', '成功率', '对比'].forEach((k) => expandedTerms.add(k));
  }
  if (cleanQuery.includes('灵巧手') || cleanQuery.includes('迁移')) {
    ['灵巧手', '迁移', '手', 'hand', 'dexterous', '触觉', '启发'].forEach((k) => expandedTerms.add(k));
  }
  if (cleanQuery.includes('复现') || cleanQuery.includes('硬件') || cleanQuery.includes('代码')) {
    ['开源', 'code', '仿真', '真机', '平台', 'gpu', '权重', '硬件'].forEach((k) => expandedTerms.add(k));
  }
  if (cleanQuery.includes('局限') || cleanQuery.includes('缺点')) {
    ['局限', '不足', '限制', '失败', '挑战'].forEach((k) => expandedTerms.add(k));
  }

  const hits: OfflineSearchHit[] = [];
  for (const item of corpus) {
    if (!item.text.trim()) continue;
    const hay = `${item.moduleLabel} ${item.fieldLabel} ${item.text}`.toLowerCase();
    let score = 0;
    if (cleanQuery && hay.includes(cleanQuery)) score += 6;
    for (const term of expandedTerms) {
      if (hay.includes(term)) score += 2;
    }
    if (score > 0) {
      hits.push({
        moduleLabel: item.moduleLabel,
        fieldLabel: item.fieldLabel,
        snippet: item.text.trim().slice(0, 360) + (item.text.trim().length > 360 ? '…' : ''),
        score,
      });
    }
  }

  hits.sort((a, b) => b.score - a.score);
  return hits.slice(0, 4);
}

export function buildCopyPrompt(
  paper: PaperDigestEntry,
  question: string,
  selectedQuote: string
): string {
  const num = formatPaperNumber(paper.index_in_day);
  const lines = [
    `请结合以下论文精读信息回答我的问题（使用中文，涉及公式请用 LaTeX）：`,
    ``,
    `- 论文编号：${num}`,
    `- arXiv ID：${paper.arxiv_id}`,
    `- 英文标题：${paper.metadata.title_en}`,
    `- 中文标题：${paper.metadata.title_zh}`,
    `- arXiv 链接：${paper.metadata.links.arxiv_abs}`,
    `- 一句话 TL;DR：${paper.tldr_and_rating.tldr}`,
  ];
  if (selectedQuote.trim()) {
    lines.push('', `> 我选中的原文/精读片段：`, `> ${selectedQuote.trim().replace(/\n/g, '\n> ')}`);
  }
  lines.push('', `我的问题：${question.trim() || '请深度拆解这篇论文的核心方法、公式推导与灵巧手迁移价值。'}`);
  return lines.join('\n');
}

export function buildExportNotesMarkdown(
  paper: PaperDigestEntry,
  noteContent: string,
  messages: ChatMessage[]
): string {
  const lines = [
    `# ${formatPaperNumber(paper.index_in_day)} ${paper.metadata.title_en}`,
    ``,
    `- **中文标题**：${paper.metadata.title_zh}`,
    `- **arXiv ID**：\`${paper.arxiv_id}\``,
    `- **推荐星级**：${'★'.repeat(Math.max(1, Math.min(5, paper.tldr_and_rating.stars)))} (${paper.tldr_and_rating.stars}/5)`,
    `- **链接**：${paper.metadata.links.arxiv_abs}`,
    paper.metadata.links.code ? `- **代码仓库**：${paper.metadata.links.code}` : '',
    `- **TL;DR**：${paper.tldr_and_rating.tldr}`,
    ``,
    `## 个人精读笔记`,
    ``,
    noteContent.trim() || '_（暂无笔记）_',
  ].filter((line) => line !== undefined);

  const validMsgs = messages.filter((m) => !m.is_offline_search && (m.role === 'user' || m.role === 'assistant'));
  if (validMsgs.length > 0) {
    lines.push('', '## Side Chat 对话记录', '');
    for (const msg of validMsgs) {
      const label = msg.role === 'user' ? '### Q' : '### A';
      lines.push(label);
      if (msg.selected_quote) {
        lines.push('', `> 引用片段：${msg.selected_quote}`);
      }
      lines.push('', msg.content, '');
    }
  }

  return lines.join('\n');
}
