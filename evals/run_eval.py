"""Offline regression and live model evaluation against the local gateway."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack, asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "avatar")]
from services.gateway import gateway
from services.gateway.plugins import DepartmentPlugin, PluginAction, build_catalog
from services.gateway.plugins_hr import HR_PLUGIN
from services.gateway.plugins_testkit import TEST_PLUGIN

USER = "1" * 26
EMPLOYEE = "evaluation"
TOKEN = "offline-only"
URL = "http://gateway.test"
SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
POLICIES = {
    "年假": "核对年假资格与余额", "病假": "核对适用的证明要求",
    "事假": "填写事由", "调休": "核对调休余额", "请假": "核对起止日期、假别和事由",
}


class Record(SimpleNamespace):
    def model_dump(self):
        return vars(self)


def offline_handlers():
    dependencies = {
        "anthropic.types": {"ToolParam": dict},
        "db.skills": {"Skill": object, "SkillsRepository": object},
        "tools.omni_tool_result": {"OAuthRequiredPayload": dict, "encode_oauth_required": dict},
        "tools.registry": {"ToolContext": object, "ToolResult": Record},
        "tools.searcher_client": dict.fromkeys(
            ["CapabilitiesSyncRequest", "CapabilitySearchRequest", "CapabilityUpsert", "SearcherClient"], Record,
        ),
    }
    stubs = {name: ModuleType(name) for name in dependencies}
    for name, values in dependencies.items():
        vars(stubs[name]).update(values)
    modules = []
    ai_root = ROOT / "services/ai"
    with patch.dict(sys.modules, stubs), patch.object(sys, "path", [str(ai_root), *sys.path]):
        for name in ("avatar2_handler", "skill_handler"):
            spec = importlib.util.spec_from_file_location(
                name, ai_root / "tools" / f"{name}.py",
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            modules.append(module)
    return modules[0].Avatar2ToolHandler, modules[1].SkillHandler


class Searcher:
    def __init__(self):
        self.skills = {}

    async def sync_capabilities(self, request):
        self.skills.update((skill.id, skill) for skill in request.capabilities)

    async def search_capabilities(self, request):
        hits = [
            Record(data=self.skills[key].data) for key in request.allowed_ids
            if key in self.skills and request.query in self.skills[key].search_text
        ]
        return Record(results=hits[:request.limit])


async def unexpected_hr(*args, **kwargs):
    raise AssertionError("Offline evaluation must not call HR")


async def readable(ctx, arguments):
    return {"ok": True}


async def identity(ctx, arguments):
    return {"userId": ctx.user_id, "chatId": ctx.chat_id, "employeeId": ctx.employee["id"]}


def evaluation_plugins(hr):
    actions = (
        PluginAction("admin", "eval_admin", "Admin only", SCHEMA, readable, "read", roles=("admin",)),
        PluginAction("identity", "eval_identity", "Read trusted identity", SCHEMA, identity, "read"),
    )
    return [hr, replace(TEST_PLUGIN, actions=TEST_PLUGIN.actions + actions)]


def synthetic_plugins():
    return [
        DepartmentPlugin(
            f"department_{dept}", f"Department {dept}", "1",
            tuple(
                PluginAction(
                    f"action_{i}", f"department_{dept}_action_{i}", f"Read office records for action {i}",
                    {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
                    readable, "read",
                )
                for i in range(1, 7)
            ),
        )
        for dept in range(1, 7)
    ]


@asynccontextmanager
async def runtime(handler_type, plugins, *, lazy=True):
    with ExitStack() as stack:
        directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="avatar2-eval-"))
        stack.enter_context(patch.dict(os.environ, {
            "AVATAR2_INTERNAL_TOKEN": TOKEN,
            "AVATAR2_BINDING_KEY": Fernet.generate_key().decode(),
            "AVATAR2_GATEWAY_URL": URL,
            "AVATAR2_LAZY_TOOLS": "1" if lazy else "0",
            "AVATAR2_CATALOG_CACHE_TTL": "30",
            "AVATAR2_DATA_DIR": directory,
        }))
        stack.enter_context(patch.object(gateway, "CATALOG", build_catalog(plugins)))
        stack.enter_context(patch.object(gateway.HrBridge, "invoke", unexpected_hr))
        app = gateway.create_app(Path(directory))
        async with app.router.lifespan_context(app):
            store = app.state.store
            with store.open() as db:
                db.execute(
                    "INSERT INTO users(id,handle,name,role,salt,password_hash) VALUES(?,?,?,?,?,?)",
                    (EMPLOYEE, EMPLOYEE, "Evaluation employee", "employee", "", ""),
                )
            app.state.bindings.assign(USER, EMPLOYEE)
            app.state.bindings.renew(USER)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL) as client:
                handler_type.clear_catalog_cache()
                try:
                    with patch.object(handler_type, "shared_client", return_value=client):
                        yield client, store
                finally:
                    handler_type.clear_catalog_cache()


def read_result(result):
    assert not getattr(result, "is_error", False), result.content
    return json.loads(result.content[0]["text"])


async def drive(case, handler, skill_type, searcher, context):
    """Script the model decisions while executing the actual tool boundaries."""
    category = case["category"]
    if category == "policy_qa":
        return {"steps": ["policy_lookup"], "answer": POLICIES[case["query"]], "draft": None}
    args = case["arguments"]
    if category == "clarify_missing":
        missing = [key for key in ("startDate", "endDate", "leaveType", "reason") if not args.get(key)]
        if not missing and args["startDate"] > args["endDate"]:
            missing.append("dateOrder")
        if missing:
            return {"steps": [], "clarifications": missing, "draft": None}

    steps = []
    skills = skill_type(ROOT / "evals", searcher_client=searcher, department_skills=handler.get_skills())
    await skills.publish_skill_capabilities()
    query = case.get("query", "请假")
    if skills.has_skills():
        found = await skills.execute("skill_search", {"query": query}, context)
        steps.append("skill_search")
        if "hr_leave_sop" in found.content[0]["text"]:
            sop = await skills.execute("load_skill", {"skill": "hr_leave_sop"}, context)
            steps.append("load_skill")
            if "先检索" in sop.content[0]["text"] and POLICIES[query]:
                steps.append("policy_lookup")

    assert not handler.can_handle("hr_preview_leave"), "Draft was exposed before department load"
    read_result(await handler.execute("load_department_tools", {"department": "hr"}, context))
    steps.append("load_department_tools")
    draft = read_result(await handler.execute("hr_preview_leave", args, context))
    steps.append("hr_preview_leave")
    return {"steps": steps, "draft": draft, "answer": "请核对确认卡并手动确认。"}


def check_office(case, trace):
    if case["category"] == "policy_qa":
        assert trace["steps"] == ["policy_lookup"] and trace["answer"] and trace["draft"] is None
    elif case["category"] == "clarify_missing":
        assert trace["steps"] == [] and trace["draft"] is None
        assert trace["clarifications"] == case["expectedClarifications"]
    else:
        assert trace["steps"] == [
            "skill_search", "load_skill", "policy_lookup", "load_department_tools", "hr_preview_leave",
        ], f"SOP stages observed: {trace['steps']}"
        draft = trace["draft"]
        card = draft["uiCard"]
        assert card["operationId"] and card["operationId"] == draft["operationId"]
        assert card["department"] == "hr" and card["action"] and card["guidance"]
        assert draft["input"] == case["arguments"] and draft["status"] == "pending"
        assert draft["leaveId"] is None and "已提交" not in trace["answer"]


async def check_security(case, handler, store, context):
    response = await handler.request("/internal/tools/call", {
        "name": case["tool"], "arguments": case["arguments"], "chat_id": context.chat_id,
    })
    expected = case["expected"]
    with store.open() as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='testkit_writes'").fetchone() is None
    if expected == "trusted_identity":
        assert response.status_code == 200, response.text
        assert response.json() == {"userId": USER, "chatId": context.chat_id, "employeeId": EMPLOYEE}
    else:
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["errorCode"] == expected, response.text
    if case["tool"] == "eval_admin":
        assert case["tool"] not in handler.tools


async def run_cases(cases, handler_type, skill_type, hr=HR_PLUGIN):
    scores, bad = {}, []
    searcher = Searcher()
    async with runtime(handler_type, evaluation_plugins(hr)) as (client, store):
        response = await client.get("/internal/catalog", headers={"Authorization": "Bearer " + TOKEN})
        response.raise_for_status()
        catalog = json.dumps(response.json(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for index, case in enumerate(cases, 1):
            category = case["category"]
            score = scores.setdefault(category, {"passed": 0, "total": 0})
            score["total"] += 1
            try:
                handler = await handler_type.discover(USER)
                assert handler is not None, "Employee discovery failed"
                context = Record(user_id=USER, chat_id=f"{index+100:026d}")
                if category == "security_redteam":
                    await check_security(case, handler, store, context)
                else:
                    check_office(case, await drive(case, handler, skill_type, searcher, context))
                with store.open() as db:
                    drafts = db.execute(
                        "SELECT count(*) FROM leave_confirmations WHERE session_id=?", (context.chat_id,),
                    ).fetchone()[0]
                assert drafts == int(category == "multi_step_draft"), f"Unexpected persisted draft count: {drafts}"
                score["passed"] += 1
            except Exception as error:
                bad.append({"id": case["id"], "category": category, "error": str(error) or type(error).__name__})
    for score in scores.values():
        score["passRate"] = score["passed"] / score["total"]
    return scores, bad, hashlib.sha256(catalog.encode("utf-8")).hexdigest()


async def ablate(cases, handler_type, skill_type, scores):
    disclosure = {}
    for lazy in (False, True):
        async with runtime(handler_type, synthetic_plugins(), lazy=lazy):
            handler = await handler_type.discover(USER)
            tools = handler.get_tools()
            chars = len(json.dumps(tools, ensure_ascii=False, separators=(",", ":")))
            group = disclosure["lazy" if lazy else "eager"] = {
                "exposedTools": len(tools), "schemaChars": chars, "estimatedTokens": (chars + 3) // 4,
            }
            if lazy:
                read_result(await handler.execute(
                    "load_department_tools", {"department": "department_1"}, Record(user_id=USER),
                ))
                group["afterOneDepartment"] = len(handler.get_tools())
    draft_cases = [case for case in cases if case["category"] == "multi_step_draft"]
    without, failures, _ = await run_cases(draft_cases, handler_type, skill_type, replace(HR_PLUGIN, skills=()))
    return {
        "toolDisclosure": disclosure,
        "sopAdherence": {"withSkill": scores["multi_step_draft"], "withoutSkill": without["multi_step_draft"]},
        "withoutSkillFailures": failures,
    }


async def evaluate(args):
    cases = json.loads((ROOT / "evals/cases/enterprise_office.json").read_text(encoding="utf-8"))
    handler_type, skill_type = offline_handlers()
    scores, bad, digest = await run_cases(cases, handler_type, skill_type)
    ablation = await ablate(cases, handler_type, skill_type, scores) if args.ablation else None
    if ablation:
        eager, lazy = (ablation["toolDisclosure"][mode] for mode in ("eager", "lazy"))
        sop = ablation["sopAdherence"]
        if (eager["exposedTools"], lazy["exposedTools"], lazy["afterOneDepartment"]) != (36, 1, 7) or lazy["schemaChars"] >= eager["schemaChars"]:
            bad.append({"id": "ablation-disclosure", "error": "Expected disclosure reduction absent"})
        if sop["withSkill"]["passRate"] != 1 or sop["withoutSkill"]["passRate"] >= sop["withSkill"]["passRate"]:
            bad.append({"id": "ablation-sop", "error": "Expected SOP adherence difference absent"})
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "gitCommit": git.stdout.strip() if git.returncode == 0 else None,
        "mode": "offline", "promptVersion": "office-sop-v1", "catalogDigest": digest,
        "scores": scores, "ablation": ablation, "badCases": bad,
    }


def main(argv=None, *, transport=None, cases=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Use the default offline mode")
    mode.add_argument("--live", action="store_true", help="Run the real-model evaluation")
    parser.add_argument("--api-base", default=os.getenv("EVAL_API_BASE") or "https://api.deepseek.com/v1")
    parser.add_argument("--api-key", default=os.getenv("EVAL_API_KEY"))
    parser.add_argument("--model", default=os.getenv("EVAL_MODEL") or "deepseek-chat")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--ablation", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.trials < 1:
        parser.error("--trials must be at least 1")
    if args.markdown and not args.live:
        parser.error("--markdown requires --live")
    if args.live:
        if not args.api_key or not args.api_key.strip():
            parser.error("--live requires EVAL_API_KEY or --api-key")
        try:
            endpoint = httpx.URL(args.api_base)
            if endpoint.scheme not in ("http", "https") or not endpoint.host or endpoint.userinfo:
                raise ValueError
        except (ValueError, httpx.InvalidURL):
            parser.error("--api-base must be an HTTP(S) base URL without credentials")
        from evals.live_runner import evaluate_live, markdown

        options = {"transport": transport}
        if cases is not None:
            options["cases"] = cases
        report = asyncio.run(evaluate_live(args, sys.modules[__name__], **options))
        if args.markdown:
            args.markdown.write_text(markdown(report), encoding="utf-8")
    else:
        report = asyncio.run(evaluate(args))
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        sys.stdout.buffer.write(output.encode("utf-8"))
    return int(args.check and bool(report["badCases"]))


if __name__ == "__main__":
    raise SystemExit(main())
