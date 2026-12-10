r"""掃描已部署的圖片目錄，產生 manifest.json。

manifest 的用途：讓「這個資產有沒有圖、在哪」從「打 HTTP 探測」變成「查表」。
skyquest 的 build 抓一個檔就好，不用發幾百個 HEAD 請求，
也不用跟 Cloudflare Pages 的 SPA fallback（缺件回 200）纏鬥 ——
不在表裡就是沒有，沒有模稜兩可的空間。

用法：
    # 最常見：掃部署目錄，合併 All.py 產生的 alias
    python build_manifest.py "C:\Users\adam\Desktop\Sky_data\SkyInfo\public\image" --aliases "C:\Users\adam\Desktop\Sky_data\Sky_UI\UI\outfit_aliases.json"

    # 只掃描、不要 alias
    python build_manifest.py "C:\Users\adam\Desktop\Sky_data\SkyInfo\public\image"

    # 指定輸出位置（預設是掃描目錄底下的 manifest.json）
    python build_manifest.py "C:\Users\adam\Desktop\Sky_data\SkyInfo\public\image" -o "C:\Users\adam\Desktop\Sky_data\SkyInfo\public\image\manifest.json"

只用標準庫。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

# 檔案的優先序：同一個檔名出現在多個目錄時，排在前面的勝出。
# items/ 擺第一，因為它是 Outfit/ 的扁平副本，路徑最穩定 ——
# 裝扮之後改分類，items/ 底下的路徑不會變。
DIR_PRIORITY = ["items", "nonoutfit", "Standalone", "standalone"]

EXTS = {".png", ".webp", ".jpg", ".jpeg"}


def scan(root: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """走訪目錄，回傳 ({檔名去副檔名: 相對路徑}, 碰撞清單)。"""
    found: dict[str, str] = {}
    collisions: list[tuple[str, str]] = []

    def rank(rel: str) -> int:
        top = rel.split("/")[0]
        return DIR_PRIORITY.index(top) if top in DIR_PRIORITY else len(DIR_PRIORITY)

    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            stem, ext = os.path.splitext(name)
            if ext.lower() not in EXTS:
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace("\\", "/")
            prev = found.get(stem)
            if prev is None:
                found[stem] = rel
            elif rank(rel) < rank(prev):
                # 新的優先序較高，換掉並記錄
                collisions.append((prev, rel))
                found[stem] = rel
            else:
                collisions.append((rel, prev))
    return found, collisions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", help="要掃描的目錄，例如 public/image")
    parser.add_argument("--aliases", help="All.py 產生的 outfit_aliases.json")
    parser.add_argument("-o", "--out", help="輸出路徑，預設是 <root>/manifest.json")
    parser.add_argument("--base", default="",
                        help="選用：對外的網址前綴，寫進 meta 供使用端組完整網址")
    args = parser.parse_args()

    if not os.path.isdir(args.root):
        sys.exit(f"找不到目錄：{args.root}")

    files, collisions = scan(args.root)
    print(f"掃到 {len(files)} 個獨立檔名")
    if collisions:
        print(f"同名檔案 {len(collisions)} 組（已依優先序取用，另一份仍在磁碟上）：")
        for loser, winner in collisions[:10]:
            print(f"  用 {winner}  ←  忽略 {loser}")
        if len(collisions) > 10:
            print(f"  …還有 {len(collisions) - 10} 組")

    aliases: dict[str, list[str]] = {}
    if args.aliases:
        if not os.path.exists(args.aliases):
            sys.exit(f"找不到 alias 檔：{args.aliases}")
        raw = json.load(open(args.aliases, encoding="utf-8")).get("aliases", {})
        # 只保留「目標真的有檔案」的 alias，避免 manifest 宣稱有一張不存在的圖。
        dropped = 0
        for icon, targets in raw.items():
            live = [t for t in targets if t in files]
            if live:
                aliases[icon] = live
            else:
                dropped += 1
        print(f"alias 載入 {len(aliases)} 個"
              + (f"，另有 {dropped} 個的目標檔案不存在、已略過" if dropped else ""))

    out = args.out or os.path.join(args.root, "manifest.json")
    payload = {
        "generated": datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0).isoformat(),
        "base": args.base,
        "count": len(files),
        "aliasCount": len(aliases),
        # files:   資產名 → 相對路徑
        # aliases: 別名 → [資產名]，使用端先查 files，沒有再查 aliases 轉一次
        "files": dict(sorted(files.items())),
        "aliases": {k: v for k, v in sorted(aliases.items())},
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
        fh.write("\n")

    size = os.path.getsize(out)
    print(f"寫入 {out}（{size / 1024:.0f} KB）")
    if size > 2 * 1024 * 1024:
        print("提醒：manifest 偏大，使用端記得開 gzip（Cloudflare Pages 預設會壓）")


if __name__ == "__main__":
    main()