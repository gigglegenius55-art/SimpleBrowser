"""Lightweight headless HTML fetcher & crawler for Simple Browser (pure Python stdlib, zero Chromium).

Use this for fast, tiny-RAM fetching and crawling of static / light HTML pages without launching
Chromium / QtWebEngine. For JavaScript-rendered web apps, media, screenshots, or calls, use the
full Simple Browser GUI (browser.py).

CLI:
  python litecrawl.py text  <url>
  python litecrawl.py links <url>
  python litecrawl.py html  <url>
  python litecrawl.py crawl <url> [--max-pages 933] [--workers 16]
  python litecrawl.py bench [--pages 933] [--workers 16]
"""
import argparse
import collections
import concurrent.futures
import http.client
import json
import os
import queue
import ssl
import sys
import threading
import time
import tracemalloc
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin, urlsplit, urlunsplit

DEFAULT_TIMEOUT = 10.0
DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MB cap per page to bound RAM
USER_AGENT = "SimpleBrowser-LiteCrawl/1.1"
_SKIP_TAGS = frozenset(("script", "style", "noscript", "svg", "template"))


class _LightHTMLParser(HTMLParser):
    """Single-pass streaming extractor for title, visible text, links, and meta description."""

    __slots__ = (
        "base_url", "extract_text", "extract_links",
        "_in_title", "_skip_depth",
        "title_parts", "text_parts", "links", "description",
    )

    def __init__(self, base_url="", extract_text=True, extract_links=True):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.extract_text = extract_text
        self.extract_links = extract_links
        self._in_title = False
        self._skip_depth = 0
        self.title_parts = []
        self.text_parts = []
        self.links = []
        self.description = ""

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if t == "title":
            self._in_title = True
            return
        if self.extract_links and t == "a":
            for k, v in attrs:
                if k == "href" and v:
                    href = v.strip()
                    if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                        self.links.append(urljoin(self.base_url, href) if self.base_url else href)
                    break
        elif t == "meta" and not self.description:
            name = ""
            content = ""
            for k, v in attrs:
                kl = k.lower()
                if kl == "name" and v:
                    name = v.lower()
                elif kl == "content" and v:
                    content = v.strip()
            if name == "description" and content:
                self.description = content

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False

    def handle_data(self, data):
        if not data:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif self.extract_text and self._skip_depth == 0:
            s = data.strip()
            if s:
                self.text_parts.append(s)


def parse_html(html_text, base_url="", extract_text=True, extract_links=True):
    """Parse HTML into a compact dict without building a DOM tree."""
    p = _LightHTMLParser(base_url=base_url, extract_text=extract_text, extract_links=extract_links)
    p.feed(html_text)
    p.close()
    return {
        "title": " ".join("".join(p.title_parts).split()),
        "description": p.description,
        "text": " ".join(p.text_parts) if extract_text else "",
        "links": p.links if extract_links else [],
    }


def _normalize_url(url):
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    netloc = parts.netloc.lower()
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


class KeepAlivePool:
    """Thread-safe HTTP/HTTPS keep-alive connection pool for low latency & zero reconnect storms."""

    def __init__(self, timeout=DEFAULT_TIMEOUT, max_idle_per_host=32):
        self.timeout = timeout
        self.max_idle_per_host = max_idle_per_host
        self._lock = threading.Lock()
        self._pools = collections.defaultdict(collections.deque)
        self._ssl_ctx = ssl.create_default_context()

    def _new_conn(self, scheme, host, port):
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=self.timeout, context=self._ssl_ctx)
        return http.client.HTTPConnection(host, port, timeout=self.timeout)

    def acquire(self, scheme, host, port):
        key = (scheme, host, port)
        with self._lock:
            dq = self._pools.get(key)
            if dq:
                return dq.popleft()
        return self._new_conn(scheme, host, port)

    def release(self, scheme, host, port, conn):
        key = (scheme, host, port)
        with self._lock:
            dq = self._pools[key]
            if len(dq) < self.max_idle_per_host:
                dq.append(conn)
                return
        try:
            conn.close()
        except OSError:
            pass

    def close_all(self):
        with self._lock:
            for dq in self._pools.values():
                while dq:
                    try:
                        dq.popleft().close()
                    except OSError:
                        pass
            self._pools.clear()


