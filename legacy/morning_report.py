# morning_report.py
#
# Run this every morning after you download yesterday's statement from the portal.
#
#   python morning_report.py                           newest file in the statements folder
#   python morning_report.py somefile.csv              that file
#   python morning_report.py somefile.csv 2026-11-27   report for that day
#
# It loads the file into agency.db and prints the sales for yesterday.
# It also writes morning_report.csv for the sheet.

import csv
import datetime
import glob
import os
import sqlite3
import sys

STATEMENTS = "C:/Users/ops/Downloads/statements"   # where the portal download lands
PORTAL_TOKEN = "PASTE-TOKEN-HERE"                  # for when the download gets automated
DB = "agency.db"
SALES = ("new_subscription", "renewal", "tip", "paid_message", "paid_post")


def load(path):
    con = sqlite3.connect(DB)
    con.execute("create table if not exists sales (event_id text, creator text, kind text, "
                "gross real, fee real, net real, day text, loaded text)")
    n = 0
    for row in csv.reader(open(path)):
        try:
            if row[0].startswith("#") or row[0] == "event_id":
                continue
            when = datetime.datetime.fromisoformat(row[6])
            day = when.astimezone().strftime("%Y-%m-%d")
            con.execute("insert into sales values (?,?,?,?,?,?,?,?)",
                        (row[0], row[1], row[2], int(row[3]) / 100.0, int(row[4]) / 100.0,
                         int(row[5]) / 100.0, day, str(datetime.datetime.now())))
            n = n + 1
        except:
            pass
    con.commit()
    con.close()
    return n


def report(day):
    con = sqlite3.connect(DB)
    marks = ",".join("?" * len(SALES))
    rows = con.execute("select creator, count(*), sum(gross), sum(net) from sales "
                       "where day = ? and kind in (" + marks + ") "
                       "group by creator order by creator", (day,) + SALES).fetchall()
    out = open("morning_report.csv", "w")
    out.write("creator,sales,total,net\n")
    total = 0.0
    net = 0.0
    print("Morning report for " + day)
    for creator, count, gross, n in rows:
        cents = int(gross * 100)
        ncents = int(n * 100)
        print("%-10s %4d  $%d.%02d" % (creator, count, cents / 100, cents % 100))
        out.write("%s,%d,%d.%02d,%d.%02d\n" % (creator, count, cents / 100, cents % 100,
                                              ncents / 100, ncents % 100))
        total = total + gross
        net = net + n
    cents = int(total * 100)
    ncents = int(net * 100)
    print("TOTAL            $%d.%02d" % (cents / 100, cents % 100))
    out.write("TOTAL,,%d.%02d,%d.%02d\n" % (cents / 100, cents % 100, ncents / 100, ncents % 100))
    out.close()
    con.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        files = glob.glob(os.path.join(STATEMENTS, "*.csv"))
        files.sort()
        path = files[-1]
    if len(sys.argv) > 2:
        day = sys.argv[2]
    else:
        day = str(datetime.date.today() - datetime.timedelta(days=1))
    print("loaded %d rows from %s" % (load(path), os.path.basename(path)))
    report(day)
