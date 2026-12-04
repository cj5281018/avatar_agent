"""Department plugin catalog and action contract for the avatar2 gateway.

A department is a plugin that owns actions. Each action publishes exactly one
external tool name, declares who triggers it and how it is approved, and carries
an executable handler. The gateway never grows a branch per department: both the
MCP entry and the internal tool entry dispatch through the same catalog.

Registration is atomic and strict. A duplicate department, a duplicate action
inside a department, a duplicate tool name, a missing handler, or an unknown
approval policy makes ``build_catalog`` raise before anything is exposed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import RLock
from typing import Mapping, Any, Awaitable, Callable, Literal

logger = logging.getLogger(__name__)

ApprovalPolicy = Literal["read", "draft", "write"]
POLICIES: set[str] = {"read", "draft", "write"}


class CatalogError(ValueError):
    """Registration would be ambiguous or unsafe."""


class ActionError(Exception):
    """A structured, user-safe failure raised by an action handler."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass
class ActionContext:
    """Everything a handler may use; identity is never taken from arguments."""

    bridge: Any
    store: Any
    user_id: str
    login_key: str
    chat_id: str | None = None
    employee: dict[str, Any] | None = None
    record: Callable[[str, str, str, str, str | None], None] | None = None


Handler = Callable[[ActionContext, dict[str, Any]], Awaitable[dict[str, Any]]]
DescribeHandler = Callable[[ActionContext, str, str], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class PluginAction:
    id: str
    tool: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    # read: no side effects; draft: creates a pending proposal only;
    # write: changes business state and is never exposed without human action.
    policy: ApprovalPolicy
    summary_fields: tuple[str, ...] = ()
    # Optional department describe adapter, registered with the action so the
    # public descriptor entry has no department branches.
    describe: DescribeHandler | None = None
    card_actions: Mapping[str, DescribeHandler] | None = None
    roles: tuple[str, ...] = ()

    def allows_role(self, role: str | None) -> bool:
        return not self.roles or role in self.roles


@dataclass(frozen=True)
class PluginSkill:
    id: str
    title: str
    description: str
    instructions: str


@dataclass(frozen=True)
class DepartmentPlugin:
    id: str
    display_name: str
    version: str
    actions: tuple[PluginAction, ...]
    web_entry: str | None = None
    skills: tuple[PluginSkill, ...] = ()


class Catalog:
    def __init__(self) -> None:
        self._state = ({}, {})
        self._lock = RLock()

    @property
    def plugins(self) -> Mapping[str, DepartmentPlugin]:
        return self._state[0]

    @property
    def _by_tool(self) -> Mapping[str, tuple[DepartmentPlugin, PluginAction]]:
        return self._state[1]

    def add(self, plugin: DepartmentPlugin) -> None:
        with self._lock:
            if plugin.id in self.plugins:
                raise CatalogError(f"duplicate department id: {plugin.id!r}")
            self.upsert(plugin)

    def upsert(self, plugin: DepartmentPlugin, *, before_publish=None) -> None:
        with self._lock:
            plugins, tools = self._without(plugin.id)
            self._validate(plugin, plugins, tools)
            if before_publish is not None:
                before_publish()
            self._state = plugins, tools

    def remove(self, department_id: str) -> None:
        with self._lock:
            self._state = self._without(department_id)

    def _without(self, department_id: str):
        return (
            {key: value for key, value in self.plugins.items() if key != department_id},
            {key: value for key, value in self._by_tool.items() if value[0].id != department_id},
        )

    @staticmethod
    def _validate(plugin, plugins, tools) -> None:
        if not plugin.id:
            raise CatalogError(f"duplicate department id: {plugin.id!r}")
        if not plugin.actions:
            raise CatalogError(f"department {plugin.id!r} has no actions")
        seen_actions: set[str] = set()
        staged: dict[str, tuple[DepartmentPlugin, PluginAction]] = {}
        for action in plugin.actions:
            if not action.id or action.id in seen_actions:
                raise CatalogError(f"duplicate action {action.id!r} in department {plugin.id!r}")
            seen_actions.add(action.id)
            if action.tool in tools or action.tool in staged:
                owner = (tools.get(action.tool) or staged[action.tool])[0].id
                raise CatalogError(f"tool {action.tool!r} already owned by department {owner!r}")
            if action.policy not in POLICIES:
                raise CatalogError(f"unknown approval policy {action.policy!r} for {action.tool!r}")
            if not callable(action.handler):
                raise CatalogError(f"action {action.tool!r} has no executable handler")
            staged[action.tool] = (plugin, action)
        skill_ids = {skill.id for registered in plugins.values() for skill in registered.skills}
        for skill in plugin.skills:
            if not all(isinstance(value, str) and value.strip()
                       for value in (skill.id, skill.title, skill.instructions)):
                raise CatalogError(f"incomplete skill in department {plugin.id!r}")
            if skill.id in skill_ids:
                raise CatalogError(f"duplicate skill id: {skill.id!r}")
            skill_ids.add(skill.id)
        # Commit only after the whole plugin validated.
        tools.update(staged)
        plugins[plugin.id] = plugin

    def route(self, tool_name: str) -> tuple[DepartmentPlugin, PluginAction] | None:
        return self._by_tool.get(tool_name)

    def action(self, department: str, action_id: str) -> tuple[DepartmentPlugin, PluginAction] | None:
        plugin = self.plugins.get(department)
        if plugin is None:
            return None
        for action in plugin.actions:
            if action.id == action_id:
                return plugin, action
        return None

    def protocol_tools(self, role: str | None = None, *, public_only: bool = False) -> list[dict[str, Any]]:
        """Standards-shaped tools for MCP clients; no vendor metadata."""
        return [
            {
                "name": action.tool,
                "description": action.description,
                "inputSchema": action.input_schema,
                "annotations": {"readOnlyHint": action.policy == "read"},
            }
            for _, action in self._by_tool.values()
            if (not public_only or not action.roles) and (role is None or action.allows_role(role))
        ]

    def metadata(self) -> dict[str, dict[str, Any]]:
        """Trace-only metadata, served separately from the tool protocol."""
        return {
            action.tool: {
                "department": plugin.id,
                "departmentName": plugin.display_name,
                "pluginVersion": plugin.version,
                "action": action.id,
                "policy": action.policy,
                "roles": list(action.roles),
                "summaryFields": list(action.summary_fields),
                "webEntry": plugin.web_entry,
            }
            for plugin, action in self._by_tool.values()
        }

    def skills(self) -> list[dict[str, str]]:
        return [
            {
                "id": skill.id, "department": plugin.id, "departmentName": plugin.display_name,
                "title": skill.title, "description": skill.description, "instructions": skill.instructions,
            }
            for plugin in self.plugins.values()
            for skill in plugin.skills
        ]

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "id": plugin.id,
                "displayName": plugin.display_name,
                "version": plugin.version,
                "webEntry": plugin.web_entry,
                "skills": [
                    {"id": skill.id, "title": skill.title, "description": skill.description}
                    for skill in plugin.skills
                ],
                "actions": [
                    {
                        "id": action.id,
                        "tool": action.tool,
                        "policy": action.policy,
                        "roles": list(action.roles),
                    }
                    for action in plugin.actions
                ],
            }
            for plugin in self.plugins.values()
        ]


def build_catalog(plugins: list[DepartmentPlugin]) -> Catalog:
    catalog = Catalog()
    for plugin in plugins:
        catalog.add(plugin)
    return catalog
