from fastapi.testclient import TestClient

from localrag import __version__
from localrag.app import create_app
from localrag.config import Config


def test_health_reports_ok_and_version(tmp_path):
    client = TestClient(create_app(Config(data_dir=tmp_path)), base_url="http://127.0.0.1:8765")
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": __version__}


def test_create_app_makes_data_dir(tmp_path):
    data = tmp_path / "nested" / "data"
    create_app(Config(data_dir=data))
    assert data.is_dir()
