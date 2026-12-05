import { useMemo } from "react";
import ReactMarkdown, { Components, defaultUrlTransform } from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import type { PluggableList } from "unified";
import { ActivePdfTarget, CitationItem } from "../types";

interface MarkdownAnswerProps {
  content: string;
  citations: CitationItem[];
  onSelectCitation: (target: ActivePdfTarget) => void;
  isStreaming?: boolean;
}

interface MdNode {
  type: string;
  value?: string;
  url?: string;
  children?: MdNode[];
}

const CITE_TOKEN_RE = /\[P(\d+)\]/g;
const CODE_SEGMENT_RE = /(```[\s\S]*?(?:```|$)|`[^`\n]+`)/g;

/**
 * Normalizes \(...\) -> $...$ and \[...\] -> $$...$$ outside code blocks,
 * and during streaming escapes unclosed $ / $$ delimiters so partial formulas
 * stay plain text until their closing delimiter arrives.
 */
export function prepareMathMarkdown(raw: string, isStreaming: boolean): string {
  const parts = raw.split(CODE_SEGMENT_RE);
  const transformed = parts.map((part, idx) => {
    // Odd indices are fenced or inline code segments captured by CODE_SEGMENT_RE
    if (idx % 2 === 1) return part;

    // 1. Convert completed \[...\] and \(...\) pairs (not preceded by a backslash like \\[4pt])
    let text = part
      .replace(
        /(^|[^\\])\\\[([\s\S]*?)\\\]/g,
        (_m, prefix: string, inner: string) => `${prefix}\n$$\n${inner.trim()}\n$$\n`
      )
      .replace(
        /(^|[^\\])\\\(([\s\S]*?)\\\)/g,
        (_m, prefix: string, inner: string) => `${prefix}$${inner.trim()}$`
      );

    if (!isStreaming) {
      return text;
    }

    // 2. While streaming, escape any unclosed trailing \( or \[ and unclosed $ or $$
    text = text.replace(/(^|[^\\])\\(\[|\()/g, (_m, prefix: string, ch: string) => `${prefix}\\\\${ch}`);

    let openDisplayAt: number | null = null;
    let openInlineAt: number | null = null;
    for (let i = 0; i < text.length; i += 1) {
      if (text[i] === "\\") {
        i += 1;
        continue;
      }
      if (text.startsWith("$$", i)) {
        if (openDisplayAt !== null) {
          openDisplayAt = null;
        } else if (openInlineAt === null) {
          openDisplayAt = i;
        }
        i += 1;
        continue;
      }
      if (text[i] === "$") {
        if (openDisplayAt !== null) continue;
        if (openInlineAt !== null) {
          openInlineAt = null;
        } else {
          openInlineAt = i;
        }
        continue;
      }
      if (openInlineAt !== null && text[i] === "\n" && text[i + 1] === "\n") {
        openInlineAt = null;
      }
    }

    if (openDisplayAt !== null) {
      text = `${text.slice(0, openDisplayAt)}\\$\\$${text.slice(openDisplayAt + 2)}`;
    } else if (openInlineAt !== null) {
      text = `${text.slice(0, openInlineAt)}\\$${text.slice(openInlineAt + 1)}`;
    }
    return text;
  });

  return transformed.join("");
}

/**
 * Remark plugin that turns inline [P#] markers into cite:P# link nodes
 * inside prose, lists, headings, and tables while skipping code and math nodes.
 */
function remarkCitationChips() {
  return (tree: MdNode) => {
    const transformChildren = (parent: MdNode) => {
      if (!parent.children) return;
      const nextChildren: MdNode[] = [];
      for (const child of parent.children) {
        if (
          child.type === "code" ||
          child.type === "inlineCode" ||
          child.type === "link" ||
          child.type === "math" ||
          child.type === "inlineMath"
        ) {
          nextChildren.push(child);
          continue;
        }
        if (child.type === "text" && typeof child.value === "string") {
          CITE_TOKEN_RE.lastIndex = 0;
          let lastIdx = 0;
          let match: RegExpExecArray | null;
          while ((match = CITE_TOKEN_RE.exec(child.value)) !== null) {
            if (match.index > lastIdx) {
              nextChildren.push({
                type: "text",
                value: child.value.slice(lastIdx, match.index),
              });
            }
            const label = `P${match[1]}`;
            nextChildren.push({
              type: "link",
              url: `cite:${label}`,
              children: [{ type: "text", value: label }],
            });
            lastIdx = match.index + match[0].length;
          }
          if (lastIdx === 0) {
            nextChildren.push(child);
          } else if (lastIdx < child.value.length) {
            nextChildren.push({ type: "text", value: child.value.slice(lastIdx) });
          }
          continue;
        }
        transformChildren(child);
        nextChildren.push(child);
      }
      parent.children = nextChildren;
    };

    transformChildren(tree);
  };
}

function safeUrlTransform(url: string): string {
  if (/^cite:P\d+$/.test(url)) return url;
  return defaultUrlTransform(url);
}

const REMARK_PLUGINS: PluggableList = [remarkGfm, remarkMath, remarkCitationChips];
const REHYPE_PLUGINS: PluggableList = [[rehypeKatex, { throwOnError: false }]];

export default function MarkdownAnswer({
  content,
  citations,
  onSelectCitation,
  isStreaming = false,
}: MarkdownAnswerProps) {
  const citeMap = useMemo(
    () => new Map(citations.map((c) => [c.label, c])),
    [citations]
  );

  const normalizedContent = useMemo(
    () => prepareMathMarkdown(content, isStreaming),
    [content, isStreaming]
  );

  const components = useMemo<Components>(
    () => ({
      table: ({ children }) => (
        <div className="md-table-wrap">
          <table>{children}</table>
        </div>
      ),
      pre: ({ children }) => <pre className="md-pre">{children}</pre>,
      a: ({ href, children }) => {
        if (href && href.startsWith("cite:")) {
          const label = href.slice(5);
          const cite = citeMap.get(label);
          if (cite) {
            const shortTitle =
              cite.title.length > 26 ? `${cite.title.slice(0, 26)}…` : cite.title;
            return (
              <button
                type="button"
                className="cite-chip"
                title={`${cite.title} — Page ${cite.page}`}
                onClick={() =>
                  onSelectCitation({
                    document_id: cite.document_id,
                    title: cite.title,
                    page: cite.page,
                    bboxes: cite.bboxes,
                    snippet: cite.snippet,
                  })
                }
              >
                {cite.label} · {shortTitle}, p.{cite.page}
              </button>
            );
          }
          return <span className="cite-pending">[{label}]</span>;
        }
        return (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {children}
          </a>
        );
      },
    }),
    [citeMap, onSelectCitation]
  );

  return (
    <div className="md-body">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        urlTransform={safeUrlTransform}
        skipHtml
        components={components}
      >
        {normalizedContent}
      </ReactMarkdown>
    </div>
  );
}
