import io, zipfile
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app

SHOP = Path(__file__).parent / "fixtures" / "shop"  # test data only; the app itself ships with no sample project

def open_shop(client):
    """Open the fixture project the same way a user does: as an uploaded zip."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in SHOP.rglob("*"):
            if f.is_file(): z.write(f, f.relative_to(SHOP).as_posix())
    return client.post("/api/upload", files={"file": ("shop.zip", b.getvalue())}).json()
