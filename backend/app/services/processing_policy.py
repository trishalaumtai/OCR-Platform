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
"""

from __future__ import annotations

from dataclasses import dataclass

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
    export_formats: tuple[ExportFormat, ...]


GOAL_POLICIES: dict[ExtractionGoal, GoalPolicy] = {
    ExtractionGoal.editable_copy: GoalPolicy(
        label="Editable copy",
        description="A document you can edit, keeping headings, tables, formulas and images.",
        describe_pictures=False,
        include_crops=True,
        result_view="document",
        export_formats=("docx", "md", "json"),
    ),
    ExtractionGoal.text_only: GoalPolicy(
        label="Just the text",
        description="Plain text to copy, paste or search. The fastest option.",
        describe_pictures=False,
        include_crops=False,
        result_view="text",
        export_formats=("txt", "docx"),
    ),
    ExtractionGoal.tables: GoalPolicy(
        label="Tables to a spreadsheet",
        description="Pull out the tables so you can work with them in Excel.",
        describe_pictures=False,
        include_crops=False,
        result_view="tables",
        export_formats=("xlsx", "csv"),
    ),
    ExtractionGoal.accessible: GoalPolicy(
        label="Accessible version",
        description="Everything in an editable copy, plus a written description of every image. Takes longer.",
        describe_pictures=True,
        include_crops=True,
        result_view="document",
        export_formats=("docx", "md"),
    ),
}

DEFAULT_GOAL = ExtractionGoal.editable_copy


def resolve_options(goal: ExtractionGoal, overrides: ExpertOverrides | None = None) -> ServiceOptions:
    """Options for the OCR service: the goal's policy, then any expert overrides on top."""
    policy = GOAL_POLICIES[goal]
    options = ServiceOptions(describe_pictures=policy.describe_pictures, include_crops=policy.include_crops)
    if overrides:
        options = options.model_copy(update=overrides.model_dump(exclude_none=True))
    return options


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
        )
        for goal, policy in GOAL_POLICIES.items()
    ]
