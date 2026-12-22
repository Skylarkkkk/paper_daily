import { memo, useMemo } from 'react';
import {
  renderLatex,
  renderMathMarkdown,
  splitStreamingMarkdown,
} from '../utils/mathMarkdown';

interface MathMarkdownProps {
  content: string;
  className?: string;
}

export const MathMarkdown = memo(function MathMarkdown({
  content,
  className = '',
}: MathMarkdownProps) {
  const html = useMemo(() => renderMathMarkdown(content), [content]);
  const dangerous = useMemo(() => ({ __html: html }), [html]);
  return (
    <div
      className={`math-md ${className}`.trim()}
      dangerouslySetInnerHTML={dangerous}
    />
  );
});

interface StreamingMathMarkdownProps {
  content: string;
  className?: string;
}

export const StreamingMathMarkdown = memo(function StreamingMathMarkdown({
  content,
  className = '',
}: StreamingMathMarkdownProps) {
  const { stableBlocks, activeTail } = useMemo(
    () => splitStreamingMarkdown(content, 1500),
    [content]
  );

  if (stableBlocks.length === 0) {
    return <MathMarkdown content={activeTail} className={className} />;
  }

  return (
    <div className={`streaming-md-wrap ${className}`.trim()}>
      {stableBlocks.map((block, idx) => (
        <MathMarkdown key={idx} content={block} />
      ))}
      {activeTail.trim() ? <MathMarkdown content={activeTail} /> : null}
    </div>
  );
});

interface FormulaDisplayProps {
  latex: string;
  displayMode?: boolean;
  className?: string;
}

export const FormulaDisplay = memo(function FormulaDisplay({
  latex,
  displayMode = true,
  className = '',
}: FormulaDisplayProps) {
  const html = useMemo(() => renderLatex(latex, displayMode), [latex, displayMode]);
  const dangerous = useMemo(() => ({ __html: html }), [html]);
  return (
    <div
      className={`formula-render ${className}`.trim()}
      dangerouslySetInnerHTML={dangerous}
    />
  );
});
