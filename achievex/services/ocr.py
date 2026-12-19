import re
from datetime import datetime
from io import BytesIO

import pymupdf
import pytesseract
from PIL import Image, ImageOps

CATEGORIES = (
    "Certification",
    "Internship",
    "Hackathon",
    "Workshop",
    "Course",
    "Competition",
    "Event",
    "Other",
)

CATEGORY_HINTS = {
    "Certification": ("certification", "certified", "certificate"),
    "Internship": ("intern", "internship"),
    "Hackathon": ("hackathon", "hack"),
    "Workshop": ("workshop", "bootcamp"),
    "Course": ("course", "learning", "completion"),
    "Competition": ("competition", "contest", "winner", "finalist"),
    "Event": ("summit", "conference", "event", "participation"),
}


def _read_image(image):
    image = ImageOps.exif_transpose(image).convert("RGB")
    return pytesseract.image_to_string(image, timeout=15)


def extract_text(file_stream, file_format, tesseract_cmd=None):
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    file_stream.seek(0)
    if file_format == "pdf":
        text_parts = []
        with pymupdf.open(stream=file_stream.read(), filetype="pdf") as document:
            for page_number in range(min(document.page_count, 5)):
                page = document.load_page(page_number)
                page_text = page.get_text("text").strip()
                if len(page_text) < 30:
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                    image = Image.open(BytesIO(pixmap.tobytes("png")))
                    page_text = _read_image(image)
                text_parts.append(page_text)
        return "\n".join(text_parts).strip()
    with Image.open(file_stream) as image:
        image.verify()
    file_stream.seek(0)
    with Image.open(file_stream) as image:
        return _read_image(image).strip()


def guess_category(text):
    normalized = text.casefold()
    for category, hints in CATEGORY_HINTS.items():
        if any(hint in normalized for hint in hints):
            return category
    return "Other"


def _guess_title(text, filename):
    lines = [re.sub(r"\s+", " ", line).strip(" .:-") for line in text.splitlines()]
    ignored = ("certificate", "this is to certify", "awarded to", "presented to")
    candidates = [
        line
        for line in lines
        if 5 <= len(line) <= 120 and not any(word in line.casefold() for word in ignored)
    ]
    return candidates[0] if candidates else filename.rsplit(".", 1)[0].replace("_", " ")


def _guess_organization(text):
    pattern = re.compile(
        r"(?:issued by|awarded by|presented by|organized by)\s*[:\-]?\s*([^\n]{2,100})",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    return match.group(1).strip(" .,:-") if match else ""


def _guess_student_name(text):
    match = re.search(
        r"(?:awarded to|presented to|certifies that|certify that|this is to certify that)\s*[:\-]?\s*([^\n]{2,100})",
        text,
        re.IGNORECASE,
    )
    if not match:
        return ""
    name = re.split(
        r"\s+(?:has|for|in recognition|who|successfully)\b",
        match.group(1),
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return name.strip(" .,:-")


def _guess_skills(text):
    skills = []
    section = re.search(r"(?:skills|key skills|technologies)\s*[:\-]\s*([^\n]{2,200})", text, re.IGNORECASE)
    if section:
        skills.extend(re.split(r"[,;|•]", section.group(1)))
    known_skills = (
        "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "SQL",
        "Web Development", "Machine Learning", "Data Science", "Cloud",
        "Cybersecurity", "Leadership", "Communication", "Teamwork",
    )
    normalized_text = text.casefold()
    skills.extend(skill for skill in known_skills if skill.casefold() in normalized_text)
    result = []
    seen = set()
    for skill in skills:
        skill = re.sub(r"\s+", " ", skill).strip(" .,:-")
        if skill and len(skill) <= 32 and skill.casefold() not in seen:
            seen.add(skill.casefold())
            result.append(skill)
        if len(result) == 12:
            break
    return result


def _guess_date(text):
    patterns = (
        r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b",
        r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b",
        r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        value = match.group(1)
        for date_format in (
            "%m/%d/%Y",
            "%d/%m/%Y",
            "%m-%d-%Y",
            "%d-%m-%Y",
            "%B %d, %Y",
            "%B %d %Y",
            "%b %d, %Y",
            "%b %d %Y",
            "%d %B %Y",
            "%d %b %Y",
            "%m/%d/%y",
            "%d/%m/%y",
        ):
            try:
                return datetime.strptime(value, date_format).date().isoformat()
            except ValueError:
                continue
    return ""


def _guess_certificate_id(text):
    match = re.search(
        r"(?:certificate|credential|serial)\s*(?:id|no\.?|number|#)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-_/]{3,})",
        text,
        re.IGNORECASE,
    )
    return match.group(1).rstrip(".,;") if match else ""


def extract_metadata(text, filename, student_name=""):
    return {
        "title": _guess_title(text, filename),
        "student_name": _guess_student_name(text) or student_name,
        "organization": _guess_organization(text),
        "issue_date": _guess_date(text),
        "certificate_id": _guess_certificate_id(text),
        "skills": _guess_skills(text),
        "category": guess_category(text),
    }
