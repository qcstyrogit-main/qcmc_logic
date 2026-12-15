"""Private Bench-wide legacy SQL configuration, shared by sites on one Bench."""
from pathlib import Path
import os
import stat

FILES = ("credentials.ini", "freetds.conf", "sql2008.conf")

def config_dir():
    # This module lives under apps/qcmc_logic/qcmc_logic/integrations.
    return Path(__file__).resolve().parents[4] / "sites" / "legacy-sql"

def install_config(source=None, target=None):
    target = Path(target) if target is not None else config_dir()
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    if target.is_symlink() or target.stat().st_uid != os.geteuid():
        raise RuntimeError("Legacy SQL directory must belong to the Bench user")
    target.chmod(0o700)
    if source is None:
        home = Path.home()
        sources = {
            "credentials.ini": home / ".config/legacy-sql/credentials.ini",
            "freetds.conf": home / ".config/legacy-sql/freetds.conf",
            "sql2008.conf": home / ".config/gnutls/sql2008.conf",
        }
    else:
        sources = {name: Path(source) / name for name in FILES}
    for name in FILES:
        dst = target / name
        if dst.is_symlink():
            raise RuntimeError("Legacy SQL configuration cannot be a symlink")
        if dst.exists():
            if not dst.is_file() or dst.stat().st_uid != os.geteuid():
                raise RuntimeError("Invalid legacy SQL configuration ownership")
            dst.chmod(0o600)
            continue
        src = sources[name]
        if not src.is_file():
            continue
        data = src.read_bytes()
        with os.fdopen(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data)
    return all((target / name).is_file() for name in FILES)

def ready():
    root = config_dir()
    if not root.is_dir() or root.is_symlink() or root.stat().st_uid != os.geteuid() or stat.S_IMODE(root.stat().st_mode) != 0o700:
        return False
    return all(
        (root / name).is_file() and not (root / name).is_symlink()
        and (root / name).stat().st_uid == os.geteuid()
        and stat.S_IMODE((root / name).stat().st_mode) == 0o600
        for name in FILES
    )
