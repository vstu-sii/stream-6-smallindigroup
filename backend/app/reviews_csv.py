import csv
import io
from collections import Counter
from dataclasses import dataclass
from datetime import date

MAX_BYTES = 1024 * 1024
MAX_ROWS = 100
COLUMNS = {"platform", "product_id", "review_id", "rating", "text"}
PLATFORMS = {"wildberries", "ozon", "yandex_market"}


class CSVError(ValueError):
    pass


@dataclass
class ImportPreview:
    reviews: list[dict]
    errors: list[dict]

    def summary(self):
        counts = Counter((row["platform"], row["product_id"]) for row in self.reviews)
        return {
            "accepted": len(self.reviews),
            "rejected": len(self.errors),
            "errors": self.errors,
            "products": [
                {"platform": platform, "product_id": product, "review_count": count}
                for (platform, product), count in sorted(counts.items())
            ],
        }


def parse_reviews(content: bytes) -> ImportPreview:
    try:
        reader = csv.reader(
            io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True
        )
    except UnicodeError as exc:
        raise CSVError("Сохраните CSV в кодировке UTF-8.") from exc
    try:
        return read_rows(reader)
    except csv.Error as exc:
        raise CSVError(f"Некорректный CSV около строки {reader.line_num}.") from exc


def read_rows(reader) -> ImportPreview:
    header = [value.strip() for value in next(reader, [])]
    missing = COLUMNS.difference(header)
    if missing:
        raise CSVError(f"Добавьте столбцы: {', '.join(sorted(missing))}.")
    if "" in header or len(header) != len(set(header)):
        raise CSVError("Названия столбцов должны быть непустыми и уникальными.")

    preview = ImportPreview([], [])
    seen = set()
    line = reader.line_num + 1
    records = 0
    for fields in reader:
        if fields:
            records += 1
            if records > MAX_ROWS:
                raise CSVError(f"В файле может быть не больше {MAX_ROWS} отзывов.")
            if len(fields) != len(header):
                preview.errors.append(
                    {"line": line, "issues": ["Число полей отличается от заголовка."]}
                )
            else:
                review, issues = validate_row(
                    dict(zip(header, fields, strict=True)), seen
                )
                if issues:
                    preview.errors.append({"line": line, "issues": issues})
                else:
                    seen.add((review["platform"], review["review_id"]))
                    preview.reviews.append(review)
        line = reader.line_num + 1

    if records == 0:
        raise CSVError("В файле нет отзывов.")
    return preview


def validate_row(fields, seen):
    review = {key: fields[key].strip() for key in COLUMNS - {"text"}}
    review["text"] = fields["text"]
    published = fields.get("date", "").strip()
    issues = []
    if review["platform"] not in PLATFORMS:
        issues.append("Неизвестная площадка.")
    for key in ("product_id", "review_id"):
        if not 1 <= len(review[key]) <= 128:
            issues.append(f"{key} должен содержать от 1 до 128 символов.")
    if review["rating"] not in {"1", "2", "3", "4", "5"}:
        issues.append("Оценка должна быть целым числом от 1 до 5.")
    else:
        review["rating"] = int(review["rating"])
    if not review["text"].strip():
        issues.append("Текст отзыва пуст.")
    if any("\x00" in value for value in fields.values()):
        issues.append("В строке найден нулевой символ.")
    if published:
        try:
            if date.fromisoformat(published).isoformat() != published:
                raise ValueError
        except ValueError:
            issues.append("Дата должна иметь формат ГГГГ-ММ-ДД.")
    review["date"] = published or None
    if (review["platform"], review["review_id"]) in seen:
        issues.append("Повтор ID отзыва на той же площадке.")
    return review, issues
