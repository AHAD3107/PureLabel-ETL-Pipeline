# 🌱 PureLabel: Automated Nutritional ETL Pipeline

An end-to-end Data Engineering pipeline designed to extract, transform, and analyze physical food ingredient labels to detect hidden, high-risk dietary additives. 

## 🏗️ System Architecture
* **Extraction (OCR):** Utilizes `PyTesseract` to ingest unstructured text from user-uploaded images of physical nutrition labels.
* **Transformation (NLP/Regex):** A Python-based regex engine cleans and normalizes the extracted tokens, cross-referencing them against an ingested dataset of regulatory food additives.
* **Dynamic Fallback (Self-Learning):** Implements a cache-miss protocol using the `requests` library to query the Wikipedia REST API (with strict timeouts) for unknown ingredients, dynamically enriching the local cache.
* **Loading & Persistence:** Logs historical scan data and scoring metrics into a relational `SQLite` database.
* **Analytics Layer:** Uses `Pandas` to pull SQL records and aggregate historical hazard distributions, visualized via a custom Bootstrap 5 / Chart.js dashboard.

## 🚀 Tech Stack
* **Backend:** Python, Flask, SQLite
* **Data Processing:** Pandas, Regular Expressions (re)
* **Computer Vision:** Tesseract OCR, Pillow (PIL)
* **Frontend:** HTML5, Bootstrap 5, Chart.js, Custom CSS (Organic Health UI)

## 🧠 Data Lineage
The system utilizes a subset of the **Open Food Facts** taxonomy and **EFSA/WHO** toxicological guidelines to assign scientific risk levels (e.g., High-Glycemic, Excitotoxin, Trans Fat) to extracted text, ensuring data authenticity.
