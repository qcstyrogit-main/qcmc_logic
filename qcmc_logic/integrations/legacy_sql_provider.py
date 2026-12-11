"""Isolated read-only FreeTDS worker using the existing legacy-sql profile."""
import configparser
import json
import os
from pathlib import Path
import sys

JO_SQL = {
    "FG": """SELECT TOP (30) RTRIM(cJONO), RTRIM(cProdCode), RTRIM(cProdDesc),
    RTRIM(cMachCode), nJOQty, RTRIM(cStatus), dJODate FROM MRP.dbo.T_JOFG
    WHERE cCompanycode=? AND cJONO LIKE ? ORDER BY dJODate DESC, cJONO DESC""",
    "ROLL": """SELECT TOP (30) RTRIM(cJONO), RTRIM(cRollCode), '',
    RTRIM(cmachcode), nJOQty, RTRIM(cStatus), dJOdate FROM MRP.dbo.T_JORoll
    WHERE cCompanycode=? AND cJONO LIKE ? ORDER BY dJOdate DESC, cJONO DESC""",
}

OWNER_SQL = """SELECT cCompanycode FROM MRP.dbo.T_JOFG WHERE cJONO=?
                       UNION ALL SELECT cCompanycode FROM MRP.dbo.T_JORoll WHERE cJONO=?"""
PC_SQL = """SELECT DISTINCT TOP (50) RTRIM(PCno), RTRIM(cprodcode),
                     RTRIM(machine), pcDate, RTRIM(shift), RTRIM(Location)
                     FROM MRP.dbo.V_PCJO WHERE CJONO=? AND PCno LIKE ?
                     ORDER BY pcDate DESC, RTRIM(PCno) DESC"""
QUERIES = {**JO_SQL, 'OWNERS': OWNER_SQL, 'PC': PC_SQL}
# SQL Server 2008 compatible pagination; filters are applied before row numbering.
for source, sql in JO_SQL.items():
    body = sql.replace("SELECT TOP (30)", "SELECT").split(" ORDER BY ")[0]
    body = body.replace("WHERE cCompanycode=?", "WHERE cStatus='ACTIVE' AND cCompanycode=?")
    # Derived table column names are explicit, including the empty roll description.
    QUERIES[source + "_ACTIVE"] = (
        "WITH matched AS (" + body + "), numbered AS (SELECT *, "
        "ROW_NUMBER() OVER (ORDER BY jo_date DESC, jo DESC) AS rn FROM matched) "
        "SELECT jo,item,description,machine,qty,status,jo_date FROM numbered "
        "WHERE rn > ? AND rn <= ? ORDER BY rn"
    ).replace("WITH matched AS (", "WITH matched(jo,item,description,machine,qty,status,jo_date) AS (")

