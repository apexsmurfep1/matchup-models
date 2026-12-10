"""Inline ESPN CDN images as small data: URIs so pages work where remote images are blocked
(e.g. a claude.ai artifact). Usage: python inline_images.py SITE_DIR"""
import base64, hashlib, os, re, sys, urllib.parse, urllib.request
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "img")
PAT = re.compile(r"https://a\.espncdn\.com/[^\"'\s)\\]+?\.(?:png|jpg|svg)")

def fetch(url, px=96):
    os.makedirs(CACHE, exist_ok=True)
    path = urllib.parse.urlparse(url).path
    key = os.path.join(CACHE, hashlib.md5(f"{path}{px}".encode()).hexdigest())
    if not os.path.exists(key):
        comb = f"https://a.espncdn.com/combiner/i?img={urllib.parse.quote(path)}&w={px}&h={px}&scale=crop&cquality=80"
        try:
            data = urllib.request.urlopen(comb, timeout=20).read()
        except Exception:
            data = urllib.request.urlopen(url, timeout=20).read()
        open(key, "wb").write(data)
    data = open(key, "rb").read()
    mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg" if data[:2] == b"\xff\xd8" else "image/svg+xml"
    return f"data:{mime};base64," + base64.b64encode(data).decode()

def inline_file(fp):
    s = open(fp, encoding="utf-8").read()
    urls = sorted(set(PAT.findall(s)))
    if not urls:
        return 0
    for u in urls:
        try:
            s = s.replace(u, fetch(u))
        except Exception as e:
            print("  skip", u, e)
    open(fp, "w", encoding="utf-8").write(s)
    return len(urls)

if __name__ == "__main__":
    root = sys.argv[1]
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith((".html", ".js")):
                n = inline_file(os.path.join(dp, f))
                if n: print(f"{os.path.join(dp, f)}: {n} images inlined")
