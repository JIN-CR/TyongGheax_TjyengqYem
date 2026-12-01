"""將 run.py 生成的字條、聲母和韻母同步至 kuangxghyueenq 資料庫。"""

import json
from contextlib import closing
from getpass import getpass
from pathlib import Path

import pymysql


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE = "kuangxghyueenq"
# 每表第一欄為主鍵。符號以大小寫區分，例如 A 和 a 是不同的韻部。
SCHEMA = {
    "sjengmux": {
        "SJENGMUX_symbol": "CHAR(1) BINARY NOT NULL COMMENT '聲母符號'",
        "SJENGMUX": "CHAR(1) COMMENT '聲母'",
        "SJENGMUX_IPA": "CHAR(3) COMMENT '聲母IPA'",
        "SJENGMUX_ALPHABET": "VARCHAR(16) COMMENT '聲母拼音'",
    },
    "yonhmiuk": {
        "YONHMIUK_symbol": "CHAR(2) BINARY NOT NULL COMMENT '韻母符號'",
        "YONHMIUK": "VARCHAR(16) COMMENT '韻母'",
        "YONHMIUK_IPA": "VARCHAR(32) COMMENT '韻母IPA'",
        "YONHMIUK_ALPHABET": "VARCHAR(32) COMMENT '韻母拼音'",
    },
    "KuangxYonh": {
        "ID": "INT NOT NULL AUTO_INCREMENT COMMENT '編號'",
        "CHAR": "CHAR(1) COMMENT '字'",
        "PYANXCHET": "CHAR(2) COMMENT '反切'",
        "MEANING": "TEXT COMMENT '釋義'",
        "SJENGMUX_symbol": "CHAR(1) BINARY COMMENT '聲母符號'",
        "YONHMIUK_symbol": "CHAR(2) BINARY COMMENT '韻母符號'",
    },
}
# 舊版建表時使用的欄型。只遷移仍符合舊定義的欄位。
LEGACY_TYPES = {
    "SJENGMUX_ALPHABET": "char(1)",
    "YONHMIUK": "char(1)",
    "YONHMIUK_IPA": "char(3)",
    "YONHMIUK_ALPHABET": "char(1)",
    "MEANING": "char(230)",
}


def load_rows(root):
    def read_json(path):
        with (root / path).open(encoding="utf-8") as source:
            return json.load(source)

    entries = read_json("resource/coproducts/KuangxYonh_info.json")
    initials = read_json("output/sjeng.json")
    finals = read_json("output/yonh.json")
    ipa = read_json("output/yonh_IPA.json")
    alphabet = read_json("output/yonh_Alphabet.json")

    initial_rows = []
    for symbol, entry in initials.items():
        [(name, (sound, spelling))] = entry.items()
        initial_rows.append((symbol, name, sound, spelling))
    final_rows = [
        (row + col, name, ipa[row][col], alphabet[row][col])
        for row, cells in finals.items()
        for col, name in cells.items()
    ]

    fields = [entries[key] for key in SCHEMA["KuangxYonh"] if key != "ID"]
    if len({len(field) for field in fields}) != 1:
        raise ValueError("字條各欄的筆數不同，請檢查生成檔。")
    missing_initials = set(entries["SJENGMUX_symbol"]) - initials.keys()
    missing_finals = set(entries["YONHMIUK_symbol"]) - {row[0] for row in final_rows}
    if missing_initials or missing_finals:
        raise ValueError("字條引用了聲韻表中不存在的符號，請檢查生成檔。")
    # 字條 ID 沿用生成檔的順序，同一個字可以有多條不同讀音。
    word_rows = [(i, *values) for i, values in enumerate(zip(*fields), start=1)]
    return {"sjengmux": initial_rows, "yonhmiuk": final_rows, "KuangxYonh": word_rows}


def prepare_table(cursor, table):
    columns = SCHEMA[table]
    key = next(iter(columns))
    definitions = ", ".join(f"`{name}` {spec}" for name, spec in columns.items())
    cursor.execute(
        f"CREATE TABLE IF NOT EXISTS `{table}` ({definitions}, PRIMARY KEY (`{key}`)) "
        "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
    )
    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
    changes = [
        f"MODIFY COLUMN `{name}` {columns[name]}"
        for name, kind, *_ in cursor.fetchall()
        if name in columns and LEGACY_TYPES.get(name) == kind.lower()
    ]
    cursor.execute("SHOW TABLE STATUS LIKE %s", (table,))
    if cursor.fetchone()[1].lower() != "innodb":
        changes.append("ENGINE=InnoDB")
    if changes:
        cursor.execute(f"ALTER TABLE `{table}` " + ", ".join(changes))


def sync_table(cursor, table, rows):
    key, *fields = SCHEMA[table]
    names = ", ".join(f"`{name}`" for name in (key, *fields))
    cursor.execute(f"SELECT {names} FROM `{table}` FOR UPDATE")
    existing = {row[0]: row[1:] for row in cursor.fetchall()}
    added, updated = [], []
    for row in rows:
        prior = existing.pop(row[0], None)
        if prior is None:
            added.append(row)
        elif prior != row[1:]:
            updated.append((*row[1:], row[0]))

    placeholders = ", ".join(["%s"] * (1 + len(fields)))
    assignments = ", ".join(f"`{name}`=%s" for name in fields)
    cursor.executemany(f"INSERT INTO `{table}` ({names}) VALUES ({placeholders})", added)
    cursor.executemany(f"UPDATE `{table}` SET {assignments} WHERE `{key}`=%s", updated)
    cursor.executemany(f"DELETE FROM `{table}` WHERE `{key}`=%s", [(k,) for k in existing])
    return len(added), len(updated), len(existing)


def import_rows(connection, rows):
    with connection.cursor() as cursor:
        # 連線關閉時 MySQL 亦會釋放此鎖。首次建表和舊庫升級同樣需要串行。
        lock = DATABASE + ".import"
        cursor.execute("SELECT GET_LOCK(%s, 30)", (lock,))
        if cursor.fetchone()[0] != 1:
            raise RuntimeError("未能取得匯入鎖，請稍後再試。")
        try:
            # 建表和調整欄寬會隱式提交，須在三表的資料交易之前完成。
            for table in SCHEMA:
                prepare_table(cursor, table)
            connection.begin()
            changes = {table: sync_table(cursor, table, rows[table]) for table in SCHEMA}
            connection.commit()
        except BaseException:
            if connection.open:
                connection.rollback()
            raise
        finally:
            if connection.open:
                cursor.execute("SELECT RELEASE_LOCK(%s)", (lock,))
    return changes


def main():
    rows = load_rows(PROJECT_ROOT)
    host = input("資料庫主機（預設 localhost） ").strip() or "localhost"
    user = input("資料庫用戶名（預設 root） ").strip() or "root"
    password = getpass("資料庫密碼 ")
    connection = pymysql.connect(
        host=host, user=user, password=password, database=DATABASE,
        charset="utf8mb4", autocommit=False,
    )
    with closing(connection):
        changes = import_rows(connection, rows)
    for table, (added, updated, removed) in changes.items():
        print(f"{table} 共 {len(rows[table])} 筆，新增 {added}，更新 {updated}，移除 {removed}。")


if __name__ == "__main__":
    main()
