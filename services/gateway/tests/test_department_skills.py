from __future__ import annotations

import asyncio
import importlib.util
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.gateway import gateway
from services.gateway.plugins import CatalogError, PluginSkill, build_catalog
from test_gateway import HEADERS, USER, action, bound, plugin, tool_body


@pytest.mark.parametrize("field", ["id", "title", "instructions", "same_plugin", "other_plugin"])
def test_skill_registration_is_atomic(field):
    skill = PluginSkill("sop", "Title", "Description", "Instructions")
    first = replace(plugin(action(AsyncMock()), department="first"), skills=(skill,))
    candidate = replace(skill, id="new")
    skills = (candidate, replace(candidate, **{field: " "})) if field in {
        "id", "title", "instructions",
    } else (candidate, candidate if field == "same_plugin" else skill)
    new_tool = replace(action(AsyncMock()), tool="second_tool")
    catalog = build_catalog([first])
    with pytest.raises(CatalogError):
        catalog.add(replace(plugin(new_tool, department="second"), skills=skills))
    assert list(catalog.plugins) == ["first"]
    assert catalog.route("second_tool") is None
    assert [item["id"] for item in catalog.skills()] == ["sop"]


def test_hr_skill_catalog(client):
    response = client.get("/internal/catalog", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    skill = next(item for item in payload["skills"] if item["id"] == "hr_leave_sop")
    assert skill["department"] == "hr"
    assert "hr_preview_leave" in skill["instructions"]
    summary = next(item for item in payload["plugins"] if item["id"] == "hr")["skills"]
    assert summary == [{key: skill[key] for key in ("id", "title", "description")}]
    assert payload["tools"]["hr_preview_leave"]["roles"] == []


@pytest.fixture
def role_catalog(monkeypatch):
    handler = AsyncMock(return_value={"ok": True})
    restricted = replace(action(handler), roles=("admin",))
    unrestricted = replace(action(AsyncMock()), id="public", tool="public_tool")
    monkeypatch.setenv("AVATAR2_DISCOVERY_TOKEN", "test-discovery")
    monkeypatch.setattr(gateway, "CATALOG", build_catalog([plugin(restricted, unrestricted)]))
    return handler


@pytest.mark.parametrize("role", ["employee", "admin"])
def test_role_filtered_list_and_execution(role_catalog, bound, role):
    with bound.app.state.store.open() as db:
        db.execute("UPDATE users SET role=? WHERE id=?", (role, "employee"))
    admin = role == "admin"
    listing = bound.post("/internal/tools/list", headers=HEADERS, json={"user_id": USER})
    assert listing.status_code == 200
    expected = {"public_tool", "test_tool"} if admin else {"public_tool"}
    assert {tool["name"] for tool in listing.json()["tools"]} == expected
    call = bound.post("/internal/tools/call", headers=HEADERS, json=tool_body({}))
    assert call.status_code == (200 if admin else 403)
    if admin:
        role_catalog.assert_awaited_once()
    else:
        assert call.json()["detail"]["errorCode"] == "forbidden"
        role_catalog.assert_not_called()

    _, token = bound.app.state.bindings.credential(USER)
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    for credential, names in ((token, expected), ("test-discovery", {"public_tool"})):
        response = bound.post("/mcp", headers={"Authorization": "Bearer " + credential}, json=request)
        assert response.status_code == 200
        assert {tool["name"] for tool in response.json()["result"]["tools"]} == names


@pytest.fixture
def skill_module(monkeypatch):
    root = Path(__file__).resolve().parents[3] / "services/ai"
    if importlib.util.find_spec("anthropic") is None:
        stubs = {
            "anthropic.types": {"ToolParam": dict},
            "db.skills": {"Skill": object, "SkillsRepository": object},
            "tools.omni_tool_result": {"OAuthRequiredPayload": dict, "encode_oauth_required": dict},
            "tools.registry": {"ToolContext": object, "ToolResult": SimpleNamespace},
            "tools.searcher_client": {
                "CapabilitiesSyncRequest": SimpleNamespace,
                "CapabilitySearchRequest": SimpleNamespace,
                "CapabilityUpsert": SimpleNamespace,
                "SearcherClient": object,
            },
        }
        for name, attrs in stubs.items():
            module = ModuleType(name)
            vars(module).update(attrs)
            monkeypatch.setitem(sys.modules, name, module)
    else:
        monkeypatch.syspath_prepend(str(root))
    spec = importlib.util.spec_from_file_location("test_department_skill_handler", root / "tools/skill_handler.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def test_department_skill_load_and_chinese_search(skill_module, tmp_path):
    skill = {
        "id": "hr_leave_sop", "department": "hr", "title": "请假办理",
        "description": "年假申请", "instructions": "先检索休假规定",
    }
    search = AsyncMock(return_value=SimpleNamespace(results=[SimpleNamespace(data={
        "skill_id": skill["id"], "title": skill["title"], "description": skill["description"],
    })]))
    handler = skill_module.SkillHandler(
        tmp_path, searcher_client=SimpleNamespace(search_capabilities=search), department_skills=[skill],
    )
    context = SimpleNamespace(user_id="test")

    async def scenario():
        assert handler.has_skills()
        capabilities = await handler._skill_capabilities()
        assert [item.id for item in capabilities] == ["skill:hr_leave_sop"]
        assert skill["instructions"] in capabilities[0].search_text
        loaded = await handler.execute("load_skill", {"skill": skill["id"]}, context)
        assert loaded.content[0]["text"] == skill["instructions"]
        for query in ("请假", "年假"):
            result = await handler.execute("skill_search", {"query": query}, context)
            assert "hr_leave_sop" in result.content[0]["text"]
            request = search.await_args.args[0]
            assert request.query == query
            assert list(request.allowed_ids) == ["skill:hr_leave_sop"]

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()
