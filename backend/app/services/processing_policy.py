"""Turns what the client wants (an ExtractionGoal) into OCR service options.

This is the one place that decides how a document is processed. Clients never
see OCR terms such as "force OCR" or engine names.

What the policy deliberately does NOT decide: ``mode`` and ``engine``.
The OCR service's ``auto`` behaviour already chooses per page between the PDF's
own text and visual reading (and only trusts the PDF text where it agrees with the
model), and falls back to a second engine on failure. The service operator sets its
default mode from measured accuracy (ocr-service-main docs/CONTRACT.md §2.3), so the
platform leaves both unset and lets the service decide.

The goal only changes the two options that cost time or affect exports:
- ``describe_pictures``: a written description of each picture (~2 s per picture);
- ``include_crops``: picture images saved so exports can include them.
Everything else (text, headings, tables, formulas) is always extracted in one pass.

On top of the goal, the upload form offers two plain picture options (``PictureOptions``; not
expert overrides, so they work with EXPERT_MODE=false): "extract pictures" turns ``include_crops``
on and "describe pictures" turns ``describe_pictures`` on. They only ever turn options on, and the
searchable PDF goal (which never shows pictures) ignores them.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import PlatformError
from ..schemas.platform import (
    ExportFormat,
    ExpertOverrides,
    ExtractionGoal,
    GoalInfo,
    ResultView,
    ServiceOptions,
)


@dataclass(frozen=True)
class GoalPolicy:
    label: str
    description: str
    describe_pictures: bool
    include_crops: bool
    result_view: ResultView
    export_formats: tuple[ExportFormat, ...]  # recommended first
    available: bool = True
    # False: not offered on the upload page any more (GET /options leaves it out). The id stays
    # valid so stored jobs, and API clients that still send it, keep working.
    listed: bool = True
    unavailable_reason: str | None = None
    # Whether the upload form offers the picture options (extract / describe) for this goal.
    picture_options: bool = True


@dataclass(frozen=True)
class PictureOptions:
    """The user's picture choices at upload (``extract_pictures`` / ``describe_pictures`` form or
    batch fields). ``True`` turns the option on; ``False``/unset leaves the goal's choice."""

    extract_pictures: bool = False
    describe_pictures: bool = False

    @classmethod
    def from_values(cls, extract_pictures: bool | None, describe_pictures: bool | None) -> "PictureOptions":
        return cls(extract_pictures=extract_pictures is True, describe_pictures=describe_pictures is True)

    @classmethod
    def from_stored(cls, stored: object) -> "PictureOptions":
        """From a batch's (or job's) stored ``picture_options`` dict; anything malformed counts as unset."""
        if not isinstance(stored, dict):
            return cls()
        return cls.from_values(stored.get("extract_pictures"), stored.get("describe_pictures"))

    def is_empty(self) -> bool:
        return not (self.extract_pictures or self.describe_pictures)

    def stored(self) -> dict[str, bool]:
        return {"extract_pictures": self.extract_pictures, "describe_pictures": self.describe_pictures}


# In the order the upload page lists them. Ids are kept forever: stored jobs refer to them.
GOAL_POLICIES: dict[ExtractionGoal, GoalPolicy] = {
    ExtractionGoal.editable_copy: GoalPolicy(
        label="Editable document",
        description="Create a document you can edit, keeping headings, tables, formulas and images.",
        describe_pictures=False,
        include_crops=True,
        result_view="document",
        export_formats=("docx", "md", "html", "json"),
    ),
    ExtractionGoal.text_only: GoalPolicy(
        label="Just the text",
        description="Extract readable text to copy, paste or search without formatting.",
        describe_pictures=False,
        include_crops=False,
        result_view="text",
        export_formats=("txt", "md", "docx"),
    ),
    ExtractionGoal.searchable_pdf: GoalPolicy(
        label="Searchable PDF",
        description="Keep your document's original appearance while making its text searchable and selectable.",
        describe_pictures=False,
        include_crops=False,
        result_view="document",
        export_formats=("pdf",),
        # The original pages are kept as they are: pictures are never extracted or described.
        picture_options=False,
    ),
    ExtractionGoal.tables: GoalPolicy(
        label="Tables to a spreadsheet",
        description="Extract tables into spreadsheets for analysis, calculations and editing.",
        describe_pictures=False,
        include_crops=False,
        result_view="tables",
        export_formats=("xlsx", "csv", "json"),
    ),
    ExtractionGoal.key_information: GoalPolicy(
        label="Extract key information",
        description="Capture important details from invoices, receipts, forms and other documents.",
        describe_pictures=False,
        include_crops=False,
        # The review page opens on the key information found by services/fields/rules.py.
        result_view="fields",
        export_formats=("xlsx", "csv", "json"),
        # Removed from the upload page on 2026-12-14 (client decision). Key information is still
        # found on any document from the review page (POST /api/ocr/jobs/{id}/fields/extract).
        listed=False,
    ),
    ExtractionGoal.accessible: GoalPolicy(
        label="Screen-reader friendly",
        description="Create structured content with logical reading order, headings and meaningful image descriptions.",
        describe_pictures=True,
        include_crops=True,
        result_view="document",
        export_formats=("html", "docx"),
        # Removed from the upload page on 2026-12-14 (client decision): it only differed from
        # Editable document by describing pictures, which "Describe pictures in words" now does for
        # any goal. Every export already has the accessible structure, whatever the goal.
        listed=False,
    ),
}

DEFAULT_GOAL = ExtractionGoal.editable_copy


def resolve_options(
    goal: ExtractionGoal,
    overrides: ExpertOverrides | None = None,
    pictures: PictureOptions | None = None,
) -> ServiceOptions:
    """Options for the OCR service: the goal's policy, then any expert overrides on top, then the
    user's picture options (which can only turn options on, and are ignored where the goal does not
    offer them)."""
    policy = GOAL_POLICIES[goal]
    options = ServiceOptions(describe_pictures=policy.describe_pictures, include_crops=policy.include_crops)
    if overrides:
        options = options.model_copy(update=overrides.model_dump(exclude_none=True))
    if pictures and policy.picture_options:
        update = {}
        if pictures.extract_pictures:
            update["include_crops"] = True
        if pictures.describe_pictures:
            update["describe_pictures"] = True
        options = options.model_copy(update=update)
    return options


def require_available_goal(goal: ExtractionGoal) -> None:
    """422 ``goal_unavailable`` for a goal that is listed but cannot be used yet."""
    policy = GOAL_POLICIES[goal]
    if not policy.available:
        raise PlatformError(
            422,
            "goal_unavailable",
            "This option is not available yet. Please choose another goal.",
            details={"goal": goal.value, "reason": policy.unavailable_reason},
        )


def goal_catalogue() -> list[GoalInfo]:
    return [
        GoalInfo(
            id=goal,
            label=policy.label,
            description=policy.description,
            result_view=policy.result_view,
            export_formats=list(policy.export_formats),
            describe_pictures=policy.describe_pictures,
            include_crops=policy.include_crops,
            picture_options=policy.picture_options,
            available=policy.available,
            unavailable_reason=policy.unavailable_reason,
        )
        for goal, policy in GOAL_POLICIES.items()
        if policy.listed
    ]
