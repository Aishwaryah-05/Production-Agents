// Tiny, safe markdown renderer for agent answers: **bold**, _italic_, `code`, bullet lists, paragraphs.
function inline(text, key) {
  const parts = [];
  const re = /(\*\*[^*]+\*\*|_[^_]+_|`[^`]+`)/g;
  let last = 0, m, i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) parts.push(<b key={key + "-" + i++}>{t.slice(2, -2)}</b>);
    else if (t.startsWith("`")) parts.push(<code key={key + "-" + i++}>{t.slice(1, -1)}</code>);
    else parts.push(<em key={key + "-" + i++}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export default function Markdown({ text = "" }) {
  const blocks = [];
  let list = null;
  String(text).split("\n").forEach((line, idx) => {
    const li = line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
    if (li) {
      if (!list) { list = []; blocks.push({ type: "ul", items: list }); }
      list.push(li[1]);
      return;
    }
    list = null;
    if (line.trim()) blocks.push({ type: "p", text: line.replace(/^#+\s*/, ""), heading: /^#+\s/.test(line), idx });
  });
  return (
    <>
      {blocks.map((b, i) =>
        b.type === "ul" ? (
          <ul key={i}>{b.items.map((it, j) => <li key={j}>{inline(it, `${i}-${j}`)}</li>)}</ul>
        ) : (
          <p key={i}>{b.heading ? <b>{b.text}</b> : inline(b.text, String(i))}</p>
        )
      )}
    </>
  );
}