def fetch(url, pool=None, max_bytes=DEFAULT_MAX_BYTES, timeout=DEFAULT_TIMEOUT, max_redirects=5):
    """Fetch a single URL using keep-alive pooling. Returns dict(url, status, content_type, body)."""
    cur = _normalize_url(url)
    if not cur:
        raise ValueError(f"Unsupported URL: {url}")
    owns_pool = pool is None
    if owns_pool:
        pool = KeepAlivePool(timeout=timeout)
    try:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
            "Connection": "keep-alive",
        }
        for _ in range(max_redirects + 1):
            parts = urlsplit(cur)
            scheme = parts.scheme
            host = parts.hostname or ""
            port = parts.port or (443 if scheme == "https" else 80)
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query

            # One retry on stale keep-alive socket
            raw = b""
            status = 0
            ctype = ""
            location = ""
            for attempt in range(2):
                conn = pool.acquire(scheme, host, port)
                try:
                    conn.request("GET", target, headers=headers)
                    resp = conn.getresponse()
                    status = resp.status
                    ctype = resp.getheader("Content-Type", "")
                    location = resp.getheader("Location", "")
                    raw = resp.read(max_bytes)
                    # Drain small leftover if server sent slightly more, else drop socket
                    if resp.length and resp.length > 0:
                        conn.close()
                    else:
                        pool.release(scheme, host, port, conn)
                    break
                except (http.client.HTTPException, OSError):
                    try:
                        conn.close()
                    except OSError:
                        pass
                    if attempt == 1:
                        raise

            if status in (301, 302, 303, 307, 308) and location:
                cur = _normalize_url(urljoin(cur, location))
                if not cur:
                    break
                continue

            return {
                "url": cur,
                "status": status,
                "content_type": ctype,
                "body": raw.decode("utf-8", errors="replace"),
                "bytes": len(raw),
            }
        raise RuntimeError(f"Too many redirects for {url}")
    finally:
        if owns_pool:
            pool.close_all()


def crawl(start_url, max_pages=100, workers=16, same_origin=True, extract_text=False, timeout=DEFAULT_TIMEOUT):
    """Breadth-first concurrent light-page crawler with bounded RAM and persistent keep-alive pool."""
    start = _normalize_url(start_url)
    if not start:
        raise ValueError(f"Unsupported start URL: {start_url}")
    start_origin = urlsplit(start).netloc.lower()
    pool = KeepAlivePool(timeout=timeout, max_idle_per_host=max(8, workers * 2))

    visited = {start}
    v_lock = threading.Lock()
    frontier = queue.Queue()
    frontier.put(start)
    pages = []
    errors = 0
    total_bytes = 0
    r_lock = threading.Lock()

    t0 = time.perf_counter()
    c0 = time.process_time()

    def worker(url):
        nonlocal errors, total_bytes
        try:
            res = fetch(url, pool=pool, timeout=timeout)
            parsed = parse_html(res["body"], base_url=res["url"], extract_text=extract_text, extract_links=True)
            new_links = []
            for link in parsed["links"]:
                norm = _normalize_url(link)
                if not norm:
                    continue
                if same_origin and urlsplit(norm).netloc.lower() != start_origin:
                    continue
                new_links.append(norm)
            with v_lock:
                for nl in new_links:
                    if len(visited) >= max_pages:
                        break
                    if nl not in visited:
                        visited.add(nl)
                        frontier.put(nl)
            with r_lock:
                total_bytes += res["bytes"]
                pages.append({"url": res["url"], "status": res["status"], "title": parsed["title"]})
        except Exception:
            with r_lock:
                errors += 1

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            in_flight = set()
            while len(pages) + errors < max_pages:
                while not frontier.empty() and len(in_flight) < workers * 2:
                    u = frontier.get_nowait()
                    in_flight.add(ex.submit(worker, u))
                if not in_flight:
                    break
                done, in_flight = concurrent.futures.wait(
                    in_flight, return_when=concurrent.futures.FIRST_COMPLETED
                )
            if in_flight:
                concurrent.futures.wait(in_flight)
    finally:
        pool.close_all()

    wall_s = time.perf_counter() - t0
    cpu_s = time.process_time() - c0
    return {
        "start_url": start,
        "pages_crawled": len(pages),
        "errors": errors,
        "total_bytes": total_bytes,
        "wall_seconds": round(wall_s, 4),
        "cpu_seconds": round(cpu_s, 4),
        "pages_per_sec": round(len(pages) / wall_s, 1) if wall_s > 0 else 0.0,
        "pages": pages,
    }


