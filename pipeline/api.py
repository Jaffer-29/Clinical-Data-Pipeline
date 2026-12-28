"""The count API. Start it with: uvicorn pipeline.api:app"""
from typing import Annotated, Self

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from pipeline.query import SMALLEST_GROUP, TooFew, count_patients, open_database

app = FastAPI(title="Private patient counts")

Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,20}$")]
DrugName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9 -]{1,60}$")]
Number = Annotated[float, Field(allow_inf_nan=False)]


class Filters(BaseModel):
    # "forbid" rejects unknown names, so a typo cannot silently return a different count.
    model_config = ConfigDict(extra="forbid")

    diagnosis: Code | None = Field(None, description="SNOMED code, such as 44054006")
    drug: DrugName | None = Field(None, description="Generic name, such as metformin")
    lab: Code | None = Field(None, description="LOINC code, such as 4548-4")
    lab_above: Number | None = Field(None, description="Result strictly above this value")
    lab_below: Number | None = Field(None, description="Result strictly below this value")

    @model_validator(mode="after")
    def check_combination(self) -> Self:
        if self.diagnosis is None and self.drug is None and self.lab is None:
            raise ValueError("Give at least one of: diagnosis, drug, lab")
        if self.lab is None and (self.lab_above is not None or self.lab_below is not None):
            raise ValueError("lab_above and lab_below need a lab code")
        return self


@app.get("/patients/count")
def patients_count(request: Request, filters: Annotated[Filters, Query()]) -> dict[str, int]:
    """Number of distinct patients matching all filters, or a refusal if there are fewer than 10."""
    if len(request.query_params.multi_items()) != len(request.query_params):
        # Without this check only the last copy would be used, answering a different question.
        raise HTTPException(422, "Give each filter only once")
    try:
        with open_database() as con:
            return {"patients": count_patients(con, **filters.model_dump())}
    except TooFew:
        raise HTTPException(403, f"Refused: fewer than {SMALLEST_GROUP} patients match, "
                                 "so the number is not shown.") from None
    except FileNotFoundError:
        raise HTTPException(503, "No private database yet. Run run.py first.") from None
