#!/usr/bin/env python3
"""Fetch explicitly published Notion pages into a temporary Jekyll checkout."""
import html
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = "43cafe03-917e-80c5-a281-efbb9b1951d4"
PREFIX = "[공개]"
API = "https://api.notion.com/v1/"
VERSION = "2026-12-01"
OUT = Path("_posts")
ASSETS = Path("assets/img/notion")
KST = timezone(timedelta(hours=9))
TOKEN = os.environ.get("NOTION_TOKEN", "")
WARNINGS = set()

def api(path):
    request = Request(API + path, headers={
        "Authorization": "Bearer " + TOKEN, "Notion-Version": VERSION})
    for attempt in range(5):
        try:
            with urlopen(request, timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise RuntimeError(f"Notion API failed: HTTP {exc.code}") from None
            time.sleep(min(30, int(exc.headers.get("Retry-After", 2 ** attempt))))
    raise RuntimeError("Notion API retries exhausted")

def children(block_id):
    result, cursor = [], None
    while True:
        args = {"page_size": 100}
        if cursor:
            args["start_cursor"] = cursor
        data = api(f"blocks/{block_id}/children?{urlencode(args)}")
        result.extend(x for x in data["results"] if not x.get("archived") and not x.get("in_trash"))
        if not data["has_more"]:
            return result
        cursor = data["next_cursor"]
        if not cursor:
            raise RuntimeError("Missing pagination cursor")

def esc(text):
    return html.escape(str(text), quote=True)

def safe_url(url):
    if not isinstance(url, str):
        return ""
    parsed = urlsplit(url)
    if parsed.scheme == "http" and parsed.hostname == "solved.ac":
        return "https:" + url[5:]
    return url if parsed.scheme in ("https", "http", "mailto") else ""

def plain(items):
    return "".join(t.get("plain_text", t.get("text", {}).get("content", "")) for t in items)

def inline(items):
    parts = []
    for t in items:
        if t.get("type") == "equation":
            raw = t["equation"]["expression"]
            # Raw HTML keeps MathJax inline delimiters intact.
            v = r"\(" + esc(raw) + r"\)"
        else:
            v = esc(t.get("plain_text", t.get("text", {}).get("content", "")))
            v = v.replace("\n", "<br>")
        a = t.get("annotations", {})
        for key, tag in (("code", "code"), ("bold", "strong"), ("italic", "em"),
                         ("strikethrough", "del"), ("underline", "u")):
            if a.get(key):
                v = f"<{tag}>{v}</{tag}>"
        link = safe_url(t.get("href") or (t.get("text", {}).get("link") or {}).get("url"))
        if link:
            v = f'<a href="{esc(link)}">{v}</a>'
        parts.append(v)
    return "".join(parts)

def file_url(value):
    if value.get("type") in ("file", "external"):
        return value.get(value["type"], {}).get("url", "")
    return value.get("url", "")

def download(url, max_bytes=20*1024*1024):
    if urlsplit(url).scheme != "https":
        raise RuntimeError("Only HTTPS Notion attachments are supported")
    try:
        with urlopen(Request(url, headers={"User-Agent": "NotionBlogSync/1.0"}), timeout=60) as resp:
            data = resp.read(max_bytes + 1)
            mime = resp.headers.get_content_type()
    except Exception:
        raise RuntimeError("Notion attachment download failed") from None
    if len(data) > max_bytes:
        raise RuntimeError("Notion attachment exceeds 20 MB")
    return data, mime

# Keep the iframe sandboxed while adapting to its natural content height.
POST_RESPONSIVE = """<style>
/* Distinguish all Notion heading levels from the body text. */
article .content :is(h2,h3,h4,h5,h6)[id^="notion-"] {
  font-weight: 700;
  line-height: 1.35;
  margin-top: 1.65em;
  margin-bottom: .65em;
}
article .content h2[id^="notion-"] { font-size: 1.65rem; }
article .content h3[id^="notion-"] { font-size: 1.45rem; }
article .content h4[id^="notion-"] { font-size: 1.3rem; }
article .content h5[id^="notion-"] { font-size: 1.2rem; }
article .content h6[id^="notion-"] { font-size: 1.1rem; }
@media (max-width: 849px) {
  #main-wrapper, #main-wrapper > .container,
  #main-wrapper main,
  #topbar-wrapper, article, article .content {
    min-width: 0;
    max-width: 100%;
  }
  #main-wrapper {
    overflow-x: clip;
  }
  #main-wrapper > .container > .row {
    min-width: 0;
  }
  #main-wrapper > .container {
    width: 100%;
  }
  article .content {
    overflow-wrap: anywhere;
  }
  article .content .table-wrapper {
    width: 100%;
    max-width: 100%;
    min-width: 0;
    overflow-x: auto;
  }
  article .content .table-wrapper table {
    width: 100% !important;
    max-width: 100%;
    min-width: 0;
    table-layout: fixed;
    margin-inline: 0;
  }
  article .content .table-wrapper th,
  article .content .table-wrapper td {
    white-space: normal !important;
    overflow-wrap: anywhere;
    word-break: normal;
    min-width: 0;
    padding: .45rem .4rem !important;
    font-size: .9rem;
    vertical-align: middle;
  }
  article .content .table-wrapper tr > :first-child:nth-last-child(2) {
    width: 65%;
  }
  /* Retain a local scroll fallback for unusually wide, multi-column tables. */
  article .content .table-wrapper table:has(tr:first-child > :nth-child(5)) {
    width: max-content !important;
    min-width: 100%;
    max-width: none;
    table-layout: auto;
  }
  article .content .table-wrapper table:has(tr:first-child > :nth-child(5)) :is(th,td) {
    min-width: 5rem;
    max-width: 12rem;
  }
  article .content img, article .content iframe, article .content figure {
    max-width: 100%;
  }
  article .content pre, article .content .highlight,
  article .content details, article .content blockquote {
    min-width: 0;
    max-width: 100%;
  }
  article .content mjx-container[display="true"] {
    max-width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    padding-block: .15em;
    box-sizing: border-box;
  }
}
</style>
<script>
(() => {
  const mobile = matchMedia("(max-width: 849px)");
  let queued = false;
  const applied = new WeakMap();
  function fitMath() {
    queued = false;
    for (const box of document.querySelectorAll('article .content mjx-container[display="true"], article .content td mjx-container, article .content th mjx-container')) {
      const math = box.querySelector(':scope > mjx-math');
      if (!math) continue;
      const previous = applied.get(math) || 1;
      if (!mobile.matches) {
        if (previous !== 1) { math.style.zoom = ""; applied.delete(math); }
        continue;
      }
      const cell = box.closest("td,th");
      const host = box.getAttribute("display") === "true" ? box : cell;
      if (!host) continue;
      const css = getComputedStyle(host);
      const available = host.clientWidth - (parseFloat(css.paddingLeft) || 0)
        - (parseFloat(css.paddingRight) || 0) - 3;
      const natural = math.getBoundingClientRect().width / previous;
      if (!(available > 0 && natural > 0)) continue;
      // Keep very long equations readable with a local scroll fallback.
      const next = Math.max(.62, Math.min(1, available / natural));
      if (Math.abs(next - previous) > .01) {
        math.style.zoom = next === 1 ? "" : String(next);
        applied.set(math, next);
      }
    }
  }
  function schedule() {
    if (!queued) { queued = true; requestAnimationFrame(fitMath); }
  }
  function init() {
    const content = document.querySelector("article .content");
    if (!content) return;
    new MutationObserver(schedule).observe(content, {childList: true, subtree: true});
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(schedule).observe(content);
    content.addEventListener("toggle", schedule, true);
    addEventListener("resize", schedule);
    if (document.fonts) document.fonts.ready.then(schedule);
    schedule();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, {once: true});
  else init();
})();
</script>"""

EMBED_RESIZER = """<style>
html{overflow:hidden!important}
body{min-height:0!important;height:auto!important;overflow:visible!important}
body > main > svg[viewBox]{max-height:none!important;height:auto!important;max-width:100%}
@media(max-width:560px){
  body > main{width:100%!important;max-width:100%;min-width:0;padding:12px!important}
  body > main > nav{grid-template-columns:repeat(auto-fit,minmax(84px,1fr))!important;min-width:0}
  body > main > nav > button{grid-column:auto!important;min-width:0;white-space:normal;overflow-wrap:anywhere;word-break:normal;padding:9px 4px!important}
}
</style>
<script>
(() => {
  const body = document.body;
  if (!body) return;
  let queued = false, last = -1;
  function measure() {
    queued = false;
    const rect = body.getBoundingClientRect();
    const style = getComputedStyle(body);
    const margin = parseFloat(style.marginBottom) || 0;
    const height = Math.ceil(Math.max(rect.bottom + scrollY + margin,
      rect.top + scrollY + body.scrollHeight + margin)) + 4;
    if (height > 4 && height !== last) {
      last = height;
      parent.postMessage({type: "notion-embed-height", height}, "*");
    }
  }
  function schedule() {
    if (!queued) { queued = true; requestAnimationFrame(measure); }
  }
  if (typeof ResizeObserver !== "undefined") {
    const observer = new ResizeObserver(schedule);
    observer.observe(body);
    for (const child of body.children) {
      if (!["SCRIPT", "STYLE", "LINK"].includes(child.tagName)) observer.observe(child);
    }
  }
  if (typeof MutationObserver !== "undefined") {
    new MutationObserver(schedule).observe(body, {
      subtree: true, childList: true, characterData: true, attributes: true
    });
  }
  addEventListener("resize", schedule);
  addEventListener("load", schedule);
  if (document.fonts) document.fonts.ready.then(schedule);
  schedule();
})();
</script>"""

PARENT_RESIZER = """<script>
(() => {
  addEventListener("message", event => {
    const data = event.data;
    if (event.origin !== "null" || !data || data.type !== "notion-embed-height") return;
    const height = data.height;
    if (!Number.isFinite(height) || height < 1 || height > 100000) return;
    for (const frame of document.querySelectorAll("iframe.notion-html-embed")) {
      if (frame.contentWindow === event.source) {
        const nextHeight = Math.ceil(height);
        if (Math.abs(frame.getBoundingClientRect().height - nextHeight) > 1) {
          frame.style.height = nextHeight + "px";
        }
        break;
      }
    }
  });
})();
</script>"""

def adaptive_embed(source):
    # Insert before the closing body when present, otherwise append to the document.
    match = re.search(r"</body\s*>", source, re.IGNORECASE)
    if match:
        return source[:match.start()] + EMBED_RESIZER + source[match.start():]
    return source + "\n" + EMBED_RESIZER

def media(block, page_id):
    kind = block["type"]
    v = block[kind]
    url = file_url(v)
    caption = inline(v.get("caption", []))
    suffix = Path(urlsplit(url).path).suffix.lower()
    if kind in ("embed", "file") and suffix in (".html", ".htm") and safe_url(url):
        data, _ = download(url)
        # srcdoc is isolated from the site origin; no allow-same-origin.
        embedded = data.decode("utf-8-sig", errors="replace")
        srcdoc = esc(adaptive_embed(embedded))
        return f'<iframe class="notion-html-embed" title="Interactive illustration" sandbox="allow-scripts" srcdoc="{srcdoc}" style="display:block;width:100%;height:480px;border:0" loading="lazy"></iframe>'
    if kind == "image" and v.get("type") == "file":
        data, mime = download(url)
        ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
               "image/webp": ".webp", "image/avif": ".avif", "image/svg+xml": ".svg"}.get(mime)
        if not ext:
            raise RuntimeError("Unsupported uploaded image format")
        folder = ASSETS / page_id
        folder.mkdir(parents=True, exist_ok=True)
        name = block["id"].replace("-", "") + ext
        (folder / name).write_bytes(data)
        url = "/" + (folder / name).as_posix()
    elif kind == "image":
        url = safe_url(url)
    elif v.get("type") == "file":
        # Do not publish temporary signed URLs or arbitrary executable attachments.
        WARNINGS.add(kind + " (uploaded attachment not supported)")
        return "<p>[첨부 파일: 자동 변환 미지원]</p>"
    else:
        url = safe_url(url)
    if not url:
        WARNINGS.add(kind)
        return "<p>[미지원 첨부]</p>"
    if kind == "image":
        return f'<figure><img src="{esc(url)}" alt="{esc(plain(v.get("caption", [])) or "Notion image")}" loading="lazy">{("<figcaption>"+caption+"</figcaption>") if caption else ""}</figure>'
    return f'<p><a href="{esc(url)}">{caption or esc(kind + " 열기")}</a></p>'

