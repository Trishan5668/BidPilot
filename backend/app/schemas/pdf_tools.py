from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PDFPageRotation(BaseModel):
    page_number: int = Field(ge=1, le=500)
    degrees: Literal[0, 90, 180, 270]

    model_config = ConfigDict(extra="forbid")


class PDFMergeSourcePlan(BaseModel):
    file_index: int = Field(ge=0, le=9)
    page_ranges: str = Field(default="", max_length=500)
    rotations: list[PDFPageRotation] = Field(default_factory=list, max_length=500)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def reject_duplicate_rotations(self) -> "PDFMergeSourcePlan":
        page_numbers = [rotation.page_number for rotation in self.rotations]
        if len(set(page_numbers)) != len(page_numbers):
            raise ValueError("A page can have only one rotation value")
        return self


class PDFMergePlan(BaseModel):
    sources: list[PDFMergeSourcePlan] = Field(min_length=2, max_length=10)
    confirm_related_bundle: bool = False
    acknowledge_pdf_features: bool = False

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def require_unique_file_indexes(self) -> "PDFMergePlan":
        file_indexes = [source.file_index for source in self.sources]
        if len(set(file_indexes)) != len(file_indexes):
            raise ValueError("Each uploaded PDF must appear exactly once in the merge plan")
        return self


class PDFInspectionItem(BaseModel):
    file_index: int
    filename: str
    size_bytes: int
    status: Literal["ready", "error"]
    page_count: int | None = None
    interactive_field_count: int = 0
    signature_field_count: int = 0
    message: str | None = None


class PDFInspectionResponse(BaseModel):
    items: list[PDFInspectionItem]
