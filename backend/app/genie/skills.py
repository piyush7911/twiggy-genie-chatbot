"""Zero-regex Markdown skill loader for the Genie multi-agent system."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    role: str
    body: str


def _parse_skill(path: Path) -> Skill:
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---\n"):
        raise ValueError(f"Missing frontmatter in {path}")
    _, head, body = raw.split("---\n", 2)
    meta: dict[str, str] = {}
    for line in head.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("- ") or ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        meta[key.strip()] = val.strip()
    return Skill(
        name=meta.get("name") or path.parent.name,
        description=meta.get("description", ""),
        role=meta.get("role", ""),
        body=body.strip(),
    )


@lru_cache(maxsize=1)
def load_skills() -> tuple[Skill, ...]:
    """Load every SKILL.md bundle from the genie skills directory."""
    return tuple(_parse_skill(path) for path in sorted(SKILLS_DIR.glob("*/SKILL.md")))


def get_skill(name: str) -> Skill | None:
    """Return one skill by exact name (case-insensitive)."""
    target = name.strip().casefold()
    return next((s for s in load_skills() if s.name.casefold() == target), None)


def render_skill(name: str) -> str:
    """Return formatted markdown body for a single skill, or empty string if missing."""
    skill = get_skill(name)
    return f"### Skill: {skill.name}\n{skill.body}" if skill else ""


def render_skill_index() -> str:
    """Return compact skill directory for progressive on-demand loading."""
    return "\n".join(
        f"- `{s.name}` ({s.role or 'shared'}): {s.description}" for s in load_skills()
    )
