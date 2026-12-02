from dataclasses import dataclass
from functools import lru_cache
import logging
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool
import yaml

from ..schemas import ArchiveFormat, Identifier, Text


SkillRole = Literal["analysis", "translation", "archive"]
SkillSource = Literal["builtin", "custom"]
ROLES: tuple[SkillRole, ...] = ("analysis", "translation", "archive")
BUILTINS = Path(__file__).resolve().parents[3] / "skills"
logger = logging.getLogger(__name__)


class SkillInfo(BaseModel):
    id: Identifier
    name: Text
    label: Text
    label_en: Text
    role: SkillRole
    formats: list[ArchiveFormat] = Field(default_factory=list)
    description: Text
    description_en: Text
    is_default: StrictBool = False
    source: SkillSource


@dataclass(frozen=True)
class Skill:
    info: SkillInfo
    instruction: str


@lru_cache(maxsize=128)
def parse_skill(skill_id: str, source: SkillSource, text: str) -> Skill:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("Missing YAML frontmatter")
    end = lines.index("---", 1)
    metadata = yaml.safe_load("\n".join(lines[1:end]))
    instruction = "\n".join(lines[end + 1:]).strip()
    if not isinstance(metadata, dict) or not instruction:
        raise ValueError("Expected skill metadata and instructions")
    for field in ("label", "description"):
        metadata.setdefault(f"{field}_en", metadata.get(field))
    info = SkillInfo.model_validate({**metadata, "id": skill_id, "source": source,
                                     "is_default": metadata.get("default", False)})
    return Skill(info, instruction)


def read_skills(directory: Path, source: SkillSource):
    root = directory.resolve()
    for path in sorted(directory.glob("*/SKILL.md")):
        try:
            if not path.resolve().is_relative_to(root) or not path.is_file():
                continue
            # Re-read the file so edits, atomic replacements and removals take effect immediately.
            yield parse_skill(path.parent.name, source, path.read_text(encoding="utf-8-sig"))
        except (OSError, RuntimeError, ValueError, yaml.YAMLError):
            logger.warning("Skipping invalid %s skill %s", source, path.parent.name)


class SkillRegistry:
    def __init__(self, directory: Path):
        self.directory = directory

    def _entries(self):
        entries: dict[SkillRole, dict[str, Skill]] = {role: {} for role in ROLES}
        defaults: dict[SkillRole, str] = {}
        for skill in read_skills(BUILTINS, "builtin"):
            info = skill.info
            entries[info.role][info.id] = skill
            if info.is_default:
                defaults.setdefault(info.role, info.id)

        custom_defaults: dict[SkillRole, str] = {}
        for skill in read_skills(self.directory, "custom"):
            info = skill.info
            entries[info.role][info.id] = skill
            if info.is_default:
                custom_defaults.setdefault(info.role, info.id)
        defaults.update(custom_defaults)
        for role, skills in entries.items():
            if skills:
                defaults.setdefault(role, min(skills))
        return entries, defaults

    def catalog(self) -> dict[SkillRole, list[SkillInfo]]:
        entries, defaults = self._entries()
        catalog = {}
        for role, skills in entries.items():
            default = defaults.get(role)
            ordered = sorted(skills, key=lambda skill_id: (skill_id != default, skill_id))
            catalog[role] = [skills[skill_id].info.model_copy(update={"is_default": skill_id == default})
                             for skill_id in ordered]
        return catalog

    def resolve(self, role: SkillRole, preferred: str | None, override: str | None = None,
                *, fmt: str | None = None) -> str:
        entries, defaults = self._entries()
        skills = entries[role]
        if override is not None:
            if override not in skills:
                raise HTTPException(422, f"Skill '{override}' is unavailable for role '{role}'.")
            return skills[override].instruction
        selected = skills.get(preferred or "")
        if role == "archive" and fmt is not None:
            if selected and (not selected.info.formats or fmt in selected.info.formats):
                return selected.instruction
            compatible = (s for s in skills.values() if fmt in s.info.formats or not s.info.formats)
            selected = min(compatible, key=lambda s: (
                not s.info.formats, s.info.source != "custom", not s.info.is_default, s.info.id,
            ), default=None)
        else:
            selected = selected or skills.get(defaults.get(role, ""))
        return selected.instruction if selected else ""
