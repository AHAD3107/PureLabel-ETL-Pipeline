import re
import sqlite3
import pandas as pd
import pytesseract
from PIL import Image
from flask import Flask, render_template, request, Response
from pathlib import Path

app = Flask(__name__)

# IMPORTANT FOR WINDOWS: Point Python to the Tesseract engine
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# The Data Structure mapping additives to their health impact
ADDITIVE_DB = {
    "maltodextrin": "High-Glycemic Sugar (Spikes Insulin)",
    "dextrose": "High-Glycemic Sugar (Spikes Insulin)",
    "high fructose corn syrup": "Highly Processed Sugar",
    "palm oil": "Refined Saturated Fat",
    "partially hydrogenated soybean oil": "Trans Fat (Inflammatory)",
    "sucralose": "Artificial Sweetener (Gut Disruptor)",
    "canola oil": "Refined Seed Oil",
    "invert sugar": "Hidden Added Sugar"
}

# --- Dynamic fallback cache (CSV) ---
OFF_ADDITIVES_CSV_PATH = Path(__file__).with_name("off_additives_sample.csv")


def normalize_ingredient_name(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s\-]", " ", text.lower())).strip()


def load_off_additives_cache() -> dict:
    cache = dict(ADDITIVE_DB)
    if not OFF_ADDITIVES_CSV_PATH.exists():
        return cache
    try:
        df = pd.read_csv(OFF_ADDITIVES_CSV_PATH)
    except Exception:
        return cache

    cols = {c.lower().strip(): c for c in df.columns}
    name_col = cols.get("ingredient") or cols.get("name") or cols.get("additive") or cols.get("additive_name")
    info_col = cols.get("category") or cols.get("risk") or cols.get("impact") or cols.get("description")
    if not name_col or not info_col:
        return cache

    for _, row in df[[name_col, info_col]].dropna().iterrows():
        name = normalize_ingredient_name(str(row[name_col]))
        info = str(row[info_col]).strip()
        if name and info:
            cache[name] = info
    return cache


def append_off_additives_cache(ingredient_name: str, info: str) -> bool:
    ingredient_name = normalize_ingredient_name(ingredient_name)
    info = (info or "").strip()
    if not ingredient_name or not info:
        return False

    if OFF_ADDITIVES_CSV_PATH.exists():
        try:
            df = pd.read_csv(OFF_ADDITIVES_CSV_PATH)
        except Exception:
            df = pd.DataFrame(columns=["ingredient", "category"])

        cols = {c.lower().strip(): c for c in df.columns}
        name_col = cols.get("ingredient") or cols.get("name") or "ingredient"
        info_col = cols.get("category") or cols.get("risk") or cols.get("impact") or cols.get("description") or "category"

        if name_col not in df.columns:
            df[name_col] = pd.Series(dtype=str)
        if info_col not in df.columns:
            df[info_col] = pd.Series(dtype=str)

        existing = set(df[name_col].dropna().astype(str).map(normalize_ingredient_name).tolist())
        if ingredient_name in existing:
            return True

        df.loc[len(df)] = {name_col: ingredient_name, info_col: info}
        df.to_csv(OFF_ADDITIVES_CSV_PATH, index=False)
        return True

    df = pd.DataFrame([{"ingredient": ingredient_name, "category": info}])
    df.to_csv(OFF_ADDITIVES_CSV_PATH, index=False)
    return True


