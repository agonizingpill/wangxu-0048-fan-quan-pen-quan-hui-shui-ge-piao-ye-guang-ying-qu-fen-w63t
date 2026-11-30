"""Define normalized optical evidence and its independent labels."""
from enum import StrEnum
from pydantic import BaseModel,Field
from domain.circuits import Ref


class Label(StrEnum):
    LEAF="leaf"
    SHADOW="shadow"


class Signal(BaseModel):
    vertical:float=Field(ge=0,le=1)
    horizontal:float=Field(ge=0,le=1)
    red:float=Field(ge=0,le=1)
    nir:float=Field(ge=0,le=1)
    roughness:float=Field(ge=0,le=1)


class SampleInput(Signal):
    code:Ref
    label:Label


def add_example(conn,form):
    return conn.execute(
        "INSERT INTO spectral_examples VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (form.code,form.vertical,form.horizontal,form.red,form.nir,form.roughness,form.label.value),
    ).fetchone()


def features(row):
    v,h,red,nir=(row[key] for key in ("vertical","horizontal","red","nir"))
    return [(v-h)/(v+h+.02),(nir-red)/(nir+red+.02),row["roughness"],v+h]
