import json
import re
import tempfile
from flask import jsonify, request
from thefuzz import fuzz
from pdfminer.high_level import extract_text
from PIL import Image

# ---------------- Utility Functions ----------------
def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.strip().lower())

def fuzzy_ratio(a, b):
    return fuzz.token_set_ratio(normalize(a), normalize(b)) / 100.0

def extract_text_from_file(file_path):
    if file_path.lower().endswith(".pdf"):
        text = extract_text(file_path)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines, text, "pdf"
    elif file_path.lower().endswith((".png", ".jpg", ".jpeg")):
        img = Image.open(file_path).convert("L")
        img = img.point(lambda x: 0 if x < 140 else 255, '1')
        try:
            import pytesseract
            text = pytesseract.image_to_string(img, config="--psm 6 -l eng")
        except Exception:
            text = ""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines, text, "image"
    else:
        raise ValueError("Unsupported file type. Use PDF or Image.")

def check_field(field_name, expected_value, lines, full_text, file_type,
                pdf_threshold=0.7, ocr_threshold=0.6):
    threshold = pdf_threshold if file_type == "pdf" else ocr_threshold
    full_norm = normalize(full_text)
    result = {"field": field_name, "expected": expected_value, "status": False, "details": ""}

    if not expected_value:
        result["details"] = "No expected value provided"
        return result

    if field_name == "GSTIN":
        score = fuzzy_ratio(expected_value, full_text)
        result["details"] = f"fuzzy score {score:.2f}"
        if score >= 0.8:
            result["status"] = True
        return result

    if field_name in ["Legal Name", "Trade Name", "Organisation Type", "Major Activity", "DIC Name"]:
        keywords = [w for w in expected_value.split() if len(w) > 3]
        matched = sum(1 for w in keywords if w.lower() in full_norm)
        coverage = matched / len(keywords) if keywords else 0
        result["details"] = f"keyword coverage {coverage:.0%}"
        if coverage >= 0.6:
            result["status"] = True
        return result

    if field_name == "Principal Place of Business":
        words = [w for w in re.split(r"[, ]+", expected_value) if w]
        matched_words = sum(1 for w in words if normalize(w) in full_norm)
        coverage = matched_words / len(words) if words else 0
        result["details"] = f"coverage {coverage:.0%}"
        if coverage >= threshold:
            result["status"] = True
        return result

    best_score = 0
    for line in lines:
        score = fuzzy_ratio(expected_value, line)
        if score > best_score:
            best_score = score
    score_full = fuzzy_ratio(expected_value, full_text)
    if score_full > best_score:
        best_score = score_full
    result["details"] = f"best fuzzy {best_score:.2f}"
    if best_score >= threshold:
        result["status"] = True
    return result

# ---------------- Serverless Handler ----------------
def handler(request):
    try:
        if request.method != "POST":
            return jsonify({"error": "Method not allowed"}), 405

        json_text = request.form.get("json_text")
        doc_file = request.files.get("doc_file")

        if not json_text or not doc_file:
            return jsonify({"error": "json_text and doc_file are required"}), 400

        data = json.loads(json_text)["msg"]

        # Save file temporarily
        with tempfile.NamedTemporaryFile(delete=False, suffix=doc_file.filename) as tmp:
            doc_file.save(tmp.name)
            temp_path = tmp.name

        lines, full_text, file_type = extract_text_from_file(temp_path)

        fields_to_check = {
            "GSTIN": data.get("GSTIN/ UIN", ""),
            "Legal Name": data.get("Legal Name of Business", ""),
            "Trade Name": data.get("Trade Name", ""),
            "Constitution": data.get("ConstitutionOfBusiness", ""),
            "Date of Registration": data.get("Date of registration", ""),
            "Type of Registration": data.get("Taxpayer Type", "")
        }

        results = []
        matched, total = 0, 0

        for field, expected in fields_to_check.items():
            total += 1
            res = check_field(field, expected, lines, full_text, file_type)
            if res["status"]:
                matched += 1
            results.append(res)

        for place in data.get("placeOfBusinessData", []):
            total += 1
            res = check_field("Principal Place of Business", place.get("address", ""), lines, full_text, file_type)
            if res["status"]:
                matched += 1
            results.append(res)

        response = {
            "matched": matched,
            "total": total,
            "verified": matched == total,
            "results": results
        }
        return jsonify(response)

    except Exception as e:
        return jsonify({"error": str(e)}), 500
