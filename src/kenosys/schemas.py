"""Request and response contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Scope(BaseModel):
    domains: list[str] = Field(default_factory=list)
    ips: list[str] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("domains", "ips", "urls")
    @classmethod
    def clean(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


class CaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    mode: str = "recon"
    scope: Scope = Field(default_factory=Scope)
    notes: str | None = None


class CaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    mode: str | None = None
    status: str | None = None
    scope: Scope | None = None
    notes: str | None = None


class AssetCreate(BaseModel):
    kind: str = Field(pattern="^(host|domain|ip|service|url|person|org|device|camera|other)$")
    value: str = Field(min_length=1, max_length=512)
    label: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    attrs: dict[str, Any] = Field(default_factory=dict)


class AssetUpdate(BaseModel):
    label: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    attrs: dict[str, Any] | None = None


class FindingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    severity: str | None = "info"
    klass: str | None = None
    confidence: str | None = "medium"
    status: str = "draft"
    body: str | None = None
    asset_ids: list[str] = Field(default_factory=list)


class FindingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    severity: str | None = None
    klass: str | None = None
    confidence: str | None = None
    status: str | None = None
    body: str | None = None
    asset_ids: list[str] | None = None


class EvidenceCreate(BaseModel):
    kind: str = "note"
    source: str | None = None
    body: str | None = None
    finding_id: str | None = None
    attrs: dict[str, Any] = Field(default_factory=dict)


class PromptRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    session: str | None = None


class RunRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=64)
    args: list[str] = Field(default_factory=list)
    intent: str = ""
    acknowledge_direct: bool = False


class RepeaterRequest(BaseModel):
    method: str = "GET"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = None
    route: Literal["auto", "tor", "direct"] = "auto"
    acknowledge_direct: bool = False
    tls_verify: bool = True
    follow_redirects: bool = False


class Position(BaseModel):
    in_: Literal["body_json", "body_form", "body_raw", "header", "url"] = Field(alias="in")
    name: str = ""

    model_config = ConfigDict(populate_by_name=True)


class Payloads(BaseModel):
    kind: Literal["list", "file"] = "list"
    values: list[str] = Field(default_factory=list)
    path: str | None = None


class IntruderPlanRequest(BaseModel):
    flow_id: int | None = None
    base: RepeaterRequest | None = None
    positions: list[Position] = Field(min_length=1)
    payloads: Payloads
    attack: Literal["sniper"] = "sniper"
    concurrency: int = Field(default=2, ge=1, le=4)
    delay_ms: int = Field(default=300, ge=0, le=10000)
    jitter_ms: int = Field(default=150, ge=0, le=5000)
    max_requests: int = Field(default=50, ge=1, le=500)
    stop_on: list[str] = Field(default_factory=lambda: ["lockout", "status_429_burst", "identical_3"])


class IntruderRunRequest(BaseModel):
    plan: dict[str, Any]
    plan_sha256: str
    approved: bool = False
    approved_by: str = "operator"


class BoardUpdate(BaseModel):
    data: dict[str, Any]


class GeoResolveRequest(BaseModel):
    value: str = Field(min_length=1, max_length=255)
    kind: Literal["auto", "ip", "domain"] = "auto"
    add_asset: bool = True


class SettingsPatch(BaseModel):
    updates: dict[str, Any] = Field(min_length=1)


class SettingsToml(BaseModel):
    toml: str


class ProxyStartRequest(BaseModel):
    case_id: str
    mode: Literal["regular", "upstream", "transparent"] = "regular"
    case_scope: bool = True


class ShutdownRequest(BaseModel):
    confirm: bool = False
