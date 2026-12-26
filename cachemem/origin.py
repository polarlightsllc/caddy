import http.server, os, random, socketserver
B = os.urandom(12 << 20)
T = (b"function a(b,c){return b+c};" * 260000)
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        n = int(self.path.split("/")[2]); js = self.path.split("?")[0].endswith(".js")
        o = random.randrange(1000)
        body = (T[:n // 2] + B[o:o + n - n // 2]) if js else B[o:o + n]
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript" if js else "image/png")
        cc = {"nostore": "no-store, max-age=31536000", "private": "private, max-age=31536000", "sshort": "public, max-age=31536000, s-maxage=30", "short": "public, max-age=45"}.get(self.path.split("/")[1], os.environ.get("CC", ""))
        if cc: self.send_header("Cache-Control", cc)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; request_queue_size = 256
S(("127.0.0.1", 9000), H).serve_forever()