for source, table in (("FG", "T_JOFG"), ("ROLL", "T_JORoll")):
    # V_PCJO has no company column; exclude ambiguous JO ownership across both tables.
    eligible = (
        " FROM MRP.dbo.V_PCJO v WHERE v.pcDate >= CONVERT(datetime,?,112) "
        "AND v.pcDate < DATEADD(day,1,CONVERT(datetime,?,112)) "
        "AND RTRIM(v.PCno) LIKE ? AND EXISTS (SELECT 1 FROM MRP.dbo." + table +
        " j WHERE j.cJONO=v.CJONO AND j.cCompanycode=?) "
        "AND (SELECT COUNT(*) FROM (SELECT cJONO FROM MRP.dbo.T_JOFG "
        "UNION ALL SELECT cJONO FROM MRP.dbo.T_JORoll) o WHERE o.cJONO=v.CJONO)=1"
    )
    QUERIES[source + "_PC_DAY"] = (
        "WITH forms AS (SELECT DISTINCT RTRIM(v.PCno) AS pc,RTRIM(v.machine) AS machine,"
        "RTRIM(v.shift) AS shift,RTRIM(v.Location) AS location,RTRIM(v.CJONO) AS jo,"
        "RTRIM(v.cprodcode) AS item,RTRIM(v.cproddesc) AS description" + eligible +
        "), numbered AS (SELECT *,ROW_NUMBER() OVER (ORDER BY pc,jo,item,description,machine,shift,location) AS rn FROM forms) "
        "SELECT pc,machine,shift,location,jo,item,description FROM numbered WHERE rn > ? AND rn <= ? ORDER BY rn"
    )
    QUERIES[source + "_PC_JOS"] = (
        "WITH jobs AS (SELECT DISTINCT RTRIM(v.CJONO) AS jo,RTRIM(v.cprodcode) AS item,"
        "RTRIM(v.cproddesc) AS description,RTRIM(v.machine) AS machine" +
        eligible.replace("RTRIM(v.PCno) LIKE ?", "RTRIM(v.PCno) = ?") +
        "), numbered AS (SELECT *,ROW_NUMBER() OVER (ORDER BY jo,item,description,machine) AS rn FROM jobs) "
        "SELECT jo,item,description,machine FROM numbered WHERE rn > ? AND rn <= ? ORDER BY rn"
    )

JO_EXACT_SQL = {key: sql.replace('cJONO LIKE ?', 'cJONO = ?') for key, sql in JO_SQL.items()}

def select_query(key, args):
    # SQL Server Unicode LIKE can treat fixed-width CHAR padding as significant.
    # Exact JO lookup uses equality; prefix lookup retains LIKE with trailing %.
    if key in JO_EXACT_SQL and not args[1].endswith('%'):
        return JO_EXACT_SQL[key]
    return QUERIES[key]

def main():
    from legacy_sql_config import config_dir, ready
    if not ready():
        raise RuntimeError("Bench legacy SQL configuration missing or insecure")
    root = config_dir()
    os.environ["FREETDS"] = str(root / "freetds.conf")
    os.environ["FREETDSCONF"] = str(root / "freetds.conf")
    os.environ["GNUTLS_SYSTEM_PRIORITY_FILE"] = str(root / "sql2008.conf")
    import pyodbc
    from contextlib import closing
    cfg = configparser.ConfigParser(interpolation=None)
    with (root / "credentials.ini").open() as f:
        cfg.read_file(f)
    legacy = cfg["legacy"]
    def quote(v):
        return "{" + str(v).replace("}", "}}") + "}"
    values = {"DRIVER": legacy.get("driver", "FreeTDS"), "SERVERNAME": legacy["server_name"],
              "DATABASE": legacy["database"], "UID": legacy["user"], "PWD": legacy["password"]}
    request = json.load(sys.stdin)
    args = request["args"]
    # Only fixed application-owned SELECT statements; never expose this worker as an RPC.
    key = request["query"]
    expected = 6 if key.endswith(("_PC_DAY", "_PC_JOS")) else 4 if key.endswith("_ACTIVE") else 2
    if not isinstance(args, list) or len(args) != expected or any(
        not isinstance(a, str) or len(a) > 13 for a in args[:expected-2 if expected > 2 else expected]
    ) or (expected > 2 and (any(type(a) is not int for a in args[-2:]) or not 0 <= args[-2] < args[-1] <= 1000000 or args[-1]-args[-2] > 101)):
        raise ValueError("Invalid query")
    sql = select_query(request["query"], args)
    connstr = "".join(k + "=" + quote(v) + ";" for k,v in values.items())
    with closing(pyodbc.connect(connstr, autocommit=True, timeout=5)) as conn:
        conn.timeout = 8
        with closing(conn.cursor()) as cursor:
            cursor.execute(sql, args)
            print(json.dumps([list(row) for row in cursor.fetchmany(101)], default=str))

if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Never emit connection strings, credentials or raw driver errors.
        print("Legacy SQL worker failed", file=sys.stderr)
        sys.exit(1)