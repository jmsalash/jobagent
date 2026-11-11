import { Fragment } from 'react'
import './Markdown.css'

// Enough Markdown to preview a career record: headings, paragraphs, bullet and numbered
// lists (nested by indentation), bold, italic, inline code, links and rules. Built as
// React elements, never as HTML strings, so nothing in the text can inject markup.

function inline(text, keyBase = 'i') {
  const out = []
  const re = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g
  let last = 0
  let m
  let k = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const t = m[0]
    const key = `${keyBase}-${k++}`
    if (t.startsWith('**') || t.startsWith('__')) out.push(<strong key={key}>{inline(t.slice(2, -2), key)}</strong>)
    else if (t.startsWith('`')) out.push(<code key={key}>{t.slice(1, -1)}</code>)
    else if (t.startsWith('[')) {
      const [, label, href] = t.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/)
      const safe = /^(https?:|mailto:)/i.test(href) ? href : undefined
      out.push(safe
        ? <a key={key} href={safe} target="_blank" rel="noreferrer">{label}</a>
        : <Fragment key={key}>{label}</Fragment>)
    } else out.push(<em key={key}>{inline(t.slice(1, -1), key)}</em>)
    last = m.index + t.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function parse(src) {
  const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n')
  const blocks = []
  let para = []
  let list = null

  const flushPara = () => {
    if (para.length) blocks.push({ type: 'p', text: para.join(' ') })
    para = []
  }
  const flushList = () => {
    if (list) blocks.push(list)
    list = null
  }

  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '')
    if (!line.trim()) { flushPara(); flushList(); continue }
    const h = line.match(/^(#{1,6})\s+(.*)$/)
    if (h) { flushPara(); flushList(); blocks.push({ type: 'h', level: h[1].length, text: h[2] }); continue }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flushPara(); flushList(); blocks.push({ type: 'hr' }); continue }
    const li = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/)
    if (li) {
      flushPara()
      const ordered = /\d/.test(li[2])
      if (!list) list = { type: 'list', ordered, items: [] }
      list.items.push({ depth: Math.min(3, Math.floor(li[1].replace(/\t/g, '  ').length / 2)), text: li[3] })
      continue
    }
    if (list && /^\s+/.test(raw)) {
      // A wrapped continuation of the last list item.
      list.items[list.items.length - 1].text += ` ${line.trim()}`
      continue
    }
    flushList()
    para.push(line.trim())
  }
  flushPara(); flushList()
  return blocks
}

export default function Markdown({ text }) {
  const blocks = parse(text)
  return (
    <div className="md">
      {blocks.map((b, i) => {
        if (b.type === 'h') {
          const Tag = `h${Math.min(6, b.level + 1)}`
          return <Tag key={i}>{inline(b.text, `h${i}`)}</Tag>
        }
        if (b.type === 'hr') return <hr key={i} />
        if (b.type === 'list') {
          const Tag = b.ordered ? 'ol' : 'ul'
          return (
            <Tag key={i}>
              {b.items.map((it, j) => (
                <li key={j} style={it.depth ? { marginLeft: it.depth * 18 } : undefined}>
                  {inline(it.text, `l${i}-${j}`)}
                </li>
              ))}
            </Tag>
          )
        }
        return <p key={i}>{inline(b.text, `p${i}`)}</p>
      })}
    </div>
  )
}
