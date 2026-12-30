"""
把 All.py 的輸出 (UI/) 組成圖片站的部署目錄，目錄結構與 deploy.sh 步驟 ⑤ 相同：

    dist/image/<分類>/...     ← UI/Outfit/<分類>/  (wing、hat、body …)
    dist/image/body/...       ← UI/Outfit/body/ 與 UI/Outfit/body_Onesie/ 合併
    dist/image/items/...      ← UI/items/
    dist/image/nonoutfit/...  ← UI/nonoutfit/
    dist/image/...            ← extra/  (手動補的圖，目錄結構同 dist/image/)
    dist/_headers             ← Cloudflare Pages 的回應標頭 (CORS、快取)

用法：python ci/assemble_image.py [UI 目錄] [輸出目錄]   (預設 ./UI ./dist)
只用標準庫。
"""
import shutil
import sys
from pathlib import Path

HEADERS = """\
# 圖片本身是公開資源；CORS 不是存取控制，只決定「別的網站的 JS 能不能讀像素」。
# 開 * 是為了讓 SkyInfo 用 canvas 畫資訊卡後還能 toDataURL 匯出 (否則 canvas 會被 taint)，
# 本機 dev-server (localhost) 也一樣能用。不帶 cookie，所以不需要也不能搭配 credentials。
/image/*
  Access-Control-Allow-Origin: *
  Cache-Control: public, max-age=86400
  X-Content-Type-Options: nosniff

/image/manifest.json
  Access-Control-Allow-Origin: *
  Cache-Control: public, max-age=300
"""


def copy_tree(src: Path, dst: Path, collisions: list) -> int:
    n = 0
    for f in src.rglob("*"):
        if not f.is_file():
            continue
        target = dst / f.relative_to(src)
        if target.exists():
            collisions.append(str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        n += 1
    return n


def main():
    ui = Path(sys.argv[1] if len(sys.argv) > 1 else "UI")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "dist")
    image = out / "image"
    if out.exists():
        shutil.rmtree(out)
    image.mkdir(parents=True)

    collisions, counts = [], {}
    outfit = ui / "Outfit"
    if not outfit.is_dir():
        sys.exit(f"找不到 {outfit}，All.py 沒有成功輸出？")
    for cat in sorted(p for p in outfit.iterdir() if p.is_dir()):
        dst_name = "body" if cat.name == "body_Onesie" else cat.name   # 連身服併進 body/
        counts[f"Outfit/{cat.name} → image/{dst_name}"] = copy_tree(cat, image / dst_name, collisions)
    for top in ("items", "nonoutfit"):
        src = ui / top
        if not src.is_dir():
            sys.exit(f"找不到 {src}（items/ 需要 All.py 不加 --skip-items）")
        counts[f"{top} → image/{top}"] = copy_tree(src, image / top, collisions)

    # All.py 沒輸出、但別的專案要用的圖。不能放 UI/ 底下：CI 每次建置都會先清空那裡。
    # 之後 All.py 若自己輸出了同名檔案，以它的為準，不覆蓋。
    extra = Path("extra")
    added = 0
    for f in extra.rglob("*.png"):
        target = image / f.relative_to(extra)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            added += 1
    counts["extra → image"] = added

    (out / "_headers").write_text(HEADERS, encoding="utf-8")

    total = sum(counts.values())
    for k, v in counts.items():
        print(f"  {k}: {v}")
    print(f"共 {total} 個檔案 → {image}")
    if collisions:
        print(f"⚠️ {len(collisions)} 個檔案同名被覆蓋，例如: {', '.join(collisions[:5])}")
    if total > 19000:
        sys.exit(f"❌ {total} 個檔案，接近 Cloudflare Pages 免費方案 20,000 檔上限")


if __name__ == "__main__":
    main()
