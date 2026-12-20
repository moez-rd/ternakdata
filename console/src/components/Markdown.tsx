import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

/** Markdown, with GitHub's tables and lists, as notebooks and READMEs have it. Raw HTML in
 * it shows as text: it never becomes part of the page. */
export function Markdown({ children }: { children: string }) {
  return (
    <div className="space-y-3 text-base leading-relaxed text-text">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => <h1 className="mt-4 mb-2 border-b border-border pb-1 text-2xl font-semibold first:mt-0">{children}</h1>,
          h2: ({ children }) => <h2 className="mt-4 mb-2 text-lg font-semibold first:mt-0">{children}</h2>,
          h3: ({ children }) => <h3 className="mt-3 mb-1.5 text-base font-semibold first:mt-0">{children}</h3>,
          p: ({ children }) => <p className="m-0">{children}</p>,
          ul: ({ children }) => <ul className="m-0 list-disc space-y-1 pl-6">{children}</ul>,
          ol: ({ children }) => <ol className="m-0 list-decimal space-y-1 pl-6">{children}</ol>,
          blockquote: ({ children }) => (
            <blockquote className="m-0 border-l-2 border-border pl-4 text-muted">{children}</blockquote>
          ),
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer" className="text-accent underline underline-offset-2">
              {children}
            </a>
          ),
          pre: ({ children }) => (
            <pre className="m-0 overflow-x-auto rounded-md border border-border bg-bg p-3 font-mono text-code">
              {children}
            </pre>
          ),
          code: ({ className, children }) =>
            className ? (
              <code className="font-mono text-code">{children}</code>
            ) : (
              <code className="rounded bg-bg px-1 py-0.5 font-mono text-[0.9em]">{children}</code>
            ),
          table: ({ children }) => (
            <div className="overflow-x-auto">
              <table className="m-0 w-full border-collapse text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border border-border bg-bg px-3 py-1.5 text-left font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border border-border px-3 py-1.5">{children}</td>,
          hr: () => <hr className="border-border" />,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}
