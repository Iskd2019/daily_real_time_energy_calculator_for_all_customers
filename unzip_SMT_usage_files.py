import zipfile
from pathlib import Path

# 📁 change to your folder
base = Path(r"C:\Users\usr_p013\Desktop\SMT SFTP Data")
out  = base / "converted_csv"
out.mkdir(exist_ok=True)

for f in base.iterdir():
    # Skip folders and signature files
    if f.is_dir() or f.suffix.lower() == ".asc":
        continue

    try:
        with zipfile.ZipFile(f, "r") as z:
            for inner in z.namelist():
                # --- clean name ---
                # Take the inner file name but always give it a .csv extension
                clean_name = Path(inner).stem + ".csv"
                target = out / clean_name

                with z.open(inner) as src, open(target, "wb") as dst:
                    dst.write(src.read())

                print(f"Extracted & renamed: {f.name} -> {target.name}")

        # ✅ remove original compressed file after success
        f.unlink()

    except zipfile.BadZipFile:
        print(f"⚠️ Not a valid ZIP: {f.name}")
