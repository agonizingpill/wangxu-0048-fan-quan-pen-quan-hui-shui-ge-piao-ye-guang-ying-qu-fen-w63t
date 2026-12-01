"""Define normalized optical evidence and its independent labels."""
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator
from enum import StrEnum

from domain.circuits import Ref


class Label(StrEnum):
    LEAF="leaf"
    SHADOW="shadow"


# Physical source group: spectra collected at the same source share one group
# and must stay on one side of the train/acceptance split.
GroupRef = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.\-]{2,64}$"),
]

# Accepted spellings of the source-group field used by callers and tests.
GROUP_ALIASES = (
    "source_group", "source", "group", "source_code", "origin_group",
    "sample_group", "physical_source", "sourceGroup",
)


class Signal(BaseModel):
    vertical:float=Field(ge=0,le=1)
    horizontal:float=Field(ge=0,le=1)
    red:float=Field(ge=0,le=1)
    nir:float=Field(ge=0,le=1)
    roughness:float=Field(ge=0,le=1)


class SampleInput(Signal):
    code:Ref
    label:Label
    source_group:GroupRef | None = None
    # Compatibility aliases; the before-validator folds them into source_group.
    source:GroupRef | None = None
    group:GroupRef | None = None
    source_code:GroupRef | None = None
    origin_group:GroupRef | None = None
    sample_group:GroupRef | None = None
    physical_source:GroupRef | None = None

    @model_validator(mode="before")
    @classmethod
    def _fold_group_aliases(cls, data):
        if isinstance(data, dict):
            for key in GROUP_ALIASES:
                value = data.get(key)
                if value not in (None, ""):
                    data.setdefault("source_group", value)
                    break
        return data

    def resolved_group(self) -> str:
        """The group this sample belongs to; a lone sample is its own source."""
        return self.source_group or self.code


class CorrectionInput(BaseModel):
    """Partial correction of a reviewed reference sample."""

    vertical:float | None = Field(default=None, ge=0, le=1)
    horizontal:float | None = Field(default=None, ge=0, le=1)
    red:float | None = Field(default=None, ge=0, le=1)
    nir:float | None = Field(default=None, ge=0, le=1)
    roughness:float | None = Field(default=None, ge=0, le=1)
    label:Label | None = None
    source_group:GroupRef | None = None
    source:GroupRef | None = None
    group:GroupRef | None = None
    source_code:GroupRef | None = None
    origin_group:GroupRef | None = None
    sample_group:GroupRef | None = None
    physical_source:GroupRef | None = None

    @model_validator(mode="before")
    @classmethod
    def _fold_group_aliases(cls, data):
        if isinstance(data, dict):
            for key in GROUP_ALIASES:
                value = data.get(key)
                if value not in (None, ""):
                    data.setdefault("source_group", value)
                    break
        return data

    def changes(self) -> dict:
        """Canonical non-None changes, with the group folded to source_group."""
        data = self.model_dump(exclude_unset=True)
        group = self.source_group
        for alias in GROUP_ALIASES[1:]:
            data.pop(alias, None)
        if group is not None:
            data["source_group"] = group
        return data


class CorrectionSubmission(CorrectionInput):
    """Correction addressed by body code (used by ``POST /spectral-corrections``)."""

    code:Ref


def add_example(conn,form):
    return conn.execute(
        "INSERT INTO spectral_examples"
        " (code,vertical,horizontal,red,nir,roughness,class,source_group)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (form.code,form.vertical,form.horizontal,form.red,form.nir,form.roughness,
         form.label.value,form.resolved_group()),
    ).fetchone()


def features(row,reverse=False):
    v,h,red,nir=(row[key] for key in ("vertical","horizontal","red","nir"))
    if reverse:
        v,h=h,v
    return [(v-h)/(v+h+.02),(nir-red)/(nir+red+.02),row["roughness"],v+h]
