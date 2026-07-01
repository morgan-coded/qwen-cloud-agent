from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Protocol


class AlibabaServiceAdapter(Protocol):
    name: str

    def describe(self) -> dict[str, object]:
        ...


@dataclass(frozen=True)
class AlibabaServiceSeam:
    name: str
    service: str
    purpose: str
    env_vars: tuple[str, ...]
    mockable: bool = True
    configured: bool = False

    def describe(self) -> dict[str, object]:
        return {
            "configured": self.configured,
            "env_vars": list(self.env_vars),
            "mockable": self.mockable,
            "name": self.name,
            "purpose": self.purpose,
            "service": self.service,
        }


def service_seams_from_env(env: Mapping[str, str] | None = None) -> list[AlibabaServiceSeam]:
    source = env or os.environ
    seams = [
        AlibabaServiceSeam(
            name="dashscope_qwen_chat",
            service="Alibaba Cloud DashScope / Qwen",
            purpose="Judged reasoning model API for the autopilot plan and response draft.",
            env_vars=("QWEN_BASE_URL", "QWEN_API_KEY", "QWEN_MODEL"),
            configured=_all_present(source, ("QWEN_BASE_URL", "QWEN_API_KEY", "QWEN_MODEL")),
        ),
        AlibabaServiceSeam(
            name="ecs_runtime",
            service="Alibaba Cloud ECS",
            purpose="Container deployment target for the HTTP service and demo proof capture.",
            env_vars=("ALIBABA_ECS_INSTANCE_ID", "ALIBABA_REGION"),
            configured=_all_present(source, ("ALIBABA_ECS_INSTANCE_ID", "ALIBABA_REGION")),
        ),
        AlibabaServiceSeam(
            name="oss_artifact_store",
            service="Alibaba Cloud OSS",
            purpose="Stores intake artifacts, verification reports, and human checkpoint packets.",
            env_vars=("ALIBABA_OSS_BUCKET", "ALIBABA_REGION"),
            configured=_all_present(source, ("ALIBABA_OSS_BUCKET", "ALIBABA_REGION")),
        ),
        AlibabaServiceSeam(
            name="rds_or_tablestore_memory",
            service="Alibaba Cloud RDS or Tablestore",
            purpose="Launch-day persistence upgrade seam for durable memory beyond local SQLite.",
            env_vars=("ALIBABA_MEMORY_BACKEND", "ALIBABA_REGION"),
            configured=_all_present(source, ("ALIBABA_MEMORY_BACKEND", "ALIBABA_REGION")),
        ),
    ]
    return seams


def offline_service_seam_count() -> int:
    return len([seam for seam in service_seams_from_env({}) if seam.mockable])


def _all_present(source: Mapping[str, str], names: tuple[str, ...]) -> bool:
    return all(bool(source.get(name, "").strip()) for name in names)
