"""Industry profiles: everything industry-specific lives in profiles/<slug>.yaml, not in code."""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator

DEFAULT_WEIGHTS = {"sites": 0.30, "skill": 0.25, "size": 0.20, "fast_yes": 0.15, "contactability": 0.10}


class Profile(BaseModel):
    industry: str
    slug: str
    sub_types: dict[str, float]
    queries: list[str]
    localities: dict[str, list[str]]
    tasks: dict[str, list[str]]
    decision_titles: list[str]
    positive_keywords: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)
    angle: str
    voice_language: dict[str, str] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    default_techs_per_site: dict[str, int] = Field(default_factory=dict)
    type_words: dict[str, list[str]] = Field(default_factory=dict)  # extra words that identify a type, e.g. bike

    @field_validator("weights", mode="before")
    @classmethod
    def _fill_weights(cls, v):
        return {**DEFAULT_WEIGHTS, **(v or {})}


# Structured-output friendly shape (no free-form dict keys) used only for generation.
class _Weighted(BaseModel):
    name: str
    weight: float


class _CityLocalities(BaseModel):
    city: str
    localities: list[str]


class _SubTypeTasks(BaseModel):
    sub_type: str
    tasks: list[str]
    default_techs_per_site: int


class ProfileDraft(BaseModel):
    sub_types: list[_Weighted]
    queries: list[str]
    localities: list[_CityLocalities]
    tasks: list[_SubTypeTasks]
    decision_titles: list[str]
    positive_keywords: list[str]
    negative_keywords: list[str]
    angle: str


def slugify(industry: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", industry.lower()).strip("-")


def load_profile(industry: str, dir: str = "profiles") -> Profile | None:
    path = Path(dir) / f"{slugify(industry)}.yaml"
    if not path.exists():
        return None
    return Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def save_profile(p: Profile, dir: str = "profiles") -> Path:
    path = Path(dir) / f"{p.slug}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(p.model_dump(), sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


_SYSTEM = (
    "You design search profiles for finding real businesses in India where skilled, hands-on work "
    "(people using their hands and tools on real tasks) can be filmed from the worker's point of view. "
    "Desk work and simple picking/packing do not count."
)


def generate_profile(industry: str, cities: list[str], llm) -> Profile:
    prompt = f"""Industry: {industry}
Cities: {", ".join(cities)}

Return:
- sub_types: 5-10 kinds of business in this industry, weight 0-1 for how much skilled hands-on work each has.
- queries: 25-40 Google Maps search templates, each containing the literal placeholder {{locality}}.
- localities: for each city, 8-15 neighbourhoods/markets where these businesses cluster.
- tasks: for each sub-type, 2-4 concrete hands-on tasks we could film, and a typical number of hands-on workers per site.
- decision_titles: job titles of people who can say yes to a 1-2 day paid filming visit, most senior first.
- positive_keywords: words in a listing that signal skilled hands-on work.
- negative_keywords: words that signal a poor fit (wholesale, training institute, accessories only, etc.).
- angle: one sentence on why a business owner would say yes (they are paid for recorded hours; work continues as normal)."""
    d = llm.json(_SYSTEM, prompt, ProfileDraft)
    if isinstance(d, dict):
        d = ProfileDraft.model_validate(d)
    return Profile(
        industry=industry,
        slug=slugify(industry),
        sub_types={w.name: w.weight for w in d.sub_types},
        queries=[q for q in d.queries if "{locality}" in q],
        localities={c.city: c.localities for c in d.localities},
        tasks={t.sub_type: t.tasks for t in d.tasks},
        decision_titles=d.decision_titles,
        positive_keywords=d.positive_keywords,
        negative_keywords=d.negative_keywords,
        angle=d.angle,
        voice_language={c: "hi-IN" for c in cities},
        default_techs_per_site={t.sub_type: t.default_techs_per_site for t in d.tasks},
    )


def summarise_profile(p: Profile) -> str:
    lines = [f"Profile: {p.industry} ({p.slug})", "Sub-types:"]
    lines += [f"  - {k} (weight {v})" for k, v in p.sub_types.items()]
    lines.append(f"Search queries: {len(p.queries)}, e.g. {p.queries[0] if p.queries else '-'}")
    for city, locs in p.localities.items():
        lines.append(f"{city}: {', '.join(locs)}")
    lines.append(f"Decision-makers: {', '.join(p.decision_titles)}")
    lines.append(f"Avoid: {', '.join(p.negative_keywords) or '-'}")
    return "\n".join(lines)