def render(blocks, page_id):
    out = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        kind = b["type"]
        v = b.get(kind, {})
        text = inline(v.get("rich_text", []))
        if kind in ("bulleted_list_item", "numbered_list_item"):
            tag = "ul" if kind == "bulleted_list_item" else "ol"
            attrs = ""
            if tag == "ol":
                # Notion provides the starting index on the first item of a list.
                start = v.get("list_start_index")
                if isinstance(start, int) and not isinstance(start, bool) and start != 1:
                    attrs = f' start="{start}"'
            items = []
            while i < len(blocks) and blocks[i]["type"] == kind:
                item = blocks[i]
                data = item[kind]
                # An explicit start on a consecutive item marks a new list.
                if items and tag == "ol" and data.get("list_start_index") is not None:
                    break
                content = inline(data.get("rich_text", []))
                nested = render(children(item["id"]), page_id) if item.get("has_children") else ""
                items.append(f"<li>{content}{nested}</li>")
                i += 1
            out.append(f"<{tag}{attrs}>" + "\n".join(items) + f"</{tag}>")
            continue
        nested = render(children(b["id"]), page_id) if b.get("has_children") and kind not in ("child_page", "child_database", "table") else ""
        if kind == "paragraph":
            out.append(f"<p>{text}</p>" + nested if text or nested else "")
        elif re.fullmatch(r"heading_[1-6]", kind):
            n = min(6, int(kind[-1]) + 1)
            heading_id = "notion-" + b["id"].replace("-", "")
            out.append(f'<h{n} id="{heading_id}">{text}</h{n}>' + nested)
        elif kind == "equation":
            out.append("\n$$\n" + v["expression"] + "\n$$\n")
        elif kind == "code":
            code = plain(v.get("rich_text", []))
            lang = re.sub(r"[^a-zA-Z0-9_+-]", "", v.get("language", "text").replace("plain text", "text"))
            fence = "\x60" * max(3, 1 + max((len(x) for x in re.findall(r"\x60+", code)), default=0))
            out.append(f"{fence}{lang}\n{code}\n{fence}")
        elif kind == "toggle":
            out.append(f'<details markdown="1"><summary>{text}</summary>\n\n{nested}\n\n</details>')
        elif kind in ("quote", "callout"):
            out.append(f'<blockquote>{text}{nested}</blockquote>')
        elif kind == "to_do":
            out.append(f'<p>{"☑" if v.get("checked") else "☐"} {text}</p>{nested}')
        elif kind == "divider":
            out.append("<hr>")
        elif kind in ("image", "embed", "bookmark", "link_preview", "file", "pdf", "video", "audio"):
            out.append(media(b, page_id))
        elif kind == "table":
            rows = []
            for j, row in enumerate(children(b["id"])):
                if row["type"] != "table_row":
                    raise RuntimeError("Unexpected table child")
                cells = []
                for k, cell in enumerate(row["table_row"]["cells"]):
                    tag = "th" if (j == 0 and v.get("has_column_header")) or (k == 0 and v.get("has_row_header")) else "td"
                    cells.append(f"<{tag}>{inline(cell)}</{tag}>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            out.append("<table>" + "\n".join(rows) + "</table>")
        elif kind in ("column_list", "column", "synced_block"):
            out.append(nested)
        elif kind in ("child_page", "child_database"):
            # Never fetch a separate unpublished page as part of its parent.
            WARNINGS.add(kind + " (not included in post)")
        else:
            WARNINGS.add(kind)
            out.append(f"<p>[자동 변환 미지원: {esc(kind)}]</p>" + nested)
        i += 1
    return "\n\n".join(out)

def published(folder, categories=()):
    for block in children(folder):
        if block["type"] != "child_page":
            continue
        name = block["child_page"]["title"].strip()
        ident = block["id"]
        if name.startswith(PREFIX):
            title = name[len(PREFIX):].strip()
            if not title:
                raise RuntimeError("Published post has no title")
            yield ident, title, categories
        elif not name.startswith("[초안]"):
            # Unmarked pages may be category folders; only explicitly marked descendants publish.
            yield from published(ident, categories + (name,))

def extract_tags(blocks):
    """Read an optional Tags: or 태그: line before the article's body."""
    for index, block in enumerate(blocks):
        if block["type"] != "paragraph" or block.get("has_children"):
            break
        line = plain(block["paragraph"].get("rich_text", [])).strip()
        if not line:
            continue
        match = re.fullmatch(r"(?:tags?|태그)\s*[:：]\s*(.*)", line, re.IGNORECASE)
        if not match:
            break
        tags, seen = [], set()
        for value in re.split(r"[,，]", match.group(1)):
            tag = value.strip().lstrip("#").strip()
            if tag and tag.casefold() not in seen:
                tags.append(tag)
                seen.add(tag.casefold())
        return tags, blocks[:index] + blocks[index + 1:]
    return [], blocks

POST_IDS = Path("tools/notion_post_ids.json")

def load_post_ids():
    if not POST_IDS.exists():
        raise RuntimeError("Notion post ID registry is missing")
    ids = json.loads(POST_IDS.read_text(encoding="utf-8"))
    if (not isinstance(ids, dict)
            or any(not re.fullmatch(r"[0-9a-f]{32}", k) or type(v) is not int or v < 1
                   for k, v in ids.items())
            or len(set(ids.values())) != len(ids)):
        raise RuntimeError("Invalid Notion post ID registry")
    return ids

def assign_post_ids(entries, ids):
    # Numbers remain reserved even when a post is unpublished or deleted.
    next_id = max(ids.values(), default=0) + 1
    for page_id, _, _, date in sorted(entries, key=lambda x: (x[3], x[0])):
        if page_id not in ids:
            ids[page_id] = next_id
            next_id += 1
    return ids

def create_legacy_redirect(page_id, number):
    old_dir = Path("posts") / f"notion-{page_id}"
    target = f"/posts/{number}/"
    redirect = old_dir / "index.html"
    if redirect.exists():
        raise RuntimeError("Legacy redirect conflicts with an existing page")
    old_dir.mkdir(parents=True, exist_ok=True)
    redirect.write_text(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url={target}">'
        f'<link rel="canonical" href="https://codingstarfish.github.io{target}">'
        '<meta name="robots" content="noindex"><title>게시글 이동</title></head>'
        f'<body><p><a href="{target}">새 게시글 주소로 이동</a></p></body></html>\n',
        encoding="utf-8",
    )

def main():
    if not TOKEN:
        raise SystemExit("NOTION_TOKEN is missing")
    OUT.mkdir(exist_ok=True)
    entries = []
    for ident, title, categories in published(ROOT):
        page_id = ident.replace("-", "")
        page = api("pages/" + ident)
        date = datetime.fromisoformat(page["created_time"].replace("Z", "+00:00")).astimezone(KST)
        entries.append((page_id, title, categories, date))
    ids = load_post_ids()
    previous_ids = ids.copy()
    assign_post_ids(entries, ids)
    count = 0
    for page_id, title, categories, date in entries:
        number = ids[page_id]
        tags, blocks = extract_tags(children(page_id))
        body = render(blocks, page_id)
        if 'class="notion-html-embed"' in body:
            body = PARENT_RESIZER + "\n\n" + body
        body = POST_RESPONSIVE + "\n\n" + body
        metadata = {
            "title": title, "date": date.isoformat(), "categories": list(categories),
            "tags": tags,
            "math": True, "render_with_liquid": False,
            "permalink": f"/posts/{number}/",
        }
        front = "\n".join(k + ": " + json.dumps(v, ensure_ascii=False) for k, v in metadata.items() if k != "date")
        front += "\ndate: " + date.isoformat()
        dest = OUT / f"{date:%Y-%m-%d}-notion-{page_id}.md"
        if dest.exists():
            raise RuntimeError("Generated filename conflicts with an existing post")
        dest.write_text("---\n" + front + "\n---\n\n" + body + "\n", encoding="utf-8")
        create_legacy_redirect(page_id, number)
        count += 1
    if ids != previous_ids:
        POST_IDS.write_text(json.dumps(ids, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Generated {count} published Notion post(s).")
    for warning in sorted(WARNINGS):
        print(f"::warning::Notion block conversion: {warning}")

if __name__ == "__main__":
    main()
