"""データベース初期化スクリプト

  python init_db.py          … テーブルが無ければ作成し、空ならサンプルデータを投入
  python init_db.py --reset  … 全データを削除して作り直す（注意）
  python init_db.py --reset --empty … 全削除し、ユーザーのみ投入（サンプル案件なし）
"""
import sys

import config
from database import connect, init_db

if __name__ == "__main__":
    reset = "--reset" in sys.argv
    if reset and input("全データを削除して初期化します。よろしいですか？ (yes/no): ").strip() != "yes":
        sys.exit("中止しました。")
    init_db(seed=True, reset=reset)
    if "--empty" in sys.argv:
        con = connect()
        con.execute("DELETE FROM cases")
        con.execute("DELETE FROM activity")
        con.commit()
        con.close()
    print(f"初期化しました: {config.DB_PATH}")
