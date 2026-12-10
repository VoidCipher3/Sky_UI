"""
Sky_UI CI 輔助腳本 (只用標準函式庫)：

  check     讀 skydownload 的 history.json，跟 UI/build_state.json 比對，決定要不要重建
  download  下載 APK：每 5% 或每 30 秒印一次進度，斷線會續傳重試，最後驗 size 與 sha256
  finalize  把 All.py 的執行報告和版本資訊合併寫進 UI/build_state.json，並寫 Actions 摘要
  fail      失敗時寫 Actions 摘要

環境變數：HISTORY_URL、PACKAGE (由 workflow 設定)
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

STATE_PATH = Path("UI/build_state.json")
UA = "Mozilla/5.0 (Linux; Android 14) Sky_UI-CI"


def now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def fmt_secs(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def set_output(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in kv.items():
        log(f"output {k}={v}")
        if path:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"{k}={v}\n")


def summary(md):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")
    else:
        print(md)


def load_state():
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def latest_entry():
    url, pkg = os.environ["HISTORY_URL"], os.environ["PACKAGE"]
    log(f"讀取 {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=60) as r:
        history = json.load(r)
    entries = [e for e in history.get(pkg, []) if e.get("downUrl") and e.get("alive", True)]
    if not entries:
        raise SystemExit(f"history.json 裡沒有 {pkg} 可用的版本")
    return max(entries, key=lambda e: e.get("timestamp", ""))


def cmd_check(args):
    entry = latest_entry()
    state = load_state()
    force = str(args.force).lower() == "true"
    same = (state.get("version") == entry.get("version")
            and state.get("sha256", "") == entry.get("sha256", "")
            and state.get("status") == "ok")
    needed = force or not same
    log(f"最新版本 {entry['version']}（{entry.get('timestamp')}），上次建置 {state.get('version', '無')}"
        f"（{state.get('built_at', '-')}，狀態 {state.get('status', '-')}）")
    if not entry.get("sha256"):
        log("⚠️ 這個版本在 history.json 沒有 sha256，下載後只能比對 size")
    # 給後續步驟用的版本資訊
    Path(os.environ.get("RUNNER_TEMP", ".")).joinpath("entry.json").write_text(
        json.dumps(entry, ensure_ascii=False), encoding="utf-8")
    set_output(needed=str(needed).lower(), version=entry["version"])
    reason = "手動強制重建" if force and same else ("有新版本" if needed else "版本沒變，略過")
    summary(f"### 檢查版本\n\n| 項目 | 值 |\n|---|---|\n"
            f"| 套件 | `{os.environ['PACKAGE']}` |\n| 最新版本 | {entry['version']}（{entry.get('timestamp')}） |\n"
            f"| 上次建置 | {state.get('version', '無')}（{state.get('built_at', '-')}） |\n| 決定 | **{reason}** |\n")


def entry_from_temp():
    return json.loads(Path(os.environ.get("RUNNER_TEMP", ".")).joinpath("entry.json").read_text(encoding="utf-8"))


def cmd_download(args):
    entry = entry_from_temp()
    url, out = entry["downUrl"], Path(args.out)
    expect_size = entry.get("size")
    expect_sha = (entry.get("sha256") or "").lower()
    log(f"下載 {entry['version']} → {out}（預期 {expect_size / 1048576:.0f} MB）" if expect_size else f"下載 → {out}")
    out.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, args.retries + 1):
        have = out.stat().st_size if out.exists() else 0
        headers = {"User-Agent": UA}
        if have:
            headers["Range"] = f"bytes={have}-"
            log(f"第 {attempt} 次嘗試，從 {have / 1048576:.0f} MB 續傳")
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as r:
                if have and r.status != 206:
                    log("伺服器不支援續傳，從頭下載")
                    have = 0
                total = expect_size or (have + int(r.headers.get("Content-Length") or 0)) or None
                mode = "ab" if have else "wb"
                start, last, bucket, done = time.monotonic(), 0.0, -1, have
                with open(out, mode) as fh:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        t = time.monotonic()
                        pct = done / total * 100 if total else 0
                        if total and (int(pct // 5) > bucket or t - last >= 30):
                            speed = (done - have) / max(t - start, 1e-6)
                            eta = (total - done) / speed if speed else 0
                            log(f"  下載 {done / 1048576:.0f}/{total / 1048576:.0f} MB ({pct:.1f}%)  "
                                f"{speed / 1048576:.1f} MB/s  預估剩 {fmt_secs(eta)}")
                            bucket, last = int(pct // 5), t
            break
        except Exception as e:  # 網路錯誤：等一下續傳
            log(f"⚠️ 下載中斷：{e!r}")
            if attempt == args.retries:
                raise
            time.sleep(min(60, 10 * attempt))

    size = out.stat().st_size
    if expect_size and size != expect_size:
        raise SystemExit(f"❌ 檔案大小不符：{size} ≠ {expect_size}")
    log("計算 sha256 ...")
    h = hashlib.sha256()
    with open(out, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    got = h.hexdigest()
    if expect_sha and got != expect_sha:
        raise SystemExit(f"❌ sha256 不符：{got} ≠ {expect_sha}")
    log(f"✅ 驗證通過：{size} bytes，sha256 {got}" + ("" if expect_sha else "（history.json 沒有 sha256，未比對）"))
    Path(os.environ.get("RUNNER_TEMP", ".")).joinpath("apk_sha256.txt").write_text(got, encoding="utf-8")


def cmd_finalize(args):
    entry = entry_from_temp()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    sha = Path(os.environ.get("RUNNER_TEMP", ".")).joinpath("apk_sha256.txt").read_text(encoding="utf-8").strip()
    state = {
        "package": os.environ["PACKAGE"],
        "version": entry["version"],
        "apk_timestamp": entry.get("timestamp"),
        "sha256": entry.get("sha256") or sha,
        "built_at": now(),
        "run_url": f"{os.environ.get('GITHUB_SERVER_URL', '')}/{os.environ.get('GITHUB_REPOSITORY', '')}"
                   f"/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}",
        **{k: v for k, v in report.items() if k != "source"},
    }
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"已寫入 {STATE_PATH}")
    tm = report.get("timings_sec", {})
    rows = "".join(f"| {k} | {fmt_secs(v)} |\n" for k, v in tm.items())
    warn = ""
    if report.get("missing_icons"):
        warn += f"\n⚠️ 找不到 icon：{len(report['missing_icons'])} 個（例如 {', '.join(report['missing_icons'][:5])}）\n"
    if report.get("skipped_atlas"):
        warn += f"\n⚠️ 跳過的圖集：{', '.join(report['skipped_atlas'])}\n"
    summary(f"### 建置結果 ✅\n\n| 項目 | 值 |\n|---|---|\n| 版本 | {entry['version']} |\n"
            f"| 匯出圖片 | {report.get('exported')} |\n| 裝扮 / UI 圖示 | {report.get('outfit_count')} / "
            f"{report.get('nonoutfit_count')} |\n| 季節數 | {report.get('seasons')} |\n\n"
            f"| 步驟 | 耗時 |\n|---|---|\n{rows}{warn}")


def cmd_fail(args):
    summary("### 建置失敗 ❌\n\n請展開失敗的步驟看 log。UI/build_state.json 沒有更新，下次排程會自動重試。\n")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("--force", default="false")
    d = sub.add_parser("download"); d.add_argument("--out", required=True); d.add_argument("--retries", type=int, default=5)
    f = sub.add_parser("finalize"); f.add_argument("--report", required=True)
    sub.add_parser("fail")
    args = ap.parse_args()
    {"check": cmd_check, "download": cmd_download, "finalize": cmd_finalize, "fail": cmd_fail}[args.cmd](args)


if __name__ == "__main__":
    main()
