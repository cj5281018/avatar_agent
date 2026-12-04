import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "avatar")]

from services.gateway import gateway


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("AVATAR2_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("AVATAR2_BINDING_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("AVATAR2_DATA_DIR", str(tmp_path))

    async def unexpected_hr(*args, **kwargs):
        pytest.fail("Unexpected HR invocation")

    monkeypatch.setattr(gateway.HrBridge, "invoke", unexpected_hr)
    with TestClient(gateway.create_app(tmp_path)) as test_client:
        yield test_client
