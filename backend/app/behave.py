"""Run the original and the converted program with the same input and compare what they print."""
import shutil, subprocess, sys, tempfile
from pathlib import Path

def run(name, code, stdin):
    ext = Path(name).suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp, Path(name).name); src.write_text(code, encoding="utf-8"); exe = str(Path(tmp, "out.exe"))
        steps = {".py": [[sys.executable, str(src)]], ".java": [["java", str(src)]],
                 ".cbl": [["cobc", "-x", "-o", exe, str(src)], [exe]], ".cob": [["cobc", "-x", "-o", exe, str(src)], [exe]],
                 ".f90": [["gfortran", "-o", exe, str(src)], [exe]], ".f": [["gfortran", "-o", exe, str(src)], [exe]]}.get(ext)
        if not steps or not (steps[0][0] == sys.executable or shutil.which(steps[0][0])): return None, f"No runner installed for {ext}"
        for cmd in steps:
            try: r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=20, cwd=tmp)
            except subprocess.TimeoutExpired: return None, "Timed out"
            if r.returncode: return None, (r.stderr or r.stdout)[-1500:]
        return " ".join(r.stdout.split()), r.stdout[-1500:]

def compare(old_name, old, new_name, new, stdin=""):
    a, la = run(old_name, old, stdin); b, lb = run(new_name, new, stdin)
    return {"match": None if a is None or b is None else a == b, "original": la, "converted": lb}
