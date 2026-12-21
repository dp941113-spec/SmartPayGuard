"""Extract transaction rows from text-based account statement PDFs."""
import io
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader

DATE_PATTERN = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|"
    r"\d{1,2}[A-Za-z]{3,9}\d{2,4}|"
    r"\d{1,2}[-/ ]+[A-Za-z]{3,9}[-/ ]+\d{2,4})"
)
MONEY_PATTERN = re.compile(r"(?<![A-Za-z0-9])\(?-?\d[\d,]*\.\d{2}\)?(?![A-Za-z0-9])")
DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%Y",
    "%d.%m.%y",
    "%d-%b-%y",
    "%d %b %y",
    "%d%b%Y",
    "%d%b%y",
)


class StatementOCRError(ValueError):
    """Raised when scanned statement pages cannot be OCR-processed locally."""


def _parse_date(value: str) -> str | None:
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), date_format).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_hsbc_ocr_data(
    data: dict[str, list[Any]],
    page_width: int,
    account_id: str,
    previous_balance: float | None = None,
    current_date: str | None = None,
) -> tuple[list[dict[str, Any]], float | None, str | None]:
    words_on_page: list[tuple[int, int, str]] = []
    for index, text in enumerate(data.get("text", [])):
        text = str(text).strip()
        if not text:
            continue
        center_x = int(data["left"][index]) + int(data["width"][index]) // 2
        center_y = int(data["top"][index]) + int(data["height"][index]) // 2
        words_on_page.append((center_y, center_x, text))

    ordered_lines: list[tuple[int, list[tuple[int, str]]]] = []
    for center_y, center_x, text in sorted(words_on_page):
        if not ordered_lines or center_y - ordered_lines[-1][0] > 20:
            ordered_lines.append((center_y, []))
        ordered_lines[-1][1].append((center_x, text))
    for _, positioned_words in ordered_lines:
        positioned_words.sort()

    transactions: list[dict[str, Any]] = []
    description_lines: list[str] = []
    page_width = max(page_width, 1)

    for _top, positioned_words in ordered_lines:
        words = [word for _, word in positioned_words]
        line = " ".join(words)
        date = next(
            (
                parsed
                for center_x, word in positioned_words
                if center_x < page_width * 0.18
                and (match := DATE_PATTERN.search(word))
                and (parsed := _parse_date(match.group("date")))
            ),
            None,
        )
        if date:
            current_date = date

        deposits: list[float] = []
        withdrawals: list[float] = []
        balances: list[float] = []
        description_words: list[str] = []
        for center_x, word in positioned_words:
            amount_match = MONEY_PATTERN.search(word.replace(" ", ""))
            if not amount_match:
                if page_width * 0.18 <= center_x < page_width * 0.55:
                    description_words.append(word)
                continue
            try:
                value = abs(float(amount_match.group().strip("()").replace(",", "")))
            except ValueError:
                continue
            relative_x = center_x / page_width
            if 0.53 <= relative_x < 0.68:
                deposits.append(value)
            elif 0.68 <= relative_x < 0.85:
                withdrawals.append(value)
            elif relative_x >= 0.85:
                balances.append(value)
            elif relative_x >= 0.18:
                description_words.append(word)

        description = " ".join(description_words).strip()
        if description:
            description_lines.append(description)
        lowered_line = line.lower()
        if (
            "transaction details" in lowered_line
            and "date" in lowered_line
            and ("withdrawal" in lowered_line or "deposit" in lowered_line)
        ):
            description_lines.clear()
            continue
        if "balance brought forward" in lowered_line or "opening balance" in lowered_line:
            if balances:
                previous_balance = balances[-1]
            description_lines.clear()
            continue
        if (
            "closing balance" in lowered_line
            or "balance carried forward" in lowered_line
            or "transaction turnover" in lowered_line
            or "transaction count" in lowered_line
        ):
            description_lines.clear()
            continue

        amount = sum(deposits) + sum(withdrawals)
        if not balances or amount <= 0 or current_date is None:
            continue

        new_balance = balances[-1]
        withdrawal = sum(withdrawals)
        deposit = sum(deposits)
        description = " ".join(description_lines).strip() or "Statement transaction"
        transaction_type = (
            "TRANSFER"
            if any(keyword in description.upper() for keyword in ("UPI", "NEFT", "IMPS", "RTGS", "TRANSFER", "WIRE"))
            else "CASH_OUT"
            if withdrawal > 0
            else "PAYMENT"
        )
        old_balance = (
            previous_balance
            if previous_balance is not None
            else new_balance + withdrawal - deposit
        )
        transactions.append(
            {
                "step": len(transactions) + 1,
                "transaction_date": current_date,
                "description": description[:200],
                "type": transaction_type,
                "amount": amount,
                "nameOrig": account_id,
                "nameDest": description[:80],
                "oldbalanceOrg": old_balance,
                "newbalanceOrig": new_balance,
                "oldbalanceDest": 0,
                "newbalanceDest": 0,
            }
        )
        previous_balance = new_balance
        description_lines.clear()

    return transactions, previous_balance, current_date


