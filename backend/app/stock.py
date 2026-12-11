import io
import re
from collections.abc import Iterable

from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field, model_validator
from pypdf import PdfReader


HEADERS = (
    "sku",
    "brand",
    "category",
    "name",
    "description",
    "unit",
    "cost_price",
    "selling_price",
    "in_hand",
    "reserved",
    "sold",
    "reorder_level",
)


class StockItemIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    brand: str = Field(min_length=1, max_length=80)
    category: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    unit: str = Field(default="pieces", max_length=40)
    cost_price: float = Field(default=0, ge=0)
    selling_price: float = Field(default=0, ge=0)
    in_hand: int = Field(default=0, ge=0)
    reserved: int = Field(default=0, ge=0)
    sold: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=0, ge=0)
    active: bool = True

    @model_validator(mode="after")
    def validate_values(self):
        if self.reserved > self.in_hand:
            raise ValueError("Reserved quantity cannot exceed in-hand quantity")
        return self


class StockItemUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=80)
    brand: str | None = Field(default=None, min_length=1, max_length=80)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    unit: str | None = Field(default=None, max_length=40)
    cost_price: float | None = Field(default=None, ge=0)
    selling_price: float | None = Field(default=None, ge=0)
    in_hand: int | None = Field(default=None, ge=0)
    reserved: int | None = Field(default=None, ge=0)
    sold: int | None = Field(default=None, ge=0)
    reorder_level: int | None = Field(default=None, ge=0)
    active: bool | None = None


class StockImportError(ValueError):
    pass


def normalize_header(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _clean_text(value, field: str, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise StockImportError(f"{field} is required")
    return text


def _clean_number(value, field: str, *, integer: bool = False) -> int | float:
    if value is None or str(value).strip() == "":
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise StockImportError(f"{field} must be numeric") from error
    if number < 0:
        raise StockImportError(f"{field} cannot be negative")
    if integer and not number.is_integer():
        raise StockImportError(f"{field} must be a whole number")
    return int(number) if integer else number


def _row_to_payload(row: Iterable, headers: list[str], row_number: int) -> dict:
    values = dict(zip(headers, row))
    payload = {
        "sku": _clean_text(values.get("sku"), "sku", required=True),
        "brand": _clean_text(values.get("brand"), "brand", required=True),
        "category": _clean_text(values.get("category"), "category", required=True),
        "name": _clean_text(values.get("name"), "name", required=True),
        "description": _clean_text(values.get("description"), "description"),
        "unit": _clean_text(values.get("unit"), "unit") or "pieces",
        "cost_price": _clean_number(values.get("cost_price"), "cost_price"),
        "selling_price": _clean_number(values.get("selling_price"), "selling_price"),
        "in_hand": _clean_number(values.get("in_hand"), "in_hand", integer=True),
        "reserved": _clean_number(values.get("reserved"), "reserved", integer=True),
        "sold": _clean_number(values.get("sold"), "sold", integer=True),
        "reorder_level": _clean_number(
            values.get("reorder_level"), "reorder_level", integer=True
        ),
        "active": True,
    }
    try:
        item = StockItemIn.model_validate(payload)
    except ValueError as error:
        raise StockImportError(f"Row {row_number}: {error}") from error
    return item.model_dump()


def _validate_headers(headers: list[str]) -> None:
    missing = [header for header in ("sku", "brand", "category", "name") if header not in headers]
    if missing:
        raise StockImportError(f"Missing required columns: {', '.join(missing)}")


def parse_excel(content: bytes) -> list[dict]:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as error:
        raise StockImportError("The Excel file could not be read") from error
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        raise StockImportError("The Excel file is empty")
    headers = [normalize_header(value) for value in rows[0]]
    _validate_headers(headers)
    parsed = [_row_to_payload(row, headers, index) for index, row in enumerate(rows[1:], 2) if any(row)]
    if not parsed:
        raise StockImportError("The Excel file contains no stock rows")
    return parsed


def parse_pdf(content: bytes) -> list[dict]:
    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as error:
        raise StockImportError("The PDF file could not be read") from error
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header_index = next(
        (
            index
            for index, line in enumerate(lines)
            if "sku" in normalize_header(line) and "brand" in normalize_header(line)
        ),
        None,
    )
    if header_index is None:
        raise StockImportError(
            "PDF must contain a table header with sku, brand, category and name columns"
        )
    header_line = lines[header_index]
    delimiter = "\t" if "\t" in header_line else "|" if "|" in header_line else None
    if delimiter is None:
        raise StockImportError("PDF table rows must be separated with tabs or |")
    headers = [normalize_header(value) for value in header_line.split(delimiter)]
    _validate_headers(headers)
    parsed = []
    for index, line in enumerate(lines[header_index + 1:], header_index + 2):
        if line.lower().startswith("page "):
            continue
        values = [value.strip() for value in line.split(delimiter)]
        if not any(values):
            continue
        if len(values) != len(headers):
            raise StockImportError(f"Row {index}: column count does not match the header")
        parsed.append(_row_to_payload(values, headers, index))
    if not parsed:
        raise StockImportError("The PDF contains no stock rows")
    return parsed


def parse_stock_file(filename: str, content: bytes) -> list[dict]:
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if extension in {"xlsx", "xlsm"}:
        return parse_excel(content)
    if extension == "pdf":
        return parse_pdf(content)
    raise StockImportError("Only .xlsx and .pdf stock files are supported")


def build_stock_workbook(items: Iterable[dict]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stock"
    sheet.append(HEADERS)
    for item in items:
        sheet.append([item.get(header) for header in HEADERS])
    for column in sheet.columns:
        column_letter = column[0].column_letter
        sheet.column_dimensions[column_letter].width = min(
            max(len(str(cell.value or "")) for cell in column) + 2,
            36,
        )
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
