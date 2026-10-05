import logging
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from .base import PreprocessingError

logger = logging.getLogger(__name__)

CONVERT_TIMEOUT_SECONDS = 180
MAC_SOFFICE = "/Applications/LibreOffice.app/Contents/MacOS/soffice"

LEGACY_FORMATS = {
    ".doc": ("Word", ".docx", "docx:MS Word 2007 XML"),
    ".ppt": ("PowerPoint", ".pptx", "pptx:Impress MS PowerPoint 2007 XML"),
    ".xls": ("Excel", ".xlsx", "xlsx:Calc MS Excel 2007 XML"),
}


def soffice_path() -> str | None:
    configured = os.environ.get("LIBREOFFICE_PATH", "").strip()
    if configured:
        return shutil.which(configured)
    for candidate in ("soffice", "libreoffice", MAC_SOFFICE):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def upgrade_legacy_office(filename: str, data: bytes) -> tuple[str, bytes]:
    stem, extension = os.path.splitext(filename)
    extension = extension.lower()
    if extension not in LEGACY_FORMATS:
        return filename, data

    app, modern, target = LEGACY_FORMATS[extension]
    soffice = soffice_path()
    if soffice is None:
        raise PreprocessingError(
            f"Older {app} files ({extension}) need LibreOffice, which isn't installed where the backend runs. "
            f"Save the file as {modern} and upload it again."
        )

    with tempfile.TemporaryDirectory(prefix="legacy-office-") as workdir:
        work = Path(workdir)
        source = work / f"document{extension}"
        source.write_bytes(data)
        outdir = work / "out"
        log_path = work / "soffice.log"
        command = [
            soffice,
            f"-env:UserInstallation={(work / 'profile').as_uri()}",
            "--headless",
            "--nologo",
            "--nodefault",
            "--norestore",
            "--nolockcheck",
            "--convert-to",
            target,
            "--outdir",
            str(outdir),
            str(source),
        ]
        with open(log_path, "wb") as log:
            process = subprocess.Popen(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                env={**os.environ, "HOME": workdir},
                start_new_session=True,
            )
            try:
                process.wait(timeout=CONVERT_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                _stop(process)
                raise PreprocessingError(
                    f"LibreOffice took too long to open this {extension} file. "
                    f"Save it as {modern} in {app} and upload it again."
                ) from None

        converted = outdir / f"document{modern}"
        if not converted.is_file() or converted.stat().st_size == 0:
            output = log_path.read_text(errors="replace").strip()[-500:]
            logger.warning("LibreOffice couldn't convert %s (exit %s): %s", filename, process.returncode, output)
            raise PreprocessingError(
                f"LibreOffice couldn't open this {extension} file. It may be damaged or password-protected. "
                f"Open it in {app}, save it as {modern}, then upload it again."
            )
        logger.info("Converted %s to %s with LibreOffice", filename, modern)
        return f"{stem}{modern}", converted.read_bytes()


def _stop(process: subprocess.Popen) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass
    process.wait()
