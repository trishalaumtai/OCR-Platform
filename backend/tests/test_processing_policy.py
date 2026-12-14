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


def test_goals_in_upload_page_order():
    assert [info.id.value for info in goal_catalogue()] == [
        "editable_copy", "text_only", "searchable_pdf", "tables"
    ]


def test_key_information_is_no_longer_offered_but_still_works():
    from app.services.processing_policy import GOAL_POLICIES, require_available_goal

    for removed in (ExtractionGoal.key_information, ExtractionGoal.accessible):
        assert removed not in [info.id for info in goal_catalogue()]
        require_available_goal(removed)  # stored jobs and API clients
    assert resolve_options(ExtractionGoal.accessible).describe_pictures is True
    assert GOAL_POLICIES[ExtractionGoal.key_information].result_view == "fields"


def test_every_goal_is_available():
    unavailable = [(info.id, info.unavailable_reason) for info in goal_catalogue() if not info.available]
    assert unavailable == []


def test_recommended_formats():
    formats = {info.id.value: info.export_formats for info in goal_catalogue()}
    assert formats == {
        "editable_copy": ["docx", "md", "html", "json"],
        "text_only": ["txt", "md", "docx"],
        "searchable_pdf": ["pdf"],
        "tables": ["xlsx", "csv", "json"],
    }


def test_new_goals_send_no_picture_work():
    for goal in (ExtractionGoal.searchable_pdf, ExtractionGoal.key_information):
        options = resolve_options(goal)
        assert options.describe_pictures is False and options.include_crops is False
