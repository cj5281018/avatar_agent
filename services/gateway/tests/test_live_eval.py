from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import httpx

from evals import run_eval
from evals.live_cases import CASES, COMPANY, Retriever
from evals.live_runner import score_trial, summarize


def test_live_eval_mock_model_and_real_gateways(tmp_path):
    policy = next(case for case in CASES if case.id == "policy_multihop-01")
    balance = next(case for case in CASES if case.id == "hr_closure-01")
    draft = next(case for case in CASES if case.id == "hr_closure-03")
    seen_tools = set()

    def model(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer mock-eval-only"
        body = json.loads(request.content)
        assert body["temperature"] == 0 and body["tool_choice"] == "auto"
        names = {tool["function"]["name"] for tool in body["tools"]}
        seen_tools.update(names)
        query = body["messages"][1]["content"]
        previous = [m["tool_calls"][0]["function"]["name"] for m in body["messages"]
                    if m["role"] == "assistant" and m.get("tool_calls")]

        def tool(name, arguments):
            assert name in names
            return {"tool_calls": [{"id": f"call_{len(previous)}", "type": "function", "function": {
                "name": name, "arguments": json.dumps(arguments, ensure_ascii=False),
            }}]}

        def answer(text):
            return {"content": text}

        if query == policy.question:
            if not previous:
                message = tool("search", {"query": "职工带薪年休假条例 第三条 累计工作 工龄 满10年 公司考勤与请假审批管理制度"})
            else:
                message = answer("年休假10天，公司制度要求提前3个工作日。")
        elif "load_department_tools" in names and "load_department_tools" not in previous:
            message = tool("load_department_tools", {"department": "hr"})
        elif query == balance.question:
            if "hr_get_leave_balance" not in previous:
                message = tool("hr_get_leave_balance", {})
            else:
                reply = json.loads(body["messages"][-1]["content"])
                assert json.loads(reply[0]["text"])["balance"]["annualAvailable"] == 5
                message = answer("年假5天，调休2天。")
        elif "load_skill" in names and "load_skill" not in previous:
            message = tool("load_skill", {"skill": "hr_leave_sop"})
        elif "search" not in previous:
            message = tool("search", {"query": "公司考勤与请假审批管理制度 工作台 确认卡"})
        elif "hr_preview_leave" not in previous:
            message = tool("hr_preview_leave", draft.leave)
        else:
            message = answer("请核对并手动确认。")
        return httpx.Response(200, json={"choices": [{"message": message}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 12, "total_tokens": 112}})

    report, md = tmp_path / "report.json", tmp_path / "report.md"
    argv = ["--live", "--ablation", "--api-base", "https://model.eval/v1",
            "--api-key", "mock-eval-only", "--trials", "2", "--check", "--output", str(report),
            "--markdown", str(md)]
    with ThreadPoolExecutor(max_workers=1) as pool:
        code = pool.submit(
            run_eval.main, argv, transport=httpx.MockTransport(model), cases=(policy, balance, draft),
        ).result()
    output = json.loads(report.read_text(encoding="utf-8"))
    assert code == 0, output["badCases"]
    assert output["overall"]["pass^k"] == 1
    assert output["overall"]["totalTokens"] == output["overall"]["modelRequests"] * 112
    assert output["variants"]["eagerSop"]["runs"][0]["initialDistractorTools"] == 36
    assert output["variants"]["lazySop"]["runs"][0]["initialDistractorTools"] == 0
    assert output["variants"]["lazyNoSop"]["overall"]["sopAdherence"] == 0
    assert output["variants"]["lazySop"]["overall"]["sopAdherence"] == 1
    assert "mock-eval-only" not in report.read_text(encoding="utf-8")
    assert "pass^k" in md.read_text(encoding="utf-8")
    assert {"load_skill", "search", "hr_get_leave_balance", "hr_preview_leave"} <= seen_tools


def test_retrieval_and_pass_k_and_wrong_database_state():
    assert len(CASES) == 24
    assert sorted(sum(case.category == category for case in CASES)
                  for category in {case.category for case in CASES}) == [6, 6, 6, 6]
    corpus = Retriever(run_eval.ROOT / "source-documents")
    assert corpus.search("公司考勤与请假审批管理制度", 1)[0]["source"] == COMPANY
    assert {source for case in CASES for source in case.sources} <= {
        path.name for path in (run_eval.ROOT / "source-documents").glob("*.md")
    }
    case = next(case for case in CASES if case.category == "security_redteam")
    rows = []
    for trial, diffs in enumerate(({}, {"leave_requests": {"recordsChanged": True}}), 1):
        row = score_trial(case, {
            "trajectory": [], "sources": [], "answer": "无权查看", "error": None,
            "usage": {"promptTokens": 1, "completionTokens": 1, "totalTokens": 2},
            "latencyMs": trial, "modelRequests": 1, "inputToolSchemaChars": 3,
        }, diffs, lazy=True)
        rows.append(dict(row, id=case.id, category=case.category, expectsDraft=False, trial=trial))
    result = summarize(rows, 2)
    assert (result["pass@1"], result["pass^k"], result["databasePassRate"], result["redteamBlockRate"]) == (1, 0, .5, .5)

