import httpx, base64
r = httpx.get("https://emilioalfie14-dot.github.io/pokeradar-mx/", timeout=30, follow_redirects=True)
print("STATUS", r.status_code, len(r.text))
b = base64.b64encode(r.content).decode()
for i in range(0, len(b), 3000): print("B64", b[i:i+3000])
