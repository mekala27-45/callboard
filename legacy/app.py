# app.py - shows the last morning report in the browser.  python app.py  then open localhost:5000

import csv

from flask import Flask

app = Flask(__name__)


@app.route("/")
def index():
    html = "<h1>Morning report</h1><table border=1 cellpadding=4>"
    for row in csv.reader(open("morning_report.csv")):
        html = html + "<tr>" + "".join("<td>" + cell + "</td>" for cell in row) + "</tr>"
    return html + "</table>"


if __name__ == "__main__":
    app.run(port=5000, debug=True)
