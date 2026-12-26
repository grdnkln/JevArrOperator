"""Verify and repair HardLinkOrCopy results after an Arr ManualImport."""

from __future__ import annotations

import os


def repair_one(src: str, dst: str, size: int, optional: bool = False) -> dict:
    src_ok, dst_ok = os.path.exists(src), os.path.exists(dst)
    if optional and not dst_ok:
        return {"ok": True, "how": "absent", "src": src, "dst": dst}
    if size == 0 and src_ok:
        size = os.path.getsize(src)
    elif size == 0 and dst_ok:
        size = os.path.getsize(dst)
    if not dst_ok:
        return {"ok": False, "how": "missing library file", "src": src, "dst": dst}
    dst_stat = os.stat(dst)
    if size and dst_stat.st_size != size:
        return {"ok": False, "how": "library size differs", "src": src, "dst": dst}
    if src_ok:
        src_stat = os.stat(src)
        if src_stat.st_dev == dst_stat.st_dev and src_stat.st_ino == dst_stat.st_ino:
            return {"ok": True, "how": "hardlink", "nlink": src_stat.st_nlink, "src": src, "dst": dst}
        if src_stat.st_dev != dst_stat.st_dev:
            return {"ok": True, "how": "copied across filesystems", "src": src, "dst": dst}
        if size and src_stat.st_size != size:
            return {"ok": False, "how": "source size differs", "src": src, "dst": dst}
        backup = dst + ".import-copy"
        os.rename(dst, backup)
        try:
            os.link(src, dst)
            os.unlink(backup)
        except Exception:
            if not os.path.exists(dst) and os.path.exists(backup):
                os.rename(backup, dst)
            raise
        how = "repaired copy"
    else:
        # Usenet/move imports consume the source; the library file is the result.
        return {"ok": True, "how": "source moved", "src": src, "dst": dst}
    st = os.stat(dst)
    same = os.path.exists(src) and os.stat(src).st_ino == st.st_ino and st.st_nlink >= 2
    return {
        "ok": same,
        "how": how if same else "repair failed",
        "nlink": st.st_nlink,
        "src": src,
        "dst": dst,
    }


def ensure_hardlinks(pairs: list[dict]) -> list[dict]:
    return [
        repair_one(pair["src"], pair["dst"], pair.get("size") or 0, bool(pair.get("optional")))
        for pair in pairs
    ]
