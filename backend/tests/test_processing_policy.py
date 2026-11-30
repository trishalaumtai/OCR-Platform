from app.schemas.platform import ExpertOverrides, ExtractionGoal
from app.services.processing_policy import DEFAULT_GOAL, GOAL_POLICIES, goal_catalogue, resolve_options


def test_every_goal_has_a_policy():
    assert set(GOAL_POLICIES) == set(ExtractionGoal)


def test_policy_never_chooses_mode_or_engine():
    for goal in ExtractionGoal:
        options = resolve_options(goal)
        assert options.mode is None and options.engine is None


def test_only_accessible_goal_describes_pictures():
    assert {g for g in ExtractionGoal if resolve_options(g).describe_pictures} == {ExtractionGoal.accessible}


def test_overrides_apply_only_set_fields():
    options = resolve_options(ExtractionGoal.text_only, ExpertOverrides(engine="nemoretriever-ocr"))
    assert options.engine.value == "nemoretriever-ocr"
    assert options.mode is None and options.include_crops is False


def test_empty_overrides_change_nothing():
    assert resolve_options(ExtractionGoal.accessible, ExpertOverrides()) == resolve_options(ExtractionGoal.accessible)


def test_catalogue_is_plain_language():
    jargon = ("ocr", "engine", "layer", "nemotron", "crop", "latex")
    for info in goal_catalogue():
        text = f"{info.label} {info.description}".lower()
        assert not any(word in text for word in jargon), info.label
        assert info.export_formats


def test_default_goal():
    assert DEFAULT_GOAL is ExtractionGoal.editable_copy
