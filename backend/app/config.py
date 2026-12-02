from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import HTTPException

from .schemas import Provider, Settings
from .services.skills import SkillRegistry, SkillRole

DATA_DIR = Path(os.environ.get("OPENXIV_DATA_DIR") or Path(__file__).resolve().parents[2] / "data").expanduser()


def masked(key: str) -> str:
    if not key:
        return ""
    return "sk-***" + (key[-4:] if len(key) > 4 else "")


def atomic_write(path: Path, data: bytes):
    """Create with mode 0600 and replace only after the entire write succeeds."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


class SettingsStore:
    def __init__(self, directory: Path):
        self.path = directory / "settings.json"
        self.skills = SkillRegistry(directory / "skills")

    @contextmanager
    def _writer(self):
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._writer():
            if self.path.exists():
                self.path.chmod(0o600)
            else:
                self._save(Settings())

    def read(self) -> Settings:
        return Settings.model_validate_json(self.path.read_bytes())

    def _save(self, settings):
        atomic_write(self.path, settings.model_dump_json(indent=2).encode())

    def update(self, settings: Settings):
        with self._writer():
            stored = {p.id: p for p in self.read().providers}
            for profile in settings.providers:
                if profile.provider_type != "openai":
                    profile.api_key = profile.api_key_origin = profile.base_url = ""
                    continue
                key = profile.api_key.strip()
                previous = stored.get(profile.id)
                profile.api_key_origin = profile.origin
                if not key or key.startswith("sk-***"):
                    key = previous.api_key if previous else ""
                    if previous:
                        profile.api_key_origin = previous.api_key_origin or previous.origin
                profile.api_key = key
            self._save(settings)
        return self.public(settings)

    @staticmethod
    def public(settings: Settings):
        result = settings.model_dump()
        for provider in result["providers"]:
            provider.pop("api_key_origin")
            key = provider["api_key"]
            provider.update(api_key=masked(key), has_api_key=bool(key))
        return result

    def resolve_skill(self, role: SkillRole, override: str | None = None, *, fmt: str | None = None) -> str:
        settings = self.read()
        return self.skills.resolve(role, getattr(settings, f"{role}_skill"), override, fmt=fmt)

    def resolve(self, role, override=None, *, vision=False) -> tuple[Provider, str]:
        settings = self.read()
        ref = override or getattr(settings, role)
        provider = next((p for p in settings.providers if ref and p.id == ref.provider_id), None)
        if not provider or ref.model not in provider.models:
            raise HTTPException(400, "请在设置中选择服务商及对应角色的模型。")
        if provider.provider_type == "openai" and not provider.api_key and not provider.is_loopback:
            raise HTTPException(400, "请在设置中配置服务商、有效 API Key 和对应角色的模型。")
        if provider.provider_type == "openai" and provider.api_key and not provider.key_matches_origin:
            raise HTTPException(400, "请在设置中为新的服务商地址重新输入 API Key。")
        if vision and not provider.supports_vision:
            raise HTTPException(400, "请在设置中选择支持图像输入的视觉模型。")
        return provider, ref.model
