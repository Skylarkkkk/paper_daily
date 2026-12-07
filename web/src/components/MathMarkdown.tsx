import { useMemo } from 'react';
import { renderLatex, renderMathMarkdown } from '../utils/mathMarkdown';

interface MathMarkdownProps {
  content: string;
  className?: string;
}

export function MathMarkdown({ content, className = '' }: MathMarkdownProps) {
  const html = useMemo(() => renderMathMarkdown(content), [content]);
  return (
    <div
      className={`math-md ${className}`.trim()}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

interface FormulaDisplayProps {
  latex: string;
  displayMode?: boolean;
  className?: string;
}

export function FormulaDisplay({
  latex,
  displayMode = true,
  className = '',
}: FormulaDisplayProps) {
  const html = useMemo(() => renderLatex(latex, displayMode), [latex, displayMode]);
  return (
    <div
      className={`formula-render ${className}`.trim()}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
