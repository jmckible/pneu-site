#!/usr/bin/env python3
"""Serve the site with an edit mode: press e, click some words, change them.

    dev/edit.py [--port 4317] [--root DIR]

Pages are served from disk with each block of prose numbered and edit.js
added. A save goes back as the block's number, a hash of the source it was
read from, and its new HTML; only that span of the file is rewritten. If the
file changed underneath, the hash no longer matches and nothing is written.
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
import threading
from functools import partial
from html import escape
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
BLOCKS = {"h1", "h2", "h3", "p", "li", "figcaption"}
INLINE = {"a", "abbr", "b", "code", "em", "i", "kbd", "span", "strong"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
WIDTH = 78

lock = threading.Lock()
undo = []  # (path, text before, text after)


class Blocks(HTMLParser):
    """The prose blocks inside <main>: ones holding only text and inline tags,
    outside anything aria-hidden (the drawn demos, which the scripts rewrite)."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text, self.found, self.stack = text, [], []
        self.lines = [0] + [m.end() for m in re.finditer("\n", text)]
        self.feed(text)
        self.close()
        self.found = sorted((b for b in self.found if b["ok"]), key=lambda b: b["open"])

    def here(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag not in INLINE:
            for el in self.stack:
                if el["block"]:
                    el["block"]["ok"] = False
        if tag in VOID:
            return
        attrs = dict(attrs)
        up = self.stack[-1] if self.stack else {"main": False, "hidden": False}
        el = {
            "tag": tag,
            "main": up["main"] or tag == "main",
            "hidden": up["hidden"] or attrs.get("aria-hidden") == "true",
            "block": None,
        }
        if tag in BLOCKS and el["main"] and not el["hidden"]:
            at = self.here()
            el["block"] = {
                "tag": tag, "open": at, "start": at + len(self.get_starttag_text()), "ok": True,
                # Whether Enter may split it and emptying it may remove it.
                "free": tag in {"h2", "h3", "li"} or (tag == "p" and not attrs.get("class")),
            }
        self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        if tag in VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not any(el["tag"] == tag for el in self.stack):
            return
        while True:
            el = self.stack.pop()
            if el["tag"] == tag:
                break
        if b := el["block"]:
            b["end"] = self.here()
            b["close"] = self.text.index(">", b["end"]) + 1
            self.found.append(b)


class Clean(HTMLParser):
    """The browser's HTML back to the site's: inline tags only, no strays."""

    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.out, self.open = [], []
        self.feed(html)
        self.close()
        while self.open:
            self.handle_endtag(self.open[-1][0])

    def handle_starttag(self, tag, attrs):
        if tag in VOID or tag not in INLINE:
            self.out.append(" ")
            return
        attrs = [(k, v or "") for k, v in attrs if k in {"class", "href", "title", "id"}]
        if any(k == "href" and re.match(r"\s*javascript:", v, re.I) for k, v in attrs):
            attrs = []
        keep = tag not in {"span", "a"} or bool(attrs)
        self.open.append((tag, keep))
        if keep:
            self.out.append(f"<{tag}" + "".join(f' {k}="{escape(v)}"' for k, v in attrs) + ">")

    def handle_endtag(self, tag):
        if tag not in INLINE:
            self.out.append(" ")
        elif any(t == tag for t, _ in self.open):
            while True:
                t, keep = self.open.pop()
                if keep:
                    self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        self.out.append(data.replace("<", "&lt;"))

    def handle_entityref(self, name):
        self.out.append(" " if name == "nbsp" else f"&{name};")

    def handle_charref(self, name):
        self.out.append(f"&#{name};")


def clean(html):
    text = "".join(Clean(html).out).replace("\u00a0", " ")
    while (less := re.sub(r"<(\w+)[^>]*>\s*</\1>", "", text)) != text:
        text = less
    return re.sub(r"\s+", " ", text).strip()


def wrap(open_tag, inner, close_tag):
    """Fill to WIDTH as the reading pages are, never breaking inside a tag."""
    words = re.findall(r"(?:<[^>]*>|[^\s<])+", open_tag + inner + close_tag)
    lines = [words[0]]
    for w in words[1:]:
        if len(lines[-1]) + 1 + len(w) > WIDTH:
            lines.append(w)
        else:
            lines[-1] += " " + w
    return "\n".join(lines)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def render(text, block, inner, open_tag=None):
    open_tag = open_tag or text[block["open"]:block["start"]]
    close_tag = f"</{re.match(r'<(\w+)', open_tag)[1]}>"
    if '<body class="reading">' in text and block["tag"] in {"p", "li"}:
        return wrap(open_tag, inner, close_tag)
    return open_tag + inner + close_tag


def edit(text, i, seen, parts):
    """The file with block i replaced by parts: none removes it, two split it."""
    blocks = Blocks(text).found
    if not 0 <= i < len(blocks):
        raise LookupError("That block is gone from the file")
    b = blocks[i]
    if digest(text[b["start"]:b["end"]]) != seen:
        raise LookupError("The file changed on disk")
    if len(parts) != 1 and not b["free"]:
        raise ValueError("This one can't be split or removed")
    line = text.rfind("\n", 0, b["open"]) + 1
    indent = text[line:b["open"]]
    if not parts:
        start, end = b["open"], b["close"]
        if not indent.strip() and text[end:end + 1] == "\n":
            start, end = line, end + 1
        return text[:start] + text[end:]
    out = [render(text, b, parts[0])]
    tag = "li" if b["tag"] == "li" else "p"
    out += [render(text, b, p, f"<{tag}>") for p in parts[1:]]
    joint = "\n" + (indent if not indent.strip() else "")
    return text[:b["open"]] + joint.join(out) + text[b["close"]:]


def write(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".edit-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def served(text):
    """The page as the browser gets it: blocks numbered, edit.js added."""
    for i, b in reversed(list(enumerate(Blocks(text).found))):
        at = b["open"] + 1 + len(b["tag"])
        mark = f' data-e="{i}" data-h="{digest(text[b["start"]:b["end"]])}"' + (" data-free" if b["free"] else "")
        text = text[:at] + mark + text[at:]
    return text.replace("</body>", '<script src="/__edit.js"></script>\n</body>')


class Handler(SimpleHTTPRequestHandler):
    def page(self, url):
        """The .html file a URL path names, or None."""
        root = Path(self.directory).resolve()
        path = (root / unquote(urlsplit(url).path).lstrip("/")).resolve()
        if path.is_dir() and urlsplit(url).path.endswith("/"):
            path /= "index.html"
        ok = path.is_relative_to(root) and path.suffix == ".html" and path.is_file()
        return path if ok else None

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def reply(self, body, kind="application/json", code=200):
        body = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path == "/__edit.js":
            self.reply(read(HERE / "edit.js"), "text/javascript")
        elif path := self.page(self.path):
            self.reply(served(read(path)), "text/html")
        else:
            super().do_GET()

    def do_POST(self):
        # This writes files, so only this server's own pages may ask: another
        # site can't send the Origin, and a rebound name can't send the Host.
        port = self.server.server_port
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        host = self.headers.get("Host")
        if host not in hosts or self.headers.get("Origin") != f"http://{host}":
            return self.reply({"error": "Not from this page"}, code=403)
        try:
            ask = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            with lock:
                done = self.undo() if self.path == "/__undo" else self.save(ask)
            self.reply(done)
        except LookupError as e:
            self.reply({"error": str(e)}, code=409)
        except (ValueError, KeyError, TypeError) as e:
            self.reply({"error": str(e)}, code=400)

    def save(self, ask):
        path = self.page(ask["page"])
        if not path:
            raise ValueError("No such page")
        before, i = read(path), ask["block"]
        parts = [clean(p) for p in ask["parts"]]
        after = edit(before, i, ask["hash"], parts)
        name = str(path.relative_to(Path(self.directory).resolve()))
        if after != before:
            write(path, after)
            undo.append((path, before, after))
        if len(parts) != 1:
            return {"file": name}
        b = Blocks(after).found[i]
        inner = after[b["start"]:b["end"]]
        return {"file": name, "html": inner, "hash": digest(inner)}

    def undo(self):
        if not undo:
            raise LookupError("Nothing to undo")
        path, before, after = undo[-1]
        if read(path) != after:
            raise LookupError(f"{path.name} changed since that edit, so it can't be undone here")
        write(path, before)
        undo.pop()
        root = Path(self.directory).resolve()
        return {"file": str(path.relative_to(root))}

    def log_message(self, fmt, *args):
        if self.command == "POST":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=4317)
    ap.add_argument("--root", default=str(HERE.parent))
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=args.root))
    print(f"http://localhost:{args.port}/  (e to edit)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
