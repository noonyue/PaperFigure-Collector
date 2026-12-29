"""Package a freshly verified offline gallery without excluding its local images."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from delivery_gate import digest, inspect_gallery


def package_gallery(folder, output, *, include_supplementary=False):
    folder, output = Path(folder).resolve(), Path(output).resolve()
    if output.is_relative_to(folder):
        raise ValueError("Place the delivery ZIP outside the gallery")
    result = inspect_gallery(
        folder,
        browser_report=folder / "offline_browser_report.json",
        include_supplementary=include_supplementary,
    )
    if not result["ready"]:
        raise ValueError("Gallery is not ready: " + "; ".join(result["problems"]))
    (folder / "delivery_report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    files = []
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            if not path.resolve().is_relative_to(folder):
                raise ValueError("Package member escapes gallery")
            files.append(path)
    members = {path.relative_to(folder).as_posix(): digest(path) for path in files}
    for relative, expected in {**result["snapshot"], **result["media_hashes"]}.items():
        if members.get(relative) != expected:
            raise ValueError("Validated file changed before packaging: " + relative)
    notice = (
        "打开 gallery/index.html 查看真实图片和中英文完整图注。\n"
        "Open gallery/index.html to view the offline bilingual figure gallery.\n"
        f"Viewable assets: {result['verified_viewable_assets']}\n"
        f"Delivery status: {result['status']}\n"
        f"Papers without acquired figures: {len(result['access_gaps'])}\n"
        "See gallery/delivery_report.json for access gaps and validation evidence.\n"
        "机器翻译不等于人工审核。图片来源、版别和版权状态保持原记录。\n"
        "Machine translation is not human review; source/version/rights records are retained.\n"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(
        prefix=".gallery-package-", suffix=".zip", dir=output.parent
    )
    os.close(handle)
    temporary = Path(name)
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in files:
                bundle.write(path, "gallery/" + path.relative_to(folder).as_posix())
            bundle.writestr("README.txt", notice)
            bundle.writestr(
                "SHA256_MANIFEST.json",
                json.dumps(members, ensure_ascii=False, indent=2),
            )
        with ZipFile(temporary) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("ZIP integrity verification failed")
            for relative, expected in members.items():
                from hashlib import sha256

                if sha256(bundle.read("gallery/" + relative)).hexdigest() != expected:
                    raise ValueError("ZIP member SHA-256 mismatch")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "path": str(output),
        "sha256": digest(output),
        "members": len(members),
        "viewable_assets": result["verified_viewable_assets"],
        "status": result["status"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gallery", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-supplementary", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            package_gallery(
                args.gallery,
                args.output,
                include_supplementary=args.include_supplementary,
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
