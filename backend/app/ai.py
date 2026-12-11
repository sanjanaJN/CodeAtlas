"""One AI interface so the model can be swapped. AI_PROVIDER=ollama (default, free, local) or anthropic."""
import json, os, re, urllib.request

def provider(): return os.getenv("AI_PROVIDER", "anthropic" if os.getenv("ANTHROPIC_API_KEY") and not os.getenv("OLLAMA_URL") else "ollama")

def complete(system, prompt):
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
