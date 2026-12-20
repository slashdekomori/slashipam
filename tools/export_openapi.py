import json, os, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "base"))
os.environ.setdefault("IPAM_DB", tempfile.mkstemp()[1])
from app.main import app
(root / "docs" / "openapi.json").write_text(json.dumps(app.openapi(), indent=2))
print("wrote docs/openapi.json")
