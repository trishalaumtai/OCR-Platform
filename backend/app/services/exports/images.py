"""Picture crops (batch "images" format): a ZIP of ``page-P-picture-N.png`` (page one-based, N the
picture's number on that page) plus ``descriptions.txt`` with each picture's caption, generated
description and any text read inside it. Pictures whose crop could not be fetched are listed in
descriptions.txt as unavailable. The labels in descriptions.txt are English or Malay."""

from __future__ import annotations

import zipfile
from typing import Any, Mapping

from .common import ExportUnavailable, Labels, clean_text, element_text, load_crop, picture_names


def write_images(result: Mapping[str, Any], crops: Mapping[str, bytes], out, language: str = "en") -> None:
    t = Labels(language)
    names = picture_names(result)
    files: list[tuple[str, bytes]] = []
    notes: list[str] = []
    for page in result.get("pages") or []:
        elements = page.get("elements") or []
        for index, element in enumerate(elements):
            if element.get("type") != "Picture":
                continue
            name = names[(page.get("page_number"), index)]
            crop = load_crop(crops, element.get("image_url"))
            lines = [name if crop else f"{name} {t('image_unavailable_short')}"]
            nxt = elements[index + 1] if index + 1 < len(elements) else None
            if nxt is not None and nxt.get("type") == "Caption" and element_text(nxt).strip():
                lines.append(f"{t('caption')}: {element_text(nxt).strip()}")
            description = clean_text(element.get("description")).strip()
            if description:
                lines.append(f"{t('image_description')}: {description}")
            text = element_text(element).strip()
            if text:
                lines.append(f"{t('text_in_image')}: {text}")
            notes.append("\n".join(lines))
            if crop:
                files.append((name, crop.png))
    if not files:
        raise ExportUnavailable("no_images")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files:
            archive.writestr(name, data)
        archive.writestr("descriptions.txt", ("\n\n".join(notes) + "\n").encode("utf-8"))
