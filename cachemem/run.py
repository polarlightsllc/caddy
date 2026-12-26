import json, os, random, subprocess, sys, threading, time, urllib.request
MODE, IMAGE = sys.argv[1], sys.argv[2]
CONF = {"default": "", "small": """configuration {
          MemTableSize 16777216
          BlockCacheSize 33554432
          NumMemtables 2
        }""", "limit": "", "limit2": "", "kill": ""}.get(MODE, "")
import re
M = re.search(r"mem(\d+)", MODE)
if M: CONF = "configuration {\n          MemTableSize %d\n        }" % (int(M.group(1)) << 20)
CUT = int(re.search(r"cut(\d+)", MODE).group(1)) if "cut" in MODE else 1
TOP, SHARE = (2000000, .007) if "real" in MODE else (CUT * 1000000, .02) if CUT > 1 else (1600000, .02 if "big" in MODE else 0)
LIFE = (re.search(r"life(\d+)", MODE) or [0, "60"])[1]
FIX = MODE.startswith("fix"); SHORT = "short" in MODE; BIG = "big" in MODE
GLOBAL = "cache {\n    disable_surrogate_key\n    max_cacheable_body_bytes %d\n  }" % (CUT * 1000000) if FIX else ""
open("/tmp/Caddyfile", "w").write("""{
  admin 127.0.0.1:2019
  order encode before cache
  %s
  auto_https off
}
http://:8080 {
  encode zstd gzip {
    minimum_length 1024
    match {
      header Content-Type application/javascript*
    }
  }
  route {
    header -Souin-Cache-Control
    @s path *.js *.png
    cache @s {
      badger {
        path /var/cache/caddy
        %s
      }
      stale %s
      ttl %s
    }
    reverse_proxy 127.0.0.1:9000 {
      handle_response {
	map "{rp.header.Souin-Cache-Control}|{rp.header.Surrogate-Control}|{rp.header.Cdn-Cache-Control}|{rp.header.Cache-Control}" {origin_cache_control} {
		~^\\|*([^|]+) "${1}"
		default ""
	}
	# The value goes on as ${1}: map does not resolve a placeholder in an output.
	map {origin_cache_control} {edge_cache_control} {
		~(?i)^(.*(?:no-store|private|no-cache=).*)$ "${1}"
		~(?i)^(.*s-maxage="?(?:\\d{1,4}|[1-3]\\d{4}|4[0-3]\\d{3})\\b.*)$ "${1}"
		~(?i)^(?:.*no-cache.*s-maxage="?\\d{5,}.*|.*s-maxage="?\\d{5,}.*no-cache.*)$ "no-cache, max-age=%s"
		~(?i)^.*s-maxage="?\\d{5,}.*$ "max-age=%s"
		# Of two max-age the last one counts, so any short one leaves all as it is.
		~(?i)^(.*max-age="?(?:\\d{1,4}|[1-3]\\d{4}|4[0-3]\\d{3})\\b.*)$ "${1}"
		~(?i)^(?:.*no-cache.*max-age="?\\d{5,}.*|.*max-age="?\\d{5,}.*no-cache.*)$ "no-cache, max-age=%s"
		~(?i)^.*max-age="?\\d{5,}.*$ "max-age=%s"
		~^(.+)$ "${1}"
		default ""
	}
	header {
		Souin-Cache-Control {edge_cache_control}
		defer
	}
        copy_response
      }
    }
  }
}
""" % (GLOBAL, CONF, "5s", "60s", LIFE, LIFE, LIFE, LIFE))
os.makedirs("/tmp/cache", exist_ok=True)
os.environ["CC"] = "public, max-age=31536000, immutable"
subprocess.Popen([sys.executable, "cachemem/origin.py"])
G = {"default": None, "small": None, "limit2": "2g"}.get(MODE, "3g")
lim = ["--memory", G, "--memory-swap", G, "--restart", "always", "--cpus", "2"] if G else []
subprocess.check_call(["docker", "run", "-d", "--name", "cad", "--network", "host", *lim, "-v", "/tmp/Caddyfile:/etc/caddy/Caddyfile", "-v", "/tmp/cache:/var/cache/caddy", IMAGE])
time.sleep(4)
sizes = json.load(open("cachemem/sizes.json")); st = {"bytes": 0, "n": 0, "err": 0}; stop = False; lock = threading.Lock()
def load(k):
    r = random.Random(k)
    while not stop:
        n = r.randrange(1000000, TOP) if r.random() < SHARE else r.choice(sizes); e = r.choice(["js", "png"]); u = "http://127.0.0.1:8080/a/%d/%d.%s" % (n, r.randrange(10**9), e)
        try:
            q = urllib.request.Request(u, headers={"Host": "h%d.example.com" % r.randrange(20), "Accept-Encoding": r.choice(["gzip", "zstd", "identity"])})
            with urllib.request.urlopen(q, timeout=30) as f: b = len(f.read())
            with lock: st["bytes"] += n; st["n"] += 1
        except Exception:
            with lock: st["err"] += 1
            time.sleep(.2)
