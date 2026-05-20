# File Renamer

Simple Python `tkinter` app for copying selected files into a destination folder with batch-renamed names.

## Run

```bash
python3 app.py
```

## Behavior

- Choose individual files.
- Enter a base name.
- Choose a destination folder.
- Preview shows old name -> final path.
- Copies files only; originals stay untouched.
- Output format: `BaseName_001.ext`, `BaseName_002.ext`, etc.
- Extensions are preserved.
- Files are numbered after sorting selected filenames A-Z.
- Existing destination filenames are skipped; files are never overwritten.
- If destination matches any selected file's source folder, output goes into `BaseName Files/`.
- Copy errors show per file.
- Open Folder button appears after full success.

## Test

```bash
python3 -m unittest -v
```
