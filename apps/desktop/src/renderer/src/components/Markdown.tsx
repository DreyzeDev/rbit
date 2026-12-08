import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

function CodeBlock({ children }: { children: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="code">
      <button type="button" className="code__copy" onClick={() => void navigator.clipboard.writeText(children).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); })}>
        {copied ? "Copied" : "Copy"}
      </button>
      <pre><code>{children}</code></pre>
    </div>
  );
}

/** Renders model output. Raw HTML is not rendered (react-markdown default); links open in the OS browser. */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => (
            <a href={href} onClick={(e) => { e.preventDefault(); if (href && /^https?:\/\//i.test(href)) void window.rbit.openExternal(href); }}>{children}</a>
          ),
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children }) => {
            const raw = String(children);
            const block = /language-/.test(className ?? "") || raw.includes("\n");
            return block ? <CodeBlock>{raw.replace(/\n$/, "")}</CodeBlock> : <code className="md__inline">{children}</code>;
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