for k in range(8): threading.Thread(target=load, args=(k,), daemon=True).start()
def rss():
    p = subprocess.run(["docker", "inspect", "-f", "{{.State.Pid}} {{.RestartCount}}", "cad"], capture_output=True, text=True).stdout.split()
    try:
        s = open("/proc/%s/status" % p[0]).read()
        g = lambda x: int(s.split(x + ":")[1].split()[0]) // 1024
        return g("VmRSS"), g("RssAnon"), p[1]
    except Exception: return 0, 0, p[1] if len(p) > 1 else "?"
t0 = time.time(); peak = 0; dpeak = 0; lastp = 0; dumped = 0; kills = 0
while time.time() - t0 < 900:
    r, a, rc = rss(); peak = max(peak, a)
    if time.time() - lastp > 5 or a > 2500:
        lastp = time.time()
        d = os.popen("sudo sh -c 'ls /tmp/cache | grep -c sst; du -sm /tmp/cache | cut -f1; ls /tmp/cache | grep -c mem$'").read().split()
        dpeak = max(dpeak, int(d[1]))
        print("%4ds rss=%d anon=%d peak=%d restarts=%s req=%d MB=%d err=%d sst/diskMB/mem=%s" % (time.time() - t0, r, a, peak, rc, st["n"], st["bytes"] >> 20, st["err"], "/".join(d)), flush=True)
    if MODE == "kill" and (st["bytes"] >> 20) // 230 > kills:
        kills += 1
        print("KILL -9 at MB", st["bytes"] >> 20, flush=True)
        os.system("sudo kill -9 $(docker inspect -f '{{.State.Pid}}' cad)")
    if a > (2500, 6000, 99999999)[dumped]:
        for p in ("heap", "goroutine?debug=1"):
            try: open("/tmp/prof-%d-%s" % (dumped, p.split("?")[0]), "wb").write(urllib.request.urlopen("http://127.0.0.1:2019/debug/pprof/" + p, timeout=20).read())
            except Exception as e: print("prof", e)
        dumped += 1
    if a > 11000: print("RUNAWAY"); break
    if (st["bytes"] >> 20) > (5000 if SHORT or "year" in MODE else 2200): break
    time.sleep(.3)
stop = True
time.sleep(1)
def one(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"Host": "check.example.com"}), timeout=30) as f: f.read(); return f.headers.get("Cache-Status"), f.headers.get("Cache-Control"), "LEAK" if f.headers.get("Souin-Cache-Control") is not None else ""
for i in range(3): print("CHECK", one("http://127.0.0.1:8080/a/5000/check.js")); time.sleep(1)
for k in ("nostore", "private", "sshort", "short"):
    for i in range(2): print("CHECK", k, one("http://127.0.0.1:8080/%s/5000/c.js" % k)); time.sleep(1)
for i in range(2): print("CHECK big", one("http://127.0.0.1:8080/a/1500000/c.png")); time.sleep(1)
if SHORT:
    time.sleep(70); print("CHECK expired", one("http://127.0.0.1:8080/a/5000/check.js"))
print("VLOG MB", os.popen("sudo sh -c 'du -cm /tmp/cache/*.vlog | tail -1'").read().strip()); print("DISK", subprocess.run("sudo sh -c 'ls -laS /tmp/cache | head -12; du -sm /tmp/cache'", shell=True, capture_output=True, text=True).stdout)
print("END peak anon MB", peak, "peak disk MB", dpeak, st)
print(subprocess.run("docker logs cad 2>&1 | grep -vE 'storage|auto_https' | tail -25 | cut -c1-300", shell=True, capture_output=True, text=True).stdout)
subprocess.run("docker kill cad", shell=True)
