from __future__ import annotations

from pathlib import Path

import pytest

from scripts import demo


@pytest.mark.parametrize("directory,expected", [
    ("Avatar2", "avatar2-demo-avatar2"),
    ("Avatar 2_QA", "avatar2-demo-avatar-2-qa"),
    ("只含中文", "avatar2-demo-local"),
])
def test_default_project_name(directory, expected):
    assert demo.default_project_name(Path(directory)) == expected


def test_default_demo_is_lightweight(monkeypatch):
    monkeypatch.setattr(demo, "ROOT", Path("Avatar QA"))
    args = demo.parse_args([])
    compose, services = demo.compose_plan(args, Path(".env.demo"))
    assert args.project == "avatar2-demo-avatar-qa"
    assert (args.web_port, args.hr_port) == (8300, 8892)
    assert not args.local_embeddings
    assert "embeddings" not in services
    assert "local-embeddings" not in compose


def test_local_embeddings_adds_profile_and_service():
    args = demo.parse_args([
        "--project", "office-demo", "--web-port", "8310", "--hr-port", "18892", "--local-embeddings",
    ])
    compose, services = demo.compose_plan(args, Path(".env.demo"))
    assert (args.web_port, args.hr_port) == (8310, 18892)
    assert compose[compose.index("-p") + 1] == "office-demo"
    assert compose[-4:] == ["--profile", "filesystem", "--profile", "local-embeddings"]
    assert services.count("embeddings") == 1


def test_colliding_ports_are_rejected():
    with pytest.raises(SystemExit) as error:
        demo.parse_args(["--web-port", "8310", "--hr-port", "8310"])
    assert error.value.code == 2
