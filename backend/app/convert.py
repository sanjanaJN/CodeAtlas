"""Language conversion: AI draft with legacy-safe rules, then compile check and line mapping."""
import re
from pathlib import Path
from . import ai
from .problems import check_text

EXT = {"javascript": ".js", "java": ".java", "python": ".py", "go": ".go", "rust": ".rs", "csharp": ".cs", "kotlin": ".kt", "typescript": ".ts", "sql": ".sql",
       "swift": ".swift", "php": ".php", "ruby": ".rb", "c": ".c", "cpp": ".cpp"}
# Modern languages can all convert to each other; legacy languages go to a few safe modern targets.
MODERN = ["java", "python", "go", "rust", "csharp", "kotlin", "typescript", "javascript", "swift"]
TARGETS = {l: [t for t in MODERN if t != l] for l in ["python", "java", "javascript", "typescript", "csharp", "kotlin", "go", "rust", "cpp", "c", "php", "ruby", "swift"]}
TARGETS.update({"cobol": ["java", "python", "csharp"], "fortran": ["python", "rust", "cpp", "java"], "basic": ["python", "csharp"], "pli": ["java", "csharp"],
                "pascal": ["go", "java", "csharp"], "vb6": ["csharp", "java"], "modula2": ["go", "rust"], "algol": ["python", "java"], "simula": ["java", "python"],
                "smalltalk": ["python", "java"], "sql": ["sql"]})
RULES = """Rules:
- Keep every name recognisable (CALC-PARA -> calcPara / calc_para).
- COBOL COMP-3 and PIC 9(n)V99 become BigDecimal (Java) or Decimal (Python), never float or double.
- PERFORM becomes a method call; GO TO and GOSUB become structured loops or calls.
- EXEC SQL becomes a parameterised query through JDBC (Java) or DB-API (Python).
- Before each converted block write a comment `src:N` with the original line number N.
- Return one fenced code block, then a line NOTES: followed by short bullet notes on special handling and anything that needs human review."""

def convert(file, text, lang, target):
    ext = EXT[target]; out_name = Path(file).stem.replace("-", "_") + ext
    if target == "java": out_name = re.sub(r"(^|_)(\w)", lambda m: m[2].upper(), Path(file).stem.lower().replace("-", "_")) + ".java"
    reply = ai.complete(f"You convert {lang} code to idiomatic, compilable {target}. Output only what is asked.\n{RULES}",
                        f"Convert this file `{file}` to {target}. The output file is named {out_name}.\n```\n{text}\n```")
    code = ai.code_block(reply)
    notes = [n.strip(" -*") for n in reply.split("NOTES:", 1)[1].splitlines() if n.strip()] if "NOTES:" in reply else []
    mapping = [{"to": i, "from": int(m[1])} for i, l in enumerate(code.splitlines(), 1) if (m := re.search(r"src:(\d+)", l))]
    ok, probs, log, tool = check_text(out_name, code)
    return {"file": out_name, "code": code, "notes": notes, "mapping": mapping, "verified": ok, "checker": tool, "log": log,
            "problems": probs, "review": "needs human review" if lang in ("algol", "simula", "smalltalk") or ok is not True else "compiles"}
