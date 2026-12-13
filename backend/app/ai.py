"""One AI interface so the model can be swapped. AI_PROVIDER=ollama (default, free, local) or anthropic."""
import json, os, re, urllib.error, urllib.request

CONFIG = {}  # filled in from the app's AI box (kept in memory only); environment variables are the fallback

def provider():
    if CONFIG.get("provider"): return CONFIG["provider"]
    return os.getenv("AI_PROVIDER", "anthropic" if os.getenv("ANTHROPIC_API_KEY") and not os.getenv("OLLAMA_URL") else "ollama")

def status():
    """Is an AI model ready? Used by the Convert/Fix screens to say what is missing instead of failing later."""
    p = provider()
    if p in HOSTED or p == "anthropic":
        var = HOSTED[p][1] if p in HOSTED else "ANTHROPIC_API_KEY"
        ready = bool(CONFIG.get("key") or os.getenv(var))
        return {"ready": ready, "provider": p, "message": "" if ready else f"Paste your {p} API key below."}
    try:
        urllib.request.urlopen(os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/tags", timeout=2).close()
        return {"ready": True, "provider": p, "message": ""}
    except OSError:
        return {"ready": False, "provider": p, "message": "No AI is set up. Pick Google Gemini or Groq (free keys) and paste the key below, or install Ollama (ollama.com) and run: ollama pull qwen2.5-coder:7b"}

HOSTED = {"gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GEMINI_API_KEY", "gemini-3.8-flash"),
          "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", "openai/gpt-oss-20b")}

def complete(system, prompt):
    if provider() in HOSTED:
        url, key, model = HOSTED[provider()]
        payload = {"model": os.getenv("MODEL", model), "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        if provider() == "groq":  # reasoning models spend output tokens on thinking: keep it short and allow a long answer
            payload.update(max_completion_tokens=int(os.getenv("MAX_OUTPUT_TOKENS", "30000")), reasoning_effort="low")
        body = json.dumps(payload).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json", "Authorization": f"Bearer {CONFIG.get('key') or os.getenv(key, '')}", "User-Agent": "CodeAtlas"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r: choice = json.load(r)["choices"][0]
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:400]
            raise RuntimeError(f"{provider()} said HTTP {e.code}: {detail or e.reason}. (401/403 = bad key, 404 = model not available to your key, 413/429 = file too big for the free tier or limit reached)") from e
        except OSError as e: raise RuntimeError(f"{provider()} request failed ({e}). Check your connection and key") from e
        if choice.get("finish_reason") == "length": raise RuntimeError("The model ran out of output space before finishing. Try a smaller file or a model with a larger output limit")
        return choice["message"].get("content") or ""
    if provider() == "anthropic":
        import anthropic
        r = anthropic.Anthropic(api_key=CONFIG.get("key") or None).messages.create(model=os.getenv("MODEL", "claude-sonnet-5-5"), max_tokens=16000,
                                                  system=system, messages=[{"role": "user", "content": prompt}])
        if r.stop_reason == "max_tokens": raise RuntimeError("The model ran out of output space before finishing. Try a smaller file")
        return "".join(b.text for b in r.content if b.type == "text")
    body = json.dumps({"model": os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b"), "system": system, "prompt": prompt,
                       "stream": False, "options": {"temperature": 0.1}}).encode()
    req = urllib.request.Request(os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/generate", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r: return json.load(r)["response"]
    except OSError as e:
        raise RuntimeError(f"AI model not reachable ({e}). Run: ollama pull qwen2.5-coder:7b && ollama serve") from e

def code_block(text):
    """The longest fenced block. Raises if the reply has no complete code block (refusal, prose, or cut off mid-code)."""
    blocks = re.findall(r"```[\w+-]*\n(.*?)```", text, re.S)
    if blocks: return max(blocks, key=len)
    if "```" in text: raise RuntimeError("The model's answer was cut off before the code finished. Try a smaller file")
    raise RuntimeError("The model did not return code. It said: " + text.strip()[:300])
