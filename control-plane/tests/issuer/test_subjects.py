"""Subjects as text: what the catalog server and its audit log see."""

from uuid import UUID

import pytest

from control_plane.issuer.subjects import (
    Access,
    CatalogSubject,
    ProjectSubject,
    parse_subject,
)

PROJECT = UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2d00")
WHO = UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2df4")


@pytest.mark.parametrize(
    ("subject", "text"),
    [
        (ProjectSubject(PROJECT, WHO, Access.READ), f"project:{PROJECT}:user:{WHO}:read"),
        (ProjectSubject(PROJECT, None, Access.READ), f"project:{PROJECT}:user:local:read"),
        (
            ProjectSubject(PROJECT, WHO, Access.READ, is_service_account=True),
            f"project:{PROJECT}:sa:{WHO}:read",
        ),
        (
            ProjectSubject(PROJECT, WHO, Access.WRITE, is_service_account=True),
            f"project:{PROJECT}:sa:{WHO}:write",
        ),
        (CatalogSubject(WHO, Access.READ), f"catalog:{WHO}:reader"),
        (CatalogSubject(WHO, Access.WRITE), f"catalog:{WHO}:writer"),
    ],
)
def test_a_subject_is_read_back_from_its_text(
    subject: CatalogSubject | ProjectSubject, text: str
) -> None:
    assert str(subject) == text
    assert parse_subject(text) == subject


@pytest.mark.parametrize(
    "text",
    [
        "ternakdata",
        f"user:{WHO}",
        f"catalog:{WHO}:read",
        "catalog:lab:reader",
        f"project:{PROJECT}:user:{WHO}",
        f"project:{PROJECT}:user:{WHO}:reader",
        f"project:{PROJECT}:group:{WHO}:read",
        f"project:{PROJECT}:sa:local:read",
        f"project:sales:user:{WHO}:read",
        f"project:{PROJECT}:user:{WHO}:read:write",
    ],
)
def test_any_other_text_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_subject(text)
