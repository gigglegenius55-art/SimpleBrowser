"""Unit and local-server integration tests for litecrawl.py."""
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import litecrawl as lc

results = []


def check(name, ok, extra=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))


# 1. HTML parser
sample = (
    "<html><head><title>Hello  World</title><meta name='description' content='Desc here'>"
    "<style>.x{color:red}</style><script>var secret=1;</script></head>"
    "<body><h1>Main</h1><p>Visible text</p>"
    "<a href='/next'>Next</a><a href='https://other.example/p'>Ext</a>"
    "<a href='#frag'>Skip</a><a href='javascript:void(0)'>JS</a></body></html>"
)
parsed = lc.parse_html(sample, base_url="http://example.com/start")
check("parse_html extracts normalized title and meta description",
      parsed["title"] == "Hello World" and parsed["description"] == "Desc here", str(parsed))
check("parse_html skips script/style text",
      "Visible text" in parsed["text"] and "secret" not in parsed["text"] and "color:red" not in parsed["text"])
check("parse_html resolves relative links and skips fragments/javascript",
      parsed["links"] == ["http://example.com/next", "https://other.example/p"], str(parsed["links"]))

# 2. Local HTTP server crawl + redirect
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/p0")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        idx = self.path[2:] if self.path.startswith("/p") else "0"
        try:
            n = int(idx)
        except ValueError:
            n = 0
        body = (
            f"<html><head><title>P{n}</title></head><body>"
            f"<a href='/p{(n + 1) % 5}'>n</a><a href='https://outside.invalid/x'>ext</a></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        return

srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    r = lc.fetch(f"http://127.0.0.1:{port}/redir")
    check("fetch follows 302 redirect and returns 200", r["status"] == 200 and r["url"].endswith("/p0"), str(r["url"]))

    c = lc.crawl(f"http://127.0.0.1:{port}/p0", max_pages=10, workers=4, same_origin=True)
    check("crawl visits all 5 unique same-origin pages with zero errors",
          c["pages_crawled"] == 5 and c["errors"] == 0, str((c["pages_crawled"], c["errors"])))

    b = lc.run_local_bench(page_count=933, workers=16)
    check("933-page local benchmark completes with zero errors and tiny RAM (< 20 MB)",
          b["pages_crawled"] == 933 and b["errors"] == 0 and b["peak_traced_ram_mb"] < 20.0,
          f"{b['wall_seconds']}s wall, {b['cpu_seconds']}s cpu, {b['peak_traced_ram_mb']} MB peak")
finally:
    srv.shutdown()
    srv.server_close()

print()
print(f"{sum(results)}/{len(results)} passed")
print("LITECRAWL PASSED" if all(results) else "LITECRAWL FAILED")
sys.exit(0 if all(results) else 1)
