import json
import re
from pdfminer.high_level import extract_text
from flask import Flask, request, jsonify
from flask_cors import CORS
from thefuzz import fuzz

app = Flask(__name__)
CORS(app)

def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.strip().lower())

def fuzzy_ratio(a, b):
    return fuzz.token_set_ratio(normalize(a), normalize(b)) / 100.0

def extract_text_from_pdf(file_path):
    text = extract_text(file_path)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines, text

def check_field(field_name, expected_value, lines, full_text, threshold=0.7):
    result = {"field": field_name, "expected": expected_value, "status": False, "details": ""}
    if not expected_value:
        result["details"] = "No expected value provided"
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

@app.route("/UDHYAM/verify", methods=["POST"])
def udyam_verify():
    try:
        json_text = request.form.get("json_text")
        doc_file = request.files.get("doc_file")

        if not json_text or not doc_file:
            return jsonify({"error": "json_text and doc_file are required"}), 400

        data = json.loads(json_text)["msg"]["udyamdata"]
        temp_path = f"/tmp/{doc_file.filename}"
        doc_file.save(temp_path)

        lines, full_text = extract_text_from_pdf(temp_path)

        fields_to_check = {
            "Legal Name": data.get("Name of Enterprise", ""),
            "Organisation Type": data.get("Organisation Type", ""),
            "Major Activity": data.get("Major Activity", ""),
            "DIC Name": data.get("DIC Name", ""),
            "Date of Commencement of Production/Business": data.get("Date of Commencement of Production/Business", ""),
            "Date of Incorporation": data.get("Date of Incorporation", ""),
            "Date of Udyam Registration": data.get("Date of Udyam Registration", "")
        }

        results = []
        matched, total = 0, 0

        for field, expected in fields_to_check.items():
            total += 1
            res = check_field(field, expected, lines, full_text)
            if res["status"]:
                matched += 1
            results.append(res)

        # Official address as Principal Place of Business
        official_address = data.get("Official address of Enterprise", {})
        address_str = ", ".join([
            official_address.get("Flat/Door/Block No", ""),
            official_address.get("Name of Premises/ Building", ""),
            official_address.get("Road/Street/Lane", ""),
            official_address.get("Village/Town", ""),
            official_address.get("City", ""),
            official_address.get("District", ""),
            official_address.get("State", ""),
            official_address.get("Pin", "")
        ])
        if address_str.strip():
            total += 1
            res = check_field("Principal Place of Business", address_str, lines, full_text)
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
