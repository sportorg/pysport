from flask import Flask, render_template, jsonify
import csv
import os

app = Flask(__name__)
CSV_PATH = "hyrox.csv"

def read_csv():
    if not os.path.exists(CSV_PATH):
        return []
    with open(CSV_PATH, newline="", encoding="cp1251") as f:
   # with open(CSV_PATH, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        return {"headers": [], "data": []}
    return {"headers": rows[0], "data": rows[1:]}

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/data")
def data():
    return jsonify(read_csv())

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)