def _money_values(line: str) -> list[float]:
    without_date = DATE_PATTERN.sub(" ", line)
    values = []
    for match in MONEY_PATTERN.finditer(without_date):
        raw_value = match.group().strip("()").replace(",", "")
        try:
            values.append(abs(float(raw_value)))
        except ValueError:
            continue
    return values


def _is_transaction_header(line: str) -> bool:
    normalized = line.lower()
    has_description = any(word in normalized for word in ("description", "particulars", "narration"))
    has_amount = any(word in normalized for word in ("amount", "withdrawal", "debit", "deposit", "credit"))
    has_balance = "balance" in normalized
    return "date" in normalized and has_description and (has_amount or has_balance)


def _is_amount_header(line: str) -> bool:
    normalized = line.lower()
    return (
        "date" in normalized
        and (
            "amount" in normalized
            or "withdrawal" in normalized
            or "debit" in normalized
            or "deposit" in normalized
            or "credit" in normalized
            or "balance" in normalized
        )
    )


def _description(lines: list[str]) -> str:
    parts = []
    for index, line in enumerate(lines):
        if index == 0:
            date_match = DATE_PATTERN.search(line)
            if date_match:
                line = f"{line[:date_match.start()]} {line[date_match.end():]}"
                line = re.sub(r"^\s*\d+\s*", "", line)
        line = MONEY_PATTERN.sub(" ", line)
        normalized = " ".join(line.split())
        if normalized:
            parts.append(normalized)
    return " ".join(parts)[:200]


