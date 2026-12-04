"""Persistence and runtime publication for remote department plugins."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Literal, Optional
from urllib.parse import urlsplit, urlunsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field

from .plugin_loader import REGISTRY
from .plugins import ActionError, CatalogError, DepartmentPlugin, PluginAction, PluginSkill
from .remote_mcp import CircuitBreaker, RemoteMcpClient

logger = logging.getLogger(__name__)
DEPARTMENT_ID = r"^[a-z][a-z0-9_]{0,39}$"
MCP_NAME = r"[A-Za-z0-9_.-]{1,128}"
Policy = Literal["read", "draft", "write"]


class RemoteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(pattern=DEPARTMENT_ID)
    displayName: str = Field(min_length=1, max_length=120)
    url: str = Field(max_length=2048)
    version: str = Field(default="1.0", min_length=1, max_length=40)
    defaultPolicy: Literal["read", "draft"] = "read"
    toolPolicies: dict[str, Policy] = Field(default_factory=dict)
    roles: list[str] = Field(default_factory=list)
    bearerToken: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9._~+/-]+=*$", max_length=4096)
    timeoutSec: float = Field(default=5, ge=0.01, le=120)
    failureThreshold: int = Field(default=3, ge=1, le=100)
    recoveryTimeoutSec: float = Field(default=30, gt=0, le=3600)

    def validate_endpoint(self):
        try:
            endpoint = httpx.URL(self.url)
            parsed = urlsplit(self.url)
            valid = (endpoint.scheme in {"http", "https"} and endpoint.host and not endpoint.userinfo
                     and not parsed.fragment and parsed.username is None
                     and not any(char.isspace() or ord(char) < 32 for char in self.url))
        except (ValueError, httpx.InvalidURL):
            valid = False
        if not valid or not self.displayName.strip() or any(
            not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", role) for role in self.roles
        ):
            raise ActionError("invalid_config", "远程部门配置无效")


@dataclass
class Registration:
    config: RemoteConfig
    client: RemoteMcpClient
    plugin: DepartmentPlugin


class RemoteRegistry:
    def __init__(self, store, catalog, client, clock, key=None):
        self.store = store
        self.catalog = catalog
        self.client = client
        self.clock = clock
        self.cipher = Fernet(key.encode()) if key else None
        self.entries: dict[str, Registration] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        with store.open() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS remote_plugins (
                department TEXT PRIMARY KEY, config TEXT NOT NULL, bearer_cipher TEXT
            )""")

    def _lock(self, department):
        return self._locks.setdefault(department, asyncio.Lock())

    def _check_department(self, department):
        if not re.fullmatch(DEPARTMENT_ID, department):
            raise ActionError("invalid_config", "远程部门标识无效")
        if department in REGISTRY or (
            department in self.catalog().plugins and department not in self.entries
        ):
            raise ActionError("reserved_department", "不能替换或卸载内置部门")

    def _read(self, department):
        with self.store.open() as db:
            return db.execute("SELECT * FROM remote_plugins WHERE department=?", (department,)).fetchone()

    def _decode(self, row):
        values = json.loads(row["config"])
        if row["bearer_cipher"]:
            if self.cipher is None:
                raise ActionError("invalid_config", "远程部门密钥未配置")
            try:
                values["bearerToken"] = self.cipher.decrypt(row["bearer_cipher"].encode()).decode()
            except InvalidToken:
                raise ActionError("invalid_config", "远程部门密钥无法解密") from None
        config = RemoteConfig.model_validate(values)
        if config.id != row["department"]:
            raise ActionError("invalid_config", "远程部门标识无效")
        config.validate_endpoint()
        return config

    def _persist(self, config):
        ciphertext = None
        if config.bearerToken:
            if self.cipher is None:
                raise ActionError("invalid_config", "远程部门密钥未配置")
            ciphertext = self.cipher.encrypt(config.bearerToken.encode()).decode()
        with self.store.open() as db:
            db.execute("""INSERT INTO remote_plugins (department, config, bearer_cipher) VALUES (?,?,?)
                ON CONFLICT(department) DO UPDATE SET
                config=excluded.config, bearer_cipher=excluded.bearer_cipher""",
                (config.id, config.model_dump_json(exclude={"bearerToken"}), ciphertext))

    @staticmethod
    def _handler(client, name):
        async def invoke(ctx, arguments):
            return await client.call(name, ctx, arguments)

        return invoke

    def _name(self, raw_name, department):
        if not isinstance(raw_name, str) or not re.fullmatch(MCP_NAME, raw_name):
            raise CatalogError("invalid MCP name")
        prefix = department + "_"
        return raw_name if raw_name.startswith(prefix) else prefix + raw_name

    async def _prepare(self, config, breaker=None):
        if breaker is None:
            breaker = CircuitBreaker(config.failureThreshold, config.recoveryTimeoutSec, self.clock)
        client = RemoteMcpClient(config.url, client=self.client, bearer_token=config.bearerToken,
                                 timeout=config.timeoutSec, breaker=breaker)
        tools, prompts = await client.discover()
        actions = []
        for tool in tools:
            name = self._name(tool.get("name"), config.id)
            raw = tool["name"]
            schema = tool.get("inputSchema")
            description = tool.get("description", "")
            if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(description, str):
                raise CatalogError("invalid MCP tool schema")
            policy = config.toolPolicies.get(raw, config.toolPolicies.get(name, config.defaultPolicy))
            actions.append(PluginAction(
                id=raw, tool=name, description=description, input_schema=schema,
                handler=self._handler(client, raw), policy=policy, roles=tuple(config.roles),
            ))
        skills = []
        for prompt, instructions in prompts:
            name = self._name(prompt.get("name"), config.id)
            title = prompt.get("title") or prompt["name"]
            description = prompt.get("description") or ""
            if not isinstance(description, str):
                raise CatalogError("invalid MCP prompt description")
            skills.append(PluginSkill(name, title, description, instructions))
        return Registration(config, client, DepartmentPlugin(
            config.id, config.displayName, config.version, tuple(actions), skills=tuple(skills),
        ))

    def _publish(self, entry, *, persist=False):
        department = entry.config.id
        self._check_department(department)
        callback = (lambda: self._persist(entry.config)) if persist else None
        self.catalog().upsert(entry.plugin, before_publish=callback)
        self.entries[department] = entry

    async def register(self, config):
        config.validate_endpoint()
        async with self._lock(config.id):
            self._check_department(config.id)
            if config.bearerToken and self.cipher is None:
                raise ActionError("invalid_config", "远程部门密钥未配置")
            entry = await self._prepare(config)
            self._publish(entry, persist=True)
            return self._summary(config.model_dump(exclude={"bearerToken"}), entry)

    async def refresh(self, department):
        async with self._lock(department):
            self._check_department(department)
            row = self._read(department)
            if row is None:
                raise ActionError("unknown_department", "远程部门不存在", 404)
            old = self.entries.get(department)
            config = old.config if old else self._decode(row)
            entry = await self._prepare(config, old.client.breaker if old else None)
            self._publish(entry)
            return self._summary(config.model_dump(exclude={"bearerToken"}), entry)

    async def remove(self, department):
        async with self._lock(department):
            self._check_department(department)
            with self.store.open() as db:
                result = db.execute("DELETE FROM remote_plugins WHERE department=?", (department,))
                if not result.rowcount:
                    raise ActionError("unknown_department", "远程部门不存在", 404)
            self.catalog().remove(department)
            self.entries.pop(department, None)

    def list(self):
        with self.store.open() as db:
            rows = db.execute("SELECT * FROM remote_plugins ORDER BY department").fetchall()
        return [self._summary(json.loads(row["config"]), self.entries.get(row["department"]))
                for row in rows]

    @staticmethod
    def _summary(config, entry):
        url = urlsplit(config["url"])
        return {
            **config, "url": urlunsplit((url.scheme, url.netloc, url.path, "", "")),
            "toolCount": len(entry.plugin.actions) if entry else 0,
            "skillCount": len(entry.plugin.skills) if entry else 0,
            "loaded": entry is not None,
            "circuitBreaker": entry.client.breaker.status() if entry else None,
        }

    def prompts(self, role, public_only=False):
        return {
            skill.id: skill
            for entry in self.entries.values()
            if (not entry.config.roles or (not public_only and role in entry.config.roles))
            for skill in entry.plugin.skills
        }

    async def restore(self):
        with self.store.open() as db:
            departments = [row["department"] for row in db.execute("SELECT department FROM remote_plugins")]

        async def load(department):
            try:
                async with self._lock(department):
                    row = self._read(department)
                    if row is None or department in self.entries:
                        return
                    self._check_department(department)
                    self._publish(await self._prepare(self._decode(row)))
            except Exception:
                logger.warning("Could not restore remote MCP department %s", department)

        await asyncio.gather(*(load(department) for department in departments))

    def close(self):
        for department, entry in self.entries.items():
            catalog = self.catalog()
            if catalog.plugins.get(department) is entry.plugin:
                catalog.remove(department)
        self.entries.clear()

