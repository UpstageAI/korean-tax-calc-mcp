from pathlib import Path

import pytest

from korean_tax_calc_mcp.security import HTTP_MODE, input_file, workspace_path


@pytest.fixture
def workroot(tmp_path, monkeypatch):
    root = (tmp_path / "work").resolve()
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.delenv("KTCM_WORK_DIR", raising=False)
    return root


def test_unconfigured_root_rejects_outside_absolute_path(workroot):
    with pytest.raises(ValueError, match="KTCM_WORK_DIR.*작업 폴더를 지정"):
        workspace_path(workroot.parent / "outside.xlsx", allow_local_absolute=True)


def test_unconfigured_root_accepts_inside_absolute_path(workroot):
    file = workroot / "inside.xlsx"
    file.touch()
    assert input_file(file, {".xlsx"}, allow_local_absolute=True) == file


def test_unconfigured_root_rejects_parent_escape(workroot):
    with pytest.raises(ValueError, match="작업 폴더 밖"):
        workspace_path("../outside.xlsx", allow_local_absolute=True)


def test_unconfigured_root_rejects_symlink_escape(workroot):
    outside = workroot.parent / "outside.xlsx"
    outside.touch()
    link = workroot / "link.xlsx"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="작업 폴더 밖"):
        input_file(link, {".xlsx"}, allow_local_absolute=True)


def test_configured_root_preserves_containment(workroot, monkeypatch):
    configured = workroot.parent / "configured"
    configured.mkdir()
    monkeypatch.setenv("KTCM_WORK_DIR", str(configured))
    file = configured / "inside.xlsx"
    assert workspace_path(file.name) == file
    assert workspace_path(file, allow_local_absolute=True) == file
    with pytest.raises(ValueError, match="작업 폴더 밖"):
        workspace_path(workroot / file.name, allow_local_absolute=True)


def test_filesystem_root_uses_home_workspace(workroot, monkeypatch):
    monkeypatch.setenv("HOME", str(workroot))
    monkeypatch.chdir(Path(workroot.anchor))
    file = workroot / "korean-tax-calc-mcp" / "inside.xlsx"
    assert workspace_path(file, allow_local_absolute=True) == file
    with pytest.raises(ValueError, match="작업 폴더 밖"):
        workspace_path(workroot / file.name, allow_local_absolute=True)


def test_http_mode_rejects_inside_path(workroot):
    previous_mode = HTTP_MODE.set(True)
    try:
        with pytest.raises(ValueError, match="HTTP 모드"):
            workspace_path(workroot / "inside.xlsx", allow_local_absolute=True)
    finally:
        HTTP_MODE.reset(previous_mode)