def parse_statement_pages(pages: list[str], account_id: str) -> list[dict[str, Any]]:
    """Parse common date/description/debit/credit/balance statement tables."""
    transactions: list[dict[str, Any]] = []
    previous_balance: float | None = None

    for page in pages:
        lines = [line.strip() for line in page.splitlines()]
        header_indexes = [
            index
            for index, line in enumerate(lines)
            if _is_transaction_header(line) or _is_amount_header(line)
        ]
        if not header_indexes:
            header_indexes = [-1]
        for header_position, header_index in enumerate(header_indexes):
            end_index = header_indexes[header_position + 1] if header_position + 1 < len(header_indexes) else len(lines)
            table_lines = lines[header_index + 1:end_index] if header_index >= 0 else lines

            for line in table_lines:
                if "opening balance" in line.lower():
                    opening_values = _money_values(line)
                    if opening_values:
                        previous_balance = opening_values[-1]

            starts = [
                index
                for index, line in enumerate(table_lines)
                if (match := DATE_PATTERN.search(line)) and _parse_date(match.group("date"))
            ]
            for row_position, start in enumerate(starts):
                end = starts[row_position + 1] if row_position + 1 < len(starts) else len(table_lines)
                row_lines = table_lines[start:end]
                values_by_line = [_money_values(line) for line in row_lines]
                populated_lines = [values for values in values_by_line if values]
                if not populated_lines:
                    continue

                values = populated_lines[-1]
                if len(values) >= 3:
                    debit, credit, new_balance = values[-3:]
                    amount = debit + credit
                    outgoing = debit > 0 and credit == 0
                elif len(values) >= 2:
                    amount, new_balance = values[-2:]
                    outgoing = previous_balance is not None and new_balance < previous_balance
                elif len(values) == 1:
                    value = values[0]
                    if previous_balance is not None:
                        delta = abs(previous_balance - value)
                        if delta > 0:
                            amount = delta
                            new_balance = value
                            outgoing = value < previous_balance
                        else:
                            amount = value
                            new_balance = value
                            outgoing = False
                    else:
                        amount = value
                        new_balance = value
                        outgoing = False
                else:
                    continue

                date_match = DATE_PATTERN.search(row_lines[0])
                transaction_date = _parse_date(date_match.group("date")) if date_match else None
                if transaction_date is None or amount <= 0:
                    continue

                description = _description(row_lines)
                transfer_keywords = ("UPI", "NEFT", "IMPS", "RTGS", "TRANSFER", "WIRE")
                transaction_type = (
                    "TRANSFER"
                    if any(keyword in description.upper() for keyword in transfer_keywords)
                    else "CASH_OUT"
                    if outgoing
                    else "PAYMENT"
                )
                if previous_balance is None:
                    old_balance = new_balance + amount if outgoing else max(0, new_balance - amount)
                else:
                    old_balance = previous_balance

                transactions.append(
                    {
                        "step": len(transactions) + 1,
                        "transaction_date": transaction_date,
                        "description": description or "Statement transaction",
                        "type": transaction_type,
                        "amount": amount,
                        "nameOrig": account_id,
                        "nameDest": description[:80] or f"Transaction {len(transactions) + 1}",
                        "oldbalanceOrg": old_balance,
                        "newbalanceOrig": new_balance,
                        "oldbalanceDest": 0,
                        "newbalanceDest": 0,
                    }
                )
                previous_balance = new_balance

    return transactions


def parse_statement_pdf(content: bytes, account_id: str) -> list[dict[str, Any]]:
    reader = PdfReader(io.BytesIO(content))
    pages = [page.extract_text() or "" for page in reader.pages]
    transactions = parse_statement_pages(pages, account_id)
    if transactions:
        return transactions

    try:
        import pymupdf
        import pytesseract
        from PIL import Image
    except ImportError as error:
        raise StatementOCRError(
            "This scanned PDF needs local OCR support. Install PyMuPDF, Pillow, pytesseract, "
            "and the Tesseract OCR engine, then retry."
        ) from error

    configured_tesseract = os.environ.get("TESSERACT_CMD")
    tesseract_command = configured_tesseract or shutil.which("tesseract")
    if not tesseract_command:
        windows_default = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        if windows_default.is_file():
            tesseract_command = str(windows_default)
    if tesseract_command:
        pytesseract.pytesseract.tesseract_cmd = tesseract_command

    ocr_transactions: list[dict[str, Any]] = []
    previous_balance: float | None = None
    current_date: str | None = None
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
        for page in document:
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), alpha=False)
            image = Image.open(io.BytesIO(pixmap.tobytes("png")))
            ocr_data = pytesseract.image_to_data(
                image,
                output_type=pytesseract.Output.DICT,
                config="--psm 6",
            )
            page_transactions, previous_balance, current_date = _parse_hsbc_ocr_data(
                ocr_data,
                pixmap.width,
                account_id,
                previous_balance,
                current_date,
            )
            ocr_transactions.extend(page_transactions)
    except pytesseract.TesseractNotFoundError as error:
        raise StatementOCRError(
            "This scanned PDF needs the Tesseract OCR engine installed on the server. "
            "Install Tesseract and retry."
        ) from error
    except pytesseract.TesseractError as error:
        raise StatementOCRError(
            "Tesseract could not OCR this PDF. Verify the Tesseract installation and English language data."
        ) from error

    for index, transaction in enumerate(ocr_transactions, start=1):
        transaction["step"] = index
    return ocr_transactions
