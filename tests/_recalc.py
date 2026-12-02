"""Opt-in comparison against a desktop spreadsheet engine."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest


OPT_IN_REASON = "표 계산기 재계산 시험 — KTCM_RECALC=1 일 때만"
NO_ENGINE_REASON = "Microsoft Excel 또는 LibreOffice 필요"
EXCEL_APP = "Microsoft Excel.app"

EXCEL_SCRIPT = """
on run argv
    set sourcePath to (POSIX file (item 1 of argv)) as text
    set outputPath to (POSIX file (item 2 of argv)) as text
    set outputName to item 3 of argv
    tell application EXCEL_APPLICATION
        with timeout of 300 seconds
            set testWorkbook to open workbook workbook file name sourcePath ¬
                update links do not update links read only true
            try
                calculate full
                save workbook as testWorkbook filename outputPath file format Excel XML file format
            on error errMessage number errNumber
                try
                    close testWorkbook saving no
                end try
                error errMessage number errNumber
            end try
            close workbook outputName saving no
        end timeout
    end tell
end run
"""


def recalc_enabled():
    return os.environ.get("KTCM_RECALC") == "1"


def _engine():
    choice = os.environ.get("KTCM_RECALC_ENGINE")
    if choice == "excel" or (choice is None and sys.platform == "darwin"):
        app = next(
            (directory / EXCEL_APP for directory in (Path("/Applications"), Path.home() / "Applications")
             if (directory / EXCEL_APP).is_dir()),
            None,
        )
        osascript = shutil.which("osascript")
        if osascript and (choice == "excel" or app is not None):
            return osascript, str(app) if app is not None else "Microsoft Excel"
    return shutil.which("soffice"), None


def recalc_available():
    return recalc_enabled() and _engine()[0] is not None


def recalc(path, outdir) -> Path:
    """Recalculate a workbook and return the saved .xlsx path."""
    if not recalc_enabled():
        pytest.skip(OPT_IN_REASON)
    executable, excel_app = _engine()
    if executable is None:
        pytest.skip(NO_ENGINE_REASON)

    source = Path(path).resolve()
    outdir = Path(outdir).resolve()
    destination = outdir / source.with_suffix(".xlsx").name
    if source == destination:
        raise ValueError("재계산 출력 폴더는 원본 폴더와 달라야 합니다.")
    outdir.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="ktcm-recalc-", dir=outdir) as temp:
        workdir = Path(temp)
        if excel_app:
            # Excel identifies open workbooks by name. Give each copy its own name.
            excel_input = workdir / f"{workdir.name}-{source.name}"
            shutil.copyfile(source, excel_input)
            result = workdir / f"{workdir.name}-output.xlsx"
            subprocess.run(
                [executable, "-", str(excel_input), str(result), result.name],
                input=EXCEL_SCRIPT.replace("EXCEL_APPLICATION", json.dumps(excel_app, ensure_ascii=False)),
                text=True, check=True, capture_output=True, timeout=330,
            )
        else:
            profile = (workdir / "profile").as_uri()
            result = workdir / destination.name
            subprocess.run(
                [executable, f"-env:UserInstallation={profile}", "--headless", "--calc",
                 "--convert-to", "xlsx", "--outdir", str(workdir), str(source)],
                check=True, capture_output=True, timeout=300,
            )
        return result.replace(destination)
