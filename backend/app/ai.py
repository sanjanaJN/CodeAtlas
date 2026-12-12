"""One AI interface so the model can be swapped. AI_PROVIDER=ollama (default, free, local) or anthropic."""
import json, os, re, urllib.request

def provider(): return os.getenv("AI_PROVIDER", "anthropic" if os.getenv("ANTHROPIC_API_KEY") and not os.getenv("OLLAMA_URL") else "ollama")

HOSTED = {"gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GEMINI_API_KEY", "gemini-3.8-flash"),
          "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", "openai/gpt-oss-20b")}

def complete(system, prompt):
    if provider() in HOSTED:
        url, key, model = HOSTED[provider()]
        body = json.dumps({"model": os.getenv("MODEL", model), "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json", "Authorization": f"Bearer {os.getenv(key, '')}", "User-Agent": "CodeAtlas"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r: return json.load(r)["choices"][0]["message"]["content"]
        except OSError as e: raise RuntimeError(f"{provider()} request failed ({e}). Check {key} and the free-tier limit") from e
    if provider() == "anthropic":
        import anthropic
        r = anthropic.Anthropic().messages.create(model=os.getenv("MODEL", "claude-sonnet-5-5"), max_tokens=8000,
                                                  system=system, messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in r.content if b.type == "text")
    body = json.dumps({"model": os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b"), "system": system, "prompt": prompt,
                       "stream": False, "options": {"temperature": 0.1}}).encode()
    req = urllib.request.Request(os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/generate", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r: return json.load(r)["response"]
    except OSError as e:
        raise RuntimeError(f"AI model not reachable ({e}). Run: ollama pull qwen2.5-coder:7b && ollama serve") from e

def code_block(text):
    blocks = re.findall(r"```[\w+-]*\n(.*?)```", text, re.S)
    return max(blocks, key=len) if blocks else text