def fetch_external_ingredient_data(ingredient_name: str):
    """
    Internet fallback (3s timeout) for unknown ingredients.
    Returns dict with keys: category, source_label or None if not found/unavailable.
    """
    ingredient_name = normalize_ingredient_name(ingredient_name)
    if not ingredient_name:
        return None

    try:
        import requests  # type: ignore
    except Exception:
        return None

    title = ingredient_name.replace(" ", "_")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
    try:
        resp = requests.get(
            url,
            timeout=3,
            headers={"User-Agent": "PureLabelDemo/1.0 (+https://example.local)"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        extract = (data.get("extract") or "").strip()
        if not extract:
            return None
    except Exception:
        return None

    high_risk_markers = (
        "carcinogen",
        "carcinogenic",
        "toxic",
        "toxicity",
        "endocrine disrupt",
        "allerg",
        "hazard",
        "harmful",
        "mutagen",
    )
    category = "Safe (Info from Web Search)"
    lowered = extract.lower()
    if any(m in lowered for m in high_risk_markers):
        category = "High Risk (Info from Web Search)"

    return {"category": category, "source_label": "🌐 Found via Web Search"}


def extract_candidate_ingredients(raw_text: str) -> list[str]:
    if not raw_text:
        return []
    # Basic heuristic: split on commas/semicolons/newlines and keep short normalized tokens.
    parts = re.split(r"[,;\n\r]+", raw_text)
    out: list[str] = []
    for p in parts:
        n = normalize_ingredient_name(p)
        if 3 <= len(n) <= 60:
            out.append(n)
    # Preserve order while de-duping
    seen = set()
    deduped = []
    for n in out:
        if n not in seen:
            seen.add(n)
            deduped.append(n)
    return deduped


# In-memory cache (merged from hardcoded + CSV)
LOCAL_ADDITIVE_CACHE = load_off_additives_cache()

# Auto-Initialize the SQLite Database
def init_db():
    conn = sqlite3.connect('purelabel.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS scans 
                 (id INTEGER PRIMARY KEY, product_name TEXT, score INTEGER, found_additives TEXT)''')
    conn.commit()
    conn.close()

init_db()

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        raw_text = ""
        product_name = request.form.get('product_name', 'Unknown Product')
        
        # Check for image upload and run OCR
        if 'label_image' in request.files and request.files['label_image'].filename != '':
            image = Image.open(request.files['label_image'])
            raw_text = pytesseract.image_to_string(image)
        
        # Fallback to manual text paste
        if not raw_text:
            raw_text = request.form.get('ingredients', '')

        if not raw_text.strip():
            return render_template('index.html', error="Please upload an image or paste text.")

        # Data Transformation (Regex) - local cache first
        escaped_additives = map(re.escape, LOCAL_ADDITIVE_CACHE.keys())
        pattern = re.compile(r'\b(' + '|'.join(escaped_additives) + r')\b', re.IGNORECASE)
        
        found_items = set(match.group().lower() for match in pattern.finditer(raw_text))
        found_details = {item: LOCAL_ADDITIVE_CACHE[item] for item in found_items if item in LOCAL_ADDITIVE_CACHE}
        found_sources = {item: "local" for item in found_items}

        # Cache miss protocol: try internet fallback for unknown candidate ingredients
        for candidate in extract_candidate_ingredients(raw_text):
            if candidate in LOCAL_ADDITIVE_CACHE:
                continue
            external = fetch_external_ingredient_data(candidate)
            if not external:
                continue

            info = external.get("category") or ""
            if not info:
                continue

            if append_off_additives_cache(candidate, info):
                LOCAL_ADDITIVE_CACHE[candidate] = info
                found_details[candidate] = info
                found_sources[candidate] = "web"
        
        highlighted_text = pattern.sub(r'<span class="badge bg-danger text-wrap">\1</span>', raw_text)
        
        # Calculate Score
        penalty = len(found_items) * 20
        score = max(0, 100 - penalty)

        # Data Logging to SQLite
        conn = sqlite3.connect('purelabel.db')
        c = conn.cursor()
        c.execute("INSERT INTO scans (product_name, score, found_additives) VALUES (?, ?, ?)", 
                  (product_name, score, ", ".join(found_items)))
        conn.commit()
        conn.close()
        
        return render_template(
            'index.html', 
            highlighted_text=highlighted_text, 
            score=score, 
            found_details=found_details,
            found_sources=found_sources,
            product_name=product_name
        )
        
    return render_template('index.html')

# File Export Feature
@app.route('/export', methods=['POST'])
def export_report():
    score = request.form.get('score')
    product = request.form.get('product_name')
    details = request.form.get('details')
    
    content = f"--- PURELABEL SCAN REPORT ---\nProduct: {product}\nCleanliness Score: {score}%\n\nFlagged Ingredients:\n{details}\n"
    
    return Response(
        content, 
        mimetype="text/plain", 
        headers={"Content-Disposition": f"attachment;filename={product}_report.txt"}
    )

# Data Science Dashboard
@app.route('/analytics')
def analytics():
    conn = sqlite3.connect('purelabel.db')
    df = pd.read_sql_query("SELECT found_additives FROM scans WHERE found_additives != ''", conn)
    conn.close()

    labels, counts = [], []
    if not df.empty:
        # Pandas Data Aggregation
        all_additives = df['found_additives'].str.split(',').explode().str.strip()
        top_additives = all_additives.value_counts().head(5)
        labels = top_additives.index.tolist()
        counts = top_additives.values.tolist()

    return render_template('analytics.html', labels=labels, counts=counts)

if __name__ == '__main__':
    app.run(debug=True)