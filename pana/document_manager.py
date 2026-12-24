"""Copy all files under a source folder to an output folder."""
import os
import queue
import shutil
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


class FolderCopyApp:
    def __init__(self, root):
        self.root = root
        root.title('Folder Flow - フォルダーコピー')
        root.geometry('920x700')
        root.minsize(760, 580)
        root.configure(bg='#f3f5ff')

        self.source = tk.StringVar()
        self.output = tk.StringVar()
        self.status = tk.StringVar(value='コピー元とコピー先を指定してください。')
        self.progress_text = tk.StringVar(value='待機中')
        self.events = queue.Queue()
        self.busy = False

        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TEntry', padding=8, fieldbackground='white')
        style.configure('Browse.TButton', padding=(12, 8), background='#e8eaff', foreground='#3730a3')
        style.map('Browse.TButton', background=[('active', '#d9ddff')])
        style.configure('Start.TButton', padding=(16, 12), background='#6957e8', foreground='white',
                        font=('Yu Gothic UI', 11, 'bold'))
        style.map('Start.TButton', background=[('active', '#5141cb'), ('disabled', '#aaa6cc')])
        style.configure('Copy.Horizontal.TProgressbar', troughcolor='#e5e7eb', background='#12b8a6',
                        bordercolor='#e5e7eb', lightcolor='#12b8a6', darkcolor='#12b8a6')
        style.configure('Treeview', rowheight=28, background='white', fieldbackground='white')
        style.configure('Treeview.Heading', font=('Yu Gothic UI', 9, 'bold'))

        header = tk.Frame(root, bg='#332a79', height=112)
        header.pack(fill='x')
        header.pack_propagate(False)
        tk.Frame(header, bg='#35d0bd', height=6).pack(fill='x', side='bottom')
        tk.Label(
            header, text='Folder Flow', bg='#332a79', fg='white',
            font=('Yu Gothic UI', 24, 'bold'),
        ).pack(anchor='w', padx=28, pady=(18, 0))
        tk.Label(
            header, text='フォルダーとサブフォルダーのファイルをまとめてコピー',
            bg='#332a79', fg='#dedbff', font=('Yu Gothic UI', 10),
        ).pack(anchor='w', padx=30, pady=(2, 12))

        content = tk.Frame(root, bg='#f3f5ff', padx=24, pady=18)
        content.pack(fill='both', expand=True)

        paths_card = tk.Frame(content, bg='white', padx=20, pady=18,
                              highlightbackground='#dfe3f5', highlightthickness=1)
        paths_card.pack(fill='x')
        self._path_row(
            paths_card, 0, '① 参照フォルダー', self.source, self.choose_source,
            '#6554d9',
        )
        self._path_row(
            paths_card, 1, '② Outputフォルダー', self.output, self.choose_output,
            '#159c91',
        )
        tk.Label(
            paths_card,
            text='サブフォルダー内のファイルもOutput直下へ集約します。フォルダーは作成せず、同名ファイルには番号を付けます。',
            bg='white', fg='#667085', font=('Yu Gothic UI', 9),
        ).grid(row=2, column=0, columnspan=3, sticky='w', padx=(2, 0), pady=(15, 0))
        paths_card.grid_columnconfigure(1, weight=1)

        self.start_button = ttk.Button(
            content, text='▶  コピー開始', style='Start.TButton', command=self.start_copy,
        )
        self.start_button.pack(fill='x', pady=(16, 14))

        progress_card = tk.Frame(content, bg='white', padx=20, pady=16,
                                 highlightbackground='#dfe3f5', highlightthickness=1)
        progress_card.pack(fill='both', expand=True)
        progress_heading = tk.Frame(progress_card, bg='white')
        progress_heading.pack(fill='x')
        tk.Label(
            progress_heading, text='コピーの進捗', bg='white', fg='#29235f',
            font=('Yu Gothic UI', 12, 'bold'),
        ).pack(side='left')
        tk.Label(
            progress_heading, textvariable=self.progress_text, bg='white', fg='#6554d9',
            font=('Yu Gothic UI', 10, 'bold'),
        ).pack(side='right')

        self.progress = ttk.Progressbar(
            progress_card, mode='determinate', maximum=1, style='Copy.Horizontal.TProgressbar',
        )
        self.progress.pack(fill='x', pady=(12, 8))
        tk.Label(
            progress_card, textvariable=self.status, bg='white', fg='#41445a',
            font=('Yu Gothic UI', 10), anchor='w',
        ).pack(fill='x', pady=(0, 10))

        log_frame = tk.Frame(progress_card, bg='white')
        log_frame.pack(fill='both', expand=True)
        self.log = ttk.Treeview(log_frame, columns=('file', 'result'), show='headings')
        self.log.heading('file', text='ファイル')
        self.log.heading('result', text='結果')
        self.log.column('file', width=600, anchor='w')
        self.log.column('result', width=110, anchor='center')
        log_scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        self.log.pack(side='left', fill='both', expand=True)
        log_scroll.pack(side='right', fill='y')
        self.log.tag_configure('success', foreground='#087f5b')
        self.log.tag_configure('error', foreground='#c03954')

        root.after(100, self.poll)

    def _path_row(self, parent, row, label, variable, command, color):
        tk.Label(
            parent, text=label, bg='white', fg=color, font=('Yu Gothic UI', 10, 'bold'),
        ).grid(row=row, column=0, sticky='w', padx=(0, 14), pady=8)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky='ew', pady=8)
        ttk.Button(parent, text='参照...', style='Browse.TButton', command=command).grid(
            row=row, column=2, padx=(10, 0), pady=8,
        )
        parent.grid_columnconfigure(1, weight=1)

    def choose_source(self):
        selected = filedialog.askdirectory(title='参照フォルダーを選択')
        if selected:
            self.source.set(selected)

    def choose_output(self):
        selected = filedialog.askdirectory(
            title='Outputフォルダーを選択（新規の場合はパスを直接入力できます）',
            mustexist=False,
        )
        if selected:
            self.output.set(selected)

    @staticmethod
    def _is_inside(path, parent):
        try:
            path.relative_to(parent)
            return True
        except ValueError:
            return False

    def start_copy(self):
        if self.busy:
            return
        source_text = self.source.get().strip()
        output_text = self.output.get().strip()
        if not source_text:
            messagebox.showerror('入力不足', '参照フォルダーを指定してください。')
            return
        if not output_text:
            messagebox.showerror('入力不足', 'Outputフォルダーを指定してください。')
            return

        source = Path(source_text).expanduser().resolve()
        output = Path(output_text).expanduser().resolve()
        if not source.is_dir():
            messagebox.showerror('参照先エラー', '参照フォルダーが見つかりません。')
            return
        if source == output:
            messagebox.showerror('Outputフォルダーエラー', '参照フォルダーとOutputフォルダーは別にしてください。')
            return

        self.log.delete(*self.log.get_children())
        self.progress.configure(mode='indeterminate', maximum=1, value=0)
        self.progress.start(12)
        self.start_button.configure(state='disabled')
        self.busy = True
        self.status.set('コピー対象のファイルを確認しています...')
        self.progress_text.set('準備中')
        threading.Thread(target=self._copy_worker, args=(source, output), daemon=True).start()

    def _iter_files(self, source, output):
        def on_walk_error(error):
            raise error

        for base, directories, filenames in os.walk(source, onerror=on_walk_error):
            current = Path(base).resolve()
            directories[:] = [
                directory for directory in directories
                if not self._is_inside((current / directory).resolve(), output)
            ]
            for filename in filenames:
                yield current / filename

    @staticmethod
    def _destination_name(output, filename, reserved_names):
        original = Path(filename)
        candidate = filename
        index = 1
        while candidate.casefold() in reserved_names or (output / candidate).exists():
            candidate = f'{original.stem} ({index}){original.suffix}'
            index += 1
        reserved_names.add(candidate.casefold())
        return candidate

    def _copy_worker(self, source, output):
        try:
            output.mkdir(parents=True, exist_ok=True)
            files = list(self._iter_files(source, output))
            total = len(files)
            self.events.put(('total', total))
            copied = 0
            errors = 0
            reserved_names = set()
            for index, source_file in enumerate(files, 1):
                relative = source_file.relative_to(source)
                destination_name = self._destination_name(output, source_file.name, reserved_names)
                destination_file = output / destination_name
                self.events.put(('current', (index, total, str(relative))))
                try:
                    shutil.copy2(source_file, destination_file)
                    copied += 1
                    self.events.put(('file', (f'{relative} → {destination_name}', 'コピー完了')))
                except OSError as exc:
                    errors += 1
                    self.events.put(('file', (str(relative), f'エラー: {exc}')))
                self.events.put(('progress', (index, total)))
            self.events.put(('finished', (copied, errors, total, str(output))))
        except Exception as exc:
            self.events.put(('fatal', str(exc)))
        finally:
            self.events.put(('done', None))

    def set_idle(self):
        self.progress.stop()
        self.progress.configure(mode='determinate')
        self.start_button.configure(state='normal')
        self.busy = False

    def poll(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == 'total':
                    total = max(data, 1)
                    self.progress.stop()
                    self.progress.configure(mode='determinate', maximum=total, value=0)
                    self.progress_text.set(f'0 / {data} ファイル')
                    if data == 0:
                        self.status.set('参照フォルダー内にファイルがありません。')
                elif kind == 'current':
                    index, total, relative = data
                    self.status.set(f'コピー中 ({index}/{total}): {relative}')
                elif kind == 'progress':
                    completed, total = data
                    self.progress.configure(value=completed)
                    self.progress_text.set(f'{completed} / {total} ファイル')
                elif kind == 'file':
                    relative, result = data
                    tag = 'success' if result == 'コピー完了' else 'error'
                    self.log.insert('', 'end', values=(relative, result), tags=(tag,))
                    children = self.log.get_children()
                    if len(children) > 500:
                        self.log.delete(children[0])
                    self.log.yview_moveto(1)
                elif kind == 'finished':
                    copied, errors, total, output = data
                    self.status.set(
                        f'完了: {copied}/{total} ファイルをコピー / エラー {errors}件 / 保存先: {output}'
                    )
                    self.progress_text.set(f'{total} / {total} ファイル')
                elif kind == 'fatal':
                    self.status.set('コピーを開始できませんでした。')
                    messagebox.showerror('コピーエラー', data)
                elif kind == 'done':
                    self.set_idle()
        except queue.Empty:
            pass
        self.root.after(100, self.poll)


if __name__ == '__main__':
    root = tk.Tk()
    FolderCopyApp(root)
    root.mainloop()
