from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, Field, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="INTAKE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "document-intake-api"
    environment: str = "local"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://document_intake@localhost:5432/document_intake"
    storage_root: Path = Path("storage/objects")
    upload_max_bytes: PositiveInt = 10 * 1024 * 1024
    upload_chunk_bytes: PositiveInt = 64 * 1024
    bootstrap_tenant_id: UUID = UUID("00000000-0000-4000-8000-000000000001")
    bootstrap_user_id: UUID = UUID("00000000-0000-4000-8000-000000000002")
    bootstrap_tenant_name: str = "Local Demo Tenant"
    bootstrap_user_subject: str = "local-demo-submitter"
    demo_submitter_token: SecretStr | None = None
    demo_reviewer_token: SecretStr | None = None
    demo_approver_token: SecretStr | None = None
    demo_operations_admin_token: SecretStr | None = None
    demo_auditor_token: SecretStr | None = None
    demo_role_login_enabled: bool = False
    demo_session_ttl_seconds: PositiveInt = Field(default=8 * 60 * 60, le=24 * 60 * 60)
    demo_session_max_active: PositiveInt = Field(default=100, le=1000)
    graph_version: str = "document-intake-v1"
    checkpoint_database_url: str | None = None
    graph_request_max_attempts: PositiveInt = 5
    # Claim service-level targets: hours from upload to first human review, per queue group.
    claims_sla_fast_track_hours: PositiveInt = Field(default=4, le=720)
    claims_sla_bodily_injury_hours: PositiveInt = Field(default=2, le=720)
    claims_sla_standard_hours: PositiveInt = Field(default=8, le=720)
    claims_sla_notice_hours: PositiveInt = Field(default=24, le=720)
    # Campaign-brief service-level targets (ADR 0009), same measurement as claims.
    briefs_sla_rush_hours: PositiveInt = Field(default=2, le=720)
    briefs_sla_needs_info_hours: PositiveInt = Field(default=4, le=720)
    briefs_sla_standard_hours: PositiveInt = Field(default=8, le=720)
    briefs_sla_ready_hours: PositiveInt = Field(default=24, le=720)
    # CDP-onboarding service-level targets (ADR 0010); privacy findings get the fastest look.
    cdp_sla_privacy_hours: PositiveInt = Field(default=4, le=720)
    cdp_sla_rush_hours: PositiveInt = Field(default=4, le=720)
    cdp_sla_standard_hours: PositiveInt = Field(default=8, le=720)
    cdp_sla_ready_hours: PositiveInt = Field(default=24, le=720)
    # Supplier-certificate service-level targets (ADR 0011); quality holds get the fastest look.
    certificates_sla_quality_hours: PositiveInt = Field(default=4, le=720)
    certificates_sla_ready_hours: PositiveInt = Field(default=8, le=720)
    certificates_sla_standard_hours: PositiveInt = Field(default=24, le=720)
    graph_request_lease_seconds: PositiveInt = 30
    graph_request_poll_seconds: float = Field(default=2.0, gt=0, le=60)
    graph_request_backoff_base_seconds: PositiveInt = 2
    graph_request_backoff_max_seconds: PositiveInt = 60
    # "local" means a self-hosted, OpenAI-compatible server running an open-weight model
    # (Ollama, LM Studio, vLLM, llama.cpp); see docs/local-llm.md.
    agent_provider: Literal["stub", "openai", "gemini", "anthropic", "local"] = Field(
        default="stub", validation_alias=AliasChoices("AGENT_PROVIDER", "INTAKE_AGENT_PROVIDER")
    )
    agent_model: str = Field(
        default="deterministic-stub-v1",
        min_length=1,
        validation_alias=AliasChoices("AGENT_MODEL", "INTAKE_AGENT_MODEL"),
    )
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("OPENAI_API_KEY", "INTAKE_OPENAI_API_KEY")
    )
    google_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("GOOGLE_API_KEY", "INTAKE_GOOGLE_API_KEY")
    )
    agent_base_url: str = Field(
        default="http://localhost:11434/v1",
        validation_alias=AliasChoices("AGENT_BASE_URL", "INTAKE_AGENT_BASE_URL"),
    )
    # Only for AGENT_PROVIDER=local, and only when the local server requires a key (for example
    # vLLM started with --api-key). Never falls back to OPENAI_API_KEY.
    agent_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("AGENT_API_KEY", "INTAKE_AGENT_API_KEY")
    )
    # Only for AGENT_PROVIDER=local: sent as `reasoning_effort`. "none" turns thinking off on
    # thinking models served by Ollama (for example Qwen 3), which is much faster for extraction.
    # Unset sends nothing, so the server's default applies.
    agent_reasoning_effort: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AGENT_REASONING_EFFORT", "INTAKE_AGENT_REASONING_EFFORT"),
    )
    anthropic_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ANTHROPIC_API_KEY", "INTAKE_ANTHROPIC_API_KEY"),
    )
    agent_max_tool_calls: PositiveInt = Field(
        default=10,
        le=10,
        validation_alias=AliasChoices("AGENT_MAX_TOOL_CALLS", "INTAKE_AGENT_MAX_TOOL_CALLS"),
    )
    agent_max_extraction_attempts: PositiveInt = Field(
        default=3,
        le=3,
        validation_alias=AliasChoices(
            "AGENT_MAX_EXTRACTION_ATTEMPTS", "INTAKE_AGENT_MAX_EXTRACTION_ATTEMPTS"
        ),
    )
    agent_max_supplier_lookups: PositiveInt = 2
    agent_max_purchase_order_lookups: PositiveInt = 2
    agent_total_timeout_seconds: PositiveInt = Field(
        default=120,
        validation_alias=AliasChoices(
            "AGENT_TOTAL_TIMEOUT_SECONDS", "INTAKE_AGENT_TOTAL_TIMEOUT_SECONDS"
        ),
    )
    agent_tool_timeout_seconds: PositiveInt = Field(
        default=30,
        validation_alias=AliasChoices(
            "AGENT_TOOL_TIMEOUT_SECONDS", "INTAKE_AGENT_TOOL_TIMEOUT_SECONDS"
        ),
    )
    agent_model_timeout_seconds: PositiveInt = Field(
        default=30,
        validation_alias=AliasChoices(
            "AGENT_MODEL_TIMEOUT_SECONDS", "INTAKE_AGENT_MODEL_TIMEOUT_SECONDS"
        ),
    )
    zapier_hook_url: SecretStr | None = None
    # Optional per-destination Zaps; events fall back to zapier_hook_url when unset.
    zapier_hook_url_routed: SecretStr | None = None
    zapier_hook_url_ap_invoice: SecretStr | None = None
    zapier_hook_url_claim_packet: SecretStr | None = None
    zapier_hook_url_campaign_brief: SecretStr | None = None
    zapier_hook_url_cdp_onboarding: SecretStr | None = None
    zapier_hook_url_supplier_certificate: SecretStr | None = None
    zapier_auth_token: SecretStr | None = None
    zapier_signing_secret: SecretStr | None = None
    zapier_callback_token: SecretStr | None = None
    webhook_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    webhook_max_attempts: PositiveInt = Field(default=5, le=20)
    webhook_lease_seconds: PositiveInt = Field(default=30, le=300)
    webhook_poll_seconds: float = Field(default=2.0, gt=0, le=60)
    webhook_backoff_base_seconds: PositiveInt = 2
    webhook_backoff_max_seconds: PositiveInt = 300
    # Optional Microsoft adapters for the certificate pack (ADR 0011). One Entra app registration
    # (client credentials) serves Graph, the Fabric SQL endpoint, and Dynamics 365.
    microsoft_tenant_id: str | None = None
    microsoft_client_id: str | None = None
    microsoft_client_secret: SecretStr | None = None
    microsoft_login_base_url: str = "https://login.microsoftonline.com"
    microsoft_graph_base_url: str = "https://graph.microsoft.com/v1.0"
    sharepoint_drive_id: str | None = None
    sharepoint_intake_folder: str = "Incoming"
    sharepoint_released_folder: str = "Released"
    sharepoint_hold_folder: str = "On hold"
    sharepoint_poll_seconds: float = Field(default=60.0, ge=5, le=3600)
    # Lot-decision field to library column internal names, for example {"lot_number": "LotNumber"}.
    sharepoint_column_map: dict[str, str] = Field(default_factory=lambda: dict[str, str]())
    fabric_sql_connection_string: SecretStr | None = None
    fabric_reference_schema: str = Field(default="intake", pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    dynamics_base_url: str | None = None
    dynamics_lot_decision_entity: str | None = Field(
        default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,99}$"
    )
    dynamics_company: str | None = None
    # Lot-decision field to entity field names, for example {"lot_number": "BatchNumber"}.
    dynamics_field_map: dict[str, str] = Field(default_factory=lambda: dict[str, str]())

    @field_validator(
        "microsoft_tenant_id",
        "microsoft_client_id",
        "microsoft_client_secret",
        "sharepoint_drive_id",
        "fabric_sql_connection_string",
        "dynamics_base_url",
        "dynamics_lot_decision_entity",
        "dynamics_company",
        mode="before",
    )
    @classmethod
    def blank_is_unset(cls, value: object) -> object:
        """Blank values, as left in a copied `.env.example`, mean the adapter is off."""
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def microsoft_configured(self) -> bool:
        return bool(
            self.microsoft_tenant_id
            and self.microsoft_client_id
            and self.microsoft_client_secret is not None
            and self.microsoft_client_secret.get_secret_value().strip()
        )

    @model_validator(mode="after")
    def validate_agent_provider_credentials(self) -> "Settings":
        if self.environment.casefold() in {"production", "prod"}:
            if self.demo_role_login_enabled:
                raise ValueError("Development role authentication is forbidden in production")
            if any(
                (
                    self.demo_submitter_token,
                    self.demo_reviewer_token,
                    self.demo_approver_token,
                    self.demo_operations_admin_token,
                    self.demo_auditor_token,
                )
            ):
                raise ValueError("Development bearer authentication is forbidden in production")
        if self.agent_provider == "openai" and self.openai_api_key is None:
            raise ValueError("OPENAI_API_KEY is required when AGENT_PROVIDER=openai")
        if self.agent_provider == "gemini" and self.google_api_key is None:
            raise ValueError("GOOGLE_API_KEY is required when AGENT_PROVIDER=gemini")
        if self.agent_provider == "anthropic" and self.anthropic_api_key is None:
            raise ValueError("ANTHROPIC_API_KEY is required when AGENT_PROVIDER=anthropic")
        if self.agent_provider == "local" and not self.agent_base_url.startswith(
            ("http://", "https://")
        ):
            raise ValueError("AGENT_BASE_URL must be an http:// or https:// URL")
        if self.agent_provider != "stub" and self.agent_model == "deterministic-stub-v1":
            raise ValueError("AGENT_MODEL must be explicitly configured for a live provider")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
