import csv
import os
import glob

def clean_csv_to_txt():
    # 同じフォルダ内のCSVファイルを自動検索（またはファイル名を直接指定）
    csv_files = glob.glob("*.csv")
    if not csv_files:
        print("同じフォルダにCSVファイルが見つかりません。")
        return

    input_file = csv_files[0]
    output_file = os.path.splitext(input_file)[0] + "_cleaned_for_gcp.txt"

    # 文字コード自動判定（UTF-8 BOMあり/なし、Shift_JIS対応）
    encodings = ["utf-8-sig", "utf-8", "cp932"]
    rows = None
    for enc in encodings:
        try:
            with open(input_file, "r", encoding=enc, newline="") as f:
                reader = csv.reader(f)
                rows = list(reader)
            break
        except UnicodeDecodeError:
            continue

    if rows is None:
        print("ファイルの文字コードを読み取れませんでした。")
        return

    cleaned_records = []
    headers = ["日付", "開始時間", "件名", "内容", "報告等", "所要時間"]

    for i, row in enumerate(rows):
        if i == 0:
            continue  # 1行目のヘッダーはスキップ
        # 空行（すべての列が空）を除外
        if not any(cell.strip() for cell in row):
            continue
        # 列数を6列に揃える
        while len(row) < 6:
            row.append("")
        date_val, time_val, subject, content, report, duration = [c.strip() for c in row[:6]]

        # 「?」のみや、件名・内容・報告がすべて空の不完全な行を除外
        if content == "?" and not subject and not report:
            continue
        if not subject and not content and not report:
            continue

        # Excel数式エラー（#NAME? など）を除去
        for err in ["#NAME?", "#VALUE!", "#REF!", "#DIV/0!", "#N/A"]:
            subject = subject.replace(err, "")
            content = content.replace(err, "")
            report = report.replace(err, "")

        # Google Cloudの知識（非構造化テキスト）で高精度に検索できるよう整形
        record_text = (
            f"【業務日報】日付: {date_val} / 開始時間: {time_val} / 所要時間: {duration}\n"
            f"件名: {subject if subject else '（なし）'}\n"
            f"内容: {content}\n"
        )
        if report:
            record_text += f"報告・備考: {report}\n"
        record_text += "-" * 40 + "\n"
        cleaned_records.append(record_text)

    with open(output_file, "w", encoding="utf-8") as f:
        f.writelines(cleaned_records)

    print(f"完了しました！出力ファイル: {output_file}（有効データ件数: {len(cleaned_records)}件）")

if __name__ == "__main__":
    clean_csv_to_txt()
