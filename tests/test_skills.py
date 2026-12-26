from app.genie.skills import get_skill, load_skills, render_skill, render_skill_index
from app.genie.subagents import load_skill


def test_skills_load_cleanly_without_regex():
    skills = load_skills()
    names = {s.name for s in skills}
    assert {
        "orchestrator",
        "catalog-search",
        "cart-and-edits",
        "meal-planning",
        "safety-and-allergens",
        "checkout-and-orders",
    } <= names
    assert all(s.description and s.body and s.role for s in skills)


def test_progressive_disclosure_skill_lookup():
    assert get_skill("catalog-search") is not None
    assert get_skill("CATALOG-SEARCH") is not None
    assert get_skill("missing-skill") is None

    rendered = render_skill("safety-and-allergens")
    assert "### Skill: safety-and-allergens" in rendered
    assert "Canonical 7 allergens" in rendered

    index = render_skill_index()
    assert "`orchestrator`" in index
    assert "`checkout-and-orders`" in index
    assert load_skill.name == "load_skill"
