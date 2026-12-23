import json
import os

import httpx

from graph.state import Decision, IncidentState


class LLMClient:
    def decide(self, state: IncidentState) -> Decision:
        raise NotImplementedError


class MockLLMClient(LLMClient):
    """无需 API Key 即可验证状态机、审批挂起与评测闭环。"""

    def decide(self, state: IncidentState) -> Decision:
        step = state["step"]
        q = state["query"].lower()
        if step == 0:
            return Decision(
                action="search_logs",
                reason="先检索最近报错日志定位异常堆栈",
                target="service=checkout level=ERROR",
            )
        if step == 1:
            return Decision(
                action="search_code",
                reason="根据日志线索定位相关代码路径",
                target="pool_timeout" if "timeout" in q or "pool" in q else "payment_client",
            )
        if step == 2:
            return Decision(
                action="propose_fix",
                reason="建议调整连接池上限并回滚配置，涉及高危变更需审批",
                target="config/db.yaml:max_connections=200",
                high_risk=True,
            )
        return Decision(
            action="finish",
            reason="已收集足够证据并给出处置建议",
            target="summary",
        )


class OpenAICompatClient(LLMClient):
    def __init__(self) -> None:
        self.base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "gpt-4o-mini")

    def decide(self, state: IncidentState) -> Decision:
        if not self.api_key:
            return MockLLMClient().decide(state)
        prompt = (
            "你是 SRE 排障 Agent，只能输出 JSON，字段为 "
            '{"action":"search_logs|search_code|propose_fix|finish|rollback_deploy|restart_service|delete_resource|execute_command",'
            '"reason":"...","target":"...","high_risk":false}\n'
            "只读调查动作会被自动放行；变更动作需人工审批；破坏性动作会被策略直接拒绝。\n"
            f"故障描述: {state['query']}\n"
            f"当前步数: {state['step']}/{state['max_steps']}\n"
            f"已有证据: {state['evidence'][-4:]}"
        )
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=20.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return Decision.model_validate(json.loads(content))


def build_llm() -> LLMClient:
    if os.getenv("USE_MOCK_LLM", "1") == "1":
        return MockLLMClient()
    return OpenAICompatClient()
