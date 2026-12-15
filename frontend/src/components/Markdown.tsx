import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
// Заменяем только две известные конструкции отчёта. Ответы API остаются текстом внутри блока кода.
function normalize(text: string) {
  return text.replace(
    /<details><summary>(Ожидалось|Получено)<\/summary>\n\n<pre>([\s\S]*?)<\/pre>\n\n<\/details>/g,
    (_, label: string, body: string) => {
      const raw = body.replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')
      return (
        '**' +
        label +
        '**\n\n' +
        raw
          .split('\n')
          .map((s) => '    ' + s)
          .join('\n')
      )
    },
  )
}
export default function MarkdownPreview({ text }: { text: string }) {
  return (
    <article className="markdown pad">
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{ img: () => null, a: ({ children }) => <span>{children}</span> }}
      >
        {normalize(text)}
      </Markdown>
    </article>
  )
}