def run_local_bench(page_count=933, workers=16):
    """Benchmark litecrawl against a real local multi-threaded HTTP server (reproducible, zero mocks)."""
    # Pre-generate simple linked HTML pages (chain + fan-out like a documentation site)
    pages_html = []
    for i in range(page_count):
        nxt1 = (i + 1) % page_count
        nxt2 = (i * 2 + 1) % page_count
        nxt3 = (i * 2 + 2) % page_count
        body = (
            f"<!doctype html><html><head><title>Page {i}</title>"
            f"<meta name='description' content='Light page {i}'></head>"
            f"<body><h1>Light Page {i}</h1><p>Fast zero-Chromium crawl benchmark page number {i}.</p>"
            f"<a href='/page/{nxt1}'>Next</a> "
            f"<a href='/page/{nxt2}'>Branch A</a> "
            f"<a href='/page/{nxt3}'>Branch B</a>"
            f"</body></html>"
        ).encode("utf-8")
        pages_html.append(body)

    class BenchHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            idx = 0
            if self.path.startswith("/page/"):
                try:
                    idx = int(self.path[6:]) % page_count
                except ValueError:
                    idx = 0
            payload = pages_html[idx]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), BenchHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        tracemalloc.start()
        res = crawl(f"http://127.0.0.1:{port}/page/0", max_pages=page_count, workers=workers, same_origin=True)
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        res.pop("pages", None)
        res["peak_traced_ram_mb"] = round(peak / (1024 * 1024), 2)
        res["workers"] = workers
        res["note"] = "Local loopback HTTP/1.1 static HTML benchmark (no JS execution, no rendering)."
        return res
    finally:
        server.shutdown()
        server.server_close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Simple Browser lightweight headless HTML fetcher & crawler")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("html", "text", "links"):
        p = sub.add_parser(name)
        p.add_argument("url")

    pc = sub.add_parser("crawl")
    pc.add_argument("url")
    pc.add_argument("--max-pages", type=int, default=100)
    pc.add_argument("--workers", type=int, default=16)
    pc.add_argument("--allow-external", action="store_true")

    pb = sub.add_parser("bench")
    pb.add_argument("--pages", type=int, default=933)
    pb.add_argument("--workers", type=int, default=16)

    args = ap.parse_args(argv)
    if args.cmd == "html":
        print(fetch(args.url)["body"])
    elif args.cmd == "text":
        r = fetch(args.url)
        print(parse_html(r["body"], base_url=r["url"], extract_text=True, extract_links=False)["text"])
    elif args.cmd == "links":
        r = fetch(args.url)
        for link in parse_html(r["body"], base_url=r["url"], extract_text=False, extract_links=True)["links"]:
            print(link)
    elif args.cmd == "crawl":
        res = crawl(
            args.url,
            max_pages=args.max_pages,
            workers=args.workers,
            same_origin=not args.allow_external,
        )
        res.pop("pages", None)
        print(json.dumps(res, indent=2))
    elif args.cmd == "bench":
        print(json.dumps(run_local_bench(page_count=args.pages, workers=args.workers), indent=2))


if __name__ == "__main__":
    main()
